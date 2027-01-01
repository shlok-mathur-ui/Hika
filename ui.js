const $ = id => document.getElementById(id);
const make = (tag, className = "", text = "") => {
  const el = document.createElement(tag);
  el.className = className;
  el.textContent = text;
  return el;
};
const store = {
  get(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage full or off */ }
  },
};

let messages = store.get("messages", []);
let info = { name: "Hika", avatars: {}, languages: {}, speaks: [], permissions: {}, permission_labels: {} };
let running = null;      // AbortController while a reply is on its way
let mic = null;          // AbortController while listening
let speech = 0;          // number of the reply being spoken; 0 when quiet
let speechCount = 0;
let loudness = 0;
let voiceLevel = 0;      // how loud the spoken reply is right now, 0 to 1
let voiceMode = false;
let held = false;        // the talk key is down
let byKey = false;       // answering something said with the talk key, so out loud
let songPlaying = false; // something is playing, so the mic may hear it
let guiding = null;      // running while Hika moves the cursor
let wake = null;         // continues voice mode after it paused
let question = null;     // the yes-or-no buttons waiting for an answer

const prefs = {
  theme: "system", mode: "voice", avatar: "jarvis", engine: "auto", hears: "en", replies: "en", aloud: true,
  autotalk: false, place: null, handspeed: "normal", autothread: false, onscreen: "always",
  ...store.get("prefs", {}),
};
const setPref = (key, value) => { prefs[key] = value; store.set("prefs", prefs); };
// The user asked for an anime look: show it once, on this update. They can switch in Themes.
if (!store.get("animeThemeSet")) { store.set("animeThemeSet", true); prefs.theme = "anime"; store.set("prefs", prefs); }
const avatar = () => info.avatars[prefs.avatar] || info.avatars.jarvis || { name: info.name, role: "", hue: 200 };

/* The person's own local profile: a name and photo, kept on this computer only. */
let profile = store.get("profile", { name: "", photo: "" });
function renderFace(el, plus = false) {
  el.style.backgroundImage = profile.photo ? `url("${profile.photo}")` : "";
  el.classList.toggle("empty", !profile.photo);
  el.textContent = profile.photo || (plus && !profile.name) ? "" : profile.name ? profile.name[0].toUpperCase() : "";
}
function showMe() {
  renderFace($("meface"));
  put($("mename"), profile.name || "Sign in");
  $("me").title = profile.name ? "Your profile" : "Set up your profile";
  renderFace($("settingsphoto"), true);
  renderFace($("welcomephoto"), true);
  if ($("settingsname").value !== profile.name) $("settingsname").value = profile.name;
  greet();
}
function saveProfile(change) { profile = { ...profile, ...change }; store.set("profile", profile); showMe(); }
// Shrinks a chosen photo to a small square, so it stays small on the computer.
function usePhoto(src, then) {
  const img = new Image();
  img.onload = () => {
    const side = Math.min(img.width, img.height), out = make("canvas");
    out.width = out.height = 256;
    out.getContext("2d").drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 256, 256);
    then(out.toDataURL("image/jpeg", 0.85));
  };
  img.onerror = () => then("");
  img.src = src;
}
function pickPhoto() {
  const input = make("input");
  input.type = "file";
  input.accept = "image/*";
  input.onchange = () => {
    const file = input.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => usePhoto(reader.result, url => { if (url) saveProfile({ photo: url }); });
    reader.readAsDataURL(file);
  };
  input.click();
}

/* ---------- talking to the app ---------- */
const post = (path, body = {}, signal) => fetch(path, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
  signal,
});

// Calls handle(event) for each line of JSON the app sends.
async function readEvents(res, handle) {
  if (!res.ok) throw new Error("status " + res.status);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    const lines = (rest + value).split("\n");
    rest = lines.pop();
    for (const line of lines) if (line.trim()) handle(JSON.parse(line));
  }
}

// For requests with one short answer.
async function ask(path, body, signal) {
  let answer = {};
  await readEvents(await post(path, body, signal), e => { answer = { ...answer, ...e }; });
  return answer;
}

/* ---------- the orb: a ball of energy that moves with the conversation ---------- */
let state = "idle", t = 0, lastFrame = 0;
const still = matchMedia("(prefers-reduced-motion: reduce)");

// Eased values, so the orb glides between moods and colours and never jumps.
let power = 0.25, tint = null;
function draw(now = 0) {
  // Always moving while the window can be seen; a little less often when you are elsewhere.
  const busy = state !== "idle";
  if (!still.matches) setTimeout(() => requestAnimationFrame(draw), busy ? 33 : document.hasFocus() ? 50 : 160);
  if (document.hidden) { lastFrame = 0; return; }
  const step = lastFrame ? Math.min(0.12, (now - lastFrame) / 1000) : 0.03;
  lastFrame = now;
  const wanted = state === "listening" ? 0.4 + loudness * 1.4 : !busy ? 0.25 : state !== "speaking" ? 0.7
    : 0.55 + voiceLevel * 0.7;
  power += (wanted - power) * (still.matches ? 1 : 1 - Math.exp(-step * 9));
  t += step * (0.7 + power * 1.1);
  const goal = look().hue ?? avatar().hue;
  tint = tint === null || still.matches ? goal
    : tint + (((goal - tint) % 360 + 540) % 360 - 180) * (1 - Math.exp(-step * 5));
  // Drawn no larger than it is shown: that is most of the work.
  const canvas = $("orbcanvas"), size = Math.min(338, Math.ceil(canvas.clientWidth * devicePixelRatio / 24) * 24 || 338);
  if (canvas.width !== size) canvas.width = canvas.height = size;
  const points = size > 200 ? 110 : 80;
  const ctx = canvas.getContext("2d"), base = tint, warm = look().warm ?? 345;
  const blend = base > 150 && base < 290 ? 1 : 0.15;   // blues can lean to violet; orange would turn green
  const hue = base + 12 * blend;
  const R = 176 + Math.sin(t * 1.6) * 3 + power * 8;
  const blob = (x, y, r, stops) => {
    const paint = ctx.createRadialGradient(x, y, 0, x, y, r);
    for (const [at, shade] of stops) paint.addColorStop(at, `hsl(${shade})`);
    ctx.fillStyle = paint;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  };
  ctx.setTransform(size / 520, 0, 0, size / 520, size / 2, size / 2);   // drawn on a 520-unit square
  ctx.globalCompositeOperation = "source-over";
  ctx.clearRect(-260, -260, 520, 520);

  // The glow around it, then the dark glass that lets the light show in both themes.
  blob(0, 0, 258, [[0.6, `${hue} 95% 60% / ${0.4 + power * 0.25}`], [1, `${hue} 95% 60% / 0`]]);
  blob(0, 0, R, [[0, `${hue + 50 * blend} 60% 24%`], [0.7, `${hue + 28 * blend} 70% 15%`], [1, `${hue + 10 * blend} 85% 26%`]]);

  // From here on light adds up, like real light.
  ctx.globalCompositeOperation = "lighter";
  for (let i = 0; i < 4; i++) {                   // coloured clouds drifting round the middle
    const a = i * 1.6 + t * (i % 2 ? 0.35 : -0.25), far = 52 + 20 * Math.sin(t * 0.8 + i * 2);
    const shade = i % 2 ? warm : hue + 30 * blend;
    blob(Math.cos(a) * far, Math.sin(a) * far, 92 + 12 * Math.sin(t + i) + power * 14,
      [[0, `${shade} 85% 62% / .4`], [1, `${shade} 85% 55% / 0`]]);
  }
  for (let i = 0; i < 4; i++) {                   // pale, uneven light at the core
    const a = i * 2.2 - t * 0.4, far = 14 + i * 11;
    blob(Math.cos(a) * far, Math.sin(a) * far * 0.8, 74 - i * 9 + Math.sin(t * 2.3 + i) * 6 + power * 20,
      [[0, `${warm + 27} 90% 88% / .5`], [0.4, `${warm + 5} 85% 78% / .26`], [1, `${warm} 85% 65% / 0`]]);
  }

  for (let i = 0; i < 11; i++) {                  // strands of electricity: a shell, then wisps inside
    const shell = i < 6, turn = t * (i % 2 ? 0.3 : -0.22) + i * 1.7;
    const size = shell ? R - 3 - i * 2.8 : R * (0.86 - (i - 6) * 0.09), rough = (shell ? 5 : 13) + power * 9;
    const from = shell && i < 3 ? 0 : i * 2.1 + t * 0.2, long = shell && i < 3 ? 1 : 0.32 + 0.14 * Math.sin(t + i);
    ctx.strokeStyle = `hsl(${hue + (i % 3) * 16 * blend} 100% ${i % 4 ? 68 : 84}% / ${shell ? 0.62 : 0.34})`;
    ctx.lineWidth = i % 4 ? 2.4 : 4;
    ctx.beginPath();
    for (let k = 0; k <= points; k++) {
      const a = from + (k / points) * long * Math.PI * 2;
      // Whole numbers of waves, so the full circles close without a seam.
      const jag = Math.sin(a * 5 + turn * 3) * 0.5 + Math.sin(a * 11 - turn * 5) * 0.35 + Math.sin(a * 23 + turn * 7) * 0.25;
      const r = Math.min(size + jag * rough, 205);
      ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r);
    }
    ctx.stroke();
  }
  blob(-R * 0.36, -R * 0.5, 62, [[0, "210 100% 92% / .32"], [1, "210 100% 92% / 0"]]);   // shine on the glass
}

const LABELS = {
  idle: "", warming: "Getting the mic ready", listening: "Listening",
  hearing: "Working out what you said", working: "Thinking", speaking: "Speaking",
};
// Plays the entrance again on something that is already on the page.
function appear(el) {
  if (still.matches) return;
  el.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }],
    { duration: 420, easing: "cubic-bezier(.2, .8, .2, 1)" });
}
function setState(next, label = LABELS[next]) {
  state = next;
  tellMood(next);
  label = label || (prefs.mode === "voice" ? "Ready when you are" : "");
  if ($("voicestate").textContent.split(",")[0] !== label.split(",")[0]) appear($("voicestate"));
  $("voicestate").textContent = label;
  // Big while anyone is talking, and all through a spoken conversation.
  $("orb").classList.toggle("big", ["listening", "hearing", "speaking"].includes(next) || (voiceMode && next !== "idle"));
  $("orb").setAttribute("aria-label", state === "idle" ? "Talk" : state === "listening" ? "Done talking" : "Interrupt");
  if (still.matches) draw();
}

/* ---------- messages on screen ---------- */
// Puts text on the clipboard, with a fallback for when the modern way is blocked.
async function copyText(s) {
  try { await navigator.clipboard.writeText(s); return true; }
  catch {
    const ta = make("textarea");
    ta.value = s;
    ta.style.cssText = "position:fixed;top:-1000px;opacity:0";
    document.body.append(ta);
    ta.select();
    try { return document.execCommand("copy"); } catch { return false; }
    finally { ta.remove(); }
  }
}

// A file's contents, shown exactly as they are: textContent, so ``` and * in the file
// are never read as chat formatting, and a <pre> keeps every line break.
function fileView(text) {
  const box = make("div", "filebox"), pre = make("pre");
  pre.append(make("code", "", text));
  const copy = make("button", "copy");
  copy.type = "button";
  copy.setAttribute("aria-label", "Copy file");
  copy.addEventListener("click", async () => {
    if (await copyText(text)) { copy.classList.add("done"); setTimeout(() => copy.classList.remove("done"), 1200); }
  });
  box.append(pre, copy);
  return box;
}

// A terminal: the command the person named, a yes/no before it runs, then its output live.
function shellView(shell, body) {
  const box = make("div", "terminal");
  const head = make("div", "termhead", (shell.term || "Terminal 1") + " · " + (shell.cwd || "~"));
  const line = make("div", "termcmd");
  line.append(make("span", "prompt", "$"), make("span", "", " " + shell.command));
  const out = make("pre", "termout");
  box.append(head, line, out);
  const run = trust => { box.querySelector(".termbtns")?.remove(); runTerminal(shell.token, trust, out, box, head); };
  if (shell.trusted) {                                   // this exact command was allowed in this folder
    run(false);
  } else {
    const btns = make("div", "termbtns");
    const approve = make("button", "go", "Approve"), session = make("button", "", "Allow until Hika closes"),
          deny = make("button", "", "Deny");
    session.title = "Only this exact command, in this folder";
    approve.type = session.type = deny.type = "button";
    approve.addEventListener("click", () => run(false));
    session.addEventListener("click", () => run(true));
    deny.addEventListener("click", () => { btns.remove(); out.append(make("span", "dim", "(not run)")); });
    btns.append(approve, ...(shell.once ? [] : [session]), deny);
    box.append(btns);
  }
  body.append(box);
  return box;
}

let commandRunning = false;
async function runTerminal(token, trust, out, box, head) {
  box.classList.add("running");
  const row = make("div", "termbtns"), stop = make("button", "", "Stop");
  stop.type = "button";
  stop.addEventListener("click", () => post("/api/terminal/stop").catch(() => {}));
  row.append(stop);
  box.append(row);
  commandRunning = true;
  try {
    await readEvents(await post("/api/terminal", { token, trust }), ev => {
      if (ev.term_start && head) head.textContent = (ev.term_start.term || "Terminal 1") + " · " + (ev.term_start.cwd || "~");
      if (ev.term_line !== undefined) { out.append(document.createTextNode(ev.term_line + "\n")); toBottom(); }
      if (ev.term_error) { out.append(make("span", "dim", ev.term_error + "\n")); }
      if (ev.term_done) {
        box.classList.add(ev.term_done.code === 0 ? "ok" : "bad");
        if (head) head.textContent = (head.textContent.split(" · ")[0]) + " · " + (ev.term_done.cwd || "~");
      }
    });
  } catch { out.append(make("span", "dim", "(the terminal stopped responding)\n")); }
  finally { commandRunning = false; row.remove(); box.classList.remove("running"); toBottom(); }
}

// A serial monitor: what a board on the USB cable is sending, live, with a box to send it a
// line back. Board output is shown as plain text only — never as markup or code that runs.
function boardView(board, body) {
  const box = make("div", "terminal board");
  const head = make("div", "termhead", board.name + " · " + board.path + (board.baud ? " · " + board.baud + " baud" : ""));
  const out = make("pre", "termout");
  box.append(head, out);
  const send = make("form", "boardsend");
  const input = make("input");
  input.type = "text"; input.placeholder = "Send a line to the board…"; input.autocomplete = "off";
  const go = make("button", "go", "Send"); go.type = "submit";
  const stop = make("button", "", "Disconnect"); stop.type = "button";
  send.append(input, go, stop);
  box.append(send);
  stop.addEventListener("click", () => post("/api/board/stop").catch(() => {}));
  send.addEventListener("submit", e => { e.preventDefault(); const line = input.value; if (line.trim()) { input.value = ""; sendToBoard(line, out); } });
  body.append(box);
  runBoard(board.token, out, box, head, input);
  return box;
}

let boardReading = false;
async function runBoard(token, out, box, head, input) {
  box.classList.add("running");
  boardReading = true;
  try {
    await readEvents(await post("/api/board", { token }), ev => {
      if (ev.board_text !== undefined) {
        out.append(document.createTextNode(ev.board_text + "\n"));
        while (out.childNodes.length > 600) out.firstChild.remove();      // a board can talk all day
        toBottom();
      }
      if (ev.board_error) { out.append(make("span", "dim", ev.board_error + "\n")); box.classList.add("bad"); }
      if (ev.board_done) box.classList.add("ok");
    });
  } catch { out.append(make("span", "dim", "(the monitor stopped)\n")); }
  finally { boardReading = false; box.classList.remove("running"); if (input) input.disabled = true; out.append(make("span", "dim", "(disconnected)\n")); toBottom(); }
}

// Send one typed line, going through the normal action path so the first send on a
// connection still asks. Echoes the line into the monitor once it's sent.
async function sendToBoard(line, out) {
  let done;
  try { done = await ask("/api/board/send", { line }); }
  catch { out.append(make("span", "dim", "(couldn't send — the app didn't answer)\n")); return; }
  if (done.choices && done.confirm) {                    // the first-send safety check
    const row = make("div", "termbtns"), yes = make("button", "go", "Send it"), no = make("button", "", "No");
    yes.type = no.type = "button";
    out.parentElement.append(row);
    const note = make("span", "dim", done.say + "\n"); out.append(note);
    yes.addEventListener("click", async () => {
      row.remove();
      const r = await ask("/api/press", { id: done.choices[0].id }).catch(() => ({}));
      note.remove();
      out.append(r.sent ? make("span", "sent", "» " + line + "\n")
        : make("span", "dim", (r.say || r.error || "That didn't go through.") + "\n"));
      toBottom();
    });
    no.addEventListener("click", () => { row.remove(); note.remove(); });
    row.append(yes, no);
    toBottom();
    return;
  }
  if (done.sent) out.append(make("span", "sent", "» " + line + "\n"));
  else if (done.say || done.error) out.append(make("span", "dim", (done.say || done.error) + "\n"));
  toBottom();
}

// Builds text, `code`, **bold** and ``` blocks as DOM nodes, never as raw HTML.
function render(el, text) {
  el.replaceChildren();
  text.split("```").forEach((part, i) => {
    if (i % 2) {
      const pre = make("pre"), code = part.replace(/^[\w+#.-]*\n/, "").replace(/\n$/, "");
      pre.append(make("code", "", code));
      // An empty button labelled from CSS, so its word stays out of the spoken/streamed text.
      const copy = make("button", "copy");
      copy.type = "button";
      copy.setAttribute("aria-label", "Copy code");
      copy.addEventListener("click", async () => {
        if (await copyText(code)) { copy.classList.add("done"); setTimeout(() => copy.classList.remove("done"), 1200); }
      });
      pre.append(copy);
      el.append(pre);
      return;
    }
    if (i) part = part.replace(/^\n+/, "");
    for (const bit of part.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
      const tag = bit.length > 2 && bit.startsWith("`") ? "code"
        : bit.length > 4 && bit.startsWith("**") ? "strong" : "";
      el.append(!tag ? bit : make(tag, "", tag === "code" ? bit.slice(1, -1) : bit.slice(2, -2)));
    }
  });
}

// Fades in the words that have just arrived. fresh holds [where they start, when they came].
function fadeWords(body, fresh) {
  const now = performance.now();
  while (fresh.length && now - fresh[0][1] > 500) fresh.shift();
  if (still.matches || !fresh.length) return;
  const nodes = [], walk = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  let at = 0;
  while (walk.nextNode()) { nodes.push([walk.currentNode, at, walk.currentNode.length]); at += walk.currentNode.length; }
  for (const [node, start, size] of nodes) {
    let rest = node, from = start;
    fresh.forEach(([begin, when], i) => {
      const end = fresh[i + 1]?.[0] ?? at;
      const a = Math.max(begin, from), b = Math.min(end, start + size);
      if (b <= a) return;
      const piece = a > from ? rest.splitText(a - from) : rest;
      rest = b - a < piece.length ? piece.splitText(b - a) : piece;
      from = b;
      const span = make("span", "fresh");
      span.style.animationDelay = `${when - now}ms`;     // carries on where it was
      piece.replaceWith(span);
      span.append(piece);
    });
  }
}

function bubble(kind, text, who = avatar().name) {
  const el = make("div", "msg panel " + kind), body = make("div", "body");
  if (kind === "user") body.textContent = text;
  else { render(body, text); el.append(make("div", "who", who)); }
  el.append(body);
  $("log").append(el);
  $("greeting").hidden = true;
  toBottom();
  return { el, body };
}
const toBottom = () => { $("log").scrollTop = $("log").scrollHeight; };

function remember(role, content, extra = {}) {
  messages.push({ role, content, ...extra });
  store.set("messages", messages);
}

function setBusy(on) {
  $("send").textContent = on ? "Stop" : "Send";
  document.body.classList.toggle("busy", on);
  $("new").disabled = $("mic").disabled = on;
  setState(on ? "working" : "idle");
}

/* ---------- speaking and listening ---------- */
function hush() {
  if (!speech) return;
  speech = voiceLevel = 0;
  $("hush").hidden = !guiding;
  setState(running ? "working" : "idle", running ? "Replying" : undefined);
  return post("/api/speak/stop").catch(() => {});
}

const willSpeak = asked => info.speaks.includes(prefs.replies) && (prefs.aloud || voiceMode || byKey || asked);

// Loads the voice before there is anything to say, so that it can start at once.
let warmed = 0;
function warmVoice() {
  if (!willSpeak() || Date.now() - warmed < 3000) return;
  warmed = Date.now();
  post("/api/speak", { warm: true, avatar: prefs.avatar, language: prefs.replies }).catch(() => {});
}

// Where the last whole sentence after `from` ends, or `from` when there is none yet.
function sentenceEnd(text, from) {
  let end = from;
  for (const stop of text.slice(from).matchAll(/[.!?…]["'”’)*_]*(?=\s)|[।॥]|\n/g)) {
    const at = from + stop.index + stop[0].length;
    if (/(^|\s)\d+\.$/.test(text.slice(from, at))) continue;                // the number of a list item
    if ((text.slice(from, at).match(/```/g) || []).length % 2) continue;      // inside code
    if (/[\p{L}\p{N}]/u.test(text.slice(from, at))) end = at;
  }
  if (end || from) return end;
  // The very first words may end at a comma, so that he starts sooner.
  const pause = text.match(/^[^`\n]{12,}?[,;:](?=\s)/);
  return pause ? pause[0].length : from;
}

// Reads a reply aloud while it is still being written: write() as it grows, finish() at the end.
function speakAlong() {
  let sent = 0, spoken = null, opened = null, chain = Promise.resolve(), id = 0;
  const pass = (text, end = false) => {
    chain = chain.then(async () => {
      const number = await opened;
      if (number && speech === id) await post("/api/speak/more", { speech: number, text, end });
    }).catch(() => {});
  };
  return {
    write(text) {
      const end = willSpeak() ? sentenceEnd(text, sent) : sent;
      if (end === sent || (spoken && speech !== id)) return;                  // nothing new, or told to be quiet
      const piece = text.slice(sent, end);
      sent = end;
      if (spoken) return pass(piece);
      opened = new Promise(go => { spoken = speak(piece, false, go); });
      id = speech;
    },
    async finish(text) {
      if (!spoken) return text ? speak(text) : undefined;
      pass(text.slice(sent), true);
      await spoken;
    },
  };
}

// opened: called with the number of this speech when more of it will follow.
async function speak(text, asked = false, opened = null) {
  if (!willSpeak(asked)) return;
  const id = speech = ++speechCount;
  $("hush").hidden = false;
  setState("speaking");
  let error = "";
  try {
    await readEvents(await post("/api/speak", { text, more: !!opened, avatar: prefs.avatar, language: prefs.replies }), e => {
      if (e.speech) opened?.(e.speech);
      if (e.level !== undefined && speech === id) voiceLevel = e.level;
      error = e.error || error;
    });
  } catch { error = "The reply could not be read aloud."; }
  opened?.(0);
  if (speech !== id) return;     // stopped, or replaced by a newer reply
  speech = voiceLevel = 0;
  $("hush").hidden = !guiding;
  setState(running ? "working" : "idle", running ? "Replying" : undefined);
  if (error) bubble("error", error);
}

// Records one message. Resolves to what was heard, or "" after showing why not.
// hold: listens until the talk key is let go, however long the pauses are.
async function hear(hold = false) {
  const began = performance.now();
  const controller = mic = new AbortController();
  $("mic").textContent = "Done";
  $("mic").classList.add("on");
  $("send").disabled = $("new").disabled = true;
  await hush();                  // so the microphone doesn't hear the reply
  setState("warming");
  let heard = "", error = "";
  try {
    await readEvents(await post("/api/listen", { language: prefs.hears, hold }, controller.signal), event => {
      if (event.ready) {
        setState("listening");
        warmVoice();
        if (hold && !held) post("/api/listen/finish").catch(() => {});      // let go while the mic was waking up
      }
      if (event.level !== undefined) loudness = event.level;
      if (event.transcribing) { $("mic").disabled = true; loudness = 0; setState("hearing"); }
      heard = event.heard || heard;
      error = event.error || error;
    });
  } catch {
    if (!controller.signal.aborted) error = "Can't reach the app. Check that it's still running.";
  }
  mic = null;
  loudness = 0;
  $("mic").textContent = "Mic";
  $("mic").classList.remove("on");
  $("mic").disabled = $("send").disabled = $("new").disabled = false;
  setState("idle");
  const slip = hold && performance.now() - began < 1500;      // Alt was only brushed
  if (error && !controller.signal.aborted && !slip) {
    document.querySelectorAll(".msg.error").forEach(e => e.remove());
    bubble("error", error);
  }
  return heard;
}

/* ---------- things on this computer ---------- */
function closeQuestion() {
  question?.box.remove();
  question = null;
}

async function press(id, box) {
  if (running || mic) return;
  if (box === question?.box) closeQuestion();
  hush();
  running = new AbortController();
  setBusy(true);
  let done;
  try { done = await ask("/api/press", { id }, running.signal); }
  catch { done = { error: "Can't reach the app. Check that it's still running." }; }
  running = null;
  setBusy(false);
  await showAction(done);
}

function choiceButtons(done) {
  const box = make("div", "choices" + (done.choices[0].folder ? " files" : ""));
  for (const c of done.choices) {
    const go = make("button", done.confirm ? "main" : "", c.folder ? "Open" : c.label);
    go.type = "button";
    go.onclick = () => press(c.id, box);
    if (!c.folder) { box.append(go); continue; }
    const row = make("div", "file"), name = make("div", "", c.label);
    const folder = make("button", "", "Show in folder");
    folder.type = "button";
    folder.onclick = () => press(c.folder, box);
    name.append(make("small", "", c.detail));
    row.append(name, go, folder);
    box.append(row);
  }
  if (done.confirm) {
    const no = make("button", "", "No");
    no.type = "button";
    no.onclick = () => { closeQuestion(); wake?.(); };
    box.append(no);
  }
  return box;
}

async function showAction(done) {
  if (done.guide) { ask("/api/card", { do: "hide" }).catch(() => {}); startGuide(done.guide); }     // not in the way of what he points at
  const text = done.say || done.error;
  const { el, body } = bubble(done.error ? "error" : "assistant", text);
  remember("assistant", text, { local: true, who: avatar().name });
  if (done.filetext) body.append(fileView(done.filetext));   // a file's contents, shown verbatim
  if (done.shell) shellView(done.shell, body);               // a command to approve, then run live
  if (done.board) boardView(done.board, body);               // a live serial monitor for a USB board
  if (done.choices) {
    const box = choiceButtons(done);
    el.append(box);
    if (done.confirm) question = { box, id: done.choices[0].id };
  }
  if (done.picture) el.append(pictureOf(done.picture, text));
  toBottom();
  if (!done.quiet && !done.guide) {
    const names = done.choices && !done.confirm ? "\n" + done.choices.map(c => c.label).join("\n") : "";
    keepOnScreen(text + names + (done.confirm ? "\nSay yes or no." : ""), { picture: done.picture, question: !!done.confirm });
  }
  await speak(text);
}

// Tries the message as a request for this computer. True when it was one.
async function act(text) {
  if (question) {
    const { id, box } = question;
    const plain = text.toLowerCase().replace(/[^a-z ]/g, "").trim();
    if (/^(yes|yeah|yep|sure|ok|okay|do it|open it|go ahead)( please)?$/.test(plain)) {
      messages.at(-1).local = true;
      await press(id, box);
      return true;
    }
    closeQuestion();             // anything else means the answer was not yes
    if (/^(no|nope|cancel|stop|dont|never mind|nevermind)( thanks| thank you)?$/.test(plain)) {
      messages.at(-1).local = true;
      await showAction({ say: "Okay, I won't." });
      return true;
    }
  }
  if (await aboutCards(text) || await aboutCalm(text)) return true;
  const item = text.match(/^(?:please )?add (.+?) to (?:my |the )?(?:to[- ]?do )?list[.!]?$/i);
  if (item) {
    addTodo(item[1]);
    messages.at(-1).local = true;
    await showAction({ say: `Added ${item[1]} to your list.` });
    return true;
  }
  const wish = /\btheme\b/i.test(text) && /^(please |can you |could you )*(change|switch|set|use|put|make|turn|apply)\b/i.test(text)
    && Object.entries(THEMES).find(([id, theme]) => new RegExp(`\\b(${theme.name}|${id})\\b`, "i").test(text));
  if (wish) {
    setPref("theme", wish[0]);
    paint();
    messages.at(-1).local = true;
    await showAction({ say: wish[0] === "system" ? "The theme now follows your system." : `The theme is now ${wish[1].name}.` });
    return true;
  }
  const hand = /^(please |can you |could you )*((turn|switch) (on|off)|start|enable|use|stop|disable|end|turn|switch) (the |my )?hand[- ]?(control|tracking)( on| off)?( please)?[.!?]?$/i.test(text);
  if (hand && info.can_hands) {
    const on = !/\b(off|stop|disable|end)\b/i.test(text);
    messages.at(-1).local = true;
    if (on) startHands(); else stopHands();
    await showAction({ say: on ? "Say yes in the system window, then show me your open hand." : "Hand control is off." });
    return true;
  }
  running = new AbortController();
  const { signal } = running;
  setBusy(true);
  let done;
  // The last real reply, so "save that as …" can keep the code Hika just wrote.
  const prior = (messages.filter(m => m.role === "assistant" && !m.local).at(-1)?.content || "").slice(0, 100000);
  try { done = await ask("/api/act", { text, prior, engine: prefs.engine, language: prefs.replies, place: prefs.place }, signal); }
  catch { done = signal.aborted ? { say: "Stopped." } : { chat: true }; }
  running = null;
  setBusy(false);
  if (done.chat) return false;
  // Stays on this computer: the app leaves local messages out of what it sends.
  messages.at(-1).local = true;
  await showAction(done);
  return true;
}

/* ---------- chatting ---------- */
async function reply() {
  const controller = running = new AbortController();
  setBusy(true);
  const { el, body } = bubble("assistant wait", "Thinking…");
  const started = Date.now();
  const timer = setInterval(() => {
    const s = Math.round((Date.now() - started) / 1000);
    if (s < 5) return;
    body.textContent = `Thinking… ${s}s` + (s >= 15 ? ". The service is slow right now." : "");
    setState("working", `Thinking, ${s}s`);
  }, 1000);

  let text = "", error = "", finished = false;
  const aloud = speakAlong();
  const fresh = [];
  try {
    await readEvents(await post("/api/chat", {
      messages: messages.slice(-60), engine: prefs.engine,
      avatar: prefs.avatar, language: prefs.replies,
    }, controller.signal), event => {
      if (event.error) error = event.error;
      if (event.done) finished = true;
      if (!event.text) return;
      if (!text) { clearInterval(timer); el.classList.remove("wait"); setState("working", "Replying"); }
      text += event.text;
      const m = $("log"), follow = m.scrollHeight - m.scrollTop - m.clientHeight < 80;
      fresh.push([el.dataset.length | 0, performance.now()]);
      render(body, text);
      el.dataset.length = body.textContent.length;
      fadeWords(body, fresh);
      if (follow) toBottom();
      aloud.write(text);
    });
    if (!finished && !error) error = "The reply was cut off.";
  } catch {
    if (!controller.signal.aborted) error = "Can't reach the app. Check that it's still running.";
  }
  clearInterval(timer);
  running = null;
  if (controller.signal.aborted) hush();
  setBusy(false);
  if (speech) setState("speaking");

  if (text) remember("assistant", text, { who: avatar().name });
  else el.remove();
  if (error || !text) {
    const note = bubble("error", error || "Stopped.");
    if (!text) {
      const again = make("button", "", "Try again");
      again.type = "button";
      again.onclick = () => { if (!running && !mic) { note.el.remove(); reply(); } };
      const box = make("div", "choices");
      box.append(again);
      note.el.append(box);
      toBottom();
    }
  }
  if (finished) keepOnScreen(body.textContent);
  if (finished || (text && !controller.signal.aborted)) await aloud.finish(finished ? text : "");
  return finished;
}

// Handles one message, typed or spoken. False when no answer came.
// fromRoom: heard while a song was playing, so only a request to the app counts, not the lyrics.
async function submit(text, fromRoom = false) {
  lastAsked = text;
  hush();
  warmVoice();
  document.querySelectorAll(".msg.error").forEach(e => e.remove());
  remember("user", text);
  const said = bubble("user", text);
  const done = await act(text);
  if (!done && fromRoom) {
    said.el.remove();
    messages.pop();
    store.set("messages", messages);
    return true;
  }
  store.set("messages", messages);
  return done || reply();
}

function send() {
  const text = $("input").value.trim();
  if (running || mic || !text) return;
  $("input").value = "";
  grow();
  submit(text);
}

/* ---------- talking: listen, answer, listen again ---------- */
async function startVoice() {
  if (voiceMode || running || mic) return;
  voiceMode = true;
  $("talk").textContent = "Stop talking";
  let misses = 0;
  while (voiceMode) {
    const heard = await hear();
    if (!voiceMode) break;
    if (heard) {
      misses = await submit(heard, songPlaying) ? 0 : misses + 1;
    } else misses++;
    if (voiceMode && misses >= 2) {     // don't keep the mic open for an empty room
      setState("idle", "Paused. Click the orb to go on.");
      await new Promise(go => { wake = go; });
      wake = null;
      misses = 0;
    }
  }
}

function stopVoice() {
  if (!voiceMode) return;
  voiceMode = false;
  mic?.abort();
  running?.abort();
  hush();
  wake?.();
  $("talk").textContent = "Talk";
  setState("idle");
}

function interrupt() {
  if (guiding) return stopGuide();
  if (state === "listening") post("/api/listen/finish").catch(() => {});
  else if (speech) { hush(); if (voiceMode) running?.abort(); }
  else if (running) running.abort();
  else if (wake) wake();
  else if (!mic) startVoice();
}

// The talk key: Alt, or Command on a Mac. Held down it listens, let go it answers.
async function holdDown() {
  if (held || voiceMode || !info.can_listen) return;      // in a spoken conversation he already listens
  held = true;
  const since = Date.now();
  stopGuide();
  hush();
  running?.abort();
  while ((running || mic) && Date.now() - since < 2000) await new Promise(go => setTimeout(go, 30));
  if (!held || running || mic) return;
  const heard = await hear(true);
  if (!heard) return;
  byKey = true;
  try { await submit(heard, false); } finally { byKey = false; }
}
function holdUp() {
  if (!held) return;
  held = false;
  // A moment more, so the end of the last word isn't cut off.
  if (mic) setTimeout(() => { if (!held && mic) post("/api/listen/finish").catch(() => {}); }, 150);
}
function holdCancel() {
  if (!held) return;
  held = false;
  mic?.abort();
}
async function watchHoldKey() {
  for (;;) {
    try {
      await readEvents(await post("/api/holdkey", { do: "watch" }), e =>
        ({ down: holdDown, up: holdUp, cancel: holdCancel })[e.key]?.());
    } catch { /* the app is starting again */ }
    holdCancel();
    await new Promise(go => setTimeout(go, 3000));
  }
}
// In Hika's own window it works without the add-on.
const TALK_KEY = /mac/i.test(navigator.platform) ? "Meta" : "Alt";
let holdTimer = 0;
function leaveKey(after) { clearTimeout(holdTimer); holdTimer = 0; after(); }
document.addEventListener("keydown", e => {
  if (e.key !== TALK_KEY || e.ctrlKey || e.shiftKey) return leaveKey(holdCancel);
  e.preventDefault();
  if (!e.repeat && !holdTimer && !held) holdTimer = setTimeout(holdDown, 350);
});
document.addEventListener("keyup", e => { if (e.key === TALK_KEY) { e.preventDefault(); leaveKey(holdUp); } });

function showHoldKey(error = "") {
  const on = info.holdkey;
  $("holdset").hidden = !info.can_listen || !on || on === "none";
  $("holdkey").textContent = on === "off" ? "Turn on" : "Turn off";
  $("holdnote").textContent = error || {
    off: "Works in Hika's own window already. Turning it on adds a small add-on to your desktop, so it works in every app. It sees only whether Alt is held, not what you type.",
    soon: "Log out and in once, then it works in every app. Hika needs to be open.",
    on: "Hold Alt, talk, and let go. Hika needs to be open, but he can be behind other windows.",
  }[on] || "";
}
$("holdkey").onclick = async () => {
  $("holdkey").disabled = true;
  let done = {};
  try { done = await ask("/api/holdkey", { do: info.holdkey === "off" ? "on" : "off" }); } catch { done.error = "That didn't work. Try again."; }
  $("holdkey").disabled = false;
  info.holdkey = done.holdkey || info.holdkey;
  showHoldKey(done.error);
};

/* ---------- hand control ---------- */
let handRun = null;      // AbortController while hand control is on or starting
const handText = text => put($("handstate"), text);

/* ---------- Hika shows how, with the real cursor ---------- */
async function startGuide(id) {
  if (guiding) return;
  const controller = guiding = new AbortController();
  $("hush").textContent = "Stop Hika";
  let note = "";
  const say = text => { bubble("assistant", text); remember("assistant", text, { local: true, who: avatar().name }); toBottom(); };
  $("hush").hidden = false;
  try {
    await readEvents(await post("/api/guide", { id, avatar: prefs.avatar, aloud: prefs.aloud || voiceMode }, controller.signal), e => {
      if (e.error) note = e.error;
      if (e.step) say(e.step);
    });
  } catch { if (!controller.signal.aborted) note = "I lost touch with the app, so I stopped."; }
  guiding = null;
  $("hush").textContent = "Stop voice";
  $("hush").hidden = !speech;
  if (note) bubble("error", note);
  toBottom();
}
function stopGuide() {
  if (guiding) post("/api/guide/stop").catch(() => {});
}

async function startHands() {
  if (handRun || !info.can_hands) return;
  const controller = handRun = new AbortController();
  $("hands").setAttribute("aria-pressed", "true");
  $("hands").textContent = "Turn off";
  handText("Starting");
  chips();
  let note = "Camera is off";
  try {
    await readEvents(await post("/api/hands", { speed: prefs.handspeed }, controller.signal), e => {
      if (e.error) note = e.error;
      if (controller.signal.aborted) return;
      if (e.asking) handText("Waiting for your OK in the system window");
      if (e.camera === undefined) return;
      $("camera").hidden = !e.camera;
      handText(!e.camera ? "Starting the camera" : e.drag ? "Dragging" : e.pinch ? "Click. Keep holding to drag"
        : e.edge ? "At the edge of the camera. Hold there to keep going" : e.hand ? "Your hand moves the pointer" : "Show your open hand to the camera");
    });
  } catch {
    if (!controller.signal.aborted) note = "Hand control stopped. Check that the app is still running.";
  }
  handRun = null;
  chips();
  $("camera").hidden = true;
  $("hands").setAttribute("aria-pressed", "false");
  $("hands").textContent = "Turn on";
  handText(note);
}

async function stopHands() {
  if (!handRun) return;
  handText("Turning off");
  try { await post("/api/hands/stop"); } catch { handRun?.abort(); }
}

/* ---------- home, avatars, settings ---------- */
const STATS = [["cpu", "CPU"], ["gpu", "GPU"], ["memory", "Memory"], ["disk", "Storage"], ["battery", "Battery"]];
for (const [key, name] of STATS) {
  const el = make("div", "stat");
  el.id = "stat-" + key;
  el.append(make("span", "", name), make("b", "", "–"), make("i"), make("small"));
  $("stats").append(el);
}
let lastStats = 0;
// Leaves text alone when it has not changed, so nothing is redrawn for no reason.
const put = (el, text) => { if (el.textContent !== text) el.textContent = text; };
async function refreshStats() {
  if (document.hidden) return;
  if (!document.hasFocus() && Date.now() - lastStats < 9000) return;
  lastStats = Date.now();
  let s;
  try { s = await (await fetch("/api/stats?" + [shown("busy") && "apps", shown("sound") && "sound"].filter(Boolean).join("&"))).json(); } catch { return; }
  for (const [key] of STATS) {
    const el = $("stat-" + key), value = s[key];
    put(el.querySelector("b"), value === null ? "–" : value + "%");
    el.querySelector("i").style.setProperty("--v", (value || 0) / 100);
    put(el.querySelector("small"), s[key + "_text"] || "");
  }
  showNetwork(s);
  showBusy(s.apps);
  showSound(s.sound);
  showSong(s.song || {});
  chips(s.song || {});
  showComing(s.reminders);
  // The desktop's to-do widget may have changed the list.
  if (s.todos && String(s.todos) !== String(todos) && !document.querySelector("#todos :checked")) { todos = s.todos; showTodos(); }
}

// New files on disk: takes them in as soon as nothing is going on. The chat is kept.
let pageMark = "", updating = false;
async function takeUpdate({ page, restart }) {
  if (!page || updating) return;                 // "" while files are still being copied
  pageMark = pageMark || page;
  if (page === pageMark && !restart) return;
  const field = document.activeElement?.matches("input, textarea, select") && document.activeElement !== $("input");
  if (state !== "idle" || running || mic || speech || guiding || handRun || voiceMode || question || field
    || studioBusy() || commandRunning || boardReading || $("input").value.trim() || document.querySelector("dialog[open]")) return;
  updating = true;
  try {
    if (restart && (await ask("/api/restart")).ok) {
      store.set("updated", Date.now());
      // In the app's own window a new one opens; in a browser tab this page waits for it.
      for (let i = 0; i < 40; i++) {
        await new Promise(r => setTimeout(r, 500));
        try { if (!(await (await fetch("/api/update")).json()).restart) break; } catch { /* still starting */ }
      }
    } else if (page === pageMark) { updating = false; return; }
  } catch { updating = false; return; }
  store.set("updated", Date.now());
  location.reload();
}

const clockTime = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
let artShown = "";
function showSong({ title, artist, app, playing, art, length, position }) {
  songPlaying = !!playing;
  put($("song"), title || "Nothing playing");
  $("song").title = title || "";
  put($("artist"), title ? [artist, app].filter(Boolean).join(", ") : "Play a song or video in any app");
  $("songbuttons").hidden = !title;
  $("progress").hidden = !(title && length);
  if (length) {
    $("progress").style.setProperty("--v", Math.min(1, position / length));
    put($("position"), clockTime(position));
    put($("length"), clockTime(length));
  }
  put($("playpause"), playing ? "Pause" : "Play");
  // Covers are web addresses or files; the app passes files on.
  const key = title ? title + (art || "") : "";
  if (key === artShown) return;
  artShown = key;
  [$("song"), $("artist"), $("cover")].forEach(appear);
  $("art").hidden = true;
  if (art) $("art").src = art.startsWith("https://") ? art : "/api/cover?" + encodeURIComponent(key);
}

function greet() {
  const h = new Date().getHours();
  const hi = h < 5 ? "Up late" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
  $("greeting").textContent = profile.name ? `${hi}, ${profile.name}${h < 5 ? "?" : ""}` : h < 5 ? "Up late?" : hi;
}

function paint() {
  applyTheme();
  matchDesktop();
  $("input").placeholder = "Message " + avatar().name;
  for (const b of $("avatars").children) b.setAttribute("aria-pressed", b.value === prefs.avatar);
  const own = prefs.engine !== "local" && info.ai?.apps.find(a => a.id === info.ai.app);
  const online = prefs.engine === "online" || (prefs.engine === "auto" && !info.local_model);
  $("where").textContent = own ? own.name : online ? "Online AI" : info.local_model ? "Private AI" : "No local AI";
  $("where").parentElement.classList.toggle("on", !!own || online || !!info.local_model);
  chips();
  $("enginenote").textContent = own ? `Chats go to ${own.name}, with your key. If it can't answer, Hika uses ${info.local_model ? "your local model or " : ""}the free online service (Pollinations) and tells you. Change it under AI apps at the top.`
    : online
    ? "Chats go to Pollinations, a free online service. Leave out passwords and private details. Open and find requests stay on this computer."
    : info.local_model && prefs.engine === "local" ? "Chats stay on this computer."
    : info.local_model ? "Chats stay on this computer \u2014 unless the local model can't answer, when Hika falls back to the free online service (Pollinations) and tells you."
    : "Start Ollama with a model, or choose Online.";
  const heard = info.languages[prefs.replies];
  $("voicenote").textContent = !info.can_listen ? "No speech tools found on this computer, so the mic is hidden."
    : !info.speaks.includes(prefs.replies) ? `There is no ${heard} voice installed yet, so ${heard} replies are shown but not spoken.`
    : "The mic is on only while you use Mic or Voice mode. Your voice never leaves this computer.";
  if (still.matches) draw();
}

function clock() {
  const now = new Date();
  put($("time"), now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
  put($("date"), now.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }));
  greet();
  showCalendar();
  showWorld();
}

/* Weather from Open-Meteo, which needs no key. Off until a city is set. */
const SKY = [[0, "clear"], [2, "partly cloudy"], [3, "cloudy"], [48, "foggy"], [57, "drizzle"], [67, "rain"],
  [77, "snow"], [82, "showers"], [86, "snow showers"], [99, "thunderstorms"]];
const skyName = code => SKY.find(([top]) => code <= top)?.[1] || "";
async function weather() {
  if (!prefs.place) { $("weather").textContent = "Set your city in Settings for weather"; showForecast(); return; }
  const { name, lat, lon } = prefs.place;
  try {
    const w = await (await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m,weather_code&daily=weather_code,temperature_2m_max,temperature_2m_min&forecast_days=5&timezone=auto`)).json();
    $("weather").textContent = `${Math.round(w.current.temperature_2m)}° and ${skyName(w.current.weather_code)} in ${name}`;
    showForecast(w.daily);
  } catch { $("weather").textContent = "Weather is unavailable right now"; }
}
async function setCity() {
  const city = $("city").value.trim();
  if (!city) { setPref("place", null); weather(); matchDesktop(); return; }
  if (city === prefs.place?.name) return;
  try {
    const found = await (await fetch("https://geocoding-api.open-meteo.com/v1/search?count=1&name=" + encodeURIComponent(city))).json();
    const p = found.results?.[0];
    if (!p) { $("citynote").textContent = `No city called ${city} was found.`; return; }
    setTimeout(matchDesktop);
    setPref("place", { name: p.name, lat: p.latitude.toFixed(2), lon: p.longitude.toFixed(2) });
    $("citynote").textContent = `Showing weather for ${[p.name, p.admin1, p.country].filter(Boolean).join(", ")}.`;
    weather();
  } catch { $("citynote").textContent = "The weather service could not be reached."; }
}

let todos = store.get("todos", []);
// The app keeps the list, because the desktop widget shows it too.
async function saveTodos(change) {
  try { todos = (await ask("/api/todos", change)).todos || todos; } catch { /* shown again at the next refresh */ }
  showTodos();
}
function showTodos() {
  $("todos").replaceChildren(...todos.map(text => {
    const li = make("li"), label = make("label"), box = make("input");
    box.type = "checkbox";
    box.onchange = () => setTimeout(() => saveTodos({ remove: text }), 350);
    label.append(box, text);
    li.append(label);
    return li;
  }));
}
async function addTodo(text) {
  text = text.trim();
  if (!text) return;
  await saveTodos({ add: text });
  if ($("todos").lastChild) appear($("todos").lastChild);
}

function options(select, entries, value, change) {
  select.replaceChildren(...entries.map(([v, label]) => new Option(label, v)));
  select.value = value;
  select.onchange = () => { change(select.value); paint(); };
}

// Lets a newly picked voice be heard, unless something else is being said, heard or written.
function sayHello() {
  const { name } = avatar(), can = info.speaks.includes(prefs.replies);
  $("voicesnote").textContent = can ? "" : `${name} has no ${info.languages[prefs.replies]} voice installed, so replies are only shown.`;
  if (!can || mic || running || guiding || voiceMode) return;
  const hello = { en: `Hi, I'm ${name}. This is my voice.`, hi: `नमस्ते, मैं ${name} हूँ। यह मेरी आवाज़ है।` };
  speak(hello[prefs.replies] || name, true);
}

async function refresh() {
  try { info = await (await fetch("/api/status")).json(); } catch { /* the next message shows the problem */ }
  document.title = $("name").textContent = info.name;
  $("mic").hidden = $("talk").hidden = !info.can_listen;
  showHoldKey();
  $("handbox").hidden = $("handset").hidden = !info.can_hands;
  $("thread").hidden = $("threadset").hidden = !info.can_thread;
  $("autothread").checked = prefs.autothread;
  if (!handRun && !$("handstate").textContent) handText("Camera is off");
  options($("handspeed"), [["slow", "Slow"], ["normal", "Normal"], ["fast", "Fast"]], prefs.handspeed, v => setPref("handspeed", v));
  $("avatars").replaceChildren(...Object.entries(info.avatars).map(([id, a]) => {
    const b = make("button"), face = make("span", "face");
    b.type = "button";
    b.value = id;
    face.style.setProperty("--h", a.hue);
    b.append(face, a.name, make("small", "", a.role));
    b.onclick = () => { setPref("avatar", id); paint(); sayHello(); };
    return b;
  }));
  const languages = Object.entries(info.languages);
  showThemes();
  showHomeChoices();
  showDesktopChoices();
  showHika();
  options($("engine"), [["auto", "Automatic"], ["local", "This computer"], ["online", "Online"]], prefs.engine, v => { setPref("engine", v); refresh(); });
  options($("hears"), languages, prefs.hears, v => setPref("hears", v));
  options($("replies"), languages, prefs.replies, v => setPref("replies", v));
  $("aloud").checked = prefs.aloud;
  $("autotalk").checked = prefs.autotalk;
  showDiscord();
  showMail();
  showTelegram();
  showContacts();
  showNotes();
  showAI();
  $("onscreenset").hidden = $("onscreenset").nextElementSibling.hidden = !info.can_card;
  options($("onscreen"), [["always", "Always"], ["away", "When I'm in another app"], ["never", "Never"]], prefs.onscreen, v => { setPref("onscreen", v); if (v === "never") ask("/api/card", { do: "hide" }).catch(() => {}); });
  $("city").value = prefs.place?.name || "";
  $("permissions").replaceChildren(...Object.entries(info.permission_labels).map(([key, label]) => {
    const row = make("label", "set", label), select = make("select");
    options(select, [...(key === "shell" ? [] : [["allow", "Allow"]]), ["ask", "Ask every time"], ["off", "Off"]], info.permissions[key], async level => {
      try { info.permissions = (await ask("/api/permission", { name: key, level })).permissions || info.permissions; } catch { /* shown below */ }
      select.value = info.permissions[key];     // always show what was really saved
    });
    row.append(select);
    return row;
  }), ...Object.entries(info.switches || {}).map(([key, label]) => {
    const row = make("label", "set", label), box = make("input");
    box.type = "checkbox";
    box.checked = info.permissions[key] !== "off";
    box.onchange = async () => {
      try { info.permissions = (await ask("/api/permission", { name: key, level: box.checked ? "allow" : "off" })).permissions || info.permissions; } catch { /* shown below */ }
      box.checked = info.permissions[key] !== "off";
    };
    row.append(box);
    return row;
  }));
  paint();
}

// Which AI app answers. The one in use has the green dot, here and at the top of the window.
let aiOpen = null;           // the app whose key box is open, "" for the free AI
function showAI(note = "") {
  const { app, apps } = info.ai || { app: "", apps: [] };
  const open = aiOpen ?? app;
  $("aiapps").replaceChildren(...[{ id: "", name: "Free AI" }, ...apps].map(a => {
    const b = make("button", "chip" + (a.id === app ? " on" : ""));
    b.type = "button";
    b.append(make("i"), a.name);
    b.setAttribute("aria-pressed", a.id === open);
    b.title = a.id === app ? "Answering now" : "";
    b.onclick = () => {
      aiOpen = a.id;
      if (a.id === app) showAI();
      else if (!a.id || a.saved) changeAI({ do: "choose", app: a.id });
      else { showAI(); $("aikey").focus(); }
    };
    return b;
  }));
  const it = apps.find(a => a.id === open);
  $("aikeybox").hidden = !it;
  if (it) {
    $("aikeyname").textContent = `${it.name} key`;
    $("aikey").placeholder = it.saved ? "Saved. Paste a new one to change it" : "Paste the key";
    $("airemove").hidden = $("aimodelbox").hidden = !it.saved;
    if (it.saved) options($("aimodel"), it.models.map(m => [m, m]), it.model, model => changeAI({ do: "choose", app: it.id, model }));
  }
  $("ainote").textContent = note || (!it ? "The free AI answers. It needs no key."
    : it.saved ? `${it.name} answers now. Your chats go to ${it.name}, and it may charge your account.`
    : `Get a key at ${it.get}. ${["claude", "chatgpt"].includes(it.id) ? `It's separate from a ${it.name} subscription, and it's paid by use.` : "Check its price there."} It's kept in this computer's password store.`);
}
async function changeAI(what) {
  $("ainote").textContent = what.do === "save" ? "Checking the key" : "";
  $("aisave").disabled = true;
  let done;
  try { done = await ask("/api/ai", what); } catch { done = { error: "Can't reach the app." }; }
  $("aisave").disabled = false;
  if (done.ai) {
    info.ai = done.ai;
    if (what.do === "remove") aiOpen = null;
    // Choosing an app here means it should answer, even if only this computer did before.
    if (info.ai.app && what.do !== "remove" && prefs.engine === "local") setPref("engine", "auto");
  }
  paint();
  showAI(done.error);
}
function saveKey() {
  const key = $("aikey").value.trim(), app = aiOpen ?? info.ai?.app;
  $("aikey").value = "";             // the key itself is never shown again
  if (key && app) changeAI({ do: "save", app, key });
  else showAI("Paste the key first.");
}
$("aisave").onclick = saveKey;
$("aikey").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveKey(); } };
$("airemove").onclick = () => changeAI({ do: "remove", app: aiOpen ?? info.ai.app });

const DISCORD = "To post there, open your channel's settings in Discord, then Integrations, then Webhooks, and copy a webhook's link. Hika asks you before every post.";
function showDiscord(note = DISCORD) {
  $("discordset").hidden = !info.discord;
  $("discordnote").textContent = note;
}
async function saveDiscord(link) {
  let done;
  try { done = await ask("/api/discord", { link }); } catch { done = { error: "Can't reach the app." }; }
  if (!done.error) info.discord = done.discord;
  $("discordlink").value = "";       // the link itself is never shown again
  showDiscord(done.error || (info.discord ? "Saved in this computer's password store." : "Removed."));
}

const MAIL = "Use an app-password, not your normal password — your email's security settings make one "
  + "(Gmail: turn on 2-Step Verification, then App passwords). Hika shows every draft and sends only when you press Send.";
function showMail(note = MAIL) {
  const m = info.mail || {};
  $("mailset").hidden = !m.ready;
  $("mailwho").textContent = m.address || "Your email";
  if (m.ready && !$("mailaddress").value) $("mailaddress").value = m.address || "";
  if (m.name && !$("mailname").value) $("mailname").value = m.name || "";
  $("mailnote").textContent = note;
}
async function saveMail() {
  const address = $("mailaddress").value.trim(), password = $("mailpassword").value,
        name = $("mailname").value.trim(), host = $("mailhost").value.trim();
  $("mailpassword").value = "";      // the password is never shown again
  if (!address || !password) { showMail("Type your email and its app-password."); return; }
  $("mailsave").disabled = true;
  $("mailnote").textContent = "Checking your email";
  let done;
  try { done = await ask("/api/mail", { do: "save", address, password, name, host }); }
  catch { done = { error: "Can't reach the app." }; }
  $("mailsave").disabled = false;
  if (done.mail) info.mail = done.mail;
  showMail(done.error || (info.mail && info.mail.ready ? "Saved in this computer's password store." : ""));
}
async function removeMail() {
  let done;
  try { done = await ask("/api/mail", { do: "remove" }); } catch { done = { error: "Can't reach the app." }; }
  if (done.mail) info.mail = done.mail;
  $("mailpassword").value = "";
  showMail(done.error || "Removed.");
}

const TELEGRAM = "Open Telegram, make a bot with @BotFather and copy its token, send your new bot any message, "
  + "then paste the token here. Hika messages only you, and asks before every message.";
function showTelegram(note = TELEGRAM) {
  const t = info.telegram || {};
  $("telegramset").hidden = !t.ready;
  $("telegramwho").textContent = t.who || "Your bot";
  $("telegramnote").textContent = note;
}
async function saveTelegram() {
  const token = $("telegramtoken").value.trim();
  $("telegramtoken").value = "";             // the token is never shown again
  if (!token) { showTelegram("Paste your bot token to set it up."); return; }
  $("telegramsave").disabled = true;
  $("telegramnote").textContent = "Checking the bot";
  let done;
  try { done = await ask("/api/telegram", { do: "save", token }); } catch { done = { error: "Can't reach the app." }; }
  $("telegramsave").disabled = false;
  if (done.telegram) info.telegram = done.telegram;
  showTelegram(done.error || (info.telegram && info.telegram.ready ? "Saved in this computer's password store." : ""));
}
async function removeTelegram() {
  let done;
  try { done = await ask("/api/telegram", { do: "remove" }); } catch { done = { error: "Can't reach the app." }; }
  if (done.telegram) info.telegram = done.telegram;
  showTelegram(done.error || "Removed.");
}

const CONTACTS = "Teach Hika an email once and it writes to that person by name \u2014 "
  + "say \u201cMum is mum@example.com\u201d, or add one here. Hika never guesses an address.";
function showContacts(note = CONTACTS) {
  const people = (info.contacts && info.contacts.people) || [];
  $("contactsnote").textContent = note;
  const list = $("contactlist");
  list.textContent = "";
  for (const person of people) {
    const li = document.createElement("li");
    const who = document.createElement("span");
    who.textContent = person.name + " \u2014 " + person.address;
    const rm = document.createElement("button");
    rm.type = "button"; rm.textContent = "Remove";
    rm.onclick = () => forgetContact(person.name);
    li.append(who, rm);
    list.append(li);
  }
}
async function saveContact() {
  const name = $("contactname").value.trim(), address = $("contactaddr").value.trim();
  if (!name || !address) { showContacts("Type a name and an email to save it."); return; }
  let done;
  try { done = await ask("/api/contacts", { do: "save", name, address }); } catch { done = { error: "Can\'t reach the app." }; }
  if (done.contacts) info.contacts = done.contacts;
  if (!done.error) { $("contactname").value = ""; $("contactaddr").value = ""; }
  showContacts(done.error || "Saved.");
}
async function forgetContact(name) {
  let done;
  try { done = await ask("/api/contacts", { do: "remove", name }); } catch { done = { error: "Can\'t reach the app." }; }
  if (done.contacts) info.contacts = done.contacts;
  showContacts(done.error || "Removed.");
}

/* ---------- voice mode and chat mode ---------- */
function setMode(mode) {
  setPref("mode", mode);
  const voice = mode === "voice";
  document.body.classList.toggle("voice", voice);
  $("tovoice").setAttribute("aria-pressed", voice);
  $("tochat").setAttribute("aria-pressed", !voice);
  $("mode").textContent = voice ? "Switch to chat mode" : "Switch to voice mode";
  if (state === "idle") setState("idle");
  grow();
  toBottom();
  if (!voice && !$("settings").open) $("input").focus();
}
// Green when it is working or set up.
function chips(song) {
  const on = (id, yes) => $(id).classList.toggle("on", !!yes);
  on("chipvoice", info.can_listen);
  on("chipweather", prefs.place);
  on("chiphands", handRun);
  if (song) { on("chipmusic", song.title); put($("chipplayer"), song.app || "Music"); }
}
function openSettings(at) {
  refresh();
  $("settings").showModal();
  $("settings").scrollTop = 0;
  if (at) $(at).scrollIntoView({ block: "start" });
}

/* ---------- wiring ---------- */
$("tovoice").onclick = () => setMode("voice");
$("tochat").onclick = $("type").onclick = () => setMode("chat");
$("discordlink").onchange = () => { if ($("discordlink").value.trim()) saveDiscord($("discordlink").value); };
$("discordforget").onclick = () => saveDiscord("");
$("mailsave").onclick = saveMail;
$("mailforget").onclick = removeMail;
$("mailpassword").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveMail(); } };
$("telegramsave").onclick = saveTelegram;
$("telegramforget").onclick = removeTelegram;
$("telegramtoken").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveTelegram(); } };

const NOTES = "Tell Hika \u201cremember that \u2026\u201d and ask \u201cwhat did I say about \u2026\u201d later. Kept on this computer, no setup.";
function showNotes(note = NOTES) {
  const items = (info.notes && info.notes.notes) || [];
  $("notesnote").textContent = note;
  const list = $("notelist");
  list.textContent = "";
  for (const item of items) {
    const li = document.createElement("li");
    const what = document.createElement("span");
    what.textContent = item.text;
    const rm = document.createElement("button");
    rm.type = "button"; rm.textContent = "Remove";
    rm.onclick = () => forgetNote(item.id);
    li.append(what, rm);
    list.append(li);
  }
}
async function saveNote() {
  const text = $("notetext").value.trim();
  if (!text) { showNotes("Type something for Hika to remember."); return; }
  let done;
  try { done = await ask("/api/notes", { do: "save", text }); } catch { done = { error: "Can\'t reach the app." }; }
  if (done.notes) info.notes = done.notes;
  if (!done.error) $("notetext").value = "";
  showNotes(done.error || "Saved.");
}
async function forgetNote(id) {
  let done;
  try { done = await ask("/api/notes", { do: "remove", id }); } catch { done = { error: "Can\'t reach the app." }; }
  if (done.notes) info.notes = done.notes;
  showNotes(done.error || "Removed.");
}

$("contactsave").onclick = saveContact;
$("contactname").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveContact(); } };
$("contactaddr").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveContact(); } };
$("notesave").onclick = saveNote;
$("notetext").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); saveNote(); } };
$("mode").onclick = () => setMode(prefs.mode === "voice" ? "chat" : "voice");
$("towidgets").onclick = () => openSettings("widgethead");
$("tothemes").onclick = () => openSettings("themehead");
// Typing in voice mode goes straight to the message box.
document.addEventListener("keydown", e => {
  if (prefs.mode !== "voice" || e.key.length !== 1 || e.key === " " || e.ctrlKey || e.altKey || e.metaKey
    || document.querySelector("dialog[open]") || e.target.closest?.("input, textarea, select")) return;
  setMode("chat");
});
function grow() {
  $("input").style.height = "auto";
  $("input").style.height = $("input").scrollHeight + "px";
}
$("form").onsubmit = e => { e.preventDefault(); running ? running.abort() : send(); };
$("input").oninput = () => { grow(); warmVoice(); };
$("input").onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
};
$("mic").onclick = async () => {
  if (mic) { post("/api/listen/finish").catch(() => {}); return; }
  if (running) return;
  const heard = await hear();
  if (!heard) return;
  $("input").value = [$("input").value.trim(), heard].filter(Boolean).join(" ");
  send();
};
$("hush").onclick = () => { stopGuide(); hush(); };
$("talk").onclick = () => voiceMode ? stopVoice() : startVoice();
$("orb").onclick = interrupt;
$("hands").onclick = () => handRun ? stopHands() : startHands();
$("camera").onclick = stopHands;
async function useThread(what) {
  let error = "";
  try { error = (await ask("/api/thread", { do: what })).error; } catch { error = "Thread could not be started."; }
  if (error) bubble("error", error);
}
$("thread").onclick = () => useThread("open");
$("quitthread").onclick = () => useThread("quit");
$("autothread").onchange = () => setPref("autothread", $("autothread").checked);
document.addEventListener("keydown", e => { if (e.key === "Escape") { stopVoice(); stopHands(); stopGuide(); } });
$("details").onclick = () =>
  $("details").setAttribute("aria-expanded", document.body.classList.toggle("show-details"));
$("new").onclick = () => {
  hush();
  closeQuestion();
  messages = [];
  store.set("messages", messages);
  const old = document.querySelectorAll(".msg");
  old.forEach(e => e.classList.add("leaving"));
  setTimeout(() => {
    old.forEach(e => e.remove());
    if (!document.querySelector(".msg")) $("greeting").hidden = false;
  }, still.matches ? 0 : 200);
  $("input").focus();
};
$("opensettings").onclick = () => openSettings();
$("openvoices").onclick = () => { $("voicesnote").textContent = ""; $("voices").showModal(); };
// A cross in the corner of every window, doing the same as Done and Escape.
for (const dialog of document.querySelectorAll("dialog")) {
  if (dialog.id === "welcome") continue;
  const cross = make("button", "cross");
  cross.type = "button";
  cross.title = "Close";
  cross.setAttribute("aria-label", "Close");
  cross.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  cross.onclick = () => closeDialog(dialog);
  dialog.prepend(cross);
}
$("closevoices").onclick = () => closeDialog($("voices"));
$("voices").oncancel = e => { e.preventDefault(); closeDialog($("voices")); };
function closeDialog(dialog) {
  dialog.classList.add("leaving");
  setTimeout(() => { dialog.close(); dialog.classList.remove("leaving"); }, still.matches ? 0 : 180);
}
const closeSettings = () => closeDialog($("settings"));
$("closesettings").onclick = closeSettings;
$("settings").oncancel = e => { if (e.target === $("settings")) { e.preventDefault(); closeSettings(); } };
$("aloud").onchange = () => { setPref("aloud", $("aloud").checked); if (!prefs.aloud) hush(); };
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paint);
$("art").onload = () => { $("art").hidden = false; };
$("autotalk").onchange = () => setPref("autotalk", $("autotalk").checked);
$("city").onchange = setCity;
$("newtodo").onkeydown = e => {
  if (e.key === "Enter" && !e.isComposing) { addTodo(e.target.value); e.target.value = ""; }
};
for (const b of document.querySelectorAll("[data-media]")) {
  b.onclick = async () => {
    await ask("/api/media", { what: b.dataset.media }).catch(() => {});
    setTimeout(() => { lastStats = 0; refreshStats(); }, 900);
  };
}

// The newest message stays in view while the orb above it grows and shrinks.
let logHeight = $("log").clientHeight;
new ResizeObserver(() => {
  const log = $("log"), shrunk = logHeight - log.clientHeight;
  if (log.scrollHeight - log.scrollTop - log.clientHeight - Math.max(0, shrunk) < 80) toBottom();
  logHeight = log.clientHeight;
}).observe($("log"));
setTimeout(() => document.body.classList.remove("enter"), 1800);

// An update must not turn the mic on by itself.
const justUpdated = Date.now() - store.get("updated", 0) < 30000;
// Replies from before he always knew his own name.
messages = messages.filter(m => m.role !== "assistant" || !/\b(my name is|i am|i'm) nemotron\b/i.test(m.content));
store.set("messages", messages);
messages.forEach(m => bubble(m.role, m.content, m.who));
toBottom();
startWidgets();
clock();
setInterval(clock, 5000);
weather();
setInterval(weather, 30 * 60000);
startHika();
startStudio();
// Profile: your name and photo, on this computer only.
function finishWelcome(name) { saveProfile({ name: name.trim() }); store.set("welcomed", true); closeDialog($("welcome")); }
$("me").onclick = () => profile.name ? openSettings("mesection") : $("welcome").showModal();
$("welcomephoto").onclick = $("settingsphoto").onclick = pickPhoto;
$("welcomego").onclick = () => finishWelcome($("welcomename").value);
$("welcomename").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) finishWelcome($("welcomename").value); };
$("welcomeskip").onclick = () => { store.set("welcomed", true); closeDialog($("welcome")); };
$("settingsname").oninput = () => saveProfile({ name: $("settingsname").value.trim() });
$("signout").onclick = () => { saveProfile({ name: "", photo: "" }); store.set("welcomed", false); closeSettings(); setTimeout(() => $("welcome").showModal(), 220); };
showMe();
if (!profile.name && !store.get("welcomed", false)) { $("welcome").showModal(); setTimeout(() => $("welcomename").focus(), 60); }
watchHoldKey();
setMode(prefs.mode);
showTodos();
saveTodos({ start: todos });
refresh().then(() => { if (prefs.autothread && info.can_thread) useThread("quiet"); if (prefs.autotalk && info.can_listen && !justUpdated) startVoice(); });
refreshStats();
setTimeout(() => { lastStats = 0; refreshStats(); }, 1300);   // CPU and GPU need two readings
setInterval(refreshStats, 3000);
// Checked even while the window is out of sight.
setInterval(async () => { try { takeUpdate(await (await fetch("/api/update")).json()); } catch { /* next time */ } }, 5000);
draw();
