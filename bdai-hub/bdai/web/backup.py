"""
bdai.web.backup -- keep the SQLite database safe in a private GitHub repo.

Free cloud hosts such as Render throw the disk away whenever the app sleeps
or restarts.  This module works around that:

  * START:  download the last backup from GitHub and put it where the
            database lives, before the app opens it.
  * CHANGE: every committed write tells us (Database.on_change).  A worker
            thread waits a few seconds so a burst of writes becomes ONE
            backup, takes a consistent snapshot and uploads it.
  * STOP:   when the host shuts the app down (SIGTERM), upload once more.

Everything uses the standard library: urllib for HTTPS, sqlite3's online
backup API for the snapshot, gzip to make it small, and the GitHub REST
"contents" API to store it as one file:

    GET /repos/{owner}/{repo}                   -> is the repo there and private?
    GET /repos/{owner}/{repo}/contents/{path}   -> the file (and its "sha")
    PUT /repos/{owner}/{repo}/contents/{path}   -> new version (needs the old sha)

Each upload is a commit, so GitHub also keeps a history of old versions.

Settings (environment variables):
    BDAI_BACKUP_REPO    owner/name of a PRIVATE repository
    BDAI_BACKUP_TOKEN   a GitHub token that can read and write its contents
    BDAI_BACKUP_FILE    file name inside the repo (default bdai.sqlite3.gz)
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

GITHUB_API = "https://api.github.com"
DEFAULT_FILE = "bdai.sqlite3.gz"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024        # the contents API is not meant for huge files
REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
SQLITE_HEADER = b"SQLite format 3\x00"


class BackupError(Exception):
    """The backup could not be loaded or saved; the message says why."""


def backup_settings(env=os.environ) -> dict | None:
    """Read BDAI_BACKUP_* settings.  None means "backup is off"."""
    repo = env.get("BDAI_BACKUP_REPO", "").strip()
    token = env.get("BDAI_BACKUP_TOKEN", "").strip()
    if not repo and not token:
        return None
    if not repo or not token:
        raise SystemExit("Set both BDAI_BACKUP_REPO and BDAI_BACKUP_TOKEN, or neither.")
    repo = repo.removeprefix("https://github.com/").strip("/")
    if not REPO_RE.match(repo):
        raise SystemExit("BDAI_BACKUP_REPO must look like owner/name, e.g. myname/bdai-data.")
    path = env.get("BDAI_BACKUP_FILE", "").strip() or DEFAULT_FILE
    return {"repo": repo, "token": token, "path": path}


class GitHubBackup:
    def __init__(self, repo: str, token: str, path: str = DEFAULT_FILE, *, api: str | None = None,
                 log=print, delay: float = 5.0, retry_delay: float = 30.0, timeout: float = 30.0):
        self.repo = repo
        self.path = path
        self.api = (api or GITHUB_API).rstrip("/")
        self.log = log
        self.delay = delay                 # seconds to gather a burst of writes
        self.retry_delay = retry_delay     # wait after a failed upload
        self.timeout = timeout
        self._token = token                # never logged
        self._sha: str | None = None       # GitHub's id of the file version we last saw
        self._last_hash: str | None = None # hash of the database we last uploaded
        self._db_path: str | None = None
        self._lock = threading.Lock()      # one snapshot/upload at a time
        self._dirty = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.uploads = 0

    # -- HTTP ---------------------------------------------------------------
    def _request(self, method: str, url_path: str, body: dict | None = None,
                 accept: str = "application/vnd.github+json") -> tuple[int, bytes]:
        headers = {"Authorization": f"Bearer {self._token}", "Accept": accept,
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bdai-hub-backup"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.api + url_path, data=data, method=method, headers=headers)
        last_error = None
        for attempt in range(3):           # retry network hiccups, not HTTP answers
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as exc:
                return exc.code, exc.read()
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last_error = exc
                time.sleep(1.5 * (attempt + 1))
        raise BackupError(f"could not reach GitHub ({last_error})")

    @staticmethod
    def _message(payload: bytes) -> str:
        try:
            return json.loads(payload).get("message", "")
        except (ValueError, AttributeError):
            return ""

    def _contents_url(self) -> str:
        return f"/repos/{self.repo}/contents/{urllib.parse.quote(self.path)}"

    # -- start: check the repo and restore ----------------------------------
    def check_repo(self):
        status, payload = self._request("GET", f"/repos/{self.repo}")
        if status in (401, 403):
            raise BackupError(f"GitHub refused the token ({status} {self._message(payload)}). "
                              "Check BDAI_BACKUP_TOKEN.")
        if status == 404:
            raise BackupError(f"repo {self.repo} was not found, or the token cannot see it. "
                              "Check BDAI_BACKUP_REPO and the token's repository access.")
        if status != 200:
            raise BackupError(f"GitHub answered {status} {self._message(payload)}")
        if not json.loads(payload).get("private"):
            raise BackupError(f"repo {self.repo} is PUBLIC. The backup holds your accounts and "
                              "notes, so it must go to a private repo.")

    def restore(self, db_path: str) -> str:
        """Put the latest backup at `db_path`.  Returns a sentence for the log."""
        self.check_repo()
        status, payload = self._request("GET", self._contents_url())
        if status == 404:                  # no backup yet (or an empty repo): first run
            return "no backup yet, starting fresh"
        if status != 200:
            raise BackupError(f"could not read {self.path}: {status} {self._message(payload)}")
        meta = json.loads(payload)
        if isinstance(meta, list) or meta.get("type") != "file":
            raise BackupError(f"{self.path} in {self.repo} is not a file")
        self._sha = meta["sha"]
        status, packed = self._request("GET", self._contents_url(), accept="application/vnd.github.raw+json")
        if status != 200:
            raise BackupError(f"could not download {self.path}: {status} {self._message(packed)}")
        try:
            data = gzip.decompress(packed)
        except (OSError, EOFError) as exc:
            raise BackupError(f"{self.path} is not a gzip file ({exc})") from None
        self._install(db_path, data)
        self._last_hash = hashlib.sha256(data).hexdigest()
        return f"restored {self.path} ({len(data) / 1024:.0f} KB)"

    @staticmethod
    def _install(db_path: str, data: bytes):
        """Check the downloaded database, then swap it into place."""
        if not data.startswith(SQLITE_HEADER):
            raise BackupError("the backup is not an SQLite database")
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        tmp = db_path + ".restore"
        with open(tmp, "wb") as fh:
            fh.write(data)
        try:
            conn = sqlite3.connect(tmp)
            try:
                ok = conn.execute("PRAGMA quick_check").fetchone()[0]
            finally:
                conn.close()
        except sqlite3.DatabaseError as exc:
            ok = str(exc)
        if ok != "ok":
            os.remove(tmp)
            raise BackupError(f"the backup database is damaged ({ok})")
        if os.path.exists(db_path):        # keep what was here, just in case
            os.replace(db_path, db_path + ".before-restore")
        for extra in ("-wal", "-shm"):     # leftovers belong to the old file
            if os.path.exists(db_path + extra):
                os.remove(db_path + extra)
        os.replace(tmp, db_path)

    # -- change: snapshot and upload ----------------------------------------
    @staticmethod
    def snapshot(db_path: str) -> bytes:
        """A consistent copy of the live database, even while others write."""
        tmp = db_path + ".snapshot"
        src = sqlite3.connect(db_path)
        try:
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        try:
            with open(tmp, "rb") as fh:
                return fh.read()
        finally:
            os.remove(tmp)

    def backup_now(self) -> bool:
        """Upload the database if it changed.  Returns True if it uploaded."""
        if not self._db_path:
            return False
        with self._lock:
            data = self.snapshot(self._db_path)
            digest = hashlib.sha256(data).hexdigest()
            if digest == self._last_hash:
                return False
            packed = gzip.compress(data, mtime=0)
            if len(packed) > MAX_UPLOAD_BYTES:
                raise BackupError(f"the database is too big to back up this way "
                                  f"({len(packed) // (1024 * 1024)} MB compressed)")
            self._upload(packed)
            self._last_hash = digest
            self.uploads += 1
            self.log(f"  Backup: saved to GitHub ({len(packed) / 1024:.0f} KB)")
            return True

    def _upload(self, packed: bytes):
        body = {"message": f"BDAI Hub backup {time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime())} UTC",
                "content": base64.b64encode(packed).decode("ascii")}
        for attempt in range(2):
            if self._sha:
                body["sha"] = self._sha
            status, payload = self._request("PUT", self._contents_url(), body)
            if status in (200, 201):
                self._sha = json.loads(payload)["content"]["sha"]
                return
            if status in (409, 422) and attempt == 0:
                # Our sha is out of date (the file changed on GitHub): look it up and retry.
                status, meta = self._request("GET", self._contents_url())
                self._sha = json.loads(meta).get("sha") if status == 200 else None
                continue
            raise BackupError(f"upload refused: {status} {self._message(payload)}")

    # -- the worker thread --------------------------------------------------
    def start(self, db):
        """Watch `db` for writes and back it up in the background."""
        self._db_path = db.path
        db.on_change(self._dirty.set)
        self._dirty.set()                  # save whatever start-up changed
        self._thread = threading.Thread(target=self._run, name="bdai-backup", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            self._dirty.wait()
            if self._stop.wait(self.delay):     # gather a burst of writes
                break
            self._dirty.clear()
            try:
                self.backup_now()
            except Exception as exc:            # keep the worker alive
                self.log(f"  Backup FAILED: {exc} -- trying again in {self.retry_delay:.0f}s")
                self._dirty.set()
                self._stop.wait(self.retry_delay)

    def stop(self):
        """Stop the worker and upload one last time.  Call it on shutdown."""
        self._stop.set()
        self._dirty.set()
        if self._thread:
            self._thread.join(timeout=60)
        try:
            self.backup_now()
        except Exception as exc:
            self.log(f"  Backup FAILED on shutdown: {exc}")
