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
 *   (New Year: fireworks burst in the sky while body.theme-newyear is on --
 *   see core/holiday.js)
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

  // ---- New Year fireworks: rockets rise from behind the mountains and burst
  // into sparks that fall and fade.  Math.random, not the seeded rand(), so
  // the mountains stay the same.
  const HUES = [45, 45, 0, 190, 330, 140, 275];      // gold twice: it's the theme's colour
  let rockets = [], sparks = [], nextRocket = 0.4;

  function launch() {
    const x = W * (0.08 + Math.random() * 0.84);
    rockets.push({ x, y: horizon, vx: (Math.random() - 0.5) * 30, vy: -(H * 0.55 + Math.random() * H * 0.25),
                   top: horizon * (0.12 + Math.random() * 0.38), hue: HUES[Math.floor(Math.random() * HUES.length)] });
  }

  function burst(x, y, hue) {
    const n = 55 + Math.floor(Math.random() * 40);
    const power = 70 + Math.random() * 90;
    for (let i = 0; i < n; i++) {
      const angle = (i / n) * Math.PI * 2 + Math.random() * 0.2;
      const speed = power * (0.45 + Math.random() * 0.55);
      sparks.push({ x, y, px: x, py: y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
                    life: 1, fade: 0.45 + Math.random() * 0.35, hue: hue + (Math.random() - 0.5) * 24 });
    }
  }

  function drawFireworks(dt) {
    if (!document.body.classList.contains("theme-newyear")) {
      rockets = []; sparks = [];
      return;
    }
    if (reduced) {                                    // one still picture instead of motion
      if (!sparks.length) {
        burst(W * 0.25, horizon * 0.3, 45); burst(W * 0.62, horizon * 0.22, 330); burst(W * 0.82, horizon * 0.42, 190);
        for (const s of sparks) { s.px = s.x + s.vx * 0.55; s.py = s.y + s.vy * 0.55; s.x = s.x + s.vx * 0.7; s.y = s.y + s.vy * 0.7 + 8; s.life = 0.8; }
      }
    } else {
      nextRocket -= dt;
      if (nextRocket <= 0) {
        launch();
        if (Math.random() < 0.3) launch();             // now and then, two at once
        nextRocket = 0.7 + Math.random() * 1.1;
      }
      for (const r of rockets) {
        r.x += r.vx * dt;
        r.y += r.vy * dt;
        r.vy *= 1 - 0.9 * dt;                          // slows as it climbs
        if (r.y <= r.top || r.vy > -40) { burst(r.x, r.y, r.hue); r.done = true; }
      }
      rockets = rockets.filter((r) => !r.done);
      for (const s of sparks) {
        s.px = s.x; s.py = s.y;
        s.vx *= 1 - 1.2 * dt; s.vy = s.vy * (1 - 1.2 * dt) + 48 * dt;   // drag and gravity
        s.x += s.vx * dt; s.y += s.vy * dt;
        s.life -= s.fade * dt;
      }
      sparks = sparks.filter((s) => s.life > 0);
    }
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    ctx.lineCap = "round";
    for (const r of rockets) {                        // the rising trail
      ctx.strokeStyle = `hsla(${r.hue},100%,75%,0.9)`;
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(r.x, r.y); ctx.lineTo(r.x - r.vx * 0.04, r.y - r.vy * 0.04); ctx.stroke();
    }
    for (const s of sparks) {
      const flicker = s.life < 0.35 ? 0.5 + Math.random() * 0.5 : 1;
      ctx.strokeStyle = `hsla(${s.hue},100%,${60 + s.life * 25}%,${Math.min(1, s.life * 1.3) * flicker})`;
      ctx.lineWidth = 1.6;
      ctx.beginPath(); ctx.moveTo(s.px, s.py); ctx.lineTo(s.x, s.y); ctx.stroke();
    }
    ctx.restore();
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
    drawFireworks(dt);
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
