"""Host service link (deploy/hc-host.sh): backend updates without the Docker socket, own MQTT account per module."""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from app.hostlink import HostLink
from app.mqttaccounts import ModuleAccounts, mosquitto_hash, valid_user
from app.registry import Registry


class FakeStore:
    def __init__(self) -> None:
        self.data: dict = {}
        self.saved = 0

    def save(self) -> None:
        self.saved += 1


class Resp:
    def __init__(self, obj) -> None:
        self.obj = obj

    def json(self):
        return self.obj


class FakeDiscovery:
    def __init__(self, settings: dict) -> None:
        self.settings, self.posts = settings, []

    async def module_request(self, ip, method, path, timeout=8.0, json=None):
        if method == "POST":
            self.posts.append((ip, json))
            self.settings.update(json or {})
            if "mqtt_pass" in (json or {}):
                self.settings["mqtt_pass_set"] = True
            return Resp({"ok": True})
        return Resp(dict(self.settings))


def host_sync(d: Path) -> None:
    """What hc-host.sh run does with the module accounts."""
    import hashlib
    sha = hashlib.sha256((d / "host" / "mqtt-modules.passwd").read_bytes()).hexdigest()
    (d / "host" / "mqtt-synced.json").write_text(json.dumps({"sha": sha}))


def beat(d: Path, mqtt: bool = True, ts: float | None = None) -> None:
    (d / "host").mkdir(parents=True, exist_ok=True)
    (d / "host" / "hc-host.json").write_text(json.dumps({"version": 1, "ts": ts or time.time(), "mqtt": mqtt, "mqtt_mode": "open"}))


def test_valid_user():
    assert valid_user("klima-obyvak") and not valid_user("housecontrol") and not valid_user("a/b") and not valid_user("")


def test_host_alive_and_stale():
    d = Path(tempfile.mkdtemp())
    h = HostLink(d)
    assert h.status() == {"installed": False, "alive": False} and not h.mqtt_enabled()
    beat(d, ts=time.time() - 7200)
    assert h.status()["installed"] and not h.alive() and not h.mqtt_enabled()
    beat(d)
    assert h.alive() and h.mqtt_enabled()


def test_module_account_flow():
    d = Path(tempfile.mkdtemp())
    beat(d)
    reg = Registry()
    reg.ac("klima-obyvak").state = {"wifi": {"ip": "10.0.0.202"}}
    disc = FakeDiscovery({"hostname": "klima-obyvak", "mqtt_topic": "", "mqtt_topic_effective": "klima-obyvak", "mqtt_user": ""})
    store = FakeStore()
    acc = ModuleAccounts(store, reg, disc, HostLink(d))

    async def go():
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "waiting"  # host has not applied the hash yet
        assert disc.posts == []
        line = (d / "host" / "mqtt-modules.passwd").read_text()
        assert line.startswith("klima-obyvak:$7$101$") and store.data["mqtt_accounts"]["klima-obyvak"]["pw"] not in line
        host_sync(d)
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "ok"
        pw = store.data["mqtt_accounts"]["klima-obyvak"]["pw"]
        assert disc.posts == [("10.0.0.202", {"mqtt_user": "klima-obyvak", "mqtt_pass": pw})]
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "ok" and len(disc.posts) == 1  # nothing to do
        # another module answers on that address now (DHCP) -> nothing is sent to it
        disc.settings["mqtt_topic_effective"] = "klima-loznice"
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "error" and len(disc.posts) == 1
        # renaming the base topic: the new account is prepared and sent along with the change
        disc.settings["mqtt_topic_effective"] = "klima-obyvak"

        async def later_sync():
            await asyncio.sleep(1.5)
            host_sync(d)
        t = asyncio.create_task(later_sync())
        extra = await acc.for_rename("10.0.0.202", disc.settings, {"mqtt_topic": "obyvak"})
        await t
        assert extra == {"mqtt_user": "obyvak", "mqtt_pass": store.data["mqtt_accounts"]["obyvak"]["pw"]}
        assert await acc.for_rename("10.0.0.202", disc.settings, {"display_name": "x"}) == {}
        assert acc.status()["modules"]["klima-obyvak"]["state"] == "error"

    asyncio.run(go())


def test_module_web_password():
    d = Path(tempfile.mkdtemp())
    reg = Registry()
    reg.ac("klima-obyvak").state = {"wifi": {"ip": "10.0.0.202"}}
    disc = FakeDiscovery({"hostname": "klima-obyvak", "mqtt_topic_effective": "klima-obyvak", "web_pass_set": False})
    store = FakeStore()
    disc.web_passwords = store.data.setdefault("module_web", {})
    acc = ModuleAccounts(store, reg, disc, HostLink(d))

    async def go():
        assert await acc.ensure_web("klima-obyvak", "10.0.0.202") == "ok"
        pw = store.data["module_web"]["klima-obyvak"]
        assert disc.posts == [("10.0.0.202", {"web_pass": pw})] and len(pw) >= 16
        disc.settings["web_pass_set"] = True
        assert await acc.ensure_web("klima-obyvak", "10.0.0.202") == "ok" and len(disc.posts) == 1
        disc.settings["mqtt_topic_effective"] = "jiny"
        assert await acc.ensure_web("klima-obyvak", "10.0.0.202") == "error"

    asyncio.run(go())


@pytest.mark.skipif(not shutil.which("mosquitto"), reason="needs mosquitto")
def test_mosquitto_accepts_hash_and_acl():
    """The hashes from the backend and the ACL of hc-host.sh with a real Mosquitto."""
    import paho.mqtt.client as paho
    d = Path(tempfile.mkdtemp())
    os.chmod(d, 0o755)
    (d / "passwd").write_text(f"klima-obyvak:{mosquitto_hash('heslo')}\nhousecontrol:{mosquitto_hash('be')}\n")
    acl = Path(__file__).resolve().parents[2] / "deploy" / "hc-host.sh"
    text = acl.read_text()
    (d / "acl").write_text(text.split("<<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0] + "\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (d / "m.conf").write_text(f"listener {port} 127.0.0.1\nallow_anonymous false\npassword_file {d}/passwd\nacl_file {d}/acl\n")
    for f in ("passwd", "acl", "m.conf"):
        os.chmod(d / f, 0o644)
    broker = subprocess.Popen(["mosquitto", "-c", str(d / "m.conf")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(50):
            if broker.poll() is not None:  # e.g. AppArmor of the distribution package (CI) – nothing to test here
                pytest.skip("mosquitto did not start: " + (broker.stdout.read() or "")[-300:])
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.skip("mosquitto does not listen")

        def client(user, pw, subs=()):
            got, rc = [], {}
            c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=f"{user}-{pw}")
            c.username_pw_set(user, pw)
            c.on_connect = lambda c, u, f, r, p: rc.setdefault("rc", r.is_failure)
            c.on_message = lambda c, u, m: got.append(m.topic)
            c.connect("127.0.0.1", port)
            c.loop_start()
            time.sleep(0.4)
            for t in subs:
                c.subscribe(t)
            time.sleep(0.3)
            return c, got, rc

        be, be_got, be_rc = client("housecontrol", "be", ["#"])
        mod, mod_got, mod_rc = client("klima-obyvak", "heslo", ["klima-obyvak/set", "klima-loznice/set"])
        _, _, bad = client("klima-obyvak", "spatne")
        assert be_rc == {"rc": False} and mod_rc == {"rc": False} and bad == {"rc": True}
        mod.publish("klima-obyvak/state", "1")
        mod.publish("klima-loznice/state", "spoof")
        be.publish("klima-obyvak/set", "a")
        be.publish("klima-loznice/set", "b")
        time.sleep(0.8)
        assert "klima-obyvak/state" in be_got and "klima-loznice/state" not in be_got
        assert mod_got == ["klima-obyvak/set"]
        for c in (be, mod):
            c.loop_stop()
    finally:
        broker.terminate()
