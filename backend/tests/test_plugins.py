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
from unittest.mock import patch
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
    assert {x["id"] for x in asyncio.run(pl.catalog())} == {"tapo", "zigbee2mqtt", "slwf01pro", "homemote", "roborock", "myskoda", "camera"}  # GitHub is not reachable here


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
        # a light comes and cannot be read, the adapter is still on the other channels
        def light(status):
            return mq.say("z/bridge/event", {"type": "device_interview", "data": {
                    "friendly_name": "0x7", "ieee_address": "0x7", "status": status}})
        light("started")
        light("failed")
        # "done" comes before the adapter is back, so opening is refused at first
        permit, read = "z/bridge/request/permit_join", "z/bridge/request/device/interview"
        def of(topic):
            return [x for t, x in mq.sent if t == topic]
        mq.hold |= {permit, read}
        before = len(of(permit))
        mq.say("z/bridge/response/action", {"status": "ok", "data": {}, "transaction": sent["transaction"]})
        await until(lambda: len(of(permit)) == before + 1)
        mq.say("z/bridge/response/permit_join", {"status": "error", "error": "[INTERPAN MODE] Cannot execute non-InterPAN commands.",
                                                 "transaction": of(permit)[-1]["transaction"]})
        mq.hold.discard(permit)
        await until(lambda: not view()["busy"])
        assert view()["left"] > 240 and not view()["error"] and len(of(permit)) == before + 2
        await until(lambda: of(read))
        assert of(read)[0]["id"] == "0x7"  # read again, once it can be
        light("started")
        light("successful")
        mq.say("z/bridge/response/device/interview", {"status": "ok", "data": {"id": "0x7"}, "transaction": of(read)[0]["transaction"]})
        await asyncio.sleep(3.5)
        assert len(of(read)) == 1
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
        old = (FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8").replace('"version": "1.11.0"', '"version": "1.0.0"').replace('"light", ', "", 1)
        await pl.install(old, "catalog")
        await pl.prepare("zigbee2mqtt")
        assert pl.manifest("zigbee2mqtt")["version"] == "1.11.0" and "light" in pl.manifest("zigbee2mqtt")["kinds"]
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


# --- vacuum cleaners -------------------------------------------------------------------------------
KEY = "abcdefghij123456"


class FakeRoborock:
    """A vacuum cleaner in the home network (messages by python-roborock) and the vendor's servers."""
    def __init__(self, version="1.0"):
        self.version, self.calls, self.connections, self.requests = version, [], 0, []
        self.status = {"state": 8, "battery": 87, "fan_power": 102, "error_code": 0, "in_cleaning": 0, "water_box_mode": 201}
        self.writers = []
        self.deaf = ()  # versions in which it only greets

    async def start(self):
        self.srv = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self.srv.sockets[0].getsockname()[1]

    async def serve(self, reader, writer):
        from roborock.protocol import create_local_decoder, create_local_encoder
        from roborock.roborock_message import RoborockMessage, RoborockMessageProtocol
        self.connections += 1
        self.writers.append(writer)
        decode, encode = create_local_decoder(KEY, 0, None), create_local_encoder(KEY, 0, None)
        while data := await reader.read(4096):
            if len(data) == 25 and data[20] == RoborockMessageProtocol.HELLO_REQUEST:  # the library only sends it, it cannot read it
                mine = int.from_bytes(data[11:15])
                hello = encode(RoborockMessage(protocol=RoborockMessageProtocol.HELLO_REQUEST, version=self.version.encode(), seq=1, random=mine,
                                               timestamp=int.from_bytes(data[15:19])))
                if data == hello or self.deaf:
                    writer.write(data[:11] + (4321).to_bytes(4) + data[15:19] + bytes([0, 1, 0, 0, 0, 0]))
                    decode, encode = create_local_decoder(KEY, mine, 4321), create_local_encoder(KEY, mine, 4321)
                continue
            for m in decode(data):
                q = json.loads(json.loads(m.payload)["dps"]["101"])
                self.calls.append((q["method"], q["params"]))

                def say(dps, m=m, encode=encode):
                    # the real one answers with the same type as the request; 5 only confirms the receipt
                    return encode(RoborockMessage(protocol=RoborockMessageProtocol.GENERAL_REQUEST, version=m.version, payload=json.dumps({"dps": dps}).encode()))
                answer = say({"102": json.dumps({"id": q["id"], "result": self.answer(q["method"], q["params"])})})
                if m.version.decode() in self.deaf:
                    continue
                writer.write(encode(RoborockMessage(protocol=RoborockMessageProtocol.GENERAL_RESPONSE, version=m.version, seq=m.seq)))
                writer.write(say({"122": 87}) + answer[:9])  # something unasked first, the answer in two parts
                await writer.drain()
                await asyncio.sleep(0.05)
                writer.write(answer[9:])

    def answer(self, method, params):
        if method == "get_status":
            return [self.status]
        if method == "set_custom_mode":
            self.status["fan_power"] = params[0]
        if method == "set_water_box_custom_mode":
            self.status["water_box_mode"] = params[0]
        self.status["state"] = {"app_start": 5, "resume_segment_clean": 18, "app_pause": 10, "app_charge": 6}.get(method, self.status["state"])
        return ["ok"]

    async def cloud(self, pid, arg):
        from roborock.data import Reference, RRiot
        u, body = urlsplit(arg["url"]), dict(parse_qsl(bytes.fromhex(arg["body"]).decode()))
        q, h = dict(parse_qsl(u.query)), arg["headers"]
        self.requests.append((u.hostname, u.path))
        account = RRiot(u="u1", s="s1", h="h1", k="k1", r=Reference(a="https://api-eu.roborock.com"))

        def reply(o):
            return {"status": 200, "headers": {}, "body": json.dumps(o).encode().hex()}

        def ok(data):
            return reply({"code": 200, "data": data})
        if u.path == "/api/v1/getUrlByEmail":
            assert q["email"] == "ondra+dum@example.com"
            here = u.hostname == "usiot.roborock.com"  # the first server does not know the account
            return ok({"url": "https://euiot.roborock.com" if here else None, "country": "CZ" if here else None, "countrycode": "420" if here else None})
        if u.path == "/api/v4/email/code/send":
            assert body == {"email": "ondra+dum@example.com", "type": "login"}
            if h.get("header_clientlang") != "en" or not h.get("header_clientid"):  # what the real server answered
                return reply({"code": 1002, "msg": "parameter error"})
            return ok(None)
        if u.path == "/api/v3/key/sign":
            return ok({"k": "signed-" + q["s"]})
        if u.path == "/api/v3/app/agreement/latest":
            return ok({"majorVersion": 15, "minorVersion": 2})
        if u.path == "/api/v4/auth/email/login/code":
            assert h["x-mercy-k"] == "signed-" + h["x-mercy-ks"] and body["majorVersion"] == "15" and body["countryCode"] == "420"
            if body["code"] != "123456":
                return reply({"code": 2018, "msg": "invalid code"})
            return ok({"token": "tok", "rriot": {**{k: getattr(account, k) for k in "ushk"}, "r": {"a": account.r.a}}})
        if u.path == "/api/v1/getHomeDetail":
            assert h["Authorization"] == "tok"
            return ok({"rrHomeId": 77})
        assert (u.hostname, u.path) == ("api-eu.roborock.com", "/v3/user/homes/77")
        got = dict(re.findall(r'(\w+)="([^"]*)"', h["Authorization"]))
        import roborock.web_api._hawk as hawk
        with patch.object(hawk.time, "time", lambda: int(got["ts"])), patch.object(hawk.secrets, "token_urlsafe", lambda n: got["nonce"]):
            assert h["Authorization"] == hawk._get_hawk_authentication(account, u.path)
        return reply({"success": True, "result": {"products": [{"id": "p1", "name": "Roborock Q7 Max", "model": "roborock.vacuum.a38"},
                                                               {"id": "p2", "name": "Dyad", "model": "roborock.wetdryvac.a56"}],
                                                  "devices": [{"duid": "d1", "name": "Vysavač", "localKey": KEY, "productId": "p1", "pv": "1.0"},
                                                              {"duid": "d2", "name": "Mop", "localKey": "x", "productId": "p2", "pv": "A01"}]}})


@pytest.mark.parametrize("version", ["1.0", "L01"])
def test_roborock_plugin(tmp_path, monkeypatch, version):
    fake = FakeRoborock(version)
    real = asyncio.open_connection

    async def lan(host, port, **kw):  # the home network: only one address answers
        if host != "10.0.0.77":
            raise ConnectionRefusedError
        assert port == 58867
        return await real("127.0.0.1", fake.port)
    monkeypatch.setattr(P.asyncio, "open_connection", lan)
    monkeypatch.setattr(Plugins, "request", lambda self, pid, arg: fake.cloud(pid, arg))

    async def main():
        await fake.start()
        store = Store(tmp_path / "c.json")
        store.data["lan"] = {"url": "http://10.0.0.5:8000"}
        pl = plugins(store, tmp_path)
        await pl.install((FOLDER / "roborock.js").read_text(encoding="utf-8"), "catalog")
        user = "ondra+dum@example.com"
        assert await pl.login("roborock", user, "") is None
        with pytest.raises(PluginError, match="Kód neplatí"):
            await pl.login("roborock", user, "999999")
        assert [(d["name"], d["host"]) for d in await pl.login("roborock", user, "123456")] == [("Vysavač", "10.0.0.77")]
        d = pl.devices[0]
        assert KEY not in json.dumps(pl.public()) and KEY in json.dumps(store.data) and user not in json.dumps(store.data)

        def view():
            return pl.sink.vacuum_view(d)
        await pl._ask_vacuum(d)
        v = view()
        assert (v["state"], v["text"], v["battery"], v["error"], v["online"]) == ("docked", "Nabíjí se", 87, None, True)
        assert v["suction"] == "102" and [x["name"] for x in v["suctions"]] == ["Tichý", "Vyvážený", "Turbo", "Max"]
        n = fake.connections
        for cmd, method, state in (({"action": "start"}, "app_start", "cleaning"), ({"action": "pause"}, "app_pause", "paused"),
                                   ({"action": "dock"}, "app_charge", "returning"), ({"suction": "104"}, "set_custom_mode", "returning")):
            await pl.set_vacuum(d, cmd)
            assert fake.calls[-2][0] == method and view()["state"] == state, cmd
        assert view()["suction"] == "104" and fake.connections == n  # one connection for all of it
        assert view()["mop"] == "201" and [x["name"] for x in view()["mops"]] == ["Vypnuto", "Málo", "Středně", "Hodně"]
        fake.calls.clear()
        await pl.set_vacuum(d, {"suction": "102", "mop": "203", "action": "start"})  # levels first
        assert [c for c in fake.calls if c[0] != "get_status"] == [("set_custom_mode", [102]), ("set_water_box_custom_mode", [203]), ("app_start", [])]
        assert view()["mop"] == "203"
        fake.status["in_cleaning"] = 3                                   # an interrupted cleaning of rooms goes on
        await pl.set_vacuum(d, {"action": "start"})
        assert fake.calls[-2][0] == "resume_segment_clean" and view()["text"] == "Uklízí místnosti"
        fake.status["error_code"] = 8
        fake.writers[-1].close()                                         # the vacuum cleaner closed the connection
        await pl._ask_vacuum(d)
        assert view()["error"] == "Vysavač uvízl" and fake.connections > n
        # the name and the address can be changed, the key stays
        pl.save_device("roborock", "vacuum", "Robot", {"host": "10.0.0.77"}, d["id"])
        assert (await pl.test("roborock", {"host": "10.0.0.77"}, d["id"]))["state"] == "cleaning" and view()["name"] == "Robot"
        with pytest.raises(PluginError, match="neodpovídá"):
            await pl.test("roborock", {"host": "10.0.0.78"}, d["id"])
        assert pl.trying["roborock"] == set()
        d["config"]["host"] = "10.0.0.78"
        await pl._ask_vacuum(d)
        assert view()["online"]
        await pl._ask_vacuum(d)
        assert view()["online"] is False
        await pl.close()
        fake.srv.close()
    asyncio.run(main())


@pytest.mark.parametrize("deaf", [("1.0",), ("1.0", "L01")])
def test_roborock_greets_only(tmp_path, monkeypatch, deaf):
    """It greets in the version 1.0 but does not answer commands in it: the other one is tried, and remembered."""
    fake = FakeRoborock()
    fake.deaf = deaf
    real = asyncio.open_connection
    monkeypatch.setattr(P.asyncio, "open_connection", lambda host, port, **kw: real("127.0.0.1", fake.port))

    async def main():
        await fake.start()
        pl = plugins(Store(tmp_path / "c.json"), tmp_path)
        source = (FOLDER / "roborock.js").read_text(encoding="utf-8")
        assert "Date.now() + 6000" in source
        await pl.install(source.replace("Date.now() + 6000", "Date.now() + 500"), "file")
        d = {"id": "dev_v", "plugin": "roborock", "kind": "vacuum", "name": "V", "config": {"host": "10.0.0.77"}, "secret": {"key": KEY}}
        pl.devices.append(d)
        if len(deaf) == 2:
            with pytest.raises(PluginError, match=r"protokol L01, přišlo: nic"):
                await pl.test("roborock", {"host": "10.0.0.77"}, "dev_v")
        else:
            assert (await pl.test("roborock", {"host": "10.0.0.77"}, "dev_v"))["state"] == "docked"
            fake.writers[-1].close()
            await asyncio.sleep(0.1)
            n = fake.connections
            assert (await pl.test("roborock", {"host": "10.0.0.77"}, "dev_v"))["battery"] == 87
            assert fake.connections == n + 1
        await pl.close()
        fake.srv.close()
    asyncio.run(main())


def test_tcp_only_where_approved(run):
    for target, why in (("host:'10.0.0.1',port:80", "nemá plugin povolenou"), ("host:'10.0.0.50',port:22", "port 22"),
                        ("host:'api.example.com',port:443", "nemá plugin povolenou")):
        src = source(plug(f"try{{await hc.tcp.connect({{{target}}});return 'open'}}catch(e){{return e.message}}"), internet_hosts=["api.example.com"])
        assert why in run(src, "10.0.0.50"), target
    for h in ("127.0.0.1", "localhost", "169.254.1.1"):
        src = source(plug(f"try{{await hc.tcp.connect({{host:'{h}',port:80}});return 'open'}}catch(e){{return e.message}}"))
        assert "připojit nesmí" in run(src, h)


def test_ciphers_of_devices(run):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    r = run(source(plug("""
        const k=hc.fromHex("11".repeat(16)),n=hc.fromHex("22".repeat(12)),g=hc.aesGcmEncrypt(k,n,"kůň","x");let bad="";
        try{hc.aesGcmDecrypt(k,n,g,"y")}catch(e){bad="refused"}
        return {ecb:hc.text(hc.aesEcbDecrypt(k,hc.aesEcbEncrypt(k,"kůň"))),gcm:hc.toHex(g),back:hc.text(hc.aesGcmDecrypt(k,n,g,"x")),bad}""")))
    assert r == {"ecb": "kůň", "back": "kůň", "bad": "refused", "gcm": AESGCM(b"\x11" * 16).encrypt(b"\x22" * 12, "kůň".encode(), b"x").hex()}


def test_zigbee_remote(tmp_path):
    from app.buttons import Buttons
    from app.remotes import Remotes
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)
    bulb = {"type": "light", "features": [
        {"type": "binary", "property": "state", "value_on": "ON", "value_off": "OFF"},
        {"type": "numeric", "property": "brightness", "value_min": 0, "value_max": 254},
        {"type": "numeric", "property": "color_temp", "value_min": 153, "value_max": 454}]}
    simple = {"type": "light", "features": bulb["features"][:1]}
    action = {"type": "enum", "property": "action", "access": 1, "values": [
        f"{b}_{a}" for b in ("on", "off", "up", "down") for a in ("press", "hold", "press_release", "hold_release")]}
    dimmer = z2m_device("Vypínač", "0x9", action)
    dimmer["definition"]["model"] = "929002398602"

    async def main():
        await pl.install((FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8"), "catalog")
        await pl.prepare("zigbee2mqtt")
        pl.set_settings("zigbee2mqtt", {"topic": "z"})
        pl.sink.on_remote = Buttons(store, pl.device, lambda kind, i: None, {}, Remotes(store, pl.sink, pl).press, None).press
        task = asyncio.create_task(pl.loop())
        await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
        mq.say("z/bridge/devices", [z2m_device("Lampa", "0x1", bulb), z2m_device("Sklep", "0x2", simple), dimmer])
        await until(lambda: len(pl.devices) == 3)
        by = {d["name"]: d for d in pl.devices}
        assert by["Vypínač"]["kind"] == "remote"
        store.data["light_tiles"] = [{"id": "lt_1", "name": "Obývák", "lights": [by["Lampa"]["id"], by["Sklep"]["id"]], "remotes": [by["Vypínač"]["id"]]}]
        assert pl.sink.light_tile(store.data["light_tiles"][0])["remotes"] == [by["Vypínač"]["id"]]
        mq.say("z/Lampa", {"state": "OFF", "brightness": 127, "color_temp": 370})
        mq.say("z/Sklep", {"state": "OFF"})
        await until(lambda: pl.sink.light(by["Sklep"])["on"] is False)

        async def press(*actions, sent):
            mq.sent.clear()
            for a in actions:
                mq.say("z/Vypínač", {"action": a, "battery": 90})
            await until(lambda: len(mq.sent) >= len(sent))
            await asyncio.sleep(0.1)
            assert sorted(mq.sent, key=str) == sorted(sent, key=str)
            for topic, v in list(mq.sent):
                if topic.endswith("/set") and "brightness_move" not in v:
                    mq.say(topic[:-4], v)
            await asyncio.sleep(0.1)
        await press("on_press", "on_press_release", sent=[("z/Lampa/set", {"state": "ON"}), ("z/Sklep/set", {"state": "ON"})])
        assert pl.sink.light_tile(store.data["light_tiles"][0])["on"] is True
        await press("up_press", "up_press_release", sent=[("z/Lampa/set", {"brightness": 152})])
        # the second press comes before the light reported the first one
        await press("down_press", "down_press_release", "down_press", "down_press_release", sent=[("z/Lampa/set", {"brightness": 127}), ("z/Lampa/set", {"brightness": 102})])
        # held: starts once, stops on release and the light is asked where it stopped
        await press("up_hold", "up_hold", "up_hold", "up_hold_release", sent=[
            ("z/Lampa/set", {"brightness_move": 130}), ("z/Lampa/set", {"brightness_move": 0}), ("z/Lampa/get", {"brightness": ""})])
        await press("off_press", "off_press_release", sent=[("z/Lampa/set", {"color_temp": 250})])
        await press("off_press_release", sent=[("z/Lampa/set", {"color_temp": 154})])
        await press("off_press_release", sent=[("z/Lampa/set", {"color_temp": 370})])
        await press("on_hold", "on_hold_release", "off_hold", "off_hold_release", "", "recall_0", "constructor", sent=[])
        await press("on_press_release", sent=[("z/Lampa/set", {"state": "OFF"}), ("z/Sklep/set", {"state": "OFF"})])
        await press("up_press", "up_hold", "up_hold_release", "off_press_release", sent=[])  # nothing is on
        # a press kept by the broker is not done again
        pl.on_message("zigbee2mqtt", "z/Vypínač", '{"action": "on_press_release"}', True)
        await press(sent=[])
        # without a tile it controls nothing; the assignment survives a new name
        mq.say("z/bridge/devices", [z2m_device("Lampa", "0x1", bulb), z2m_device("Sklep", "0x2", simple), {**dimmer, "friendly_name": "Ovladač"}])
        await until(lambda: any(d["name"] == "Ovladač" for d in pl.devices))
        assert pl.sink.light_tile(store.data["light_tiles"][0])["remotes"] == [by["Vypínač"]["id"]]
        store.data["light_tiles"][0]["remotes"] = []
        mq.sent.clear()
        mq.say("z/Ovladač", {"action": "on_press_release"})
        await asyncio.sleep(0.3)
        assert mq.sent == []
        task.cancel()
        await pl.close()
    asyncio.run(main())


class FakeHomemote:
    """The API of a Homemote server as described in its API.md."""
    def __init__(self):
        self.calls, self.tokens, self.on = [], set(), True
        self.tvs = [{"id": "aa:bb", "name": "Obývák", "adopted": True, "paired": True, "device_info": {"manufacturer": "Philips", "model": "55"}},
                    {"id": "cc:dd", "name": "Soused", "adopted": False, "paired": False}]

    async def answer(self, pid, arg):
        assert arg["url"].startswith("http://10.0.0.60:888/api/") and "10.0.0.60" in self.pl.allowed_hosts(pid)
        path, body = arg["url"].split("/api")[1], json.loads(bytes.fromhex(arg.get("body") or "") or b"null")
        token = (arg.get("headers") or {}).get("Authorization", "")[7:]

        def out(v, status=200):
            return {"status": status, "headers": {}, "body": json.dumps(v).encode().hex()}
        if path == "/auth/login":
            if body["password"] != "tajne":
                return out({"error": "nesprávné heslo"}, 401)
            self.tokens.add(t := f"t{len(self.tokens)}")
            return out({"ok": True, "token": t})
        if token not in self.tokens:
            return out({"error": "nepřihlášeno"}, 401)
        self.calls.append((arg["method"], path, body))
        if path == "/tvs":
            return out(self.tvs)
        if path == "/tvs/aa%3Abb":
            return out({**self.tvs[0], "online": True, "is_on": self.on, "ime": {"active": True, "value": "ahoj"}})
        if path.endswith("/inputs"):
            return out([{"id": "hdmi/1", "label": "HDMI 1"}])
        if body == {"key": "ch_up", "direction": "SHORT"}:
            return out({"error": "TV není připojená"}, 409)
        return out({"ok": True})


def test_homemote_plugin(tmp_path, monkeypatch):
    fake = FakeHomemote()
    monkeypatch.setattr(Plugins, "request", lambda self, pid, arg: fake.answer(pid, arg))
    store = Store(tmp_path / "c.json")
    pl = fake.pl = plugins(store, tmp_path)

    async def main():
        await pl.install((FOLDER / "homemote.js").read_text(encoding="utf-8"), "catalog")
        with pytest.raises(PluginError, match="nesprávné heslo"):
            await pl.signin("homemote", {"host": "10.0.0.60", "password": "x"})
        assert not pl.devices and not pl.allowed_hosts("homemote")
        assert [d["name"] for d in await pl.signin("homemote", {"host": "10.0.0.60", "password": "tajne"})] == ["Obývák"]
        (d,) = pl.devices
        assert d["kind"] == "tv" and d["config"] == {"host": "10.0.0.60"} and d["info"]["model"] == "Philips 55"
        stored = (tmp_path / "c.json").read_text(encoding="utf-8")
        assert "tajne" not in stored and '"t0"' in stored and "t0" not in json.dumps(pl.public())  # the password nowhere, the token not shown
        assert pl.sink.tv_view(d)["online"] is None
        await pl._ask_tv(d)
        v = pl.sink.tv_view(d)
        assert v["online"] and v["on"] and v["typed"] == "ahoj"
        fake.calls.clear()
        await pl.tv_key(d, "ok", "press")
        await pl.tv_key(d, "ok", "down")
        await pl.tv_key(d, "ok", "up")
        await pl.tv_key(d, "enter", "press")
        await pl.tv_text(d, "")
        assert [c[2] for c in fake.calls] == [{"key": "ok", "direction": "SHORT"}, {"key": "ok", "direction": "START_LONG"},
                                              {"key": "ok", "direction": "END_LONG"}, {"key": "KEYCODE_ENTER", "direction": "SHORT"}, {"text": ""}]
        assert await pl.tv_inputs(d) == [{"value": "hdmi/1", "name": "HDMI 1"}]
        await pl.tv_input(d, "hdmi/1")
        assert fake.calls[-1] == ("POST", "/tvs/aa%3Abb/inputs/select", {"id": "hdmi/1"})
        with pytest.raises(PluginError, match="není připojená"):
            await pl.tv_key(d, "ch_up", "press")
        fake.tokens.clear()  # signed out in Homemote
        await pl._ask_tv(d)
        assert pl.sink.tv_view(d)["online"]
        await pl._ask_tv(d)
        assert pl.sink.tv_view(d)["online"] is False and "odhlásil" in pl.sink.tv_view(d)["error"]
        d["name"] = "Televize"
        await pl.signin("homemote", {"host": "10.0.0.60", "password": "tajne"})  # again: the same device with a new token
        assert len(pl.devices) == 1 and d["name"] == "Televize"
        fake.on = False
        assert (await pl.test("homemote", {"host": "10.0.0.60"}, d["id"]))["on"] is False
        await pl.close()
    asyncio.run(main())


VIN = "TMBJR7NX0P0000001"


class FakeSkoda:
    """The MyŠkoda Public API: one car, one key."""
    def __init__(self):
        self.status, self.type, self.calls, self.sent, self.accepts = 200, None, 0, [], True
        self.vehicle = {
            "vin": VIN, "name": "Octavia", "licensePlate": "1AB 2345", "odometer": {"mileageInKm": 45210},
            "status": {"overall": {"doorsLocked": "NO", "locked": "NO", "doors": "CLOSED", "windows": "OPEN", "lights": "OFF"},
                       "detail": {"sunroof": "UNSUPPORTED", "trunk": "CLOSED", "bonnet": "CLOSED"},
                       "carCapturedTimestamp": "2026-12-28T18:30:00.123Z"},
            "parkingPosition": {"state": "PARKED", "gpsCoordinates": {"latitude": 50.1, "longitude": 14.4}, "formattedAddress": "Ulice 1, Praha"},
            "fuelStatus": {"carType": "GASOLINE", "totalRangeInKm": 540,
                           "primaryEngineRange": {"engineType": "GASOLINE", "currentFuelLevelInPercent": 62, "remainingRangeInKm": 540}}}

    async def answer(self, pid, arg):
        base = f"https://public.api.connect.skoda-auto.cz/api/v1/vehicles/{VIN}"
        self.calls += 1
        if arg["method"] == "POST":
            assert arg["url"] in (base + "/active-ventilation/start", base + "/active-ventilation/stop") and arg["headers"]["X-API-Key"] == "klic"
            self.sent.append(arg["url"].rpartition("/")[2])
            return {"status": 202, "headers": {}, "body": ""} if self.accepts else {
                "status": 429, "headers": {}, "body": json.dumps({"type": "x/vehicle-not-accepting-requests"}).encode().hex()}
        assert arg["url"] == base
        ok = self.status == 200 and arg["headers"]["X-API-Key"] == "klic"
        body = {"vehicle": self.vehicle, "errors": []} if ok else {"type": self.type or "x/api-key-not-authorized"}
        return {"status": 200 if ok else self.status if self.status != 200 else 403,
                "headers": {"x-api-key-expires-at": "2100-01-01T00:00:00Z"}, "body": json.dumps(body).encode().hex()}


def test_myskoda_plugin(tmp_path, monkeypatch):
    fake = FakeSkoda()
    monkeypatch.setattr(Plugins, "request", lambda self, pid, arg: fake.answer(pid, arg))
    store = Store(tmp_path / "c.json")
    pl = plugins(store, tmp_path)

    async def main():
        await pl.install((FOLDER / "myskoda.js").read_text(encoding="utf-8"), "catalog")
        with pytest.raises(PluginError, match="17 znaků"):
            await pl.signin("myskoda", {"vin": "123", "key": "klic"})
        with pytest.raises(PluginError, match="neplatí pro tohle auto"):
            await pl.signin("myskoda", {"vin": VIN, "key": "jiny"})
        await pl.signin("myskoda", {"vin": VIN.lower(), "key": " klic "})
        (d,) = pl.devices
        assert d["kind"] == "car" and d["name"] == "Octavia" and "klic" not in json.dumps(pl.public())
        await pl._ask_car(d)
        v = pl.sink.car_view(d, admin=True)
        assert v["online"] and v["locked"] is False and v["open"] == ["okna"] and v["windows"] == [0] and v["closed"] is False and v["lights"] is False
        assert (v["fuel"], v["battery"], v["range"], v["mileage"], v["moving"]) == (62, None, 540, 45210, False)
        assert v["time"] == pytest.approx(1798482600.123) and v["key_days"] > 10000
        assert v["position"] == {"lat": 50.1, "lon": 14.4, "address": "Ulice 1, Praha"} and pl.sink.car_view(d)["position"] is None
        assert v["vent"] is None  # this one cannot be ventilated from afar
        fake.vehicle |= {"operations": [{"name": "startActiveVentilation"}, {"name": "stopActiveVentilation"}], "activeVentilation": {"state": "OFF"}}
        await pl._ask_car(d)
        assert pl.sink.car_view(d)["vent"] is False
        await pl.car_vent(d, True)
        assert fake.sent == ["start"] and pl.sink.car_view(d)["vent"] is True and time.time() - pl.asked[d["id"]] < 300 - 60  # asked again, but not at once
        fake.accepts = False
        with pytest.raises(PluginError, match="zkus to za chvíli"):
            await pl.car_vent(d, False)
        assert pl.sink.car_view(d)["vent"] is True
        fake.vehicle["activeVentilation"] = {"state": "VENTILATION"}
        await pl._ask_car(d)
        assert pl.sink.car_view(d)["vent"] is True
        fake.status, fake.type = 401, "https://x/api-key-expired"
        await pl._ask_car(d)
        assert pl.sink.car_view(d)["online"]
        await pl._ask_car(d)
        v = pl.sink.car_view(d)
        assert v["online"] is False and "Platnost klíče skončila" in v["error"] and v["fuel"] == 62  # the last known values stay
        n = fake.calls
        pl.asked[d["id"]] = time.time()
        pl.save_device("myskoda", "car", "Auto", d["config"], d["id"])
        t = asyncio.create_task(pl.poll())
        await asyncio.sleep(0.2)
        assert fake.calls == n  # a new name does not cost a question
        t.cancel()
        fake.status, fake.vehicle = 200, {"vin": VIN}
        await pl._ask_car(d)
        v = pl.sink.car_view(d)
        assert v["online"] and all(v[k] is None for k in ("locked", "open", "closed", "fuel", "range", "time"))
        await pl.close()
    asyncio.run(main())


def test_zigbee_relay_with_two_channels_and_a_small_button(tmp_path):
    """Aqara Dual Relay Module T2 and Shelly BLU Button Tough 1 ZB, as Zigbee2MQTT describes them."""
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)
    pressed = []
    pl.sink.on_remote = lambda did, key, gesture: pressed.append((key, gesture))
    channel = lambda e: {"type": "switch", "endpoint": e, "features": [  # noqa: E731
        {"type": "binary", "property": f"state_{e}", "access": 7, "value_on": "ON", "value_off": "OFF"}]}
    action = {"type": "enum", "property": "action", "access": 1, "values": ["single", "double", "triple", "single_long", "double_long", "triple_long"]}

    async def main():
        await pl.install((FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8"), "catalog")
        pl.set_settings("zigbee2mqtt", {"topic": "z"})
        task = asyncio.create_task(pl.loop())
        await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
        mq.say("z/bridge/devices", [z2m_device("Gate", "0xa", channel("l1"), channel("l2")), z2m_device("Car", "0xb", action)])
        await until(lambda: len(pl.devices) == 3)
        by = {d["name"]: d for d in pl.devices}
        assert set(by) == {"Gate l1", "Gate l2", "Car"} and by["Car"]["info"]["keys"] == [
            {"id": "main", "native": ["click", "double", "triple", "hold"]}]
        mq.say("z/Gate", {"state_l1": "OFF", "state_l2": "ON"})
        await until(lambda: pl.sink.lights.get(by["Gate l2"]["id"], {}).get("on"))
        assert pl.sink.lights[by["Gate l1"]["id"]]["on"] is False
        job = asyncio.create_task(pl.set(by["Gate l1"]["id"], True, None))
        await until(lambda: ("z/Gate/set", {"state_l1": "ON"}) in mq.sent)
        mq.say("z/Gate", {"state_l1": "ON", "state_l2": "OFF"})
        assert (await job)["on"] is True
        mq.say("z/Car", {"action": "double"})
        await until(lambda: pressed)
        assert pressed == [("main", "double")]
        task.cancel()
        await pl.close()
    asyncio.run(main())


def test_zigbee_valve(tmp_path):
    """Heads of radiators of different makers; an air conditioner is not one of them."""
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)

    def climate(setpoint, modes, preset=None):
        f = [{"type": "numeric", "property": setpoint, "access": 7, "value_min": 5, "value_max": 30, "value_step": 0.5},
             {"type": "numeric", "property": "local_temperature", "access": 5},
             {"type": "enum", "property": "system_mode", "access": 7, "values": modes}]
        return {"type": "climate", "features": f + ([{"type": "enum", "property": "preset", "access": 7, "values": preset}] if preset else [])}

    async def main():
        await pl.install((FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8"), "catalog")
        pl.set_settings("zigbee2mqtt", {"topic": "z"})
        task = asyncio.create_task(pl.loop())
        await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
        mq.say("z/bridge/devices", [z2m_device("Okno", "0x1", climate("occupied_heating_setpoint", ["off", "auto", "heat"])),
                                    z2m_device("Dvere", "0x2", climate("current_heating_setpoint", ["heat"], ["schedule", "manual"])),
                                    z2m_device("Klima", "0x3", climate("occupied_heating_setpoint", ["off", "heat", "cool"]))])
        await until(lambda: len(pl.devices) == 2)
        a, b = (next(d for d in pl.devices if d["name"] == n) for n in ("Okno", "Dvere"))
        assert a["kind"] == "valve" and a["info"] == {"model": a["info"]["model"], "can": ["target"], "min": 5.0, "max": 30.0, "step": 0.5}
        mq.say("z/Okno", {"local_temperature": 21.5, "occupied_heating_setpoint": 22, "system_mode": "auto", "running_state": "heat",
                          "pi_heating_demand": 40, "battery": 80})
        await until(lambda: pl.sink.things.get(a["id"], {}).get("temp") == 21.5)
        assert {k: pl.sink.things[a["id"]][k] for k in ("target", "heats", "position", "battery", "online")} == {
            "target": 22, "heats": True, "position": 40, "battery": 80, "online": True}
        mq.say("z/Okno", {"system_mode": "off"})
        await until(lambda: pl.sink.things[a["id"]]["heats"] is False)
        await pl.set_thing(a, "target", 20.5)
        sets = [x for t, x in mq.sent if t == "z/Okno/set"]
        assert sets == [{"system_mode": "heat"}, {"occupied_heating_setpoint": 20.5}]
        mq.say("z/Dvere", {"preset": "schedule", "system_mode": "heat", "local_temperature": 19})
        await until(lambda: pl.sink.things.get(b["id"], {}).get("temp") == 19)
        await pl.set_thing(b, "target", 7)
        assert [x for t, x in mq.sent if t == "z/Dvere/set"] == [{"preset": "manual"}, {"current_heating_setpoint": 7}]
        task.cancel()
        await pl.close()
    asyncio.run(main())


def test_zigbee_blinds_and_soil(tmp_path):
    store, mq = Store(tmp_path / "c.json"), FakeMqtt()
    pl = mq.pl = plugins(store, tmp_path, mq)

    def cover(suffix="", position=True, tilt=False, stop=True):
        f = [{"type": "enum", "name": "state", "property": "state" + suffix, "access": 3, "values": ["OPEN", "CLOSE", *(["STOP"] if stop else [])]}]
        f += [{"type": "numeric", "name": "position", "property": "position" + suffix, "access": 7 if position else 1}]
        f += [{"type": "numeric", "name": "tilt", "property": "tilt" + suffix, "access": 7}] if tilt else []
        return {"type": "cover", "features": f}
    two = z2m_device("Modul", "0x3", cover("_left"))
    two["definition"]["exposes"].append(cover("_right"))
    garage = z2m_device("Vrata", "0x4", cover())
    garage["definition"]["description"] = "Garage door opener"

    async def main():
        await pl.install((FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8"), "catalog")
        await pl.prepare("zigbee2mqtt")
        pl.set_settings("zigbee2mqtt", {"topic": "z"})
        task = asyncio.create_task(pl.loop())
        await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
        mq.say("z/bridge/devices", [z2m_device("Roleta", "0x1", cover(stop=False, position=False)), z2m_device("Žaluzie", "0x2", cover(tilt=True)), two, garage,
                                    z2m_device("Záhon", "0x5", {"type": "numeric", "property": "soil_moisture", "access": 1})])
        await until(lambda: len([d for d in pl.devices if d["kind"] == "cover"]) == 4)
        by = {d["name"]: d for d in pl.devices if d["kind"] == "cover"}
        assert set(by) == {"Roleta", "Žaluzie", "Modul left", "Modul right"}
        assert by["Roleta"]["info"]["can"] == ["open", "close"] and by["Žaluzie"]["info"]["can"] == ["open", "close", "stop", "position", "tilt"]
        assert {d["name"] for d in pl.devices if d["kind"] == "gate"} == {"Roleta", "Žaluzie", "Vrata"}  # whoever has a gate on it keeps it
        st = lambda name: pl.sink.things.get(by[name]["id"], {})  # noqa: E731
        mq.say("z/Žaluzie", {"state": "OPEN", "position": 40, "tilt": 30, "battery": 80})
        await until(lambda: st("Žaluzie").get("position") == 40)
        assert st("Žaluzie")["state"] == "open" and st("Žaluzie")["tilt"] == 30 and st("Žaluzie")["battery"] == 80
        mq.say("z/Modul", {"state_left": "CLOSE", "position_left": 0})
        await until(lambda: st("Modul left").get("state") == "closed")
        assert "state" not in st("Modul right")
        mq.sent.clear()
        for name, action, value in (("Žaluzie", "close", None), ("Žaluzie", "position", 70), ("Žaluzie", "tilt", 10), ("Modul right", "open", None)):
            await pl.set_thing(by[name], action, value)
        assert mq.sent == [("z/Žaluzie/set", {"state": "CLOSE"}), ("z/Žaluzie/set", {"position": 70}), ("z/Žaluzie/set", {"tilt": 10}),
                           ("z/Modul/set", {"state_right": "OPEN"})]
        mq.say("z/Modul", {"position_right": 20})
        await until(lambda: st("Modul right").get("position") == 20)
        assert st("Modul right")["state"] == "opening"  # on its way
        mq.say("z/Modul", {"position_right": 100})
        await until(lambda: st("Modul right").get("state") == "open")
        mq.say("z/Záhon", {"soil_moisture": 42, "battery": 70})
        await until(lambda: pl.sink.reg.sensors["Záhon"].data.get("soil") == 42)
        assert pl.sink.reg.sensors["Záhon"].to_dict()["measures"] == ["soil"]
        task.cancel()
        await pl.close()
    asyncio.run(main())
