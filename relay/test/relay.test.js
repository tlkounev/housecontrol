import assert from "node:assert/strict";
import {generateKeyPairSync, createVerify} from "node:crypto";
import {test} from "node:test";
import {createRelay} from "../relay.js";

const {privateKey, publicKey} = generateKeyPairSync("rsa", {modulusLength: 2048});
const account = {project_id: "p", client_email: "x@p.iam", private_key: privateKey.export({type: "pkcs8", format: "pem"})};
const T = n => `token_${n}:`.padEnd(40, "a");
const json = (v, status = 200) => new Response(JSON.stringify(v), {status});

function setup(fcm = () => json({name: "m"})) {
  const s = {logins: 0, sent: [], t: 1.8e12};
  const fetch = async (url, o) => {
    if (url === "https://oauth2.googleapis.com/token") {
      s.logins++;
      const jwt = new URLSearchParams(o.body).get("assertion"), [h, p, sig] = jwt.split(".");
      assert.ok(createVerify("RSA-SHA256").update(`${h}.${p}`).verify(publicKey, Buffer.from(sig, "base64url")));
      assert.equal(JSON.parse(Buffer.from(p, "base64url")).iss, "x@p.iam");
      return json({access_token: "at" + s.logins, expires_in: 3600});
    }
    assert.equal(url, "https://fcm.googleapis.com/v1/projects/p/messages:send");
    s.sent.push({auth: o.headers.Authorization, ...JSON.parse(o.body).message});
    return fcm(JSON.parse(o.body).message.token);
  };
  s.relay = createRelay({account: JSON.stringify(account), fetch, now: () => s.t, log: () => {}});
  s.push = async (body, client) => {
    const r = await s.relay(new Request("http://r/v1/push", {method: "POST", body: typeof body === "string" ? body : JSON.stringify(body)}), client);
    return [r.status, await r.json()];
  };
  return s;
}

test("wakes phones, signs in once, says nothing about the content", async () => {
  const s = setup();
  assert.deepEqual(await s.push({tokens: [T(1), T(2), T(1)]}), [200, {ok: 2, gone: [], limited: 0, failed: 0}]);
  assert.equal(s.logins, 1);
  assert.deepEqual(s.sent[0].data, {n: "1"});
  assert.equal(s.sent[0].android.priority, "high");
  await s.push({tokens: [T(1)], calm: true});  // only a widget is to be painted again
  assert.equal(s.sent.at(-1).android.priority, "normal");
  s.t += 3600e3;
  await s.push({tokens: [T(1)]});
  assert.equal(s.logins, 2);
  assert.equal(s.sent.at(-1).auth, "Bearer at2");
});

test("reports addresses that do not exist and failures", async () => {
  const s = setup(t => t === T(1) ? json({error: {status: "NOT_FOUND", details: [{errorCode: "UNREGISTERED"}]}}, 404) : json({error: {status: "INTERNAL"}}, 500));
  assert.deepEqual(await s.push({tokens: [T(1)]}), [200, {ok: 0, gone: [T(1)], limited: 0, failed: 0}]);
  assert.equal((await s.push({tokens: [T(2)]}))[0], 502);
});

test("refuses nonsense", async () => {
  const s = setup();
  for (const b of ["", "{}", "[]", {tokens: []}, {tokens: ["x"]}, {tokens: "abc"}, {tokens: [1]}, {tokens: Array.from({length: 21}, (_, i) => T(i))}])
    assert.equal((await s.push(b))[0], 400);
  assert.equal((await s.push("x".repeat(20000)))[0], 413);
  assert.equal((await s.relay(new Request("http://r/other"))).status, 404);
  assert.equal((await s.relay(new Request("http://r/v1/push"))).status, 405);
  assert.equal(s.sent.length, 0);
});

test("limits", async () => {
  const s = setup();
  for (let i = 0; i < 60; i++) assert.equal((await s.push({tokens: [T(1)]}))[1].ok, 1);
  assert.equal((await s.push({tokens: [T(1)]}))[1].limited, 1);
  s.t += 3600e3;
  assert.equal((await s.push({tokens: [T(1)]}))[1].ok, 1);
  let last;
  for (let i = 0; i < 601; i++) last = await s.push({tokens: [T(2)]}, "1.2.3.4");
  assert.equal(last[0], 429);
});
