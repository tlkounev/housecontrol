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

from app.discovery import Discovery
from app.hostlink import HostLink
from app import mqttaccounts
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
    pins, trusted, unconfirmed, confirm_ip = Discovery.pins, Discovery.trusted, Discovery.unconfirmed, Discovery.confirm_ip

    def __init__(self, settings: dict) -> None:
        self.settings, self.posts = settings, []
        self.store, self.locked = FakeStore(), lambda: False
        self.broker: dict[str, str] = {}  # accounts Mosquitto accepts (user -> password)

    async def module_request(self, ip, method, path, timeout=8.0, json=None):
        if method == "POST":
            self.posts.append((ip, json))
            self.settings.update(json or {})
            if "mqtt_pass" in (json or {}):
                self.settings["mqtt_pass_set"] = True
            return Resp({"ok": True})
        if path == "/api/status":
            u, p = self.settings.get("mqtt_user"), self.settings.get("mqtt_pass")
            return Resp({"mqtt": "connected" if u and self.broker.get(u) == p else "disconnected"})
        return Resp(dict(self.settings))


def host_sync(d: Path) -> None:
    """What hc-host.sh run does with the module accounts (results in host-status/)."""
    import hashlib
    sha = hashlib.sha256((d / "host" / "mqtt-modules.passwd").read_bytes()).hexdigest()
    (d / "host-status" / "mqtt-synced.json").write_text(json.dumps({"sha": sha}))


def beat(d: Path, mqtt: bool = True, ts: float | None = None, out: str = "host-status", version: int = 2) -> None:
    (d / out).mkdir(parents=True, exist_ok=True)
    (d / out / "hc-host.json").write_text(json.dumps({"version": version, "ts": ts or time.time(), "mqtt": mqtt,
                                                       "mqtt_mode": "open"}))


def test_valid_user():
    assert valid_user("klima-obyvak") and not valid_user("housecontrol") and not valid_user("a/b") and not valid_user("")


def test_host_alive_and_stale():
    d = Path(tempfile.mkdtemp())
    h = HostLink(d)
    assert h.status() == {"installed": False, "alive": False} and not h.mqtt_enabled()
    beat(d, ts=time.time() - 7200)
    assert h.status()["installed"] and not h.alive() and not h.mqtt_enabled()
    beat(d)
    assert h.alive() and h.mqtt_enabled() and not h.status()["legacy"]


def test_host_legacy_results():
    """Host service version 1 wrote its results into /data/host – still read until it is reinstalled."""
    d = Path(tempfile.mkdtemp())
    h = HostLink(d, d / "status")
    beat(d, out="host", version=1)
    (d / "host" / "update.log").write_text("stary log\n")
    assert h.alive() and h.status()["legacy"] and h.update_log() == "stary log"
    beat(d, out="status")  # version 2 installed: its directory wins
    (d / "status" / "update.log").write_text("novy log\n")
    assert h.alive() and not h.status()["legacy"] and h.update_log() == "novy log"


def test_module_account_flow(monkeypatch):
    monkeypatch.setattr(mqttaccounts, "CONNECT_POLL", 0.01)
    monkeypatch.setattr(mqttaccounts, "CONNECT_WAIT", 0.2)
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
        pw = store.data["mqtt_accounts"]["klima-obyvak"]["pw"]
        # N4: the module took the account, but Mosquitto rejects it -> not "ok", and it is not taken as done
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "error"
        assert "nepřipojil" in acc.state["klima-obyvak"]["error"] and "pushed" not in store.data["mqtt_accounts"]["klima-obyvak"]
        disc.broker["klima-obyvak"] = pw
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "ok"
        assert disc.posts == [("10.0.0.202", {"mqtt_user": "klima-obyvak", "mqtt_pass": pw})] * 2
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "ok" and len(disc.posts) == 2  # nothing to do
        # the broker stops accepting the account (passwd lost on the host) -> the module gets it again
        disc.broker.clear()
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "error" and len(disc.posts) == 3
        disc.broker["klima-obyvak"] = pw
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "ok" and len(disc.posts) == 4
        # another module answers on that address now (DHCP) -> nothing is sent to it
        disc.settings["mqtt_topic_effective"] = "klima-loznice"
        assert await acc.ensure("klima-obyvak", "10.0.0.202") == "error" and len(disc.posts) == 4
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


# --- hc-host.sh itself (with stub docker/systemctl/sleep) ---------------------------------------------------------
HC = Path(__file__).resolve().parents[2] / "deploy" / "hc-host.sh"


def _host_env(tmp: Path) -> dict:
    bin_ = tmp / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text("""#!/bin/sh
echo "$*" >>"$HC_TEST_LOG"
case "$*" in
  "compose ps -q backend") echo cid1 ;;
  "inspect -f {{.Config.Image}} cid1") echo ghcr.io/x/backend:latest ;;
  "inspect -f {{.Image}} cid1") echo sha256:old ;;
  "compose exec -T mosquitto id -u mosquitto") id -u ;;
  "compose exec -T mosquitto id -g mosquitto") id -g ;;
  "compose logs --since 24h mosquitto") cat "$HC_TEST_MQLOG" 2>/dev/null ;;
esac
exit 0
""")
    (bin_ / "sleep").write_text("#!/bin/sh\nexit 0\n")
    for f in bin_.iterdir():
        f.chmod(0o755)
    (tmp / "backend" / "host").mkdir(parents=True)
    (tmp / "mosquitto" / "config").mkdir(parents=True)
    return {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HC_TEST_LOG": str(tmp / "docker.log"),
            "HC_LOCK": str(tmp / "lock"), "HC_SD": str(tmp / "sd"), "HC_TEST_MQLOG": str(tmp / "mosquitto.log")}


def _run_host(tmp: Path, env: dict) -> subprocess.CompletedProcess:
    shutil.copy(HC, tmp / "hc-host.sh")
    return subprocess.run(["sh", str(tmp / "hc-host.sh"), "run"], env=env, capture_output=True, text=True, timeout=60)


@pytest.mark.skipif(not shutil.which("flock") or not shutil.which("dd"), reason="needs flock and GNU dd")
def test_host_script_never_follows_symlinks_of_the_container():
    """backend/host/ belongs to the container: the root service must not write there or through its symlinks."""
    tmp = Path(tempfile.mkdtemp())
    env = _host_env(tmp)
    h = tmp / "backend" / "host"
    victim = tmp / "victim"
    victim.write_text("tajne\n")
    victim.chmod(0o600)
    for name in ("hc-host.json", "hc-host.json.tmp", "update-result.json", "update.log", "mqtt-synced.json", ".lock"):
        (h / name).symlink_to(victim)
    (tmp / "mosquitto" / "config" / "passwd.base").write_text("housecontrol:$7$101$abc$def\n")
    # the module accounts file pointing at a root file with a line that would pass the filter
    secret = tmp / "secret.passwd"
    secret.write_text("klima-x:$7$101$c2FsdA==$aGFzaA==\n")
    (h / "mqtt-modules.passwd").symlink_to(secret)
    (h / "update-request.json").symlink_to(victim)
    r = _run_host(tmp, env)
    assert r.returncode == 0, r.stderr
    assert victim.read_text() == "tajne\n" and (victim.stat().st_mode & 0o777) == 0o600
    out = tmp / "host-status"
    assert json.loads((out / "hc-host.json").read_text())["version"] == 2
    assert json.loads((out / "update-result.json").read_text())["ok"] is True  # the request was taken ...
    assert not (h / "update-request.json").is_symlink() and victim.exists()  # ... by removing the link only
    assert "klima-x" not in (tmp / "mosquitto" / "config" / "passwd").read_text()  # symlink not read
    assert not (out / "mqtt-synced.json").exists()


@pytest.mark.skipif(not shutil.which("flock") or not shutil.which("dd"), reason="needs flock and GNU dd")
def test_host_script_applies_module_accounts():
    tmp = Path(tempfile.mkdtemp())
    env = _host_env(tmp)
    h = tmp / "backend" / "host"
    (tmp / "mosquitto" / "config" / "passwd.base").write_text("housecontrol:$7$101$abc$def\n")
    text = f"klima-obyvak:{mosquitto_hash('x')}\nhousecontrol:{mosquitto_hash('y')}\nspatne radek\n"
    (h / "mqtt-modules.passwd").write_text(text)
    r = _run_host(tmp, env)
    assert r.returncode == 0, r.stderr
    passwd = (tmp / "mosquitto" / "config" / "passwd").read_text().splitlines()
    assert passwd[0] == "housecontrol:$7$101$abc$def" and passwd[1].startswith("klima-obyvak:$7$") and len(passwd) == 2
    import hashlib
    synced = json.loads((tmp / "host-status" / "mqtt-synced.json").read_text())
    assert synced["sha"] == hashlib.sha256(text.encode()).hexdigest()
    assert HostLink(tmp / "backend", tmp / "host-status").mqtt_synced()
    assert "kill -s SIGHUP mosquitto" in (tmp / "docker.log").read_text()


def test_spoofed_module_address_gets_no_credentials(monkeypatch):
    """N2: Mosquitto without ACL – a fake <base>/state with another wifi.ip must not get the module's passwords."""
    monkeypatch.setattr(mqttaccounts, "CONNECT_POLL", 0.01)
    d = Path(tempfile.mkdtemp())
    beat(d)
    reg = Registry()
    ac = reg.ac("klima-obyvak")
    ac.state = {"wifi": {"ip": "10.0.0.202"}}
    disc = FakeDiscovery({"hostname": "klima-obyvak", "mqtt_topic_effective": "klima-obyvak", "mqtt_user": "",
                          "web_pass_set": True})
    store = FakeStore()
    disc.web_passwords = store.data.setdefault("module_web", {"klima-obyvak": "RealModuleWebPw"})
    acc = ModuleAccounts(store, reg, disc, HostLink(d))

    async def go():
        assert await acc.ensure_web("klima-obyvak", "10.0.0.202") == "ok"  # first address: trusted
        assert disc.pins == {"klima-obyvak": "10.0.0.202"}
        ac.state = {"wifi": {"ip": "10.0.0.66"}}  # someone publishes klima-obyvak/state with their address
        assert await acc.ensure_web("klima-obyvak", "10.0.0.66") == "error"
        assert await acc.ensure("klima-obyvak", "10.0.0.66") == "error"
        assert disc.posts == [] and "mqtt_accounts" not in store.data  # nothing sent, no account created
        assert acc.status()["modules"]["klima-obyvak"]["moved_from"] == "10.0.0.202"
        disc.locked = lambda: True  # with the ACL only the module itself can publish its state
        assert disc.trusted("klima-obyvak", "10.0.0.66") and disc.pins["klima-obyvak"] == "10.0.0.66"
        assert "moved_from" not in acc.status()["modules"]["klima-obyvak"]

    asyncio.run(go())


def test_discovery_password_only_for_trusted_address(tmp_path):
    from app.store import Store
    disc = Discovery(Store(tmp_path / "c.json"))
    claims = {"10.0.0.202": ["klima-obyvak"]}
    disc.claims = lambda ip: claims.get(ip, [])
    disc.web_passwords["klima-obyvak"] = "RealModuleWebPw"
    disc.settings["password"] = "shared"
    assert disc.password_for("10.0.0.202") == "RealModuleWebPw"  # first seen: trusted
    claims = {"10.0.0.66": ["klima-obyvak"]}  # the same module claims another address
    assert disc.password_for("10.0.0.66") == "" and disc.base_for("10.0.0.66") is None  # not even the shared one
    assert disc.unconfirmed("klima-obyvak", "10.0.0.66") == "10.0.0.202"
    assert disc.password_for("10.0.0.50") == "shared"  # an address no module claims: as before (LAN scan)
    # another module claims the address of the real one: the real one keeps its password
    claims = {"10.0.0.202": ["fake", "klima-obyvak"], "10.0.0.66": ["klima-obyvak"]}
    disc.confirm_ip("klima-obyvak", "10.0.0.202")
    assert disc.base_for("10.0.0.202") == "klima-obyvak" and disc.password_for("10.0.0.202") == "RealModuleWebPw"
    disc.confirm_ip("klima-obyvak", "10.0.0.66")
    assert disc.password_for("10.0.0.66") == "RealModuleWebPw" and disc.unconfirmed("klima-obyvak", "10.0.0.66") is None


def test_host_script_locks_after_the_transition_window():
    """N2: after install Mosquitto stays open only for a while; then "run" locks it, once the backend and
    Zigbee2MQTT use their own accounts (otherwise it waits another 30 minutes)."""
    import time as _t
    tmp = Path(tempfile.mkdtemp())
    env = _host_env(tmp)
    mq = tmp / "mosquitto" / "config"
    (mq / "passwd.base").write_text("housecontrol:$7$101$abc$def\n")
    (mq / "hc-mode").write_text("open\n")
    (mq / "hc-lock-at").write_text(str(int(_t.time()) - 5))
    r = _run_host(tmp, env)  # nobody uses the accounts yet: postponed
    assert r.returncode == 0, r.stderr
    assert (mq / "hc-mode").read_text().strip() == "open" and int((mq / "hc-lock-at").read_text()) > _t.time() + 1700
    (tmp / "mosquitto.log").write_text("New client connected as x (p4, c1, k60, u'housecontrol').\n"
                                       "New client connected as y (p4, c1, k60, u'zigbee2mqtt').\n")
    (mq / "hc-lock-at").write_text(str(int(_t.time()) - 5))
    r = _run_host(tmp, env)
    assert r.returncode == 0, r.stderr
    assert (mq / "hc-mode").read_text().strip() == "locked" and not (mq / "hc-lock-at").exists()
    assert "allow_anonymous false" in (mq / "mosquitto.conf").read_text() and "user zigbee2mqtt" in (mq / "acl").read_text()
    assert json.loads((tmp / "host-status" / "hc-host.json").read_text())["mqtt_mode"] == "locked"


def test_restarting_module_is_not_an_account_error():
    import httpx
    d = Path(tempfile.mkdtemp())
    beat(d)
    reg = Registry()
    reg.ac("klima-obyvak").state = {"wifi": {"ip": "10.0.0.202"}}
    disc, store = FakeDiscovery({}), FakeStore()
    acc = ModuleAccounts(store, reg, disc, HostLink(d))
    acc.account("klima-obyvak")
    host_sync(d)

    async def down(*a, **k):
        raise httpx.ConnectError("no route")
    disc.module_request = down
    assert asyncio.run(acc.ensure("klima-obyvak", "10.0.0.202")) == "waiting"
    assert acc._due(acc.state["klima-obyvak"], time.time())  # asked again in the next round, not after 10 minutes
