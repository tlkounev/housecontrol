/* housecontrol-plugin
{
  "api": 1,
  "id": "tapo",
  "name": "Tapo",
  "version": "1.0.0",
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
  ]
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
