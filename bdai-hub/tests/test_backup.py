"""
tests/test_backup.py -- the GitHub backup, tested against LocalGitHub.

LocalGitHub is a small HTTP server on this computer that answers the three
GitHub API requests the backup makes, in the same format as api.github.com.
The tests run offline, never touch a real repository, and can check
exactly what was uploaded.
"""

import base64
import gzip
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bdai.web.backup import BackupError, GitHubBackup, backup_settings
from bdai.web.db import Database

TOKEN = "test-token-123"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LocalGitHub:
    """A local test version of api.github.com: one repo, files kept in memory."""

    def __init__(self, private=True):
        self.private = private
        self.files = {}          # path -> (sha, bytes)
        self.puts = 0
        github = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, status, body, ctype="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def authorised(self):
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    self.send(401, {"message": "Bad credentials"})
                    return False
                return True

            def do_GET(self):
                if not self.authorised():
                    return
                path = self.path.split("?")[0]
                if path == "/repos/me/data":
                    return self.send(200, {"full_name": "me/data", "private": github.private})
                prefix = "/repos/me/data/contents/"
                if path.startswith(prefix):
                    name = urllib.parse.unquote(path[len(prefix):])
                    if name not in github.files:
                        return self.send(404, {"message": "Not Found"})
                    sha, data = github.files[name]
                    if "raw" in self.headers.get("Accept", ""):
                        return self.send(200, data, "application/vnd.github.raw+json")
                    return self.send(200, {"type": "file", "sha": sha, "encoding": "base64",
                                           "content": base64.b64encode(data).decode()})
                self.send(404, {"message": "Not Found"})

            def do_PUT(self):
                if not self.authorised():
                    return
                name = urllib.parse.unquote(self.path[len("/repos/me/data/contents/"):])
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                current = github.files.get(name)
                if current and body.get("sha") != current[0]:
                    return self.send(409, {"message": "sha does not match"})
                data = base64.b64decode(body["content"])
                sha = hashlib.sha1(data).hexdigest()
                github.files[name] = (sha, data)
                github.puts += 1
                self.send(201 if not current else 200, {"content": {"sha": sha}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def database_bytes(self, name="bdai.sqlite3.gz"):
        return gzip.decompress(self.files[name][1])


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.github = LocalGitHub()
        self.dir = tempfile.mkdtemp()
        self.logs = []

    def tearDown(self):
        self.github.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, token=TOKEN, **kw):
        return GitHubBackup("me/data", token, api=self.github.url, log=self.logs.append,
                            delay=0.05, retry_delay=0.05, **kw)

    def db_path(self, name="hub.sqlite3"):
        return os.path.join(self.dir, name)

    def test_first_run_starts_fresh_then_uploads(self):
        b = self.make()
        self.assertIn("starting fresh", b.restore(self.db_path()))
        db = Database(self.db_path())
        b._db_path = db.path
        self.assertTrue(b.backup_now())
        self.assertEqual(self.github.puts, 1)
        self.assertTrue(self.github.database_bytes().startswith(b"SQLite format 3"))
        db.close()

    def test_unchanged_database_is_not_uploaded_twice(self):
        b = self.make()
        b.restore(self.db_path())
        db = Database(self.db_path())
        b._db_path = db.path
        b.backup_now()
        self.assertFalse(b.backup_now())
        self.assertEqual(self.github.puts, 1)
        db.execute("INSERT INTO activity (user_id, kind, detail, created_at) VALUES (NULL, 'x', 'y', 0)")
        self.assertTrue(b.backup_now())
        self.assertEqual(self.github.puts, 2)
        db.close()

    def test_restore_brings_the_data_back(self):
        b = self.make()
        b.restore(self.db_path("one.sqlite3"))
        db = Database(self.db_path("one.sqlite3"))
        b._db_path = db.path
        db.execute("INSERT INTO users (username, display_name, password_hash, role, created_at) "
                   "VALUES ('ada', 'Ada', 'h', 'admin', 0)")
        b.backup_now()
        db.close()
        # A brand-new machine: a different (empty) path, like Render after a sleep.
        b2 = self.make()
        self.assertIn("restored", b2.restore(self.db_path("two.sqlite3")))
        db2 = Database(self.db_path("two.sqlite3"))
        self.assertEqual(db2.scalar("SELECT username FROM users"), "ada")
        # The next upload must update the same file (it knows the sha).
        b2._db_path = db2.path
        db2.execute("UPDATE users SET display_name = 'Ada L.'")
        self.assertTrue(b2.backup_now())
        db2.close()

    def test_restore_keeps_the_old_local_file(self):
        self.make().restore(self.db_path())
        db = Database(self.db_path())
        b = self.make()
        b._db_path = db.path
        b.backup_now()
        db.close()
        local = self.db_path("local.sqlite3")
        Database(local).close()
        self.make().restore(local)
        self.assertTrue(os.path.exists(local + ".before-restore"))

    def test_worker_backs_up_after_a_write_and_on_stop(self):
        self.make().restore(self.db_path())
        db = Database(self.db_path())
        b = self.make()
        b.start(db)
        deadline = time.time() + 5
        while self.github.puts < 1 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.github.puts, 1)          # the start-up save
        db.execute("INSERT INTO activity (user_id, kind, detail, created_at) VALUES (NULL, 'a', 'b', 0)")
        deadline = time.time() + 5
        while self.github.puts < 2 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.github.puts, 2)
        b.stop()                                      # nothing new: no extra upload
        self.assertEqual(self.github.puts, 2)
        db.close()

    def test_stop_uploads_pending_changes(self):
        db = Database(self.db_path())
        b = GitHubBackup("me/data", TOKEN, api=self.github.url, log=self.logs.append, delay=60)
        b.start(db)                                   # long delay: the worker won't upload
        db.execute("INSERT INTO activity (user_id, kind, detail, created_at) VALUES (NULL, 'a', 'b', 0)")
        b.stop()
        self.assertEqual(self.github.puts, 1)
        with tempfile.NamedTemporaryFile(suffix=".sqlite3", dir=self.dir, delete=False) as fh:
            fh.write(self.github.database_bytes())
        self.assertEqual(Database(fh.name).scalar("SELECT kind FROM activity"), "a")

    def test_someone_else_changed_the_file(self):
        self.make().restore(self.db_path())
        db = Database(self.db_path())
        b = self.make()
        b._db_path = db.path
        b.backup_now()
        # Another copy of the app uploads meanwhile: our sha is now stale.
        sha, data = self.github.files["bdai.sqlite3.gz"]
        self.github.files["bdai.sqlite3.gz"] = ("other-sha", data)
        db.execute("INSERT INTO activity (user_id, kind, detail, created_at) VALUES (NULL, 'a', 'b', 0)")
        self.assertTrue(b.backup_now())
        db.close()

    def test_bad_token_is_refused_clearly(self):
        with self.assertRaisesRegex(BackupError, "BDAI_BACKUP_TOKEN"):
            self.make(token="wrong").restore(self.db_path())

    def test_public_repo_is_refused(self):
        self.github.private = False
        with self.assertRaisesRegex(BackupError, "PUBLIC"):
            self.make().restore(self.db_path())

    def test_missing_repo_is_refused(self):
        b = GitHubBackup("me/other", TOKEN, api=self.github.url, log=self.logs.append)
        with self.assertRaisesRegex(BackupError, "not found"):
            b.restore(self.db_path())

    def test_damaged_backup_is_not_installed(self):
        self.github.files["bdai.sqlite3.gz"] = ("s", gzip.compress(b"SQLite format 3\x00" + b"\x00" * 50))
        with self.assertRaises(BackupError):
            self.make().restore(self.db_path())
        self.assertFalse(os.path.exists(self.db_path()))

    def test_token_never_logged(self):
        self.make().restore(self.db_path())
        db = Database(self.db_path())
        b = self.make()
        b._db_path = db.path
        b.backup_now()
        db.close()
        self.assertTrue(self.logs)
        self.assertFalse(any(TOKEN in line for line in self.logs))


class SettingsTests(unittest.TestCase):
    def test_off_by_default(self):
        self.assertIsNone(backup_settings({}))

    def test_both_needed(self):
        with self.assertRaises(SystemExit):
            backup_settings({"BDAI_BACKUP_REPO": "me/data"})
        with self.assertRaises(SystemExit):
            backup_settings({"BDAI_BACKUP_TOKEN": "x"})

    def test_repo_forms(self):
        cfg = backup_settings({"BDAI_BACKUP_REPO": "https://github.com/me/data/", "BDAI_BACKUP_TOKEN": " t "})
        self.assertEqual((cfg["repo"], cfg["token"], cfg["path"]), ("me/data", "t", "bdai.sqlite3.gz"))
        with self.assertRaises(SystemExit):
            backup_settings({"BDAI_BACKUP_REPO": "not a repo", "BDAI_BACKUP_TOKEN": "t"})


class DatabaseListenerTests(unittest.TestCase):
    def test_writes_notify_listeners(self):
        db = Database(":memory:")
        calls = []
        db.on_change(lambda: calls.append(1))
        db.execute("INSERT INTO activity (user_id, kind, detail, created_at) VALUES (NULL, 'a', 'b', 0)")
        with db.transaction() as conn:
            conn.execute("DELETE FROM activity")
        self.assertEqual(len(calls), 2)
        db.query("SELECT * FROM activity")            # reads don't count
        self.assertEqual(len(calls), 2)


class ServerShutdownTests(unittest.TestCase):
    """The real server.py: restore at start, upload on SIGTERM (how Render stops apps)."""

    def test_sigterm_saves_the_last_changes(self):
        github = LocalGitHub()
        tmp = tempfile.mkdtemp()
        try:
            script = (
                "import sys, runpy\n"
                f"sys.path.insert(0, {HERE!r})\n"
                "from bdai.web import backup\n"
                f"backup.GITHUB_API = {github.url!r}\n"
                f"sys.argv = ['server.py', '--port', '0', '--quiet', '--db', {os.path.join(tmp, 'h.sqlite3')!r}]\n"
                f"runpy.run_path({os.path.join(HERE, 'server.py')!r}, run_name='__main__')\n"
            )
            env = {**os.environ, "BDAI_BACKUP_REPO": "me/data", "BDAI_BACKUP_TOKEN": TOKEN,
                   "BDAI_ADMIN_USER": "owner", "BDAI_ADMIN_PASSWORD": "long password 2026"}
            env.pop("PORT", None)
            env.pop("BDAI_PORT", None)
            proc = subprocess.Popen([sys.executable, "-u", "-c", script], env=env, cwd=tmp,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            lines = []
            for line in proc.stdout:
                lines.append(line)
                if "Stop     :" in line:
                    break
            out = "".join(lines)
            self.assertIn("Backup   : me/data -- no backup yet, starting fresh", out)
            proc.send_signal(signal.SIGTERM)
            rest, _ = proc.communicate(timeout=30)
            out += rest
            self.assertEqual(proc.returncode, 0, out)
            self.assertNotIn(TOKEN, out)
            self.assertGreaterEqual(github.puts, 1, out)
            restored = os.path.join(tmp, "check.sqlite3")
            with open(restored, "wb") as fh:
                fh.write(github.database_bytes())
            self.assertEqual(Database(restored).scalar("SELECT username FROM users"), "owner")
        finally:
            github.close()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
