/* From what the phone has heard to commands for tiles. It knows nothing about the page or the backend: hcParse(texts, lang, items)
   items: [{k, kind, name, area, lists?: [{act, v, name}]}]; kind: light, room, tv, vacuum, cover, gate, lock, speaker, scene, alarm or the
   kind of a device (washer, fan …)
   returns {do: [{k, act, v}]} | {ask: [[{k, act, v}], …]} – one of these was meant | {no: "locked" | "what", text}
   act: on, off, set (v), up, down, open, close, stop, lock, run, start, pause, dock, play, next, previous, station, favorite, home, away
   Opening a gate, unlocking, turning the alarm off and a sauna or an oven on are not for a voice: anybody can shout through a window. */
"use strict";
const hcWords = {
  cs: {
    examples: ["„Zhasni v obýváku“", "„Nastav ložnici na 21“", "„Zatáhni rolety“", "„Spusť Dobrou noc“"],
    sub: {shade: ["rolet"], blind: ["zaluzi"], awning: ["markyz"]},
    acts: {
      off: /^(zhas|zhasn|vypn)/, on: /^(rozsvi|zapn|zapin)/, unlock: /^(odemk|odemyk|odblok|odstrez)/, lock: /^(zamk|zamyk)/, arm: /^(zastrez|hlidej)/,
      open: /^(otevr|otevir|vytahn|roztahn|odtahn|vysun|nahoru$)/, close: /^(zavr|zavir|zatahn|stahn|zasun|dolu$)/,
      vac: /^(vysaj|vysav(ej|at)|luxuj|vyluxuj|uklid|uklizej)/, dock: /^(zaparkuj|dok(u|ovat)?$)/,
      next: /^(dalsi$|preskoc)/, previous: /^predchoz/, pause: /^(pauz|pozastav|zastav|stop$|stopn|prestan)/, up: /^(zesil|prid(ej|at)|zvys|zvedn|vic$|vice$|hlasitej|tepleji)/,
      down: /^(ztlum|ztis|zeslab|uber|ubrat|sniz|min$|mene$|tiseji|chladneji)/, run: /^(spust|pust|pousti|aktivuj|prehra|zahraj|udelej|zalij|zalej|uvar)/,
      set: /^(nastav|dej$|zmen)/,
    },
    light: /^(zhas|rozsvi)/, all: /^(vsech|vsude|vse$|cel(y|em)$)/, home: /^doma$/, away: /^(pryc|odchazim|odchod)/, and: /^(a|potom|pak|taky|take)$/,
    drop: /^(v|ve|na|do|u|s|z|za|o|i|k|ke|se|si|mi|nam|tam|to|ten|ta|prosim|prosimte|hej|ahoj|chci|aby|hodnotu|uroven|rezim|rezimu|domu?|svetlost|jas)$/,
    pct: /^(%|procent)/, deg: /^(°|stup(en|n))/, min: /^min/, half: /^(pul|pulky)$/,
    kinds: {
      light: ["svetl", "svetel", "lamp", "lustr", "jas"], room: ["topen", "klima", "teplot", "stupn", "hlavic"], tv: ["televiz", "telk", "tv"], cover: ["rolet", "zaluzi", "markyz", "zaves"],
      gate: ["bran", "vrat", "garaz"], lock: ["zamek", "zamk"], speaker: ["hudb", "muzik", "radi", "reproduktor", "reprak", "hlasitost", "skladb", "pisnic", "pisen", "zvuk"], vacuum: ["vysavac", "robot"],
      alarm: ["alarm", "zabezpec"], scene: ["scen"], washer: ["prack", "praci"], dryer: ["susick"], dishwasher: ["myck"], oven: ["troub"], sauna: ["saun"], coffee: ["kavovar", "kav"],
      fan: ["ventilator", "vetrak"], hood: ["digestor"], purifier: ["cistick"], humidifier: ["zvlhcov"], recuperation: ["rekuper"], floor: ["podlah"], furnace: ["kotel", "kotl"], boiler: ["bojler"],
      heatpump: ["cerpadl"], pool: ["bazen"], hottub: ["viriv"], mower: ["sekack", "sekat", "sekej"], irrigation: ["zavlaz", "zalev", "zaliv"], charger: ["nabijec", "nabijen"], switch: ["spinac", "zasuvk"],
      fridge: ["lednic", "lednick"], microwave: ["mikrovln"],
    },
    tens: {dvacet: 20, tricet: 30, ctyricet: 40, padesat: 50, sedesat: 60, sedmdesat: 70, osmdesat: 80, devadesat: 90, sto: 100},
    ones: {jedna: 1, dva: 2, tri: 3, ctyri: 4, pet: 5, sest: 6, sedm: 7, osm: 8, devet: 9, deset: 10, patnact: 15, sestnact: 16, sedmnact: 17, osmnact: 18, devatenact: 19},
  },
  en: {
    examples: ["“Turn off the living room lights”", "“Set the bedroom to 21”", "“Close the blinds”", "“Run Good night”"],
    sub: {awning: ["awning"]},
    acts: {
      off: /^(off|deactivate)$/, on: /^(on|activate|illuminate)$/, unlock: /^(unlock|disarm)$/, lock: /^lock$/, arm: /^arm$/, open: /^(open|raise)$/, close: /^(close|shut|lower)$/,
      vac: /^(vacuum|hoover)$/, dock: /^(dock|home)$/, next: /^(next|skip)$/, previous: /^previous$/, pause: /^(pause|stop|halt)$/, up: /^(up|louder|increase|warmer|brighter)$/,
      down: /^(down|quieter|decrease|cooler|colder|dim|dimmer)$/, run: /^(run|start|play|begin|water|brew)$/, set: /^(set|change|put|make)$/,
    },
    light: /^$/, all: /^(all|everywhere|everything|every)$/, home: /^home$/, away: /^(away|leaving)$/, and: /^(and|then)$/,
    drop: /^(the|a|an|in|at|to|of|my|our|please|hey|turn|switch|it|is|with|for|mode|level|value|by|room)$/,
    pct: /^(%|percent)/, deg: /^(°|degree)/, min: /^min/, half: /^half$/,
    kinds: {
      light: ["light", "lamp", "brightness"], room: ["heat", "air", "climate", "temperature", "ac", "radiator", "degree"], tv: ["tv", "television", "telly"], cover: ["blind", "shade", "shutter", "awning", "curtain"],
      gate: ["gate", "garage"], lock: ["lock"], speaker: ["music", "radio", "speaker", "volume", "song", "track", "sound"], vacuum: ["vacuum", "robot", "cleaner", "hoover"], alarm: ["alarm", "security"],
      scene: ["scene"], washer: ["washer", "washing", "laundry"], dryer: ["dryer"], dishwasher: ["dishwasher", "dishes"], oven: ["oven"], sauna: ["sauna"], coffee: ["coffee", "espresso"], fan: ["fan"],
      hood: ["hood", "extractor"], purifier: ["purifier"], humidifier: ["humidifier"], recuperation: ["ventilation", "recuperat"], floor: ["floor", "underfloor"], furnace: ["boiler", "furnace"],
      boiler: ["boiler", "heater"], heatpump: ["pump"], pool: ["pool"], hottub: ["hot", "tub", "jacuzzi"], mower: ["mower", "lawn"], irrigation: ["irrigation", "sprinkler", "watering"],
      charger: ["charger", "charging"], switch: ["plug", "outlet", "socket"], fridge: ["fridge", "refrigerator"], microwave: ["microwave"],
    },
    tens: {twenty: 20, thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80, ninety: 90, hundred: 100},
    ones: {one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18, nineteen: 19},
  },
};

const hcFlat = s => String(s).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/(\d)[.,](\d)/g, "$1_$2").replace(/([%°])/g, " $1 ").replace(/[^\p{L}\p{N}_%°]+/gu, " ").trim().split(/\s+/).filter(Boolean);

// the same word in another form: "ložnice" – "ložnici", "dětský" – "dětském"
function hcSame(a, b) {
  if (a === b) return true;
  let p = 0;
  while (p < a.length && p < b.length && a[p] === b[p]) p++;
  const short = Math.min(a.length, b.length);
  return p >= 3 && p >= Math.ceil(short * 0.7) && a.length - p <= 3 && b.length - p <= 3;
}

const hcMelody = ["speaker"], hcSwitched = ["fan", "hood", "purifier", "humidifier", "recuperation", "floor", "furnace", "boiler", "heatpump", "pool", "hottub", "switch", "coffee"];
const hcSpeed = ["fan", "hood", "purifier", "recuperation", "humidifier"], hcWarm = ["floor", "boiler", "heatpump", "pool", "hottub", "fridge"], hcRuns = ["washer", "dryer", "dishwasher"];

// what the intent means for this kind: [act, value], "locked", or null when it makes no sense
function hcAct(kind, a, n, unit, mode) {
  const on = ["on", "run"].includes(a), off = a === "off", num = (lo, hi) => n != null && n >= lo && n <= hi ? ["set", n] : null;
  const pct = unit !== "deg" && unit !== "min", deg = unit !== "pct" && unit !== "min";
  switch (kind) {
    case "light": return n != null && a !== "off" ? pct ? n === 0 ? ["off"] : num(1, 100) : null : on ? a === "on" ? ["on"] : null : off ? ["off"] : ["up", "down"].includes(a) ? [a] : null;
    case "room": return n != null && a !== "off" ? deg ? num(16, 30) : null : a === "on" ? ["on"] : off ? ["off"] : ["up", "down"].includes(a) ? [a] : null;
    case "tv": return n != null ? null : a === "on" ? ["on"] : off ? ["off"] : null;
    case "vacuum": return on || a === "vac" ? ["start"] : a === "pause" ? ["pause"] : off || a === "dock" ? ["dock"] : null;
    case "cover": return n != null ? pct ? num(0, 100) : null : a === "open" || a === "up" ? ["open"] : a === "close" || a === "down" || a === "run" ? ["close"] : a === "pause" ? ["stop"] : null;
    case "gate": return a === "close" ? ["close"] : a === "open" ? "locked" : null;
    case "lock": return a === "lock" || a === "close" ? ["lock"] : ["unlock", "open"].includes(a) ? "locked" : null;
    case "speaker": return n != null && a !== "off" ? pct ? num(0, 100) : null : on ? ["play"] : a === "pause" ? ["pause"] : off ? ["off"] : ["next", "previous", "up", "down"].includes(a) ? [a] : null;
    case "scene": return n == null && (on || !a) ? ["run"] : null;
    case "alarm": return off || a === "unlock" ? "locked" : on || a === "arm" || a === "set" || a === "lock" ? [mode || "arm"] : null;
    case "sauna": case "oven": return off ? ["off"] : on || n != null ? "locked" : null;
    case "microwave": return off || a === "pause" ? ["off"] : null;
    case "mower": return on ? ["start"] : a === "pause" ? ["pause"] : off || a === "dock" ? ["dock"] : null;
    case "irrigation": return on ? ["start", unit === "min" && n >= 1 && n <= 240 ? n : 15] : off || a === "pause" ? ["stop"] : null;
    case "charger": return on ? ["start"] : off || a === "pause" ? ["stop"] : null;
  }
  if (n != null && a !== "off") return hcSpeed.includes(kind) && pct ? num(1, 100) : hcWarm.includes(kind) && deg ? num(1, 80) : null;
  if (hcRuns.includes(kind)) return on ? ["start"] : off || a === "pause" ? ["pause"] : null;
  return hcSwitched.includes(kind) ? on ? ["on"] : off ? ["off"] : null : null;
}

const typedOf = (words, W) => Object.keys(W.kinds).filter(k => words.some(t => W.kinds[k].some(p => p.length <= 3 ? t === p : t.startsWith(p))));

function hcPart(tokens, W, items, last) {
  let n = null, unit = null, intent = null, light = false, mode = null, all = false;
  const words = [];
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i], digits = /^\d+(_\d+)?$/.test(t) ? +t.replace("_", ".") : null;
    if (digits != null || Object.hasOwn(W.tens, t) || Object.hasOwn(W.ones, t) && !W.and.test(t)) {
      const v = digits ?? W.tens[t] ?? W.ones[t];
      n = digits == null && n != null && n >= 20 && n % 10 === 0 && v < 10 ? n + v : v;
      continue;
    }
    if (n != null && W.half.test(t)) { n += 0.5; continue; }
    if (W.pct.test(t)) { unit = "pct"; continue; }
    if (W.deg.test(t)) { unit = "deg"; continue; }
    if (n != null && W.min.test(t)) { unit = "min"; continue; }
    words.push(t);
  }
  const act = t => Object.keys(W.acts).find(a => W.acts[a].test(t));
  // a verb can also be a part of a name ("Domů"), so all words stay for names
  const verbs = words.filter(t => act(t)), strong = verbs.filter(t => !["set", "run"].includes(act(t)));
  if (verbs.length) intent = act(strong[0] || verbs[0]);
  light = words.some(t => W.light.test(t) && W.light.source !== "^$");
  if (words.some(t => W.away.test(t))) mode = "away"; else if (words.some(t => W.home.test(t))) mode = "home";
  all = words.some(t => W.all.test(t));
  const said = intent || (n != null ? "set" : null) || last && last.said, noun = typedOf(words, W);
  light = light || !intent && !!last && last.light;
  const rest = words.filter(t => !act(t) && !W.drop.test(t) && !W.all.test(t) && !W.away.test(t) && !W.home.test(t) && !W.and.test(t));
  const heard = words.filter(t => !/^.$/.test(t));
  const typed = new Set(noun);
  if (light) typed.add("light");
  if (said === "vac") typed.add("vacuum");

  const rows = items.map(x => {
    const nm = hcFlat(x.name).filter(t => t.length > 1 || /\d/.test(t)), ar = hcFlat(x.area || "").filter(t => t.length > 1);
    const hit = nm.filter(t => heard.some(h => hcSame(h, t)) || /^\d+$/.test(t) && String(n) === t), full = nm.length > 0 && hit.length === nm.length;
    const place = ar.length > 0 && ar.every(t => heard.some(h => hcSame(h, t)));
    const used = rest.filter(h => nm.some(t => hcSame(h, t)) || place && ar.some(t => hcSame(h, t)) || (W.kinds[x.kind] || []).some(p => h.startsWith(p)));
    const subs = x.sub ? Object.keys(W.sub).filter(s => words.some(t => W.sub[s].some(p => t.startsWith(p)))) : [];
    return {x, full, other: subs.length > 0 && !subs.includes(x.sub), hits: hit.length, part: hit.length / (nm.length || 1), place, type: typed.has(x.kind), left: rest.length - used.length};
  });
  const scene = rows.filter(r => r.x.kind === "scene" && r.full && (!said || ["run", "on", "set"].includes(said)) && n == null && r.left === 0).sort((a, b) => b.hits - a.hits)[0];
  if (scene) return {do: [{k: scene.x.k, act: "run"}]};
  if (!said) return {no: "what"};
  const next = {said, light};
  if (!rest.length && !noun.length && !all && said !== "vac") return {no: "what"};  // "turn off" and nothing more

  // something a speaker can play by its name
  if (["run", "on", "set"].includes(said) && n == null) {
    const found = [];
    for (const r of rows) for (const o of r.x.kind === "speaker" ? r.x.lists || [] : []) {
      const nm = hcFlat(o.name);
      if (nm.length && nm.every(t => heard.some(h => hcSame(h, t)))) found.push({r, o, more: nm.length});
    }
    const top = Math.max(0, ...found.map(f => f.more)), best = found.filter(f => f.more === top), near = best.filter(f => f.r.full || f.r.place);
    if (best.length) return hcPick((near.length ? near : best).map(f => ({k: f.r.x.k, act: f.o.act, v: f.o.v})), next);
  }

  const fit = [];
  let locked = false;
  for (const r of rows) {
    if (r.other && !r.full || !r.type && !r.hits && !r.place && !all) continue;
    if (typed.size && !r.type && !(r.full && !light)) continue;
    const a = hcAct(r.x.kind, said, n, unit, mode);
    if (!a || r.x.kind === "light" && a[0] === "set" && unit !== "pct" && !typed.has("light")) continue;  // "bedroom to 21" are degrees
    const named = r.full ? 20 + r.hits : r.part >= 0.5 ? 8 * r.part : 0;
    r.score = named + (r.place ? 6 : 0) + (r.type ? 5 : 0);
    if (!named && !r.place && !r.type && !all) continue;
    if (r.left > 0 && !all) continue;   // a word nobody knows: rather nothing than something else
    fit.push({...r, a});
  }
  if (!fit.length) return {no: "what"};
  const top = Math.max(...fit.map(r => r.score)), best = all ? fit.filter(r => typed.size ? r.type : r.x.kind === "light") : fit.filter(r => r.score === top);
  const open = best.filter(r => r.a !== "locked");
  locked = best.length > 0 && !open.length;
  if (locked) return {no: "locked"};
  if (!open.length) return {no: "what"};
  const cmds = open.map(r => ({k: r.x.k, act: r.a[0], ...(r.a[1] != null && {v: r.a[1]})}));
  // more of them: all lights or blinds of a place or of the house were meant, otherwise it is not clear
  const one = new Set(open.map(r => r.x.kind)).size === 1, kind = open[0].x.kind, named = open.some(r => r.full || r.part >= 0.5);
  if (cmds.length === 1 || one && ["light", "cover"].includes(kind) && (all || !named)) return {do: cmds, next};
  return {ask: cmds.slice(0, 8), next};
}
const hcPick = (cmds, next) => cmds.length === 1 ? {do: cmds, next} : {ask: cmds.slice(0, 8), next};

function hcOne(text, W, items) {
  const tokens = hcFlat(text), whole = hcPart(tokens, W, items, null);
  const cuts = tokens.map((t, i) => W.and.test(t) && i > 0 && i < tokens.length - 1 && !W.half.test(tokens[i + 1]) && !W.half.test(tokens[i + 2] || "") ? i : -1).filter(i => i > 0);
  if (!cuts.length || whole.do && whole.do[0].act === "run") return whole;
  const out = [];
  let from = 0, last = null;
  for (const c of [...cuts, tokens.length]) {
    const r = hcPart(tokens.slice(from, c), W, items, last);
    if (!r.do) return whole.do || whole.ask ? whole : r;
    out.push(...r.do);
    last = r.next || last;
    from = c + 1;
  }
  return {do: out.filter((x, i) => out.findIndex(y => y.k === x.k && y.act === x.act) === i)};
}

function hcParse(texts, lang, items) {
  const W = hcWords[lang];
  let bad = null, ask = null;
  for (const text of W ? texts : []) {
    const r = hcOne(text, W, items);
    if (r.do) return {do: r.do, text};
    if (r.ask) ask = ask || {ask: r.ask, text};
    if (r.no === "locked") return {no: "locked", text};
    bad = bad || {no: r.no, text};
  }
  return ask || bad || {no: "what", text: texts[0] || ""};
}
