"""A PIN, a pattern, a finger or a face before a gate opens: confirm.py and everything that leads to a gate."""
import base64
import hashlib
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from app import main
from app.confirm import FAILS, Confirm, ConfirmError, b64, unb64
from app.store import Store


pytestmark = pytest.mark.anyio


class Key:
    """What a phone or a browser does."""
    def __init__(self, kid: str, kind: str = "app") -> None:
        self.id, self.kind, self.key = kid, kind, ec.generate_private_key(ec.SECP256R1())

    def body(self) -> dict:
        pub = self.key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
        return {"id": self.id, "name": "Telefon", "kind": self.kind, "pub": base64.b64encode(pub).decode()}

    def sign(self, challenge: str, origin: str = "https://dum.example", rp: str = "dum.example", flags: int = 5, kind: str = "webauthn.get") -> dict:
        out, data = {"id": self.id, "challenge": challenge}, unb64(challenge)
        if self.kind == "web":
            client = json.dumps({"type": kind, "challenge": challenge, "origin": origin}).encode()
            auth = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + b"\0\0\0\1"
            out |= {"client": b64(client), "auth": b64(auth)}
            data = auth + hashlib.sha256(client).digest()
        return out | {"sig": b64(self.key.sign(data, ec.ECDSA(hashes.SHA256())))}


@pytest.fixture
def c(tmp_path):
    told = []
    x = Confirm(Store(tmp_path / "state.json"), lambda *a: told.append(a))
    x.told = told
    return x


async def test_pin_and_pattern(c):
    for way, bad in (("pin", ("123", "123456789", "12a4", 1234, "١٢٣٤")), ("pattern", ("123", "1123", "1230", ""))):
        for code in bad:
            with pytest.raises(ConfirmError):
                c.set("eva", way, code)
    c.set("eva", "pin", "2580")
    c.set("eva", "pattern", "1478")
    c.set("ota", "pin", "1111")
    assert "2580" not in json.dumps(c.store.data)
    assert await c.check("eva", ["eva"], "g", ["pin"], {"pin": "2580"}, "Brána") == "eva"
    assert await c.check("eva", ["eva"], "g", ["pin", "pattern"], {"pattern": "1478"}, "Brána") == "eva"
    assert await c.check("panel:1", ["eva", "ota"], "g", ["pin"], {"pin": "1111"}, "Brána") == "ota"
    for ways, proof in ((["pattern"], {"pin": "2580"}), (["pin"], None), (["pin"], {}), (["pin"], "2580")):  # not one of the chosen ways
        with pytest.raises(ConfirmError) as e:
            await c.check("eva", ["eva"], "g", ways, proof, "Brána")
        assert e.value.need
    with pytest.raises(ConfirmError):  # somebody else's
        await c.check("eva", ["eva"], "g", ["pin"], {"pin": "1111"}, "Brána")
    c.set("eva", "pin", None)
    with pytest.raises(ConfirmError):
        await c.check("eva", ["eva"], "g", ["pin"], {"pin": "2580"}, "Brána")


async def test_guessing_is_stopped(c, monkeypatch):
    c.set("eva", "pin", "2580")
    for _ in range(FAILS):
        with pytest.raises(ConfirmError, match="PIN"):
            await c.check("eva", ["eva"], "g", ["pin"], {"pin": "0000"}, "Brána")
    assert c.told == [("Brána", "eva")] and c.wait("eva") > 290
    with pytest.raises(ConfirmError, match="pokus"):  # not even the right one
        await c.check("eva", ["eva"], "g", ["pin"], {"pin": "2580"}, "Brána")
    later = time.time() + 301
    monkeypatch.setattr(time, "time", lambda: later)
    assert await c.check("eva", ["eva"], "g", ["pin"], {"pin": "2580"}, "Brána") == "eva" and not c.fails


@pytest.mark.parametrize("kind", ["app", "web"])
async def test_finger(c, kind):
    k, other = Key("klic12345", kind), Key("klic12345", kind)
    c.add_key("eva", k.body(), rp="dum.example")
    ok = {"https://dum.example"}

    async def go(proof, who="eva", what="g", users=("eva",), panel=None):
        c.fails.clear()
        return await c.check(who, list(users), what, ["bio"], {"bio": proof}, "Brána", ok, panel)
    ch = c.challenge("eva", "g")
    assert await go(k.sign(ch)) == "eva"
    bad = [k.sign(ch), k.sign(b64(b"x" * 32)), other.sign(c.challenge("eva", "g")), k.sign(c.challenge("ota", "g")), k.sign(c.challenge("eva", "h")),
           {**k.sign(c.challenge("eva", "g")), "sig": "AAAA"}, {**k.sign(c.challenge("eva", "g")), "id": "neznamy12"}, "x", {}]
    if kind == "web":
        bad += [k.sign(c.challenge("eva", "g"), origin="https://zlo.example"), k.sign(c.challenge("eva", "g"), rp="zlo.example"),
                k.sign(c.challenge("eva", "g"), flags=1), k.sign(c.challenge("eva", "g"), kind="webauthn.create")]
    for proof in bad:  # used already, nobody's, signed by another key, for somebody else, for another gate …
        with pytest.raises(ConfirmError):
            await go(proof)
    with pytest.raises(ConfirmError):  # a key of a phone says nothing on a display
        await go(k.sign(c.challenge("panel:1", "g")), "panel:1", panel="1")
    old = c.challenge("eva", "g")
    c.asked[old] = (*c.asked[old][:2], time.time() - 1)
    with pytest.raises(ConfirmError):
        await go(k.sign(old))
    for body in (k.body(), {**k.body(), "id": "x"}, {**k.body(), "id": "novy12345", "pub": "AAAA"}, {**k.body(), "id": "novy12345", "kind": "?"}):
        with pytest.raises(ConfirmError):
            c.add_key("ota", body)
    c.drop_key("eva", "klic12345")
    with pytest.raises(ConfirmError):
        await go(k.sign(c.challenge("eva", "g")))


@pytest.fixture
def home(monkeypatch):
    """A gate that wants a PIN or a finger; Eva may open it, Ota may not, Bob is an administrator."""
    s, sent = main.store.data, []
    monkeypatch.setattr(main.store, "save", lambda: None)
    for k, v in {"devices": [{"id": "g", "plugin": "p", "kind": "gate", "name": "Brána", "config": {}, "info": {}, "tile": True, "allowed": ["eva"],
                              "verify": ["pin", "bio"]}], "secrets": {}, "things": [], "rooms": [], "light_tiles": [], "scenes": [], "panels": {}}.items():
        monkeypatch.setitem(s, k, v)
    roles = {"bob": "admin", "eva": "user", "ota": "user"}
    monkeypatch.setattr(type(main.authm), "users", property(lambda _: {k: {"role": r, "salt": "", "hash": ""} for k, r in roles.items()}))

    async def set_door(d, action):
        sent.append((action, main.sink.asked[d["id"]][1]))

    async def password(user, given):
        return user if given == "heslo" + user else None
    monkeypatch.setattr(main.plugins, "set_door", set_door)
    monkeypatch.setattr(main, "check_password", password)
    monkeypatch.setattr(main.confirm, "fails", {})
    monkeypatch.setattr(main.confirm, "asked", {})
    monkeypatch.setattr(main.confirm, "tell", lambda *a: None)
    monkeypatch.setattr(main.sink, "gates", {"g": {"state": "closed", "online": True}})

    def auth(request: Request):
        request.state.user = request.headers["x-user"]
        request.state.role = roles[request.state.user]

    def admin(request: Request):
        auth(request)
        if request.state.role != "admin":
            raise HTTPException(403)
    main.app.dependency_overrides |= {main.auth: auth, main.admin: admin}

    def ask(user, method, path, body=None):
        r = TestClient(main.app, base_url="https://dum.example").request(method, "/api" + path, json=body, headers={"x-user": user})
        return r.status_code, r.json()
    yield s, ask, sent
    main.app.dependency_overrides.clear()


def test_a_gate_opens_only_when_confirmed(home):
    s, ask, sent = home
    opens = lambda user, **x: ask(user, "POST", "/doors/g/control", {"action": "open", **x})  # noqa: E731
    assert ask("eva", "PUT", "/confirm", {"way": "pin", "code": "2580", "password": "x"})[0] == 400  # a borrowed phone
    assert ask("eva", "PUT", "/confirm", {"way": "pin", "code": "2580", "password": "hesloeva"})[1]["pin"] is True
    assert ask("ota", "PUT", "/confirm", {"way": "pin", "code": "1111", "password": "heslota"})[0] == 400
    assert ask("ota", "PUT", "/confirm", {"way": "pin", "code": "1111", "password": "hesloota"})[0] == 200
    assert opens("eva")[0] == 403 and opens("eva", proof={"pin": "1111"})[0] == 400 and opens("bob", proof={"pin": "2580"})[0] == 400
    assert opens("ota", proof={"pin": "1111"})[0] == 403 and not sent  # knows a PIN, but may not
    assert opens("eva", proof={"pin": "2580"})[0] == 200 and sent == [("open", "eva")]
    assert ask("eva", "POST", "/doors/g/control", {"action": "close"})[0] == 200  # closing never asks
    k = Key("klic12345", "web")
    assert ask("bob", "POST", "/confirm/keys", {**k.body(), "password": "heslobob"})[1]["keys"][0]["rp"] == "dum.example"
    ch = ask("bob", "POST", "/doors/g/challenge", {})[1]["challenge"]
    assert opens("bob", proof={"bio": k.sign(ch)})[0] == 200 and sent[-1] == ("open", "bob")
    assert ask("eva", "DELETE", "/confirm/keys/klic12345")[0] == 404 and ask("bob", "DELETE", "/confirm/keys/klic12345")[1]["keys"] == []
    assert "salt" not in json.dumps(ask("eva", "GET", "/confirm")[1])
    body = {"name": "Brána", "icon": "", "show": "text", "tile": True, "allowed": ["eva"]}
    assert ask("bob", "PUT", "/doors/g", {**body, "verify": ["face"]})[0] == 400
    assert ask("bob", "PUT", "/doors/g", body)[1]["verify"] == ["pin", "bio"]  # an older page does not turn it off
    assert ask("bob", "PUT", "/doors/g", {**body, "verify": []})[1]["verify"] == [] and opens("eva")[0] == 200


def test_from_a_display(home):
    s, ask, sent = home
    main.confirm.set("eva", "pin", "2580")
    main.confirm.set("ota", "pin", "1111")
    code, token = main.panels.code(None, "10.0.0.9")
    pid = main.panels.add({"code": code, "name": "Chodba", "tiles": ["gate:g"], "doors": True})
    web = TestClient(main.app, base_url="https://dum.example", cookies={main.panels_mod.COOKIE: token}, headers={"X-Housecontrol": "panel"})

    def do(room="gate:g", **x):
        return web.post("/panel/view", json={"room": room, "do": {"k": "gate:g", **x} if x else None}).json()
    assert 'data-room="gate:g"' in do("")["html"] and 'data-n="5"' in do()["html"] and "data-d=" in do()["html"]
    assert do(a="yes")["failed"] and do(a="ask")["failed"] and do(a="open", pin="0000")["failed"] and do(a="open", pin="1111")["failed"] and not sent
    main.confirm.fails.clear()
    r = do(a="open", pin="2580")
    assert r["opened"] and r["room"] == "" and sent == [("open", "eva (Chodba)")]
    main.sink.gates["g"]["state"] = "closed"
    k = Key("prst123456", "web")
    assert do(a="challenge")["ids"] == [] and do(a="learn", pin="1111").get("learn") is None
    learn = do(a="learn", pin="2580")
    assert learn["user"] == "eva" and do(a="key", challenge=learn["learn"], id=k.id, pub=k.body()["pub"])["learnt"]
    assert do(a="key", challenge=learn["learn"], id="jiny123456", pub=k.body()["pub"])["failed"]  # once
    ch = do(a="challenge")
    assert ch["ids"] == [k.id] and do(a="open", bio=k.sign(ch["challenge"]))["opened"] and sent[-1] == ("open", "eva (Chodba)")
    s["panels"][pid]["doors"] = False
    main.sink.gates["g"]["state"] = "closed"
    assert "data-n=" not in do()["html"] and do(a="open", pin="2580")["failed"]
    assert ask("bob", "DELETE", f"/panels/{pid}")[0] == 200 and not s["secrets"]["eva"]["keys"]


async def test_widgets_and_buttons(home):
    s, ask, sent = home
    w = main.widgets
    w.load("eva", False)
    assert w._toggle({**w.item("gate:g")}) == {"open": "gate:g"}  # the window of the tile asks
    for a in ("ask", "yes"):
        try:
            await w.act("eva", False, {"k": "gate:g", "a": a})
        except HTTPException as e:
            assert e.status_code == 403
    assert not sent
    await main.door_go("open", "Hue", True, "g", True)  # a button an administrator has set
    assert sent == [("open", "Hue")]


def test_the_alarm_on_a_display_and_in_a_widget(home, monkeypatch):
    s, ask, _ = home
    for k, v in {"alarm": {"exit": 0, "entry": 30, "siren": 60, "auto": False, "sirens": [], "lights": [], "sensors": {"Okno": {"home": True, "delay": False}}},
                 "alarm_codes": {}, "alarm_log": [], "alarm_state": {"mode": "off"}}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.alarm, "sensors", {})
    monkeypatch.setattr(main.alarm, "fails", {})
    code, token = main.panels.code(None, "10.0.0.7")
    main.panels.add({"code": code, "name": "Chodba", "tiles": ["alarm"]})
    web = TestClient(main.app, base_url="https://dum.example", cookies={main.panels_mod.COOKIE: token}, headers={"X-Housecontrol": "panel"})

    def do(room="alarm", **x):
        return web.post("/panel/view", json={"room": room, "do": {"k": "alarm", **x} if x else None}).json()
    assert 'data-room="alarm"' in do("")["html"] and "data-a=" not in do()["html"]  # nobody has a code yet
    main.alarm.set_code("eva", "2580")
    assert 'data-a="away"' in do()["html"]
    assert "Okno" in do(a="away")["failed"] and main.alarm.st["mode"] == "off"  # the sensor is silent: said first
    assert "failed" not in do(a="away") and main.alarm.st["mode"] == "away" and main.alarm.st["by"] == "Chodba"
    assert 'data-n="1"' in do()["html"] and do(a="open", pin="1111")["failed"] and do(a="off")["failed"] and main.alarm.st["mode"] == "away"
    w = main.widgets
    body = {"widgets": [{"n": 1, "type": "device", "items": ["alarm"], "sizes": [[150, 200]], "night": [False]}]}
    taps = lambda: [t[4] for t in w.paint("eva", False, body)["widgets"][0]["views"][0]["taps"]]  # noqa: E731
    assert {"open": "alarm"} in taps() and not [t for t in taps() if "do" in t]
    r = do(a="open", pin="2580")
    assert r["opened"] and r["room"] == "" and main.alarm.st["mode"] == "off" and s["alarm_log"][-1]["who"] == "eva"
    assert {"do": {"k": "alarm", "a": "home"}} in taps() and ("alarm" in [x["id"] for x in w.choices("eva", False, "tiles")["items"]])
    monkeypatch.setitem(s, "alarm", None)
    assert w.choices("eva", False, "device")["items"][-1]["id"] != "alarm" and "POPLACH" not in do("")["html"]
