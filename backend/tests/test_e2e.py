"""End-to-end test: real Mosquitto + backend process + simulated SLWF module and Zigbee2MQTT sensor.

Run:  pytest -q backend/tests   (needs `mosquitto` in PATH)
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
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
    dev.loop_start()
    state = {"name": "Obývák", "hostname": "klima-obyvak", "fw": "0.1.4", "device": "SMLIGHT SLWF-01pro v2.1", "link": True,
             "power": False, "mode": "off", "target": 22.0, "indoor": 21.0, "outdoor": 3.0, "fan": "auto", "swing": "off",
             "preset": "none", "wifi": {"ip": "10.0.0.202"}}
    dev.publish("klima-obyvak/state", json.dumps(state), retain=True)
    dev.publish("klima-obyvak/availability", "online", retain=True)
    dev.publish("zigbee2mqtt/bridge/devices", json.dumps([
        {"type": "Coordinator", "friendly_name": "Coordinator", "ieee_address": "0x0"},
        {"type": "EndDevice", "friendly_name": "obyvak/teplota", "ieee_address": "0xa4c138",
         "definition": {"model": "MHO-C401N", "vendor": "Custom devices (DiY)", "description": "E-Ink thermometer"}},
    ]), retain=True)
    dev.publish("zigbee2mqtt/obyvak/teplota", json.dumps({"temperature": 20.37, "humidity": 45.2, "battery": 97, "linkquality": 120}), retain=True)
    time.sleep(0.3)

    envv = {**os.environ, "MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(mport), "DATA_DIR": str(tmp / "data"),
            "FOLLOWME_INTERVAL": "2", "TZ": "Europe/Prague"}
    proxy_ca = "/root/.ccr/ca-bundle.crt"  # only in the development sandbox (TLS-intercepting proxy)
    if "SSL_CERT_FILE" not in envv and os.access(proxy_ca, os.R_OK):
        envv["SSL_CERT_FILE"] = proxy_ca
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(hport)],
                           cwd=ROOT, env=envv, stdout=open(tmp / "backend.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{hport}"
    wait_for(lambda: httpx.get(base + "/api/info").json()["mqtt"]["connected"])
    yield {"base": base, "dev": dev, "received": received, "state": state, "tmp": tmp}
    api.terminate()
    dev.loop_stop()
    if broker:
        broker.terminate()
    print((tmp / "backend.log").read_text()[-3000:])


def test_discovery(env):
    ov = wait_for(lambda: (o := httpx.get(env["base"] + "/api/overview").json())["acs"] and o["sensors"] and o)
    ac = ov["acs"][0]
    assert ac["id"] == "klima-obyvak" and ac["name"] == "Obývák" and ac["online"] is True
    s = ov["sensors"][0]
    assert s["name"] == "obyvak/teplota" and s["model"] == "MHO-C401N" and s["values"]["temperature"] == 20.37
    assert ov["zigbee2mqtt"] is True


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
    assert data["rooms"][0]["schedule"][0]["time"] == entry["time"]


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
