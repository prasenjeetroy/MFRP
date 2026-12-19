/**
 * core/landscape.js -- The animated "tech-integrated landscape" background.
 *
 * Layers, painted back to front every frame with requestAnimationFrame:
 *   1. night-sky gradient + twinkling stars
 *   2. a striped "data sun" on the horizon
 *   3. a constellation of drifting nodes linked into a neural-style network
 *   4. two parallax wireframe mountain ranges
 *   5. a perspective grid floor scrolling toward the viewer
 *   6. data packets rising up from the grid like light beams
 *
 * Performance habits shown here: pre-computing geometry once per resize,
 * pausing when the tab is hidden, capping the device-pixel ratio, and
 * honouring "prefers-reduced-motion" with a single static frame.
 */

export function startLandscape(canvas) {
  const ctx = canvas.getContext("2d");
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let W = 0, H = 0, horizon = 0, dpr = 1;
  let stars = [], nodes = [], ridgeFar = [], ridgeNear = [], packets = [];
  let running = true, last = performance.now(), t = 0;

  // seeded random so the mountains look the same on every visit
  let seed = 7;
  const rand = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;

  function ridge(points, rough, baseFrac, amp) {
    const pts = [];
    let y = 0;
    for (let i = 0; i <= points; i++) {
      y = y * 0.62 + (rand() - 0.5) * rough;
      pts.push(baseFrac - Math.abs(Math.sin(i * 0.55 + rand())) * amp + y);
    }
    return pts;
  }

  function setup() {
    dpr = Math.min(window.devicePixelRatio || 1, 1.75);
    W = window.innerWidth;
    H = window.innerHeight;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    horizon = H * 0.62;
    seed = 7;
    const area = W * H;
    stars = Array.from({ length: Math.round(area / 5200) }, () => ({
      x: rand() * W, y: rand() * horizon * 0.95, r: rand() * 1.3 + 0.2, p: rand() * Math.PI * 2,
    }));
    nodes = Array.from({ length: Math.max(18, Math.round(W / 34)) }, () => ({
      x: rand() * W, y: rand() * horizon * 0.72 + 30, vx: (rand() - 0.5) * 9, vy: (rand() - 0.5) * 5, r: rand() * 1.8 + 1.2,
    }));
    ridgeFar = ridge(48, 0.04, 0.0, 0.11);
    ridgeNear = ridge(28, 0.06, 0.0, 0.07);
    packets = Array.from({ length: 26 }, spawnPacket);
  }

  function spawnPacket() {
    return { lane: Math.floor(rand() * 21) - 10, z: rand(), speed: 0.12 + rand() * 0.25, hue: rand() < 0.6 ? 190 : 265, life: rand() };
  }

  // perspective projection of a floor point (lane x, depth z in 0..1)
  function floor(xLane, z) {
    const depth = 1 / (0.12 + z * 2.2);
    return { x: W / 2 + xLane * depth * W * 0.06, y: horizon + (H - horizon) * (depth - 0.45) / 7.8 };
  }

  function drawSky() {
    const g = ctx.createLinearGradient(0, 0, 0, horizon);
    g.addColorStop(0, "#03040d");
    g.addColorStop(0.55, "#0a0f2e");
    g.addColorStop(1, "#2a1450");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, horizon + 1);
    for (const s of stars) {
      const a = 0.35 + 0.65 * Math.abs(Math.sin(t * 0.6 + s.p));
      ctx.fillStyle = `rgba(200,220,255,${a * 0.8})`;
      ctx.fillRect(s.x, s.y, s.r, s.r);
    }
  }

  function drawSun() {
    const r = Math.min(W, H) * 0.17, cx = W * 0.5, cy = horizon - r * 0.35;
    const glow = ctx.createRadialGradient(cx, cy, r * 0.2, cx, cy, r * 2.6);
    glow.addColorStop(0, "rgba(244,114,182,0.35)");
    glow.addColorStop(1, "rgba(244,114,182,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(cx - r * 3, cy - r * 3, r * 6, r * 3 + (horizon - cy));
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.clip();
    const g = ctx.createLinearGradient(0, cy - r, 0, cy + r);
    g.addColorStop(0, "#ffd36e");
    g.addColorStop(0.5, "#f472b6");
    g.addColorStop(1, "#7c3aed");
    ctx.fillStyle = g;
    ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
    ctx.fillStyle = "#0a0f2e";                        // scrolling stripes
    for (let i = 0; i < 9; i++) {
      const y = cy + ((i * 13 + t * 9) % (r * 1.1));
      ctx.fillRect(cx - r, y, r * 2, 1.5 + i * 0.55);
    }
    ctx.restore();
  }

  function drawNetwork(dt) {
    const maxD = Math.min(170, W / 7);
    for (const n of nodes) {
      n.x += n.vx * dt;
      n.y += n.vy * dt;
      if (n.x < 0 || n.x > W) n.vx *= -1;
      if (n.y < 20 || n.y > horizon * 0.8) n.vy *= -1;
    }
    ctx.lineWidth = 1;
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i], b = nodes[j];
        const d = Math.hypot(a.x - b.x, a.y - b.y);
        if (d < maxD) {
          ctx.strokeStyle = `rgba(34,211,238,${0.22 * (1 - d / maxD)})`;
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        }
      }
    }
    for (const n of nodes) {
      ctx.fillStyle = "rgba(167,139,250,0.9)";
      ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2); ctx.fill();
    }
  }

  function drawRidge(pts, color, edge, heightFrac, offset) {
    const step = W / (pts.length - 1);
    ctx.beginPath();
    ctx.moveTo(0, horizon);
    pts.forEach((p, i) => ctx.lineTo(i * step, horizon - (p + heightFrac) * H * 0.6 + offset));
    ctx.lineTo(W, horizon);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    ctx.strokeStyle = edge;
    ctx.lineWidth = 1.2;
    ctx.stroke();
    // wireframe verticals give the "scanned terrain" look
    ctx.strokeStyle = edge.replace(/[\d.]+\)$/, "0.18)");
    pts.forEach((p, i) => {
      if (i % 2) return;
      ctx.beginPath();
      ctx.moveTo(i * step, horizon - (p + heightFrac) * H * 0.6 + offset);
      ctx.lineTo(i * step, horizon);
      ctx.stroke();
    });
  }

  function drawGrid() {
    const g = ctx.createLinearGradient(0, horizon, 0, H);
    g.addColorStop(0, "#160a33");
    g.addColorStop(1, "#03040d");
    ctx.fillStyle = g;
    ctx.fillRect(0, horizon, W, H - horizon);
    ctx.lineWidth = 1;
    for (let lane = -24; lane <= 24; lane++) {            // lines toward the vanishing point
      const a = floor(lane, 1), b = floor(lane, 0);
      ctx.strokeStyle = "rgba(34,211,238,0.28)";
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    const scroll = (t * 0.18) % 0.1;                      // horizontal lines rushing forward
    for (let z = 1 + scroll; z > 0; z -= 0.1) {
      const y = floor(0, z).y;
      if (y < horizon) continue;
      ctx.strokeStyle = `rgba(167,139,250,${0.12 + 0.45 * (1 - z)})`;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    }
    const fade = ctx.createLinearGradient(0, horizon - 2, 0, horizon + 40);
    fade.addColorStop(0, "rgba(124,58,237,0.55)");
    fade.addColorStop(1, "rgba(124,58,237,0)");
    ctx.fillStyle = fade;
    ctx.fillRect(0, horizon - 2, W, 42);
  }

  function drawPackets(dt) {
    for (const p of packets) {
      p.z -= p.speed * dt * 0.35;
      p.life += dt * 0.5;
      if (p.z < 0) Object.assign(p, spawnPacket(), { z: 1 });
      const base = floor(p.lane, p.z);
      const hgt = (1 - p.z) * 90 + 12;
      const g = ctx.createLinearGradient(0, base.y - hgt, 0, base.y);
      g.addColorStop(0, `hsla(${p.hue},95%,65%,0)`);
      g.addColorStop(1, `hsla(${p.hue},95%,65%,${0.25 + 0.5 * (1 - p.z)})`);
      ctx.fillStyle = g;
      ctx.fillRect(base.x - 1, base.y - hgt, 2 + (1 - p.z) * 2, hgt);
      ctx.fillStyle = `hsla(${p.hue},95%,75%,0.95)`;
      ctx.fillRect(base.x - 2, base.y - 2, 4 + (1 - p.z) * 2, 3);
    }
  }

  function frame(now) {
    if (!running) return;
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    t += dt;
    drawSky();
    drawSun();
    drawNetwork(dt);
    drawRidge(ridgeFar, "#0f0b2e", "rgba(124,58,237,0.75)", 0.2, 0);
    drawRidge(ridgeNear, "#090722", "rgba(34,211,238,0.7)", 0.1, 4);
    drawGrid();
    drawPackets(dt);
    if (!reduced) requestAnimationFrame(frame);
  }

  setup();
  window.addEventListener("resize", () => { setup(); if (reduced) frame(performance.now()); });
  document.addEventListener("visibilitychange", () => {
    running = !document.hidden;
    if (running && !reduced) { last = performance.now(); requestAnimationFrame(frame); }
  });
  requestAnimationFrame(frame);
}
