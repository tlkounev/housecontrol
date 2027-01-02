"""End-to-end test: real Mosquitto + backend process + simulated SLWF module and Zigbee2MQTT sensor.

Run:  pytest -q backend/tests   (needs `mosquitto` in PATH)
"""
import base64
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import paho.mqtt.client as paho
import pytest

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(cond, timeout=15.0, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = cond()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    raise AssertionError("timeout waiting for condition")


class FakeModule(BaseHTTPRequestHandler):
    """Minimal SLWF-01pro web API (firmware 0.1.6) for discovery tests."""
    settings_posts: list = []
    mqtt_host = ""
    update = {"installed": "0.1.6", "checked": True, "latest": "0.1.6", "available": False, "ts": 100}
    update_posts: list = []
    down = 0  # number of /api/status requests to fail (module restarting)
    web_pass = ""  # set through /api/settings; then requests without credentials get 401 (Basic, firmware <= 0.1.16)

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _denied(self) -> bool:
        if FakeModule.web_pass and not self.headers.get("Authorization"):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="SLWF"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        return False

    def do_GET(self):
        if self._denied():
            return
        if self.path == "/api/status" and FakeModule.down > 0:
            FakeModule.down -= 1
            self._json(503, {"error": "restarting"})
        elif self.path == "/api/status":
            self._json(200, {"name": "Ložnice", "hostname": "klima-loznice", "fw": "0.1.6", "device": "SMLIGHT SLWF-01pro v2.1",
                             "power": False, "mode": "off", "target": 22, "wifi": {"ip": "127.0.0.1"},
                             "mqtt": "connected" if FakeModule.mqtt_host else "disabled",
                             "mqtt_host": FakeModule.mqtt_host, "mqtt_port": 1883, "client_ip": self.client_address[0],
                             "update": FakeModule.update})
        elif self.path == "/api/settings":
            self._json(200, {"display_name": "Ložnice", "hostname": "klima-loznice", "beeper": False, "mqtt_host": FakeModule.mqtt_host,
                             "auth": self.headers.get("Authorization")})
        elif self.path.startswith("/api/logs"):
            self._json(200, {"last": 2, "lines": [{"seq": 1, "t": 5, "l": "I", "tag": "wifi", "msg": "Připojeno"}]})
        else:
            self._json(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n)) if n else {}
        if self._denied():
            return
        if self.path == "/api/settings":
            FakeModule.settings_posts.append(body)
            if "web_pass" in body:
                FakeModule.web_pass = body["web_pass"]
            FakeModule.mqtt_host = body.get("mqtt_host", FakeModule.mqtt_host)
            self._json(200, {"ok": True, "reboot": False})
        elif self.path == "/api/reboot":
            self._json(200, {"ok": True})
        elif self.path == "/api/update/check":
            FakeModule.update_posts.append("check")
            FakeModule.update = {**FakeModule.update, "latest": "0.1.8", "available": True, "ts": 200}
            FakeModule.down = 2  # the module restarts into its update mode and is unreachable for a while
            self._json(200, {"ok": True})
        elif self.path == "/api/update/install":
            FakeModule.update_posts.append("install")
            if not FakeModule.update["available"]:
                self._json(400, {"error": "není k dispozici novější verze"})
            else:
                self._json(200, {"ok": True})
        else:
            self._json(404, {})


@pytest.fixture(scope="module")
def env():
    if not shutil.which("mosquitto") and not os.environ.get("TEST_MQTT_PORT"):
        pytest.skip("mosquitto not installed")
    tmp = Path(tempfile.mkdtemp())
    hport = free_port()
    broker = None
    if os.environ.get("TEST_MQTT_PORT"):  # e.g. the system Mosquitto service in CI
        mport = int(os.environ["TEST_MQTT_PORT"])
    else:
        mport = free_port()
        conf = tmp / "mosquitto.conf"
        conf.write_text(f"listener {mport} 127.0.0.1\nallow_anonymous true\n")
        broker = subprocess.Popen(["mosquitto", "-c", str(conf)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def broker_up():
        with socket.create_connection(("127.0.0.1", mport), timeout=1):
            return True
    wait_for(broker_up, timeout=10)

    # simulated devices: SLWF module + Zigbee2MQTT
    received: list[tuple[str, str]] = []
    dev = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id="sim")
    dev.on_message = lambda c, u, m: received.append((m.topic, m.payload.decode()))
    dev.connect("127.0.0.1", mport)
    dev.subscribe("klima-obyvak/set")
    dev.subscribe("klima-obyvak/followme")
    dev.subscribe("zigbee2mqtt/bridge/request/#")
    z2m_devices = [
        {"type": "Coordinator", "friendly_name": "Coordinator", "ieee_address": "0x0"},
        {"type": "EndDevice", "friendly_name": "obyvak/teplota", "ieee_address": "0xa4c138",
         "definition": {"model": "MHO-C401N", "vendor": "Custom devices (DiY)", "description": "E-Ink thermometer",
                        "exposes": [{"type": "numeric", "property": "temperature", "access": 1, "unit": "°C"},
                                    {"type": "numeric", "property": "temperature_calibration", "access": 7, "value_min": -5, "value_max": 5, "unit": "°C"},
                                    {"type": "binary", "property": "show_smiley", "access": 7, "value_on": "SHOW", "value_off": "HIDE"}],
                        "options": [{"type": "numeric", "property": "temperature_precision", "access": 2, "value_min": 0, "value_max": 3}]}},
    ]

    def on_message(c, u, m):
        received.append((m.topic, m.payload.decode()))
        if not m.topic.startswith("zigbee2mqtt/bridge/request/"):
            return
        req, path = json.loads(m.payload or b"{}"), m.topic[len("zigbee2mqtt/bridge/request/"):]
        resp = {"status": "ok", "data": {}, "transaction": req.get("transaction")}
        if path == "permit_join":
            end = int((time.time() + req["time"]) * 1000) if req["time"] else None
            c.publish("zigbee2mqtt/bridge/info", json.dumps({"version": "2.7.0", "permit_join": req["time"] > 0, "permit_join_end": end}), retain=True)
            if req["time"]:
                ev = {"friendly_name": "0x00124b00aabbccdd", "ieee_address": "0x00124b00aabbccdd"}
                c.publish("zigbee2mqtt/bridge/event", json.dumps({"type": "device_joined", "data": ev}))
                c.publish("zigbee2mqtt/bridge/event", json.dumps({"type": "device_interview", "data": {**ev, "status": "successful", "supported": True,
                          "definition": {"model": "SNZB-02D", "vendor": "SONOFF", "description": "Temperature sensor"}}}))
        elif path == "device/rename":
            d = next((d for d in z2m_devices if d["friendly_name"] == req["from"]), None)
            if not d:
                resp = {"status": "error", "error": f"Device '{req['from']}' does not exist", "transaction": req.get("transaction")}
            else:
                d["friendly_name"] = req["to"]
                c.publish("zigbee2mqtt/bridge/devices", json.dumps(z2m_devices), retain=True)
        elif path == "device/options":
            if req["id"] != "obyvak/teplota":
                resp = {"status": "error", "error": "Device not found", "transaction": req.get("transaction")}
        elif path == "backup":  # its payload has to be empty, so there is no transaction either
            assert m.payload == b""
            z = io.BytesIO()
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("configuration.yaml", "network_key: tajny")
            resp = {"status": "ok", "data": {"zip": base64.b64encode(z.getvalue()).decode()}}
        elif path == "device/remove":
            z2m_devices[:] = [d for d in z2m_devices if d["friendly_name"] != req["id"]]
            c.publish("zigbee2mqtt/bridge/devices", json.dumps(z2m_devices), retain=True)
        c.publish("zigbee2mqtt/bridge/response/" + path, json.dumps(resp))

    dev.on_message = on_message
    dev.loop_start()
    state = {"name": "Obývák", "hostname": "klima-obyvak", "fw": "0.1.4", "device": "SMLIGHT SLWF-01pro v2.1", "link": True,
             "power": False, "mode": "off", "target": 22.0, "indoor": 21.0, "outdoor": 3.0, "fan": "auto", "swing": "off",
             "preset": "none", "wifi": {"ip": "10.0.0.202"}}
    dev.publish("klima-obyvak/state", json.dumps(state), retain=True)
    dev.publish("klima-obyvak/availability", "online", retain=True)
    dev.publish("zigbee2mqtt/bridge/devices", json.dumps(z2m_devices), retain=True)
    dev.publish("zigbee2mqtt/obyvak/teplota", json.dumps({"temperature": 20.37, "humidity": 45.2, "battery": 97, "linkquality": 120}), retain=True)
    time.sleep(0.3)

    fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeModule)
    threading.Thread(target=fake.serve_forever, daemon=True).start()

    envv = {**os.environ, "MODULE_HTTP_PORT": str(fake.server_address[1]), "MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(mport), "DATA_DIR": str(tmp / "data"), "HOST_STATUS_DIR": str(tmp / "host-status"),
            "FOLLOWME_INTERVAL": "2", "PUSH_RELAY": "off", "TZ": "Europe/Prague", "AUTH": "off", "PLUGIN_CATALOG_URL": "http://127.0.0.1:1/c.json", "BACKEND_MANIFEST_URL": "http://127.0.0.1:1/none", "FIRMWARE_MANIFEST_URL": "http://127.0.0.1:1/none",
            # no outside services in tests (audit Q1)
            "OPEN_METEO_URL": "http://127.0.0.1:1/om", "MET_URL": "http://127.0.0.1:1/met", "PHOTON_URL": "http://127.0.0.1:1",
            "DOCKER_SOCKET": str(tmp / "no-docker.sock"), "PRESENCE_AWAY_DELAY": "0"}
    proxy_ca = "/root/.ccr/ca-bundle.crt"  # only in the development sandbox (TLS-intercepting proxy)
    if "SSL_CERT_FILE" not in envv and os.access(proxy_ca, os.R_OK):
        envv["SSL_CERT_FILE"] = proxy_ca
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(hport)],
                           cwd=ROOT, env=envv, stdout=open(tmp / "backend.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{hport}"
    wait_for(lambda: httpx.get(base + "/api/info").json()["mqtt"]["connected"])
    for name in ("zigbee2mqtt", "slwf01pro"):
        src = (ROOT.parent / "plugins" / f"{name}.js").read_text(encoding="utf-8")
        r = httpx.post(base + "/api/plugins/install", json={"source": src}, timeout=40)
        assert r.status_code == 200, r.text
    yield {"base": base, "dev": dev, "received": received, "state": state, "tmp": tmp, "z2m_devices": z2m_devices}
    api.terminate()
    dev.loop_stop()
    if broker:
        broker.terminate()
    print((tmp / "backend.log").read_text()[-3000:])


def test_discovery(env):
    ov = wait_for(lambda: (o := httpx.get(env["base"] + "/api/overview").json())["acs"] and o["sensors"] and o["plugins"][0]["status"] and o)
    ac = ov["acs"][0]
    assert ac["id"] == "klima-obyvak" and ac["name"] == "Obývák" and ac["online"] is True
    s = ov["sensors"][0]
    assert s["name"] == "obyvak/teplota" and s["model"] == "MHO-C401N" and s["values"]["temperature"] == 20.37
    assert ov["plugins"][0]["id"] == "zigbee2mqtt" and ov["plugins"][0]["status"]["ok"] is True


def test_room_and_followme(env):
    r = httpx.post(env["base"] + "/api/rooms", json={"name": "Obývák", "ac": "klima-obyvak", "sensor": "obyvak/teplota", "followme": True})
    assert r.status_code == 200, r.text
    room = r.json()
    env["room"] = room["id"]
    # immediately on save and then on every sensor change
    wait_for(lambda: ("klima-obyvak/followme", "20.4") in env["received"])
    env["dev"].publish("zigbee2mqtt/obyvak/teplota", json.dumps({"temperature": 21.06}))
    wait_for(lambda: ("klima-obyvak/followme", "21.1") in env["received"])
    room = httpx.get(env["base"] + "/api/rooms").json()[0]
    assert room["followme_status"]["value"] == 21.1
    assert room["sensor_state"]["values"]["humidity"] == 45.2
    # periodic re-send (FOLLOWME_INTERVAL=2 s)
    n = env["received"].count(("klima-obyvak/followme", "21.1"))
    wait_for(lambda: env["received"].count(("klima-obyvak/followme", "21.1")) > n, timeout=6)


def test_control(env):
    r = httpx.post(env["base"] + "/api/acs/klima-obyvak/control", json={"power": True, "mode": "heat", "target": 23.5, "evil": 1})
    assert r.status_code == 200, r.text
    msg = wait_for(lambda: next((p for t, p in env["received"] if t == "klima-obyvak/set"), None))
    assert json.loads(msg) == {"power": True, "mode": "heat", "target": 23.5}
    assert httpx.post(env["base"] + "/api/acs/neexistuje/control", json={"power": True}).status_code == 404
    assert httpx.post(env["base"] + "/api/acs/klima-obyvak/control", json={"evil": 1}).status_code == 400


def test_state_update(env):
    st = {**env["state"], "power": True, "mode": "heat", "target": 23.5}
    env["dev"].publish("klima-obyvak/state", json.dumps(st), retain=True)
    wait_for(lambda: httpx.get(env["base"] + "/api/acs").json()[0]["state"]["mode"] == "heat")
    env["dev"].publish("klima-obyvak/availability", "offline", retain=True)
    wait_for(lambda: httpx.get(env["base"] + "/api/acs").json()[0]["online"] is False)
    env["dev"].publish("klima-obyvak/availability", "online", retain=True)


def test_schedule(env):
    now = datetime.now(ZoneInfo("Europe/Prague"))
    if now.second > 40:  # the entry must still be due when the scheduler ticks (it fires within the same minute)
        time.sleep(62 - now.second)
        now = datetime.now(ZoneInfo("Europe/Prague"))
    entry = {"time": now.strftime("%H:%M"), "days": [now.weekday()], "action": {"power": True, "mode": "cool", "target": 24}}
    bad = httpx.put(f"{env['base']}/api/rooms/{env['room']}/schedule", json=[{"time": "25:00", "days": [1], "action": {"power": True}}])
    assert bad.status_code == 400
    r = httpx.put(f"{env['base']}/api/rooms/{env['room']}/schedule", json=[entry])
    assert r.status_code == 200, r.text
    assert r.json()["schedule"][0]["action"] == {"power": True, "mode": "cool", "target": 24.0}
    wait_for(lambda: any(t == "klima-obyvak/set" and json.loads(p).get("mode") == "cool" for t, p in env["received"]), timeout=30)
    log = httpx.get(env["base"] + "/api/overview").json()["schedule_log"]
    assert log and log[0]["result"] == "ok"
    # persisted to disk
    data = json.loads((env["tmp"] / "data" / "config.json").read_text())
    assert data["rooms"][0]["schedule"][0]["time"] == entry["time"] and data["rooms"][0]["schedule"][0]["end"] == "24:00"
    bad = httpx.put(f"{env['base']}/api/rooms/{env['room']}/schedule",
                    json=[{"time": "08:00", "end": "06:00", "days": [1], "action": {"power": False}}])
    assert bad.status_code == 400


def test_schedule_migration():
    from app.automation import schedule_with_ends
    old = [{"id": "a", "days": [0, 1], "time": "06:00", "action": {"power": True, "mode": "heat", "target": 21}},
           {"id": "b", "days": [0, 1], "time": "22:00", "action": {"power": False}},
           {"id": "c", "days": [5], "time": "08:00", "action": {"target": 20}}]
    new = schedule_with_ends(old)
    seg = {(tuple(e["days"]), e["time"]): (e["end"], e["action"]) for e in new}
    assert seg[((0, 1), "06:00")] == ("22:00", {"power": True, "mode": "heat", "target": 21})
    assert seg[((0, 1), "22:00")] == ("24:00", {"power": False})
    assert seg[((0, 1), "00:00")] == ("06:00", {"power": False})
    assert seg[((5,), "08:00")][0] == "24:00" and seg[((5,), "00:00")] == ("08:00", {"target": 20})


def test_firmware(env):
    f = httpx.get(env["base"] + "/api/firmware", timeout=30).json()
    if not f["latest"]:
        pytest.skip(f"GitHub not reachable: {f['error']}")
    assert f["modules"][0]["fw"] == "0.1.4"
    r = httpx.get(env["base"] + f["download"], timeout=120)
    assert r.status_code == 200 and len(r.content) == f["size"]


def test_ui(env):
    r = httpx.get(env["base"] + "/")
    assert r.status_code == 200 and "housecontrol" in r.text


def test_discovery_and_configure(env):
    base = env["base"]
    r = httpx.put(base + "/api/discovery", json={"subnet": "10.0.0.0/16", "auto": False})
    assert r.status_code == 400  # too many addresses
    r = httpx.put(base + "/api/discovery", json={"subnet": "127.0.0.1/32", "broker": "", "auto": False})
    assert r.status_code == 200, r.text
    d = httpx.post(base + "/api/discovery/scan", timeout=30).json()
    assert [m["hostname"] for m in d["results"]] == ["klima-loznice"]
    assert d["results"][0]["needs_broker"] is True
    assert d["settings"]["broker"] == "127.0.0.1"  # learned from the module's client_ip
    d = httpx.post(base + "/api/discovery/configure", json={}, timeout=30).json()
    assert d["configured"] == [{"ip": "127.0.0.1", "ok": True}]
    assert FakeModule.settings_posts[-1] == {"mqtt_host": "127.0.0.1", "mqtt_port": 1883}
    d = httpx.post(base + "/api/discovery/scan", timeout=30).json()
    assert d["results"][0]["needs_broker"] is False and d["results"][0]["mqtt"] == "connected"
    assert "password" not in d["settings"] and d["settings"]["password_set"] is False
    # the old address of a moved module can be dropped from the list, a new search finds it again if it answers
    assert httpx.delete(base + "/api/discovery/results/192.0.2.99").json()["results"] == d["results"]
    assert httpx.delete(base + "/api/discovery/results/127.0.0.1").json()["results"] == []
    assert httpx.get(base + "/api/discovery").json()["results"] == []
    assert len(httpx.post(base + "/api/discovery/scan", timeout=30).json()["results"]) == 1


def test_zigbee_pairing_rename_and_persistence(env):
    base = env["base"]
    z = httpx.post(base + "/api/pairing/zigbee2mqtt", json={"time": 120}).json()
    assert 100 < z["left"] <= 120
    ev = wait_for(lambda: [e for e in httpx.get(base + "/api/pairing/zigbee2mqtt").json()["events"] if e["type"] == "device_interview"])
    assert ev[0]["status"] == "successful" and ev[0]["model"] == "SNZB-02D"
    assert httpx.post(base + "/api/pairing/zigbee2mqtt", json={"time": 0}).json()["left"] == 0
    # rename the room's sensor: Zigbee2MQTT gets the request, values and the room link follow
    before = {x["name"]: x for x in httpx.get(base + "/api/sensors").json()}["obyvak/teplota"]["values"]
    r = httpx.post(base + "/api/sensors/obyvak%2Fteplota/rename", json={"name": "Obývák teploměr"})
    assert r.status_code == 200, r.text
    assert any(t == "zigbee2mqtt/bridge/request/device/rename" for t, _ in env["received"])
    ov = httpx.get(base + "/api/overview").json()
    s = {x["name"]: x for x in ov["sensors"]}
    assert "obyvak/teplota" not in s and s["Obývák teploměr"]["values"] == before
    room = ov["rooms"][0]
    assert room["sensor"] == "Obývák teploměr" and room["sensor_state"]["values"] == before
    # unknown sensor and errors from Zigbee2MQTT
    assert httpx.post(base + "/api/sensors/nic/rename", json={"name": "x"}).status_code == 404
    # sensor values are persisted for the next start
    saved = json.loads((env["tmp"] / "data" / "sensors.json").read_text())
    assert saved["Obývák teploměr"]["data"]["temperature"] == before["temperature"]
    # rename back so other tests keep their names
    assert httpx.post(base + "/api/sensors/Ob%C3%BDv%C3%A1k%20teplom%C4%9Br/rename", json={"name": "obyvak/teplota"}).status_code == 200


def test_regulation_and_room_control(env):
    base = env["base"]
    room = httpx.get(base + "/api/rooms").json()[0]
    for reg, src in (("ac", "ac"), ("ir", "sensor"), ("offset", "sensor")):
        r = httpx.put(f"{base}/api/rooms/{room['id']}", json={**room, "regulation": reg}).json()
        assert r["regulation"] == reg and r["temp_source"] == src and r["followme"] == (reg == "ir")
    assert httpx.put(f"{base}/api/rooms/{room['id']}", json={**room, "regulation": "x", "sensor": None}).json()["regulation"] == "ac"
    httpx.put(f"{base}/api/rooms/{room['id']}", json={**room, "regulation": "offset"})
    # desired room temperature is stored; with "offset" it is not sent to the AC as is
    env["received"].clear()
    r = httpx.post(f"{base}/api/rooms/{room['id']}/control", json={"target": 22.3, "power": True, "mode": "heat"})
    assert r.status_code == 200, r.text
    assert r.json()["target"] == 22.5 and r.json()["ac"] == {"power": True, "mode": "heat"}
    wait_for(lambda: any(t == "klima-obyvak/set" and json.loads(p) == {"power": True, "mode": "heat"} for t, p in env["received"]))
    assert httpx.get(base + "/api/rooms").json()[0]["target"] == 22.5
    assert httpx.post(f"{base}/api/rooms/{room['id']}/control", json={"mode": "bogus"}).status_code == 400


def test_module_firmware_update_unknown_ip(env):
    assert httpx.post(env["base"] + "/api/modules/192.0.2.99/firmware-update").status_code == 404


def test_tile_icon(env):
    url, body = env["base"] + "/api/rooms", {"name": "Ikona"}
    r = httpx.post(url, json={**body, "icon": "sofa", "show": "both"}).json()
    assert (r["icon"], r["show"]) == ("sofa", "both")
    r = httpx.put(f"{url}/{r['id']}", json=body).json()  # an older page does not send it: stays
    assert (r["icon"], r["show"]) == ("sofa", "both")
    for bad in ({"icon": "<b>"}, {"icon": 5}, {"icon": "sofa", "show": "big"}):
        assert httpx.put(f"{url}/{r['id']}", json={**body, **bad}).status_code == 400
    r = httpx.put(f"{url}/{r['id']}", json={**body, "icon": "", "show": "icon"}).json()  # nothing to show without an icon
    assert (r["icon"], r["show"]) == ("", "text")
    httpx.delete(f"{url}/{r['id']}")
    ui = env["base"] + "/api/ui"
    looks = {"plans": {"icon": "star", "show": "icon"}, "settings": {"icon": "gear", "show": "both"}}
    assert httpx.put(ui, json={"tile_looks": looks}).json()["tile_looks"] == looks
    for bad in ([], {"outdoor": {"icon": "sun"}}, {"plans": {"icon": "<b>"}}, {"plans": "star"}):
        assert httpx.put(ui, json={"tile_looks": bad}).status_code == 400
    httpx.put(ui, json={"tile_looks": {}})


def test_ui_settings(env):
    base = env["base"]
    ov = httpx.get(base + "/api/overview").json()
    assert ov["ui"] == {"tile_order": [], "outdoor_sources": None, "hidden_tiles": [], "temp_unit": "C", "tile_looks": {},
                        "areas": [{"id": "home", "name": "Home", "icon": "home"}, {"id": "setup", "name": "Settings", "icon": "gear"}],
                        "tile_area": dict.fromkeys(("plans", "scenes", "rules", "notify", "settings", "admin"), "setup"),
                        "lang": None, "skin": "glass", "hand": "right"}  # until a user chooses
    assert httpx.put(base + "/api/ui", json={"temp_unit": "K"}).status_code == 400
    assert httpx.put(base + "/api/ui", json={"skin": "neon"}).status_code == 400
    assert httpx.put(base + "/api/ui", json={"skin": "glass"}).json()["skin"] == "glass"
    assert httpx.get(base + "/api/overview").json()["ui"]["skin"] == "glass"
    assert httpx.put(base + "/api/ui", json={"skin": ""}).json()["skin"] == ""
    looks = set(re.findall(r'"(skins\.css[^"]*)"', httpx.get(base + "/").text))
    assert len(looks) == 1 and re.fullmatch(r"skins\.css\?v=[0-9a-f]{12}", *looks)  # changes with the file
    assert httpx.get(base + "/" + looks.pop()).status_code == 200
    assert httpx.put(base + "/api/ui", json={"temp_unit": "F"}).json()["temp_unit"] == "F"
    httpx.put(base + "/api/ui", json={"temp_unit": "C", "tile_looks": {}})
    assert httpx.put(base + "/api/ui", json={"hidden_tiles": ["plans", "settings"]}).json()["hidden_tiles"] == ["plans"]
    httpx.put(base + "/api/ui", json={"hidden_tiles": []})
    room = ov["rooms"][0]["id"]
    r = httpx.put(base + "/api/ui", json={"tile_order": ["outdoor", f"room:{room}", "settings", "plans", "outdoor"],
                                          "outdoor_sources": ["ac:klima-obyvak", "sensor:obyvak/teplota"]})
    assert r.status_code == 200
    assert r.json()["tile_order"] == ["outdoor", f"room:{room}", "settings", "plans"]
    assert httpx.put(base + "/api/ui", json={"outdoor_sources": ["foo:bar"]}).status_code == 400
    assert httpx.put(base + "/api/ui", json={"tile_order": "x"}).status_code == 400
    # areas: a tile of a removed area belongs to the first one again
    two = [{"id": "main", "name": "", "icon": "home"}, {"id": "a1", "name": "Ložnice"}]
    u = httpx.put(base + "/api/ui", json={"areas": two, "tile_area": {"plans": "a1", "outdoor": "nic"}}).json()
    assert u["areas"][1] == {"id": "a1", "name": "Ložnice", "icon": ""} and u["tile_area"] == {"plans": "a1"}
    assert u["tile_order"] == r.json()["tile_order"]
    for bad in ({"areas": [{"id": "a", "name": ""}]}, {"areas": [{"id": "A b", "name": "x"}]}, {"areas": [two[0], two[0]]},
                {"areas": [{"id": "a", "name": "x", "icon": "<b>"}]}, {"areas": "x"}, {"tile_area": {"plans": 1}}, {"tile_area": []}):
        assert httpx.put(base + "/api/ui", json=bad).status_code == 400, bad
    assert httpx.put(base + "/api/ui", json={"areas": []}).json()["tile_area"] == {}
    # renaming a sensor keeps it among the outdoor sources
    assert httpx.post(base + "/api/sensors/obyvak%2Fteplota/rename", json={"name": "venku"}).status_code == 200
    assert httpx.get(base + "/api/overview").json()["ui"]["outdoor_sources"] == ["ac:klima-obyvak", "sensor:venku"]
    assert httpx.post(base + "/api/sensors/venku/rename", json={"name": "obyvak/teplota"}).status_code == 200


def test_history_endpoint(env):
    base = env["base"]
    room = httpx.get(base + "/api/rooms").json()[0]["id"]
    h = wait_for(lambda: (lambda j: j if j["points"] else None)(httpx.get(f"{base}/api/rooms/{room}/history?hours=24").json()), timeout=75)
    assert h["points"][-1]["temp"] is not None and h["end"] - h["start"] == 86400
    long = httpx.get(f"{base}/api/rooms/{room}/history?hours=100000").json()
    assert long["end"] - long["start"] == 35 * 86400
    assert httpx.get(f"{base}/api/rooms/nope/history").status_code == 404


def test_location_and_outdoor_history(env):
    base = env["base"]
    assert httpx.put(base + "/api/location", json={"lat": 200, "lon": 14}).status_code == 400
    r = httpx.put(base + "/api/location", json={"lat": 50.0755, "lon": 14.4378}, timeout=30).json()
    assert {k: r["location"][k] for k in ("lat", "lon")} == {"lat": 50.0755, "lon": 14.4378}  # + "place" when Photon is reachable
    assert httpx.put(base + "/api/location", json={"lat": None, "lon": None}, timeout=30).json()["location"] is None
    # samples are taken on the minute: the first one may still lack a source that came online just before it
    want = {"ac:klima-obyvak", "sensor:obyvak/teplota"}
    keys = wait_for(lambda: (lambda k: k if want <= k else None)(
        {s["key"] for s in httpx.get(base + "/api/outdoor/history?hours=24").json()["series"]}), timeout=75)
    assert want <= keys


def test_presence_api(env):
    base = env["base"]
    assert httpx.put(base + "/api/location", json={"lat": 50.08, "lon": 14.43}, timeout=30).status_code == 200
    assert httpx.put(base + "/api/presence", json={"radius": 10}).status_code == 400
    p = httpx.put(base + "/api/presence", json={"enabled": True, "radius": 400, "away_temp": 16.5}).json()
    assert p["radius"] == 400 and p["away_temp"] == 16.5 and p["away"] is False
    d = httpx.post(base + "/api/presence/devices", json={"name": "Pixel"}).json()
    assert httpx.put(f"{base}/api/presence/devices/{d['id']}", json={"name": "Ondrův Pixel"}).json()["devices"][0]["name"] == "Ondrův Pixel"
    assert d["lat"] == 50.08 and d["radius"] == 400 and d["token"]
    h = {"Authorization": f"Bearer {d['token']}", "CF-Ray": "test"}  # through the tunnel, not the home network
    assert httpx.get(base + "/api/presence/config").status_code == 401
    assert httpx.get(base + "/api/presence/config", headers=h).json()["enabled"] is True
    assert httpx.post(base + "/api/presence/report", headers=h, json={"home": False}).json()["away"] is True
    ov = httpx.get(base + "/api/overview").json()
    assert ov["presence"] == {"enabled": True, "away": True, "away_temp": 16.5}
    assert httpx.post(base + "/api/presence/report", headers=h, json={"home": True}).json()["away"] is False
    # straight through the home network: home even when the position says otherwise; lan:false clears it
    lan_h = {"Authorization": h["Authorization"]}
    assert httpx.post(base + "/api/presence/report", headers=lan_h, json={"home": False}).json()["away"] is False
    assert httpx.get(base + "/api/presence").json()["devices"][0]["why"] == "lan"
    assert httpx.post(base + "/api/presence/report", headers=h, json={"home": False}).json()["away"] is False  # LAN still fresh
    assert httpx.post(base + "/api/presence/report", headers=h, json={"home": False, "lan": False}).json()["away"] is True
    # position shared by the phone's owner: on the admin's map; null turns it off; nonsense is refused
    fix = {"lat": 50.1, "lon": 14.4, "acc": 25, "ts": int(time.time() * 1000) - 60000}
    assert httpx.post(base + "/api/presence/report", headers=h, json={"loc": fix}).status_code == 200
    loc = httpx.get(base + "/api/presence").json()["devices"][0]["loc"]
    assert loc["lat"] == 50.1 and loc["acc"] == 25 and 55 <= loc["age"] <= 120
    assert httpx.post(base + "/api/presence/report", headers=h, json={"loc": {"lat": 99, "lon": 0, "ts": 1}}).status_code == 400
    assert httpx.post(base + "/api/presence/report", headers=h, json={"loc": None}).status_code == 200
    assert httpx.get(base + "/api/presence").json()["devices"][0]["loc"] is None
    assert httpx.delete(f"{base}/api/presence/devices/{d['id']}").status_code == 200
    assert httpx.post(base + "/api/presence/report", headers=h, json={"home": False}).status_code == 401
    httpx.put(base + "/api/presence", json={"enabled": False})


def test_notifications_api(env):
    base = env["base"]
    n = httpx.get(base + "/api/notify").json()
    assert n["instant"] is False  # PUSH_RELAY=off
    assert {g["id"] for g in n["groups"]} >= {"climate", "car"} and n["rules"] == [] and "home" in {s["id"] for s in n["subjects"]}
    assert httpx.put(base + "/api/notify", json={"rules": [{"subject": "home", "prop": "anyone", "op": "below", "value": 1}]}).status_code == 400
    r = httpx.put(base + "/api/notify", json={"ready": {"climate": True}, "quiet": {"from": "22:00", "to": "06:00"},
                                              "rules": [{"subject": "home", "prop": "anyone", "op": "is", "value": False}]}).json()
    assert r["ready"]["climate"] and not r["ready"]["tv"] and r["rules"][0]["id"] and r["quiet"]["to"] == "06:00"
    d = httpx.post(base + "/api/notify/devices", json={"name": "Pixel"}).json()
    phone = {"Authorization": "Bearer " + d["token"]}
    assert httpx.post(base + "/api/notify/test").json()["ok"]
    (m,) = httpx.post(base + "/api/notify/pull", json={"ack": 0}, headers=phone).json()["items"]
    assert m["title"] == "Housecontrol" and m["quiet"] is False
    assert httpx.post(base + "/api/notify/pull", json={"ack": m["id"]}, headers=phone).json()["items"] == []
    assert httpx.post(base + "/api/notify/pull", json={"ack": 0}).status_code == 401
    assert httpx.delete(f"{base}/api/notify/devices/{d['id']}").json()["devices"] == []
    assert httpx.post(base + "/api/notify/pull", json={"ack": 0}, headers=phone).status_code == 401
    httpx.put(base + "/api/notify", json={})


def test_backup_and_restore_on_a_new_machine(env, tmp_path):
    base = env["base"]
    room = httpx.post(base + "/api/rooms", json={"name": "Ze zálohy"}).json()
    b = httpx.post(base + "/api/backup", json={"password": "tajneheslo"}, timeout=40).json()
    assert b["missing"] == [] and b["name"].endswith(".hcbackup")
    r = httpx.get(f"{base}/api/backup/{b['id']}")
    assert b["name"] in r.headers["content-disposition"] and len(r.content) == b["size"]
    assert httpx.get(base + "/api/backup/jina").status_code == 404
    assert httpx.post(base + "/api/backup", json={"password": "x"}).status_code == 400
    httpx.delete(f"{base}/api/rooms/{room['id']}")

    # a new installation: no account yet, the restore is allowed from the home network; Docker (here the test) starts it again
    port, data = free_port(), tmp_path / "new"
    new = f"http://127.0.0.1:{port}"
    envv = {**os.environ, "PUSH_RELAY": "off", "MQTT_HOST": "127.0.0.1", "MQTT_PORT": "1", "DATA_DIR": str(data), "PLUGIN_CATALOG_URL": "http://127.0.0.1:1/c.json",
            "BACKEND_MANIFEST_URL": "http://127.0.0.1:1/none", "FIRMWARE_MANIFEST_URL": "http://127.0.0.1:1/none", "HOME_NETS": "127.0.0.0/8"}

    def run():
        p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=envv)
        wait_for(lambda: httpx.get(new + "/api/auth/status").status_code == 200)
        return p
    p = run()
    try:
        def restore(password, **kw):
            return httpx.post(new + "/api/backup/restore", content=r.content, headers={"X-Backup-Password": password, **kw}, timeout=40)
        assert restore("tajneheslo", **{"CF-Ray": "x"}).status_code == 403
        assert "Špatné heslo" in restore("spatne", **{"Accept-Language": "cs"}).json()["error"]
        assert restore("tajneheslo").json()["plugins"] == ["zigbee2mqtt"]
        assert p.wait(20) is not None
        p = run()
        conf = json.loads((data / "config.json").read_text(encoding="utf-8"))
        assert "Ze zálohy" in [x["name"] for x in conf["rooms"]] and {"zigbee2mqtt", "slwf01pro"} <= set(conf["plugins"])
        assert (data / "restore" / "zigbee2mqtt" / "configuration.yaml").read_text() == "network_key: tajny"
        httpx.post(new + "/api/auth/setup", json={"username": "ondra", "password": "tajneheslo1"})
        assert restore("tajneheslo").status_code == 401  # there is an account now
    finally:
        p.terminate()


def test_languages(env):
    base = env["base"]

    def get(lang=None, cookie=None, **kw):
        h = {"Accept-Language": lang or "xx", **({"Cookie": f"hc_lang={cookie}"} if cookie else {}), **kw}
        return httpx.get(base + "/", headers=h)
    r = get("sk-SK,sk;q=0.9")
    assert '<html lang="sk">' in r.text and "Nastavenia" in r.text and r.cookies["hc_lang"] == "sk"
    assert get("sk", **{"If-None-Match": r.headers["etag"]}).status_code == 304
    assert '<html lang="en">' in get("sk", "en").text and '<html lang="cs">' in get("cs").text
    assert "Pozvánka" not in httpx.get(base + "/pozvanka", headers={"Accept-Language": "en"}).text
    assert httpx.get(base + "/flags/sk.svg").status_code == 200
    err = httpx.delete(base + "/api/rooms/nic", headers={"Cookie": "hc_lang=en", "Accept-Language": "cs"}).json()["error"]
    assert err == "Room not found"
    assert httpx.put(base + "/api/ui", json={"lang": "xx"}).status_code == 400
    assert httpx.put(base + "/api/ui", json={"lang": "sk"}).json()["lang"] == "sk"
    assert '<html lang="sk">' in get("cs", "en").text  # what the user has chosen wins on every device
    n = httpx.get(base + "/api/notify", headers={"Cookie": "hc_lang=sk"}).json()
    assert {g["name"] for g in n["groups"]} >= {"Svetlá"} and n["props"]["on"]["states"] == ["zapnuté", "vypnuté"]
    httpx.put(base + "/api/ui", json={"lang": "cs"})


def test_panel(env):
    base = env["base"]
    with httpx.Client(base_url=base) as display:
        r = display.get("/panel")
        code = re.search(r"<div>(\d{3}) (\d{3})</div>", r.text)
        cookie = r.headers["set-cookie"].lower()
        assert r.status_code == 200 and "path=/panel" in cookie and "httponly" in cookie and "samesite=lax" in cookie
        ask = {"X-Housecontrol": "panel"}
        assert display.post("/panel/view", json={}).status_code == 403
        assert display.post("/panel/view", json={}, headers=ask).json() == {"code": True}
        assert httpx.post(base + "/panel/view", json={}, headers=ask).json() == {"reload": True}
        room = httpx.get(base + "/api/overview").json()["rooms"][0]
        body = {"code": "".join(code.groups()), "name": "Kindle", "tiles": ["room:" + room["id"]]}
        assert httpx.post(base + "/api/panels", json={**body, "code": "x"}).status_code == 404
        pid = httpx.post(base + "/api/panels", json=body).json()["id"]
        assert httpx.post(base + "/api/panels", json=body).status_code in (400, 404)
        v = display.post("/panel/view", json={}, headers=ask).json()
        assert room["name"] in v["html"] and room["name"] in display.get("/panel").text
        bad = display.post("/panel/view", json={"do": {"k": "light:x", "a": "toggle"}}, headers=ask).json()
        assert bad["failed"] and bad["v"] == v["v"]
        got = httpx.get(base + "/api/panels").json()
        assert got["panels"][0]["seen"] and not got["panels"][0]["doors"] and got["choices"]
        assert httpx.put(f"{base}/api/panels/{pid}", json={"name": "Chodba", "tiles": [], "doors": True}).status_code == 200
        assert "Chodba" in display.get("/panel").text
        assert httpx.delete(f"{base}/api/panels/{pid}").status_code == 200
        assert display.post("/panel/view", json={}, headers=ask).json() == {"reload": True}
        assert display.get("/panel/panel.js").status_code == 200


def test_sensor_tiles_gates_and_locks(env):
    base, dev, devices = env["base"], env["dev"], env["z2m_devices"]
    flag = lambda p: {"type": "binary", "property": p, "access": 1, "value_on": True, "value_off": False}  # noqa: E731
    new = lambda n, uid, *e: {"type": "EndDevice", "friendly_name": n, "ieee_address": uid,  # noqa: E731
                              "definition": {"model": "M", "vendor": "V", "exposes": list(e), "options": []}}
    mine = [new("okno", "0xa1", flag("contact")), new("kour", "0xa2", flag("smoke"), {"type": "numeric", "property": "co_ppm", "access": 1}),
            new("vzduch", "0xa3", {"type": "numeric", "property": "co2", "access": 1}, {"type": "numeric", "property": "no2", "access": 1, "unit": "ppb"}),
            new("brana", "0xa4", {"type": "cover", "features": [{"type": "enum", "property": "state", "values": ["OPEN", "CLOSE", "STOP"], "access": 7},
                                                               {"type": "numeric", "property": "position", "access": 7}]}),
            new("dvere", "0xa5", {"type": "lock", "features": [{"type": "binary", "property": "state", "value_on": "LOCK", "value_off": "UNLOCK", "access": 7}]})]
    devices += mine
    say = lambda n, v: dev.publish("zigbee2mqtt/" + n, json.dumps(v))  # noqa: E731
    over = lambda: httpx.get(base + "/api/overview").json()  # noqa: E731
    try:
        dev.subscribe("zigbee2mqtt/+/set")
        dev.publish("zigbee2mqtt/bridge/devices", json.dumps(devices), retain=True)
        wait_for(lambda: {"okno", "kour", "vzduch"} <= {s["name"] for s in over()["sensors"]})
        assert next(s for s in over()["sensors"] if s["name"] == "kour")["measures"] == ["smoke", "co"]  # before it says anything
        for bad in ({"kind": "contact", "sensors": ["kour"]}, {"kind": "contact", "sensors": None}, {"kind": "x", "sensors": ["okno"]},
                    {"kind": "contact", "sensors": ["okno"], "name": ""}):
            assert httpx.post(base + "/api/sensor-tiles", json={"name": "Okna", **bad}).status_code == 400
        tiles = {k: httpx.post(base + "/api/sensor-tiles", json={"name": k, "kind": k, "sensors": [n]}).json()["id"]
                 for k, n in (("contact", "okno"), ("smoke", "kour"), ("air", "vzduch"))}
        tile = lambda k: next(t for t in over()["sensor_tiles"] if t["id"] == tiles[k])  # noqa: E731
        assert tile("contact")["online"] is False and tile("contact")["sensors"][0]["open"] is None
        say("okno", {"contact": True, "battery": 14})
        say("kour", {"smoke": False, "co_ppm": 0})
        say("vzduch", {"co2": 640, "no2": 100})
        wait_for(lambda: tile("air")["main"])
        assert tile("contact")["open"] == 0 and tile("smoke")["alarm"] == [] and tile("smoke")["online"]
        assert tile("air")["main"] == {"key": "no2", "value": 188.0, "level": 1}  # µg/m³
        say("okno", {"contact": False})
        say("kour", {"smoke": True, "co_ppm": 120})
        wait_for(lambda: tile("contact")["open"] == 1 and tile("smoke")["alarm"] == ["smoke", "co"])
        log = httpx.get(f"{base}/api/sensor-tiles/{tiles['contact']}/log").json()["events"]
        assert [(e["sensor"], e["on"]) for e in log] == [("okno", False), ("okno", True)]
        assert httpx.get(f"{base}/api/sensor-tiles/{tiles['air']}/log?hours=24").json() == {"air": {"vzduch": {}}}  # sampled once in 5 minutes
        # gates and locks have a tile only when the administrator wants it
        gate, lock = (next(d for d in over()["doors"] if d["kind"] == k) for k in ("gate", "lock"))
        assert gate["tile"] is False and gate["state"] is None and gate["stop"] and lock["locked"] is None
        assert httpx.put(f"{base}/api/doors/{gate['id']}", json={"name": "Brána", "tile": True, "allowed": ["nikdo"]}).status_code == 400
        assert httpx.put(f"{base}/api/doors/{gate['id']}", json={"name": "Brána", "tile": True, "allowed": [], "icon": "gate"}).json()["name"] == "Brána"
        say("brana", {"state": "CLOSE", "position": 0})
        say("dvere", {"state": "LOCK", "battery": 76})
        door = lambda d: next(x for x in over()["doors"] if x["id"] == d["id"])  # noqa: E731
        wait_for(lambda: door(gate)["state"] == "closed" and door(lock)["locked"] is True)
        assert httpx.post(f"{base}/api/doors/{gate['id']}/control", json={"action": "unlock"}).status_code == 400
        assert httpx.post(f"{base}/api/doors/{gate['id']}/control", json={"action": "open"}).json()["state"] == "opening"
        wait_for(lambda: ("zigbee2mqtt/brana/set", '{"state":"OPEN"}') in env["received"])
        say("brana", {"state": "OPEN", "position": 40})
        time.sleep(0.4)
        assert door(gate)["state"] == "opening" and door(gate)["position"] == 40
        say("brana", {"state": "OPEN", "position": 100})
        wait_for(lambda: door(gate)["state"] == "open")
        log = httpx.get(f"{base}/api/doors/{gate['id']}/log").json()["events"]
        assert [e["value"] for e in log] == ["open", "closed"] and log[0]["who"] and log[1]["who"] is None
        threading.Timer(0.5, lambda: say("dvere", {"state": "UNLOCK"})).start()
        assert httpx.post(f"{base}/api/doors/{lock['id']}/control", json={"action": "unlock"}, timeout=30).json()["locked"] is False
        # renamed and removed sensors
        assert httpx.post(base + "/api/sensors/okno/rename", json={"name": "okno kuchyň"}).status_code == 200
        wait_for(lambda: tile("contact")["sensors"][0]["name"] == "okno kuchyň")
        assert len(httpx.get(f"{base}/api/sensor-tiles/{tiles['contact']}/log").json()["events"]) == 2
        httpx.post(base + "/api/sensors/okno kuchyň/remove", json={})
        assert tiles["contact"] not in {t["id"] for t in over()["sensor_tiles"]}
        for k in ("smoke", "air"):
            assert httpx.delete(f"{base}/api/sensor-tiles/{tiles[k]}").status_code == 200
    finally:
        devices[:] = [d for d in devices if d not in mine]
        dev.publish("zigbee2mqtt/bridge/devices", json.dumps(devices), retain=True)
        wait_for(lambda: not {"kour", "vzduch"} & {s["name"] for s in over()["sensors"]})


def test_module_settings_proxy(env):
    base = env["base"]
    assert httpx.get(base + "/api/modules/192.0.2.1/settings").status_code == 404
    st = httpx.get(base + "/api/modules/127.0.0.1/settings").json()
    assert st["hostname"] == "klima-loznice"
    FakeModule.settings_posts.clear()
    r = httpx.put(base + "/api/modules/127.0.0.1/settings", json={"beeper": True, "wifi_ssid": "evil", "web_pass": "abc"})
    assert r.status_code == 200 and FakeModule.settings_posts[-1] == {"beeper": True, "web_pass": "abc"}
    # the new web password is used for this module from now on
    assert httpx.get(base + "/api/modules/127.0.0.1/settings").json()["auth"].startswith("Basic ")
    assert httpx.get(base + "/api/modules/127.0.0.1/logs").json()["lines"][0]["msg"] == "Připojeno"
    assert httpx.post(base + "/api/modules/127.0.0.1/reboot").json() == {"ok": True}
    httpx.put(base + "/api/modules/127.0.0.1/settings", json={"web_pass": ""})


def test_sensor_features_and_options(env):
    base = env["base"]
    env["dev"].subscribe("zigbee2mqtt/obyvak/teplota/set")
    s = wait_for(lambda: {x["name"]: x for x in httpx.get(base + "/api/sensors").json()}.get("obyvak/teplota"))
    assert [f["property"] for f in s["features"]] == ["temperature_calibration", "show_smiley"]
    assert [o["property"] for o in s["options"]] == ["temperature_precision"]
    env["received"].clear()
    assert httpx.post(base + "/api/sensors/obyvak%2Fteplota/set", json={"temperature_calibration": 9}).status_code == 400
    assert httpx.post(base + "/api/sensors/obyvak%2Fteplota/set", json={"temperature": 1}).status_code == 400
    assert httpx.post(base + "/api/sensors/obyvak%2Fteplota/set", json={"show_smiley": "SHOW"}).status_code == 200
    wait_for(lambda: ("zigbee2mqtt/obyvak/teplota/set", '{"show_smiley":"SHOW"}') in env["received"])
    r = httpx.post(base + "/api/sensors/obyvak%2Fteplota/options", json={"temperature_precision": 1})
    assert r.status_code == 200, r.text
    s = {x["name"]: x for x in httpx.get(base + "/api/sensors").json()}["obyvak/teplota"]
    assert s["options"][0]["value"] == 1


def test_ui_not_cached(env):
    r = httpx.get(env["base"] + "/")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_forecast_endpoint(env):
    r = httpx.get(env["base"] + "/api/weather/forecast?source=icon")
    assert r.status_code == 200 and {"hourly", "sources", "location"} <= set(r.json())
    assert [x["id"] for x in r.json()["sources"]] == ["ecmwf", "icon", "aladin", "gfs", "yr"]
    assert httpx.get(env["base"] + "/api/weather/forecast?source=nope").status_code == 400


def test_forecast_parsers():
    from app.weather import met_code, parse_met, parse_open_meteo
    assert met_code("lightrainshowersandthunder_day") == (96, 1) and met_code("clearsky_night") == (0, 0)
    assert met_code("cloudy") == (3, None)
    rows = parse_met({"properties": {"timeseries": [
        {"time": "2026-12-19T12:00:00Z", "data": {"instant": {"details": {"air_temperature": 3.1}},
                                                  "next_1_hours": {"summary": {"symbol_code": "rain"}, "details": {"precipitation_amount": 0.4}}}},
        {"time": "2026-12-22T12:00:00Z", "data": {"instant": {"details": {"air_temperature": 1}},
                                                  "next_6_hours": {"summary": {"symbol_code": "snow"}, "details": {"precipitation_amount": 2}}}}]}})
    assert [(r["code"], r["h"], r["rain"]) for r in rows] == [(63, 1, 0.4), (73, 6, 2)]
    assert parse_open_meteo({"hourly": {"time": [1, 2], "temperature_2m": [1, None], "weather_code": [3, 3]}}) == [
        {"ts": 1, "temp": 1, "code": 3, "day": None, "rain": None, "pp": None, "hum": None, "h": 1}]


def test_photon_item():
    from app.geo import photon_item
    f = {"geometry": {"coordinates": [15.268, 49.948]},
         "properties": {"street": "Palackého náměstí", "housenumber": "1", "postcode": "284 01", "city": "Kutná Hora", "country": "Česko"}}
    assert photon_item(f) == {"name": "Palackého náměstí 1", "detail": "284 01 Kutná Hora, Česko", "lat": 49.948, "lon": 15.268}


def test_module_firmware_update_never_falls_back_to_module_https(env):
    # no manifest (GitHub unreachable in the test): an error, the module is not asked to download it itself (N9)
    FakeModule.update_posts.clear()
    r = httpx.post(env["base"] + "/api/modules/127.0.0.1/firmware-update")
    assert r.status_code == 200
    for _ in range(60):
        job = httpx.get(env["base"] + "/api/modules/127.0.0.1/firmware-update").json()
        if job["state"] in ("installing", "error"):
            break
        time.sleep(0.5)
    assert job["state"] == "error" and "GitHub" in job["error"] and FakeModule.update_posts == []


def test_hold(env):
    base, rid = env["base"], env["room"]
    seg = {"time": "00:00", "end": "24:00", "days": list(range(7)), "action": {"power": True, "mode": "heat", "target": 24}}
    # 24 °C: warmer than the room, otherwise the AC may rightly stay off (off_when_warm)
    assert httpx.put(f"{base}/api/rooms/{rid}/schedule", json=[seg]).status_code == 200
    r = httpx.post(f"{base}/api/rooms/{rid}/hold", json={"hold": 30}).json()["room"]
    assert r["plan"]["hold"]["until"] > time.time() + 1700 and r["plan"]["segment"]["time"] == "00:00"
    r = httpx.post(f"{base}/api/rooms/{rid}/hold", json={"hold": "forever"}).json()["room"]
    assert r["plan"]["hold"] == {"forever": True}
    assert httpx.post(f"{base}/api/rooms/{rid}/hold", json={"hold": "bad"}).status_code == 400
    env["received"].clear()
    r = httpx.post(f"{base}/api/rooms/{rid}/hold", json={"hold": "resume"}).json()["room"]
    assert r["plan"]["hold"] is None
    wait_for(lambda: any(t == "klima-obyvak/set" and json.loads(p).get("mode") == "heat" for t, p in env["received"]), timeout=15)
    assert httpx.put(f"{base}/api/rooms/{rid}/schedule", json=[]).status_code == 200



def test_bad_inputs_are_400(env):
    base, rid = env["base"], env["room"]
    assert httpx.post(f"{base}/api/rooms/{rid}/control", json={"target": "abc"}).status_code == 400
    assert httpx.post(f"{base}/api/rooms/{rid}/control", json={"target": 99}).status_code == 400
    assert httpx.post(f"{base}/api/rooms/{rid}/control", json={"swing": "wild"}).status_code == 400
    assert httpx.post(f"{base}/api/rooms/{rid}/hold", json={"hold": True}).status_code == 400
    assert httpx.post(f"{base}/api/pairing/zigbee2mqtt", json={"time": "abc"}).status_code == 400
    bad = [{"time": "06:00", "end": "08:00", "days": [1], "action": {"target": "abc"}}]
    assert httpx.put(f"{base}/api/rooms/{rid}/schedule", json=bad).status_code == 400
    overlap = [{"time": "06:00", "end": "09:00", "days": [1], "action": {"power": True}},
               {"time": "08:00", "end": "10:00", "days": [1, 2], "action": {"power": False}}]
    assert httpx.put(f"{base}/api/rooms/{rid}/schedule", json=overlap).status_code == 400
    for days in (3, "135", None, {"0": 1}):  # N12: was HTTP 500 for a number
        seg = [{"time": "06:00", "end": "08:00", "days": days, "action": {"power": True}}]
        assert httpx.put(f"{base}/api/rooms/{rid}/schedule", json=seg).status_code == 400


def test_target_clamped_to_unit_limits():
    from app.control import clamp_for, half

    class A:
        state = {"caps": {"min": 17, "max": 30}}
    assert clamp_for(A(), 16) == 17 and clamp_for(A(), 31) == 30 and clamp_for(None, 15) == 16
    assert half(22.25) == 22.5 and half(22.75) == 23.0


def test_backend_update_through_host_service(env):
    # requests from the backend in /data/host, results of hc-host.sh in host-status/ (read-only /host)
    base, host, out = env["base"], env["tmp"] / "data" / "host", env["tmp"] / "host-status"
    assert httpx.get(base + "/api/backend").json()["docker"]["ok"] is False  # neither host service nor socket
    assert httpx.post(base + "/api/backend/update").status_code == 409
    host.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "hc-host.json").write_text(json.dumps({"version": 2, "ts": time.time(), "mqtt": False, "mqtt_mode": "none"}))
    i = httpx.get(base + "/api/backend").json()
    assert i["docker"] == {"ok": True, "method": "host"} and i["host"]["alive"] is True and i["host"]["legacy"] is False
    assert httpx.post(base + "/api/backend/update").json()["state"] == "pulling"
    req = wait_for(lambda: (host / "update-request.json").exists())
    assert req
    # the host takes the request, docker compose fails
    (host / "update-request.json").unlink()
    (out / "update.log").write_text("2026-12-19 aktualizace backendu\nError response from daemon: pull access denied\n")
    (out / "update-result.json").write_text(json.dumps({"ok": False, "rc": 1, "ts": time.time()}))
    i = wait_for(lambda: (lambda j: j if j["state"] == "error" else None)(httpx.get(base + "/api/backend").json()))
    assert "pull access denied" in i["message"] and i["last"]["ok"] is False
    for d in (host, out):
        for f in d.iterdir():
            f.unlink()
    assert httpx.get(base + "/api/mqtt-accounts").json()["enabled"] is False


def test_room_away_temp(env):
    base = env["base"]
    r = httpx.post(base + "/api/rooms", json={"name": "Pokoj", "away_temp": 18.3}).json()
    assert r["away_temp"] == 18.5
    assert httpx.put(f"{base}/api/rooms/{r['id']}", json={"name": "Pokoj", "away_temp": 40}).status_code == 400
    assert httpx.put(f"{base}/api/rooms/{r['id']}", json={"name": "Pokoj", "away_temp": None}).json()["away_temp"] is None
    httpx.delete(f"{base}/api/rooms/{r['id']}")
