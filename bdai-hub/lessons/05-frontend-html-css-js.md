# The frontend: HTML, CSS and JavaScript without a framework

> How the Hub's single-page app is built from plain web standards — semantic HTML, CSS variables and grid, ES modules, fetch, a router, a tiny createElement and canvas charts. Everything React does for you, done by hand once.

You are learning full-stack development on Mimo. Frameworks like React come and go, but the platform underneath (DOM, events, fetch, CSS layout) stays the same. The Hub's frontend uses **no framework and no build step**, so everything React normally hides is visible here.

## 1. One HTML page

`static/index.html` is the only HTML file:

```html
<body>
  <canvas id="landscape" aria-hidden="true"></canvas>   <!-- animated background -->
  <header id="topbar" hidden> ... </header>
  <main id="view" tabindex="-1"></main>                   <!-- apps render here -->
  <div id="toasts" aria-live="polite"></div>              <!-- notifications -->
  <script type="module" src="/static/js/main.js"></script>
</body>
```

- **Semantic tags** (`header`, `main`, `nav`, `article`) help screen readers and search engines.
- `aria-live="polite"` makes screen readers announce toasts.
- `type="module"` turns on ES modules: `import`/`export`, strict mode, and deferred loading by default.

## 2. CSS: tokens, cascade, layout

### Design tokens with custom properties

`static/css/base.css` starts with variables:

```css
:root {
  --bg: #050816;
  --panel: rgba(15, 22, 48, 0.82);
  --text: #e8edff;
  --accent: #22d3ee;
  --series-1: #338ced;   /* chart colours: validated for colour-blind readers */
  --radius: 14px;
}
.card { background: var(--panel); border-radius: var(--radius); }
```

Change one token and the whole UI updates. Design systems such as Tailwind and Material are built on the same idea.

### Three stylesheets, by responsibility

| File | Contains |
|---|---|
| `base.css` | tokens, reset, typography, page shell, top bar, layout helpers |
| `components.css` | reusable pieces: `.card`, `.btn`, `.badge`, `.table`, `.modal`, `.toast`, charts |
| `apps.css` | styles specific to one app (`.kanban`, `.editor`, `.lesson-list`) |

### Layout: Grid and Flexbox

- **Flexbox** for one dimension: a row of buttons, a header with left and right parts.
- **Grid** for two dimensions: the app tiles and the dashboards.

```css
.app-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 14px; }
.row      { display: flex; align-items: center; gap: 8px; }
.between  { justify-content: space-between; }
```

`repeat(auto-fill, minmax(230px, 1fr))` is one of the most useful lines in CSS: as many 230px-or-wider columns as fit, stretched to fill the row, with no media query needed.

### Responsive design and accessibility in CSS

```css
@media (max-width: 760px) { ... }                     /* phones */
@media (prefers-reduced-motion: reduce) { ... }       /* respect the OS setting */
.btn:focus-visible { outline: 2px solid var(--accent); }   /* keyboard users */
```

## 3. JavaScript modules and lazy loading

`main.js` imports the core modules up front, but each **app** is loaded only when you open it:

```js
show(() => import(`./apps/${id}.js`), params);
```

`import()` returns a Promise for the module. Bundlers call this *code splitting*: the first page load stays small. Every app follows one contract:

```js
export async function mount(root, ctx) {
  root.append(h("h1", {}, "Hello"));
  const timer = setInterval(refresh, 5000);
  return () => clearInterval(timer);         // cleanup when you navigate away
}
```

The returned cleanup function is the same idea as the cleanup function you return from React's `useEffect`. Without it, System Monitor's auto-refresh timer would keep running after you leave the page, which is a memory leak.

## 4. Building the DOM: `h()`, our createElement

`static/js/core/dom.js`:

```js
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") el.className = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2).toLowerCase(), value);
    else el.setAttribute(key, value);
    // ... (style objects, CSS variables, dataset, properties)
  }
  for (const child of children.flat(Infinity))
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return el;
}
```

Compare:

```jsx
// React (JSX)
<button className="btn" onClick={save}>Save</button>
```
```js
// BDAI Hub
h("button", { class: "btn", onClick: save }, "Save")
```

JSX compiles to almost the same call (`React.createElement`). The important part is `createTextNode`: user content always becomes **text**, never HTML. That is the XSS defence from lesson 4.

## 5. Talking to the server: fetch + async/await

`static/js/core/api.js` wraps `fetch`:

```js
async function request(method, path, body) {
  const options = { method, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new ApiError(response.status, data.error);
  return data;
}
export const api = { get: (p) => request("GET", p), post: (p, b) => request("POST", p, b), ... };
```

Inside an app:

```js
try {
  const { model } = await api.post("/api/ml/train", { algorithm: "knn", dataset: "iris" });
  toast(`Accuracy ${fmt.pct(model.metrics.accuracy)}`, "success");
} catch (err) {
  toast(err.message, "error");          // e.g. "Please log in first"
}
```

`fetch` only rejects on *network* failures. A 404 or 500 still resolves, which is why the wrapper checks `response.ok` itself. Forgetting that check is a very common beginner bug.

## 6. Client-side routing

The URL `/#/learn/05-frontend-html-css-js` never reloads the page. The part after `#` changes, the browser fires `hashchange`, and `static/js/core/router.js` matches patterns:

```js
router.before = (path) => {
  if (!state.user && path !== "/login") { router.go("/login"); return false; }
  if (state.user && path === "/login") { router.go("/"); return false; }
  return true;
};
router
  .on("/login", () => show(() => import("./apps/auth.js")))
  .on("/", () => show(() => import("./apps/home.js")))
  .on("/learn/:slug", appRoute("learn", ...));
for (const app of APPS) router.on(app.path, appRoute(app.id));     // "/ml", "/dsl", ...
```

`router.before` is a *navigation guard*. Logged-out users are sent to the login page, much like a protected route in React Router.

## 7. Events and state

The Kanban board (`static/js/apps/tasks.js`) uses the HTML5 drag-and-drop API: `draggable`, `dragstart`, `dragover`, `drop`. It also shows **optimistic updates**: the card moves straight away, `PUT /api/tasks/<id>` runs in the background, and the move is undone if the request fails.

The command palette (Ctrl/⌘+K) is a single `keydown` listener on `document`, plus a filtered list with keyboard navigation and `aria-selected`.

## 8. Canvas graphics

Charts (`static/js/core/charts.js`) and the animated landscape (`static/js/core/landscape.js`) draw on `<canvas>`:

```js
const ctx = canvas.getContext("2d");
const dpr = window.devicePixelRatio || 1;          // sharp on retina screens
canvas.width = cssWidth * dpr;
ctx.scale(dpr, dpr);
ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill();
```

- A `ResizeObserver` redraws charts when their container changes size.
- `requestAnimationFrame` drives the landscape at the display's refresh rate. It pauses when the tab is hidden (`visibilitychange`). When the OS asks for reduced motion, it draws a single still frame instead.
- Tooltips use a *nearest point* search on `mousemove`, because exact hit-testing on 4px dots is frustrating.

### Accessible chart colours

The chart palette was checked with a validator for lightness, chroma, contrast against the panel colour, and separation under three kinds of colour-blindness. Colour is never the only signal: classes also get different **marker shapes** (circle, square, triangle, ...), and every chart has a legend.

## 9. How this maps to what you'll use at work

| Hub (vanilla) | React | Vue |
|---|---|---|
| `h(tag, props, ...children)` | JSX / `createElement` | templates / `h()` |
| `mount()` returning cleanup | `useEffect(() => () => cleanup)` | `onUnmounted` |
| `Router` + `before` | React Router + loaders | Vue Router + guards |
| `api.js` wrapper | `fetch` + React Query | `fetch` + Pinia |
| CSS variables | CSS-in-JS / Tailwind theme | scoped CSS + variables |

Once you know the vanilla versions, frameworks are much easier to learn: you can see what they automate for you.

## Exercises

1. Open the developer tools → Elements, find a `.card` element and change `--panel` on `:root` live.
2. Add a 13th app. Create `static/js/apps/clock.js` that exports `mount(root)`, shows the time with `setInterval`, and returns a cleanup function. Add it to the `APPS` array in `main.js`.
3. In `tasks.js`, find the optimistic update and the rollback. What would break without the rollback?
4. Use the Network tab to compare the size of the first page load with the size after you open every app.
