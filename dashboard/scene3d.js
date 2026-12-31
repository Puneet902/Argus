/* Argus Hero 3D Interactive Trust Network (zero-dependency HTML5 Canvas 3D engine) */
(function () {
  const canvas = document.getElementById("argus3d");
  if (!canvas) return;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const ctx = canvas.getContext("2d");
  let w = 0, h = 0, dpr = 1;
  let mouseX = 0, mouseY = 0;
  let targetMX = 0, targetMY = 0;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    w = Math.max(1, rect.width);
    h = Math.max(1, rect.height);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  window.addEventListener("resize", resize);
  resize();

  window.addEventListener("mousemove", (e) => {
    targetMX = (e.clientX / window.innerWidth - 0.5) * 2;
    targetMY = (e.clientY / window.innerHeight - 0.5) * 2;
  }, { passive: true });

  // Build 3D icosahedron vertices & edges
  const phi = (1 + Math.sqrt(5)) / 2;
  const rawVerts = [
    [-1, phi, 0], [1, phi, 0], [-1, -phi, 0], [1, -phi, 0],
    [0, -1, phi], [0, 1, phi], [0, -1, -phi], [0, 1, -phi],
    [phi, 0, -1], [phi, 0, 1], [-phi, 0, -1], [-phi, 0, 1]
  ];
  const verts = rawVerts.map(([x, y, z]) => {
    const len = Math.hypot(x, y, z);
    return { x: (x / len) * 185, y: (y / len) * 185, z: (z / len) * 185 };
  });

  const edges = [];
  for (let i = 0; i < verts.length; i++) {
    for (let j = i + 1; j < verts.length; j++) {
      const dist = Math.hypot(
        verts[i].x - verts[j].x,
        verts[i].y - verts[j].y,
        verts[i].z - verts[j].z
      );
      if (dist < 210) edges.push([i, j]);
    }
  }

  // 5 orbiting layer cubes matching the 5 Argus workflow accents
  const satellites = [
    { angle: 0.0, radius: 270, speed: 0.006, yOff: -45, color: "#1fcf9f", label: "01" },
    { angle: 1.25, radius: 290, speed: 0.005, yOff: 35, color: "#3d6bff", label: "02" },
    { angle: 2.5, radius: 265, speed: 0.0065, yOff: -15, color: "#a078ff", label: "03" },
    { angle: 3.75, radius: 285, speed: 0.0055, yOff: 50, color: "#c6f24e", label: "04" },
    { angle: 5.0, radius: 275, speed: 0.0048, yOff: -30, color: "#dcc894", label: "05" }
  ];

  // Subtle ambient star/telemetry dust
  const dust = Array.from({ length: 48 }, (_, i) => ({
    x: (Math.sin(i * 12.9898) * 43758.5453 % 1) * 900,
    y: (Math.cos(i * 78.233) * 12345.6789 % 1) * 520,
    z: (i % 5) * 80 - 160,
    s: (i % 2) + 1
  }));

  function rot(p, ax, ay) {
    const cy = Math.cos(ay), sy = Math.sin(ay);
    const x1 = p.x * cy - p.z * sy;
    const z1 = p.x * sy + p.z * cy;
    const cx = Math.cos(ax), sx = Math.sin(ax);
    const y2 = p.y * cx - z1 * sx;
    const z2 = p.y * sx + z1 * cx;
    return { x: x1, y: y2, z: z2 };
  }

  function project(p, fov = 720) {
    const scale = fov / (fov + p.z + 240);
    return { x: w * 0.5 + p.x * scale, y: h * 0.46 + p.y * scale, scale, z: p.z };
  }

  let t = 0;
  function frame() {
    t += 0.0045;
    mouseX += (targetMX - mouseX) * 0.06;
    mouseY += (targetMY - mouseY) * 0.06;

    ctx.clearRect(0, 0, w, h);

    const ax = 0.28 + Math.sin(t * 0.7) * 0.14 + mouseY * 0.25;
    const ay = t * 1.15 + mouseX * 0.45;

    // Ambient dust
    for (const d of dust) {
      const px = w * 0.5 + ((d.x + Math.sin(t + d.z) * 16) % w) - w * 0.5;
      const py = h * 0.5 + ((d.y) % h) - h * 0.5;
      ctx.fillStyle = "rgba(246, 242, 234, 0.10)";
      ctx.fillRect(px, py, d.s, d.s);
    }

    // Orbit ring
    ctx.beginPath();
    for (let i = 0; i <= 72; i++) {
      const a = (i / 72) * Math.PI * 2;
      const p3 = rot({ x: Math.cos(a) * 280, y: 0, z: Math.sin(a) * 280 }, ax * 0.7, ay * 0.2);
      const p2 = project(p3);
      if (i === 0) ctx.moveTo(p2.x, p2.y);
      else ctx.lineTo(p2.x, p2.y);
    }
    ctx.strokeStyle = "rgba(198, 242, 78, 0.14)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 6]);
    ctx.stroke();
    ctx.setLineDash([]);

    // Project icosahedron vertices
    const pVerts = verts.map((v) => project(rot(v, ax, ay)));

    // Draw edges with depth fade
    for (const [i, j] of edges) {
      const a = pVerts[i], b = pVerts[j];
      const depth = ((a.z + b.z) * 0.5 + 220) / 440;
      const alpha = Math.max(0.05, Math.min(0.32, 0.34 - depth * 0.25));
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.strokeStyle = `rgba(246, 242, 234, ${alpha.toFixed(3)})`;
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    // Draw core vertices
    for (const p of pVerts) {
      const r = 2.2 * p.scale;
      ctx.beginPath();
      ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(246, 242, 234, 0.45)";
      ctx.fill();
    }

    // Draw inner glowing Argus iris node
    const center = project({ x: 0, y: 0, z: 0 });
    const grad = ctx.createRadialGradient(center.x, center.y, 4, center.x, center.y, 76);
    grad.addColorStop(0, "rgba(198, 242, 78, 0.24)");
    grad.addColorStop(0.5, "rgba(31, 207, 159, 0.08)");
    grad.addColorStop(1, "rgba(8, 8, 11, 0)");
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(center.x, center.y, 76, 0, Math.PI * 2);
    ctx.fill();

    // Satellites + animated signal beams to core
    satellites.forEach((s) => {
      s.angle += s.speed;
      const p3 = rot(
        {
          x: Math.cos(s.angle) * s.radius,
          y: s.yOff + Math.sin(s.angle * 2) * 14,
          z: Math.sin(s.angle) * s.radius
        },
        ax * 0.55,
        ay * 0.25
      );
      const p2 = project(p3);

      // Signal line to center
      ctx.beginPath();
      ctx.moveTo(p2.x, p2.y);
      ctx.lineTo(center.x, center.y);
      ctx.strokeStyle = s.color + "33";
      ctx.lineWidth = 1;
      ctx.stroke();

      // Traveling pulse dot along beam
      const u = (t * 2.2 + s.angle) % 1;
      const px = p2.x + (center.x - p2.x) * u;
      const py = p2.y + (center.y - p2.y) * u;
      ctx.beginPath();
      ctx.arc(px, py, 2.2, 0, Math.PI * 2);
      ctx.fillStyle = s.color;
      ctx.fill();

      // 3D cube-like satellite badge
      const sz = 11 * p2.scale;
      ctx.fillStyle = "#0f0f13";
      ctx.strokeStyle = s.color;
      ctx.lineWidth = 1.4;
      ctx.fillRect(p2.x - sz, p2.y - sz, sz * 2, sz * 2);
      ctx.strokeRect(p2.x - sz, p2.y - sz, sz * 2, sz * 2);

      ctx.fillStyle = s.color;
      ctx.font = `600 ${Math.max(8, Math.round(9 * p2.scale))}px "JetBrains Mono", monospace`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(s.label, p2.x, p2.y + 0.5);
    });

    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);
})();
