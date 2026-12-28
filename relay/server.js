// The relay as a small Node server without dependencies.
import {readFileSync} from "node:fs";
import {createServer} from "node:http";
import {createRelay} from "./relay.js";

const account = process.env.FIREBASE_SERVICE_ACCOUNT || readFileSync(process.env.FIREBASE_SERVICE_ACCOUNT_FILE || "/run/secrets/firebase.json", "utf8");
const relay = createRelay({account});
const header = (process.env.CLIENT_IP_HEADER || "").toLowerCase();  // set only behind a reverse proxy that always sends it

createServer(async (req, res) => {
  try {
    const chunks = [];
    let size = 0;
    for await (const c of req) {
      if ((size += c.length) > 65536) { res.writeHead(413).end(); return req.destroy(); }
      chunks.push(c);
    }
    const body = ["GET", "HEAD"].includes(req.method) ? undefined : Buffer.concat(chunks);
    const r = await relay(new Request(`http://relay${req.url}`, {method: req.method, body}), (header && req.headers[header]) || req.socket.remoteAddress);
    res.writeHead(r.status, Object.fromEntries(r.headers)).end(await r.text());
  } catch (e) {
    console.error(e);
    if (!res.headersSent) res.writeHead(500);
    res.end();
  }
}).listen(Number(process.env.PORT || 8080), () => console.log("relay is running"));
