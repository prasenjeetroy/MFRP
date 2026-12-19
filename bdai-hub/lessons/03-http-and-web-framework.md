# HTTP and building a web framework

> What actually travels between browser and server, and how bdai/web/framework.py turns it into routes, handlers and middleware — the same ideas as Flask, Express and FastAPI.

On Mimo you write front-end code that calls APIs. This lesson shows what happens on the other side of that call. By the end you will be able to read `bdai/web/framework.py`, about 450 lines that do the core job of Flask.

## 1. HTTP is just text

When the browser asks for your profile, it opens a TCP connection and sends something like this:

```http
GET /api/auth/me HTTP/1.1
Host: localhost:8000
Cookie: bdai_session=Wq1x...
Accept: application/json
```

The server sends back:

```http
HTTP/1.1 200 OK
Content-Type: application/json
Content-Length: 87
X-Frame-Options: DENY

{"user": {"id": 1, "username": "demo", "display_name": "Demo Learner", "role": "admin"}}
```

Every request has three parts:

- a **request line**: method, path (with an optional `?query`) and HTTP version
- **headers**: `Name: value` pairs that carry metadata
- an optional **body**, such as the JSON you POST

Every response has a **status code**, headers and a body.

### Methods and status codes you must know

| Method | Meaning | Example in the Hub |
|---|---|---|
| GET | read; no side effects | `GET /api/notes` |
| POST | create, or run an action | `POST /api/ml/train` |
| PUT | replace/update | `PUT /api/notes/<int:id>` |
| DELETE | remove | `DELETE /api/tasks/<int:id>` |

| Code | Meaning | When the Hub sends it |
|---|---|---|
| 200 / 201 | OK / Created | success, new account |
| 400 | Bad Request | invalid JSON, a weak password |
| 401 | Unauthorized | not logged in |
| 403 | Forbidden | logged in but not allowed (admin pages) |
| 404 | Not Found | unknown route or record |
| 405 | Method Not Allowed | e.g. `DELETE /api/dashboard` |
| 409 | Conflict | username already taken |
| 415 | Unsupported Media Type | an API POST that is not JSON |
| 429 | Too Many Requests | the login rate limit was hit |
| 500 | Internal Server Error | a bug in our code |

You can watch these live in **System Monitor** ("Responses by status code").

## 2. From socket to `Request`

Python's standard library already parses HTTP. `http.server.BaseHTTPRequestHandler` reads the request line and headers. `ThreadingHTTPServer` runs each connection in its own thread, so one slow model training does not freeze everyone else.

`make_handler(app)` in `framework.py` connects that to our `App`:

```python
class Handler(BaseHTTPRequestHandler):
    def _dispatch(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:                       # refuse huge uploads: 413
            ...
        body = self.rfile.read(length) if length else b""
        req = Request(self.command, self.path, self.headers, body, self.client_address[0])
        self._send(app.handle(req), head=self.command == "HEAD")
    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _dispatch
```

`Request` adds conveniences: `req.query` (the parsed `?a=1&b=2`), `req.cookies`, `req.json()` and `req.json_object()`. `json_object()` raises a 400 if the body is not a JSON object.

## 3. Routing with regular expressions

Routes are written as patterns:

```python
@app.put("/api/notes/<int:note_id>", auth=True)
def update_note(req, note_id):
    ...
```

The `Route` class compiles each pattern into a regex once, at startup:

```text
"/api/notes/<int:id>"   →   ^/api/notes/(?P<id>-?\d+)$
```

The converter both validates and converts. `<int:id>` only matches digits, and the handler receives a real `int`. Available converters: `str` (anything except `/`), `int`, `slug` (lower-case letters, digits, `-` and `_`) and `path` (may contain `/`).

`find_route` tries each route in turn. If the path matches but the method does not, it answers **405** and lists the methods that *are* allowed, which is better than a confusing 404.

## 4. Handlers return data, the framework makes responses

A handler can return:

- a `dict` or `list`, which becomes JSON with status 200
- a tuple `(data, status)`, such as `({"note": ...}, 201)`
- `None`, which becomes an empty `204 No Content`
- a `Response`, for full control (status, headers, cookies)
- or raise `HTTPError(status, message)`, which becomes a JSON error

```python
@app.post("/api/notes", auth=True, summary="Create a note")
def create_note(req):
    b = req.json_object()
    note_id = db.execute(
        "INSERT INTO notes (user_id, title, body, ...) VALUES (?, ?, ?, ...)",
        (req.user["id"], _text(b.get("title"), "title", 120, True), ...))
    return {"note": get_note(req.user["id"], note_id)}, 201
```

`_text()` checks the type and length of a field and raises `HTTPError(400, ...)` when it is wrong. Because errors are exceptions, validation code stays flat: check, raise, carry on. FastAPI's `HTTPException` works the same way.

## 5. Middleware: the onion

Middleware is code that runs **around** every request. Each layer receives the request and a function `nxt` that calls the rest of the chain:

```python
def logging_middleware(req, nxt):
    start = time.perf_counter()
    resp = nxt(req)                         # everything inside the onion
    ms = (time.perf_counter() - start) * 1000
    print(f"{req.method} {req.path} -> {resp.status} ({ms:.1f} ms)")
    return resp
```

The Hub uses four layers, outermost first (see `bdai/api/__init__.py`):

```text
logging ─▶ security headers ─▶ CSRF check ─▶ auth ─▶ handler
   ◀────────────── response travels back out ◀──────────
```

`App.handle` builds the chain by wrapping from the inside out:

```python
chain = self._safe(endpoint)
for mw in reversed(self.middleware):
    chain = self._safe(_wrap(mw, chain))      # _wrap = lambda req: mw(req, chain)
```

Each layer is wrapped by `_safe`, which turns an exception into a JSON error response. So even a request rejected by the auth layer still passes back through the security-headers and logging layers. An early version did not do this, and rejected requests went out **without** security headers. Ordering bugs like that are a classic middleware mistake.

> **Express.js equivalent:** `app.use((req, res, next) => { ...; next(); })`. Same onion, callback style.

## 6. Static files and the single-page app

`app.static("/static", "static/")` serves CSS, JS and images. Static serving is a classic place for security holes, because a URL like `/static/../server.py` might read files outside the folder. `_file_response` blocks this by resolving the real path and checking that it is still inside the static directory:

```python
full = os.path.realpath(os.path.join(directory, rel))
if not (full == directory or full.startswith(directory + os.sep)):
    raise HTTPError(403, "Forbidden")
```

The test suite tries `..`, `%2e%2e` and `..%2f` and expects 403 every time.

`app.spa("static/index.html")` returns `index.html` for any unknown non-API path. The JavaScript router then reads the URL hash (`#/ml`) and shows the right app.

## 7. Persistence with SQLite

`bdai/web/db.py` wraps `sqlite3`:

- **Migrations**: a numbered list of SQL scripts, `MIGRATIONS`. Each one runs once, in its own transaction, and the `schema_version` table records how far the database has got. Upgrading an old database applies only the new scripts.
- **Parameterised queries, always.** `db.one("SELECT * FROM users WHERE username = ?", (name,))`. Never use an f-string to put input into SQL. That is how SQL injection happens.
- An `RLock`, because several server threads share one connection.
- `row_factory = sqlite3.Row`, and `query()` / `one()` turn rows into dicts, so handlers can return rows directly as JSON.

## 8. Try it

1. Open **API Explorer**, pick `GET /api/system/stats` and press Send. Look at the raw JSON.
2. Send `DELETE /api/dashboard` and note the 405 message.
3. In your browser's developer tools (F12 → Network), click around the Hub and inspect the request headers, cookies and response headers.
4. From a terminal (with the server running):

```bash
curl -i http://localhost:8000/api/system/health
curl -i http://localhost:8000/api/notes          # 401: no cookie
```

## Exercises

1. Add a route `GET /api/hello/<str:name>` that returns `{"greeting": "Hello, <name>"}`. Put it in a new module `bdai/api/hello_api.py` and register it in `bdai/api/__init__.py`.
2. Write a middleware that adds an `X-Response-Time` header to every response.
3. Read `Route.match`. What happens to `/api/notes/abc`, and why is that not a 500?

## Mapping to real frameworks

| Concept | BDAI Hub | Flask | FastAPI | Express |
|---|---|---|---|---|
| route | `@app.get("/x/<int:id>")` | `@app.get("/x/<int:id>")` | `@app.get("/x/{id}")` | `app.get("/x/:id", ...)` |
| JSON body | `req.json_object()` | `request.get_json()` | typed parameter | `req.body` |
| error | `raise HTTPError(404)` | `abort(404)` | `raise HTTPException(404)` | `res.status(404)` |
| middleware | `app.use(fn)` | `before_request` / WSGI | `@app.middleware("http")` | `app.use(fn)` |
