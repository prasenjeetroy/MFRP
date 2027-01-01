/**
 * core/api.js -- Talking to the Python server with fetch().
 *
 * Every request:
 *   - sends/receives JSON
 *   - includes the session cookie automatically (same origin)
 *   - adds X-Requested-With: fetch  (our CSRF check requires it)
 *   - turns HTTP errors into thrown ApiError objects, so callers can write
 *       try { await api.post(...) } catch (err) { toast(err.message) }
 */

export class ApiError extends Error {
  constructor(status, message, details) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

const listeners = new Set();
/** Subscribe to 401 responses (the shell uses this to show the login page). */
export function onUnauthorized(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

async function request(method, path, body) {
  const options = {
    method,
    headers: { "X-Requested-With": "fetch", Accept: "application/json" },
    credentials: "same-origin",
  };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is server.py running?");
  }
  const type = response.headers.get("Content-Type") || "";
  const data = type.includes("application/json") ? await response.json()
    : response.status === 204 ? null : await response.text();
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/api/auth/")) listeners.forEach((fn) => fn());
    const message = (data && data.error) || `${response.status} ${response.statusText}`;
    throw new ApiError(response.status, message, data && data.details);
  }
  return data;
}

export const api = {
  get: (path) => request("GET", path),
  post: (path, body = {}) => request("POST", path, body),
  put: (path, body = {}) => request("PUT", path, body),
  del: (path) => request("DELETE", path),
  raw: request,
};
