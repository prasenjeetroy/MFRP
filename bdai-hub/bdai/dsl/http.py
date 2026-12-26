"""
bdai.dsl.http -- `requests` for BDAI Script: web requests, as in Python.

    r = requests.get("https://api.example.com/users", {params: {page: 2}})
    print(r.status_code, r.json()["name"])
    requests.post(url, {json: {name: "Asha"}, headers: {"X-Token": "..."}})

Scripts run ON THE SERVER, so a request leaves from the server, not from the
person's browser.  That is dangerous without care: a script could ask for
http://localhost/... or a cloud provider's metadata address (169.254.169.254)
and read things only the server can see.  This is called SSRF (server-side
request forgery).  So, by default:

  * only http:// and https:// URLs, on any port;
  * the host name is looked up ONCE, every address it gives must be a public
    internet address (not loopback, private, link-local, multicast or
    reserved), and the connection goes to the address that was checked --
    so the name can't switch to a private address between the check and the
    connection (DNS rebinding).  HTTPS still checks the certificate against
    the real host name;
  * redirects are followed by hand (at most 5), and each new URL is checked
    the same way;
  * at most 20 requests per run, 10 seconds each, 20 seconds in all, and
    1 MB per response.  No proxy is used.

The terminal runner (python -m bdai.dsl) runs on your own computer, so there
it can reach local addresses too (allow_private=True).
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import time
import urllib.parse

from .errors import DSLRuntimeError

MAX_REDIRECTS = 5
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
OPTIONS = ("params", "headers", "json", "data", "timeout")
USER_AGENT = "BDAI-Script/1.0"


def _fail(message, kind="ConnectionError"):
    raise DSLRuntimeError(message, error_type=kind)


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped                      # ::ffff:127.0.0.1 is 127.0.0.1
    return ip.is_global and not ip.is_multicast


class Response:
    """What requests.get(...) gives back: r.status_code, r.ok, r.text, r.json(), ..."""

    dsl_type = "response"
    FIELDS = ("status_code", "ok", "reason", "text", "headers", "url", "elapsed_ms")
    METHODS = ("json", "raise_for_status")

    def __init__(self, status_code, reason, headers, body: bytes, url, elapsed_ms):
        self.status_code = status_code
        self.reason = reason
        self.headers = headers
        self.body = body
        self.url = url
        self.elapsed_ms = elapsed_ms

    @property
    def ok(self) -> bool:
        return self.status_code < 400

    @property
    def text(self) -> str:
        charset = "utf-8"
        for part in self.headers.get("Content-Type", "").split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.lower() == "charset" and value:
                charset = value.strip('"')
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")

    def json(self):
        try:
            from .datatypes import DSLDict
            return json.loads(self.text, object_pairs_hook=DSLDict)   # quoted keys: data["name"]
        except ValueError:
            snippet = self.text[:60].replace("\n", " ")
            raise DSLRuntimeError(f"The response is not JSON (it starts: {snippet!r})",
                                  error_type="ValueError") from None

    def raise_for_status(self):
        if not self.ok:
            raise DSLRuntimeError(f"{self.status_code} {self.reason} for {self.url}",
                                  error_type="HTTPError")
        return None

    # -- how scripts see it --------------------------------------------------
    @property
    def dsl_fields(self):
        return list(self.FIELDS) + list(self.METHODS)

    def dsl_member(self, name):
        if name in self.FIELDS:
            return getattr(self, name)
        if name in self.METHODS:
            from .interpreter import Builtin       # local import avoids a cycle
            fn = getattr(self, name)
            return Builtin(f"response.{name}", lambda interp, args, node: fn(), "", 0, 0, "method")
        raise KeyError(name)

    def dsl_str(self, nested=False):
        return f"<Response [{self.status_code}]>"


class HttpClient:
    def __init__(self, allow_private: bool = False, max_requests: int = 20,
                 timeout: float = 10.0, total_seconds: float = 20.0,
                 max_bytes: int = 1_000_000, enabled: bool = True):
        self.allow_private = allow_private
        self.max_requests = max_requests
        self.timeout = timeout
        self.total_seconds = total_seconds
        self.max_bytes = max_bytes
        self.enabled = enabled
        self.reset()

    def reset(self):
        """A new run: the limits count from zero."""
        self.count = 0
        self.spent = 0.0

    # -- the request ------------------------------------------------------------
    def request(self, method: str, url, options=None) -> Response:
        if not self.enabled:
            _fail("Web requests are turned off on this server")
        if not isinstance(url, str):
            _fail(f"The URL must be text, got {type(url).__name__}", "TypeError")
        options = options or {}
        if not isinstance(options, dict):
            _fail('The options are a dict, e.g. {params: {q: "cats"}, headers: {...}}', "TypeError")
        from .datatypes import py_keys
        options = py_keys(options)
        unknown = [k for k in options if k not in OPTIONS]
        if unknown:
            _fail(f"Unknown option '{unknown[0]}'; the options are: {', '.join(OPTIONS)}", "ValueError")
        if "json" in options and "data" in options:
            _fail("Give json or data, not both", "ValueError")
        timeout = options.get("timeout", self.timeout)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            _fail("timeout is a number of seconds, more than 0", "ValueError")
        timeout = min(float(timeout), self.timeout)

        url = self._with_params(url, options.get("params"))
        headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
        for key, value in (options.get("headers") or {}).items():
            if not isinstance(value, (str, int, float)) or "\n" in str(value) or "\r" in str(value):
                _fail(f"Header '{key}' must be one line of text", "ValueError")
            headers[str(key)] = str(value)
        body = None
        if "json" in options:
            body = json.dumps(_plain(options["json"])).encode()
            headers.setdefault("Content-Type", "application/json")
        elif "data" in options:
            data = options["data"]
            if isinstance(data, dict):
                body = urllib.parse.urlencode({k: _form_value(v) for k, v in data.items()}).encode()
                headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
            elif isinstance(data, str):
                body = data.encode()
                headers.setdefault("Content-Type", "text/plain; charset=utf-8")
            else:
                _fail("data is a dict (sent as a form) or text", "TypeError")

        for _ in range(MAX_REDIRECTS + 1):
            response = self._send(method, url, headers, body, timeout)
            location = response.headers.get("Location")
            if response.status_code in (301, 302, 303, 307, 308) and location:
                url = urllib.parse.urljoin(url, location)
                if response.status_code in (301, 302, 303) and method not in ("GET", "HEAD"):
                    method, body = "GET", None          # as browsers and Python's requests do
                    headers.pop("Content-Type", None)
                continue
            return response
        _fail(f"Too many redirects (more than {MAX_REDIRECTS})")

    def _with_params(self, url, params):
        if params is None:
            return url
        if not isinstance(params, dict):
            _fail("params is a dict, e.g. {params: {q: \"cats\", page: 2}}", "TypeError")
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.urlencode({k: _form_value(v) for k, v in params.items()})
        joined = f"{parts.query}&{query}" if parts.query else query
        return urllib.parse.urlunsplit(parts._replace(query=joined))

    def _address(self, host: str, port: int) -> str:
        """Look the host up once; every address must be allowed.  Gives the one to use."""
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError):
            _fail(f"Can't find the server '{host}'")
        addresses = [info[4][0] for info in infos]
        if not addresses:
            _fail(f"Can't find the server '{host}'")
        if not self.allow_private:
            for address in addresses:
                if not _is_public(address):
                    where = f"'{host}'" + ("" if address == host.strip("[]") else f" ({address})")
                    _fail(f"{where} is a private or local address; scripts run on the "
                          "server, so they may only reach public internet addresses")
        return addresses[0]

    def _send(self, method, url, headers, body, timeout) -> Response:
        if self.count >= self.max_requests:
            _fail(f"Too many web requests (at most {self.max_requests} per run)")
        left = self.total_seconds - self.spent
        if left <= 0:
            _fail(f"The web requests took too long ({self.total_seconds:g} s in all per run)",
                  "TimeoutError")
        self.count += 1
        parts = urllib.parse.urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            _fail(f"Only http:// and https:// URLs work, not {url!r}", "ValueError")
        if not parts.hostname or parts.username or parts.password:
            _fail(f"That URL has no host (or has a password in it): {url!r}", "ValueError")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError:
            _fail(f"Bad port in {url!r}", "ValueError")
        host = parts.hostname
        address = self._address(host, port)
        path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
        timeout = min(timeout, left)
        started = time.perf_counter()
        conn = _connection(scheme, host, port, address, timeout)
        try:
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            default_port = 443 if scheme == "https" else 80
            conn.putheader("Host", host if port == default_port else f"{host}:{port}")
            sent = {k.lower() for k in headers}
            for key, value in headers.items():
                conn.putheader(key, value)
            if body is not None and "content-length" not in sent:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            raw = conn.getresponse()
            data = b"" if method == "HEAD" else raw.read(self.max_bytes + 1)
            if len(data) > self.max_bytes:
                _fail(f"The response is too big (more than {self.max_bytes // 1_000_000} MB)", "ValueError")
            reply_headers = {}
            for key, value in raw.getheaders():
                reply_headers[key] = f"{reply_headers[key]}, {value}" if key in reply_headers else value
            return Response(raw.status, raw.reason, _Headers(reply_headers), data, url,
                            round((time.perf_counter() - started) * 1000, 1))
        except socket.timeout:
            _fail(f"{url} didn't answer in {timeout:g} s", "TimeoutError")
        except ssl.SSLError as exc:
            _fail(f"Secure connection to {host} failed: {exc.reason or exc}")
        except (OSError, http.client.HTTPException) as exc:
            _fail(f"Couldn't connect to {host}: {exc}")
        finally:
            conn.close()
            self.spent += time.perf_counter() - started


class _Headers(dict):
    """Response headers: r.headers["content-type"] finds Content-Type too."""

    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == str(key).lower():
                return v
        return default

    def __getitem__(self, key):
        value = self.get(key)
        if value is None:
            raise KeyError(key)
        return value

    def __contains__(self, key):
        return self.get(key) is not None


def _connection(scheme, host, port, address, timeout):
    """A connection to `address` (already checked) that still speaks to `host`:
    the Host header and, for HTTPS, the certificate check use the real name."""
    if scheme == "https":
        context = ssl.create_default_context()

        class Pinned(http.client.HTTPSConnection):
            def connect(self):
                sock = socket.create_connection((address, port), timeout)
                self.sock = context.wrap_socket(sock, server_hostname=host)
        return Pinned(host, port, timeout=timeout, context=context)

    class PinnedHttp(http.client.HTTPConnection):
        def connect(self):
            self.sock = socket.create_connection((address, port), timeout)
    return PinnedHttp(host, port, timeout=timeout)


def _plain(value):
    """A script value as JSON can hold it (sets become lists)."""
    from .datatypes import DSLSet, Matrix
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, DSLSet):
        return [_plain(v) for v in value.values()]
    if isinstance(value, Matrix):
        return [list(row) for row in value.rows]
    _fail(f"Can't send a {type(value).__name__} as JSON", "TypeError")


def _form_value(value):
    if value is True or value is False:
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (str, int, float)):
        return value
    _fail("Form and params values are text or numbers", "TypeError")
