"""Built-in login: first-run account setup, login/logout, sessions, brute-force lock, API_TOKEN."""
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
           "BACKEND_MANIFEST_URL": "http://127.0.0.1:1/none", "FIRMWARE_MANIFEST_URL": "http://127.0.0.1:1/none"}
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
    assert c.get("/api/auth/status").json() == {"enabled": True, "setup_required": False, "logged_in": True, "username": "ondra"}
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


def test_bruteforce_lock(srv):
    base, _ = srv
    codes = [httpx.post(base + "/api/auth/login", json={"username": "ondra", "password": f"spatne{i}"}).status_code for i in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
