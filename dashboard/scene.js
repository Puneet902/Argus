/* Argus hero: an isometric line where code changes pass five stations.
   Unsafe changes are lifted off at Verify and stored as lessons at Remember.
   Zero dependencies. All artwork is drawn here. */
(function () {
  "use strict";

  const COLORS = {
    jade: "#17c3a2", lapis: "#3d74ff", amethyst: "#9b7bff", gold: "#f7b733",
    rose: "#e477b4", pearl: "#e9f3f0", danger: "#f0524f", belt: "#12343b"
  };
  const AGENTS = [
    { name: "Claude Code", color: "#e08a5b" },
    { name: "Codex", color: "#d9d5cc" },
    { name: "Cursor", color: "#5f8bff" }
  ];
  const SEG = 5;          // belt tiles per station
  const VERIFY_D = 12.5;  // belt distance of the Verify station
  const AUDIT_D = 22.5;
  const SPACING = 2.4;
  const SPEED = 1.3;      // tiles per second
  const FLIGHT = 1.9;     // belt distance covered while a rejected change is in the air

  // ---------- drawing primitives ----------
  const shadeCache = {};
  function shade(hex, amount) {
    const key = hex + amount;
    if (shadeCache[key]) return shadeCache[key];
    const n = parseInt(hex.slice(1), 16);
    const target = amount > 0 ? 255 : 0;
    const k = Math.abs(amount);
    const ch = [n >> 16, (n >> 8) & 255, n & 255].map((v) => Math.round(v + (target - v) * k));
    return (shadeCache[key] = `rgb(${ch.join(",")})`);
  }

  // A view maps world tiles to pixels. x runs down-right, y runs down-left, z is up.
  function makeView(ctx, c, ox, oy) {
    const pt = (x, y, z) => [ox + (x - y) * c, oy + (x + y) * c * 0.5 - z * c * 1.15];
    function poly(points, fill, stroke) {
      ctx.beginPath();
      points.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
      ctx.closePath();
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.stroke(); }
    }
    // Box centred on (x, y), standing on z.
    function box(x, y, z, sx, sy, sz, color) {
      const x0 = x - sx / 2, x1 = x + sx / 2, y0 = y - sy / 2, y1 = y + sy / 2, t = z + sz;
      poly([pt(x0, y1, z), pt(x1, y1, z), pt(x1, y1, t), pt(x0, y1, t)], shade(color, -0.28));
      poly([pt(x1, y0, z), pt(x1, y1, z), pt(x1, y1, t), pt(x1, y0, t)], shade(color, -0.5));
      poly([pt(x0, y0, t), pt(x1, y0, t), pt(x1, y1, t), pt(x0, y1, t)], color);
    }
    return { ctx, c, pt, poly, box };
  }

  // ---------- belt geometry ----------
  // Even segments run along +x, odd segments along -y, giving a zigzag.
  function beltPoint(d) {
    const s = Math.max(0, Math.min(4, Math.floor(d / SEG)));
    const r = d - s * SEG;
    const x = Math.ceil(s / 2) * SEG, y = -Math.floor(s / 2) * SEG;
    return s % 2 === 0 ? { x: x + r, y, alongX: true } : { x, y: y - r, alongX: false };
  }

  // Station-local boxes: a = along the belt, b = across it (positive b is nearer the viewer).
  function localFrame(view, at, lift) {
    const up = lift || 0;
    const pos = (a, b) => (at.alongX ? [at.x + a, at.y + b] : [at.x + b, at.y - a]);
    return {
      pos, up,
      item(list, a, b, z, sa, sb, sz, color, bias) {
        const [x, y] = pos(a, b);
        list.push({
          key: x + y + (bias || 0),
          draw: () => view.box(x, y, z + up, at.alongX ? sa : sb, at.alongX ? sb : sa, sz, color)
        });
      },
      custom(list, a, b, bias, draw) {
        const [x, y] = pos(a, b);
        list.push({ key: x + y + (bias || 0), draw: () => draw(x, y) });
      }
    };
  }

  // ---------- stations ----------
  // near: 0..1, how close a change is. lessons: bricks on the Remember shelf.
  const STATIONS = [
    {
      name: "Guide", top: 1.75,
      build(list, f) { // a stack of rulebooks
        f.item(list, 0, -1.25, 0, 1.5, 0.95, 0.3, COLORS.jade);
        f.item(list, 0.02, -1.25, 0.3, 1.35, 0.85, 0.12, COLORS.pearl, 0.01);
        f.item(list, 0.08, -1.25, 0.42, 1.4, 0.9, 0.3, COLORS.jade, 0.02);
        f.item(list, 0.05, -1.25, 0.72, 1.25, 0.8, 0.12, COLORS.pearl, 0.03);
        f.item(list, -0.05, -1.25, 0.84, 1.3, 0.85, 0.3, COLORS.jade, 0.04);
      }
    },
    {
      name: "Coordinate", top: 1.75,
      build(list, f, s) { // a crossing gate that lifts for one change at a time
        f.item(list, 0, -0.95, 0, 0.4, 0.4, 1.3, COLORS.lapis);
        f.item(list, 0, -0.95, 1.3, 0.28, 0.28, 0.16, s.near > 0.35 ? "#4add80" : COLORS.rose, 0.01);
        f.item(list, -0.02, 0, 0.6 + s.near * 0.55, 0.12, 1.7, 0.14, COLORS.pearl, 0.5);
        f.item(list, 0, 0.95, 0, 0.4, 0.4, 1.3, COLORS.lapis);
        f.item(list, 0, 0.95, 1.3, 0.28, 0.28, 0.16, s.near > 0.35 ? "#4add80" : COLORS.rose, 0.01);
      }
    },
    {
      name: "Verify", top: 2.75,
      build(list, f, s, view) { // the scanning arch with the Argus eye
        const lit = s.alert ? COLORS.danger : COLORS.amethyst;
        f.item(list, 0, -0.95, 0, 0.8, 0.5, 1.35, COLORS.amethyst);
        f.custom(list, 0, 0, 0.35, () => {
          const [ax, ay] = f.pos(0, -0.7), [bx, by] = f.pos(0, 0.7);
          const g = view.ctx;
          g.globalAlpha = 0.16 + 0.3 * s.near;
          view.poly([view.pt(ax, ay, 0), view.pt(bx, by, 0), view.pt(bx, by, 1.35 + f.up), view.pt(ax, ay, 1.35 + f.up)], lit);
          g.globalAlpha = 1;
        });
        f.item(list, 0, 0.95, 0, 0.8, 0.5, 1.35, COLORS.amethyst);
        f.item(list, 0, 0, 1.35, 0.8, 2.4, 0.6, COLORS.amethyst, 1);
        f.custom(list, 0, 0, 1.01, () => { // eye on the face looking down the belt
          const along = 0.401;
          const quad = (b0, b1, z0, z1, color) => {
            const p = [[b0, z0], [b1, z0], [b1, z1], [b0, z1]].map(([b, z]) => {
              const [x, y] = f.pos(along, b);
              return view.pt(x, y, z + f.up);
            });
            view.poly(p, color);
          };
          quad(-0.6, 0.6, 1.47, 1.83, COLORS.pearl);
          const look = (s.look || 0) * 0.32;
          quad(-0.2 - look, 0.2 - look, 1.47, 1.83, s.alert ? COLORS.danger : "#17151c");
        });
      }
    },
    {
      name: "Remember", top: 1.95,
      build(list, f, s) { // a shelf that gains one brick per blocked change
        f.item(list, 0, -1.3, 0, 1.9, 0.9, 0.4, COLORS.gold);
        for (let i = 0; i < s.lessons; i++) {
          const col = i % 3, row = Math.floor(i / 3);
          f.item(list, -0.58 + col * 0.58, -1.3, 0.4 + row * 0.42, 0.5, 0.6, 0.38,
            i % 2 ? shade2(COLORS.gold) : COLORS.danger, 0.02 + row * 0.02);
        }
      }
    },
    {
      name: "Audit", top: 2.45,
      build(list, f, s) { // a press that seals each change
        f.item(list, 0, -1.1, 0, 0.7, 0.6, 1.7, COLORS.rose);
        f.item(list, 0, -0.2, 1.4, 0.6, 1.3, 0.3, COLORS.rose, 1);
        f.item(list, 0, 0, 1.12 - s.near * 0.42, 0.55, 0.55, 0.28, COLORS.pearl, 0.4);
      }
    }
  ];
  function shade2(hex) { // muted hex variant, for boxes that shade themselves again
    const n = parseInt(hex.slice(1), 16);
    const mix = (v) => Math.round(v * 0.72).toString(16).padStart(2, "0");
    return "#" + mix(n >> 16) + mix((n >> 8) & 255) + mix(n & 255);
  }

  function paint(list) {
    list.sort((p, q) => p.key - q.key).forEach((o) => o.draw());
  }

  // ---------- pixel art ----------
  const BOT = [
    "...aa....", "....a....", ".aaaaaaa.", ".akkkkka.", ".akwkwka.",
    ".akkkkka.", ".aaaaaaa.", "..a...a..", "..a...a.."
  ];
  function sprite(ctx, rows, palette, left, top, p) {
    rows.forEach((row, j) => {
      for (let i = 0; i < row.length; i++) {
        const color = palette[row[i]];
        if (!color) continue;
        ctx.fillStyle = color;
        ctx.fillRect(Math.round(left + i * p), Math.round(top + j * p), Math.ceil(p), Math.ceil(p));
      }
    });
  }

  // The mascot. In the myth, the eyes of Argus ended up on the peacock's tail.
  const PEACOCK_BODY = [
    "..y.y..", "...y...", "..bbb..", ".bwbwb.", ".bkbkb.", "..byb..",
    "..bbb..", ".bbbbb.", "bbbbbbb", "bbbbbbb", ".bbbbb.", "..y.y.."
  ];
  function peacock(ctx, cx, baseY, p, t, alert, lookX, lookY) {
    const R = 16;
    const px = (i, j, color, size) => {
      ctx.fillStyle = color;
      ctx.fillRect(Math.round(cx + i * p), Math.round(baseY + j * p), Math.ceil(p * (size || 1)), Math.ceil(p * (size || 1)));
    };
    for (let j = -R; j <= -1; j++) {
      for (let i = -R; i <= R; i++) {
        const r = Math.hypot(i, j);
        if (r > R + 0.3) continue;
        const rib = Math.round((Math.atan2(-j, i) / Math.PI) * 22) % 2 === 0;
        px(i, j, r > R - 1 ? "#2fe0bd" : rib ? "#0e6b57" : "#0b5546");
      }
    }
    const tones = [COLORS.gold, COLORS.amethyst, COLORS.rose, COLORS.jade];
    [[13, 9], [8.5, 6]].forEach(([r, count], ring) => {
      for (let k = 0; k < count; k++) {
        const a = Math.PI * (0.07 + (0.86 * k) / (count - 1));
        const i = Math.round(Math.cos(a) * r) - 1, j = Math.round(-Math.sin(a) * r) - 1;
        const awake = alert || (Math.floor(t * 0.7) + k * 5 + ring * 3) % 7 !== 0;
        if (awake) {
          px(i, j, tones[(k + ring) % 4], 3);
          px(i + 1 + lookX, j + 1 + lookY, alert ? COLORS.danger : "#101014");
        } else {
          for (let q = 0; q < 3; q++) px(i + q, j + 1, tones[(k + ring) % 4]);
        }
      }
    });
    sprite(ctx, PEACOCK_BODY, { b: "#3d6bff", w: "#ffffff", k: "#101014", y: "#ffc857" },
      cx - 3 * p, baseY - 12 * p, p);
  }

  // ---------- overview icons ----------
  document.querySelectorAll("canvas[data-station]").forEach((el) => {
    const size = 84, dpr = Math.min(window.devicePixelRatio || 1, 2);
    el.width = el.height = size * dpr;
    const g = el.getContext("2d");
    g.scale(dpr, dpr);
    const index = Number(el.dataset.station);
    const shelf = index === 0 || index === 3;
    const view = makeView(g, 19, shelf ? 24 : 42, shelf ? 66 : 56);
    const list = [];
    STATIONS[index].build(list, localFrame(view, { x: 0, y: 0, alongX: true }), { near: 0.5, lessons: 5, alert: false }, view);
    paint(list);
  });

  // ---------- hero scene ----------
  const canvas = document.getElementById("argusScene");
  const labels = document.getElementById("sceneLabels");
  if (!canvas || !labels) return;
  const ctx = canvas.getContext("2d");
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  let w = 0, h = 0, view = null;

  const labelEls = STATIONS.map((s, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "scene-label";
    b.textContent = s.name;
    b.addEventListener("click", () => {
      const tab = document.querySelector(`.step-tab[data-step="${i}"]`);
      if (tab) tab.click();
      document.getElementById("workflow").scrollIntoView({ behavior: still.matches ? "auto" : "smooth" });
    });
    labels.appendChild(b);
    return b;
  });

  // ---------- interaction ----------
  const pointer = { x: 0, y: 0, active: false };
  const lifts = [0, 0, 0, 0, 0];
  let hovered = -1;
  const sent = [];        // changes dropped on the belt by the visitor
  let bonus = 0;          // lessons added by the visitor
  const status = document.getElementById("sceneStatus");

  function stationAt(x, y) {
    const near = STATIONS.findIndex((_, i) => {
      const p = beltPoint(i * SEG + 2.5), [sx, sy] = view.pt(p.x, p.y, 0.6);
      return Math.abs(x - sx) < view.c * 1.7 && Math.abs(y - sy) < view.c * 1.9;
    });
    return near;
  }
  canvas.addEventListener("pointermove", (e) => {
    const r = canvas.getBoundingClientRect();
    hovered = stationAt(e.clientX - r.left, e.clientY - r.top);
    canvas.style.cursor = hovered >= 0 ? "pointer" : "";
  });
  canvas.addEventListener("pointerleave", () => { hovered = -1; });
  canvas.addEventListener("click", (e) => {
    const r = canvas.getBoundingClientRect();
    const i = stationAt(e.clientX - r.left, e.clientY - r.top);
    if (i >= 0) labelEls[i].click();
  });
  window.addEventListener("pointermove", (e) => {
    const r = canvas.getBoundingClientRect();
    pointer.x = e.clientX - r.left; pointer.y = e.clientY - r.top; pointer.active = true;
  }, { passive: true });

  function send(unsafe) {
    // Land in the gap between two changes, a little before Verify.
    const phase = (((clock * SPEED) % SPACING) + SPACING) % SPACING;
    let d = phase + SPACING / 2;
    while (d + SPACING < 10.6) d += SPACING;
    while (sent.some((c) => Math.abs(clock * SPEED - c.origin - d) < 1)) d -= SPACING;
    sent.push({ origin: clock * SPEED - d, born: clock, unsafe, color: AGENTS[sent.length % 3].color, told: false });
    status.textContent = unsafe ? "Unsafe change on the belt. Watch Verify." : "Safe change on the belt.";
    if (still.matches) {
      status.textContent = unsafe
        ? "Blocked at Verify. The reason is saved as a lesson."
        : "Passed. Sealed into the audit trail.";
    }
  }
  document.getElementById("sendSafe").addEventListener("click", () => send(false));
  document.getElementById("sendUnsafe").addEventListener("click", () => send(true));

  function resize() {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = rect.width; h = rect.height;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const c = h / 6.4;
    view = makeView(ctx, c, w / 2 - VERIFY_D * c, 2.35 * c);
    STATIONS.forEach((s, i) => {
      const at = beltPoint(i * SEG + 2.5);
      const back = i === 0 || i === 3 ? -1.25 : 0;
      const [x, y] = at.alongX ? view.pt(at.x, at.y + back, s.top) : view.pt(at.x + back, at.y, s.top);
      labelEls[i].style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -100%)`;
      labelEls[i].hidden = x < 44 || x > w - 44;
    });
    draw();
  }

  function drawBelt(t) {
    const { pt, poly, box } = view;
    // Station pads
    STATIONS.forEach((_, i) => {
      const at = beltPoint(i * SEG + 2.5);
      box(at.x, at.y, -0.34, at.alongX ? 2.6 : 3.8, at.alongX ? 3.8 : 2.6, 0.12, "#0d2a30");
    });
    // Five overlapping slabs: all sides first, then all tops, so corners join cleanly.
    const slabs = [];
    for (let s = 0; s < 5; s++) {
      const a = beltPoint(s * SEG + (s === 0 ? -8 : 0.0001));
      const b = beltPoint((s + 1) * SEG - 0.0001 + (s === 4 ? 8 : 0));
      slabs.push([Math.min(a.x, b.x) - 0.55, Math.max(a.x, b.x) + 0.55, Math.min(a.y, b.y) - 0.55, Math.max(a.y, b.y) + 0.55]);
    }
    slabs.forEach(([x0, x1, y0, y1]) => {
      poly([pt(x0, y1, -0.3), pt(x1, y1, -0.3), pt(x1, y1, 0), pt(x0, y1, 0)], "#0b242a");
      poly([pt(x1, y0, -0.3), pt(x1, y1, -0.3), pt(x1, y1, 0), pt(x1, y0, 0)], "#071a1f");
    });
    slabs.forEach(([x0, x1, y0, y1]) => {
      poly([pt(x0, y0, 0), pt(x1, y0, 0), pt(x1, y1, 0), pt(x0, y1, 0)], COLORS.belt);
    });
    // Moving ribs
    ctx.strokeStyle = "rgba(233,243,240,0.12)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let d = -8 + ((t * SPEED) % 0.5); d < 33; d += 0.5) {
      const inner = d > 0.55 && d < 24.45;
      const r = ((d % SEG) + SEG) % SEG;
      if (inner && (r < 0.55 || r > SEG - 0.55)) continue;
      const p = beltPoint(d);
      const a = p.alongX ? pt(p.x, p.y - 0.45, 0) : pt(p.x - 0.45, p.y, 0);
      const b = p.alongX ? pt(p.x, p.y + 0.45, 0) : pt(p.x + 0.45, p.y, 0);
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
    }
    ctx.stroke();
  }

  let clock = 60; // seconds; starts with a full belt
  const isUnsafe = (n) => ((n % 5) + 5) % 5 === 3;

  function draw() {
    const t = clock, { c, pt, box } = view;
    ctx.clearRect(0, 0, w, h);
    drawBelt(t);

    const list = [];
    const at = (n) => t * SPEED - n * SPACING; // belt distance of change n
    const first = Math.ceil((t * SPEED - 31) / SPACING), last = Math.floor((t * SPEED + 7) / SPACING);
    const near = [0, 0, 0, 0, 0];
    let alert = false;
    const shelfAt = beltPoint(17.5);

    const changes = [];
    for (let n = first; n <= last; n++) {
      changes.push({ d: at(n), unsafe: isUnsafe(n), color: AGENTS[((n % 3) + 3) % 3].color, drop: 0 });
    }
    for (let k = sent.length - 1; k >= 0; k--) {
      const c0 = sent[k], d = t * SPEED - c0.origin;
      if (!c0.told && d > (c0.unsafe ? VERIFY_D + FLIGHT : AUDIT_D)) {
        c0.told = true;
        if (c0.unsafe) bonus++;
        status.textContent = c0.unsafe
          ? "Blocked at Verify. The reason is saved as a lesson."
          : "Passed. Sealed into the audit trail.";
      }
      if (d > 32) { sent.splice(k, 1); continue; }
      const fall = Math.max(0, 1 - (t - c0.born) / 0.45);
      changes.push({ d, unsafe: c0.unsafe, color: c0.color, drop: 3 * fall * fall });
    }

    for (const change of changes) {
      const { d, unsafe, drop } = change;
      const caught = unsafe && d > VERIFY_D;
      if (caught && d < VERIFY_D + FLIGHT + 0.6) alert = true;
      if (!caught) {
        near.forEach((v, i) => { near[i] = Math.max(v, 1 - Math.min(1, Math.abs(d - (i * SEG + 2.5)) / 0.95)); });
      }
      const color = caught ? COLORS.danger : change.color;
      if (caught) {
        const u = (d - VERIFY_D) / FLIGHT;
        if (u >= 1) continue;
        const from = beltPoint(VERIFY_D);
        const x = from.x + (shelfAt.x - 1.3 - from.x) * u;
        const y = from.y + (shelfAt.y - from.y) * u;
        const z = 0.8 * u + 7 * u * (1 - u);
        list.push({ key: u < 0.12 ? x + y : 50, draw: () => box(x, y, z, 0.62, 0.62, 0.55, color) });
        continue;
      }
      const p = beltPoint(d);
      list.push({
        key: p.x + p.y,
        draw: () => {
          box(p.x, p.y, drop, 0.62, 0.62, 0.55, color);
          if (d > AUDIT_D) box(p.x, p.y, 0.55, 0.34, 0.34, 0.05, COLORS.gold); // sealed
        }
      });
    }

    // One lesson brick for every blocked change that has landed; the shelf empties after six.
    const landed = Math.floor((t * SPEED - VERIFY_D - FLIGHT) / SPACING);
    const lessons = ((Math.floor((landed - 3) / 5) + 1 + bonus) % 6) + 1;
    const verify = view.pt(5 + 2.5, -5, 1.6);
    const look = pointer.active ? Math.max(-1, Math.min(1, (pointer.x - verify[0]) / (w * 0.35))) : 0;
    STATIONS.forEach((s, i) => {
      lifts[i] += ((hovered === i ? 0.3 : 0) - lifts[i]) * 0.18;
      s.build(list, localFrame(view, beltPoint(i * SEG + 2.5), lifts[i]), { near: near[i], lessons, alert, look }, view);
    });

    // Mascot, watching from below the belt
    list.push({
      key: 20,
      draw: () => {
        box(7.4, -2.6, -0.3, 1.25, 1.25, 0.45, COLORS.pearl);
        const [x, y] = pt(7.4, -2.6, 0.15);
        const dx = pointer.active ? Math.sign(Math.round((pointer.x - x) / (c * 1.5))) : 0;
        const dy = pointer.active ? Math.sign(Math.round((pointer.y - y + c) / (c * 1.5))) : 0;
        peacock(ctx, x, y + c * 0.2, c * 0.088, t, alert, dx, dy);
      }
    });
    // The agents that send the changes
    AGENTS.forEach((a, i) => {
      const d = 0.75 + i * 1.55, x = 3.1 + d / 2, y = 3.1 - d / 2;
      list.push({
        key: 20 + i * 0.1,
        draw: () => {
          box(x, y, -0.3, 0.75, 0.75, 0.35, a.color);
          const p = c * 0.085, [sx, sy] = pt(x, y, 0.05);
          sprite(ctx, BOT, { a: a.color, k: "#17151c", w: COLORS.gold }, sx - 4.5 * p, sy - 8.4 * p, p);
        }
      });
    });
    // Changes that made it through
    [[12.1, -7.9, 0, 0], [12.85, -7.9, 0, 1], [12.1, -7.15, 0, 2], [12.85, -7.15, 0, 0], [12.5, -7.5, 0.62, 1]].forEach(([x, y, z, i]) => {
      list.push({ key: 20 + x + y + z * 2, draw: () => {
        box(x, y, -0.3 + z, 0.68, 0.68, 0.6, AGENTS[i].color);
        box(x, y, 0.3 + z, 0.36, 0.36, 0.05, COLORS.gold);
      } });
    });
    paint(list);
  }

  // Animate only while visible.
  let running = false, onScreen = true, prev = 0;
  function tick(now) {
    if (!running) return;
    clock += Math.min(0.05, (now - prev) / 1000);
    prev = now;
    draw();
    requestAnimationFrame(tick);
  }
  function sync() {
    const should = onScreen && !document.hidden && !still.matches;
    if (should && !running) {
      running = true;
      prev = performance.now();
      requestAnimationFrame(tick);
    } else if (!should) {
      running = false;
    }
  }
  new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; sync(); }).observe(canvas);
  document.addEventListener("visibilitychange", sync);
  still.addEventListener("change", sync);
  new ResizeObserver(resize).observe(canvas);
  resize();
  sync();
})();
