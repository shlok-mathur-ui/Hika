/* The home screen's widgets (left, right or put away) and the ones on the desktop. */
const HOME = {
  stats: "This computer", hands: "Hand control", music: "Now playing",
  clock: "Date and weather", todos: "To-do", reminders: "Reminders", calendar: "Calendar", notes: "Notes",
  focus: "Focus timer", launch: "Quick open", radio: "Radio", network: "Internet speed", busy: "Using the most memory",
  forecast: "Next days", world: "World clock", countdown: "Countdown", water: "Water today",
  sound: "Volume", calc: "Calculator", money: "Money converter", habits: "Daily habits", stopwatch: "Stopwatch", game: "Tic-tac-toe",
};
const NEWEST = ["sound", "calc", "money", "habits", "stopwatch", "game"];
const USUAL = { left: ["stats", "hands", "focus", "launch", "network"], right: ["music", "sound", "clock", "todos", "calc", "money", "habits", "stopwatch", "game", "radio"] };

function homeLayout() {
  const saved = prefs.home || USUAL, seen = new Set();
  const list = side => (Array.isArray(saved[side]) ? saved[side] : [])
    .filter(id => Object.hasOwn(HOME, id) && !seen.has(id) && seen.add(id));
  return { left: list("left"), right: list("right") };
}

function placeWidgets(moved) {
  const layout = homeLayout();
  const element = id => document.querySelector(`[data-widget="${id}"]`);
  for (const id of Object.keys(HOME)) {
    if (!layout.left.includes(id) && !layout.right.includes(id)) $("shelf").append(element(id));
  }
  for (const side of ["left", "right"]) {
    layout[side].forEach((id, i) => {
      const el = element(id);
      if ($(side).children[i] !== el) $(side).insertBefore(el, $(side).children[i] || null);
    });
    document.body.classList.toggle("no-" + side, !layout[side].length);
  }
  if (moved) { showWorld(); appear(element(moved)); }
}

function changeHome(id, side, by = 0) {
  const layout = homeLayout();
  const from = ["left", "right"].find(s => layout[s].includes(id));
  if (by && from) {
    const list = layout[from], at = list.indexOf(id), to = at + by;
    if (to < 0 || to >= list.length) return;
    [list[at], list[to]] = [list[to], list[at]];
  } else {
    if (from) layout[from].splice(layout[from].indexOf(id), 1);
    if (side) layout[side].push(id);
  }
  setPref("home", layout);
  placeWidgets(id);
  showHomeChoices();
}

function showHomeChoices() {
  const layout = homeLayout();
  const focused = document.activeElement?.dataset?.key;
  const rows = [["left", "On the left"], ["right", "On the right"], ["", "Not shown"]].flatMap(([side, title]) => {
    const ids = side ? layout[side] : Object.keys(HOME).filter(id => !layout.left.includes(id) && !layout.right.includes(id));
    if (!ids.length) return [];
    return [make("h4", "", title), ...ids.map((id, i) => {
      const row = make("div", "set"), name = make("span", "", HOME[id]);
      const button = (label, action, off = false) => {
        const b = make("button", "", label);
        b.type = "button";
        b.disabled = off;
        b.dataset.key = id + label;
        b.setAttribute("aria-label", `${label}: ${HOME[id]}`);
        b.onclick = action;
        return b;
      };
      row.append(name);
      if (side) {
        row.append(button("Up", () => changeHome(id, side, -1), !i), button("Down", () => changeHome(id, side, 1), i === ids.length - 1),
          button(side === "left" ? "Move right" : "Move left", () => changeHome(id, side === "left" ? "right" : "left")),
          button("Remove", () => changeHome(id, "")));
      } else {
        row.append(button("Add left", () => changeHome(id, "left")), button("Add right", () => changeHome(id, "right")));
      }
      return row;
    })];
  });
  $("homechoices").replaceChildren(...rows);
  if (focused) $("homechoices").querySelector(`[data-key="${CSS.escape(focused)}"]:enabled`)?.focus();
}
function startWidgets() {
  $("usualhome").onclick = () => { setPref("home", null); placeWidgets(); showHomeChoices(); };
  $("desktoplogin").onchange = () => saveDesktop({ login: $("desktoplogin").checked });
  $("tidydesktop").onclick = () => saveDesktop({ tidy: true });
  // A home screen arranged before these widgets existed gets them once, at the end.
  if (prefs.home && !prefs.newwidgets) {
    const layout = homeLayout();
    for (const side of ["left", "right"]) {
      layout[side].push(...USUAL[side].filter(id => ["focus", "launch", "network", "radio"].includes(id)
        && !layout.left.includes(id) && !layout.right.includes(id)));
    }
    setPref("home", layout);
  }
  setPref("newwidgets", true);
  if (prefs.home && !prefs.newestwidgets) {
    const layout = homeLayout();
    layout.right.push(...NEWEST.filter(id => !layout.left.includes(id) && !layout.right.includes(id)));
    setPref("home", layout);
  }
  setPref("newestwidgets", true);
  startExtras();
  $("notes").value = store.get("notes", "");
  $("notes").oninput = () => store.set("notes", $("notes").value);
  placeWidgets();
}

/* ---------- on the desktop, drawn by desktop.py ---------- */
let sentLook = "";
// The page's colours as #rrggbb, so the desktop matches the theme.
function pageColors() {
  const probe = make("i"), ctx = make("canvas").getContext("2d", { willReadFrequently: true });
  document.body.append(probe);
  const colors = {};
  for (const key of ["page", "text", "muted", "accent"]) {
    probe.style.cssText = `transition: none; color: var(--${key})`;
    ctx.fillStyle = getComputedStyle(probe).color;
    ctx.fillRect(0, 0, 1, 1);
    colors[key] = "#" + [...ctx.getImageData(0, 0, 1, 1).data.slice(0, 3)].map(n => n.toString(16).padStart(2, "0")).join("");
  }
  probe.remove();
  return colors;
}
async function saveDesktop(change) {
  let error = "";
  try {
    const done = await ask("/api/desktop", { look: pageColors(), city: prefs.place, ...change });
    if (done.desktop) info.desktop = done.desktop;
    error = done.error || "";
  } catch { error = "The desktop widgets could not be changed."; }
  $("desktopnote").textContent = error || "They sit behind your windows. Drag one to move it.";
  showDesktopChoices();
}
function showDesktopChoices() {
  const now = info.desktop;
  $("desktopset").hidden = !info.can_desktop;
  if (!now) return;
  if ($("desktopchoices").children.length !== Object.keys(now.names).length) {
    $("desktopchoices").replaceChildren(...Object.entries(now.names).map(([id, name]) => {
      const row = make("label", "set", name), box = make("input");
      box.type = "checkbox";
      box.value = id;
      box.onchange = () => {
        const on = new Set(info.desktop.widgets);
        box.checked ? on.add(id) : on.delete(id);
        info.desktop.widgets = [...on];         // so two quick clicks both count
        saveDesktop({ widgets: [...on] });
      };
      row.append(box);
      return row;
    }));
  }
  for (const box of $("desktopchoices").querySelectorAll("input")) box.checked = now.widgets.includes(box.value);
  options($("desktopsize"), [["small", "Small"], ["normal", "Normal"], ["large", "Large"]], now.size, size => saveDesktop({ size }));
  $("desktoplogin").checked = now.login;
}
// Sends new colours or a new city along when desktop widgets are in use.
let lookTimer = 0;
function matchDesktop() {
  clearTimeout(lookTimer);
  lookTimer = setTimeout(() => {               // after the colours have finished gliding
    if (!info.can_desktop || !info.desktop?.widgets.length) return;
    const look = JSON.stringify([pageColors(), prefs.place]);
    if (look !== sentLook) { sentLook = look; saveDesktop({}); }
  }, 900);
}

/* ---------- the small extra widgets ---------- */
let shownComing = "";
function showComing(items = []) {
  const now = JSON.stringify(items);
  if (now === shownComing) return;
  shownComing = now;
  $("coming").replaceChildren(...items.map(([what, when]) => {
    const li = make("li", "", what);
    li.append(make("small", "", when));
    return li;
  }));
  if (!items.length) $("coming").append(make("li", "none", "Nothing planned"));
}

let shownDay = "";
function showCalendar() {
  const now = new Date();
  if (shownDay === now.toDateString()) return;
  shownDay = now.toDateString();
  showCountdowns();
  showWater();
  showHabits();
  const year = now.getFullYear(), month = now.getMonth();
  const before = (new Date(year, month, 1).getDay() + 6) % 7, days = new Date(year, month + 1, 0).getDate();
  $("month").textContent = now.toLocaleDateString([], { month: "long", year: "numeric" });
  const cells = ["M", "T", "W", "T", "F", "S", "S"].map(d => make("b", "", d));
  for (let i = 0; i < before; i++) cells.push(make("span"));
  for (let d = 1; d <= days; d++) {
    const cell = make("span", d === now.getDate() ? "today" : "", String(d));
    if (d === now.getDate()) cell.setAttribute("aria-current", "date");
    cells.push(cell);
  }
  $("days").replaceChildren(...cells);
}

const shown = id => !$("shelf").contains(document.querySelector(`[data-widget="${id}"]`));

// A row with a small button that takes it off the list.
function line(name, value, remove) {
  const li = make("li"), label = make("span", "", name);
  li.append(label, make("b", "", value));
  if (remove) {
    const b = make("button", "off", "×");
    b.type = "button";
    b.setAttribute("aria-label", "Remove " + name);
    b.onclick = remove;
    li.append(b);
  }
  return li;
}

/* Buttons that say something for you, so your permissions still apply. */
function sayFor(text) {
  if (running || mic || guiding || voiceMode) return;
  submit(text);
}
let apps = [];
function showApps() {
  $("launch").replaceChildren(...apps.map(name => {
    const box = make("div", "tile"), open = make("button", "", name), off = make("button", "off", "×");
    open.type = off.type = "button";
    open.setAttribute("aria-label", "Open " + name);
    open.onclick = () => sayFor("open " + name);
    off.setAttribute("aria-label", "Remove " + name);
    off.onclick = () => { apps = apps.filter(a => a !== name); store.set("apps", apps); showApps(); };
    box.append(open, off);
    return box;
  }));
}
function showStations() {
  const all = [["Lofi", "play lofi"], ["Bollywood", "play bollywood songs"], ["Punjabi", "play punjabi songs"],
    ["Jazz", "play jazz"], ["Classical", "play classical music"], ["News", "play news radio"]];
  $("stations").replaceChildren(...all.map(([name, words]) => {
    const b = make("button", "", name);
    b.type = "button";
    b.setAttribute("aria-label", `Play ${name} radio`);
    b.onclick = () => sayFor(words);
    return b;
  }));
}

/* Focus timer. Keeps the end time, so it stays right in the background or after a restart. */
let focus = { minutes: 25, left: 25 * 60, end: 0 }, focusTick = 0, chime = null;
function focusLeft() { return focus.end ? Math.max(0, Math.ceil((focus.end - Date.now()) / 1000)) : focus.left; }
function showFocus() {
  const left = focusLeft();
  if (focus.end && !left) {
    const late = Date.now() - focus.end > 60000;
    focus = { ...focus, end: 0, left: focus.minutes * 60 };
    store.set("focus", focus);
    put($("focusnote"), late ? "It finished while the app was closed" : "Time is up. Take a break.");
    if (!late) ring();
  }
  put($("focustime"), clockTime(focusLeft()));
  put($("focusgo"), focus.end ? "Pause" : focus.left < focus.minutes * 60 ? "Go on" : "Start");
  for (const b of $("focuslengths").children) b.setAttribute("aria-pressed", +b.value === focus.minutes);
  clearInterval(focusTick);
  if (focus.end) focusTick = setInterval(showFocus, 1000);
}
function setFocus(change, note = "") {
  focus = { ...focus, ...change };
  store.set("focus", focus);
  put($("focusnote"), note);
  showFocus();
}
function ring() {
  if (!chime) return;
  [660, 880, 990].forEach((pitch, i) => {
    const tone = chime.createOscillator(), volume = chime.createGain(), at = chime.currentTime + i * 0.35;
    tone.frequency.value = pitch;
    volume.gain.setValueAtTime(0.0001, at);
    volume.gain.exponentialRampToValueAtTime(0.25, at + 0.03);
    volume.gain.exponentialRampToValueAtTime(0.0001, at + 0.9);
    tone.connect(volume).connect(chime.destination);
    tone.start(at);
    tone.stop(at + 1);
  });
}

/* Internet speed and memory, from the same numbers as "This computer". */
const speeds = [];
const perSecond = n => n === null || n === undefined ? "–" : n < 1e6 ? `${Math.round(n / 1000)} KB/s` : `${(n / 1e6).toFixed(1)} MB/s`;
function showNetwork({ down, up, received }) {
  put($("netdown"), perSecond(down));
  put($("netup"), perSecond(up));
  put($("nettotal"), received ? `${(received / 1e9).toFixed(1)} GB received since the computer started` : "");
  if (down === null || down === undefined) return;
  speeds.push(down);
  if (speeds.length > 40) speeds.shift();
  const ctx = $("netgraph").getContext("2d"), top = Math.max(50000, ...speeds);
  ctx.clearRect(0, 0, 480, 96);
  ctx.strokeStyle = getComputedStyle($("netgraph")).color;
  ctx.lineWidth = 4;
  ctx.lineJoin = "round";
  ctx.beginPath();
  speeds.forEach((n, i) => ctx.lineTo(480 - (speeds.length - 1 - i) * 12.2 - 2, 92 - n / top * 86));
  ctx.stroke();
}
function showBusy(list) {
  if (!list) return;
  $("busy").replaceChildren(...list.map(([name, mb]) => line(name, mb < 1000 ? `${mb} MB` : `${(mb / 1000).toFixed(1)} GB`)));
}

/* World clock */
let zones = [];
const cityOf = zone => zone.split("/").pop().replaceAll("_", " ");
function showWorld() {
  if (!shown("world")) return;
  const here = new Date().toDateString();
  $("world").replaceChildren(...zones.map(zone => {
    const now = new Date(), day = new Date(now.toLocaleString("en-US", { timeZone: zone }));
    const time = now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: zone });
    const other = day.toDateString() === here ? "" : day > now ? ", tomorrow" : ", yesterday";
    return line(cityOf(zone) + other, time, () => { zones = zones.filter(z => z !== zone); store.set("zones", zones); showWorld(); });
  }));
}
function addZone(text) {
  const wanted = text.trim().toLowerCase().replaceAll(" ", "_");
  if (!wanted) return;
  const all = Intl.supportedValuesOf("timeZone"), named = z => z.toLowerCase().split("/").pop();
  // Whole countries on one clock, and names the list spells the old way.
  const also = { india: "Asia/Kolkata", delhi: "Asia/Kolkata", mumbai: "Asia/Kolkata", japan: "Asia/Tokyo", uk: "Europe/London",
    dubai: "Asia/Dubai", uae: "Asia/Dubai", california: "America/Los_Angeles", china: "Asia/Shanghai", beijing: "Asia/Shanghai" };
  const zone = also[wanted] || all.find(z => named(z) === wanted) || all.find(z => named(z).startsWith(wanted));
  put($("zonenote"), zone ? "" : `No time zone is listed for ${text.trim()}. Try a bigger city nearby.`);
  if (!zone) return;
  if (!zones.includes(zone)) zones.push(zone);
  store.set("zones", zones);
  $("newzone").value = "";
  showWorld();
}

/* Countdown to days that matter */
let counts = [];
function showCountdowns() {
  const now = new Date(), today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const rows = counts.map(c => [c, Math.round((Date.parse(c.day) - today) / 864e5)]).sort((a, b) => a[1] - b[1]);
  $("countdowns").replaceChildren(...rows.map(([c, days]) => line(c.name,
    days === 0 ? "Today" : days === 1 ? "Tomorrow" : days > 0 ? `${days} days` : days === -1 ? "Yesterday" : `${-days} days ago`,
    () => { counts = counts.filter(x => x !== c); store.set("countdowns", counts); showCountdowns(); })));
}

/* Glasses of water, starting again each day */
function showWater(set) {
  const today = new Date().toDateString(), saved = store.get("water", {});
  let done = saved.day === today ? saved.done : 0;
  if (set !== undefined) { done = set; store.set("water", { day: today, done }); }
  if (!$("glasses").children.length) {
    for (let i = 1; i <= 8; i++) {
      const b = make("button");
      b.type = "button";
      b.setAttribute("aria-label", `${i} ${i === 1 ? "glass" : "glasses"}`);
      b.onclick = () => showWater(b.getAttribute("aria-pressed") === "true" && !b.nextSibling?.matches('[aria-pressed="true"]') ? i - 1 : i);
      $("glasses").append(b);
    }
  }
  [...$("glasses").children].forEach((b, i) => b.setAttribute("aria-pressed", i < done));
  put($("waternote"), done >= 8 ? "8 of 8 glasses. Well done." : `${done} of 8 glasses`);
}

/* The coming days, from the same free weather service. */
function showForecast(daily) {
  $("forecastcity").hidden = !!prefs.place;
  if (!daily) { $("forecast").replaceChildren(); return; }
  $("forecast").replaceChildren(...daily.time.map((day, i) => line(
    i ? new Date(day + "T12:00").toLocaleDateString([], { weekday: "long" }) : "Today",
    `${Math.round(daily.temperature_2m_max[i])}° / ${Math.round(daily.temperature_2m_min[i])}°, ${skyName(daily.weather_code[i])}`)));
}

function startExtras() {
  apps = store.get("apps", ["Files", "Brave", "Calculator", "Settings"]);
  zones = store.get("zones", ["America/New_York", "Europe/London", "Asia/Tokyo"]);
  counts = store.get("countdowns", []);
  focus = { ...focus, ...store.get("focus", {}) };
  showApps();
  showStations();
  $("newapp").onkeydown = e => {
    if (e.key !== "Enter" || e.isComposing) return;
    const name = e.target.value.trim();
    if (name && !apps.some(a => a.toLowerCase() === name.toLowerCase())) { apps.push(name); store.set("apps", apps); showApps(); }
    e.target.value = "";
  };
  $("focusgo").onclick = () => {
    chime ||= new AudioContext();                // sound is only allowed after a click
    focus.end ? setFocus({ left: focusLeft(), end: 0 }) : setFocus({ end: Date.now() + focus.left * 1000 });
  };
  $("focusreset").onclick = () => setFocus({ end: 0, left: focus.minutes * 60 });
  for (const b of $("focuslengths").children) b.onclick = () => setFocus({ minutes: +b.value, left: +b.value * 60, end: 0 });
  showFocus();
  try { $("zones").append(...Intl.supportedValuesOf("timeZone").map(z => new Option(cityOf(z)))); } catch { /* typing still works */ }
  $("newzone").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) addZone(e.target.value); };
  $("newcount").onsubmit = e => {
    e.preventDefault();
    counts.push({ name: $("countname").value.trim(), day: $("countday").value });
    store.set("countdowns", counts);
    e.target.reset();
    showCountdowns();
  };
  $("forecastcity").onclick = () => openSettings("city");
  showCountdowns();
  showWater();
  startNewest();
}

/* ---------- volume, calculator, money, habits, stopwatch, game ---------- */
let soundSet = 0, soundTimer = 0, isMuted = false;
function showSound(now) {
  if (!now || Date.now() - soundSet < 1500) return;      // not while the slider is being moved
  drawSound(now);
}
function drawSound({ volume, muted }) {
  isMuted = muted;
  $("volume").value = volume;
  put($("volumenow"), muted ? "Muted" : volume + "%");
  $("muted").setAttribute("aria-pressed", muted);
}
async function changeSound(change) {
  soundSet = Date.now();
  try {
    const { sound } = await ask("/api/media", { what: "sound", ...change });
    if (sound) drawSound(change.volume === undefined ? sound : { ...sound, volume: +$("volume").value });
    else put($("volumenow"), "–");
  } catch { put($("volumenow"), "–"); }
}

// Works out a sum without running it as code. null when it isn't a finished sum.
function workOut(text) {
  const parts = text.replace(/[×x]/gi, "*").replace(/÷/g, "/").replace(/−/g, "-").replace(/,/g, "").match(/\d+\.?\d*|\.\d+|[-+*/^()%]|\S/g) || [];
  let at = 0;
  const fail = () => { throw new Error("not a sum"); };
  const eat = what => parts[at] === what && ++at;
  function one() {
    if (eat("(")) { const n = sum(); if (!eat(")")) fail(); return n; }
    const n = Number(parts[at++]);
    return Number.isNaN(n) ? fail() : n;
  }
  function percent() { let n = one(); while (eat("%")) n /= 100; return n; }
  function power() { const n = percent(); return eat("^") ? n ** signed() : n; }
  function signed() { return eat("-") ? -signed() : eat("+") ? signed() : power(); }
  function times() {
    let n = signed();
    for (;;) {
      if (eat("*")) n *= signed();
      else if (eat("/")) n /= signed();
      else if (parts[at] === "(") n *= signed();
      else return n;
    }
  }
  function sum() {
    let n = times();
    for (;;) {
      const sign = eat("+") ? 1 : eat("-") ? -1 : 0;
      if (!sign) return n;
      const from = at, m = times();
      // "200 + 10%" adds a tenth of 200, as on a pocket calculator.
      const share = parts[at - 1] === "%" && at - from === 2;
      n += sign * (share ? n * m : m);
    }
  }
  try {
    const n = sum();
    return at < parts.length || !Number.isFinite(n) ? null : Number(n.toPrecision(12));
  } catch { return null; }
}
const nice = n => n.toLocaleString([], { maximumFractionDigits: 10 });
function showSum() {
  const n = workOut($("sum").value);
  put($("answer"), n === null ? "" : "= " + nice(n));
}
function pressKey(key) {
  const box = $("sum");
  if (key === "C") box.value = "";
  else if (key === "⌫") box.value = box.value.slice(0, -1);
  else if (key === "=") { const n = workOut(box.value); if (n !== null) box.value = String(n); }
  else box.value += key;
  showSum();
}

/* Rates of the European Central Bank, from Frankfurter, which needs no key. Only asked for once a day. */
let rates = null, ratesTried = 0;
const today = () => { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(n => String(n).padStart(2, "0")).join("-"); };
async function getRates() {
  if (!shown("money") || Date.now() - ratesTried < 60000 || rates?.got === today()) return;
  ratesTried = Date.now();
  try {
    const now = await (await fetch("https://api.frankfurter.dev/v1/latest?base=EUR")).json();
    if (!now.rates?.USD) throw new Error("no rates");
    rates = { got: today(), date: now.date, of: { EUR: 1, ...now.rates } };
    store.set("rates", rates);
  } catch { /* the last ones still work */ }
  showMoney();
}
function showMoney() {
  if (!rates) { put($("moneyis"), ""); put($("moneynote"), ratesTried ? "Rates are unavailable right now" : "Getting today's rates"); return; }
  const names = new Intl.DisplayNames([], { type: "currency" });
  const pair = prefs.money || ["USD", "INR"];
  for (const [i, box] of [$("moneyfrom"), $("moneyto")].entries()) {
    if (box.children.length !== Object.keys(rates.of).length) {
      box.replaceChildren(...Object.keys(rates.of).sort().map(code => { const o = new Option(code, code); o.title = names.of(code); return o; }));
    }
    box.value = pair[i];
  }
  const n = workOut($("amount").value), [from, to] = pair;
  put($("moneyis"), n === null ? "" : (n / rates.of[from] * rates.of[to]).toLocaleString([], { style: "currency", currency: to }));
  put($("moneynote"), `${names.of(from)} to ${names.of(to)}, rate of ${new Date(rates.date + "T12:00").toLocaleDateString([], { day: "numeric", month: "short" })}`);
}

/* Habits: the days each was done, so a run of days can be counted */
let habits = [];
function daysInARow(done) {
  const day = new Date(), key = () => [day.getFullYear(), day.getMonth() + 1, day.getDate()].map(n => String(n).padStart(2, "0")).join("-");
  let run = 0;
  if (!done.includes(key())) day.setDate(day.getDate() - 1);        // today still counts as open
  while (done.includes(key())) { run++; day.setDate(day.getDate() - 1); }
  return run;
}
function showHabits() {
  $("habits").replaceChildren(...habits.map(h => {
    const run = daysInARow(h.done), li = line("", "", () => { habits = habits.filter(x => x !== h); store.set("habits", habits); showHabits(); });
    const label = make("label"), box = make("input");
    li.querySelector(".off").setAttribute("aria-label", "Remove " + h.name);
    box.type = "checkbox";
    box.checked = h.done.includes(today());
    box.onchange = () => {
      h.done = h.done.filter(d => d !== today());
      if (box.checked) h.done.push(today());
      h.done = h.done.slice(-400);
      store.set("habits", habits);
      showHabits();
    };
    label.append(box, h.name);
    li.firstChild.replaceWith(label);
    li.querySelector("b").replaceWith(make("small", "", run ? `${run} ${run === 1 ? "day" : "days"}` : ""));
    return li;
  }));
}

/* Stopwatch. Keeps the start time, so it goes on after a restart. */
let watch = { from: 0, before: 0, laps: [] }, watchTick = 0;
const watched = () => watch.before + (watch.from ? Date.now() - watch.from : 0);
function tenths(ms) {
  const t = Math.floor(ms / 100), h = Math.floor(t / 36000), m = Math.floor(t / 600) % 60, s = Math.floor(t / 10) % 60;
  return `${h ? h + ":" + String(m).padStart(2, "0") : m}:${String(s).padStart(2, "0")}.${t % 10}`;
}
function setWatch(change = {}) {
  watch = { ...watch, ...change };
  store.set("stopwatch", watch);
  put($("watchtime"), tenths(watched()));
  put($("watchgo"), watch.from ? "Pause" : watch.before ? "Go on" : "Start");
  $("watchlap").disabled = !watch.from;
  $("laps").replaceChildren(...watch.laps.map((ms, i) => line(`Lap ${i + 1}`, tenths(ms - (watch.laps[i - 1] || 0)))).reverse());
  clearInterval(watchTick);
  if (watch.from) watchTick = setInterval(() => { if (!document.hidden && shown("stopwatch")) put($("watchtime"), tenths(watched())); }, 100);
}

/* Tic-tac-toe. You are X. Now and then he plays without thinking, so you can win. */
const ROWS = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [0, 3, 6], [1, 4, 7], [2, 5, 8], [0, 4, 8], [2, 4, 6]];
let board = Array(9).fill(""), wins = { you: 0, him: 0 }, hisTurn = false;
const wonBy = b => ROWS.find(([x, y, z]) => b[x] && b[x] === b[y] && b[x] === b[z]);
const free = b => b.flatMap((v, i) => v ? [] : [i]);
function best(b, who) {                    // [how good for him, where]
  const row = wonBy(b);
  if (row) return [b[row[0]] === "O" ? 10 : -10, -1];
  let top = null;
  for (const i of free(b)) {
    b[i] = who;
    const score = best(b, who === "O" ? "X" : "O")[0] * 0.9;
    b[i] = "";
    if (!top || (who === "O" ? score > top[0] : score < top[0])) top = [score, i];
  }
  return top || [0, -1];
}
function showBoard() {
  const row = wonBy(board), over = row || !free(board).length, him = avatar().name;
  [...$("board").children].forEach((b, i) => {
    put(b, board[i]);
    b.className = (board[i] === "O" ? "his" : "") + (row?.includes(i) ? " won" : "");
    b.disabled = !!board[i] || !!over || hisTurn;
    b.setAttribute("aria-label", `Square ${i + 1}, ${board[i] ? (board[i] === "X" ? "yours" : him + "'s") : "free"}`);
  });
  const score = wins.you + wins.him ? ` You ${wins.you}, ${him} ${wins.him}.` : "";
  put($("gamenote"), (row ? (board[row[0]] === "X" ? "You won!" : `${him} won.`) : over ? "A draw." : hisTurn ? `${him} is thinking.` : "Your turn, you are X.") + score);
}
function played(i, who) {
  board[i] = who;
  const row = wonBy(board);
  if (row) { wins[who === "X" ? "you" : "him"]++; store.set("wins", wins); }
  hisTurn = who === "X" && !row && !!free(board).length;
  showBoard();
}
function playAt(i) {
  if (board[i] || hisTurn || wonBy(board)) return;
  played(i, "X");
  const game = board;
  if (hisTurn) setTimeout(() => {
    if (game !== board) return;             // a new game was started meanwhile
    const open = free(board);
    played(Math.random() < 0.25 ? open[Math.floor(Math.random() * open.length)] : best(board, "O")[1], "O");
  }, 450);
}

function startNewest() {
  $("volume").oninput = () => {
    soundSet = Date.now();
    put($("volumenow"), $("volume").value + "%");
    clearTimeout(soundTimer);
    soundTimer = setTimeout(() => changeSound({ volume: +$("volume").value, ...(isMuted ? { muted: false } : {}) }), 60);
  };
  $("muted").onclick = () => changeSound({ muted: !isMuted });

  const spoken = { "⌫": "Delete", "÷": "Divide", "×": "Times", "-": "Minus", "+": "Plus", "C": "Clear", "=": "Equals", "%": "Percent" };
  $("keys").append(..."C ( ) ÷ 7 8 9 × 4 5 6 - 1 2 3 + % 0 . = ⌫".split(" ").map(key => {
    const b = make("button", key === "=" ? "main" : "", key);
    b.type = "button";
    if (spoken[key]) b.setAttribute("aria-label", spoken[key]);
    b.onclick = () => pressKey(key);
    return b;
  }));
  $("keys").lastChild.style.gridColumn = "1 / -1";
  $("sum").oninput = showSum;
  $("sum").onkeydown = e => { if (e.key === "Enter" && !e.isComposing) pressKey("="); };

  rates = store.get("rates", null);
  $("amount").oninput = showMoney;
  const pick = () => { setPref("money", [$("moneyfrom").value, $("moneyto").value]); showMoney(); };
  $("moneyfrom").onchange = $("moneyto").onchange = pick;
  $("moneyswap").onclick = () => { const [a, b] = prefs.money || ["USD", "INR"]; setPref("money", [b, a]); showMoney(); };
  showMoney();
  setTimeout(getRates, 1500);
  setInterval(getRates, 600000);

  habits = store.get("habits", []);
  $("newhabit").onkeydown = e => {
    if (e.key !== "Enter" || e.isComposing) return;
    const name = e.target.value.trim();
    if (name && !habits.some(h => h.name.toLowerCase() === name.toLowerCase())) { habits.push({ name, done: [] }); store.set("habits", habits); showHabits(); }
    e.target.value = "";
  };
  showHabits();

  watch = { ...watch, ...store.get("stopwatch", {}) };
  $("watchgo").onclick = () => setWatch(watch.from ? { before: watched(), from: 0 } : { from: Date.now() });
  $("watchlap").onclick = () => setWatch({ laps: [...watch.laps, watched()].slice(-20) });
  $("watchreset").onclick = () => setWatch({ from: 0, before: 0, laps: [] });
  setWatch();

  wins = store.get("wins", wins);
  $("board").append(...board.map((_, i) => { const b = make("button"); b.type = "button"; b.onclick = () => playAt(i); return b; }));
  $("newgame").onclick = () => { board = Array(9).fill(""); hisTurn = false; showBoard(); };
  showBoard();
}

/* ---------- Hika on the desktop, drawn by hika.py ---------- */
async function saveHika(change) {
  let error = "";
  try {
    const done = await ask("/api/hika", change);
    if (done.hika) info.hika = done.hika;
    error = done.error || "";
  } catch { error = "Hika could not be reached."; }
  $("hikanote").textContent = error;
  showHika();
}
function showHika() {
  const now = info.hika;
  $("openhika").hidden = !info.can_hika;
  if (!now) return;
  $("hikashow").checked = now.show;
  $("hikawalks").checked = now.walks;
  options($("hikasize"), [["small", "Small"], ["normal", "Normal"], ["large", "Large"], ["huge", "Extra large"]], now.size, size => saveHika({ size }));
}
function startHika() {
  $("openhika").onclick = () => { $("hika").showModal(); showHika(); };
  $("closehika").onclick = () => closeDialog($("hika"));
  $("hika").oncancel = e => { if (e.target === $("hika")) { e.preventDefault(); closeDialog($("hika")); } };
  $("hikashow").onchange = () => saveHika({ show: $("hikashow").checked });
  $("hikawalks").onchange = () => saveHika({ walks: $("hikawalks").checked });
  $("hikahome").onclick = () => saveHika({ home: true });
}
// Hika thinks and listens along with the app.
let toldMood = "calm";
function tellMood(state) {
  const mood = ["working", "hearing"].includes(state) ? "thinking" : ["listening", "warming"].includes(state) ? "listening" : "calm";
  if (mood === toldMood || !info.can_hika || !info.hika?.show) return;
  toldMood = mood;
  post("/api/hika", { mood }).catch(() => {});
}
