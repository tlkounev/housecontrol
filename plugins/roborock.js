/* housecontrol-plugin
{
  "api": 1,
  "id": "roborock",
  "name": "Roborock",
  "version": "1.1.1",
  "author": "tlkounev",
  "description": "Robotické vysavače Roborock přidané v aplikaci Roborock. Ovládají se přímo v domácí síti, internet je potřeba jen při přidání.",
  "kinds": ["vacuum"],
  "device_ports": [58867],
  "internet_hosts": ["euiot.roborock.com", "usiot.roborock.com", "cniot.roborock.com", "ruiot.roborock.com",
    "api-eu.roborock.com", "api-us.roborock.com", "api-cn.roborock.com", "api-ru.roborock.com"],
  "login": "E-mail účtu Roborock",
  "device": [
    {"key": "host", "label": "IP adresa vysavače", "type": "host", "hint": "V routeru mu nastav pevnou adresu."}
  ],
  "i18n": {
    "en": {
      "Robotické vysavače Roborock přidané v aplikaci Roborock. Ovládají se přímo v domácí síti, internet je potřeba jen při přidání.": "Roborock robotic vacuum cleaners added in the Roborock app. Controlled directly in the home network, the internet is needed only while adding.",
      "E-mail účtu Roborock": "E-mail of the Roborock account",
      "IP adresa vysavače": "IP address of the vacuum cleaner",
      "V routeru mu nastav pevnou adresu.": "Give it a fixed address in the router.",
      "Zařízení odpovídá jinak než vysavač Roborock": "The device answers differently than a Roborock vacuum cleaner",
      "Vysavač ukončil spojení": "The vacuum cleaner ended the connection",
      "Vysavač na tomhle spojení neodpověděl": "The vacuum cleaner did not answer on this connection",
      "Vysavač příkaz odmítl ({0})": "The vacuum cleaner refused the command ({0})",
      "Tenhle vysavač příkaz nezná": "This vacuum cleaner does not know the command",
      "Klíč vysavače neplatí. Přihlas se znovu k účtu Roborock.": "The key of the vacuum cleaner is not valid. Sign in to the Roborock account again.",
      "Vysavač na příkaz neodpověděl (protokol {0}, přišlo: {1})": "The vacuum cleaner did not answer the command (protocol {0}, received: {1})",
      "Vysavač nemá klíč. Přihlas se k účtu Roborock.": "The vacuum cleaner has no key. Sign in to the Roborock account.",
      "Startuje": "Starting",
      "Mimo dok": "Out of the dock",
      "Připraven": "Ready",
      "Ovládán z aplikace": "Controlled from the app",
      "Uklízí": "Cleaning",
      "Vrací se do doku": "Returning to the dock",
      "Ruční ovládání": "Manual control",
      "Nabíjí se": "Charging",
      "Potíž s nabíjením": "Charging problem",
      "Pozastaven": "Paused",
      "Uklízí místo": "Cleaning a spot",
      "Porucha": "Fault",
      "Vypíná se": "Shutting down",
      "Aktualizuje se": "Updating",
      "Najíždí do doku": "Docking",
      "Jede na místo": "Going to a place",
      "Uklízí zónu": "Cleaning a zone",
      "Uklízí místnosti": "Cleaning rooms",
      "Vysypává prach": "Emptying the dust",
      "Myje mop": "Washing the mop",
      "Jede umýt mop": "Going to wash the mop",
      "Mapuje": "Mapping",
      "Nabitý": "Charged",
      "Není dostupný": "Not available",
      "Zamčený": "Locked",
      "Zakrytý laserový senzor": "Laser sensor covered",
      "Zaseknutý nárazník": "Bumper stuck",
      "Kola jsou ve vzduchu": "Wheels are in the air",
      "Senzor schodů je špinavý nebo zakrytý": "The cliff sensor is dirty or covered",
      "Zaseknutý hlavní kartáč": "Main brush stuck",
      "Zaseknutý boční kartáč": "Side brush stuck",
      "Zaseknutá kola": "Wheels stuck",
      "Vysavač uvízl": "The vacuum cleaner is stuck",
      "Chybí nádoba na prach": "The dust bin is missing",
      "Filtr je mokrý nebo ucpaný": "The filter is wet or clogged",
      "Silné magnetické pole": "Strong magnetic field",
      "Slabá baterie": "Low battery",
      "Porucha baterie": "Battery fault",
      "Špinavý boční senzor": "Side sensor dirty",
      "Vysavač stojí šikmo": "The vacuum cleaner is tilted",
      "Porucha bočního kartáče": "Side brush fault",
      "Porucha ventilátoru": "Fan fault",
      "Dok není v zásuvce": "The dock is not plugged in",
      "Zaseknutý svislý nárazník": "Vertical bumper stuck",
      "Nenašel signál doku": "The signal of the dock was not found",
      "Nepodařilo se vrátit do doku": "Returning to the dock failed",
      "Stojí v zakázané zóně": "Standing in a no-go zone",
      "Porucha bočního senzoru": "Side sensor fault",
      "Zaseknutý mop": "Mop stuck",
      "Stojí na koberci": "Standing on a carpet",
      "Ucpaný filtr": "Filter clogged",
      "Stojí u virtuální zdi": "Standing at a virtual wall",
      "Vnitřní chyba": "Internal error",
      "Ucpané odsávání doku": "Suction of the dock clogged",
      "Dok má špatné napětí": "The dock has a wrong voltage",
      "Tichý": "Quiet",
      "Vyvážený": "Balanced",
      "Turbo": "Turbo",
      "Max": "Max",
      "Vypnuto": "Off",
      "Málo": "Low",
      "Středně": "Medium",
      "Hodně": "High",
      "Vysavač nevrátil svůj stav": "The vacuum cleaner did not return its state",
      "Stav {0}": "State {0}",
      "Chyba {0}": "Error {0}",
      "E-mail nemá správný tvar": "The e-mail has a wrong form",
      "Účet s tímhle e-mailem Roborock nezná": "Roborock does not know an account with this e-mail",
      "Kód neplatí. Zkontroluj ho, nebo si nech poslat nový.": "The code is not valid. Check it, or have a new one sent.",
      "V aplikaci Roborock nejdřív potvrď podmínky. Účet Mi Home tu použít nejde.": "First accept the terms in the Roborock app. A Mi Home account cannot be used here.",
      "V aplikaci Roborock nejdřív potvrď podmínky.": "First accept the terms in the Roborock app.",
      "Kódů bylo vyžádáno moc. Zkus to později.": "Too many codes were requested. Try again later.",
      "Server Roborock odpověděl jinak, než plugin čeká (HTTP {0})": "The Roborock server answered in a way the plugin does not expect (HTTP {0})",
      "Server Roborock požadavek odmítl: {0} ({1})": "The Roborock server refused the request: {0} ({1})",
      "Server Roborock nevrátil seznam zařízení": "The Roborock server did not return the list of devices",
      "Zařízení v účtu plugin neumí: {0}": "The plugin does not support the devices in the account: {0}",
      "V účtu není žádné zařízení": "There is no device in the account"
    },
    "sk": {
      "Robotické vysavače Roborock přidané v aplikaci Roborock. Ovládají se přímo v domácí síti, internet je potřeba jen při přidání.": "Robotické vysávače Roborock pridané v aplikácii Roborock. Ovládajú sa priamo v domácej sieti, internet je potrebný len pri pridaní.",
      "E-mail účtu Roborock": "E-mail účtu Roborock",
      "IP adresa vysavače": "IP adresa vysávača",
      "V routeru mu nastav pevnou adresu.": "V routeri mu nastav pevnú adresu.",
      "Zařízení odpovídá jinak než vysavač Roborock": "Zariadenie odpovedá inak než vysávač Roborock",
      "Vysavač ukončil spojení": "Vysávač ukončil spojenie",
      "Vysavač na tomhle spojení neodpověděl": "Vysávač na tomto spojení neodpovedal",
      "Vysavač příkaz odmítl ({0})": "Vysávač príkaz odmietol ({0})",
      "Tenhle vysavač příkaz nezná": "Tento vysávač príkaz nepozná",
      "Klíč vysavače neplatí. Přihlas se znovu k účtu Roborock.": "Kľúč vysávača neplatí. Prihlás sa znova k účtu Roborock.",
      "Vysavač na příkaz neodpověděl (protokol {0}, přišlo: {1})": "Vysávač na príkaz neodpovedal (protokol {0}, prišlo: {1})",
      "Vysavač nemá klíč. Přihlas se k účtu Roborock.": "Vysávač nemá kľúč. Prihlás sa k účtu Roborock.",
      "Startuje": "Štartuje",
      "Mimo dok": "Mimo doku",
      "Připraven": "Pripravený",
      "Ovládán z aplikace": "Ovládaný z aplikácie",
      "Uklízí": "Upratuje",
      "Vrací se do doku": "Vracia sa do doku",
      "Ruční ovládání": "Ručné ovládanie",
      "Nabíjí se": "Nabíja sa",
      "Potíž s nabíjením": "Problém s nabíjaním",
      "Pozastaven": "Pozastavený",
      "Uklízí místo": "Upratuje miesto",
      "Porucha": "Porucha",
      "Vypíná se": "Vypína sa",
      "Aktualizuje se": "Aktualizuje sa",
      "Najíždí do doku": "Vchádza do doku",
      "Jede na místo": "Ide na miesto",
      "Uklízí zónu": "Upratuje zónu",
      "Uklízí místnosti": "Upratuje miestnosti",
      "Vysypává prach": "Vysypáva prach",
      "Myje mop": "Umýva mop",
      "Jede umýt mop": "Ide umyť mop",
      "Mapuje": "Mapuje",
      "Nabitý": "Nabitý",
      "Není dostupný": "Nie je dostupný",
      "Zamčený": "Zamknutý",
      "Zakrytý laserový senzor": "Zakrytý laserový senzor",
      "Zaseknutý nárazník": "Zaseknutý nárazník",
      "Kola jsou ve vzduchu": "Kolesá sú vo vzduchu",
      "Senzor schodů je špinavý nebo zakrytý": "Senzor schodov je špinavý alebo zakrytý",
      "Zaseknutý hlavní kartáč": "Zaseknutá hlavná kefa",
      "Zaseknutý boční kartáč": "Zaseknutá bočná kefa",
      "Zaseknutá kola": "Zaseknuté kolesá",
      "Vysavač uvízl": "Vysávač uviazol",
      "Chybí nádoba na prach": "Chýba nádoba na prach",
      "Filtr je mokrý nebo ucpaný": "Filter je mokrý alebo upchatý",
      "Silné magnetické pole": "Silné magnetické pole",
      "Slabá baterie": "Slabá batéria",
      "Porucha baterie": "Porucha batérie",
      "Špinavý boční senzor": "Špinavý bočný senzor",
      "Vysavač stojí šikmo": "Vysávač stojí šikmo",
      "Porucha bočního kartáče": "Porucha bočnej kefy",
      "Porucha ventilátoru": "Porucha ventilátora",
      "Dok není v zásuvce": "Dok nie je v zásuvke",
      "Zaseknutý svislý nárazník": "Zaseknutý zvislý nárazník",
      "Nenašel signál doku": "Nenašiel signál doku",
      "Nepodařilo se vrátit do doku": "Nepodarilo sa vrátiť do doku",
      "Stojí v zakázané zóně": "Stojí v zakázanej zóne",
      "Porucha bočního senzoru": "Porucha bočného senzora",
      "Zaseknutý mop": "Zaseknutý mop",
      "Stojí na koberci": "Stojí na koberci",
      "Ucpaný filtr": "Upchatý filter",
      "Stojí u virtuální zdi": "Stojí pri virtuálnej stene",
      "Vnitřní chyba": "Vnútorná chyba",
      "Ucpané odsávání doku": "Upchaté odsávanie doku",
      "Dok má špatné napětí": "Dok má nesprávne napätie",
      "Tichý": "Tichý",
      "Vyvážený": "Vyvážený",
      "Turbo": "Turbo",
      "Max": "Max",
      "Vypnuto": "Vypnuté",
      "Málo": "Málo",
      "Středně": "Stredne",
      "Hodně": "Veľa",
      "Vysavač nevrátil svůj stav": "Vysávač nevrátil svoj stav",
      "Stav {0}": "Stav {0}",
      "Chyba {0}": "Chyba {0}",
      "E-mail nemá správný tvar": "E-mail nemá správny tvar",
      "Účet s tímhle e-mailem Roborock nezná": "Účet s týmto e-mailom Roborock nepozná",
      "Kód neplatí. Zkontroluj ho, nebo si nech poslat nový.": "Kód neplatí. Skontroluj ho, alebo si daj poslať nový.",
      "V aplikaci Roborock nejdřív potvrď podmínky. Účet Mi Home tu použít nejde.": "V aplikácii Roborock najprv potvrď podmienky. Účet Mi Home sa tu použiť nedá.",
      "V aplikaci Roborock nejdřív potvrď podmínky.": "V aplikácii Roborock najprv potvrď podmienky.",
      "Kódů bylo vyžádáno moc. Zkus to později.": "Kódov bolo vyžiadaných priveľa. Skús to neskôr.",
      "Server Roborock odpověděl jinak, než plugin čeká (HTTP {0})": "Server Roborock odpovedal inak, než plugin čaká (HTTP {0})",
      "Server Roborock požadavek odmítl: {0} ({1})": "Server Roborock požiadavku odmietol: {0} ({1})",
      "Server Roborock nevrátil seznam zařízení": "Server Roborock nevrátil zoznam zariadení",
      "Zařízení v účtu plugin neumí: {0}": "Zariadenia v účte plugin nevie: {0}",
      "V účtu není žádné zařízení": "V účte nie je žiadne zariadenie"
    }
  }
}
*/
// Local protocol "1.0" (and its newer variant "L01") of Roborock vacuum cleaners. The key of a vacuum cleaner is known only to
// the vendor's account, so the administrator signs in once with a code from an e-mail. The protocol is not public; what is here
// follows the documentation in code of python-roborock (Apache-2.0), look there first when something stops working.
"use strict";

const PORT = 58867, SALT = "TXdfu$jyZ#TZHsg4", REGIONS = ["eu", "us", "cn", "ru"].map(r => `https://${r}iot.roborock.com`);
const HELLO = 0, HELLO_ANSWER = 1, REQUEST = 4;

const now = () => Math.floor(Date.now() / 1000);
const u16 = n => [n >> 8 & 255, n & 255], u32 = n => [n >>> 24, n >> 16 & 255, n >> 8 & 255, n & 255];
const get16 = (b, i) => b[i] << 8 | b[i + 1], get32 = (b, i) => (b[i] << 24 | b[i + 1] << 16 | b[i + 2] << 8 | b[i + 3]) >>> 0;
const hex = data => hc.toHex(hc.md5(data));
const number = (from, to) => from + get32(hc.random(4), 0) % (to - from);
const CRC = [...Array(256)].map((_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ n >>> 1 : n >>> 1; return n; });
const crc32 = b => { let c = -1; for (const x of b) c = CRC[(c ^ x) & 255] ^ c >>> 8; return ~c >>> 0; };

// --- messages ---------------------------------------------------------------------------------
const mixed = ts => { const h = ts.toString(16).padStart(8, "0"); return [5, 6, 3, 7, 1, 2, 0, 4].map(i => h[i]).join(""); };

function cipher(s, m) {
  const secret = mixed(m.ts) + s.key + SALT;
  if (s.version === "1.0") {
    const key = hc.md5(secret);
    return {seal: d => hc.aesEcbEncrypt(key, d), open: d => hc.aesEcbDecrypt(key, d)};
  }
  const key = hc.sha256(secret), iv = hc.sha256(Uint8Array.from([...u32(m.seq), ...u32(m.random), ...u32(m.ts)])).slice(0, 12);
  const aad = Uint8Array.from([...u32(m.seq), ...u32(s.mine), ...u32(s.theirs), ...u32(m.random), ...u32(m.ts)]);
  return {seal: d => hc.aesGcmEncrypt(key, iv, d, aad), open: d => hc.aesGcmDecrypt(key, iv, d, aad)};
}

function pack(s, m) {
  let body = hc.concat(s.version, Uint8Array.from([...u32(m.seq), ...u32(m.random), ...u32(m.ts), ...u16(m.type)]));
  if (m.data) {
    const sealed = cipher(s, m).seal(m.data);
    body = hc.concat(body, Uint8Array.from(u16(sealed.length)), sealed);
  }
  return hc.concat(Uint8Array.from(u32(body.length + 4)), body, Uint8Array.from(u32(crc32(body))));
}

// the next message, null when the time is up; what cannot be read is somebody else's business and is left out
async function receive(s, until) {
  for (;;) {
    while (s.buffer.length >= 4) {
      const n = get32(s.buffer, 0);
      if (n > 1 << 20) throw new Error("Zařízení odpovídá jinak než vysavač Roborock");
      if (s.buffer.length < n + 4) break;
      const b = s.buffer.slice(4, n + 4);
      s.buffer = s.buffer.slice(n + 4);
      if (n < 17) continue;
      const m = {version: hc.text(b.slice(0, 3)), seq: get32(b, 3), random: get32(b, 7), ts: get32(b, 11), type: get16(b, 15), data: null};
      const size = n > 23 ? get16(b, 17) : 0;
      if (size && m.version === s.version && 19 + size <= n)
        try { m.data = cipher(s, m).open(b.slice(19, 19 + size)); } catch (e) { m.unreadable = true; }
      return m;
    }
    const left = until - Date.now();
    if (left <= 0) return null;
    let got;
    try { got = await s.socket.read(left); } catch (e) {
      if (until - Date.now() > 100) throw e;  // not the time: the connection broke
      return null;
    }
    if (!got.length) throw new Error("Vysavač ukončil spojení");
    s.buffer = hc.concat(s.buffer, got);
  }
}

// --- connection -------------------------------------------------------------------------------
const sessions = new Map();  // address -> connection, kept open
const spoken = new Map();    // address -> version of the protocol in which it answers
const queues = new Map();    // address -> last request; one at a time

function drop(host) {
  const s = sessions.get(host);
  sessions.delete(host);
  if (s) s.socket.close().catch(() => {});
}

async function open(host, key, versions) {
  // a newer firmware may refuse the older variant, and some close the connection on it
  let refused = null;
  for (const version of versions) {
    const s = {host, key, version, mine: number(10000, 32767), theirs: 0, buffer: new Uint8Array(0), socket: await hc.tcp.connect({host, port: PORT})};
    try {
      await s.socket.write(pack(s, {seq: 1, random: s.mine, ts: now(), type: HELLO}));
      const until = Date.now() + 5000;
      for (let m; (m = await receive(s, until));)
        if (m.type === HELLO_ANSWER && m.version === version) { s.theirs = m.random; return s; }
    } catch (e) { refused = e; }
    s.socket.close().catch(() => {});
  }
  throw refused || new Error("Vysavač na tomhle spojení neodpověděl");
}

async function exchange(ctx, method, params) {
  const {host, key} = ctx.device;
  let versions = ["1.0", "L01"], silent = null;
  if (spoken.get(host) === "L01") versions.reverse();
  for (let attempt = 1; ; attempt++) {
    const came = [];  // type and size of what came instead of the answer
    let s;
    try {
      s = sessions.get(host);
      if (s && s.key !== key) { drop(host); s = null; }
      if (!s) sessions.set(host, s = await open(host, key, versions));
      const id = number(10000, 32767), ts = now();
      const data = JSON.stringify({dps: {101: JSON.stringify({id, method, params})}, t: ts});
      await s.socket.write(pack(s, {seq: number(100000, 999999), random: number(10000, 99999), ts, type: REQUEST, data}));
      const until = Date.now() + 6000;
      let unreadable = false;
      for (let m; (m = await receive(s, until));) {
        unreadable = unreadable || !!m.unreadable;
        if (came.length < 6) came.push(`${m.type}/${m.unreadable ? "?" : m.data ? m.data.length : 0}`);
        if (!m.data) continue;  // 5 = the request has arrived; the answer itself comes as another message, usually 4
        const dps = JSON.parse(hc.text(m.data)).dps || {}, r = dps[102] && JSON.parse(dps[102]);
        if (!r || r.id !== id) continue;
        spoken.set(host, s.version);
        if (r.error) throw Object.assign(new Error(`Vysavač příkaz odmítl (${r.error.message || r.error.code || method})`), {refused: true});
        if (r.result === "unknown_method") throw Object.assign(new Error("Tenhle vysavač příkaz nezná"), {refused: true});
        return r.result;
      }
      silent = s.version;
      throw new Error(unreadable ? "Klíč vysavače neplatí. Přihlas se znovu k účtu Roborock."
        : `Vysavač na příkaz neodpověděl (protokol ${s.version}, přišlo: ${came.join(", ") || "nic"})`);
    } catch (e) {
      if (e.refused) throw e;
      drop(host);  // the vacuum cleaner may have restarted or closed an idle connection: once more with a new one
      if (attempt === 2) throw e;
      // some answer the greeting in both versions but commands only in one
      if (silent) versions = silent === "1.0" ? ["L01", "1.0"] : ["1.0", "L01"];
    }
  }
}

function command(ctx, method, params = []) {
  if (!ctx.device.key) throw new Error("Vysavač nemá klíč. Přihlas se k účtu Roborock.");
  const host = ctx.device.host, mine = (queues.get(host) || Promise.resolve()).catch(() => {}).then(() => exchange(ctx, method, params));
  queues.set(host, mine);
  return mine;
}

// --- state ------------------------------------------------------------------------------------
const STATES = {
  1: ["idle", "Startuje"], 2: ["idle", "Mimo dok"], 3: ["idle", "Připraven"], 4: ["cleaning", "Ovládán z aplikace"], 5: ["cleaning", "Uklízí"],
  6: ["returning", "Vrací se do doku"], 7: ["cleaning", "Ruční ovládání"], 8: ["docked", "Nabíjí se"], 9: ["error", "Potíž s nabíjením"],
  10: ["paused", "Pozastaven"], 11: ["cleaning", "Uklízí místo"], 12: ["error", "Porucha"], 13: ["idle", "Vypíná se"], 14: ["idle", "Aktualizuje se"],
  15: ["returning", "Najíždí do doku"], 16: ["cleaning", "Jede na místo"], 17: ["cleaning", "Uklízí zónu"], 18: ["cleaning", "Uklízí místnosti"],
  22: ["docked", "Vysypává prach"], 23: ["docked", "Myje mop"], 25: ["docked", "Myje mop"], 26: ["returning", "Jede umýt mop"], 29: ["cleaning", "Mapuje"],
  100: ["docked", "Nabitý"], 101: ["error", "Není dostupný"], 103: ["idle", "Zamčený"],
};
const ERRORS = {
  1: "Zakrytý laserový senzor", 2: "Zaseknutý nárazník", 3: "Kola jsou ve vzduchu", 4: "Senzor schodů je špinavý nebo zakrytý", 5: "Zaseknutý hlavní kartáč",
  6: "Zaseknutý boční kartáč", 7: "Zaseknutá kola", 8: "Vysavač uvízl", 9: "Chybí nádoba na prach", 10: "Filtr je mokrý nebo ucpaný",
  11: "Silné magnetické pole", 12: "Slabá baterie", 13: "Potíž s nabíjením", 14: "Porucha baterie", 15: "Špinavý boční senzor", 16: "Vysavač stojí šikmo",
  17: "Porucha bočního kartáče", 18: "Porucha ventilátoru", 19: "Dok není v zásuvce", 21: "Zaseknutý svislý nárazník", 22: "Nenašel signál doku",
  23: "Nepodařilo se vrátit do doku", 24: "Stojí v zakázané zóně", 26: "Porucha bočního senzoru", 27: "Zaseknutý mop", 28: "Stojí na koberci",
  29: "Ucpaný filtr", 30: "Stojí u virtuální zdi", 32: "Vnitřní chyba", 34: "Ucpané odsávání doku", 35: "Dok má špatné napětí",
};
const LEVELS = ["Tichý", "Vyvážený", "Turbo", "Max"], CODES = [101, 102, 103, 104], OLD_CODES = [38, 60, 75, 100];
const WATER = ["Vypnuto", "Málo", "Středně", "Hodně"], WATER_CODES = [200, 201, 202, 203];

async function status(ctx) {
  const r = await command(ctx, "get_status"), s = Array.isArray(r) ? r[0] : r;
  if (!s || typeof s.state !== "number") throw new Error("Vysavač nevrátil svůj stav");
  return s;
}

async function state(ctx) {
  const s = await status(ctx), [state, text] = STATES[s.state] || ["idle", `Stav ${s.state}`];
  const codes = s.fan_power <= 100 ? OLD_CODES : CODES;
  return {state, text, battery: s.battery, error: s.error_code ? ERRORS[s.error_code] || `Chyba ${s.error_code}` : null,
    suction: String(s.fan_power), suctions: codes.map((c, i) => ({value: String(c), name: LEVELS[i]})),
    ...(s.water_box_mode >= 200 ? {mop: String(s.water_box_mode), mops: WATER_CODES.map((c, i) => ({value: String(c), name: WATER[i]}))} : {})};
}

// --- account ----------------------------------------------------------------------------------
const query = o => Object.entries(o).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
const client = user => ({header_clientid: hc.base64(hc.md5(user + "housecontrol"))});
const PROBLEMS = {2003: "E-mail nemá správný tvar", 2008: "Účet s tímhle e-mailem Roborock nezná", 2018: "Kód neplatí. Zkontroluj ho, nebo si nech poslat nový.",
  3006: "V aplikaci Roborock nejdřív potvrď podmínky. Účet Mi Home tu použít nejde.", 3009: "V aplikaci Roborock nejdřív potvrď podmínky.",
  3039: "Účet s tímhle e-mailem Roborock nezná", 9002: "Kódů bylo vyžádáno moc. Zkus to později."};

async function ask(o) {
  const r = await hc.http({timeout: 15000, ...o, headers: {Accept: "*/*", "User-Agent": "housecontrol", ...o.headers}});
  let j;
  try { j = r.json(); } catch (e) { throw new Error(`Server Roborock odpověděl jinak, než plugin čeká (HTTP ${r.status})`); }
  return j;
}
const good = j => {
  if (j.code !== 200) throw new Error(PROBLEMS[j.code] || `Server Roborock požadavek odmítl: ${j.msg} (${j.code})`);
  return j.data;
};
const form = data => ({method: "POST", body: query(data), headers: {"Content-Type": "application/x-www-form-urlencoded"}});

// the server where the account lives
async function region(user, skip = 0) {
  for (let i = skip; i < REGIONS.length; i++) {
    const d = good(await ask({method: "POST", url: `${REGIONS[i]}/api/v1/getUrlByEmail?${query({email: user, needtwostepauth: "false"})}`}));
    if (d && d.url && d.country && d.countrycode) return {url: d.url.replace(/\/+$/, ""), country: d.country, code: d.countrycode, index: i};
  }
  throw new Error(PROBLEMS[2008]);
}
const accounts = new Map();  // e-mail -> server, between the two steps

async function sendCode(user) {
  for (let skip = 0; ;) {
    const a = await region(user, skip), f = form({email: user, type: "login", platform: ""});
    const j = await ask({...f, url: a.url + "/api/v4/email/code/send", headers: {...f.headers, ...client(user), header_clientlang: "en"}});  // without the language: error 1002
    if (j.code === 3030 && a.index + 1 < REGIONS.length) { skip = a.index + 1; continue; }  // another region has the account
    good(j);
    accounts.set(user, a);
    return;
  }
}

async function signIn(user, code) {
  const a = accounts.get(user) || await region(user);
  const ks = [...hc.random(16)].map(x => "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"[x % 62]).join("");
  const k = good(await ask({method: "POST", url: `${a.url}/api/v3/key/sign?${query({s: ks})}`, headers: client(user)})).k;
  let terms = {majorVersion: 14, minorVersion: 0};
  try {
    const t = good(await ask({url: `${a.url}/api/v3/app/agreement/latest?${query({country: a.country})}`, headers: {header_clientlang: "en"}}));
    if (Number.isInteger(t.majorVersion) && Number.isInteger(t.minorVersion)) terms = {majorVersion: t.majorVersion, minorVersion: t.minorVersion};
  } catch (e) { hc.log("verze podmínek:", String(e.message)); }
  const f = form({country: a.country, countryCode: a.code, email: user, code, ...terms});
  const d = good(await ask({...f, url: a.url + "/api/v4/auth/email/login/code", headers: {...f.headers, ...client(user), "x-mercy-ks": ks, "x-mercy-k": k,
    header_clientlang: "en", header_appversion: "4.54.02", header_phonesystem: "iOS", header_phonemodel: "iPhone16,1"}}));
  const home = good(await ask({url: a.url + "/api/v1/getHomeDetail", headers: {...client(user), Authorization: d.token}})).rrHomeId;
  accounts.delete(user);
  return {rriot: d.rriot, home};
}

async function devices({rriot, home}) {
  const path = `/v3/user/homes/${home}`, ts = now(), nonce = hc.base64(hc.random(6)).replace(/\+/g, "-").replace(/\//g, "_");
  const mac = hc.base64(hc.hmacSha256(rriot.h, [rriot.u, rriot.s, nonce, ts, hex(path), "", ""].join(":")));
  const j = await ask({url: rriot.r.a.replace(/\/+$/, "") + path, headers: {Authorization: `Hawk id="${rriot.u}",s="${rriot.s}",ts="${ts}",nonce="${nonce}",mac="${mac}"`}});
  if (!j.success || !j.result) throw new Error("Server Roborock nevrátil seznam zařízení");
  const models = new Map((j.result.products || []).map(p => [p.id, p]));
  const all = [...(j.result.devices || []), ...(j.result.receivedDevices || [])].map(d => ({...d, product: models.get(d.productId) || {}}));
  const known = all.filter(d => d.localKey && /vacuum/.test(d.product.model || "") && (!d.pv || d.pv === "1.0" || d.pv === "L01"));
  if (!known.length) throw new Error(all.length ? `Zařízení v účtu plugin neumí: ${all.map(d => d.product.name || d.name).join(", ")}` : "V účtu není žádné zařízení");
  return known.map(d => ({uid: d.duid, kind: "vacuum", name: d.name, model: d.product.name || d.product.model, secret: {key: d.localKey}}));
}

definePlugin({
  login: {
    start: (ctx, user) => sendCode(user),
    finish: async (ctx, user, code) => devices(await signIn(user, code)),
  },
  vacuum: {
    state,
    async set(ctx, {action, suction, mop}) {
      if (suction) await command(ctx, "set_custom_mode", [Number(suction)]);
      if (mop) await command(ctx, "set_water_box_custom_mode", [Number(mop)]);
      if (action === "start") {
        const s = await status(ctx);  // an interrupted cleaning of zones or rooms goes on, otherwise the whole home
        await command(ctx, {2: "resume_zoned_clean", 3: "resume_segment_clean"}[s.in_cleaning] || "app_start");
      } else if (action) await command(ctx, action === "pause" ? "app_pause" : "app_charge");
      await hc.sleep(1000);
      return state(ctx);
    },
  },
});
