/* Themes. The first three are plain. The others set their own colours, and most
   draw something slow and quiet behind the app.
   hue: buttons and orb (without it, the avatar's colour). warm: the orb's second colour. */
const night = (name, page, text, muted, line, raised, mine, more) =>
  ({ name, scheme: "dark", colors: { page, text, muted, line, raised, mine }, ...more });
const day = (name, page, text, muted, line, raised, mine, more) =>
  ({ name, scheme: "light", colors: { page, text, muted, line, raised, mine }, ...more });
const THEMES = {
  system: { name: "Same as system" },
  light: { name: "Light", scheme: "light" },
  dark: { name: "Dark", scheme: "dark" },
  anime: night("Anime", "#0e0a1a", "#f6edff", "#b3a7dd", "#2e2658", "#181235", "#3a2a66", { hue: 325, warm: 188, back: "petals" }),
  rain: night("Code rain", "#030a06", "#d6f7df", "#8fc7a1", "#123321", "#07160d", "#0d2c19", { hue: 140, warm: 100, back: "rain" }),
  space: night("Deep space", "#070817", "#eceefb", "#a9aed0", "#20244a", "#0f1129", "#1d2150", { hue: 235, warm: 290, back: "stars" }),
  aurora: night("Aurora", "#06121a", "#e4f6f4", "#9cc3c4", "#173442", "#0c1f2a", "#123843", { hue: 168, warm: 280, back: "glow", tones: [160, 185, 280, 140] }),
  neon: night("Neon city", "#12061f", "#fbeaff", "#c9a5d8", "#3d1a59", "#1d0b30", "#421561", { hue: 312, warm: 190, back: "grid" }),
  ocean: night("Ocean", "#04131f", "#e2f2fb", "#97bdd2", "#143449", "#0a2032", "#0f3a56", { hue: 197, warm: 170, back: "waves" }),
  sunset: night("Sunset", "#1c0d16", "#ffeee6", "#d9ac9f", "#4a2230", "#2a1420", "#582437", { hue: 18, warm: 330, back: "glow", tones: [18, 345, 40, 300] }),
  snow: night("Snowfall", "#101926", "#eef4fb", "#a9bacd", "#27384d", "#182435", "#253a55", { hue: 208, warm: 220, back: "snow" }),
  fireflies: night("Fireflies", "#0a130c", "#eef5e3", "#abbd9a", "#223420", "#121f13", "#2a3f1f", { hue: 66, warm: 45, back: "fireflies" }),
  ember: night("Embers", "#150a07", "#ffeade", "#d3a48f", "#42211a", "#22110c", "#51230f", { hue: 24, warm: 5, back: "embers" }),
  studio: night("Studio", "#161616", "#ededed", "#a8a8a8", "#2c2c2c", "#1f1f1f", "#2d2438", { hue: 272, warm: 320, back: "lines" }),
  midnight: night("Pure black", "#000000", "#ededed", "#a3a3a3", "#2b2b2b", "#111111", "#242424", {}),
  blossom: day("Cherry blossom", "#fbeef1", "#3a1c28", "#7d4c5e", "#ecccd5", "#fff8fa", "#f6d3dd", { hue: 338, warm: 20, back: "petals" }),
  candy: day("Cotton candy", "#f1eefb", "#28214a", "#5e5688", "#d8d1ef", "#faf8ff", "#ddd4f8", { hue: 262, warm: 330, back: "glow", tones: [325, 262, 200, 290] }),
  paper: day("Warm paper", "#f4ecdc", "#33291b", "#6c5a41", "#dccfb6", "#fbf6ea", "#e8dabe", { hue: 28, warm: 10 }),
};
const look = () => THEMES[prefs.theme] || THEMES.system;
const isDark = () => (look().scheme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";

let shownTheme = "";
function applyTheme() {
  const root = document.documentElement, theme = look();
  root.style.colorScheme = theme.scheme || "light dark";
  root.style.setProperty("--hue", theme.hue ?? avatar().hue);
  for (const key of ["page", "text", "muted", "line", "raised", "mine"]) {
    if (theme.colors) root.style.setProperty("--" + key, theme.colors[key]);
    else root.style.removeProperty("--" + key);
  }
  document.body.classList.toggle("scenery", !!theme.back);
  $("backdrop").hidden = !theme.back;
  const key = prefs.theme + isDark();
  if (key !== shownTheme) {
    shownTheme = key;
    scene = null;
    if (theme.back) paintBackdrop();
  }
  for (const b of $("themes").children) b.setAttribute("aria-pressed", b.value === prefs.theme);
}

function showThemes() {
  $("themes").replaceChildren(...Object.entries(THEMES).map(([id, theme]) => {
    const b = make("button"), sample = make("span", "sample");
    b.type = "button";
    b.value = id;
    const { page, mine } = theme.colors || {};
    sample.style.background = theme.colors
      ? `radial-gradient(circle at 72% 40%, hsl(${theme.hue ?? 200} 85% 62%) 0 16%, transparent 17%), linear-gradient(150deg, ${page} 45%, ${mine})`
      : { light: "#e9ebf2", dark: "#0f1320", system: "linear-gradient(115deg, #e9ebf2 50%, #0f1320 50%)" }[id];
    b.append(sample, theme.name);
    b.onclick = () => { setPref("theme", id); paint(); };
    return b;
  }));
}

/* ---------- what moves behind the app ---------- */
let scene = null, sceneAt = 0, sceneTimer = 0;
const chance = (low, high) => low + Math.random() * (high - low);

// Flying specks: how many, how they fall and sway, and how one is drawn.
const SPECKS = {
  stars: { many: 130, fall: [1, 5], sway: 0, size: [0.5, 1.7], hue: [200, 260], light: 88, blink: 1.4 },
  snow: { many: 90, fall: [16, 48], sway: 14, size: [1, 3], hue: [205, 215], light: 95, blink: 0 },
  fireflies: { many: 34, fall: [-9, 7], sway: 26, size: [1.4, 2.6], hue: [52, 75], light: 65, blink: 2, halo: 6 },
  embers: { many: 60, fall: [-62, -18], sway: 18, size: [0.9, 2.3], hue: [8, 38], light: 60, blink: 3, halo: 4 },
  petals: { many: 34, fall: [16, 36], sway: 34, size: [4, 7.5], hue: [335, 350], light: 80, blink: 0, petal: true },
};
const speck = (kind, w, h) => ({
  x: chance(0, w), y: chance(0, h), fall: chance(...kind.fall), size: chance(...kind.size),
  hue: chance(...kind.hue), phase: chance(0, 7), pace: chance(0.5, 1.2),
});

function drawSpecks(ctx, w, h, step, time, kind) {
  ctx.clearRect(0, 0, w, h);
  for (const s of scene.specks) {
    s.y += s.fall * step;
    if (s.y > h + 12) { s.y = -10; s.x = chance(0, w); }
    if (s.y < -12) { s.y = h + 10; s.x = chance(0, w); }
    const x = s.x + Math.sin(time * s.pace + s.phase) * kind.sway;
    const shine = kind.blink ? 0.55 + 0.45 * Math.sin(time * kind.blink * s.pace + s.phase) : 0.75;
    ctx.fillStyle = `hsl(${s.hue} 90% ${kind.light}%)`;
    if (kind.halo) {
      ctx.globalAlpha = shine * 0.16;
      ctx.beginPath();
      ctx.arc(x, s.y, s.size * kind.halo, 0, 7);
      ctx.fill();
    }
    ctx.globalAlpha = shine;
    ctx.beginPath();
    if (kind.petal) ctx.ellipse(x, s.y, s.size, s.size * 0.55, time * s.pace + s.phase, 0, 7);
    else ctx.arc(x, s.y, s.size, 0, 7);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
}

const SIGNS = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワン0123456789";
const BACKDROPS = {
  rain(ctx, w, h, step, time, theme) {
    const gap = 18;
    if (!scene.drops) {
      scene.drops = Array.from({ length: Math.ceil(w / gap) }, () => ({ y: chance(-h, h), pace: chance(90, 260), row: 0 }));
      ctx.fillStyle = theme.colors.page;
      ctx.fillRect(0, 0, w, h);
    }
    ctx.globalAlpha = 1 - Math.exp(-step * 0.9);      // older signs fade away
    ctx.fillStyle = theme.colors.page;
    ctx.fillRect(0, 0, w, h);
    ctx.globalAlpha = 1;
    ctx.font = "15px 'Noto Sans Mono CJK JP', 'Noto Sans CJK JP', monospace";
    scene.drops.forEach((d, i) => {
      d.y += d.pace * step;
      const row = Math.floor(d.y / gap);
      if (row === d.row) return;
      const sign = () => SIGNS[Math.floor(Math.random() * SIGNS.length)];
      const wipe = at => {
        ctx.fillStyle = theme.colors.page;
        ctx.fillRect(i * gap, at * gap - 15, gap, gap);
      };
      for (let at = d.row; at < row; at++) {          // every row passed since the last picture
        wipe(at);
        ctx.fillStyle = "#2fbf5f";
        ctx.fillText(sign(), i * gap, at * gap);
      }
      wipe(row);
      ctx.fillStyle = "#c9ffd9";
      ctx.fillText(sign(), i * gap, row * gap);
      d.row = row;
      if (d.y > h + 40) { d.y = chance(-300, 0); d.pace = chance(90, 260); d.row = Math.floor(d.y / gap); }
    });
  },
  // Soft lights, drawn small and stretched, which costs almost nothing.
  glow(ctx, w, h, step, time, theme) {
    ctx.clearRect(0, 0, w, h);
    const light = isDark() ? 45 : 78, alpha = isDark() ? 0.5 : 0.75;
    theme.tones.forEach((hue, i) => {
      const x = w * (0.5 + 0.45 * Math.sin(time * 0.13 * (1 + i * 0.3) + i * 1.9));
      const y = h * (0.35 + 0.4 * Math.sin(time * 0.17 + i * 2.4)), r = w * 0.42;
      const spot = ctx.createRadialGradient(x, y, 0, x, y, r);
      spot.addColorStop(0, `hsl(${hue} 80% ${light}% / ${alpha})`);
      spot.addColorStop(1, `hsl(${hue} 80% ${light}% / 0)`);
      ctx.fillStyle = spot;
      ctx.fillRect(0, 0, w, h);
    });
  },
  waves(ctx, w, h, step, time) {
    ctx.clearRect(0, 0, w, h);
    for (let i = 0; i < 5; i++) {
      ctx.fillStyle = `hsl(${188 + i * 7} 85% ${40 - i * 5}% / .3)`;
      ctx.beginPath();
      ctx.moveTo(0, h);
      for (let x = 0; x <= w + 20; x += 20) {
        ctx.lineTo(x, h * (0.5 + i * 0.11) + Math.sin(x * 0.006 + time * (0.5 + i * 0.12) + i * 2) * 20
          + Math.sin(x * 0.013 - time * 0.4 + i) * 9);
      }
      ctx.lineTo(w, h);
      ctx.fill();
    }
  },
  lines(ctx, w, h, step, time) {                    // a quiet drawing-board grid with a passing light
    ctx.clearRect(0, 0, w, h);
    const x = w * (0.5 + 0.5 * Math.sin(time * 0.12)), light = ctx.createRadialGradient(x, h * 0.4, 0, x, h * 0.4, w * 0.5);
    light.addColorStop(0, "hsl(272 70% 72% / .5)");
    light.addColorStop(1, "hsl(0 0% 60% / .16)");
    ctx.strokeStyle = light;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 0.5; i < w; i += 56) { ctx.moveTo(i, 0); ctx.lineTo(i, h); }
    for (let i = 0.5; i < h; i += 56) { ctx.moveTo(0, i); ctx.lineTo(w, i); }
    ctx.stroke();
  },
  grid(ctx, w, h, step, time) {
    ctx.clearRect(0, 0, w, h);
    const sky = h * 0.55, sun = ctx.createLinearGradient(0, sky - 190, 0, sky);
    sun.addColorStop(0, "hsl(40 100% 60% / .75)");
    sun.addColorStop(1, "hsl(320 100% 55% / .75)");
    ctx.fillStyle = sun;
    ctx.beginPath();
    ctx.arc(w / 2, sky, 180, Math.PI, 0);
    ctx.fill();
    ctx.strokeStyle = "hsl(300 100% 62% / .5)";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    for (let i = -16; i <= 16; i++) { ctx.moveTo(w / 2 + i * 34, sky); ctx.lineTo(w / 2 + i * 230, h); }
    for (let i = 0; i < 12; i++) {                    // lines rush closer as they come down
      const y = sky + (h - sky) * ((i + time * 0.5 % 1) / 12) ** 2.4;
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
    }
    ctx.stroke();
  },
};

function paintBackdrop(now = performance.now()) {
  clearTimeout(sceneTimer);
  const theme = look(), canvas = $("backdrop");
  if (!theme.back) return;
  const pace = document.hasFocus() ? 90 : 250;        // calm, and calmer in the background
  if (!still.matches) sceneTimer = setTimeout(() => requestAnimationFrame(paintBackdrop), document.hidden ? 1000 : pace);
  if (document.hidden) return;
  const scale = theme.back === "glow" ? 0.1 : 1;
  const w = Math.max(1, Math.round(innerWidth * scale)), h = Math.max(1, Math.round(innerHeight * scale));
  const kind = SPECKS[theme.back];
  if (!scene || canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
    scene = { specks: kind ? Array.from({ length: kind.many }, () => speck(kind, w, h)) : [] };
    sceneAt = now;
  }
  const step = Math.min(0.2, Math.max(0, (now - sceneAt) / 1000));
  sceneAt = now;
  const ctx = canvas.getContext("2d");
  if (kind) drawSpecks(ctx, w, h, step, now / 1000, kind);
  else BACKDROPS[theme.back](ctx, w, h, step, now / 1000, theme);
  if (still.matches && theme.back === "rain" && !scene.full) {      // a still picture, not an empty one
    scene.full = true;
    for (let i = 0; i < 40; i++) BACKDROPS.rain(ctx, w, h, 0.07, 0, theme);
  }
}
addEventListener("resize", () => { if (still.matches) paintBackdrop(); });
