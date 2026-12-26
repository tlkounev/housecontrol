"""Plugins: the closed engine, what connections they get, and the Tapo plugin against a fake plug that encrypts with
python-kasa (an independent implementation of the same protocol)."""
import asyncio
import hashlib
import http.server
import importlib.util
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

import app.plugins as P
from app.plugin_devices import PluginDevices
from app.plugins import PluginError, Plugins, parse_manifest
from app.registry import Registry
from app.store import Store

FOLDER = Path(__file__).resolve().parents[2] / "plugins"
MANIFEST = {"api": 1, "id": "demo", "name": "Demo", "version": "1.0.0", "kinds": ["plug"], "device_ports": [80],
            "device": [{"key": "host", "label": "Adresa", "type": "host"}]}


def plugins(store, path, mqtt=None) -> Plugins:
    return Plugins(store, path, "http://127.0.0.1:1/catalog.json", PluginDevices(store, Registry()), mqtt)


def source(body: str, **kw) -> str:
    return f"/* housecontrol-plugin {json.dumps({**MANIFEST, **kw})} */\n{body}"


def plug(js: str) -> str:
    return "definePlugin({plug:{async state(c){" + js + "}}})"


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run(js, *hosts) -> state() of a plugin with this body and one device per host."""
    def go(src, *hosts):
        async def main():
            pl = plugins(Store(tmp_path / "c.json"), tmp_path)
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
        pl = plugins(store, tmp_path)
        await pl.install(source(plug("return {on:true}")), "upload")
        assert pl.inspect(source("", internet_hosts=["api.example.com"]))["new_rights"] == ["internet:api.example.com"]
        await pl.close()
        f = tmp_path / "plugins" / "demo.js"
        f.write_text(f.read_text() + "\n// changed")
        assert "liší" in plugins(store, tmp_path).broken["demo"]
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
        return fake, store, plugins(store, tmp_path)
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
        r = await pl.set(d["id"], True, 60)
        assert r["on"] and r["remain"] == 3600 and fake.on and fake.auto == {"enable": True, "delay_min": 60}
        n = len(fake.calls)
        await asyncio.gather(*(pl.set(d["id"], True, 60) for _ in range(3)))  # in order, nothing switched again
        assert not any(c[0].startswith("set") for c in fake.calls[n:]) and fake.handshakes == 1
        fake.session = None                                  # the plug restarted
        await pl.set(d["id"], False, None)
        assert not fake.on and not fake.auto["enable"] and fake.handshakes == 2
        pub = json.dumps(pl.public())
        assert "Heslo+" not in pub and '"_set": ["password"]' in pub
        pl.set_settings("tapo", {"username": "ondra@example.com", "password": "spatne"})
        with pytest.raises(PluginError, match="odmítla přihlášení"):
            await pl.set(d["id"], True, 60)
        await pl.close()
    asyncio.run(main())


def test_tapo_plug_without_auto_off(tapo):
    fake, store, pl = tapo(auto_off=False)

    async def main():
        await pl.install(TAPO, "catalog")
        pl.set_settings("tapo", ACCOUNT)
        d = pl.save_device("tapo", "plug", "X", {"host": "10.0.0.50"})
        r = await pl.set(d["id"], True, 60)
        assert r["on"] and r["auto_off"] is False and r["remain"] is None
        await pl.close()
    asyncio.run(main())


def test_older_installation_moves_by_itself(tapo):
    fake, store, pl = tapo()
    room = store.upsert_room({"name": "Pracovna", "heater": {"host": "10.0.0.50", "enabled": True}})
    store.data["tapo"] = dict(ACCOUNT)
    pl.sink.reg.sensor("Obývák").ieee = "0xa4c138"

    async def main():
        await pl.prepare("zigbee2mqtt/dum")
        assert room["heater"] == {"device": pl.devices[0]["id"], "enabled": True} and "tapo" not in store.data
        assert (await pl.set(room["heater"]["device"], True, 60))["on"] and fake.on
        assert pl.sink.reg.sensors["Obývák"].plugin == "zigbee2mqtt" and pl.topics("zigbee2mqtt") == ["zigbee2mqtt/dum/#"]
        n = json.dumps(store.data)
        await pl.prepare("zigbee2mqtt")
        assert json.dumps(store.data) == n
        await pl.close()
    asyncio.run(main())


def test_new_installation_has_no_plugins(tmp_path):
    pl = plugins(Store(tmp_path / "c.json"), tmp_path)
    asyncio.run(pl.prepare("zigbee2mqtt"))
    assert not pl.installed
    assert {x["id"] for x in asyncio.run(pl.catalog())} == {"tapo", "zigbee2mqtt", "slwf01pro"}  # GitHub is not reachable here


class FakeMqtt:
    def __init__(self):
        self.routes, self.sent, self.subscribed, self.pl, self.down = {}, [], [], None, False
        self.hold = set()  # requests answered later by the test

    async def subscribe(self, filters):
        self.subscribed += filters

    async def publish(self, topic, payload, retain=False):
        self.sent.append((topic, json.loads(payload)))
        if self.down:
            raise RuntimeError("MQTT není připojené")
        if topic.startswith("z/bridge/request/") and topic not in self.hold:
            q = json.loads(payload)
            bad = q.get("id") == "nic"
            self.say("z/bridge/response/" + topic[17:], {"status": "error" if bad else "ok", "error": "nenalezeno", "data": {}, "transaction": q["transaction"]})
        if topic.endswith("Zásuvka/set"):
            self.say("z/Zásuvka", json.loads(payload))

    def say(self, topic, data):
        for pid in self.routes:
            self.pl.on_message(pid, topic, data if isinstance(data, str) else json.dumps(data))


async def until(cond):
    for _ in range(100):
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timeout")


def z2m_device(name, uid, *exposes):
    return {"type": "EndDevice", "friendly_name": name, "ieee_address": uid, "definition": {"model": "M", "vendor": "V", "exposes": list(exposes)}}


def test_zigbee_plugin(tmp_path):
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)
    reg, temps, renamed = pl.sink.reg, [], []

    async def on_temp(name):
        temps.append(name)

    async def on_rename(old, new):
        renamed.append((old, new))
    pl.sink.on_sensor, pl.sink.on_sensor_renamed = on_temp, on_rename
    t = {"type": "numeric", "property": "temperature_calibration", "access": 7, "value_min": -5, "value_max": 5}
    sw = {"type": "switch", "features": [{"type": "binary", "property": "state", "access": 7, "value_on": "ON", "value_off": "OFF"}]}

    async def main():
        await pl.install((FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8"), "catalog")
        assert mq.routes == {"zigbee2mqtt": ["zigbee2mqtt/#"]}
        pl.set_settings("zigbee2mqtt", {"topic": "z"})
        task = asyncio.create_task(pl.loop())
        await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
        mq.say("z/Ložnice/teplota", {"temperature": 20.5, "humidity": 40, "update": {"state": "idle"}})  # before the list of devices
        mq.say("z/bridge/info", {"version": "2.7.0", "permit_join": False, "config": {"devices": {"0x1": {"temperature_calibration": 1}}}})
        mq.say("z/bridge/devices", [{"type": "Coordinator", "friendly_name": "Coordinator"}, z2m_device("Ložnice/teplota", "0x1", t), z2m_device("Zásuvka", "0x2", sw)])
        await until(lambda: temps)
        s = reg.sensors["Ložnice/teplota"]
        assert s.temperature == 20.5 and s.plugin == "zigbee2mqtt" and s.data["update"] == {"state": "idle"}
        assert [f["property"] for f in s.features] == ["temperature_calibration"] and s.option_values == {"temperature_calibration": 1}
        assert pl.sink.status["zigbee2mqtt"]["ok"]
        # a plug found by the plugin can switch a heater
        (d,) = pl.devices
        assert d["name"] == "Zásuvka" and d["auto"]
        assert (await pl.set(d["id"], True, 60))["auto_off"] is False
        assert ("z/Zásuvka/set", {"state": "ON"}) in mq.sent
        with pytest.raises(PluginError):
            pl.delete_device(d["id"])
        # renamed elsewhere: values stay, rooms are told
        mq.say("z/bridge/devices", [z2m_device("Pokoj", "0x1", t)])
        await until(lambda: renamed)
        assert renamed == [("Ložnice/teplota", "Pokoj")] and reg.sensors["Pokoj"].temperature == 20.5 and not pl.devices
        await pl.call("zigbee2mqtt", "sensor.option", None, "Pokoj", "temperature_calibration", 2)
        with pytest.raises(PluginError, match="nenalezeno"):
            await pl.call("zigbee2mqtt", "sensor.remove", None, "nic", False)
        await pl.call("zigbee2mqtt", "pairing.start", None, 100)
        mq.say("z/bridge/event", {"type": "device_interview", "data": {"friendly_name": "0x9", "ieee_address": "0x9", "status": "successful"}})
        await until(lambda: pl.sink.pairing_view("zigbee2mqtt")["events"])
        p = pl.sink.pairing_view("zigbee2mqtt")
        assert 90 < p["left"] <= 100 and p["version"] == "2.7.0" and p["events"][0]["uid"] == "0x9"
        # Hue lights by their serial numbers: reset, then pairing is opened
        assert p["serial"] and not p["busy"]
        with pytest.raises(PluginError, match="6 znaků"):
            await pl.call("zigbee2mqtt", "pairing.serial", None, ["12345G"])
        view, req = lambda: pl.sink.pairing_view("zigbee2mqtt"), "z/bridge/request/action"
        mq.hold.add(req)
        await pl.call("zigbee2mqtt", "pairing.serial", None, ["3a745c", "806C52"])
        await until(lambda: any(t == req for t, _ in mq.sent))
        sent = [x for t, x in mq.sent if t == req][0]
        assert sent["action"] == "philips_hue_factory_reset" and sent["params"] == {"serial_numbers": ["3A745C", "806C52"]}
        assert view()["busy"]
        with pytest.raises(PluginError, match="probíhá"):
            await pl.call("zigbee2mqtt", "pairing.serial", None, ["3A745C"])
        mq.say("z/bridge/response/action", {"status": "ok", "data": {}, "transaction": sent["transaction"]})
        await until(lambda: not view()["busy"])
        assert view()["left"] > 240 and not view()["error"]
        await pl.call("zigbee2mqtt", "pairing.serial", None, ["3A745C"])
        await until(lambda: len([1 for t, _ in mq.sent if t == req]) == 2)
        sent = [x for t, x in mq.sent if t == req][1]
        mq.say("z/bridge/response/action", {"status": "error", "error": "Invalid action", "transaction": sent["transaction"]})
        await until(lambda: view()["error"])
        assert "Invalid action" in view()["error"] and not view()["busy"]
        # an older Zigbee2MQTT cannot do it
        mq.say("z/bridge/info", {"version": "2.6.3", "permit_join": False, "config": {}})
        await until(lambda: view()["serial"] == "")
        # only its own topics, only its own sensors
        for topic in ("klima-obyvak/set", "z/#", "zz/x"):
            with pytest.raises(PluginError, match="nesmí"):
                await pl.publish("zigbee2mqtt", {"topic": topic, "payload": "{}"})
        reg.sensor("Cizí").plugin = "jiny"
        await pl.sink.tell("zigbee2mqtt", "sensors.update", {"name": "Cizí", "values": {"temperature": 99}})
        await pl.sink.tell("zigbee2mqtt", "sensors.replace", [{"name": "Cizí", "uid": "x"}])
        assert reg.sensors["Cizí"].plugin == "jiny" and not reg.sensors["Cizí"].data and "Pokoj" not in reg.sensors
        task.cancel()
        await pl.close()
    asyncio.run(main())


def test_zigbee_light(tmp_path):
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)
    bulb = {"type": "light", "features": [
        {"type": "binary", "property": "state", "value_on": "ON", "value_off": "OFF"},
        {"type": "numeric", "property": "brightness", "value_min": 0, "value_max": 254},
        {"type": "numeric", "property": "color_temp", "value_min": 153, "value_max": 454}]}
    simple = {"type": "light", "features": bulb["features"][:1]}
    sw = {"type": "switch", "features": bulb["features"][:1]}

    async def main():
        # the version without lights came with the backend: the new one is taken over without asking for approval
        old = (FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8").replace('"version": "1.2.1"', '"version": "1.0.0"').replace('"light", ', "", 1)
        await pl.install(old, "catalog")
        await pl.prepare("zigbee2mqtt")
        assert pl.manifest("zigbee2mqtt")["version"] == "1.2.1" and "light" in pl.manifest("zigbee2mqtt")["kinds"]
        pl.set_settings("zigbee2mqtt", {"topic": "z"})
        task = asyncio.create_task(pl.loop())
        await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
        mq.say("z/bridge/devices", [z2m_device("Lampa", "0x1", bulb), z2m_device("Sklep", "0x2", simple), z2m_device("Zásuvka", "0x3", sw)])
        await until(lambda: len(pl.devices) == 3)
        lamp, cellar = (next(d for d in pl.devices if d["name"] == n) for n in ("Lampa", "Sklep"))
        assert [d["kind"] for d in (lamp, cellar)] == ["light", "light"]
        v = pl.sink.light(lamp)
        assert v["can"] == {"brightness": True, "temp": True} and (v["temp_min"], v["temp_max"]) == (2203, 6535) and v["on"] is None
        assert pl.sink.light(cellar)["can"] == {"brightness": False, "temp": False}
        await until(lambda: ("z/Lampa/get", {"state": "", "brightness": "", "color_temp": ""}) in mq.sent)
        mq.say("z/Lampa", {"state": "OFF", "brightness": 127, "color_temp": 370})
        await until(lambda: pl.sink.light(lamp)["on"] is False)
        assert (pl.sink.light(lamp)["brightness"], pl.sink.light(lamp)["temp"]) == (50, 2703)

        async def command(cmd, sent, answer):
            job = asyncio.create_task(pl.set_light(lamp, cmd))
            await until(lambda: ("z/Lampa/set", sent) in mq.sent)
            mq.say("z/Lampa", answer)
            await job
        await command({"on": True, "brightness": 100}, {"state": "ON", "brightness": 254}, {"state": "ON", "brightness": 254})
        assert pl.sink.light(lamp)["on"] and pl.sink.light(lamp)["brightness"] == 100
        await command({"temp": 2203}, {"color_temp": 454}, {"color_temp": 454})
        mq.say("z/Lampa/availability", {"state": "offline"})
        await until(lambda: not pl.sink.light(lamp)["online"])
        # joined under one tile: one of them is off line, the other one decides
        tile = {"id": "lt_1", "name": "Obývák", "lights": [lamp["id"], cellar["id"], "gone"]}
        mq.say("z/Sklep", {"state": "OFF"})
        await until(lambda: pl.sink.light(cellar)["on"] is False)
        v = pl.sink.light_tile(tile)
        assert v["online"] and v["on"] is False and len(v["lights"]) == 2 and v["can"] == {"brightness": True, "temp": True}
        mq.say("z/Lampa", {"state": "ON"})
        await until(lambda: pl.sink.light(lamp)["online"])
        v = pl.sink.light_tile(tile)
        assert v["on"] and v["brightness"] == 100 and (v["temp_min"], v["temp_max"]) == (2203, 6535)
        # the administrator's choice stays when the light is renamed
        lamp["can"] = {"temp": False}
        mq.say("z/bridge/devices", [z2m_device("Lampička", "0x1", bulb), z2m_device("Zásuvka", "0x3", sw)])
        await until(lambda: len(pl.devices) == 2)
        (d,) = [d for d in pl.devices if d["kind"] == "light"]
        assert d["id"] == lamp["id"] and d["name"] == "Lampička" and pl.sink.light(d)["can"] == {"brightness": True, "temp": False}
        # only its own lights
        await pl.sink.tell("jiny", "lights.update", {"uid": "0x1", "values": {"on": False}})
        assert pl.sink.light(d)["on"] is True
        task.cancel()
        await pl.close()
    asyncio.run(main())


SLWF = {"power": True, "mode": "heat", "target": 24.0, "hostname": "klima", "fan": "auto", "wifi": {"ip": "10.0.0.202"}}


def test_slwf_plugin(tmp_path):
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)
    acs, seen, ours = pl.sink.reg.acs, [], []
    pl.on_command = lambda ac_id, cmd: ours.append(ac_id)

    async def on_ac(ac_id):
        seen.append(acs[ac_id].state["target"])
        if len(seen) == 1:  # a reaction that itself needs the plugin must not block it
            await pl.send(ac_id, {"target": 25.0})
    pl.sink.on_ac = on_ac

    async def main():
        with pytest.raises(RuntimeError, match="neozvala"):
            await pl.send("klima", {"power": False})
        await pl.install((FOLDER / "slwf01pro.js").read_text(encoding="utf-8"), "catalog")
        mq.say("klima/availability", "offline")          # retained, comes before the state
        mq.say("lampa/availability", "online")
        mq.say("lampa/state", {"power": True, "mode": "x"})  # another device
        mq.say("klima/state", SLWF)
        await until(lambda: ("klima/set", {"target": 25.0}) in mq.sent)
        assert list(acs) == ["klima"] and acs["klima"].plugin == "slwf01pro" and acs["klima"].online is False
        mq.say("klima/availability", "online")
        mq.say("klima/state", {**SLWF, "target": 26.0})
        await until(lambda: seen[-1] == 26.0)
        assert acs["klima"].online is True and ours == ["klima", "klima"]
        await pl.followme("klima", 21.0)
        assert mq.sent[-1] == ("klima/followme", 21.0)
        mq.down = True
        with pytest.raises(RuntimeError, match="MQTT"):
            await pl.send("klima", {"power": False})
        mq.down = False
        pl.workers["slwf01pro"].kill("test")             # it ended: the next command starts it again
        await asyncio.sleep(0.3)
        await pl.send("klima", {"power": False})
        assert mq.sent[-1] == ("klima/set", {"power": False})
        for topic in ("zigbee2mqtt/bridge/request/restart", "housecontrol/set", "klima/state"):
            with pytest.raises(PluginError, match="nesmí"):
                await pl.publish("slwf01pro", {"topic": topic, "payload": "x"})
        await pl.sink.tell("jiny", "acs.update", {"id": "klima", "state": {**SLWF, "target": 30}})
        await pl.sink.tell("slwf01pro", "acs.update", {"id": "klima", "state": {**SLWF, "power": "ano"}})
        await pl.sink.tell("slwf01pro", "acs.update", {"id": "klima", "state": {**SLWF, "indoor": "x", "caps": 5}})
        assert acs["klima"].state["target"] == 24.0 and acs["klima"].state["indoor"] is None and "caps" not in acs["klima"].state
        await pl.close()
    asyncio.run(main())


def test_older_installation_gets_the_module_plugin_once(tmp_path):
    store = Store(tmp_path / "c.json")
    store.upsert_room({"name": "Obývák", "ac": "klima-obyvak"})
    pl = plugins(store, tmp_path)

    async def main():
        await pl.prepare("zigbee2mqtt")
        assert list(pl.installed) == ["slwf01pro"]
        await pl.remove("slwf01pro")
        await pl.prepare("zigbee2mqtt")
        assert not pl.installed
        # only config.json restored from a backup: the plugin's file comes back
        await pl.install((FOLDER / "slwf01pro.js").read_text(encoding="utf-8"), "catalog")
        await pl.close()
        (tmp_path / "plugins" / "slwf01pro.js").unlink()
        again = plugins(store, tmp_path)
        assert "slwf01pro" in again.broken
        await again.prepare("zigbee2mqtt")
        assert not again.broken and "slwf01pro" in again.manifests
        await again.close()
    asyncio.run(main())


# --- examples of the guide (plugins/README.md) ------------------------------------------------------
class Shelly(http.server.BaseHTTPRequestHandler):
    on, timer, asked = False, None, []

    def log_message(self, *a):
        pass

    def do_GET(self):
        c, u = Shelly, urlsplit(self.path)
        q = dict(parse_qsl(u.query))
        c.asked.append(self.path)
        if u.path == "/rpc/Switch.Set":
            r, c.on = {"was_on": c.on}, q["on"] == "true"
            c.timer = (time.time(), int(q["toggle_after"])) if "toggle_after" in q else None
        elif u.path == "/rpc/Switch.GetStatus":
            r = {"id": 0, "output": c.on, **({"timer_started_at": c.timer[0], "timer_duration": c.timer[1]} if c.timer else {})}
        else:
            r = {"name": None, "model": "SNPL-00112EU"}
        body = json.dumps(r).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def test_example_of_a_plug(tmp_path, loopback_ok):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Shelly)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    src = (FOLDER / "examples" / "shelly-plug.js").read_text(encoding="utf-8")
    src = src.replace("[80]", f"[{port}]").replace("http://${host}/", f"http://${{host}}:{port}/")

    async def main():
        pl = plugins(Store(tmp_path / "c.json"), tmp_path)
        await pl.install(src, "upload")
        r = await pl.test("shelly-plug", {"host": "10.0.0.50"})
        assert r == {"on": False, "auto_off": True, "remain": None, "model": "SNPL-00112EU", "name": ""}
        d = pl.save_device("shelly-plug", "plug", "Heater", {"host": "10.0.0.50"})
        r = await pl.set(d["id"], True, 60)
        assert r["on"] and r["auto_off"] and 3590 <= r["remain"] <= 3600
        r = await pl.set(d["id"], False, None)
        assert not r["on"] and r["remain"] is None
        assert "/rpc/Switch.Set?id=0&on=true&toggle_after=3600" in Shelly.asked and "/rpc/Switch.Set?id=0&on=false" in Shelly.asked
        await pl.close()
    asyncio.run(main())
    srv.shutdown()


def test_example_of_sensors(tmp_path):
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)

    async def main():
        await pl.install((FOLDER / "examples" / "mqtt-sensors.js").read_text(encoding="utf-8"), "upload")
        assert mq.routes == {"mqtt-sensors": ["sensors/+"]}
        mq.say("sensors/bedroom", {"temperature": 20.5, "humidity": 40})
        mq.say("sensors/junk", "hello")
        mq.say("sensors/kitchen", {"temperature": 22})
        reg = pl.sink.reg
        await until(lambda: len(reg.sensors) == 2 and reg.sensors["kitchen"].temperature == 22)
        assert reg.sensors["bedroom"].temperature == 20.5 and pl.sink.status["mqtt-sensors"] == {"ok": True, "text": "2 sensors"}
        await pl.close()
    asyncio.run(main())


def test_first_plugin_of_the_guide(run, loopback_ok):
    """The code in the guide must install as it is written there."""
    guide = (FOLDER / "README.md").read_text(encoding="utf-8")
    (src,) = [b for b in re.findall(r"```js\n(.*?)```", guide, re.S) if "housecontrol-plugin" in b]
    assert parse_manifest(src)["id"] == "myplug"
    src = src.replace('"id": "myplug"', '"id": "demo"').replace("await hc.http(", "await fake(")
    assert run(src + "\nconst fake = async () => ({json: () => ({ison: true})});", "10.0.0.50") == {"on": True, "auto_off": False}
