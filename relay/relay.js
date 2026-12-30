// Push relay for the Housecontrol app: wakes phones through Firebase Cloud Messaging.
//
// A phone can be woken only with the private key of the Firebase project the app is built with. That key cannot be a part of
// a public backend, so the author of the app runs this small server and every Housecontrol backend asks it. It gets only the
// push addresses of the phones, never the text of a notification: the app picks that up straight from its own backend.
//
// Works with standard web APIs only (fetch, WebCrypto), so it runs in Node (server.js) and in any service for small functions.

const LIMITS = {body: 16384, tokens: 20, perTokenHour: 60, perTokenDay: 500, perClientHour: 600};
const TOKEN = /^[A-Za-z0-9_:-]{20,400}$/;
const HOUR = 3600e3;

const b64url = data => btoa(typeof data === "string" ? data : String.fromCharCode(...new Uint8Array(data)))
  .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const answer = (status, body) => new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json", "Cache-Control": "no-store"}});

export function createRelay({account, fetch: http = (...a) => fetch(...a), now = Date.now, log = console.error}) {
  const sa = typeof account === "string" ? JSON.parse(account) : account;
  if (!sa || !sa.project_id || !sa.client_email || !sa.private_key) throw new Error("FIREBASE_SERVICE_ACCOUNT is not a service account key");
  const tokenUrl = sa.token_uri || "https://oauth2.googleapis.com/token";
  let access = null, pending = null;
  const counts = new Map();  // key -> {start, n}; only in memory, good enough against a backend gone wild

  function allowed(key, limit, span) {
    const t = now();
    if (counts.size > 50000) for (const [k, c] of counts) if (t >= c.end) counts.delete(k);
    let c = counts.get(key);
    if (!c || t >= c.end) counts.set(key, c = {end: t + span, n: 0});
    return ++c.n <= limit;
  }

  async function login() {
    const pem = sa.private_key.replace(/-----[^-]+-----|\s/g, "");
    const key = await crypto.subtle.importKey("pkcs8", Uint8Array.from(atob(pem), c => c.charCodeAt(0)),
      {name: "RSASSA-PKCS1-v1_5", hash: "SHA-256"}, false, ["sign"]);
    const iat = Math.floor(now() / 1000);
    const text = b64url(JSON.stringify({alg: "RS256", typ: "JWT"})) + "." + b64url(JSON.stringify({
      iss: sa.client_email, scope: "https://www.googleapis.com/auth/firebase.messaging", aud: tokenUrl, iat, exp: iat + 3600}));
    const jwt = text + "." + b64url(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(text)));
    const r = await http(tokenUrl, {method: "POST", headers: {"Content-Type": "application/x-www-form-urlencoded"},
      body: new URLSearchParams({grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer", assertion: jwt}).toString()});
    if (!r.ok) throw new Error(`Google sign-in: ${r.status}`);
    const j = await r.json();
    access = {token: j.access_token, until: now() + (j.expires_in - 300) * 1000};
  }

  async function bearer() {
    if (!access || now() >= access.until) await (pending ||= login().finally(() => { pending = null; }));
    return access.token;
  }

  /** "ok", "gone" (the address does not exist any more) or "failed" */
  async function wake(token, calm) {
    const r = await http(`https://fcm.googleapis.com/v1/projects/${sa.project_id}/messages:send`, {method: "POST",
      headers: {Authorization: `Bearer ${await bearer()}`, "Content-Type": "application/json"},
      // only "there is something new"; one waiting wake-up is enough. calm: only a widget is to be painted again, it need not wake a sleeping phone
      body: JSON.stringify({message: {token, data: {n: "1"}, android: calm ? {priority: "normal", ttl: "3600s", collapse_key: "w"} : {priority: "high", ttl: "86400s", collapse_key: "n"}}})});
    if (r.ok) return "ok";
    const e = await r.json().catch(() => ({}));
    const code = ((e.error || {}).details || []).map(d => d.errorCode).find(Boolean) || (e.error || {}).status || "";
    if (r.status === 401) access = null;
    if (code === "UNREGISTERED" || code === "SENDER_ID_MISMATCH") return "gone";
    log(`FCM ${r.status} ${code}`);
    return "failed";
  }

  return async function handle(request, client = "") {
    const path = new URL(request.url).pathname;
    if (path === "/health") return answer(200, {ok: true});
    if (path !== "/v1/push") return answer(404, {error: "not found"});
    if (request.method !== "POST") return answer(405, {error: "POST only"});
    if (client && !allowed("c:" + client, LIMITS.perClientHour, HOUR)) return answer(429, {error: "too many requests"});
    let tokens, calm;
    try {
      const text = await request.text();
      if (text.length > LIMITS.body) return answer(413, {error: "too large"});
      const body = JSON.parse(text);
      tokens = [...new Set(body.tokens)];
      calm = body.calm === true;
    } catch {
      return answer(400, {error: "expected {\"tokens\": [...]}"});
    }
    if (!tokens.length || tokens.length > LIMITS.tokens || !tokens.every(t => typeof t === "string" && TOKEN.test(t))) return answer(400, {error: "invalid tokens"});
    const out = {ok: 0, gone: [], limited: 0, failed: 0};
    await Promise.all(tokens.map(async t => {
      if (!allowed("h:" + t, LIMITS.perTokenHour, HOUR) || !allowed("d:" + t, LIMITS.perTokenDay, 24 * HOUR)) return void out.limited++;
      const r = await wake(t, calm).catch(e => { log(String(e.message || e)); return "failed"; });
      if (r === "gone") out.gone.push(t); else out[r]++;
    }));
    return answer(out.failed && !out.ok && !out.gone.length ? 502 : 200, out);
  };
}
