import asyncio
import hashlib
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.discovery import ModuleAuth
from app.firmware import fw_tuple, push_to_module


def test_fw_tuple():
    assert fw_tuple("0.1.10") > fw_tuple("0.1.9") >= (0, 1, 9)
    assert fw_tuple("dev-abc") == fw_tuple(None) == (0, 0, 0)


def fake_module(mode: str, password: str = "pw"):
    """A module web server like ESP8266WebServer: Digest (firmware 0.1.17+) or Basic (older)."""
    got = {"posts": 0}
    nonce, opaque, realm = "abc123", "op456", "SLWF"

    def md5(x: str) -> str:
        return hashlib.md5(x.encode()).hexdigest()

    class H(BaseHTTPRequestHandler):
        def authed(self, method: str) -> bool:
            a = self.headers.get("Authorization") or ""
            got["auth"] = a
            if mode == "basic":
                import base64
                return a == "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()
            if not a.startswith("Digest "):
                return False
            p = dict(re.findall(r'(\w+)="?([^",]+)"?', a[7:]))
            h1, h2 = md5(f"admin:{realm}:{password}"), md5(f"{method}:{p.get('uri')}")
            return p.get("nonce") == nonce and p.get("response") == md5(f"{h1}:{nonce}:{p.get('nc')}:{p.get('cnonce')}:auth:{h2}")

        def challenge(self):
            self.send_response(401)
            self.send_header("WWW-Authenticate", f'Basic realm="{realm}"' if mode == "basic" else
                             f'Digest realm="{realm}", qop="auth", nonce="{nonce}", opaque="{opaque}"')
            self.send_header("Content-Length", "0")
            self.end_headers()

        def reply(self, code: int, msg: bytes):
            self.send_response(code)
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

        def do_GET(self):
            if not self.authed("GET"):
                return self.challenge()
            self.reply(200, b"{}")

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got["posts"] += 1
            if not self.authed("POST"):
                return self.challenge()
            got["body"] = body
            ok = b"signed" in body
            self.reply(200 if ok else 400, b"Update Success! Rebooting..." if ok else b"Update error: Signature verification failed")

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, got, f"http://127.0.0.1:{srv.server_address[1]}/update"


def test_push_to_module_digest(tmp_path):
    """N19: the backend logs in with Digest, and the firmware file is sent once (challenge taken before)."""
    srv, got, url = fake_module("digest")
    f = tmp_path / "slwf01pro-0.1.17.bin"
    f.write_bytes(b"\xe9 signed image")
    asyncio.run(push_to_module(f, url, ModuleAuth("admin", "pw")))
    assert b'name="firmware"' in got["body"] and got["auth"].startswith("Digest ") and got["posts"] == 1
    f.write_bytes(b"\xe9 other image")
    try:
        asyncio.run(push_to_module(f, url, ModuleAuth("admin", "pw")))
        raise AssertionError("no error")
    except RuntimeError as e:
        assert "Signature verification failed" in str(e)
    try:
        asyncio.run(push_to_module(f, url, ModuleAuth("admin", "wrong")))
        raise AssertionError("no error")
    except PermissionError:
        pass
    srv.shutdown()


def test_push_to_module_basic_firmware(tmp_path):
    """Firmware before 0.1.17 asks for Basic: still works."""
    srv, got, url = fake_module("basic")
    f = tmp_path / "slwf01pro-0.1.17.bin"
    f.write_bytes(b"\xe9 signed image")
    asyncio.run(push_to_module(f, url, ModuleAuth("admin", "pw")))
    assert got["auth"].startswith("Basic ") and got["posts"] == 1
    srv.shutdown()


def test_digest_nonce_replaced_by_others(monkeypatch):
    """The module has one nonce and every 401 replaces it: parallel requests and another client must not end in 401."""
    import itertools

    import httpx

    from app.discovery import Discovery
    n, state = itertools.count(1), {"nonce": "n0", "steal": 1}

    def handler(req: httpx.Request) -> httpx.Response:
        p = dict(re.findall(r'(\w+)="?([^",]+)"?', req.headers.get("Authorization", "")))
        if p.get("nonce") == state["nonce"]:
            if not state["steal"]:
                return httpx.Response(200, json={})
            state["steal"] -= 1  # a browser got its own 401 meanwhile
        state["nonce"] = f"n{next(n)}"
        return httpx.Response(401, headers={"WWW-Authenticate": f'Digest realm="SLWF", qop="auth", nonce="{state["nonce"]}", opaque="o"'})

    class S:
        data = {"discovery": {"password": "pw"}}

        def save(self):
            pass
    d = Discovery(S())
    real = httpx.AsyncClient
    monkeypatch.setattr(d, "_client", lambda timeout, ip=None, with_auth=True: real(
        auth=d.auth_for(ip, "pw"), transport=httpx.MockTransport(handler)))

    async def go():
        rs = await asyncio.gather(*(d.module_request("10.0.0.2", "GET", "/api/status") for _ in range(5)))
        assert all(r.status_code == 200 for r in rs)
    asyncio.run(go())
