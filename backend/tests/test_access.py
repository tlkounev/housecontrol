"""What an administrator hides from a user is nowhere: not in the overview, widgets or notifications, and its commands are refused."""
import json

import pytest
from fastapi.testclient import TestClient

from app import access, main
from app.access import merge
from app.auth import Auth
from app.registry import AirConditioner, Sensor


@pytest.fixture
def house(monkeypatch, tmp_path):
    s = main.store.data
    dev = lambda i, kind, **x: {"id": i, "plugin": "p", "kind": kind, "name": f"Name-{i}", "config": {"uid": i}, "info": {}, **x}  # noqa: E731
    room = lambda i, **x: {"id": i, "name": f"Name-{i}", "ac": None, "sensor": None, "regulation": "ac", "schedule": [], "heater": None, **x}  # noqa: E731
    for k, v in {
        "rooms": [room("bed", ac="ac1", sensor="Sensor-bed", heater={"device": "heat", "enabled": True}), room("hall", sensor="Sensor-hall")],
        "devices": [dev("heat", "plug"), dev("l1", "plug", light=True), dev("l2", "plug", light=True), dev("telly", "tv"), dev("bot", "vacuum"),
                    dev("gate", "gate", tile=True, relays={"open": "r1", "close": "r2", "stop": None}, sensor="Sensor-gate", time=20, allowed=["pavla"]),
                    dev("r1", "plug"), dev("r2", "plug"), dev("wash", "plug")],
        "light_tiles": [{"id": "lt", "name": "Name-lt", "lights": ["l1", "l2"]}, {"id": "lt2", "name": "Name-lt2", "lights": ["l2"]}],
        "sensor_tiles": [{"id": "air", "name": "Name-air", "kind": "air", "sensors": ["Sensor-air"]}],
        "things": [{"id": "sw", "name": "Name-sw", "kind": "switch", "device": "wash"}],
        "scenes": [{"id": "night", "name": "Name-night", "tile": True, "at": "room:bed", "schedule": [], "button": None,
                    "steps": [{"k": "light:l1", "set": {"on": False}}, {"k": "light:l2", "set": {"on": False}}]}],
        "ui": {}, "layouts": {}, "panels": {}, "hidden": {},
    }.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    sensors = {}
    for n in ("bed", "hall", "gate", "air", "free"):
        sensors[f"Sensor-{n}"] = x = Sensor(f"Sensor-{n}")
        x.data = {"temperature": 20, "battery": 50, "smoke": False}
    monkeypatch.setattr(main.registry, "sensors", sensors)
    monkeypatch.setattr(main.registry, "acs", {"ac1": AirConditioner("ac1")})
    main.registry.acs["ac1"].state = {"name": "Name-ac", "outdoor": 7, "power": True}
    monkeypatch.setattr(main, "authm", Auth(tmp_path, True))
    monkeypatch.setattr(main.screens, "auth", main.authm, raising=False)
    main.authm.add_user("boss", "password-1", "admin")
    main.authm.add_user("pavla", "password-1", "user")

    def client(user):
        c = TestClient(main.app)
        c.headers["Cookie"] = f"{main.SESSION_COOKIE}={main.authm.create_session(user, True, '')[0]}"
        return c
    yield s, client("boss"), client("pavla")


ALL = ["room:bed", "light:lt", "tv:telly", "vacuum:bot", "gate:gate", "sensors:air", "thing:sw", "scene:night", "outdoor", "plans", "notify"]


def hide(boss, *keys):
    r = boss.put("/api/users/pavla/sees", json={"hidden": list(keys)})
    assert r.status_code == 200 and r.json()["hidden"] == sorted(keys)


def test_nothing_about_hidden_tiles_is_sent(house):
    _, boss, pavla = house
    full = pavla.get("/api/overview").json()
    assert {r["id"] for r in full["rooms"]} == {"bed", "hall"} and "denied" not in full["ui"]
    hide(boss, *ALL)
    text = "".join(json.dumps(pavla.get(u).json(), ensure_ascii=False) for u in
                   ("/api/overview", "/api/rooms", "/api/sensors", "/api/acs", "/api/firmware", "/api/notify", "/api/widgets/choices?type=tiles"))
    for name in ("Name-bed", "Name-heat", "Name-ac", "ac1", "Name-telly", "Name-bot", "Name-gate", "Name-r1", "Name-air", "Name-sw", "Name-wash",
                 "Name-night", "Sensor-bed", "Sensor-gate", "Sensor-air", "Name-l1"):
        assert name not in text, name
    assert '"Name-lt"' not in text
    for name in ("Name-hall", "Sensor-hall", "Sensor-free", "Name-lt2", "Name-l2"):  # a light of two tiles stays, so does what no tile uses
        assert name in text, name
    ov = pavla.get("/api/overview").json()
    assert ov["ui"]["denied"] == ["outdoor", "plans", "notify"] and ov["weather"] is None
    assert {r["id"] for r in boss.get("/api/overview").json()["rooms"]} == {"bed", "hall"}


def test_rest_of_a_scene_and_the_temperature_outside(house):
    _, boss, pavla = house
    hide(boss, "room:bed", "light:lt")
    ov = pavla.get("/api/overview").json()
    assert ov["scenes"][0]["at"] is None and [x["k"] for x in ov["scenes"][0]["steps"]] == ["light:l2"]
    assert [(a["name"], a["state"]) for a in ov["acs"]] == [("", {"outdoor": 7})]
    main.widgets.load("pavla", False)
    assert main.widgets.item("outdoor") and main.widgets.item("room:bed") is None
    hide(boss, "outdoor")
    main.widgets.load("pavla", False)
    assert main.widgets.item("outdoor") is None
    main.widgets.load("pavla", True)  # a panel that happens to have the name of a user
    assert main.widgets.item("outdoor") and main.widgets.item("room:bed")


REFUSED = [
    ("post", "/api/rooms/bed/control", {"power": False}), ("post", "/api/rooms/bed/hold", {"hold": "next"}), ("get", "/api/rooms/bed/history", None),
    ("put", "/api/rooms/bed/schedule", []), ("post", "/api/light-tiles/lt/control", {"on": True}), ("post", "/api/light-tiles/lt/hold", {}),
    ("post", "/api/lights/l1/control", {"on": True}), ("post", "/api/acs/ac1/control", {"power": True}), ("post", "/api/tvs/telly/control", {"key": "power"}),
    ("get", "/api/tvs/telly/inputs", None), ("post", "/api/vacuums/bot/control", {"action": "start"}), ("post", "/api/doors/gate/control", {"action": "open"}),
    ("get", "/api/doors/gate/log", None), ("get", "/api/sensor-tiles/air/log", None), ("post", "/api/things/sw/control", {"action": "on"}),
    ("get", "/api/things/sw/log", None), ("post", "/api/scenes/night/run", {}), ("get", "/api/outdoor/history", None),
    ("get", "/api/weather/forecast", None), ("put", "/api/rooms/hall/schedule", []), ("put", "/api/notify", {}),
]


@pytest.mark.parametrize("method, url, body", REFUSED)
def test_commands_are_refused(house, monkeypatch, method, url, body):
    _, boss, pavla = house
    monkeypatch.setattr(main, "NOT_HERE", "hidden from him")
    hide(boss, *ALL)
    r = pavla.request(method, url, **({"json": body} if body is not None else {}))
    assert r.status_code == 404 and r.json()["error"] == "hidden from him", r.text
    for what in ({"k": "room:bed", "a": "toggle"}, {"k": "scene:night", "a": "toggle"}, {"k": "gate:gate", "a": "ask"}):
        assert pavla.post("/api/widgets", json={"widgets": [], "do": what}).status_code == 404


def test_every_endpoint_with_an_id_is_known():
    """A new endpoint for users must say which tile it belongs to."""
    other = ("/firmware/", "/api/looks/", "/api/presence/devices/", "/api/notify/devices/", "/api/photos/file/", "/api/confirm/keys/")
    for r in main.app.routes:
        deps = [d.call for d in getattr(r, "dependant", None).dependencies] if getattr(r, "dependant", None) else []
        if main.auth in deps and main.admin not in deps and "{" in r.path and not r.path.startswith(other):
            assert any(r.path.startswith(p + "/") for p in access.PATHS), r.path


def test_a_layout_keeps_what_its_owner_does_not_see(house):
    s, boss, pavla = house
    lay = {"areas": [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}, {"id": "c", "name": "C"}], "tile_order": ["room:hall", "room:bed", "tv:telly"],
           "tile_area": {"room:bed": "b", "settings": "c", "tv:telly": "a"}, "hidden_tiles": ["light:lt"]}
    assert pavla.put("/api/ui", json=lay).status_code == 200
    hide(boss, "room:bed", "light:lt")
    ui = pavla.get("/api/overview").json()["ui"]
    assert [a["id"] for a in ui["areas"]] == ["a", "c"] and ui["tile_order"] == ["room:hall", "tv:telly"]
    assert ui["hidden_tiles"] == [] and "room:bed" not in ui["tile_area"]
    ui = pavla.put("/api/ui", json={"tile_order": ["tv:telly", "room:hall"], "areas": ui["areas"][::-1], "tile_area": ui["tile_area"], "hidden_tiles": []}).json()
    assert [a["id"] for a in ui["areas"]] == ["c", "a"]
    own = s["layouts"]["pavla"]
    assert own["tile_order"] == ["tv:telly", "room:hall", "room:bed"] and [a["id"] for a in own["areas"]] == ["c", "a", "b"]
    assert own["tile_area"]["room:bed"] == "b" and own["hidden_tiles"] == ["light:lt"]
    hide(boss)
    assert [a["id"] for a in pavla.get("/api/overview").json()["ui"]["areas"]] == ["c", "a", "b"] and s["hidden"] == {}
    assert merge([1, 2, 3], [3], lambda x: x == 1) == [1, 3]


def test_who_may_set_it(house):
    s, boss, pavla = house
    assert pavla.put("/api/users/pavla/sees", json={"hidden": []}).status_code == 403 and pavla.get("/api/users/pavla/sees").status_code == 403
    assert boss.get("/api/users/nobody/sees").status_code == 404
    for bad in (None, "x", [1]):
        assert boss.put("/api/users/pavla/sees", json={"hidden": bad}).status_code == 400
    assert boss.put("/api/users/pavla/sees", json={"hidden": ["room:bed", "settings", "room:gone"]}).json()["hidden"] == ["room:bed"]
    main.authm.set_role("pavla", "admin")  # an administrator sees everything
    assert len(pavla.get("/api/overview").json()["rooms"]) == 2
    main.authm.set_role("pavla", "user")
    main.access.renamed("room:bed", "room:new")
    assert s["hidden"] == {"pavla": ["room:new"]}
    assert boss.delete("/api/users/pavla").status_code == 200 and s["hidden"] == {}


def test_notifications(house, monkeypatch):
    _, boss, _ = house
    hide(boss, "room:bed", "vacuum:bot")
    n, told = main.notify, []
    monkeypatch.setitem(main.store.data, "notify", {"devices": {}, "users": {u: {
        "ready": {"vacuum": True, "alarm": True, "battery": True}, "quiet": None,
        "rules": [{"id": "r" + u, "enabled": True, "subject": "room:bed", "prop": "temp", "op": "above", "value": 1, "for": 0, "repeat": 0, "when": "always",
                   "urgent": False, "text": ""}]} for u in ("boss", "pavla")}})
    monkeypatch.setattr(n, "box", type("B", (), {"data": {}, "save": lambda self: None})())
    monkeypatch.setattr(n, "last", {})
    monkeypatch.setattr(n, "since", {})
    monkeypatch.setattr(n, "send", lambda user, title, text, urgent=False: told.append((user, title)))
    main.registry.sensors["Sensor-bed"].data = {"temperature": 20, "battery": 5, "smoke": True}
    main.registry.sensors["Sensor-bed"].last_seen = __import__("time").time()
    n.tick()
    assert told.count(("boss", "Sensor-bed")) == 2 and told.count(("pavla", "Sensor-bed")) == 1  # the smoke, not the battery
    assert ("boss", "Name-bed") in told and ("pavla", "Name-bed") not in told
