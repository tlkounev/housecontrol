// The only thing a plugin gets: definePlugin() and the object hc. Documented in plugins/README.md.
(() => {
  const post = globalThis.__post, native = globalThis.__crypto;
  delete globalThis.__post; delete globalThis.__crypto;
  const waiting = new Map();
  let seq = 0, plugin = null;
  const send = o => post(JSON.stringify(o));
  const ask = (op, arg) => new Promise((resolve, reject) => {
    const id = ++seq;
    waiting.set(id, {resolve, reject});
    send({t: "req", id, op, arg});
  });
  const tell = (op, arg) => send({t: "tell", op, arg});
  const HEX = [...Array(256)].map((_, i) => i.toString(16).padStart(2, "0"));
  const toHex = b => { let s = ""; for (const x of b) s += HEX[x & 255]; return s; };
  const fromHex = h => { const b = new Uint8Array(h.length >> 1); for (let i = 0; i < b.length; i++) b[i] = parseInt(h.substr(i * 2, 2), 16); return b; };
  const utf8 = s => {
    const e = encodeURIComponent(String(s)), out = [];
    for (let i = 0; i < e.length; i++) if (e[i] === "%") { out.push(parseInt(e.substr(i + 1, 2), 16)); i += 2; } else out.push(e.charCodeAt(i));
    return Uint8Array.from(out);
  };
  const text = b => {
    let s = ""; for (const x of b) s += "%" + HEX[x];
    try { return decodeURIComponent(s); } catch (e) { s = ""; for (const x of b) s += String.fromCharCode(x); return s; }
  };
  const bytes = x => typeof x === "string" ? utf8(x) : x;
  const concat = (...a) => {
    a = a.map(bytes);
    const out = new Uint8Array(a.reduce((n, x) => n + x.length, 0)); let p = 0;
    for (const x of a) { out.set(x, p); p += x.length; }
    return out;
  };
  const B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  const base64 = b => {
    b = bytes(b); let s = "";
    for (let i = 0; i < b.length; i += 3) {
      const n = b[i] << 16 | (b[i + 1] || 0) << 8 | (b[i + 2] || 0);
      s += B64[n >> 18] + B64[n >> 12 & 63] + (i + 1 < b.length ? B64[n >> 6 & 63] : "=") + (i + 2 < b.length ? B64[n & 63] : "=");
    }
    return s;
  };
  const fromBase64 = s => {
    const out = []; let n = 0, k = 0;
    for (const c of String(s)) { const v = B64.indexOf(c); if (v < 0) continue; n = (n << 6 | v) & 0xffffff; k += 6; if (k >= 8) { k -= 8; out.push(n >> k & 255); } }
    return Uint8Array.from(out);
  };
  const crypto = (op, ...a) => {
    const r = native(op, ...a);
    if (r[0] === "!") throw new Error(op + ": " + r.slice(1));
    return fromHex(r);
  };
  const hash = op => data => crypto(op, toHex(bytes(data)));
  const hmac = op => (key, data) => crypto("hmac-" + op, toHex(bytes(data)), toHex(bytes(key)));
  globalThis.hc = Object.freeze({
    api: 1,
    async http(o) {
      const r = await ask("http", {method: o.method || "GET", url: String(o.url), headers: o.headers || {}, timeout: o.timeout || 10000,
        body: o.body == null ? "" : toHex(bytes(o.body))});
      const body = fromHex(r.body);
      return {status: r.status, headers: r.headers, body, text: () => text(body), json: () => JSON.parse(text(body))};
    },
    tcp: Object.freeze({connect: async o => {
      const id = await ask("tcp.open", {host: String(o.host), port: Number(o.port), timeout: o.timeout || 5000});
      return Object.freeze({
        write: data => ask("tcp.write", {id, data: toHex(bytes(data))}),
        read: async timeout => fromHex(await ask("tcp.read", {id, timeout: timeout || 5000})),
        close: () => ask("tcp.close", {id}),
      });
    }}),
    sleep: ms => ask("sleep", {ms: Number(ms) || 0}),
    mqtt: Object.freeze({publish: (topic, payload, o) => ask("mqtt", {topic: String(topic), retain: !!(o && o.retain),
      payload: typeof payload === "string" ? payload : JSON.stringify(payload)})}),
    acs: Object.freeze({update: (id, state) => tell("acs.update", {id, state}), online: (id, online) => tell("acs.online", {id, online: !!online})}),
    sensors: Object.freeze({replace: list => tell("sensors.replace", list), update: (name, values) => tell("sensors.update", {name, values})}),
    plugs: Object.freeze({replace: list => tell("plugs.replace", list), update: (uid, values) => tell("plugs.update", {uid, values})}),
    lights: Object.freeze({replace: list => tell("lights.replace", list), update: (uid, values) => tell("lights.update", {uid, values})}),
    gates: Object.freeze({replace: list => tell("gates.replace", list), update: (uid, values) => tell("gates.update", {uid, values})}),
    locks: Object.freeze({replace: list => tell("locks.replace", list), update: (uid, values) => tell("locks.update", {uid, values})}),
    things: Object.freeze({replace: (kind, list) => tell("things.replace", {kind, list}), update: (kind, uid, values) => tell("things.update", {kind, uid, values})}),
    remotes: Object.freeze({replace: list => tell("remotes.replace", list), press: (uid, button) => tell("remotes.press", {uid, button}),
      event: (uid, key, gesture) => tell("remotes.press", {uid, key, gesture})}),
    pairing: Object.freeze({status: o => tell("pairing.status", o), event: o => tell("pairing.event", o)}),
    status: (ok, text) => tell("status", {ok: !!ok, text: String(text || "")}),
    log: (...a) => send({t: "log", msg: a.map(x => typeof x === "string" ? x : JSON.stringify(x)).join(" ").slice(0, 500)}),
    bytes: utf8, text, concat, toHex, fromHex, base64, fromBase64,
    random: n => crypto("random", String(n)),
    md5: hash("md5"), sha1: hash("sha1"), sha256: hash("sha256"), sha512: hash("sha512"),
    hmacSha1: hmac("sha1"), hmacSha256: hmac("sha256"),
    aesCbcEncrypt: (key, iv, data) => crypto("aes-cbc-encrypt", toHex(bytes(data)), toHex(key), toHex(iv)),
    aesCbcDecrypt: (key, iv, data) => crypto("aes-cbc-decrypt", toHex(data), toHex(key), toHex(iv)),
    aesEcbEncrypt: (key, data) => crypto("aes-ecb-encrypt", toHex(bytes(data)), toHex(key)),
    aesEcbDecrypt: (key, data) => crypto("aes-ecb-decrypt", toHex(data), toHex(key)),
    aesGcmEncrypt: (key, iv, data, aad) => crypto("aes-gcm-encrypt", toHex(bytes(data)), toHex(key), toHex(iv), toHex(bytes(aad || ""))),
    aesGcmDecrypt: (key, iv, data, aad) => crypto("aes-gcm-decrypt", toHex(data), toHex(key), toHex(iv), toHex(bytes(aad || ""))),
  });
  globalThis.definePlugin = p => { plugin = p; };
  return line => {
    const m = JSON.parse(line);
    if (m.t === "reply") {
      const w = waiting.get(m.id); waiting.delete(m.id);
      if (w) m.ok ? w.resolve(m.value) : w.reject(new Error(m.error));
    } else if (m.t === "event") {
      const [part, fn] = m.fn.split("."), o = plugin && plugin[part];
      if (o && typeof o[fn] === "function") Promise.resolve().then(() => o[fn](...m.args)).catch(e => globalThis.hc.log("chyba:", String(e && e.message || e)));
    } else if (m.t === "call") {
      Promise.resolve().then(() => {
        const [part, fn] = m.fn.split("."), o = plugin && plugin[part];
        if (!o || typeof o[fn] !== "function") throw new Error("plugin neumí " + m.fn);
        return o[fn](...m.args);
      }).then(value => send({t: "done", id: m.id, ok: true, value: value === undefined ? null : value}))
        .catch(e => send({t: "done", id: m.id, ok: false, error: String(e && e.message || e || "došla paměť").slice(0, 500)}));
    }
  };
})()
