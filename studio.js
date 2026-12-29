/* The studio in the left bar: pictures from words, a beat maker, pixel art and a quiet corner. */
const LOOK = () => ({ look: pageColors() });

/* ---------- what he did stays on screen until "hide it" ---------- */
let lastAsked = "";
const HIDE = /^(?:(?:please|ok|okay|hey|hika|now|you can|can you|could you)[ ,]+)*(?:(?:hide|remove|dismiss|clear|close|take away|get rid of)(?: (?:it|this|that|them|these|those|everything|all|all of (?:it|them)|the (?:cards?|answers?|results?|pictures?|screen)|the stuff))?(?: (?:from|off|on) (?:the |my )?screen)?|(?:hata+o?|hataa|chupa+o?|chhupa+o?)(?: do)?|(?:isko|ise|yeh|ye|sab) (?:hata|chupa|chhupa)[a-z]* do|(?:(?:इसे|इसको|ये|यह|सब) )?(?:हटाओ|हटा दो|छुपाओ|छुपा दो|छिपाओ|छिपा दो))(?: (?:now|please|hika))*$/i;
const SHOW_AGAIN = /^(?:please )?(?:show (?:it|that|them|this)(?: again)?|bring (?:it|that|them) back|unhide(?: it)?|(?:show|put) (?:it|that) (?:back )?on (?:the |my )?screen(?: again)?)(?: please)?$/i;
function keepOnScreen(said, more = {}) {
  if (!info.can_card || prefs.onscreen === "never" || (prefs.onscreen === "away" && document.hasFocus())) return;
  ask("/api/card", { do: "show", asked: lastAsked, said, ...LOOK(), ...more }).catch(() => {});
}
// True when the words were about the cards, which are then hidden or brought back.
async function aboutCards(text) {
  const plain = text.replace(/[.!?,।]+$/, "").trim(), back = SHOW_AGAIN.test(plain);
  if (!info.can_card || !(back || HIDE.test(plain))) return false;
  const { cards } = await ask("/api/card", { do: back ? "back" : "hide" }).catch(() => ({ cards: 0 }));
  messages.at(-1).local = true;
  await showAction({ say: back ? (cards ? "Here it is again." : "There is nothing to bring back.") : cards ? "Hidden." : "Nothing is on screen.", quiet: true });
  return true;
}

/* ---------- pictures ---------- */
let drawing = false, pictureStyle = "", pictureShape = "square", shownPicture = "";
const pictureUrl = name => "/api/picture?" + name;
function pictureOf(name, words) {
  const img = make("img", "made");
  img.src = pictureUrl(name);
  img.alt = words;
  img.onload = () => toBottom();
  return img;
}
function pickRow(box, choices, now, set) {
  box.replaceChildren(...Object.entries(choices).map(([id, name]) => {
    const b = make("button", "", name);
    b.type = "button";
    b.setAttribute("aria-pressed", id === now);
    b.onclick = () => { set(id); for (const other of box.children) other.setAttribute("aria-pressed", other === b); };
    return b;
  }));
}
function showPicture(name) {
  shownPicture = name;
  $("bigpicture").hidden = $("picturefolder").hidden = !name;
  if (name) { $("bigpicture").src = pictureUrl(name); $("bigpicture").alt = name; }
}
function showPictures(now) {
  if (!$("picturestyles").children.length && now.styles) {
    pickRow($("picturestyles"), now.styles, pictureStyle, id => { pictureStyle = id; });
    pickRow($("pictureshapes"), now.shapes, pictureShape, id => { pictureShape = id; });
  }
  $("recent").replaceChildren(...(now.recent || []).map(name => {
    const b = make("button"), img = make("img");
    b.type = "button";
    b.setAttribute("aria-label", "Show " + name);
    img.src = pictureUrl(name);
    img.alt = "";
    img.loading = "lazy";
    b.append(img);
    b.onclick = () => showPicture(name);
    return b;
  }));
}
async function makePicture() {
  const words = $("picturewords").value.trim();
  if (drawing) return;
  if (!words) { put($("picturenote"), "Write what the picture should show first."); $("picturewords").focus(); return; }
  drawing = $("makepicture").disabled = true;
  const began = Date.now(), tick = setInterval(() => put($("picturenote"), `Drawing, ${Math.round((Date.now() - began) / 1000)}s`), 500);
  let done;
  try { done = await ask("/api/pictures", { do: "make", words, style: pictureStyle, shape: pictureShape }); }
  catch { done = { error: "Can't reach the app." }; }
  clearInterval(tick);
  drawing = $("makepicture").disabled = false;
  put($("picturenote"), done.error || "Saved in Pictures, in the Hika folder.");
  if (done.made) { showPictures(done); showPicture(done.made); }
}

/* ---------- sound for beats and quiet ---------- */
let studioSound = null, noiseMade = null;
function sound() {
  studioSound ||= new AudioContext();
  if (studioSound.state !== "running") studioSound.resume();
  return studioSound;
}
function noise() {
  const c = sound();
  if (!noiseMade) {
    noiseMade = c.createBuffer(1, c.sampleRate * 4, c.sampleRate);
    const dots = noiseMade.getChannelData(0);
    for (let i = 0; i < dots.length; i++) dots[i] = Math.random() * 2 - 1;
  }
  return noiseMade;
}

/* ---------- beat maker ---------- */
const DRUMS = ["Kick", "Snare", "Hat", "Clap"], TUNE = [["Bass", 65.4], ["C", 261.6], ["E♭", 311.1], ["G", 392]];
const LINES = [...DRUMS, ...TUNE.map(([name]) => name)];
const row = text => [...text].map(x => x === "x" ? 1 : 0), none = () => Array(16).fill(0);
const BEATS = {
  "Hip hop": [88, "x-----x-x-------", "----x-------x---", "x-x-x-x-x-x-x-x-", "", "x-----x-x-------", "x---------------", "------x---------", "----------x-----"],
  House: [124, "x---x---x---x---", "", "--x---x---x---x-", "----x-------x---", "--x---x---x---x-", "x-----x---------", "x-----x---------", "x-----x-----x---"],
  Trap: [140, "x------x--x-----", "--------x-------", "x-xxx-x-x-x-xxxx", "--------x-------", "x------x--x-----", "x---x-----------", "--x-------x-----", "------x-------x-"],
  Lofi: [76, "x--x------x-----", "----x-------x---", "x-x-x-xxx-x-x-x-", "", "x-------x-------", "x-------x-------", "x---------------", "--------x-----x-"],
};
let beat = { speed: 88, on: LINES.map(none) }, beatAt = 0, beatNext = 0, beatTimer = 0;
function hit(kind, at) {
  const c = sound(), out = c.createGain();
  out.connect(c.destination);
  const fall = (loud, long) => { out.gain.setValueAtTime(loud, at); out.gain.exponentialRampToValueAtTime(0.001, at + long); };
  const tone = (type, from, to, long) => {
    const o = c.createOscillator();
    o.type = type;
    o.frequency.setValueAtTime(from, at);
    if (to !== from) o.frequency.exponentialRampToValueAtTime(to, at + long / 2);
    o.connect(out);
    o.start(at);
    o.stop(at + long);
  };
  const hiss = (type, pitch, long) => {
    const s = c.createBufferSource(), f = c.createBiquadFilter();
    s.buffer = noise();
    f.type = type;
    f.frequency.value = pitch;
    s.connect(f).connect(out);
    s.start(at, Math.random() * 3);
    s.stop(at + long);
  };
  if (kind === 0) { fall(0.9, 0.35); tone("sine", 150, 45, 0.35); }
  else if (kind === 1) { fall(0.45, 0.2); hiss("highpass", 1200, 0.2); tone("triangle", 190, 140, 0.12); }
  else if (kind === 2) { fall(0.16, 0.06); hiss("highpass", 8000, 0.06); }
  else if (kind === 3) { fall(0.4, 0.16); hiss("bandpass", 1500, 0.16); }
  else if (kind === 4) { fall(0.5, 0.3); tone("triangle", TUNE[0][1], TUNE[0][1], 0.3); }
  else { fall(0.14, 0.5); tone("triangle", TUNE[kind - 4][1], TUNE[kind - 4][1], 0.5); }
}
function beatStep() {
  const c = sound();
  if (beatNext < c.currentTime) beatNext = c.currentTime + 0.05;      // after a pause in the background
  while (beatNext < c.currentTime + 0.15) {
    const at = beatAt, when = beatNext;
    beat.on.forEach((line, i) => { if (line[at]) hit(i, when); });
    setTimeout(() => { if (beatTimer) lightStep(at); }, Math.max(0, (when - c.currentTime) * 1000));
    beatAt = (at + 1) % 16;
    beatNext += 15 / beat.speed;
  }
}
function lightStep(at) {
  for (const b of $("beatgrid").querySelectorAll(".now")) b.classList.remove("now");
  if (at >= 0) for (const b of $("beatgrid").querySelectorAll(`[data-at="${at}"]`)) b.classList.add("now");
}
function playBeat(on = !beatTimer) {
  clearInterval(beatTimer);
  beatTimer = 0;
  lightStep(-1);
  if (on) { beatAt = 0; beatNext = sound().currentTime + 0.05; beatTimer = setInterval(beatStep, 40); }
  put($("playbeat"), on ? "Stop" : "Play");
}
function showBeat() {
  $("beatspeed").value = beat.speed;
  put($("beatspeednow"), beat.speed + " a minute");
  if (!$("beatgrid").children.length) {
    LINES.forEach((name, i) => {
      $("beatgrid").append(make("span", "", name));
      for (let at = 0; at < 16; at++) {
        const b = make("button");
        b.type = "button";
        b.dataset.line = i;
        b.dataset.at = at;
        b.setAttribute("aria-label", `${name}, step ${at + 1}`);
        b.onclick = () => { beat.on[i][at] = beat.on[i][at] ? 0 : 1; if (beat.on[i][at] && !beatTimer) hit(i, sound().currentTime); showBeat(); };
        $("beatgrid").append(b);
      }
    });
  }
  for (const b of $("beatgrid").querySelectorAll("button")) b.setAttribute("aria-pressed", !!beat.on[b.dataset.line][b.dataset.at]);
  store.set("beat", beat);
}

/* ---------- pixel art ---------- */
const DOTS = 24, INKS = ["#1d1d21", "#ffffff", "#8a8fa3", "#e5484d", "#ff8a3d", "#ffd23f", "#7ac74f", "#2f8f5b", "#35c2d6", "#3b6fe0", "#7b4fd6", "#f080b8", "#7a4a2b", "#fcd9b6", "#b9566a", "#24365e"];
let art = Array(DOTS * DOTS).fill(""), ink = INKS[3], tool = "draw", artBefore = [], artStroke = false;
function paintArt() {
  const c = $("pixels").getContext("2d"), size = $("pixels").width / DOTS;
  for (let i = 0; i < art.length; i++) {
    const x = i % DOTS, y = Math.floor(i / DOTS);
    c.fillStyle = art[i] || ((x + y) % 2 ? "#d9dce6" : "#eef0f6");
    c.fillRect(x * size, y * size, size, size);
  }
}
function putDot(x, y) {
  if (x < 0 || y < 0 || x >= DOTS || y >= DOTS) return;
  const i = y * DOTS + x, color = tool === "erase" ? "" : ink;
  if (tool === "fill") {
    const from = art[i], todo = [i];
    if (from === color) return;
    while (todo.length) {
      const at = todo.pop();
      if (art[at] !== from) continue;
      art[at] = color;
      if (at % DOTS) todo.push(at - 1);
      if ((at + 1) % DOTS) todo.push(at + 1);
      if (at >= DOTS) todo.push(at - DOTS);
      if (at < DOTS * (DOTS - 1)) todo.push(at + DOTS);
    }
  } else {
    art[i] = color;
    if ($("mirror").checked) art[y * DOTS + DOTS - 1 - x] = color;
  }
}
function artAt(e) {
  const box = $("pixels").getBoundingClientRect();
  return [Math.floor((e.clientX - box.left) / box.width * DOTS), Math.floor((e.clientY - box.top) / box.height * DOTS)];
}
function rememberArt() { artBefore.push([...art]); artBefore = artBefore.slice(-40); }
function showInks() {
  $("inks").replaceChildren(...INKS.map((color, i) => {
    const b = make("button");
    b.type = "button";
    b.style.background = color;
    b.setAttribute("aria-label", "Colour " + (i + 1));
    b.setAttribute("aria-pressed", color === ink);
    b.onclick = () => { ink = color; if (tool === "erase") tool = "draw"; showInks(); };
    return b;
  }));
  for (const b of $("arttools").querySelectorAll("[value]")) b.setAttribute("aria-pressed", b.value === tool);
}
async function saveArt() {
  if (!art.some(Boolean)) { put($("artnote"), "Draw something first."); return; }
  const big = make("canvas"), size = 24;
  big.width = big.height = DOTS * size;
  const c = big.getContext("2d");
  art.forEach((color, i) => { if (color) { c.fillStyle = color; c.fillRect(i % DOTS * size, Math.floor(i / DOTS) * size, size, size); } });
  let done;
  try { done = await ask("/api/pictures", { do: "save", png: big.toDataURL("image/png") }); } catch { done = { error: "Can't reach the app." }; }
  put($("artnote"), done.error || "Saved in Pictures, in the Hika folder.");
}

/* ---------- quiet corner: sounds made here, nothing is downloaded ---------- */
const CALM = { rain: "Rain", sea: "Sea", wind: "Wind", fire: "Fire" };
const calm = {};                // what is playing: name -> { volume, stop }
function startCalm(name, loud) {
  if (calm[name]) return;
  const c = sound(), volume = c.createGain(), parts = [];
  volume.gain.setValueAtTime(0, c.currentTime);
  volume.gain.linearRampToValueAtTime(loud, c.currentTime + 1.5);
  volume.connect(c.destination);
  const hiss = (type, pitch, level, sway = 0, every = 8) => {
    const s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain();
    s.buffer = noise();
    s.loop = true;
    s.playbackRate.value = 0.9 + Math.random() * 0.2;
    f.type = type;
    f.frequency.value = pitch;
    g.gain.value = level;
    s.connect(f).connect(g).connect(volume);
    s.start(0, Math.random() * 3);
    parts.push(s);
    if (sway) {                 // slowly louder and softer, like waves and gusts
      const o = c.createOscillator(), much = c.createGain();
      o.frequency.value = 1 / every;
      much.gain.value = sway;
      o.connect(much).connect(g.gain);
      o.start();
      parts.push(o);
    }
  };
  let timer = 0;
  if (name === "rain") { hiss("highpass", 1800, 0.10); hiss("lowpass", 700, 0.12); }
  if (name === "sea") { hiss("lowpass", 520, 0.35, 0.28, 9); hiss("highpass", 2400, 0.03, 0.028, 9); }
  if (name === "wind") { hiss("bandpass", 380, 0.4, 0.25, 11); hiss("bandpass", 760, 0.12, 0.1, 7); }
  if (name === "fire") {
    hiss("lowpass", 260, 0.5, 0.12, 3);
    timer = setInterval(() => {                    // crackles
      if (Math.random() > 0.55) return;
      const s = c.createBufferSource(), g = c.createGain(), f = c.createBiquadFilter(), at = c.currentTime;
      s.buffer = noise();
      f.type = "bandpass";
      f.frequency.value = 1500 + Math.random() * 3500;
      g.gain.setValueAtTime(0.2 + Math.random() * 0.5, at);
      g.gain.exponentialRampToValueAtTime(0.001, at + 0.03 + Math.random() * 0.04);
      s.connect(f).connect(g).connect(volume);
      s.start(at, Math.random() * 3);
      s.stop(at + 0.08);
    }, 110);
  }
  calm[name] = { volume, stop() { clearInterval(timer); volume.gain.setTargetAtTime(0, c.currentTime, 0.25); setTimeout(() => { parts.forEach(p => p.stop()); volume.disconnect(); }, 1200); } };
  showCalm();
}
function stopCalm(name) {
  for (const n of name ? [name] : Object.keys(calm)) { calm[n]?.stop(); delete calm[n]; }
  showCalm();
}
function showCalm() {
  if (!$("calmsounds").children.length) {
    const levels = store.get("calm", {});
    $("calmsounds").append(...Object.entries(CALM).map(([id, name]) => {
      const box = make("div", "slide"), b = make("button", "", name), level = make("input");
      b.type = "button";
      b.value = id;
      level.type = "range";
      level.min = 5;
      level.max = 100;
      level.value = levels[id] || 60;
      level.setAttribute("aria-label", name + " volume");
      b.onclick = () => calm[id] ? stopCalm(id) : startCalm(id, level.value / 100);
      level.oninput = () => {
        calm[id]?.volume.gain.setTargetAtTime(level.value / 100, sound().currentTime, 0.05);
        store.set("calm", { ...store.get("calm", {}), [id]: +level.value });
      };
      box.append(b, level);
      return box;
    }));
  }
  for (const b of $("calmsounds").querySelectorAll("button")) b.setAttribute("aria-pressed", !!calm[b.value]);
  $("toquiet").classList.toggle("playing", !!Object.keys(calm).length);
}
let breathing = 0;
const BREATHS = [["Breathe in", 4], ["Hold", 4], ["Breathe out", 6]];
function breathe(on = !breathing) {
  clearTimeout(breathing);
  breathing = 0;
  $("breath").className = "";
  put($("breathword"), on ? "" : "Ready");
  put($("breathgo"), on ? "Stop" : "Start breathing");
  let i = 0;
  const next = () => {
    const [word, long] = BREATHS[i % 3];
    put($("breathword"), word);
    $("breath").style.transitionDuration = long + "s";
    if (i % 3 !== 1) $("breath").className = i % 3 ? "" : "full";
    i++;
    breathing = setTimeout(next, long * 1000);
  };
  if (on) next();
}
// "play rain sounds", "stop the sea sound". A song called Rain is left to the music.
async function aboutCalm(text) {
  const m = text.toLowerCase().replace(/[.!?]+$/, "").match(/^(?:please )?(play|start|put on|turn on|stop|turn off|pause)(?: me)?(?: the| some| a)? ?(rain|sea|ocean|waves?|wind|fire(?:place)?|calm(?:ing)?|nature)(?:ing)? ?(?:sounds?|noises?)(?: please)?$/);
  if (!m) return false;
  const name = { ocean: "sea", wave: "sea", waves: "sea", fireplace: "fire", calm: "rain", calming: "rain", nature: "rain" }[m[2]] || m[2];
  const off = /stop|off|pause/.test(m[1]);
  messages.at(-1).local = true;
  if (off) stopCalm(["calm", "calming", "nature"].includes(m[2]) ? "" : name);
  else startCalm(name, (store.get("calm", {})[name] || 60) / 100);
  await showAction({ say: off ? "The sound is off." : `Here's the ${CALM[name].toLowerCase()}. Say stop the ${name} sound when you've had enough.` });
  return true;
}
// An update waits while something is playing here.
const studioBusy = () => !!beatTimer || drawing || Object.keys(calm).length > 0;

function startStudio() {
  const open = (button, id, ready) => { $(button).onclick = () => { ready(); $(id).showModal(); }; };
  open("topictures", "pictures", () => { put($("picturenote"), ""); ask("/api/pictures", {}).then(showPictures).catch(() => {}); });
  open("tobeats", "beats", showBeat);
  open("topixels", "pixelart", () => { put($("artnote"), ""); showInks(); paintArt(); });
  open("toquiet", "quiet", showCalm);
  const leave = { pictures: () => {}, beats: () => playBeat(false), pixelart: () => {}, quiet: () => breathe(false) };
  for (const [id, done] of Object.entries(leave)) {
    $(id).oncancel = e => { if (e.target === $(id)) { e.preventDefault(); closeDialog($(id)); } };
    $(id).addEventListener("close", done);
  }
  $("makepicture").onclick = makePicture;
  $("picturewords").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); makePicture(); } };
  $("picturefolder").onclick = () => ask("/api/pictures", { do: "open" }).catch(() => {});

  const saved = store.get("beat", null);
  if (saved?.on?.length === LINES.length && saved.on.every(line => line?.length === 16)) beat = saved;
  else loadBeat("Hip hop");
  function loadBeat(name) { const [speed, ...lines] = BEATS[name]; beat = { speed, on: LINES.map((_, i) => lines[i] ? row(lines[i]) : none()) }; }
  $("beatstyles").append(...Object.keys(BEATS).map(name => { const b = make("button", "", name); b.type = "button"; b.onclick = () => { loadBeat(name); showBeat(); }; return b; }));
  $("playbeat").onclick = () => playBeat();
  $("clearbeat").onclick = () => { beat.on = LINES.map(none); showBeat(); };
  $("beatspeed").oninput = () => { beat.speed = +$("beatspeed").value; showBeat(); };

  const savedArt = store.get("art", null);
  if (savedArt?.length === art.length) art = savedArt;
  const canvas = $("pixels");
  let last = null;
  const draw = e => {
    const [x, y] = artAt(e), [a, b] = last && tool !== "fill" ? last : [x, y];
    const steps = Math.max(Math.abs(x - a), Math.abs(y - b), 1);        // no gaps in a quick stroke
    for (let i = 0; i <= steps; i++) putDot(Math.round(a + (x - a) * i / steps), Math.round(b + (y - b) * i / steps));
    last = [x, y];
    paintArt();
  };
  canvas.onpointerdown = e => { rememberArt(); artStroke = true; last = null; canvas.setPointerCapture?.(e.pointerId); draw(e); };
  canvas.onpointermove = e => { if (artStroke && tool !== "fill") draw(e); };
  canvas.onpointerup = canvas.onpointercancel = () => { artStroke = false; store.set("art", art); };
  for (const b of $("arttools").querySelectorAll("[value]")) b.onclick = () => { tool = b.value; showInks(); };
  $("undoart").onclick = () => { if (artBefore.length) { art = artBefore.pop(); store.set("art", art); paintArt(); } };
  $("clearart").onclick = () => { rememberArt(); art = art.map(() => ""); store.set("art", art); paintArt(); };
  $("saveart").onclick = saveArt;

  $("breathgo").onclick = () => breathe();
  $("calmoff").onclick = () => stopCalm();
}
