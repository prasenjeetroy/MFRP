---
title: Graphs and web pages
summary: plot for 2D graphs, plot3d for surfaces, lines, points and vector fields, and html for live pages.
minutes: 14
---
# Graphs and web pages

## plot: the graph of a function

`plot(f, from, to, options?)` draws f(x) with x from `from` to `to`. Hover over the line to read values.

```bdai
plot((x) ==> x ** 2 - 2, -3, 3, {title: "A parabola"})
```

Several functions at once get colours and a legend:

```bdai
plot({sin: sin, cos: cos}, 0, 2 * pi, {title: "Waves"})
```

Where f has no value (like `sqrt` of a negative) the line has a gap, and at a jump (like `tan` at π/2) it breaks instead of shooting straight up:

```bdai
plot({tan: tan, sqrt: sqrt}, -3, 3)
```

## plot3d: four kinds of 3D graph

Drag a 3D graph to turn it; hover to read values. What `plot3d` draws depends on what you give it:

| You give | It draws |
|---|---|
| `(x, y) ==> z` | a **surface** |
| `(t) ==> [x, y, z]` | a **3D line** |
| `(x, y, z) ==> [u, v, w]` | a **vector field** (arrows) |
| a list of `[x, y, z]` | **points** (`{line: true}` joins them) |

```bdai
plot3d((x, y) ==> sin(x) * cos(y), -3, 3, {title: "A surface"})
```

```bdai
plot3d({
  helix: (t) ==> [cos(t), sin(t), t / 6],
  knot: (t) ==> [sin(t) + 2 * sin(2 * t), cos(t) - 2 * cos(2 * t), -sin(3 * t)]
}, 0, 2 * pi, {title: "3D lines"})
```

```bdai
plot3d((x, y, z) ==> [-y, x, 0.3], -2, 2, {points: 5, title: "A vector field"})
```

```bdai
points = [[cos(t / 5), sin(t / 5), t / 10] for t in range(60)]
plot3d(points, {title: "A spiral of points"})
```

Options include `title`, `points` (how detailed), `x_label`, `y_label` and `z_label`.

## html: a live web page in the output

`html(page)` shows a web page, and its buttons and scripts work (in a locked-down frame):

```bdai
html("<button onclick='this.textContent = Number(this.textContent) + 1' style='font-size: 24px'>0</button> <span>← click me</span>")
```

**Your turn:** plot `(x) ==> sin(x) / x` from -20 to 20. What happens at 0?
