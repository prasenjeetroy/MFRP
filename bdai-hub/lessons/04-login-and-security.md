# The login system and web security

> How the Hub stores passwords, keeps you logged in and defends against brute force, CSRF, XSS, clickjacking, SQL injection and path traversal — read alongside bdai/web/security.py.

Logins are the part of a web app where small mistakes do the most harm. This lesson walks through every security decision in the Hub, explains which attack it stops, and shows the code that does it.

## 1. Never store passwords

If your database leaks (and many do), it must not reveal passwords. People reuse them, so one leak puts their email and bank accounts at risk too.

**Wrong:** store `password` → plain text.
**Still wrong:** store `sha256(password)` → a GPU computes billions of SHA-256 hashes per second, and precomputed "rainbow tables" crack common passwords instantly.

**Right:** a **slow, salted** key-derivation function.

```python
def hash_password(password, iterations=240_000):
    salt = secrets.token_bytes(16)                         # unique per user
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${b64(salt)}${b64(digest)}"
```

- **Salt** (16 random bytes): two users with the password `hunter22` get completely different hashes, so rainbow tables are useless.
- **240,000 iterations**: one hash takes about 0.1–0.3 s for us, but every guess costs an attacker the same. That turns billions of guesses per second into a few thousand.
- **The stored string records its own algorithm and iteration count**, so we can raise the count later without breaking old accounts.

Production alternatives: **argon2id** (current best practice), **bcrypt** or **scrypt**. Django uses PBKDF2 by default, just like this code.

### Verifying

```python
def verify_password(password, stored):
    algorithm, iterations, salt_b64, hash_b64 = stored.split("$")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), b64decode(salt_b64), int(iterations))
    return hmac.compare_digest(digest, b64decode(hash_b64))
```

`hmac.compare_digest` takes the same time whether the first byte or the last byte differs. A normal `==` stops at the first difference, and measuring that tiny time difference can leak information. That is called a *timing attack*.

### Don't reveal which part was wrong

Look at `login()` in `bdai/api/auth_api.py`:

```python
user = db.one("SELECT * FROM users WHERE username = ?", (username,))
ok = verify_password(password, user["password_hash"] if user else _DUMMY_HASH)
if not (user and ok):
    raise HTTPError(401, "Invalid username or password")   # never say which one!
```

Two details matter here:

1. The message is the same whether the username exists or not. Otherwise attackers could find out who has an account (*user enumeration*).
2. When the user does **not** exist, we still hash the password against a dummy hash. Without that, "unknown user" answers in 1 ms and "wrong password" in 200 ms, and the difference reveals who has an account.

### Password rules

`password_problems()` requires 8–128 characters, at least one letter and one digit, and rejects a few notorious passwords. Modern guidance (NIST SP 800-63B) prefers **length** and **checking against breached-password lists** over complex composition rules.

## 2. Sessions: staying logged in

HTTP is stateless: each request stands alone. After login, the server needs a way to recognise you on later requests.

```python
token = secrets.token_urlsafe(32)                # 256 random bits
db.execute("INSERT INTO sessions (token_hash, user_id, expires_at, ...) VALUES (?, ?, ?, ...)",
           (sha256(token), user_id, now + 7 * 24 * 3600, ...))
resp.set_cookie("bdai_session", token, max_age=SESSION_TTL)   # HttpOnly; SameSite=Lax
```

- `secrets` (not `random`!) gives cryptographically secure randomness, so the token cannot be guessed.
- The database stores only the **SHA-256 of the token**. A leaked sessions table cannot be used to log in. A fast hash is fine here, because the token is already 256 random bits and cannot be brute-forced.
- Sessions **expire** after 7 days, and expired rows are deleted when someone tries to use them.
- **Profile → Sessions** lists your devices, and "Sign out everywhere else" calls `destroy_all_for(user_id, except_token)`.

### Cookie flags

```http
Set-Cookie: bdai_session=Wq1x...; Path=/; SameSite=Lax; Max-Age=604800; HttpOnly
```

| Flag | Protects against |
|---|---|
| `HttpOnly` | JavaScript cannot read the cookie, so an XSS bug cannot steal the session |
| `SameSite=Lax` | the browser does not send it on cross-site POSTs (CSRF) |
| `Secure` | sent only over HTTPS; enable it with `--secure-cookies` behind TLS |

### Sessions vs JWT

Many tutorials use **JWTs** (signed tokens that the server does not store). They avoid a database lookup, but they are hard to revoke: "log out everywhere" needs a blocklist anyway. Server-side sessions, as used here, are simpler and safer for a typical web app. JWTs are a better fit for service-to-service APIs.

## 3. Authorisation: who may do what

*Authentication* = who are you? *Authorisation* = what may you do?

Routes declare their needs:

```python
@app.get("/api/notes", auth=True)
@app.get("/api/admin/users", auth=True, admin=True)
```

`auth_middleware` enforces them in one place, so a handler cannot forget to check. **The first account created becomes admin.** That is a convenient bootstrap rule; you can see it in `register_user`.

### IDOR: the most common real-world bug

*Insecure Direct Object Reference*: user A requests `/api/notes/42`, and note 42 belongs to user B. Every query in `productivity_api.py` includes the owner:

```python
db.one("SELECT * FROM notes WHERE id = ? AND user_id = ?", (note_id, req.user["id"]))
```

If the note belongs to someone else, the answer is 404. We answer 404 rather than 403 so we do not even confirm that the note exists.

## 4. Rate limiting: stop brute force

```python
login_limiter = RateLimiter(limit=5, window=300)        # 5 failures per 5 minutes
key = f"{client_ip}:{username.lower()}"
```

`RateLimiter` keeps a `deque` of timestamps for each key, a *sliding window*. A successful login clears the key. Registration has its own limit (10 per hour per IP). The test suite checks that the 6th wrong password gets **429**.

In production you would keep these counters in Redis so that every server process shares them.

## 5. CSRF: cross-site request forgery

An evil website could contain `<form action="http://localhost:8000/api/notes" method="post">` and submit it automatically. Your browser would attach your cookie. The defence has two layers:

1. `SameSite=Lax` cookies are not sent on cross-site POSTs.
2. `csrf_middleware` requires API writes to use `Content-Type: application/json`, or the `X-Requested-With: fetch` header for requests with no body. An HTML form cannot set either of those. A cross-site `fetch()` that tries needs a CORS preflight, which this server never approves.

```python
if req.body and req.content_type != "application/json":
    raise HTTPError(415, "API requests must use Content-Type: application/json")
```

The frontend's `static/js/core/api.js` always sends both headers.

## 6. XSS: cross-site scripting

If user text is inserted as HTML, a note titled `<img src=x onerror=stealCookies()>` would run code in other people's browsers. The defences:

- **Build the DOM, don't concatenate HTML.** `h("h3", {}, note.title)` in `static/js/core/dom.js` creates a *text node*, which can never be parsed as HTML.
- When HTML is unavoidable (Markdown, syntax highlighting), everything goes through `escapeHtml()` first, and link URLs are checked by `safeUrl()`, which rejects `javascript:` URLs.
- **Content-Security-Policy** `script-src 'self'`: even if markup got in, the browser refuses inline scripts and scripts from other origins.

## 7. The security headers

`security_headers_middleware` adds these to every response:

```http
X-Content-Type-Options: nosniff      # don't guess MIME types
X-Frame-Options: DENY                # can't be put in an <iframe> (clickjacking)
Referrer-Policy: same-origin
Content-Security-Policy: default-src 'self'; script-src 'self'; ...
Cache-Control: no-store              # (API only) don't cache private data
```

## 8. SQL injection and path traversal

```python
# NEVER:
db.query(f"SELECT * FROM users WHERE username = '{username}'")   # username = "' OR 1=1 --"
# ALWAYS:
db.query("SELECT * FROM users WHERE username = ?", (username,))
```

Every query in the Hub uses `?` placeholders. The path-traversal check for static files is covered in lesson 3.

## 9. The frontend side of login

`static/js/apps/auth.js` renders the login and register forms. After a successful `POST /api/auth/login`, the browser stores the cookie by itself; JavaScript never sees the token. `api.js` notifies `onUnauthorized` listeners whenever any call returns **401**, and `main.js` then shows the login page again. That is how an expired session is handled smoothly.

## Checklist for your own apps

- [ ] Passwords hashed with argon2/bcrypt/PBKDF2 + salt
- [ ] Generic login error messages, constant-time compare
- [ ] Session cookie: HttpOnly, SameSite, Secure in production
- [ ] Rate-limit login and registration
- [ ] Every query parameterised
- [ ] Every record lookup includes the owner (`AND user_id = ?`)
- [ ] User text rendered as text, never with `innerHTML`
- [ ] CSP and security headers
- [ ] HTTPS in production

## Exercises

1. In **Profile**, change your password. Then read `change_password` in `auth_api.py`. Why does it sign out your *other* sessions?
2. Use the browser developer tools to try reading `document.cookie`. Why is `bdai_session` missing?
3. Add an `account_locked_until` column with a new migration, and lock an account after 20 failed attempts in total.
