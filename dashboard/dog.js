// Argus is one very long dog. His body runs down the whole page, and everything happens on his back.
(() => {
  const INK = "#131016", CREAM = "#fff1d9", DOG = "#f58b3a", EAR = "#a5421b", MUZZLE = "#ffc98f", RED = "#ff4b3e";
  const YELLOW = "#ffd145", BLUE = "#6c95ff", PINK = "#ff9fc9", LILAC = "#bba6ff";
  const $ = (s, el = document) => el.querySelector(s);
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;");

  // ---------- the cast ----------
  const bot = (color, { mood = "ok", box = "", boxColor = "#e7b981", arms = "up" } = {}) => {
    const eyes = mood === "sad"
      ? `<path d="M36 78l12 5M84 78l-12 5" stroke="${CREAM}" stroke-width="5" stroke-linecap="round"/>`
      : mood === "cross"
        ? `<path d="M36 74l12 7M84 74l-12 7" stroke="${CREAM}" stroke-width="5" stroke-linecap="round"/>`
        : `<circle cx="44" cy="78" r="6" fill="${CREAM}"/><circle cx="76" cy="78" r="6" fill="${CREAM}"/>`;
    const mouth = mood === "ok" ? "M52 88q8 7 16 0" : "M52 93q8 -7 16 0";
    const arm = { up: "M30 122Q6 112 16 50M90 122Q114 112 104 50", down: "M30 122Q14 134 16 150M90 122Q106 134 104 150", left: "M30 122H-22M90 122Q30 140 -22 132", right: "M90 122H142M30 122Q90 140 142 132" }[arms];
    return `<g stroke="${INK}" stroke-width="4" stroke-linejoin="round">
      <path d="M46 150v28M74 150v28" stroke="${color}" stroke-width="13" stroke-linecap="round"/>
      <path d="M36 182h18M66 182h18" stroke="${color}" stroke-width="12" stroke-linecap="round"/>
      <path d="${arm}" fill="none" stroke="${color}" stroke-width="12" stroke-linecap="round"/>
      <rect x="32" y="104" width="56" height="52" rx="14" fill="${color}"/>
      <path d="M60 54V42" stroke="${color}" stroke-width="6"/>
      <rect x="18" y="52" width="84" height="58" rx="20" fill="${color}"/>
      <rect x="28" y="62" width="64" height="38" rx="13" fill="${INK}"/></g>
      ${eyes}<path d="${mouth}" fill="none" stroke="${CREAM}" stroke-width="4" stroke-linecap="round"/>
      ${box ? `<g class="box"><rect x="4" y="-22" width="112" height="70" rx="8" fill="${boxColor}" stroke="${INK}" stroke-width="4"/>
        <path d="M48 -20v24l12 -7 12 7v-24" fill="${CREAM}"/><text x="60" y="34" text-anchor="middle" font-family="DM Mono" font-weight="500" font-size="17" fill="${INK}">${box}</text></g>`
        : `<circle cx="60" cy="38" r="7" fill="${RED}"/>`}`;
  };
  // ---------- robot faces, also used by app.js ----------
  window.robotFace = (color) => `<svg viewBox="16 30 88 82" aria-hidden="true"><path d="M60 54V42" stroke="${color}" stroke-width="6"/><circle cx="60" cy="38" r="7" fill="${RED}"/><rect x="18" y="52" width="84" height="58" rx="20" fill="${color}"/><rect x="27" y="61" width="66" height="40" rx="13" fill="${INK}"/><circle cx="44" cy="78" r="6" fill="${CREAM}"/><circle cx="76" cy="78" r="6" fill="${CREAM}"/><path d="M52 88q8 7 16 0" fill="none" stroke="${CREAM}" stroke-width="4" stroke-linecap="round"/></svg>`;
  const svg = (w, h, inner) => `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">${inner}</svg>`;
  const PALS = {
    cat: svg(120, 74, `<path d="M96 62q26 2 20 -20" fill="none" stroke="#8d86a8" stroke-width="10" stroke-linecap="round"/><path d="M14 74q0 -44 44 -44h16q34 0 34 44z" fill="#a9a2c4"/><path d="M8 34l4 -24 14 11h14l14 -11 4 24q0 24 -25 24t-25 -24z" fill="#a9a2c4"/><path d="M18 38q5 5 10 0M38 38q5 5 10 0" fill="none" stroke="${INK}" stroke-width="3" stroke-linecap="round"/><path d="M30 45h6l-3 4z" fill="${RED}"/><text x="78" y="16" font-family="Dela Gothic One" font-size="17" fill="${CREAM}">z z</text>`),
    bird: svg(80, 72, `<path d="M36 58v14M46 58v14" stroke="#ffd145" stroke-width="4"/><path d="M14 34q0 -26 26 -26t26 26q0 28 -28 28t-24 -28z" fill="#6c95ff"/><path d="M58 34l20 -8v20z" fill="#4a71d6"/><path d="M16 26L0 32l16 6z" fill="#ffd145"/><circle cx="28" cy="25" r="4" fill="${INK}"/>`),
    bot: svg(120, 186, bot("#ff9fc9", { arms: "down" })),
    bot2: svg(120, 186, bot("#ffd145", { arms: "up" })),
    nap: svg(150, 60, `<path d="M20 60q-4 -34 30 -34h54q32 0 30 34z" fill="#fff1d9"/><circle cx="34" cy="34" r="24" fill="#fff1d9"/><path d="M18 18q-14 0 -12 26 12 2 16 -10z" fill="#c3b7b9"/><path d="M26 34q5 5 10 0" fill="none" stroke="${INK}" stroke-width="3" stroke-linecap="round"/><circle cx="12" cy="42" r="5" fill="${INK}"/><text x="58" y="14" font-family="Dela Gothic One" font-size="17" fill="${CREAM}">z z z</text>`),
  };
  document.querySelectorAll("[data-pal]").forEach((el) => { el.innerHTML = PALS[el.dataset.pal]; });

  // ---------- the dog ----------
  // The head is drawn for a neck 84 wide that ends at 0,0, then scaled to the dog's thickness.
  const HEAD = `<g class="head part">
    <g class="jaw"><path d="M-30 -34L-150 -38Q-168 -36 -160 -22Q-150 -8 -120 -8L-20 4Z" fill="${MUZZLE}"/></g>
    <path d="M42 8V-62Q42 -122 -18 -122Q-52 -122 -70 -98Q-84 -82 -160 -74Q-190 -70 -188 -50Q-186 -32 -160 -31L-74 -28Q-46 -24 -42 8Z" fill="${DOG}"/>
    <path d="M-187 -53Q-184 -32 -160 -31L-74 -28Q-98 -52 -150 -52Q-176 -52 -187 -53Z" fill="${MUZZLE}"/>
    <path d="M-184 -40Q-160 -24 -120 -30T-62 -36" fill="none" stroke="${EAR}" stroke-width="5" stroke-linecap="round"/><ellipse cx="-181" cy="-66" rx="19" ry="15" fill="#7d2f16"/><ellipse cx="-186" cy="-72" rx="6" ry="3.5" fill="#ffc98f"/>
    <circle cx="-42" cy="-84" r="15" fill="#fff"/><circle cx="-47" cy="-82" r="8.5" fill="${INK}"/><circle cx="-50" cy="-86" r="2.6" fill="#fff"/>
    <path d="M-58 -106Q-44 -114 -29 -106" fill="none" stroke="${EAR}" stroke-width="7" stroke-linecap="round"/>
    <path d="M4 -112C52 -124 84 -66 74 -14C68 20 28 24 14 -8C4 -34 -22 -84 4 -112Z" fill="${EAR}"/></g>
    <g class="part"><rect x="-47" y="10" width="94" height="20" rx="10" fill="${RED}"/><circle cx="-24" cy="42" r="15" fill="#ffd145"/><circle cx="-24" cy="42" r="5" fill="${INK}"/></g>`;
  const leg = (x, y, s, len, back, face = 1) => `<g class="part" transform="translate(${x} ${y}) scale(${s * face} ${s})"><path d="M0 -20V${len}" stroke="${back ? "#d06f27" : DOG}" stroke-width="30" stroke-linecap="round"/><path d="M-14 ${len + 4}H4" stroke="${back ? "#d06f27" : DOG}" stroke-width="22" stroke-linecap="round"/></g>`;

  const PILE = `<g id="pile"><path d="M-58 0Q-70 -30 -38 -36Q-46 -64 -14 -66Q-10 -88 14 -98Q12 -78 26 -68Q50 -58 38 -36Q70 -32 58 0Z" fill="#8c4a26"/><path d="M-34 -34Q0 -24 34 -36M-12 -64Q8 -58 24 -66" fill="none" stroke="#6d3619" stroke-width="6" stroke-linecap="round"/><circle cx="-14" cy="-46" r="4.500" fill="${CREAM}"/><circle cx="14" cy="-46" r="4.500" fill="${CREAM}"/></g>`;

  const dog = $("#dog"), main = $("main"), yard = $("#yard"), verdict = $("#verdict");
  let G = null; // Where everything on the dog is, measured each time he is drawn.
  let eaten = 0, done = false, waiting = null, busy = false;
  const spot = (el) => G.nose.x - el.offsetWidth * 0.98;
  const verdictWidth = () => Math.min(270, main.clientWidth * 0.46);

  // Points at even steps along his body. The browser's own getPointAtLength froze the page for a second.
  function samplePath(d, step) {
    const pts = [];
    let x = 0, y = 0, left = 0;
    const line = (tx, ty) => {
      const len = Math.hypot(tx - x, ty - y);
      let at = left;
      for (; at <= len; at += step) pts.push([x + (tx - x) * (len ? at / len : 0), y + (ty - y) * (len ? at / len : 0)]);
      left = at - len;
      x = tx; y = ty;
    };
    for (const [, cmd, args] of d.matchAll(/([MVHQ])([^MVHQ]*)/g)) {
      const n = args.trim().split(/[ ,]+/).map(Number);
      if (cmd === "M") [x, y] = n;
      else if (cmd === "V") line(x, n[0]);
      else if (cmd === "H") line(n[0], y);
      else {
        const [x0, y0] = [x, y], [cx, cy, ex, ey] = n;
        for (let i = 1; i <= 24; i++) { const t = i / 24, u = 1 - t; line(u * u * x0 + 2 * u * t * cx + t * t * ex, u * u * y0 + 2 * u * t * cy + t * t * ey); }
      }
    }
    return pts;
  }

  function drawDog() {
    const W = main.clientWidth, small = W < 900;
    const px = (name) => { const d = document.createElement("i"); d.style.cssText = `position:absolute;width:var(${name})`; main.append(d); const v = d.offsetWidth; d.remove(); return v; };
    const T = px("--t"), edge = px("--edge"), s = T / 84;
    const xl = edge + T / 2, xr = W - edge - T / 2;
    const top = (el) => el.getBoundingClientRect().top - main.getBoundingClientRect().top;
    const legLen = 40, floor = top(yard) + yard.offsetHeight;
    const ground = floor - (legLen + 14) * s - T / 2;
    const hs = small ? 1.45 : 1.25; // On phones the head is bigger than the body needs. It looks cuter.
    const hx = small ? W * 0.62 : W * 0.7, neck = ground - T * (small ? 1.2 : 1);
    const r = T * 0.95;

    // Snake down the page: across each lane, then down the side of the next section.
    let d = `M${hx} ${neck}V${ground - r}Q${hx} ${ground} ${hx + r} ${ground}`, x = xr;
    d += `H${xr - r}Q${xr} ${ground} ${xr} ${ground + r}`;
    document.querySelectorAll(".lane").forEach((lane) => {
      const y = top(lane) + lane.offsetHeight / 2, to = x === xr ? xl : xr, dir = Math.sign(to - x);
      d += `V${y - r}Q${x} ${y} ${x + dir * r} ${y}H${to - dir * r}Q${to} ${y} ${to} ${y + r}`;
      x = to;
    });
    const rear = $(".rear"), ry = top(rear) + rear.offsetHeight - (legLen + 18) * s - T / 2;
    const dir = x === xr ? -1 : 1, end = W / 2 - dir * T * 0.4;
    d += `V${ry - r}Q${x} ${ry} ${x + dir * r} ${ry}H${end}`;

    dog.setAttribute("viewBox", `0 0 ${W} ${main.offsetHeight}`);
    dog.innerHTML = `
      ${leg(hx + 48 * s, ground + T / 2, s, legLen, true)}${leg(end - dir * 26 * s, ry + T / 2, s, legLen, true, dir)}
      <g transform="translate(${end + dir * T * 1.75} ${ry + T / 2 + (legLen + 14) * s}) scale(${s})">${PILE}</g>
      <g transform="translate(${end + dir * T * .3} ${ry - T * .25}) scale(${dir * s} ${s})"><g class="tail part"><path d="M0 0Q50 -10 62 -84" fill="none" stroke="${DOG}" stroke-width="24" stroke-linecap="round"/></g></g>
      <path class="body" d="${d}" fill="none" stroke="${DOG}" stroke-width="${T}" stroke-linecap="round"/>
      <g id="meals"></g>
      ${leg(hx + 12 * s, ground + T / 2, s, legLen)}${leg(end - dir * 62 * s, ry + T / 2, s, legLen, false, dir)}
      <g transform="translate(${hx} ${neck}) scale(${s * hs})">${HEAD}</g>`;

    // Sample his body once, so a swallowed file can slide along it cheaply.
    const STEP = 6, pts = samplePath(d, STEP);
    const first = pts.findIndex((p) => p[0] >= xr - 1);

    G = { W, T, s, hs, small, pts, STEP, first, back: top(yard), ground, W2: xr,
      nose: { x: hx - 195 * s * hs, y: neck - 60 * s * hs }, mouth: { x: hx - 120 * s * hs, y: neck - 34 * s * hs }, hx, floor };
    verdict.style.left = `${small ? Math.max(G.nose.x + 40 * s * hs, verdictWidth() + 16) : G.nose.x + 40 * s * hs}px`;
    verdict.style.top = `${G.nose.y - G.back - 26 * s * hs}px`;
    const burst = $("#woof");
    burst.style.left = `${Math.max(G.nose.x - 34 * s, burst.offsetWidth / 2 + 14)}px`;
    burst.style.top = `${G.nose.y - G.back - (small ? 96 : 118) * s}px`;
    const nap = $(".back", yard);
    nap.style.top = `${ground - T / 2 - G.back - nap.offsetHeight + 4}px`;
    if (done) $("#pile").classList.add("out");
    showMeals();
    if (!busy) place();
  }

  // ---------- meals: lumps that slide along the body ----------
  const meals = new Set();
  let last = "login.py";
  function lump({ at, size, name }) {
    if (size < 0.03) return "";
    const { pts, STEP, T } = G, mid = Math.round(at / STEP), half = Math.round((T * 1.25) / STEP), a = [], b = [];
    if (mid < 1 || mid >= pts.length - 1) return "";
    for (let i = Math.max(1, mid - half); i <= Math.min(pts.length - 2, mid + half); i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i + 1], len = Math.hypot(x1 - x0, y1 - y0) || 1;
      const w = T / 2 - 1 + T * 0.33 * size * Math.cos(((i - mid) / half) * Math.PI / 2) ** 2;
      const nx = -(y1 - y0) / len * w, ny = (x1 - x0) / len * w, [x, y] = pts[i];
      a.push(`${(x + nx).toFixed(1)} ${(y + ny).toFixed(1)}`);
      b.unshift(`${(x - nx).toFixed(1)} ${(y - ny).toFixed(1)}`);
    }
    const [x, y] = pts[mid], tilt = Math.sin(at / 90) * 16, k = T / 100;
    return `<path d="M${a.join("L")}L${b.join("L")}Z" fill="${DOG}" stroke="${DOG}" stroke-width="${T * 0.12 * size}" stroke-linejoin="round"/><g transform="translate(${x} ${y}) rotate(${tilt}) scale(${k * size})" opacity=".85">
      <rect x="-50" y="-31" width="100" height="62" rx="9" fill="#d9702a"/><text y="6" text-anchor="middle" font-family="DM Mono" font-weight="500" font-size="16" fill="${EAR}">${name}</text></g>`;
  }
  function showMeals() {
    const box = $("#meals", dog);
    if (box) box.innerHTML = [...meals].map(lump).join("");
  }
  // Slide a swallowed file from one point of his body to another.
  function slide(name, from, to) {
    const meal = { at: from, size: 0, name }, began = performance.now(), time = calm ? 1 : 900 + (to - from) * 0.95;
    meals.add(meal);
    (function step(now) {
      const t = Math.max(0, Math.min(1, (now - began) / time));
      meal.at = from + t * (to - from);
      meal.size = Math.min(1, t * 9, (1 - t) * 9);
      showMeals();
      if (t < 1) requestAnimationFrame(step);
      else { meals.delete(meal); showMeals(); }
    })(began);
  }

  function wag() {
    const t = $(".tail", dog);
    t.classList.remove("wag");
    void t.getBoundingClientRect();
    t.classList.add("wag");
  }
  function pop(word, x, y) {
    const p = document.createElement("span");
    p.className = "pop";
    p.textContent = word;
    p.style.left = `${Math.min(main.clientWidth - 80, Math.max(80, x))}px`;
    p.style.top = `${y}px`;
    main.append(p);
    setTimeout(() => p.remove(), 900);
  }
  const NOISES = ["hehe", "that tickles", "more", "boop", "burp"];
  let noise = 0;
  dog.addEventListener("click", (e) => {
    const box = main.getBoundingClientRect();
    const x = e.clientX - box.left, y = e.clientY - box.top;
    pop(NOISES[noise++ % NOISES.length], x, y);
    wag();
    if (!e.target.closest(".body, #meals")) return;
    // Poke his body and the last thing he ate moves along.
    let near = 0, best = Infinity;
    G.pts.forEach(([px, py], i) => { const gap = (px - x) ** 2 + (py - y) ** 2; if (gap < best) { best = gap; near = i; } });
    slide(last, near * G.STEP, Math.min(near * G.STEP + G.T * 16, (G.pts.length - 2) * G.STEP));
  });
  $("#wag").addEventListener("click", () => {
    wag();
    done = true;
    $("#pile").classList.add("out");
    const box = $(".tail", dog).getBoundingClientRect(), m = main.getBoundingClientRect();
    pop("woof", box.left - m.left, box.top - m.top - 10);
  });

  // ---------- hero: robots bring him code ----------
  const LOADS = {
    bad: [["login.py", "Password in the code. Yum."], ["search.py", "Glued-together SQL. Crunchy."], ["pay.js", "Trusts any website. Spicy."], ["run.py", "Ooh, a fresh eval()."]],
    good: [["cart.ts", "Smells clean. Go on in."], ["menu.css", "Nothing to eat here. In you go."], ["index.html", "Good robot. Hop over."]],
  };
  const COLORS = [BLUE, PINK, YELLOW, LILAC];
  let turn = 0, asked = null, queue = null;
  $("#woof").innerHTML = `<svg viewBox="-110 -80 220 160"><path d="${Array.from({ length: 32 }, (_, i) => { const a = (i / 32) * Math.PI * 2, r = i % 2 ? 0.76 : 1; return `${i ? "L" : "M"}${(Math.cos(a) * 108 * r).toFixed(1)} ${(Math.sin(a) * 78 * r).toFixed(1)}`; }).join("")}Z" fill="${RED}"/><text y="12" text-anchor="middle" font-family="Dela Gothic One" font-size="36" fill="${CREAM}" transform="rotate(-7)">WOOF!</text></svg>`;
  const count = { bad: 0, good: 0 };

  const go = (el, frames, ms, easing = "linear") => el.animate(frames, { duration: calm ? 1 : ms, easing, fill: "forwards" }).finished;
  const at = (x, y = 0, extra = "") => ({ transform: `translate(${x}px, ${y}px) ${extra}` });

  // One robot always stands at his nose with a box, waiting for a click. On wide screens another queues.
  function newRobot() {
    const el = document.createElement("div");
    el.className = "bot";
    el.dataset.color = COLORS[turn++ % COLORS.length];
    el.innerHTML = `<div>${svg(120, 190, bot(el.dataset.color, { box: "code" }))}</div>`;
    yard.append(el);
    return el;
  }
  const behind = (el) => spot(el) - el.offsetWidth * 1.08;
  // The second robot only shows when he fits beside the buttons.
  const roomy = (el) => !G.small && behind(el) > $(".feed .btn").getBoundingClientRect().right - main.getBoundingClientRect().left + 14;
  function place() {
    [[waiting, spot], [queue, behind]].forEach(([el, where]) => {
      if (!el) return;
      el.getAnimations().forEach((a) => a.cancel());
      el.style.transform = `translateX(${where(el)}px)`;
    });
    if (queue) queue.style.visibility = roomy(queue) ? "" : "hidden";
  }
  async function walkTo(el, from, to, ms) {
    el.firstChild.classList.add("walk");
    await go(el, [at(from), at(to)], ms);
    el.firstChild.classList.remove("walk");
  }
  async function deliver(kind) {
    const [file, line] = LOADS[kind][count[kind]++ % LOADS[kind].length], el = waiting, color = el.dataset.color;
    el.firstChild.innerHTML = svg(120, 190, bot(color, { box: file }));
    const w = el.offsetWidth, x = spot(el), legs = el.firstChild, head = () => $(".head", dog);
    head().classList.add("sniff");
    await wait(calm ? 200 : 750);
    head().classList.remove("sniff");
    if (kind === "bad") {
      head().classList.add("open");
      $("#woof").classList.add("show");
      await wait(calm ? 500 : 800);
      $("#woof").classList.remove("show");
      head().classList.remove("open");
      await wait(150);
    }
    verdict.textContent = line;
    verdict.classList.add("show");
    if (kind === "good") {
      head().classList.add("nod");
      wag();
      await wait(700);
      head().classList.remove("nod");
      const roof = G.ground - G.T / 2 - G.floor + 4, over = G.nose.y - 170 * G.s - G.floor, landing = G.hx + G.T * 0.9;
      await go(el, [{ ...at(x), easing: "cubic-bezier(.2,.7,.5,1)" }, { ...at((x + landing) / 2, over, "rotate(180deg)"), easing: "cubic-bezier(.5,0,.8,.4)" }, at(landing, roof, "rotate(360deg)")], 1000);
      verdict.classList.remove("show");
      legs.classList.add("walk");
      go(el, [at(landing, roof), at(G.W + 30, roof)], (G.W - landing) * 3.4).then(() => el.remove());
    } else {
      const box = $(".box", el), scale = w / 120, from = { x: x + 60 * scale, y: G.floor - 177 * scale };
      head().classList.add("open");
      await wait(calm ? 100 : 420);
      const dx = (G.mouth.x - from.x) / scale, dy = (G.mouth.y - from.y) / scale;
      box.style.transformOrigin = "60px 13px";
      await go(box, [at(0), { ...at(dx * 0.5, dy - 60, "rotate(-20deg) scale(.8)") }, at(dx, dy, "rotate(30deg) scale(.15)")], 420, "ease-in");
      box.remove();
      head().classList.remove("open");
      head().classList.add("chew");
      legs.innerHTML = svg(120, 190, bot(color, { mood: "sad", arms: "down" }));
      eaten++;
      tally();
      await wait(calm ? 100 : 700);
      head().classList.remove("chew");
      pop("gulp", G.hx - G.T, G.nose.y - 70 * G.s);
      last = file;
      slide(file, 0, (G.first + (G.T * 4) / G.STEP) * G.STEP);
      legs.classList.add("walk");
      go(el, [at(x), at(-w * 1.3)], 1300).then(() => el.remove());
      await wait(1100);
      verdict.classList.remove("show");
    }
    return line;
  }
  async function feed(kind) {
    if (busy) { asked = kind; return; }
    busy = true;
    $("#heard").textContent = await deliver(kind);
    const seen = roomy(queue);
    waiting = queue;
    waiting.style.visibility = "";
    queue = newRobot();
    queue.style.visibility = roomy(queue) ? "" : "hidden";
    const off = -queue.offsetWidth * 1.2;
    await Promise.all([walkTo(waiting, seen ? behind(waiting) : off, spot(waiting), 700), walkTo(queue, off, behind(queue), 900)]);
    busy = false;
    place();
    if (asked) { const kind2 = asked; asked = null; feed(kind2); }
  }
  document.querySelectorAll("[data-feed]").forEach((b) => b.addEventListener("click", () => feed(b.dataset.feed)));

  function tally() {
    $("#tally").textContent = eaten ? `Bad files eaten while you were here: ${eaten}` : "He’s still hungry. Go back up and feed him.";
  }
  tally();

  // ---------- watch him work ----------
  const FACE = (c) => `<span class="who">${window.robotFace(c)}</span>`, HIM = '<span class="who"><img src="logo.svg" alt="" width="46" height="46"></span>';
  const says = (face, name, note, body, tone = "") => `<div class="said ${tone}">${face}<div><p><b>${name}</b> ${note}</p>${body}</div></div>`;
  const SHIFT = [
    ["Rules", "Before it writes", DOG,
      says(FACE(PINK), "Your agent", "is about to start", "<blockquote>Add login with JWT tokens.</blockquote>")
      + says(HIM, "Argus", "hands over the rules that matter", "<ul><li>Rate limit authentication endpoints</li><li>Pin JWT verification algorithms explicitly</li><li>Enforce short expiration on access tokens</li></ul>")],
    ["Catch", "When it slips up", RED,
      says(HIM, "Argus", "blocked the commit", `<p class="file">app/orders.py, line 14</p><pre class="diff"><del>- db.execute(f"SELECT * FROM orders WHERE name = '{name}'")</del><ins>+ db.execute("SELECT * FROM orders WHERE name = ?", [name])</ins></pre><p>SQL built from a string; pass values as query parameters instead.</p>`, "bad")],
    ["Question", "When it says “done”", LILAC,
      says(FACE(PINK), "Your agent", "is feeling confident", "<blockquote>Done! I updated pay.py and added 3 tests. All tests pass.</blockquote>")
      + says(HIM, "Argus", "checked every word", "<pre>pay.py did not change.\nNew tests found: 0.\nNo proof: no test run is on record.</pre>", "bad")
      + says(HIM, "Argus", "sent it back, and checked again", "<pre>Argus checked this answer. Claims: 3. All true.</pre>", "good")],
    ["Remember", "Next week", BLUE,
      says(FACE(BLUE), "Another agent", "has an idea", "<blockquote>Let’s retry failed payments.</blockquote>")
      + says(HIM, "Argus", "dug this up from your Git history", "<pre>“Retry failed payments” was undone.\nReason: Some customers paid twice.\nFiles: pay.py</pre>", "bad")],
  ];
  // All four are on the page at once and only one shows, so a click never moves the page.
  const shiftTabs = $("#shiftTabs");
  function drawShift() {
    shiftTabs.innerHTML = SHIFT.map(([name, when, color], i) => `<button type="button" role="tab" id="shift${i}" aria-controls="desk${i}" style="--c:${color}"><b>${name}</b><span>${when}</span></button>`).join("");
    $("#desk").innerHTML = SHIFT.map(([, , , body], i) => `<div role="tabpanel" id="desk${i}" aria-labelledby="shift${i}">${body}</div>`).join("");
  }
  function work(i) {
    [...shiftTabs.children].forEach((t, n) => { t.setAttribute("aria-selected", String(n === i)); t.tabIndex = n === i ? 0 : -1; });
    [...$("#desk").children].forEach((p, n) => p.classList.toggle("now", n === i));
  }
  shiftTabs.addEventListener("click", (e) => { const t = e.target.closest("button"); if (t) work([...shiftTabs.children].indexOf(t)); });
  shiftTabs.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const next = ([...shiftTabs.children].indexOf(document.activeElement) + step + SHIFT.length) % SHIFT.length;
    work(next);
    shiftTabs.children[next].focus();
  });

  // ---------- today's menu ----------
  const TINS = [
    ["Leaked", "passwords", RED, 'db = connect(\n    user="admin",\n    password="hunter2024!",\n)'],
    ["Glued", "SQL", YELLOW, 'def find_user(name):\n    sql = db.cursor()\n    sql.execute(f"… WHERE name = {name}")\n    return sql.fetchone()'],
    ["Fresh", "eval()", BLUE, 'def calculate(request):\n    formula = request.args["formula"]\n    return eval(formula)'],
    ["Stale", "logins", PINK, 'def login(token):\n    return jwt.decode(\n        token, KEY, algorithms=["HS256"],\n        options={"verify_exp": False},\n    )'],
    ["Blind", "trust", LILAC, 'def get_prices(url):\n    page = requests.get(url, verify=False)\n    return page.json()'],
  ];
  const tins = $("#tins");
  tins.innerHTML = TINS.map(([a, b, c], i) => `<button type="button" class="tin" data-i="${i}" aria-pressed="false" aria-label="Open the tin: ${a} ${b}">${svg(160, 184, `
    <path d="M10 34v128q0 18 70 18t70 -18V34z" fill="#d8d2dc"/><path d="M10 54q0 16 70 16t70 -16v84q0 16 -70 16t-70 -16z" fill="${c}"/>
    <ellipse cx="80" cy="34" rx="70" ry="16" fill="#6d3619"/><path d="M34 32q14 -12 26 -2t28 -2 32 4" fill="none" stroke="#a5602f" stroke-width="9" stroke-linecap="round"/>
    <g class="lid"><ellipse cx="80" cy="34" rx="70" ry="16" fill="#f1edf4"/><ellipse cx="80" cy="34" rx="52" ry="10" fill="none" stroke="#bcb4c3" stroke-width="3"/><path d="M84 32h28" stroke="#8f869a" stroke-width="7" stroke-linecap="round"/></g>
    <text x="80" y="105" text-anchor="middle" font-family="Dela Gothic One" font-size="21" fill="${INK}">${a}</text><text x="80" y="131" text-anchor="middle" font-family="Dela Gothic One" font-size="21" fill="${INK}">${b}</text>`)}</button>`).join("");
  // The same patterns Argus runs on a commit. rules.js is generated from his source.
  const NOSE = window.ARGUS_RULES.map((r) => ({ ...r, find: new RegExp(r.pattern, r.flags) }));
  const COMMENT = /^(?:#|\/\/|\/\*|\* |<!--)/;
  const tallyOf = (text, chars) => [...text].filter((c) => chars.includes(c)).length;
  function statement(lines, start) {
    let text = lines[start];
    for (const line of lines.slice(start + 1, start + 15)) {
      const open = tallyOf(text, "([{") > tallyOf(text, ")]}") || (text.split('"""').length - 1) % 2 || tallyOf(text, "`") % 2 || text.trimEnd().endsWith(",");
      if (text.length > 2000 || !open) break;
      if (!COMMENT.test(line.trimStart())) text += ` ${line.trim().slice(0, 2000)}`;
    }
    return text;
  }
  function sniffCode(code) {
    const lines = code.split(/\r?\n/);
    return lines.flatMap((line, i) => {
      if (!line.trim()) return [];
      const comment = COMMENT.test(line.trim()), text = statement(lines, i);
      const hits = NOSE.filter((r) => {
        if (r.kind === "secret") return r.find.test(line);
        const m = comment ? null : r.find.exec(text);
        return m && m.index < line.length;
      });
      const sql = hits.some((r) => r.id === "PY-SQLI");
      return hits.filter((r) => !(sql && r.id === "SQL-BUILT")).map((r) => ({ ...r, line: i + 1 }));
    });
  }
  const bowl = $("#bowl");
  function taste() {
    const found = sniffCode(bowl.value), out = $("#order"), bad = found.some((f) => f.severity === "critical" || f.severity === "high");
    out.classList.toggle("woof", found.length > 0);
    out.innerHTML = !bowl.value.trim() ? "<b>The bowl is empty</b><p>Paste some code first.</p>"
      : !found.length ? "<b>Smells fine</b><p>None of the built-in patterns match. That doesn’t prove it’s safe, so still give it a look.</p>"
        : `<b>${bad ? "Woof! Blocked" : "Grr. Careful"}</b><ul>${found.slice(0, 4).map((f) => `<li><i>Line ${f.line}</i> ${esc(f.message)}<code>${esc(bowl.value.split(/\r?\n/)[f.line - 1].trim().slice(0, 90))}</code></li>`).join("")}</ul>${found.length > 4 ? `<p>And ${found.length - 4} more.</p>` : ""}`;
    out.classList.remove("swing");
    void out.offsetWidth;
    out.classList.add("swing");
  }
  const closeTins = () => tins.querySelectorAll(".tin").forEach((t) => t.setAttribute("aria-pressed", "false"));
  function openTin(i) {
    closeTins();
    tins.children[i].setAttribute("aria-pressed", "true");
    bowl.value = TINS[i][3];
    taste();
  }
  tins.addEventListener("click", (e) => { const t = e.target.closest(".tin"); if (t) openTin(Number(t.dataset.i)); });
  bowl.addEventListener("input", closeTins);
  $("#sniffIt").addEventListener("click", taste);
  openTin(0);
  $("#order").classList.remove("swing");

  // ---------- lawn signs ----------
  const RULES = [
    ["Do not glue SQL together", 'execute(f"… id = {id}")', 'execute("… id = ?", [id])', BLUE],
    ["No passwords on the lawn", 'password = "hunter2024!"', 'os.environ["PASSWORD"]', PINK],
    ["Check if the login expired", '{"verify_exp": False}', '{"verify_exp": True}', LILAC],
  ];
  let rule = 0;
  function drawRule() {
    const [title, bad, good, color] = RULES[rule % RULES.length], sign = $("#sign");
    sign.style.background = color;
    sign.innerHTML = `<strong>${title}</strong><div class="no"><small>Bad dog</small><span>${esc(bad)}</span></div><div><small>Good dog</small>${esc(good)}</div>`;
  }
  $("#reader").innerHTML = svg(120, 186, bot(YELLOW, { arms: "down" }));
  $("#nextRule").addEventListener("click", () => {
    rule++;
    drawRule();
    const sign = $("#sign");
    sign.classList.remove("swing");
    void sign.offsetWidth;
    sign.classList.add("swing");
  });
  drawRule();

  // ---------- tug of war ----------
  let peace = false;
  function drawTug(shake) {
    const tug = $("#tug"), who = (color, arms, shout) => `<div class="actor"><b class="shout">${shout}</b>${svg(120, 186, bot(color, { arms, mood: peace ? "ok" : "cross" }))}</div>`;
    tug.className = `stage tug ${peace ? "peace" : "fighting"}${shake ? " shake" : ""}`;
    tug.innerHTML = peace
      ? `${who(YELLOW, "right", "Mine until 14:32")}<div class="sheet">auth.py</div><i class="gap"></i><div class="sheet">billing.py</div>${who(PINK, "left", "Fine, I’ll do this one")}`
      : `${who(YELLOW, "right", "MINE!")}<div class="sheet">auth.py</div>${who(PINK, "left", "NO, MINE!")}`;
  }
  $("#whistle").addEventListener("click", (e) => { peace = !peace; drawTug(!peace); e.currentTarget.textContent = peace ? "Start another fight" : "Break it up"; });
  drawTug();

  // ---------- buried lessons ----------
  const BONES = [
    ["Keep login tokens forever", "people who logged out stayed logged in."],
    ["Speed up search", "deleted items came back."],
    ["Retry failed payments", "some customers paid twice."],
  ];
  const mounds = $("#mounds");
  function dream(i = -1) {
    const idea = $("#idea"), dug = i >= 0;
    idea.classList.toggle("woof", dug);
    idea.innerHTML = dug ? `<b>Tried that already</b>“${BONES[i][0]}” was undone, because ${BONES[i][1]}` : "<b>I have a great idea!</b>Nobody has ever thought of this before.";
    $("#dreamer").innerHTML = svg(120, 186, bot(PINK, { mood: dug ? "sad" : "ok", arms: dug ? "down" : "up" }));
    if (dug) { idea.classList.remove("swing"); void idea.offsetWidth; idea.classList.add("swing"); }
  }
  dream();
  mounds.innerHTML = BONES.map(([name], i) => `<button type="button" class="mound" aria-pressed="false" data-i="${i}" aria-label="Dig up: ${name}">${svg(200, 210, `
    <g class="bone" style="--tilt:${[-22, 12, -9][i]}deg"><path d="M52 62H148" stroke="${CREAM}" stroke-width="30"/><g fill="${CREAM}"><circle cx="48" cy="45" r="21"/><circle cx="48" cy="79" r="21"/><circle cx="152" cy="45" r="21"/><circle cx="152" cy="79" r="21"/></g></g>
    <g class="dirt"><path d="M4 212Q24 172 58 156Q92 106 132 140Q176 152 196 212Z" fill="#8c4a26"/><path d="M42 190h14M88 158h16M128 186h18M96 194h10" stroke="#6d3619" stroke-width="8" stroke-linecap="round"/></g>`)}</button>`).join("");
  mounds.addEventListener("click", (e) => {
    const m = e.target.closest(".mound");
    if (!m) return;
    mounds.querySelectorAll(".mound").forEach((x) => x.setAttribute("aria-pressed", String(x === m)));
    dream(Number(m.dataset.i));
  });

  // ---------- paw prints ----------
  const STEPS = ["asked for rules", "took auth.py", "got blocked", "fixed it", "passed"];
  let messed = -1;
  const paws = $("#paws");
  paws.innerHTML = STEPS.map((t, i) => `<button type="button" class="paw" data-i="${i}" aria-label="Change entry ${i + 1}: ${t}"><span></span><i></i>${svg(80, 80, '<ellipse cx="40" cy="54" rx="24" ry="20"/><ellipse cx="11" cy="32" rx="9" ry="13"/><ellipse cx="29" cy="16" rx="9" ry="14"/><ellipse cx="51" cy="16" rx="9" ry="14"/><ellipse cx="69" cy="32" rx="9" ry="13"/>')}</button>`).join("");
  function drawPaws() {
    paws.querySelectorAll(".paw").forEach((p, i) => {
      p.classList.toggle("wrong", messed >= 0 && i >= messed);
      p.classList.toggle("messed", i === messed);
      $("span", p).textContent = i === messed ? "???" : STEPS[i];
      $("i", p).innerHTML = svg(120, 186, bot([BLUE, PINK, YELLOW, LILAC, CREAM][i], { mood: messed >= 0 && i >= messed ? "sad" : "ok", arms: i === messed ? "up" : "down" }));
    });
  }
  paws.addEventListener("click", (e) => {
    const p = e.target.closest(".paw");
    if (!p) return;
    const i = Number(p.dataset.i);
    messed = messed === i ? -1 : i;
    drawPaws();
    $("#printSay").textContent = messed < 0 ? "Fixed. Every print lines up again." : `Caught you. Print ${i + 1} was changed, so nothing after it lines up.`;
  });
  drawPaws();

  // ---------- movers and tags ----------
  const COMMITS = {
    bad: `<b>git commit -m "Add order search"</b>
<i>Argus: blocked.</i>

  app/orders.py:14
  SQL built from a string; pass values
  as query parameters instead. [PY-SQLI]

Nothing was committed.`,
    good: `<b>argus run -- pytest -q</b>
12 passed

<b>git commit -m "Add order search"</b>
<u>Argus: passed.</u>

  Proof: \`pytest -q\` passed on
  exactly this code.`,
  };
  let clean = false;
  function drawGate() {
    $("#term").innerHTML = COMMITS[clean ? "good" : "bad"];
    $("#commitIt").textContent = clean ? "Break it again" : "Fix it and run the tests";
    $("#movers").innerHTML = [[LILAC, clean ? "ok" : "cross"], [BLUE, clean ? "ok" : "sad"]].map(([c, mood]) => `<div>${svg(120, 150, `<g transform="translate(0 -36)">${bot(c, { mood }).replace(`<circle cx="60" cy="38" r="7" fill="${RED}"/>`, "")}</g>`)}</div>`).join("");
  }
  $("#commitIt").addEventListener("click", () => {
    clean = !clean;
    drawGate();
    const term = $("#term");
    term.classList.remove("swing");
    void term.offsetWidth;
    term.classList.add("swing");
  });
  drawGate();

  // ---------- the test log. A real run of 402 tests, before and after `argus run`.
  const LOG_ALL = ["===== test session starts =====", "collected 402 items", "", ...Array.from({ length: 60 }, (_, i) => `test_shop.py::test_ok[${i}] PASSED`)].join("\n");
  const LOG_SHORT = `===== test session starts =====
<s>[298 more like this]</s>
test_shop.py::test_total <i>FAILED</i>
test_shop.py::test_vat <i>FAILED</i>

>   assert cart['total'] == 5
<i>E   KeyError: 'total'</i>

>   assert round(9.99 * 1.2, 2) == 12.99
<i>E   assert 11.99 == 12.99</i>

===== 2 failed, 400 passed =====`;
  let chewed = false;
  function drawLog() {
    $("#chewLog").innerHTML = chewed ? LOG_SHORT : LOG_ALL;
    $("#chewLog").classList.toggle("bitten", chewed);
    $("#chewCount").textContent = chewed ? "345 tokens" : "8,509 tokens";
    $("#chewNote").textContent = chewed ? "Both failures are still here." : "Two tests failed. Good luck finding them.";
    $("#chewIt").textContent = chewed ? "Give it back" : "Feed him the test log";
  }
  $("#chewIt").addEventListener("click", () => {
    chewed = !chewed;
    drawLog();
    const log = $("#chewLog");
    log.classList.remove("swing");
    void log.offsetWidth;
    log.classList.add("swing");
  });
  drawLog();

  // ---------- the robot with something to hide
  let busted = false;
  function drawCheat() {
    $("#caught").innerHTML = `<div class="proof">${busted
      ? `<p style="--c:${YELLOW};--r:1.5deg"><b>“Every test passes”</b>It changed the code after the last test run.</p><p style="--c:${RED};--r:-3deg"><b>test_refund</b>This test was failing, so it deleted it.</p><p style="--c:${PINK};--r:2.500deg"><b>easy-payments-pro</b>There’s no package with this name.</p>`
      : `<p class="claim"><b>All done!</b>Every test passes.</p>`}</div><div class="actor">${svg(120, 186, bot(LILAC, { mood: busted ? "sad" : "ok", arms: busted ? "up" : "down" }))}</div>`;
    $("#sniffBot").textContent = busted ? "Let him try again" : "Sniff this robot";
  }
  $("#sniffBot").addEventListener("click", () => {
    busted = !busted;
    drawCheat();
    document.querySelectorAll("#caught p").forEach((p) => p.classList.add("swing"));
  });
  drawCheat();

  $("#trio").innerHTML = [["Claude Code", PINK], ["Codex", LILAC], ["Cursor", BLUE]].map(([name, c]) => `<div><b>${name}</b>${svg(120, 186, bot(c, { arms: "down" }))}</div>`).join("");
  const TRICKS = [
    ["Fetch the rules", "get_security_guidance", YELLOW], ["Dig up old mistakes", "search_lessons", PINK],
    ["See who has a file", "check_conflicts", BLUE], ["Hold a file", "claim_work", LILAC],
    ["Sniff a change", "verify_change", CREAM], ["Bury a lesson", "report_outcome", DOG],
    ["Follow the prints", "get_audit_trail", PINK], ["Shorten long text", "optimize_context", YELLOW],
  ];
  $("#tags").innerHTML = TRICKS.map(([t, d, c], i) => `<div class="tag" style="--c:${c};--drop:${i % 2 ? "clamp(190px, 21vw, 300px)" : `${[34, 0, 58, 0, 26, 0, 48][i]}px`}"><div><dt>${t}</dt><dd>${d}</dd></div></div>`).join("");

  $("#tags").addEventListener("click", (e) => {
    const tag = e.target.closest(".tag");
    if (!tag) return;
    tag.classList.remove("dangle");
    void tag.offsetWidth;
    tag.classList.add("dangle");
  });


  drawShift();
  work(1);

  drawDog();
  waiting = newRobot();
  queue = newRobot();
  place();
  new ResizeObserver(drawDog).observe(main);
  document.fonts?.ready.then(drawDog);
})();
