// The backend of the demo: answers the web UI from an invented house (see make.py) and lets it live. Everything is only in this
// page; it survives a reload (another language), not the end of the demo.
(() => {
  const KEY = "hcDemo", APP = window.HCApp, now = () => Date.now() / 1000;
  // the app offers its functions only to a real backend; the demo needs just the colour of the bars and the way out
  window.HCApp = {version: () => "", server: () => "", pref: () => "", setPref: () => {}, checkUpdate: () => {},
    setBars: (a, b) => { try { APP && APP.setBars(a, b); } catch (e) {} }, saver: on => { try { APP && APP.saver(on); } catch (e) {} }};
  if (APP && APP.listen) Object.assign(window.HCApp, {voice: () => APP.voice(), listen: l => APP.listen(l), listenStop: () => APP.listenStop()});
  if (APP && APP.keepOn) window.HCApp.keepOn = on => APP.keepOn(on);
  try { if (!localStorage.getItem("hcSaver")) localStorage.setItem("hcSaver", JSON.stringify({on: true, every: 10, tiles: ["room:living", "light:lt_1", "gate:garage", "thing:t_washer", "thing:t_solar", "car:car"]})); } catch (e) {}
  delete window.HCApp.checkUpdate;
  let S, X, alarm = null;  // S: answers by path, X: texts
  const copy = x => JSON.parse(JSON.stringify(x));
  const save = () => { try { sessionStorage.setItem(KEY, JSON.stringify({S, alarm, lang: document.documentElement.lang})); } catch (e) {} };
  const shift = (x, T, d) => Array.isArray(x) ? x.map(y => shift(y, T, d)) : x && typeof x === "object" ?
    Object.fromEntries(Object.entries(x).map(([k, v]) => [k, shift(v, T, d)])) : typeof x === "number" && Math.abs(x - T) < 4e6 ? x + d : x;
  const O = () => S.overview, by = (l, id) => l.find(x => x.id === id);
  const minutes = t => +t.slice(0, 2) * 60 + +t.slice(3, 5), day = d => (d.getDay() + 6) % 7;

  // --- plans ---
  function starts(list, from, to) {  // the nearest beginnings and ends in the next day
    const out = [], n = new Date();
    for (let i = 0; i < 2; i++) for (const e of list || []) for (const t of [from(e), to(e)]) {
      const d = new Date(n); d.setDate(n.getDate() + i); d.setHours(0, minutes(t), 0, 0);
      if (e.enabled !== false && e.days.includes((day(n) + i) % 7) && d > n && d - n < 864e5) out.push(d / 1000);
    }
    return [...new Set(out)].sort();
  }
  function plan(r) {
    const n = new Date(), m = n.getHours() * 60 + n.getMinutes(), h = r._hold && (r._hold.forever || r._hold.until > now()) ? r._hold : null;
    const seg = (r.schedule || []).find(e => e.enabled !== false && e.days.includes(day(n)) && minutes(e.time) <= m && m < minutes(e.end));
    const next = starts(r.schedule, e => e.time, e => e.time)[0];
    r.plan = {has_plan: !!(r.schedule || []).length, remote: null, segment: seg ? {time: seg.time, end: seg.end, action: seg.action} : null,
      next: next ? new Date(next * 1000).toTimeString().slice(0, 5) : null, hold: h};
  }
  function lightPlan(t) {
    const at = x => x.time || "06:00", h = t._hold && (t._hold.forever || t._hold.until > now()) ? t._hold : null;
    t.edges = starts(t.schedule, e => at(e.from), e => at(e.to));
    t.plan = {has_plan: !!(t.schedule || []).length, hold: h};
  }
  const hold = (x, h) => { x._hold = h === "forever" ? {forever: true} : typeof h === "number" ? {until: now() + h * 60, minutes: h} : null; };

  // --- what goes on by itself, computed when the page asks ---
  let last = now();
  // heads of radiators in a room: they want heat until the room is warm, the ones that only help rest
  function valves(r) {
    const o = O(), s = o.sensors.find(x => x.name === r.sensor), t = s ? s.values.temperature : Math.min(r.target, 21) - 0.5;
    const on = r.heater.enabled && ((r.sources || []).find(x => x.k !== "ac") || {}).k === "valves";
    (r.control = r.control || {}).heater = {...r.control.heater, enabled: r.heater.enabled, valves: r.heater.valves.map(id => {
      const d = by(o.devices, id), wants = on && t < r.target;
      return {id, name: d ? d.name : id, online: true, wants, temp: Math.round((t + (wants ? 3.2 : 1.1)) * 10) / 10, target: on ? r.target : 7, position: null, battery: 86};
    })};
    r.control.heater.on = r.control.heater.valves.some(x => x.wants);
  }
  function live() {
    const o = O(), dt = Math.min(600, now() - last), sen = n => o.sensors.find(s => s.name === n);
    last = now();
    for (const r of o.rooms) {
      const a = by(o.acs, r.ac), s = sen(r.sensor), on = a ? a.state.power : r.heater && r.heater.enabled;
      if (a) {
        const goal = r.target + (a.state.mode === "cool" ? -2 : 1);
        Object.assign(a.state, {target: on ? goal : a.state.target, power_w: on ? 620 : 0});
        r.ac_state = copy(a);
      }
      if (!a) r.ac_state = null;
      if (r.heater && (r.heater.valves || []).length) valves(r);
      if (!s) { r.sensor_state = r.temp_from === "valves" ? {name: "", age: 0, values: {temperature: Math.min(r.target, 21)}} : null; plan(r); continue; }
      const v = s.values, to = on ? r.target : Math.min(r.target, 18.5);  // about 1 °C in 5 minutes
      v.temperature = Math.round((v.temperature + Math.sign(to - v.temperature) * Math.min(Math.abs(to - v.temperature), dt / 300)) * 100) / 100;
      r.sensor_state = copy(s);
      if (r.heater) { const h = (r.control = r.control || {}).heater || {}; r.control.heater = {...h, on: h.valves ? h.valves.some(x => x.wants) : on && v.temperature < r.target, enabled: on}; }
      plan(r);
    }
    // the boiler follows the heads of radiators, as its automation says; here without waiting
    const boiler = S.rules && S.rules.rules.find(r => r.id === "au_4"), relay = o.things.find(t => t.id === "t_furnace");
    if (boiler && boiler.enabled && relay) {
      const wants = o.rooms.some(r => r.heater && r.control && r.control.heater && (r.control.heater.valves || []).some(x => x.wants));
      if (boiler.active !== wants) Object.assign(boiler, {active: wants, at: now()});
      if (relay.device) relay.on = wants;
    }
    for (const t of o.light_tiles) lightPlan(t);
    for (const v of o.vacuums) {
      if (v.state === "cleaning") v.battery = Math.max(12, v._b - Math.floor((now() - v._at) / 45));
      if (v.state === "returning" && now() - v._at > 12) Object.assign(v, {state: "docked"});
    }
    for (const d of o.doors) if (d._end && now() > d._end) { const to = d.state === "opening" ? "open" : "closed"; Object.assign(d, {state: to, position: to === "open" ? 100 : 0, since: Math.round(now()), _end: 0}); if (to === "closed") log("doors/" + d.id, {value: "closed", who: d._who}); }
      else if (d._end) d.position = Math.round(100 * (d.state === "opening" ? 1 - (d._end - now()) / (d.time || 12) : (d._end - now()) / (d.time || 12)));
    for (const d of o.doors) if (sen(d.sensor)) sen(d.sensor).values.contact = d.state === "closed";
    for (const t of o.things) thing(t, dt);
    if (alarm && now() - alarm > 120) ring(false);
    if (o.alarm) guard(o.alarm);
    for (const c of o.cars) c.time = Math.max(c.time, now() - 900);
  }
  const near = (v, to, step) => Math.round((v + Math.sign(to - v) * Math.min(Math.abs(to - v), step)) * 10) / 10;
  function thing(t, dt) {
    if (t.kind === "camera" || t.kind === "doorbell") {
      const x = (now() * 46) % 2100 - 200;
      if (t.kind === "camera") t.motion = x > -60 && x < 1340; else Object.assign(t, {ring: !!t.rang && now() - t.rang < 30, ago: t.rang ? Math.round(now() - t.rang) : null});
      return;
    }
    thing2(t, dt);
  }
  function thing2(t, dt) {  // blinds move, water warms, a wash ends: faster than at home
    if (t.values) { const v = t.values; if (v.water != null) v.water = near(v.water, v.goal, dt / 60); return; }  // a tile described by a plugin
    const over = t.until && now() > t.until;
    if (["shade", "blind", "awning"].includes(t.kind)) {
      if (t._to == null) return;
      t.position = Math.round(near(t.position, t._to, dt * 8));
      if (t.position === t._to) { t.state = t.position ? "open" : "closed"; t._to = null; }
    } else if (t.kind === "floor") { t.temp = near(t.temp, t.on ? t.target : 21, dt / 60); t.heats = t.on && t.temp < t.target; }
    else if (t.kind === "sauna") t.temp = near(t.temp, t.on ? t.target : 21, dt / 2);
    else if (t.kind === "hottub") { t.temp = near(t.temp, t.on ? t.target : 20, dt / 120); t.heats = t.on && t.temp < t.target; }
    else if (["boiler", "heatpump", "pool"].includes(t.kind)) {
      t.temp = near(t.temp, t.on ? t.target : 20, dt / 90); t.heats = t.on && t.temp < t.target;
      if (t.kind === "heatpump") t.power = t.heats ? 1850 : t.on ? 60 : 0;
    } else if (t.kind === "charger" && t.state === "charging") t.energy = Math.round((12.4 + (now() - (t._at = t._at || now())) * 7.4 / 3600) * 10) / 10;
    else if (t.kind === "humidifier") t.humidity = near(t.humidity, t.on ? t.target : 41, dt / 30);
    else if (t.kind === "electricity") t.power = Math.round(420 + 180 * wave(now(), 30, 4));
    else if (t.kind === "fridge") t.temp = near(t.temp, t.target, dt / 60);
    else if (t.kind === "irrigation" && t.on && over) Object.assign(t, {on: false, until: null});
    else if (t.kind === "mower") {
      if (t.state === "mowing") t.battery = Math.max(20, t._b - Math.floor((now() - t._at) / 30));
      if (t.state === "returning" && now() - t._at > 12) t.state = "docked";
    } else if (t.kind === "oven") {
      if (t.state === "heating") { t.temp = near(t.temp, t.target, dt * 3); if (t.temp >= t.target) t.state = "running"; } else if (t.state === "off") t.temp = near(t.temp, 22, dt);
    } else if (t.kind === "coffee" && t.state === "heating" && now() - t._at > 15) t.state = "ready";
    else if (["washer", "dryer", "dishwasher"].includes(t.kind) && t.state === "running" && over) Object.assign(t, {state: "done", until: null});
    else if (t.kind === "solar") {
      t.power = Math.round(3240 + 380 * wave(now(), 40, 2)); t.load = Math.round(1340 + 300 * wave(now(), 25, 5)); t.grid = t.load - t.power;
    }
  }
  // --- cameras: a drawn yard with a gate, where somebody walks from time to time ---
  function scenery(t) {
    const s = now(), d = new Date(), h = d.getHours() + d.getMinutes() / 60, dark = h < 7 || h > 17.5, bell = t.kind === "doorbell", two = n => String(n).padStart(2, "0");
    const sky = dark ? "#16213d" : "#a9cdea", wall = dark ? "#3a3f52" : "#d8cdbd", grass = dark ? "#1d3327" : "#7fa868", road = dark ? "#2b2f3b" : "#a5a5a3";
    const g = O().doors.find(x => x.id === (t.gate || "gate")), open = g ? (g.position || 0) / 100 : 0, x = ((s * 46) % 2100) - 200, blink = t.ring ? 1 : 0;
    const man = (px, py, k, c) => `<g transform="translate(${px} ${py}) scale(${k})"><circle cy="-118" r="21" fill="#e3b792"/><path d="M-27 -92h54l8 92h-70z" fill="${c}"/><path d="M-22 0v72M22 0v72" stroke="#26303f" stroke-width="22" stroke-linecap="round"/></g>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="1280" height="720"><path d="M0 0h1280v720H0z" fill="${sky}"/><circle cx="1090" cy="120" r="46" fill="${dark ? "#e8ecf7" : "#fff3c4"}"/>` +
      `<path d="M0 330q200-90 420-30t460-40 400 50v410H0z" fill="${dark ? "#14281f" : "#5f8a55"}"/><path d="M0 470h1280v250H0z" fill="${grass}"/><path d="M470 470h340l240 250H230z" fill="${road}"/>` +
      `<path d="M0 300h450v180H0zM830 300h450v180H830z" fill="${wall}"/><path d="M430 270h34v215h-34zM816 270h34v215h-34z" fill="${dark ? "#555b70" : "#b9ab96"}"/>` +
      `<g transform="translate(${-330 * open} 0)">${Array.from({length: 9}, (_, i) => `<path d="M${476 + i * 41} 300v176" stroke="${dark ? "#8e96ad" : "#4a4f58"}" stroke-width="12"/>`).join("")}<path d="M466 318h350M466 458h350" stroke="${dark ? "#8e96ad" : "#4a4f58"}" stroke-width="12"/></g>` +
      (bell ? blink || t.rang && s - t.rang < 60 ? man(640, 560, 2.3, "#3d6fb6") : "" : x > -60 && x < 1340 ? man(x, 560 + 8 * Math.sin(s * 6), 1.1, "#a8483c") : "") +
      `<text x="12" y="30" font-family="monospace" font-size="20" fill="#fff" stroke="#000" stroke-width="4" paint-order="stroke">${d.toLocaleDateString(document.documentElement.lang)} ${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}</text></svg>`;
  }
  const TRACKS = ["Morning Coffee", "Evening Walk", "Rainy Window"];
  function thingDo(t, a, v) {
    if (t.values) { const x = O().tile_kinds[t.kind].actions[a].value; if (x) t.values[x] = v; else if (a === "feed") t.values.fed = Math.round(now()); return; }
    if (["shade", "blind", "awning"].includes(t.kind)) {
      if (a === "tilt") t.tilt = v;
      else if (a === "stop") Object.assign(t, {state: "stopped", _to: null});
      else { const to = a === "open" ? 100 : a === "close" ? 0 : v; if (to !== t.position) Object.assign(t, {_to: to, state: to > t.position ? "opening" : "closing"}); }
    } else if (t.kind === "speaker") {
      const name = l => ((l || []).find(x => (x.id || x.value) === v) || {}).name;
      if (a === "volume") t.volume = v;
      else if (a === "mute") t.muted = !!v;
      else if (a === "source") t.source = v;
      else if (a === "on" || a === "off") t.state = a === "on" ? "stopped" : "off";
      else Object.assign(t, {state: a === "pause" ? "paused" : "playing"}, a === "station" ? {title: name(O().stations), artist: null} : a === "favorite" ? {title: name(t.favorites), artist: null}
        : a === "next" || a === "previous" ? {title: TRACKS[(TRACKS.indexOf(t.title) + (a === "next" ? 1 : TRACKS.length - 1)) % TRACKS.length], artist: "Demo Band"} : {});
    } else if (a === "target") t.target = v;
    else if (a === "speed") t.speed = v;
    else if (a === "bubbles") t.bubbles = !!v;
    else if ("on" in t && ["on", "off"].includes(a)) { t.on = a === "on"; if (!t.on) t.bubbles = false; }
    else if (t.kind === "irrigation") Object.assign(t, a === "start" ? {on: true, until: now() + v * 60} : {on: false, until: null});
    else if (t.kind === "mower") Object.assign(t, {state: {start: "mowing", pause: "paused", dock: "returning"}[a], _at: now(), _b: t.battery});
    else if (t.kind === "charger") t.state = a === "start" ? "charging" : "off";
    else if (["washer", "dryer", "dishwasher"].includes(t.kind)) { if (a === "pause") Object.assign(t, {state: "paused", _left: t.until - now()}); else Object.assign(t, {state: "running", until: now() + (t._left || 3600)}, v ? {program: v} : {}); }
    else if (t.kind === "oven") Object.assign(t, a === "start" ? {state: "heating", target: v} : {state: "off"});
    else if (t.kind === "coffee") Object.assign(t, {state: a === "on" ? "heating" : "off", _at: now()});
    else t.state = "off";
  }
  function power(t) {  // the last 24 hours: panels by the sun, a house by its people
    const out = [], end = Math.floor(now() / 600) * 600;
    for (let ts = end - 86400; ts <= end; ts += 600) {
      const d = new Date(ts * 1000), h = d.getHours() + d.getMinutes() / 60;
      const sun = Math.max(0, Math.sin((h - 7) / 11 * Math.PI)) * (h > 7 && h < 18), people = (h > 6 && h < 9) + 1.6 * (h > 17 && h < 22);
      out.push({ts, v: Math.round(t.kind === "solar" ? 3600 * sun * (1 + .12 * wave(ts, 5000, 3)) : 240 + 700 * people * (1 + .4 * wave(ts, 4000, 6)))});
    }
    return t.values ? {water: out.map(x => ({ts: x.ts, v: Math.round(250 + 6 * wave(x.ts, 9000, 2)) / 10}))} : {power: out};
  }
  const log = (path, e) => (S[path + "/log"] = S[path + "/log"] || {events: []}).events.unshift({ts: Math.round(now()), ...e});
  function noted(what, who, name) { O().alarm.log.unshift({at: now(), what, who: who || null, name: name || null}); }
  function guard(a) {  // the times are shorter than at home; any code will do
    if (a.exit && now() > a.exit) a.exit = null;
    if (a.entry && now() > a.entry) { a.alarm = {at: now(), sensor: a._by}; a.entry = null; noted("alarm", null, a._by); for (const id of S.alarm.settings.lights) light(by(O().lights, id), {on: true, brightness: 100}); lights(); }
  }
  function ring(on) {
    const a = O().alarm;
    if (on && a && a.mode !== "off" && !a.exit && !a.alarm) {  // somebody comes in
      if (!a.entry) { a.entry = now() + 15; a._by = Object.keys(S.alarm.settings.sensors)[0]; noted("entry", null, a._by); }
      return;
    }
    const t = O().sensor_tiles.find(x => x.kind === "smoke"), s = t.sensors[0], k = O().sensors.find(x => x.name === s.name);
    if (!!alarm === on) return;
    alarm = on ? now() : null;
    s.alarm = on ? ["smoke"] : []; s.since = Math.round(now()); t.alarm = s.alarm; k.values.smoke = on;
    log("sensor-tiles/" + t.id, {sensor: s.name, what: "smoke", on});
  }

  // --- charts ---
  const wave = (ts, slow, seed) => Math.sin(ts / slow + seed) * .6 + Math.sin(ts / slow * 2.7 + seed * 3) * .4;
  function range(q) { const end = Math.min(now(), +q.get("end") || now()), hours = +q.get("hours") || 24; return [Math.round(end - hours * 3600), Math.round(end), hours]; }
  function roomHistory(id, q) {
    const r = by(O().rooms, id), [start, end, hours] = range(q); if (!r.sensor_state) return {start, end, first: start, bucket: 60, points: [], runs: [], on_seconds: {}};
    const step = Math.max(60, hours * 3600 / 480), points = [], runs = [], heats = r.ac || r.heater;
    for (let ts = start; ts <= end; ts += step) {
      const on = heats && wave(ts, 5200, id.length) > -.2, t = r.sensor_state.values.temperature;
      points.push({ts: Math.round(ts), temp: Math.round((t + wave(ts, 9000, id.length) * .8 * Math.min(1, (end - ts) / 5400)) * 100) / 100, hum: Math.round(r.sensor_state.values.humidity + wave(ts, 15000, 2) * 4),
        target: heats ? r.target : null, ac_target: r.ac && on ? r.target + 1 : null, power: !!on, mode: on ? "heat" : null, idle: heats && !on});
      const l = runs[runs.length - 1];
      if (on) l && l.end >= ts - step * 1.5 ? l.end = Math.round(ts) : runs.push({start: Math.round(ts), end: Math.round(ts), mode: "heat"});
    }
    return {start, end, first: start - 864e3, bucket: step, points, runs, on_seconds: {heat: runs.reduce((s, x) => s + x.end - x.start, 0)}};
  }
  const outside = ts => { const d = new Date(ts * 1000); return Math.round((3 + 3.4 * Math.sin((d.getHours() + d.getMinutes() / 60 - 9) / 24 * 6.283) + wave(ts, 90000, 1) * 2.5) * 10) / 10; };
  function outdoorHistory(q) {
    const [start, end, hours] = range(q), step = Math.max(300, hours * 12), points = [];
    for (let ts = start; ts <= end; ts += step) points.push({ts: Math.round(ts), temp: outside(ts)});
    return {start, end, series: [{key: "weather", points}, {key: "ac:ac-living", points: points.map(p => ({ts: p.ts, temp: p.temp + .6}))}]};
  }
  function forecast(q) {
    const hourly = [], t0 = Math.floor(now() / 3600) * 3600;
    for (let i = 0; i < 24 * 10; i++) {
      const ts = t0 + i * 3600, h = new Date(ts * 1000).getHours(), w = wave(ts, 70000, 4), code = w > .45 ? 61 : w > .15 ? 3 : w > -.3 ? 2 : 0;
      hourly.push({ts, temp: outside(ts), code, day: +(h > 7 && h < 17), rain: code === 61 ? .6 : 0, pp: Math.max(0, Math.round((w + .4) * 60)), hum: Math.round(76 + w * 14), h: 1});
    }
    return {...S["weather/forecast"], location: true, source: q.get("source") || "ecmwf", hourly, error: null, age: 60};
  }
  function air(id) {
    const t = by(O().sensor_tiles, id), out = {};
    for (const s of t.sensors) {
      out[s.name] = {};
      for (const [k, v] of Object.entries(s.values)) {
        const l = out[s.name][k] = [];
        for (let i = 143; i >= 0; i--) { const ts = Math.round(now() - i * 600); l.push({ts, v: Math.round(v * (1 + wave(ts, 11000, k.length + id.length) * .32 * Math.min(1, i / 9)) * 10) / 10}); }
      }
    }
    return {air: out};
  }

  // --- commands ---
  function joined(t) {  // a tile with lights from its lights, as PluginDevices.light_tile()
    t.lights = t.lights.map(l => by(O().lights, l.id));
    const lit = t.lights.filter(l => l.on), of = lit.length ? lit : t.lights, avg = k => { const v = of.filter(l => l.can[k] && l[k] != null).map(l => l[k]); return v.length ? Math.round(v.reduce((a, b) => a + b) / v.length) : null; };
    Object.assign(t, {on: !!lit.length, brightness: avg("brightness"), temp: avg("temp")});
    lightPlan(t);
    return t;
  }
  function light(l, c) { if ("on" in c) l.on = c.on; if (c.brightness) { l.brightness = c.brightness; l.on = true; } if (c.temp) l.temp = c.temp; }
  const lights = t => { for (const x of O().light_tiles) joined(x); return t; };
  const AC = ["power", "mode", "fan", "swing", "preset"];
  const FIXED = {rooms: "rooms", "light-tiles": "light_tiles", vacuums: "vacuums"};
  const MODE = {heat: {power: true, mode: "heat", heater: false}, cool: {power: true, mode: "cool", heater: false}, heater: {heater: true, power: false}, off: {power: false, heater: false}};
  const who = "demo", fresh = () => "n" + Date.now();
  // --- what an administrator builds ---
  function relays() {  // relays of gates are not offered as switches any more
    const used = new Set(O().doors.flatMap(d => Object.values(d.relays || {})));
    for (const d of O().devices) if (d.kind === "plug") { if (used.has(d.id)) d.gate = true; else delete d.gate; }
  }
  const gate = b => ({relays: {open: b.open, close: b.close, stop: b.stop}, sensor: b.sensor, time: b.time, stop: !!b.stop});
  function gateError(b, id) {
    const r = [b.open, b.close, b.stop].filter(Boolean);
    return !b.open || !b.close || new Set(r).size < r.length || O().doors.some(d => d.id !== id && Object.values(d.relays || {}).some(x => r.includes(x)));
  }
  function thingSaved(t, b) {  // a gate that has got its relays is from now on a tile of its own
    const d = b.device && by(O().doors, b.device);
    if (!d) { Object.assign(t, {name: b.name, icon: b.icon, show: b.show}, "gate" in b ? {gate: b.gate} : {}, "button" in b ? {button: b.button} : {}); return {ok: true, key: "thing:" + t.id}; }
    const old = "thing:" + t.id, key = d.kind + ":" + d.id, ui = O().ui;
    Object.assign(d, {name: b.name, icon: b.icon, show: b.show, tile: true});
    O().things = O().things.filter(x => x.id !== t.id);
    ui.tile_order = ui.tile_order.map(k => k === old ? key : k);
    if (ui.tile_area[old]) { ui.tile_area[key] = ui.tile_area[old]; delete ui.tile_area[old]; }
    return {ok: true, key};
  }
  const lightTile = (t, b) => joined(Object.assign(t, {name: b.name, icon: b.icon, show: b.show, lights: b.lights.map(id => ({id}))}, "remotes" in b ? {remotes: b.remotes} : {}, "motion" in b ? {motion: b.motion} : {}));
  function sensorTile(t, b) {
    const seen = O().sensor_tiles.flatMap(x => x.sensors);
    Object.assign(t, {name: b.name, icon: b.icon, show: b.show, sensors: b.sensors.map(n => {
      const s = O().sensors.find(x => x.name === n), old = seen.find(x => x.name === n);
      return old ? copy(old) : {...copy(O().sensor_tiles[0].sensors[0]), name: n, values: copy(s ? s.values : {}), open: !!s && s.values.contact === false, battery: s ? s.values.battery : null, since: null, alarm: []};
    })});
    return Object.assign(t, {open: t.sensors.filter(s => s.open).length});
  }
  function room(r, b) {
    for (const k of ["name", "icon", "show", "ac", "sensor", "regulation", "away_temp", "warm_off", "temp_from", "sources"]) if (k in b) r[k] = b[k];
    r.heater = b.heater && (b.heater.device || (b.heater.valves || []).length) ? {...b.heater} : null;
    if (r.heater && !r.sensor && !r.temp_from && (r.heater.valves || []).length) r.temp_from = "valves";
    r.control = {};
    live();
    return r;
  }
  function dropDevice(id) {
    for (const l of ["doors", "devices", "tvs", "vacuums", "cars", "lights"]) drop(l, id);
    for (const t of O().light_tiles) t.lights = t.lights.filter(l => l.id !== id);
    for (const t of O().things) if (t.device === id) Object.assign(t, {device: null, online: null});
    S.plugins.devices = S.plugins.devices.filter(d => d.id !== id);
    relays();
    return S.plugins;
  }
  const user = name => S.users.find(u => u.username === name), allow = f => { for (const k in S) if (/^doors\/.*\/allowed$/.test(k)) S[k].users = f(S[k].users); };
  const drop = (list, id) => { O()[list] = O()[list].filter(x => x.id !== id); return {ok: true}; };
  const call = (method, path, body) => { const f = DO.find(([m, re]) => m === method && re.test(path)); return f && f[2](body, ...path.match(f[1]).slice(1)); };
  function step({k, set}) {  // what a button does
    const [kind, i] = k.split(/:(.*)/s), t = kind === "thing" && by(O().things, i), l = kind === "light" && by(O().lights, i);
    if (l) { if (set.by) { if (l.on) light(l, {[set.by[0]]: Math.max(1, (l[set.by[0]] || 50) + set.by[1])}); } else light(l, set); lights(); }
    else if (kind === "tv") { if ("on" in set) by(O().tvs, i).on = set.on; }
    else if (kind === "scene") call("POST", `scenes/${i}/run`, {});
    else if (kind === "gate" || kind === "lock") call("POST", `doors/${i}/control`, set);
    else if (kind === "vacuum") call("POST", `vacuums/${i}/control`, set);
    else if (kind === "ring") call("POST", `things/${i}/ring`, {});
    else if (kind === "room") { const r = by(O().rooms, i); call("POST", `rooms/${i}/control`, set.by ? {target: r.target + set.by[1]} : {...MODE[set.mode], ...(set.target == null ? {} : {target: set.target})}); }
    else if (t && t.device) { if (set.by) t[set.by[0]] = (t[set.by[0]] || 0) + set.by[1]; else for (const [a, v] of set.do) thingDo(t, a, v); }
  }
  // [method, path, answer(body, id)]
  const DO = [
    ["PUT", /^ui$/, b => { if (b.lang) S.overview.ui.lang = b.lang; return Object.assign(O().ui, b); }],
    ["POST", /^rooms\/([^/]+)\/control$/, (b, id) => {
      const r = by(O().rooms, id), a = by(O().acs, r.ac);
      if (a) for (const k of AC) if (b[k] != null) a.state[k] = b[k];
      if (a && b.mode && b.power == null) a.state.power = true;
      if (a && a.state.power && a.state.mode === "off") a.state.mode = "heat";
      if (b.target != null) r.target = b.target;
      const h = b.heater ?? (a ? null : b.power);
      if (r.heater && h != null) r.heater.enabled = h;
      live();
      return {ok: true, room: r};
    }],
    ["POST", /^acs\/([^/]+)\/control$/, (b, id) => { const a = by(O().acs, id); for (const k of [...AC, "target"]) if (b[k] != null) a.state[k] = b[k]; return {ok: true}; }],
    ["POST", /^rooms\/([^/]+)\/hold$/, (b, id) => { const r = by(O().rooms, id); hold(r, b.hold); plan(r); return {ok: true, room: r}; }],
    ["PUT", /^rooms\/([^/]+)\/schedule$/, (b, id) => { const r = by(O().rooms, id); r.schedule = b; plan(r); return r; }],
    ["POST", /^light-tiles\/([^/]+)\/control$/, (b, id) => {
      const t = by(O().light_tiles, id), lit = t.lights.filter(l => l.on);
      for (const l of t.lights) if ("on" in b || !lit.length || l.on) light(by(O().lights, l.id), b);
      return lights(t);
    }],
    ["POST", /^lights\/([^/]+)\/control$/, (b, id) => { const l = by(O().lights, id); light(l, b); return lights(l); }],
    ["POST", /^light-tiles\/([^/]+)\/hold$/, (b, id) => { const t = by(O().light_tiles, id); hold(t, b.hold); return joined(t); }],
    ["PUT", /^(light-tiles|vacuums)\/([^/]+)\/schedule$/, (b, kind, id) => { const x = by(O()[FIXED[kind]], id); x.schedule = b.schedule; if (kind !== "vacuums") lightPlan(x); return x; }],
    ["POST", /^vacuums\/([^/]+)\/control$/, (b, id) => {
      const v = by(O().vacuums, id);
      if (b.action) Object.assign(v, {state: {start: "cleaning", pause: "paused", dock: "returning"}[b.action], _at: now(), _b: v.battery}); else Object.assign(v, b);
      return v;
    }],
    ["POST", /^tvs\/([^/]+)\/control$/, (b, id) => { const t = by(O().tvs, id); if (b.key === "power") t.on = !t.on; return {ok: true}; }],
    ["POST", /^things\/([^/]+)\/control$/, (b, id) => { const t = by(O().things, id); thingDo(t, b.action, b.value); return t; }],
    ["GET", /^things\/([^/]+)\/ring$/, () => ({path: "/api/ring/demo", url: "http://192.168.1.20:8000/api/ring/demo"})],
    ["POST", /^things\/([^/]+)\/ring$/, (b, id) => { const t = by(O().things, id); t.rang = now(); live(); return t; }],
    ["GET", /^things\/([^/]+)\/log$/, (b, id) => power(by(O().things, id))],
    ["POST", /^scenes\/([^/]+)\/run$/, (b, id) => {
      for (const {k, set} of by(O().scenes, id).steps) {
        const [kind, i] = k.split(":");
        if (kind === "light") { light(by(O().lights, i), set); lights(); }
        else if (kind === "tv") by(O().tvs, i).on = set.on;
        else if (kind === "alarm") { if (O().alarm && O().alarm.mode === "off") DO.find(([m, re]) => m === "POST" && re.test("alarm/arm"))[2]({mode: set.mode, force: true}); }
        else if (kind === "thing") for (const [a, v] of set.do) { const t = by(O().things, i); if (t.device) thingDo(t, a, v); }
        else DO.find(([m, re]) => m === "POST" && re.test(`rooms/${i}/control`))[2]({...MODE[set.mode], ...(set.target == null ? {} : {target: set.target})}, i);
      }
      return {failed: []};
    }],
    ["PUT", /^scenes\/([^/]+)\/schedule$/, (b, id) => { by(O().scenes, id).schedule = b.schedule; return {ok: true}; }],
    ["PUT", /^rules\/([^/]+)$/, (b, id) => { Object.assign(by(S.rules.rules, id), b, "when" in b ? {active: false, at: null} : {}); return {ok: true}; }],
    ["POST", /^rules$/, b => { S.rules.rules.push({id: "n" + Date.now(), active: false, at: null, error: null, waits: false, ...b}); return {ok: true}; }],
    ["DELETE", /^rules\/([^/]+)$/, (b, id) => { S.rules.rules = S.rules.rules.filter(r => r.id !== id); return {ok: true}; }],
    ["POST", /^rules\/([^/]+)\/try$/, (b, id) => {
      for (const {k, set} of by(S.rules.rules, id)[b.part]) {
        const [kind, i] = k.split(":"), t = kind === "thing" && by(O().things, i);
        if (kind === "light") { light(by(O().lights, i), set); lights(); } else if (t && t.device) for (const [a, v] of set.do) thingDo(t, a, v);
      }
      return {failed: []};
    }],
    ["PUT", /^buttons\/([^/]+)$/, (b, id) => {
      const r = by(S.buttons.remotes, id); r.whole = b.whole || null;
      for (const t of O().light_tiles) t.remotes = [...t.remotes.filter(x => x !== id), ...(b.whole === "light:" + t.id ? [id] : [])];
      return S.buttons;
    }],
    ["POST", /^buttons\/([^/]+)$/, (b, id) => {
      const same = x => x.remote === id && x.key === b.key && x.gesture === b.gesture;
      S.buttons.buttons = S.buttons.buttons.filter(x => !same(x));
      if (b.do.length) S.buttons.buttons.push({id: fresh(), remote: id, key: b.key, gesture: b.gesture, do: b.do, back: b.back || []});
      return S.buttons;
    }],
    ["POST", /^buttons\/([^/]+)\/try$/, (b, id) => {
      const x = S.buttons.buttons.find(y => y.remote === id && y.key === b.key && y.gesture === b.gesture);
      if (!x) return null;
      x._odd = !x._odd;
      by(S.buttons.remotes, id).last = {key: b.key, gesture: b.gesture, ago: 0};
      for (const s of x._odd || !x.back.length ? x.do : x.back) step(s);
      return {failed: []};
    }],
    ["POST", /^scenes$/, b => { O().scenes.push({id: "n" + Date.now(), schedule: [], ...b}); return {ok: true}; }],
    ["PUT", /^scenes\/([^/]+)$/, (b, id) => { Object.assign(by(O().scenes, id), b); return {ok: true}; }],
    ["DELETE", /^scenes\/([^/]+)$/, (b, id) => { O().scenes = O().scenes.filter(s => s.id !== id); return {ok: true}; }],
    ["PUT", /^alarm$/, b => { S.alarm.settings = b; O().alarm = {mode: "off", out: [], code: true, codes: true, log: [], ...O().alarm, sensors: Object.keys(b.sensors).length}; return {ok: true}; }],
    ["DELETE", /^alarm$/, () => { S.alarm.settings = null; O().alarm = null; return {ok: true}; }],
    ["PUT", /^alarm\/code$/, () => { Object.assign(O().alarm, {code: true, codes: true}); return {alarm: O().alarm}; }],
    ["POST", /^alarm\/disarm$/, b => {
      const a = O().alarm;
      if (!/^\d{4,8}$/.test(b.code)) { noted("wrong", who); return null; }
      Object.assign(a, {mode: "off", since: now(), by: who, exit: null, entry: null, alarm: null, out: []});
      noted("off", who);
      return {alarm: a};
    }],
    ["POST", /^alarm\/arm$/, b => {
      const a = O().alarm, open = Object.entries(S.alarm.settings.sensors).filter(([n, x]) => (b.mode === "away" || x.home) && (O().sensors.find(s => s.name === n) || {values: {}}).values.contact === false).map(([name]) => ({name, why: "open"}));
      if (open.length && !b.force) return {problems: open};
      Object.assign(a, {mode: b.mode, since: now(), by: who, exit: b.mode === "away" ? now() + 10 : null, out: open.map(x => x.name)});
      noted(b.mode, who);
      return {alarm: a};
    }],
    ["PUT", /^stations$/, b => { S.stations = b.map((x, i) => ({...x, id: x.id || "n" + Date.now() + i})); O().stations = S.stations.map(({id, name}) => ({id, name})); return copy(S.stations); }],
    ["POST", /^things$/, b => { const t = {online: null, can: [], ...b, id: fresh(), device: null}; O().things.push(t); return thingSaved(t, b); }],
    ["PUT", /^things\/([^/]+)$/, (b, id) => thingSaved(by(O().things, id), b)],
    ["PUT", /^things\/([^/]+)\/schedule$/, (b, id) => Object.assign(by(O().things, id), {schedule: b.schedule.map(e => ({...e, id: e.id || fresh()})), skip: b.skip})],
    ["DELETE", /^things\/([^/]+)$/, (b, id) => { O().things = O().things.filter(t => t.id !== id); return {ok: true}; }],
    ["POST", /^doors\/([^/]+)\/control$/, (b, id) => {
      const d = by(O().doors, id), a = b.action, p = b.proof || {};
      if (["open", "unlock"].includes(a) && d.verify.length && b.proof && !(p.bio || /^\d{4,8}$/.test(p.pin || "") || /^\d{4,9}$/.test(p.pattern || ""))) return null;
      if (d.kind === "lock") { d.locked = a === "lock"; d.since = Math.round(now()); log("doors/" + id, {value: d.locked ? "locked" : "unlocked", who}); }
      else if (a === "stop") Object.assign(d, {state: "stopped", _end: 0});
      else { const part = (d.position || 0) / 100; if (a === "open" && d.state === "closed") log("doors/" + id, {value: "open", who}); Object.assign(d, {state: a === "open" ? "opening" : "closing", _end: now() + (d.time || 12) * (a === "open" ? 1 - part : part), _who: who}); }
      return d;
    }],
    ["POST", /^doors\/([^/]+)\/challenge$/, () => ({challenge: "ZGVtb2RlbW9kZW1vZGVtb2RlbW9kZW1vZGVtb2RlbW8"})],
    ["PUT", /^confirm$/, b => { S.confirm[b.way] = b.code !== null; return S.confirm; }],
    ["POST", /^confirm\/keys$/, b => { S.confirm.keys.push({id: b.id, name: b.name, kind: b.kind, rp: location.hostname, panel: null, at: now()}); return S.confirm; }],
    ["DELETE", /^confirm\/keys\/([^/]+)$/, (b, id) => { S.confirm.keys = S.confirm.keys.filter(k => k.id !== id); return S.confirm; }],
    ["PUT", /^doors\/([^/]+)$/, (b, id) => { const d = by(O().doors, id); for (const u of S[`doors/${id}/allowed`].users) u.allowed = b.allowed.includes(u.name); return Object.assign(d, {name: b.name, icon: b.icon, show: b.show, tile: b.tile, verify: b.verify || d.verify}); }],
    ["PUT", /^gates\/([^/]+)$/, (b, id) => { if (gateError(b, id)) return null; Object.assign(by(O().doors, id), gate(b)); relays(); return {ok: true, id}; }],
    ["POST", /^gates$/, b => {
      if (gateError(b)) return null;
      const id = fresh();
      O().doors.push({...copy(O().doors.find(d => d.relays)), ...gate(b), id, name: b.name, icon: "", show: "text", tile: false, verify: [], garage: b.garage, state: "closed", position: 0, since: Math.round(now()), _end: 0});
      O().devices.push({id, kind: "gate", name: b.name, plugin: "", light: null, uid: null, buttons: null});
      S.plugins.devices.push({id, kind: "gate", name: b.name, plugin: "", info: {}, auto: null, config: {}});
      S[`doors/${id}/log`] = {events: []};
      S[`doors/${id}/allowed`] = {users: copy(S["doors/gate/allowed"].users).map(u => ({...u, allowed: false}))};
      relays();
      return {ok: true, id};
    }],
    ["POST", /^cars\/([^/]+)\/control$/, (b, id) => Object.assign(by(O().cars, id), {vent: b.vent})],
    ["DELETE", /^gates\/([^/]+)$/, (b, id) => { dropDevice(id); return {ok: true}; }],
    ["POST", /^devices\/test$/, () => ({ok: true, on: true, auto_off: true, text: "OK"})],
    ["POST", /^devices$/, b => {
      if (!b.id) return null;
      for (const l of [O().devices, S.plugins.devices, O().tvs, O().vacuums, O().cars]) { const d = by(l, b.id); if (d) Object.assign(d, {name: b.name}, "show" in b ? {icon: b.icon, show: b.show} : {}); }
      return {ok: true, id: b.id};
    }],
    ["DELETE", /^devices\/([^/]+)$/, (b, id) => dropDevice(id)],
    ["POST", /^light-tiles$/, b => { const t = {...copy(O().light_tiles[0]), id: fresh(), schedule: [], remotes: [], motion: null, _hold: null}; O().light_tiles.push(t); return lightTile(t, b); }],
    ["PUT", /^light-tiles\/([^/]+)$/, (b, id) => lightTile(by(O().light_tiles, id), b)],
    ["PUT", /^lights\/([^/]+)\/settings$/, (b, id) => { const l = by(O().lights, id); Object.assign(l.can, b); return lights(l); }],
    ["POST", /^sensor-tiles$/, b => { const t = {...copy(O().sensor_tiles[0]), alarm: [], id: fresh(), kind: b.kind}; O().sensor_tiles.push(t); return sensorTile(t, b); }],
    ["DELETE", /^(light|sensor)-tiles\/([^/]+)$/, (b, kind, id) => drop(kind + "_tiles", id)],
    ["POST", /^rooms$/, b => { const r = {id: fresh(), target: 21, schedule: [], control: {}, ac: null, sensor: null}; O().rooms.push(r); return room(r, b); }],
    ["PUT", /^rooms\/([^/]+)$/, (b, id) => room(by(O().rooms, id), b)],
    ["DELETE", /^rooms\/([^/]+)$/, (b, id) => drop("rooms", id)],
    ["PUT", /^nas$/, b => { const n = {host: b.host, user: b.user || "", password_set: !!b.host}; S.nas = S["photos/setup"].nas = S.autobackup.nas = n; return n; }],
    ["POST", /^nas\/test$/, () => ({ok: true, items: 3})],
    ["PUT", /^autobackup$/, b => { const {password, ...x} = b; return Object.assign(S.autobackup, x); }],
    ["POST", /^autobackup\/run$/, () => { S.autobackup.running = true; S.autobackup._end = now() + 3; return S.autobackup; }],
    ["GET", /^autobackup$/, () => { const a = S.autobackup; if (a._end && now() > a._end) { a.running = false; a._end = 0; a.state = {...a.state, ok: Math.round(now())}; save(); } return a; }],
    ["GET", /^autobackup\/saved$/, () => {
      const out = [], two = n => String(n).padStart(2, "0");
      for (let i = 0; i < 9; i++) { const d = new Date(Date.now() - (i < 7 ? i : (i - 5) * 7) * 864e5); d.setHours(3, 30); if (d > new Date()) continue; const name = `housecontrol-${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}-0330.hcbackup`; if (i < 3) out.push({where: "here", name, size: 3460000 - i * 9000}); out.push({where: "nas", name, size: 3460000 - i * 9000}); }
      return {items: out, error: null};
    }],
    ["PUT", /^photos\/setup$/, b => Object.assign(S["photos/setup"], {folder: b.folder, found: b.folder ? 214 : 0})],
    ["DELETE", /^photos\/file\/([^/]+)$/, (b, id) => { S.photos.items = S.photos.items.filter(x => x !== id); S["photos/setup"].own = S["photos/setup"].own.filter(x => x !== id); return S["photos/setup"]; }],
    ["POST", /^panels$/, b => { if (!/^\d{6}$/.test(String(b.code).replace(/\s/g, ""))) return null; S.panels.panels.push({id: fresh(), name: b.name, tiles: b.tiles, doors: b.doors, voice: b.voice, seen: Math.round(now())}); return {ok: true}; }],
    ["PUT", /^panels\/([^/]+)$/, (b, id) => { Object.assign(by(S.panels.panels, id), {name: b.name, tiles: b.tiles, doors: b.doors, voice: b.voice}); return {ok: true}; }],
    ["DELETE", /^panels\/([^/]+)$/, (b, id) => { S.panels.panels = S.panels.panels.filter(p => p.id !== id); return {ok: true}; }],
    ["POST", /^users$/, b => {
      if (!b.username || String(b.password).length < 8 || user(b.username)) return null;
      S.users.push({username: b.username, role: b.role});
      S[`users/${b.username}/sees`] = {...copy(S["users/Anna/sees"]), hidden: []};
      allow(l => [...l, {name: b.username, admin: b.role === "admin", allowed: false}]);
      return S.users;
    }],
    ["PUT", /^users\/([^/]+)$/, (b, name) => { if (b.role) { user(name).role = b.role; allow(l => l.map(u => u.name === name ? {...u, admin: b.role === "admin"} : u)); } return S.users; }],
    ["DELETE", /^users\/([^/]+)$/, (b, name) => { S.users = S.users.filter(u => u.username !== name); allow(l => l.filter(u => u.name !== name)); return S.users; }],
    ["PUT", /^presence$/, b => { if ("my_radius" in b) S.presence.my_radius = b.my_radius; else Object.assign(S.presence, b); return S.presence; }],
    ["PUT", /^sensor-tiles\/([^/]+)$/, (b, id) => sensorTile(by(O().sensor_tiles, id), b)],
    ["PUT", /^users\/([^/]+)\/sees$/, (b, name) => Object.assign(S[`users/${name}/sees`], b)],
    ["PUT", /^notify$/, b => Object.assign(S.notify, b)],
    ["GET", /^overview$/, () => O()],
    ["POST", /^looks\/photo$/, b => ({photo: b.data.replace("data:application/octet-stream", "data:image/jpeg")})],
    ["POST", /^looks$/, b => { const id = "my_" + (Date.now() % 0xffffffff).toString(16).padStart(8, "0"); O().looks.push({...b, id}); return {looks: O().looks, id}; }],
    ["PUT", /^looks\/([^/]+)$/, (b, id) => { Object.assign(by(O().looks, id), b); return {looks: O().looks, id}; }],
    ["DELETE", /^looks\/([^/]+)$/, (b, id) => { O().looks = O().looks.filter(x => x.id !== id); return {looks: O().looks}; }],
    ["GET", /^rooms\/([^/]+)\/history$/, (b, id, q) => roomHistory(id, q)],
    ["GET", /^outdoor\/history$/, (b, q) => outdoorHistory(q)],
    ["GET", /^weather\/forecast$/, (b, q) => forecast(q)],
    ["GET", /^sensor-tiles\/([^/]+)\/log$/, (b, id) => by(O().sensor_tiles, id).kind === "air" ? air(id) : S[`sensor-tiles/${id}/log`] || {events: []}],
  ];
  function answer(method, url, body) {
    const path = decodeURIComponent(url.pathname.slice(5));
    live();
    for (const [m, rx, f] of DO) {
      const g = m === method && path.match(rx);
      if (g) { const r = f(body, ...g.slice(1), url.searchParams); if (r === null) break; if (method !== "GET") save(); return [200, r]; }
    }
    if (method === "GET" && S[path]) return [200, S[path]];
    return [method === "GET" ? 404 : 403, {error: X.no}];
  }
  const real = window.fetch;
  window.fetch = async (path, o = {}) => {
    const url = new URL(path, location.href);
    if (!url.pathname.startsWith("/api/")) return real(path, o);
    await new Promise(r => setTimeout(r, o.method && o.method !== "GET" ? 250 : 40));
    let body = {};
    if (o.body instanceof Blob) body = await new Promise(r => { const f = new FileReader(); f.onload = () => r({data: f.result}); f.readAsDataURL(o.body); });
    else try { body = JSON.parse(o.body); } catch (e) {}
    const cam = url.pathname.match(/^\/api\/things\/([^/]+)\/picture$/), shown = cam && by(O().things, decodeURIComponent(cam[1]));
    if (shown && shown.device) { live(); return new Response(scenery(shown), {status: 200, headers: {"Content-Type": "image/svg+xml"}}); }
    const [status, r] = answer(o.method || "GET", url, body);
    return new Response(JSON.stringify(r), {status, headers: {"Content-Type": "application/json"}});
  };

  window.hcDemo = ({t, text, answers, simple}) => {
    X = text;
    let old = null;
    try { old = JSON.parse(sessionStorage.getItem(KEY)); } catch (e) {}
    S = shift(answers, t, Math.round(now()) - t);
    if (old && old.lang === document.documentElement.lang) { S = old.S; alarm = old.alarm; }
    else if (old) Object.assign(S.overview.ui, {skin: old.S.overview.ui.skin, temp_unit: old.S.overview.ui.temp_unit});  // names are in the other language
    S.other = S.other || simple;  // the layout that is not used now; S.plain: which one it is
    addEventListener("DOMContentLoaded", bar);
  };
  function bar() {
    const b = document.createElement("div"), st = document.createElement("style");
    st.textContent = "#demoBar{display:flex;align-items:center;gap:8px;padding:8px 14px;font-size:14px}#demoBar i{flex:1}#demoBar button[hidden]{display:none}#demoBar .two{display:flex;border-radius:999px;background:color-mix(in srgb,var(--fg) 12%,transparent)}#demoBar .two button{background:none;padding:8px 11px}#demoBar .two button[aria-pressed=true]{background:var(--acc);color:#fff}#demoBar .hot{background:#e5383b;color:#fff}#demoBar button{border:0;border-radius:999px;padding:8px 13px;font:inherit;font-weight:600;background:color-mix(in srgb,var(--fg) 12%,transparent);color:var(--fg);cursor:pointer}@media(max-width:480px){#demoBar{gap:6px;padding:8px 10px;font-size:13px}#demoBar i{min-width:0}#demoBar button{padding:8px 9px}#demoBar .two button{padding:8px 9px}}@media(max-width:350px){#demoBar{gap:4px;padding:8px 6px;font-size:12px}#demoBar button,#demoBar .two button{padding:8px 6px}}#appCard,#demoCard,#lg_restore,[data-logout]{display:none!important}";
    b.id = "demoBar";
    const name = document.createElement("i"), two = document.createElement("span"), al = document.createElement("button"), bell = document.createElement("button"), end = document.createElement("button");
    end.textContent = X.end;
    // two layouts of the same house, each keeps what was changed in it
    const LAY = ["areas", "tile_area", "tile_order", "hidden_tiles"], pick = [false, true].map(plain => {
      const p = document.createElement("button");
      p.type = "button"; p.textContent = plain ? X.simple : X.full;
      p.onclick = async () => {
        if (!!S.plain === plain) return;
        const ui = O().ui, known = new Set(ui.tile_order), to = S.other;
        S.other = Object.fromEntries(LAY.map(k => [k, copy(ui[k])]));
        for (const k of known) if (!to.tile_order.includes(k)) to.tile_order.push(k);
        Object.assign(ui, to, {tile_order: to.tile_order.filter(k => known.has(k))});
        S.plain = plain; save(); draw();
        for (const d of document.querySelectorAll("dialog[open]")) d.close();
        location.hash = ""; await load(); showArea(ui.areas[0].id); scrollTo(0, 0);
      };
      two.append(p);
      return p;
    }).reverse();
    two.className = "two"; two.prepend(pick[0]);
    al.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display:block"><path d="M12 3 2.500 20h19zM12 10v4M12 17v.01"/></svg>';
    const draw = () => { const t = alarm ? X.calm : X.alarm; if (al.title !== t) { al.title = t; al.setAttribute("aria-label", t); } al.classList.toggle("hot", !!alarm); pick.forEach((p, i) => p.setAttribute("aria-pressed", String(!!S.plain === !i))); };
    draw();
    setInterval(draw, 1000);
    al.onclick = () => { ring(!alarm); save(); draw(); load(); if (alarm) hcOpen("sensors:s3"); };
    bell.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" style="display:block"><path d="M10.3 21a2 2 0 0 0 3.4 0M18 8A6 6 0 0 0 6 8c0 4.500-1.400 6-2.700 7.300A1 1 0 0 0 4 17h16a1 1 0 0 0 .7-1.700C19.400 14 18 12.500 18 8"/></svg>';
    bell.title = X.ring; bell.setAttribute("aria-label", X.ring);
    bell.onclick = async () => { const t = O().things.find(x => x.kind === "doorbell"); if (!t) return; t.rang = now(); live(); save(); await load(); };
    end.onclick = () => { try { window.HCApp.keepOn && window.HCApp.keepOn(false); } catch (e) {} try { sessionStorage.removeItem(KEY); localStorage.clear(); } catch (e) {} if (APP && APP.demoEnd) APP.demoEnd(); else location.reload(); };
    b.append(two, name, bell, al, end);
    document.head.append(st);
    document.body.prepend(b);
  }
})();
