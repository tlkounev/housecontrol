"""Plugins: the closed engine, what connections they get, and the Tapo plugin against a fake plug that encrypts with
python-kasa (an independent implementation of the same protocol)."""
import asyncio
import hashlib
import http.server
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest

import app.plugins as P
from app.plugins import PluginError, Plugins, parse_manifest
from app.plugs import Plugs
from app.store import Store
from app.tapo import TapoPlugs

FOLDER = Path(__file__).resolve().parents[2] / "plugins"
MANIFEST = {"api": 1, "id": "demo", "name": "Demo", "version": "1.0.0", "kinds": ["plug"], "device_ports": [80],
            "device": [{"key": "host", "label": "Adresa", "type": "host"}]}


def source(body: str, **kw) -> str:
    return f"/* housecontrol-plugin {json.dumps({**MANIFEST, **kw})} */\n{body}"


def plug(js: str) -> str:
    return "definePlugin({plug:{async state(c){" + js + "}}})"


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run(js, *hosts) -> state() of a plugin with this body and one device per host."""
    def go(src, *hosts):
        async def main():
            pl = Plugins(Store(tmp_path / "c.json"), tmp_path, "http://127.0.0.1:1/catalog.json")
            try:
                await pl.install(src, "upload")
                for h in hosts:
                    pl.save_device("demo", "plug", h, {"host": h})
                return await pl.call("demo", "plug.state", {"host": hosts[0] if hosts else ""})
            finally:
                await pl.close()
        return asyncio.run(main())
    return go


@pytest.fixture
def loopback_ok(monkeypatch):
    async def resolve(host, port, local):
        return "127.0.0.1"
    monkeypatch.setattr(Plugins, "_resolve", staticmethod(resolve))


def test_engine_has_nothing_but_hc(run):
    names = ["require", "process", "fetch", "std", "os", "XMLHttpRequest", "Deno", "__post", "__crypto", "WebSocket"]
    assert run(source(plug(f"return {json.dumps(names)}.filter(n=>typeof globalThis[n]!=='undefined')"))) == []


def test_endless_loops_and_memory(run, monkeypatch):
    monkeypatch.setattr(P, "BUSY_LIMIT", 1.0)
    for js, why in (("while(1){}", "zacyklil"), ("const f=()=>Promise.resolve().then(f);await f()", "zacyklil|paměť")):
        t = time.time()
        with pytest.raises(PluginError, match=why):
            run(source(plug(js)))
        assert time.time() - t < 10
    with pytest.raises(PluginError):
        run(source(plug('const a=[];while(1)a.push("x".repeat(1e5)+a.length)')))


def test_plugin_that_does_not_load(run):
    with pytest.raises(PluginError, match="chyba v pluginu"):
        run(source("this is not javascript"))
    with pytest.raises(PluginError, match="neumí plug.state"):
        run(source("definePlugin({})"))


def test_connections_only_where_approved(run):
    for url, why in (("http://10.0.0.1/", "nemá plugin povolenou"), ("http://10.0.0.50:22/", "port 22"), ("https://example.com/", "nemá plugin"),
                     ("http://api.example.com/", "nemá plugin"), ("file:///etc/passwd", "neplatná adresa"), ("http://127.0.0.1:8000/", "nemá plugin"),
                     ("http://10.0.0.50@evil.example/", "nemá plugin")):
        src = source(plug(f"try{{await hc.http({{url:{json.dumps(url)}}});return 'open'}}catch(e){{return e.message}}"),
                     internet_hosts=["api.example.com"])
        assert why in run(src, "10.0.0.50"), url
    # a device address that means this machine itself is refused, too
    for h in ("127.0.0.1", "localhost", "169.254.1.1", "0.0.0.0"):
        src = source(plug(f"try{{await hc.http({{url:'http://{h}/'}});return 'open'}}catch(e){{return e.message}}"))
        assert "připojit nesmí" in run(src, h)


def test_helpers(run):
    r = run(source(plug("""
        const k=hc.fromHex("00".repeat(16)),e=hc.aesCbcEncrypt(k,k,"Příliš žluťoučký kůň");
        return {sha:hc.toHex(hc.sha256("a")),b64:hc.base64("ěš1"),back:hc.text(hc.fromBase64(hc.base64("ěš1"))),aes:hc.text(hc.aesCbcDecrypt(k,k,e)),
          mac:hc.toHex(hc.hmacSha256("key","data")),rnd:hc.random(16).length}""")))
    import base64
    import hmac
    assert r == {"sha": hashlib.sha256(b"a").hexdigest(), "b64": base64.b64encode("ěš1".encode()).decode(), "back": "ěš1",
                 "aes": "Příliš žluťoučký kůň", "mac": hmac.new(b"key", b"data", "sha256").hexdigest(), "rnd": 16}


def test_manifest_is_checked():
    for bad in ({"api": 2}, {"id": "../x"}, {"version": "1"}, {"kinds": ["bomb"]}, {"device_ports": ["80"]}, {"internet_hosts": ["*"]},
                {"device": [{"key": "host"}]}, {"name": ""}):
        with pytest.raises(PluginError):
            parse_manifest(source("", **bad))
    with pytest.raises(PluginError, match="není plugin"):
        parse_manifest("alert(1)")


def test_changed_file_does_not_run(tmp_path):
    async def main():
        store = Store(tmp_path / "c.json")
        pl = Plugins(store, tmp_path, "http://127.0.0.1:1/x")
        await pl.install(source(plug("return {on:true}")), "upload")
        assert pl.inspect(source("", internet_hosts=["api.example.com"]))["new_rights"] == ["internet:api.example.com"]
        await pl.close()
        f = tmp_path / "plugins" / "demo.js"
        f.write_text(f.read_text() + "\n// changed")
        assert "liší" in Plugins(store, tmp_path, "http://127.0.0.1:1/x").broken["demo"]
    asyncio.run(main())


def test_catalog_is_up_to_date():
    spec = importlib.util.spec_from_file_location("make_catalog", FOLDER / "make_catalog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert json.loads((FOLDER / "catalog.json").read_text(encoding="utf-8")) == mod.build(), "spusť plugins/make_catalog.py"
    for f in FOLDER.glob("*.js"):
        parse_manifest(f.read_text(encoding="utf-8"))


class FakeTapo:
    """The device side of the protocol, encrypted by python-kasa."""
    def __init__(self, user="ondra@example.com", password="Heslo+ěš1", auto_off=True):
        from kasa import Credentials
        from kasa.transports.klaptransport import KlapTransportV2
        fake, self.T = self, KlapTransportV2
        self.auth = KlapTransportV2.generate_auth_hash(Credentials(user, password))
        self.on, self.calls, self.handshakes, self.session = False, [], 0, None
        self.auto = {"enable": False, "delay_min": 120} if auto_off else None

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                code, body, extra = fake.answer(self.path, self.rfile.read(int(self.headers["Content-Length"])), self.headers.get("Cookie"))
                self.send_response(code)
                for h in extra:
                    self.send_header("Set-Cookie", h)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def answer(self, path, body, cookie):
        from kasa.transports.klaptransport import KlapEncryptionSession
        if path == "/app/handshake1":
            self.local, self.remote = body, bytes(range(16))
            self.handshakes += 1
            return 200, self.remote + self.T.handshake1_seed_auth_hash(self.local, self.remote, self.auth), ["TP_SESSIONID=ABC123;TIMEOUT=86400"]
        if cookie != "TP_SESSIONID=ABC123":
            return 403, b"", []
        if path == "/app/handshake2":
            if body != self.T.handshake2_seed_auth_hash(self.local, self.remote, self.auth):
                return 403, b"", []
            self.session = KlapEncryptionSession(self.local, self.remote, self.auth)
            return 200, b"", []
        s, seq = self.session, int(path.split("seq=")[1])
        if s is None or seq != s._seq + 1 or not s.is_signed(body, seq):
            return 403, b"", []
        s._seq = seq
        s._generate_cipher()
        q = json.loads(s.decrypt(body))
        s._seq = seq - 1
        data, _ = s.encrypt(json.dumps(self.command(q["method"], q.get("params"))))
        return 200, data, []

    def command(self, method, params):
        self.calls.append((method, params))
        ok = {"error_code": 0}
        if method == "get_device_info":
            return {**ok, "result": {"device_on": self.on, "model": "P110", "nickname": "UMWZw61tb3RvcA=="}}
        if method == "get_auto_off_config" and self.auto:
            return {**ok, "result": self.auto}
        if method == "set_auto_off_config" and self.auto:
            self.auto = params
            return ok
        if method == "set_device_info":
            self.on = params["device_on"]
            return ok
        return {"error_code": -1008}


@pytest.fixture
def tapo(tmp_path, loopback_ok, monkeypatch):
    """Plugins with the real Tapo plugin whose port 80 leads to the fake plug."""
    made = []

    def make(**kw):
        fake = FakeTapo(**kw)
        made.append(fake)
        real = Plugins.request

        async def request(self, pid, arg):
            arg = {**arg, "url": arg["url"].replace("http://10.0.0.50/", f"http://10.0.0.50:{fake.port}/")}
            self.manifests[pid]["device_ports"] = [fake.port]
            return await real(self, pid, arg)
        monkeypatch.setattr(Plugins, "request", request)
        store = Store(tmp_path / "c.json")
        return fake, store, Plugins(store, tmp_path, "http://127.0.0.1:1/x")
    yield make
    for f in made:
        f.srv.shutdown()


ACCOUNT = {"username": "ondra@example.com", "password": "Heslo+ěš1"}
TAPO = (FOLDER / "tapo.js").read_text(encoding="utf-8")


def test_tapo_plugin(tapo):
    fake, store, pl = tapo()

    async def main():
        await pl.install(TAPO, "catalog")
        pl.set_settings("tapo", ACCOUNT)
        st = await pl.test("tapo", {"host": "10.0.0.50"})
        assert st == {"on": False, "auto_off": True, "remain": None, "model": "P110", "name": "Přímotop"}
        d = pl.save_device("tapo", "plug", "Přímotop", {"host": "10.0.0.50"}, info=st)
        r = await pl.plug_set(d["id"], True, 60)
        assert r["on"] and r["remain"] == 3600 and fake.on and fake.auto == {"enable": True, "delay_min": 60}
        n = len(fake.calls)
        await asyncio.gather(*(pl.plug_set(d["id"], True, 60) for _ in range(3)))  # in order, nothing switched again
        assert not any(c[0].startswith("set") for c in fake.calls[n:]) and fake.handshakes == 1
        fake.session = None                                  # the plug restarted
        await pl.plug_set(d["id"], False, None)
        assert not fake.on and not fake.auto["enable"] and fake.handshakes == 2
        pub = json.dumps(pl.public())
        assert "Heslo+" not in pub and '"_set": ["password"]' in pub
        pl.set_settings("tapo", {"username": "ondra@example.com", "password": "spatne"})
        with pytest.raises(PluginError, match="odmítla přihlášení"):
            await pl.plug_set(d["id"], True, 60)
        await pl.close()
    asyncio.run(main())


def test_tapo_plug_without_auto_off(tapo):
    fake, store, pl = tapo(auto_off=False)

    async def main():
        await pl.install(TAPO, "catalog")
        pl.set_settings("tapo", ACCOUNT)
        d = pl.save_device("tapo", "plug", "X", {"host": "10.0.0.50"})
        r = await pl.plug_set(d["id"], True, 60)
        assert r["on"] and r["auto_off"] is False and r["remain"] is None
        await pl.close()
    asyncio.run(main())


def test_rooms_move_to_the_plugin_only_when_it_works(tapo):
    fake, store, pl = tapo()
    old = TapoPlugs(store)
    plugs = Plugs(store, pl, old)
    room = store.upsert_room({"name": "Pracovna", "heater": {"host": "10.0.0.50", "enabled": False}})

    async def main():
        old.update_settings({"username": "ondra@example.com", "password": "spatne"})
        await pl.install(TAPO, "catalog")
        r = await plugs.adopt_tapo()
        assert not r[0]["ok"] and room["heater"] == {"host": "10.0.0.50", "enabled": False} and not pl.devices
        pl.set_settings("tapo", ACCOUNT)
        assert (await plugs.adopt_tapo())[0]["ok"]
        assert room["heater"] == {"device": pl.devices[0]["id"], "enabled": False} and pl.devices[0]["name"] == "Přímotop"
        assert (await plugs.set(room["heater"]["device"], True, 60))["on"] and fake.on
        await pl.close()
    asyncio.run(main())
