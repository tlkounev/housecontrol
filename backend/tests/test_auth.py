"""Built-in login: first-run account setup, login/logout, sessions, brute-force lock, API_TOKEN."""
import hmac
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

from test_e2e import ROOT, free_port, wait_for


@pytest.fixture(scope="module")
def srv():
    tmp = Path(tempfile.mkdtemp())
    port = free_port()
    env = {**os.environ, "DATA_DIR": str(tmp), "MQTT_HOST": "127.0.0.1", "MQTT_PORT": str(free_port()), "API_TOKEN": "tok-123",
           "BACKEND_MANIFEST_URL": "http://127.0.0.1:1/none", "FIRMWARE_MANIFEST_URL": "http://127.0.0.1:1/none",
           "TRUSTED_PROXIES": "192.0.2.1/32"}  # loopback is not the tunnel here: CF-Connecting-IP must be ignored
    env.pop("AUTH", None)
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                         cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    wait_for(lambda: httpx.get(base + "/api/auth/status").status_code == 200)
    yield base, tmp
    p.terminate()


def test_login_flow(srv):
    base, tmp = srv
    st = httpx.get(base + "/api/auth/status").json()
    assert st["setup_required"] and not st["logged_in"]
    assert httpx.get(base + "/api/rooms").status_code == 401
    assert httpx.post(base + "/api/rooms", json={"name": "x"}).status_code == 401
    assert httpx.get(base + "/").status_code == 200  # the page itself (login form) is public
    assert httpx.post(base + "/api/auth/setup", json={"username": "ondra", "password": "short"}).status_code == 400

    c = httpx.Client(base_url=base)
    r = c.post("/api/auth/setup", json={"username": "ondra", "password": "tajneheslo1"})
    assert r.status_code == 200 and r.json()["token"]
    assert "hc_session" in c.cookies and "tajneheslo1" not in (tmp / "auth.json").read_text()
    assert c.get("/api/overview").status_code == 200
    st = c.get("/api/auth/status").json()
    assert ["cs", "Čeština"] in st.pop("langs")
    assert st == {"enabled": True, "setup_required": False, "logged_in": True, "username": "ondra", "role": "admin"}
    assert httpx.post(base + "/api/auth/setup", json={"username": "x", "password": "12345678x"}).status_code == 409

    # bearer token from login works for API clients (future Android app); API_TOKEN too
    tok = httpx.post(base + "/api/auth/login", json={"username": "Ondra", "password": "tajneheslo1"}).json()["token"]
    assert httpx.get(base + "/api/overview", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert httpx.get(base + "/api/overview", headers={"Authorization": "Bearer tok-123"}).status_code == 200
    assert httpx.get(base + "/api/overview", headers={"Authorization": "Bearer wrong"}).status_code == 401

    # logout invalidates the session
    assert httpx.get(base + "/api/overview").status_code == 401  # account exists -> login required everywhere
    c.post("/api/auth/logout")
    assert c.get("/api/overview").status_code == 401

    # password change signs out other sessions
    c2 = httpx.Client(base_url=base)
    c2.post("/api/auth/login", json={"username": "ondra", "password": "tajneheslo1"})
    assert c2.post("/api/auth/password", json={"old": "bad", "new": "noveheslo22"}).status_code == 400
    assert c2.post("/api/auth/password", json={"old": "tajneheslo1", "new": "noveheslo22"}).status_code == 200
    assert c2.get("/api/overview").status_code == 200
    assert httpx.get(base + "/api/overview", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_users_admin(srv):
    base, tmp = srv
    a = httpx.Client(base_url=base)
    pw = "noveheslo22"  # after test_login_flow
    assert a.post("/api/auth/login", json={"username": "ondra", "password": pw}).status_code == 200
    r = a.post("/api/users", json={"username": "Jana", "password": "janinoheslo", "role": "user"})
    assert r.status_code == 200 and {"username": "Jana", "role": "user"} in r.json()
    assert a.post("/api/users", json={"username": "jana", "password": "janinoheslo"}).status_code == 400  # duplicate
    j = httpx.Client(base_url=base)
    assert j.post("/api/auth/login", json={"username": "jana", "password": "janinoheslo"}).json()["role"] == "user"
    assert j.get("/api/overview").status_code == 200
    assert j.get("/api/users").status_code == 403                       # not an admin
    assert j.post("/api/backend/update").status_code == 403
    # each user has his own geofence radius
    assert j.put("/api/presence", json={"my_radius": 800}).json()["my_radius"] == 800
    assert a.get("/api/presence").json()["my_radius"] == 300
    # audit S3: a plain user controls rooms and plans, not devices, network, accounts or the house-wide presence
    for method, path, body in (("post", "/api/plugins/install", {"source": "x"}), ("post", "/api/devices", {"plugin": "tapo"}),
                               ("get", "/api/discovery", None), ("put", "/api/discovery", {"password": "x"}),
                               ("post", "/api/rooms", {"name": "x"}), ("delete", "/api/rooms/x", None),
                               ("get", "/api/modules/10.0.0.1/settings", None), ("post", "/api/pairing/zigbee2mqtt", {"time": 10}),
                               ("post", "/api/sensors/x/remove", None), ("put", "/api/location", {"lat": 1, "lon": 1}),
                               ("put", "/api/lights/x/settings", {"temp": False}),
                               ("post", "/api/light-tiles", {"name": "x", "lights": []}), ("delete", "/api/light-tiles/x", None),
                               ("post", "/api/pairing/zigbee2mqtt/serial", {"serials": ["3A745C"]})):
        r = getattr(j, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (path, r.status_code)
    assert j.put("/api/presence", json={"away_temp": 10}).status_code == 403
    assert j.post("/api/lights/x/control", json={"on": True}).status_code == 404  # lights are for everybody, this one does not exist
    assert j.post("/api/light-tiles/x/control", json={"on": True}).status_code == 404
    assert httpx.post(base + "/api/lights/x/control", json={"on": True}).status_code == 401
    # everybody has an own layout of the main page, the units are common
    assert a.put("/api/ui", json={"hand": "left"}).json()["hand"] == "left" and a.put("/api/ui", json={"hand": "up"}).status_code == 400
    assert j.put("/api/ui", json={}).json()["hand"] == "right"  # everybody has his own side
    assert a.put("/api/ui", json={"hidden_tiles": ["plans"]}).status_code == 200
    assert j.get("/api/overview").json()["ui"]["hidden_tiles"] == []
    j.put("/api/ui", json={"tile_order": ["settings", "plans"], "temp_unit": "F"})
    ui = a.get("/api/overview").json()["ui"]
    assert ui["hidden_tiles"] == ["plans"] and ui["tile_order"] == [] and ui["temp_unit"] == "F"
    # admin resets Jana's password -> her sessions end; admin cannot delete himself; delete Jana
    assert a.put("/api/users/jana", json={"password": "jinéheslo12"}).status_code == 200
    assert j.get("/api/overview").status_code == 401
    assert a.delete("/api/users/ondra").status_code == 400
    assert a.delete("/api/users/Jana").status_code == 200
    assert httpx.post(base + "/api/auth/login", json={"username": "jana", "password": "jinéheslo12"}).status_code == 401


def test_migrates_single_account(tmp_path):
    import json as _json
    from app.auth import Auth
    (tmp_path / "auth.json").write_text(_json.dumps({"username": "ondra", "salt": "00" * 16, "hash": "x"}))
    a = Auth(tmp_path)
    assert a.public_users() == [{"username": "ondra", "role": "admin"}]
    a.add_user("jana", "12345678x")
    assert {u["username"] for u in a.public_users()} == {"ondra", "jana"}


def test_bruteforce_lock(srv):
    base, _ = srv
    codes = [httpx.post(base + "/api/auth/login", json={"username": "ondra", "password": f"spatne{i}"}).status_code for i in range(6)]
    assert codes[0] == 401 and codes[-1] == 429 and set(codes) <= {401, 429}



def test_docs_hidden_and_files_private(srv):
    base, tmp = srv
    h = httpx.get(base + "/").headers  # N18
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["referrer-policy"] == "strict-origin-when-cross-origin"  # OSM tiles need a Referer
    assert httpx.get(base + "/docs").status_code in (401, 404) and httpx.get(base + "/openapi.json").status_code in (401, 404)
    cfg = tmp / "config.json"
    if cfg.exists():
        assert oct(cfg.stat().st_mode & 0o777) == "0o600"


def test_bruteforce_lock_not_bypassed(srv):
    """Audit S4: a fake CF-Connecting-IP from a direct client and parallel attempts do not avoid the lock."""
    base, _ = srv
    codes = [httpx.post(base + "/api/auth/login", json={"username": "nikdo", "password": "x"},
                        headers={"CF-Connecting-IP": f"203.0.113.{i}"}).status_code for i in range(8)]
    assert 429 in codes


def test_parallel_attempts_counted(tmp_path):
    """Attempts are counted before the (slow) password check, so 12 parallel ones cannot all get through."""
    from app.auth import Auth
    a = Auth(tmp_path)
    waits = [a.begin_attempt("10.0.0.9", f"u{i}") for i in range(12)]  # none finished yet
    assert waits[:5] == [0] * 5 and all(w > 0 for w in waits[5:])
    b = Auth(tmp_path)
    assert all(b.begin_attempt(f"10.0.0.{i}", "admin") == 0 for i in range(30))
    # N6: failures for a user name from many addresses never lock it (that would keep the admin out) – they slow it
    assert b.begin_attempt("10.0.0.99", "Admin") == 0
    assert b.user_delay("admin") == 30 and b.user_delay("jana") == 0
    c = Auth(tmp_path)
    for i in range(5):
        c.begin_attempt(f"10.0.1.{i}", "ondra")
    assert c.user_delay("ondra") == 2
    for i in range(5):  # logins from the home network are not counted for the name
        c.begin_attempt(f"10.0.2.{i}", "eva", count_user=False)
    assert c.user_delay("eva") == 0


def test_lan_address_learned_and_proved(tmp_path):
    import ipaddress

    from app.lanaddr import LanAddress
    from app.store import Store
    st = Store(tmp_path / "c.json")
    lan = LanAddress(st, lambda: [ipaddress.ip_network("10.0.0.0/24")])
    for bad in (None, "", "evil.example.com", "127.0.0.1:8100", "8.8.8.8", "192.168.1.5:8100", "10.0.0.999:1", "10.0.0.5:8100/x"):
        lan.learn(bad)
    assert lan.public()["url"] is None
    lan.learn("10.0.0.205:8100")
    lan.learn("10.0.0.206:8100")  # second address of the same host: no flapping
    assert lan.public()["url"] == "http://10.0.0.205:8100"
    lan.seen -= 7200  # the old one not used for a while: the host has moved
    lan.learn("10.0.0.206:8100")
    again = LanAddress(Store(tmp_path / "c.json"), lambda: [])
    assert again.public() == lan.public() and again.public()["url"].endswith(".206:8100")
    n = "ab" * 16
    assert lan.proof(n) == hmac.new(lan.public()["key"].encode(), b"lan:" + n.encode(), "sha256").hexdigest()


def test_lan_endpoints(srv):
    base, _ = srv
    n = "ab" * 16
    assert httpx.get(base + "/api/lan").status_code == 401  # the key only after login
    key = httpx.get(base + "/api/lan", headers={"Authorization": "Bearer tok-123"}).json()["key"]
    r = httpx.get(base + f"/api/lan/proof?n={n}")
    assert r.json()["proof"] == hmac.new(key.encode(), b"lan:" + n.encode(), "sha256").hexdigest()
    assert httpx.get(base + f"/api/lan/proof?n={n}", headers={"CF-Connecting-IP": "1.2.3.4"}).status_code == 403  # tunnel
    assert httpx.get(base + "/api/lan/proof?n=x").status_code == 403


def test_public_url_cleaning():
    from app.invite import clean_url
    assert clean_url(" Dum.Example.com/ ") == "https://dum.example.com"
    assert clean_url("https://dum.example.com:8443") == "https://dum.example.com:8443"
    for bad in ("http://dum.example.com", "10.0.0.5", "localhost", "a@dum.example.com", "dum.example.com/x", "dum.example.com?x=1",
                "https://dum.example.com:99999", "javascript:alert(1)", "dum example.com", "https://"):
        with pytest.raises(ValueError):
            clean_url(bad)


def test_invitation(srv):
    base, _ = srv
    h = {"Authorization": "Bearer tok-123"}
    for path in ("/api/public", "/api/invite"):
        assert httpx.get(base + path).status_code == 401
    # an address that does not lead here is not taken over without the administrator insisting
    r = httpx.put(base + "/api/public", headers=h, json={"url": "dum.invalid"}, timeout=20).json()
    assert r["unverified"] == "https://dum.invalid" and r["url"] is None
    assert httpx.put(base + "/api/public", headers=h, json={"url": "http://x.example.com"}).status_code == 400
    assert httpx.put(base + "/api/public", headers=h, json={"url": "dum.invalid", "force": True}).json()["url"] == "https://dum.invalid"
    assert httpx.get(base + "/api/lan", headers=h).json()["public"] == "https://dum.invalid"
    assert httpx.get(base + "/api/lan", headers=h).json()["domain"] == "dum.invalid"  # shown to users, never the IP
    i = httpx.get(base + "/api/invite", headers=h).json()
    assert i["link"] == "https://dum.invalid/pozvanka" and i["qr"].startswith("<svg") and not i["home_only"]
    page = httpx.get(base + "/pozvanka")  # public: the invited person has no login yet
    assert page.status_code == 200 and "scheme=housecontrol" in page.text
    assert httpx.get(base + "/pozvanka/aplikace").headers["location"].startswith("https://github.com/tlkounev/housecontrol/releases")
    httpx.put(base + "/api/public", headers=h, json={"url": ""})
    assert httpx.get(base + "/api/public", headers=h).json()["url"] is None


def test_public_address_check(srv, tmp_path):
    import asyncio

    from app.invite import PublicAddress
    from app.store import Store
    base, _ = srv
    p = PublicAddress(Store(tmp_path / "c.json"))
    assert not asyncio.run(p.check(base))  # another backend
    p.ident = httpx.get(base + "/api/public/ident").json()["ident"]
    assert asyncio.run(p.check(base))
    p.learn("dum.example.com")
    p.learn("10.0.0.205:8100")
    assert p.data["seen"] == "https://dum.example.com" and p.url is None


def test_password_as_keyboards_send_it(tmp_path):
    """A space at the end and accents written another way are still the same password; nothing else is."""
    from app.auth import Auth
    a = Auth(tmp_path)
    a.add_user("Ondřej", "Tajné heslo1", "admin")
    for name, pw in (("ondřej ", "Tajné heslo1"), ("ondr\u030cej", "Tajne\u0301 heslo1"), ("Ondřej", "Tajné heslo1 ")):
        assert a.check_password(name, pw) == "Ondřej"
    assert a.check_password("Ondřej", "tajné heslo1") is None and a.check_password("Ondřej", "Tajnéheslo1") is None
