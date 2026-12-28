/* housecontrol-plugin
{
  "api": 1,
  "id": "zigbee2mqtt",
  "name": "Zigbee",
  "version": "1.5.1",
  "author": "tlkounev",
  "description": "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.",
  "kinds": ["plug", "light", "sensor", "remote"],
  "pairing": true,
  "backup": true,
  "mqtt_topics": ["{topic}/#"],
  "mqtt_skip": ["{topic}/bridge/logging", "{topic}/bridge/definitions", "{topic}/bridge/extensions", "{topic}/bridge/converters"],
  "settings": [
    {"key": "topic", "label": "Základní téma Zigbee2MQTT", "type": "topic", "default": "zigbee2mqtt", "hint": "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT."}
  ],
  "i18n": {
    "en": {
      "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee sensors, plugs, lights and remotes of all vendors through Zigbee2MQTT. Needs a Zigbee adapter and a running Zigbee2MQTT.",
      "Základní téma Zigbee2MQTT": "Base topic of Zigbee2MQTT",
      "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Change it only when you have another one in the settings of Zigbee2MQTT too.",
      "Resetuji světlo podle sériového čísla…": "Resetting the light by its serial number…",
      "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Philips Hue only: 6 characters from the light (0–9 and A–F), separate more numbers with a space. The light has to have power and be close to the Zigbee adapter. It is disconnected from the Hue Bridge. Other Zigbee devices do not answer for about half a minute.",
      "Zigbee2MQTT neodpověděl": "Zigbee2MQTT did not answer",
      "chyba": "error",
      "reset už probíhá, chvíli počkej": "a reset is already running, wait a moment",
      "sériové číslo má 6 znaků, jen 0–9 a A–F": "a serial number has 6 characters, only 0–9 and A–F",
      "světlo není v síti Zigbee": "the light is not in the Zigbee network",
      "světlo neodpovědělo, možná je bez proudu": "the light did not answer, maybe it has no power",
      "zásuvka není v síti Zigbee": "the plug is not in the Zigbee network",
      "zásuvka neodpověděla": "the plug did not answer"
    },
    "sk": {
      "Zigbee čidla, zásuvky, světla a ovladače všech výrobců přes Zigbee2MQTT. Potřebuje Zigbee adaptér a běžící Zigbee2MQTT.": "Zigbee čidlá, zásuvky, svetlá a ovládače všetkých výrobcov cez Zigbee2MQTT. Potrebuje Zigbee adaptér a bežiaci Zigbee2MQTT.",
      "Základní téma Zigbee2MQTT": "Základná téma Zigbee2MQTT",
      "Měň jen tehdy, když ho máš jiné i v nastavení Zigbee2MQTT.": "Meň len vtedy, keď ju máš inú aj v nastaveniach Zigbee2MQTT.",
      "Resetuji světlo podle sériového čísla…": "Resetujem svetlo podľa sériového čísla…",
      "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají.": "Len Philips Hue: 6 znakov zo svetla (0–9 a A–F), viac čísel oddeľ medzerou. Svetlo musí mať prúd a byť blízko Zigbee adaptéra. Odpojí sa od Hue Bridge. Ostatné Zigbee zariadenia asi pol minúty neodpovedajú.",
      "Zigbee2MQTT neodpověděl": "Zigbee2MQTT neodpovedal",
      "chyba": "chyba",
      "reset už probíhá, chvíli počkej": "reset už prebieha, chvíľu počkaj",
      "sériové číslo má 6 znaků, jen 0–9 a A–F": "sériové číslo má 6 znakov, len 0–9 a A–F",
      "světlo není v síti Zigbee": "svetlo nie je v sieti Zigbee",
      "světlo neodpovědělo, možná je bez proudu": "svetlo neodpovedalo, možno je bez prúdu",
      "zásuvka není v síti Zigbee": "zásuvka nie je v sieti Zigbee",
      "zásuvka neodpověděla": "zásuvka neodpovedala"
    }
  }
}
*/
"use strict";

const FIELD = ["property", "name", "label", "type", "unit", "value_min", "value_max", "value_step", "values", "value_on", "value_off", "description"];
const SPEED = 130;           // brightness steps (of 254) per second while a button is held
const TIMER = "hc_timer";    // where Zigbee2MQTT puts the countdown of a plug
const pending = new Map();   // transaction -> resolve
const waiting = new Set();   // {name, on, resolve}: a plug is to report its new state
let saved = null;            // resolve of a running backup
let known = null;            // names from bridge/devices; null = the list has not come yet
let early = new Map();       // values that came before it
let devices = [], options = {}, plugs = new Map();  // plugs: ieee -> {name, on, off, model}
let base = "", lights = new Map();  // lights: ieee -> {name, on, off, max, mired: [min, max] | null}
const timers = new Map();    // name of a plug -> the last countdown it reported (tenths of a second)
const noTimer = new Set();   // plugs that cannot switch themselves off
const asked = new Set();     // lights and plugs asked for their state (Zigbee2MQTT does not repeat it after our restart)
let remotes = new Map();     // ieee -> {name, buttons: action -> button}
const lit = new Set();       // {name, resolve}: a light is to report its new state
let join = {on: false, end: 0}, version = "";
let reset = {busy: false, error: ""};  // lights being reset by their serial numbers

// what the buttons of remotes do. Philips dimmers send "press" at once, then "hold" again and again while held.
const DIMMER = {up_press: "up", down_press: "down", up_hold: "up_hold", down_hold: "down_hold", up_hold_release: "release", down_hold_release: "release"};
function buttons(def) {
  const e = (def.exposes || []).find(e => e && e.property === "action"), has = a => e && (e.values || []).includes(a);
  if (!has("on_press") || !has("up_press") || !has("down_press")) return null;
  // the second generation has one button for on and off, its last button (Hue) says "off"; holding these two does nothing
  return {...DIMMER, ...(/^929002398602$|^RWL022/.test(def.model || "") ? {on_press_release: "power", off_press_release: "white"} : {on_press: "on", off_press: "off"})};
}

// settable values of a device (Zigbee2MQTT "exposes") as a flat list
function settable(exposes, needAccess) {
  const out = [];
  for (const e of exposes || []) {
    if (!e || typeof e !== "object") continue;
    if (e.features && e.features.length) { out.push(...settable(e.features, needAccess)); continue; }
    if (!["numeric", "binary", "enum"].includes(e.type) || !e.property || (needAccess && !(e.access & 2))) continue;
    out.push(Object.fromEntries(FIELD.filter(k => k in e).map(k => [k, e[k]])));
  }
  return out;
}

function announce() {
  hc.sensors.replace(devices.map(d => {
    const def = d.definition || {};
    return {name: d.friendly_name, uid: d.ieee_address, motion: (def.exposes || []).some(e => e && e.type === "binary" && e.property === "occupancy"), model: def.model || d.model_id, vendor: def.vendor || d.manufacturer, description: def.description,
      features: settable(def.exposes, true), options: settable(def.options, false), option_values: options[d.ieee_address] || {}};
  }));
  plugs = new Map();
  for (const d of devices) {
    const def = d.definition || {}, sw = (def.exposes || []).find(e => e && e.type === "switch");
    const st = sw && (sw.features || []).find(f => f.property === "state");
    if (st) plugs.set(d.ieee_address, {name: d.friendly_name, on: st.value_on ?? "ON", off: st.value_off ?? "OFF", model: def.model || ""});
  }
  lights = new Map();
  for (const d of devices) {
    const e = ((d.definition || {}).exposes || []).find(e => e && e.type === "light"), f = p => e && (e.features || []).find(x => x.property === p);
    const st = f("state"), br = f("brightness"), ct = f("color_temp");
    if (st) lights.set(d.ieee_address, {name: d.friendly_name, on: st.value_on ?? "ON", off: st.value_off ?? "OFF", model: d.definition.model || "",
      max: br ? br.value_max || 254 : 0, mired: ct && ct.value_min > 0 && ct.value_max > ct.value_min ? [ct.value_min, ct.value_max] : null});
  }
  hc.lights.replace([...lights].map(([uid, l]) => ({uid, name: l.name, model: l.model, brightness: l.max > 0,
    temp: l.mired && {min: Math.ceil(1e6 / l.mired[1]), max: Math.floor(1e6 / l.mired[0])}})));
  for (const [uid, l] of lights) if (!asked.has(uid)) {
    asked.add(uid);
    hc.mqtt.publish(`${base}/${l.name}/get`, {state: "", ...(l.max && {brightness: ""}), ...(l.mired && {color_temp: ""})}).catch(() => asked.delete(uid));
  }
  remotes = new Map();
  for (const d of devices) {
    const b = buttons(d.definition || {});
    if (b) remotes.set(d.ieee_address, {name: d.friendly_name, model: d.definition.model, buttons: b, held: ""});
  }
  hc.remotes.replace([...remotes].map(([uid, r]) => ({uid, name: r.name, model: r.model})));
  hc.plugs.replace([...plugs].map(([uid, p]) => ({uid, name: p.name, model: p.model})));
  for (const [uid, p] of plugs) if (!asked.has(uid)) {
    asked.add(uid);
    hc.mqtt.publish(`${base}/${p.name}/get`, {state: ""}).catch(() => asked.delete(uid));
  }
}

// what a light reports: brightness in %, white in K
function lightValues(name, data) {
  for (const [uid, l] of lights) if (l.name === name) {
    const v = {};
    if (typeof data.state === "string") v.on = data.state === l.on;
    if (typeof data.brightness === "number") v.brightness = Math.max(1, Math.round(data.brightness / (l.max || 254) * 100));
    if (data.color_temp > 0) v.temp = Math.round(1e6 / data.color_temp);
    if (Object.keys(v).length) { hc.lights.update(uid, {...v, online: true}); for (const w of [...lit]) if (w.name === name) w.resolve(true); }
  }
}

function plugValues(name, data) {
  if (data[TIMER] && typeof data[TIMER].onTime === "number") timers.set(name, data[TIMER].onTime);
  if (typeof data.state !== "string") return;
  for (const [uid, p] of plugs) if (p.name === name && (data.state === p.on || data.state === p.off)) hc.plugs.update(uid, {on: data.state === p.on, online: true});
}

// Switches a plug on so that it goes off by itself; true only when its countdown really runs (Zigbee2MQTT does not say
// whether the firmware can do it). Zigbee2MQTT repeats the last known values, so only a changed countdown counts.
async function timedOn(ctx, p, minutes) {
  const topic = `${ctx.settings.topic}/${p.name}`, before = timers.get(p.name);
  // not always the same time, so that the new countdown differs from the last one
  await hc.mqtt.publish(`${topic}/set`, {state: p.on, on_time: minutes * 60 - hc.random(1)[0] % 100, off_wait_time: 0});
  for (let i = 0; i < 2; i++) {
    await hc.mqtt.publish(`${topic}/set`, {read: {cluster: "genOnOff", attributes: ["onTime"], state_property: TIMER}});
    for (let n = 0; n < 16; n++) {
      await hc.sleep(250);
      const left = timers.get(p.name);
      if (left === 0) return null;
      if (left !== undefined && left !== before) {
        if (left > minutes * 600) return null;  // 0xffff = no countdown
        await hc.mqtt.publish(`${topic}/get`, {state: ""});
        return Math.floor(left / 10);
      }
    }
  }
  return null;
}

function pressed(name, action) {
  for (const [uid, r] of remotes) if (r.name === name) {
    const b = Object.hasOwn(r.buttons, action) ? r.buttons[action] : null;
    if (!b || b.endsWith("_hold") && r.held === b) return;  // a repeated "hold" says nothing new
    r.held = b.endsWith("_hold") ? b : "";
    hc.remotes.press(uid, b);
  }
}

function pairing() {
  hc.pairing.status({version, until: join.on ? join.end : 0, busy: reset.busy ? "Resetuji světlo podle sériového čísla…" : "", error: reset.error,
    // Zigbee2MQTT can do it from 2.7
    serial: atLeast(version, 2, 7) ? "Jen Philips Hue: 6 znaků ze světla (0–9 a A–F), víc čísel odděl mezerou. Světlo musí mít proud a být blízko Zigbee adaptéru. Odpojí se od Hue Bridge. Ostatní Zigbee zařízení asi půl minuty neodpovídají." : ""});
}

function atLeast(v, major, minor) {
  const [a, b] = String(v).split(".").map(Number);
  return a > major || a === major && b >= minor;
}

async function permit(ctx, seconds) {
  await request(ctx, "permit_join", {time: seconds, value: seconds > 0});
  join = {on: seconds > 0, end: Date.now() + seconds * 1000};
}

function bridge(sub, data) {
  if (sub === "state") hc.status(data && (data.state || data) === "online", "");
  else if (sub === "devices") {
    devices = (data || []).filter(d => d.type !== "Coordinator" && d.friendly_name);
    hc.status(true, "");
    known = new Set(devices.map(d => d.friendly_name));
    announce();
    for (const [name, v] of early) if (known.has(name)) { hc.sensors.update(name, v); lightValues(name, v); plugValues(name, v); }
    early.clear();
  } else if (sub === "info" && data) {
    hc.status(true, "");
    version = data.version || "";
    // 2.x says when pairing ends (ms), 1.x how many seconds are left
    join = {on: !!data.permit_join, end: data.permit_join_end || Date.now() + (data.permit_join_timeout || 1) * 1000};
    pairing();
    options = (data.config || {}).devices || {};
    if (known) announce();
  } else if (sub === "response/backup" && data && saved) {
    saved(data);
  } else if (sub.startsWith("response/") && data && pending.has(data.transaction)) {
    pending.get(data.transaction)(data);
  } else if (sub === "event" && data && data.data) {
    const d = data.data, def = d.definition || {};
    hc.pairing.event({type: data.type, name: d.friendly_name, uid: d.ieee_address, status: d.status, model: def.model, vendor: def.vendor, description: def.description});
  }
}

async function request(ctx, path, payload, seconds = 15) {
  const transaction = hc.toHex(hc.random(6));
  const answer = new Promise(r => pending.set(transaction, r));
  try {
    await hc.mqtt.publish(`${ctx.settings.topic}/bridge/request/${path}`, {...payload, transaction});
    let r;
    for (let left = seconds; left > 0 && !r; left -= 30) r = await Promise.race([answer, hc.sleep(Math.min(left, 30) * 1000)]);  // one sleep is 30 s at most
    if (!r) throw new Error("Zigbee2MQTT neodpověděl");
    if (r.status !== "ok") throw new Error("Zigbee2MQTT: " + (r.error || "chyba"));
    return r.data || {};
  } finally { pending.delete(transaction); }
}

definePlugin({
  mqtt: {
    message(ctx, topic, payload, info) {
      const sub = topic.slice(ctx.settings.topic.length + 1);
      let data;
      base = ctx.settings.topic;
      try { data = JSON.parse(payload); } catch (e) { data = payload; }
      if (sub.startsWith("bridge/")) return bridge(sub.slice(7), data);
      if (sub.endsWith("/availability")) {  // reported only when it is switched on in Zigbee2MQTT
        const online = (data && data.state || data) === "online";
        for (const [uid, l] of lights) if (sub === l.name + "/availability") hc.lights.update(uid, {online});
        for (const [uid, p] of plugs) if (sub === p.name + "/availability") hc.plugs.update(uid, {online});
        return;
      }
      if (/\/(set|get)$/.test(sub) || !data || typeof data !== "object" || Array.isArray(data)) return;
      if (!known) { if (early.size < 500) early.set(sub, {...early.get(sub), ...data}); return; }
      if (known.has(sub)) { hc.sensors.update(sub, data); lightValues(sub, data); plugValues(sub, data); }
      if (typeof data.action === "string" && !(info && info.retained)) pressed(sub, data.action);  // an old press must not repeat after our restart
      for (const w of [...waiting]) if (w.name === sub && data.state === w.value) w.resolve(true);
    },
  },
  backup: {
    // the data directory of Zigbee2MQTT as a zip in Base64
    async create(ctx) {
      const answer = new Promise(r => { saved = r; });
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/bridge/request/backup`, "");
        const r = await Promise.race([answer, hc.sleep(25000)]);
        if (!r) throw new Error("Zigbee2MQTT neodpověděl");
        if (r.status !== "ok" || !r.data || !r.data.zip) throw new Error("Zigbee2MQTT: " + (r.error || "chyba"));
        return r.data.zip;
      } finally { saved = null; }
    },
  },
  pairing: {
    async start(ctx, seconds) {
      await permit(ctx, seconds);
      reset.error = "";
      pairing();
    },
    // resets Philips Hue lights that belong to another network, then lets them in; goes on after the function ends
    async serial(ctx, list) {
      if (reset.busy) throw new Error("reset už probíhá, chvíli počkej");
      if (!list.every(s => /^[0-9a-f]{6}$/i.test(s))) throw new Error("sériové číslo má 6 znaků, jen 0–9 a A–F");
      reset = {busy: true, error: ""};
      pairing();
      (async () => {
        try {  // Zigbee2MQTT tries all 16 channels, a second or more each; it does not learn whether a light heard it
          await request(ctx, "action", {action: "philips_hue_factory_reset", params: {serial_numbers: list.map(s => s.toUpperCase())}}, 90);
          await permit(ctx, 254);
          reset = {busy: false, error: ""};
        } catch (e) { reset = {busy: false, error: e.message}; }
        pairing();
      })();
    },
  },
  sensor: {
    set: (ctx, name, property, value) => hc.mqtt.publish(`${ctx.settings.topic}/${name}/set`, {[property]: value}),
    option: async (ctx, name, property, value) => { await request(ctx, "device/options", {id: name, options: {[property]: value}}); },
    rename: async (ctx, from, to) => { await request(ctx, "device/rename", {from, to, homeassistant_rename: false}); },
    remove: async (ctx, name, force) => { await request(ctx, "device/remove", {id: name, force}, 30); },
  },
  light: {
    // 1 = brighter, -1 = darker, 0 = stop; the light does it by itself, at the end it is asked where it stopped
    async move(ctx, direction) {
      const l = lights.get(ctx.device.uid);
      if (!l) throw new Error("světlo není v síti Zigbee");
      await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/set`, {brightness_move: Math.sign(direction) * SPEED});
      if (!direction) await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/get`, {brightness: ""});
    },
    async set(ctx, cmd) {
      const l = lights.get(ctx.device.uid);
      if (!l) throw new Error("světlo není v síti Zigbee");
      const [lo, hi] = l.mired || [153, 500], msg = {};
      if (cmd.on != null) msg.state = cmd.on ? l.on : l.off;
      if (cmd.on !== false && cmd.brightness) msg.brightness = Math.max(1, Math.round(cmd.brightness / 100 * (l.max || 254)));
      if (cmd.on !== false && cmd.temp) msg.color_temp = Math.max(lo, Math.min(hi, Math.round(1e6 / cmd.temp)));
      const w = {name: l.name};
      const done = new Promise(r => { w.resolve = r; });
      lit.add(w);
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/${l.name}/set`, msg);
        if (!await Promise.race([done, hc.sleep(10000)])) {
          hc.lights.update(ctx.device.uid, {online: false});  // until it reports something again
          throw new Error("světlo neodpovědělo, možná je bez proudu");
        }
      } finally { lit.delete(w); }
    },
  },
  plug: {
    // auto_off: minutes after which the plug must switch itself off when it hears nothing more, null = never
    async set(ctx, on, o) {
      const p = plugs.get(ctx.device.uid), minutes = on && o && o.auto_off || 0;
      if (!p) throw new Error("zásuvka není v síti Zigbee");
      if (minutes && !noTimer.has(ctx.device.uid)) {
        const remain = await timedOn(ctx, p, minutes);
        if (remain) return {on, auto_off: true, remain, model: p.model, name: p.name};
      }
      const w = {name: p.name, value: on ? p.on : p.off};
      const done = new Promise(r => { w.resolve = r; });
      waiting.add(w);
      try {
        await hc.mqtt.publish(`${ctx.settings.topic}/${p.name}/set`, {state: w.value});
        if (!await Promise.race([done, hc.sleep(10000)])) throw new Error("zásuvka neodpověděla");
      } finally { waiting.delete(w); }
      if (minutes) noTimer.add(ctx.device.uid);  // it answers, so only the countdown is missing
      return {on, auto_off: false, model: p.model, name: p.name};
    },
  },
});
