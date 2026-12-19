/**
 * core/router.js -- A hash-based router for our single-page app (SPA).
 *
 * URLs look like  http://localhost:8000/#/ml  or  #/learn/03-http.
 * Changing the part after # does NOT reload the page; the browser fires a
 * "hashchange" event and we swap the view ourselves.  React Router, Vue
 * Router etc. do the same thing (usually with the History API instead).
 *
 * Routes are patterns like "/learn/:slug"; matching params are passed to
 * the handler: { slug: "03-http" }.
 */

export class Router {
  constructor() {
    this.routes = [];
    this.notFound = null;
    this.before = null;
    window.addEventListener("hashchange", () => this.resolve());
  }

  on(pattern, handler) {
    const keys = [];
    const regex = new RegExp(
      "^" + pattern.replace(/\//g, "\\/").replace(/:(\w+)/g, (_, key) => {
        keys.push(key);
        return "([^/]+)";
      }) + "\\/?$");
    this.routes.push({ pattern, regex, keys, handler });
    return this;
  }

  current() {
    return decodeURI(location.hash.slice(1) || "/");
  }

  go(path) {
    if (this.current() === path) this.resolve();
    else location.hash = path;
  }

  async resolve() {
    const path = this.current();
    for (const route of this.routes) {
      const m = path.match(route.regex);
      if (!m) continue;
      const params = Object.fromEntries(route.keys.map((k, i) => [k, decodeURIComponent(m[i + 1])]));
      if (this.before && (await this.before(path, route)) === false) return;
      return route.handler(params, path);
    }
    this.notFound?.(path);
  }
}
