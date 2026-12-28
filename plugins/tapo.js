/* housecontrol-plugin
{
  "api": 1,
  "id": "tapo",
  "name": "Tapo",
  "version": "1.0.1",
  "author": "tlkounev",
  "description": "Wi-Fi zásuvky TP-Link Tapo (P100, P110 a podobné). Ovládají se přímo v domácí síti.",
  "kinds": ["plug"],
  "device_ports": [80],
  "internet_hosts": [],
  "settings": [
    {"key": "username", "label": "E-mail účtu Tapo", "type": "text"},
    {"key": "password", "label": "Heslo účtu Tapo", "type": "secret", "hint": "Stejné jako v aplikaci Tapo. Zásuvka ho vyžaduje i při ovládání doma."}
  ],
  "device": [
    {"key": "host", "label": "IP adresa zásuvky", "type": "host", "hint": "Najdeš ji v aplikaci Tapo v informacích o zařízení. V routeru jí nastav pevnou adresu."}
  ],
  "i18n": {
    "en": {
      "Wi-Fi zásuvky TP-Link Tapo (P100, P110 a podobné). Ovládají se přímo v domácí síti.": "TP-Link Tapo Wi-Fi plugs (P100, P110 and similar). Controlled directly in the home network.",
      "E-mail účtu Tapo": "E-mail of the Tapo account",
      "Heslo účtu Tapo": "Password of the Tapo account",
      "Stejné jako v aplikaci Tapo. Zásuvka ho vyžaduje i při ovládání doma.": "The same as in the Tapo app. The plug wants it even when it is controlled at home.",
      "IP adresa zásuvky": "IP address of the plug",
      "Najdeš ji v aplikaci Tapo v informacích o zařízení. V routeru jí nastav pevnou adresu.": "You find it in the Tapo app in the information about the device. Give it a fixed address in the router.",
      "Zásuvka odpověděla jinak, než plugin čeká (HTTP {0}). V aplikaci Tapo zapni „Kompatibilita s třetími stranami“ a zkus to znovu.": "The plug answered in a way the plugin does not expect (HTTP {0}). Turn on “Third-Party Compatibility” in the Tapo app and try again.",
      "Zásuvka odmítla přihlášení. Zkontroluj e-mail a heslo účtu Tapo, záleží i na velikosti písmen.": "The plug refused the sign-in. Check the e-mail and the password of the Tapo account, upper and lower case matters.",
      "Zásuvka nedokončila přihlášení (HTTP {0})": "The plug did not finish the sign-in (HTTP {0})",
      "Zásuvka vrátila HTTP {0}": "The plug returned HTTP {0}",
      "Odpověď zásuvky má špatný podpis": "The answer of the plug has a wrong signature",
      "Zásuvka ukončila přihlášení": "The plug ended the sign-in",
      "Zásuvka odmítla {0} (chyba {1})": "The plug refused {0} (error {1})",
      "Zařízení": "The device",
      "{0} není jednoduchá zásuvka, plugin ho neumí": "{0} is not a simple plug, the plugin does not support it"
    },
    "sk": {
      "Wi-Fi zásuvky TP-Link Tapo (P100, P110 a podobné). Ovládají se přímo v domácí síti.": "Wi-Fi zásuvky TP-Link Tapo (P100, P110 a podobné). Ovládajú sa priamo v domácej sieti.",
      "E-mail účtu Tapo": "E-mail účtu Tapo",
      "Heslo účtu Tapo": "Heslo účtu Tapo",
      "Stejné jako v aplikaci Tapo. Zásuvka ho vyžaduje i při ovládání doma.": "Rovnaké ako v aplikácii Tapo. Zásuvka ho vyžaduje aj pri ovládaní doma.",
      "IP adresa zásuvky": "IP adresa zásuvky",
      "Najdeš ji v aplikaci Tapo v informacích o zařízení. V routeru jí nastav pevnou adresu.": "Nájdeš ju v aplikácii Tapo v informáciách o zariadení. V routeri jej nastav pevnú adresu.",
      "Zásuvka odpověděla jinak, než plugin čeká (HTTP {0}). V aplikaci Tapo zapni „Kompatibilita s třetími stranami“ a zkus to znovu.": "Zásuvka odpovedala inak, než plugin čaká (HTTP {0}). V aplikácii Tapo zapni „Kompatibilita s tretími stranami“ a skús to znova.",
      "Zásuvka odmítla přihlášení. Zkontroluj e-mail a heslo účtu Tapo, záleží i na velikosti písmen.": "Zásuvka odmietla prihlásenie. Skontroluj e-mail a heslo účtu Tapo, záleží aj na veľkosti písmen.",
      "Zásuvka nedokončila přihlášení (HTTP {0})": "Zásuvka nedokončila prihlásenie (HTTP {0})",
      "Zásuvka vrátila HTTP {0}": "Zásuvka vrátila HTTP {0}",
      "Odpověď zásuvky má špatný podpis": "Odpoveď zásuvky má nesprávny podpis",
      "Zásuvka ukončila přihlášení": "Zásuvka ukončila prihlásenie",
      "Zásuvka odmítla {0} (chyba {1})": "Zásuvka odmietla {0} (chyba {1})",
      "Zařízení": "Zariadenie",
      "{0} není jednoduchá zásuvka, plugin ho neumí": "{0} nie je jednoduchá zásuvka, plugin ho nevie"
    }
  }
}
*/
// Local protocol of Tapo devices: a two-step handshake proves that both sides know the account, then every request is
// AES-encrypted JSON with an increasing number.
"use strict";

const sessions = new Map();  // host -> {key, iv, sig, seq, cookie, until, who}
const queues = new Map();    // host -> last request; the numbers must arrive in order

const same = (a, b) => hc.toHex(a) === hc.toHex(b);
const int32 = n => Uint8Array.from([n >> 24 & 255, n >> 16 & 255, n >> 8 & 255, n & 255]);

function post(host, path, body, cookie) {
  return hc.http({method: "POST", url: `http://${host}/app/${path}`, body, headers: {"Content-Type": "application/octet-stream", ...(cookie ? {Cookie: cookie} : {})}});
}

async function handshake(host, settings) {
  const auth = hc.sha256(hc.concat(hc.sha1(settings.username), hc.sha1(settings.password)));
  const mine = hc.random(16);
  const r = await post(host, "handshake1", mine);
  if (r.status !== 200 || r.body.length !== 48)
    throw new Error(`Zásuvka odpověděla jinak, než plugin čeká (HTTP ${r.status}). V aplikaci Tapo zapni „Kompatibilita s třetími stranami“ a zkus to znovu.`);
  const theirs = r.body.slice(0, 16);
  if (!same(hc.sha256(hc.concat(mine, theirs, auth)), r.body.slice(16)))
    throw new Error("Zásuvka odmítla přihlášení. Zkontroluj e-mail a heslo účtu Tapo, záleží i na velikosti písmen.");
  const set = r.headers["set-cookie"] || "", id = /TP_SESSIONID=[^;,\s]+/.exec(set), ttl = /TIMEOUT=(\d+)/.exec(set);
  const cookie = id ? id[0] : "";
  const ok = await post(host, "handshake2", hc.sha256(hc.concat(theirs, mine, auth)), cookie);
  if (ok.status !== 200) throw new Error(`Zásuvka nedokončila přihlášení (HTTP ${ok.status})`);
  const derive = label => hc.sha256(hc.concat(label, mine, theirs, auth));
  const iv = derive("iv");
  return {key: derive("lsk").slice(0, 16), iv: iv.slice(0, 12), sig: derive("ldk").slice(0, 28), cookie,
    seq: iv[28] << 24 | iv[29] << 16 | iv[30] << 8 | iv[31], who: settings.username + "\n" + settings.password,
    until: Date.now() + Math.max(60, (ttl ? +ttl[1] : 86400) - 1200) * 1000};
}

async function exchange(host, settings, request) {
  for (let attempt = 1; ; attempt++) {
    let s = sessions.get(host);
    if (!s || s.until < Date.now() || s.who !== settings.username + "\n" + settings.password) {
      s = await handshake(host, settings);
      sessions.set(host, s);
    }
    try {
      s.seq = s.seq + 1 | 0;
      const nr = int32(s.seq), iv = hc.concat(s.iv, nr);
      const data = hc.aesCbcEncrypt(s.key, iv, JSON.stringify(request));
      const r = await post(host, "request?seq=" + s.seq, hc.concat(hc.sha256(hc.concat(s.sig, nr, data)), data), s.cookie);
      if (r.status !== 200) throw new Error(`Zásuvka vrátila HTTP ${r.status}`);
      const body = r.body.slice(32);
      if (!same(hc.sha256(hc.concat(s.sig, nr, body)), r.body.slice(0, 32))) throw new Error("Odpověď zásuvky má špatný podpis");
      const answer = JSON.parse(hc.text(hc.aesCbcDecrypt(s.key, iv, body)));
      if (answer.error_code === 9999) throw new Error("Zásuvka ukončila přihlášení");
      return answer;
    } catch (e) {
      sessions.delete(host);  // sign in again once, the plug may have restarted
      if (attempt === 2) throw e;
    }
  }
}

async function command(ctx, method, params, optional) {
  const host = ctx.device.host, before = queues.get(host) || Promise.resolve();
  const mine = before.catch(() => {}).then(() => exchange(host, ctx.settings, params ? {method, params} : {method}));
  queues.set(host, mine);
  const r = await mine;
  if (r.error_code !== 0) {
    if (optional) return null;
    throw new Error(`Zásuvka odmítla ${method} (chyba ${r.error_code})`);
  }
  return r.result || {};
}

async function read(ctx) {
  const i = await command(ctx, "get_device_info");
  if (typeof i.device_on !== "boolean") throw new Error(`${i.model || "Zařízení"} není jednoduchá zásuvka, plugin ho neumí`);
  const off = await command(ctx, "get_auto_off_config", null, true);
  return {on: i.device_on, auto_off: !!off, off, model: i.model, name: i.nickname ? hc.text(hc.fromBase64(i.nickname)) : "",
    remain: i.auto_off_status === "on" ? i.auto_off_remain_time : null};
}

definePlugin({
  plug: {
    async state(ctx) {
      const {off, ...state} = await read(ctx);
      return state;
    },
    // auto_off: minutes after which the plug must switch itself off when it hears nothing more, null = never
    async set(ctx, on, {auto_off}) {
      const {off, ...state} = await read(ctx);
      const want = auto_off != null;
      if (off && (off.enable !== want || (want && off.delay_min !== auto_off)))
        await command(ctx, "set_auto_off_config", {enable: want, delay_min: want ? auto_off : off.delay_min || 120});
      if (state.on !== on) {
        await command(ctx, "set_device_info", {device_on: on});
        state.remain = on && want && off ? auto_off * 60 : null;
      }
      return {...state, on};
    },
  },
});
