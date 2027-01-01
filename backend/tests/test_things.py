"""Tiles of blinds, garden, appliances and meters: what a plugin may say, tiles without a device, switches, leaks and motion."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import main, sensing, things
from app.registry import Sensor


def test_only_what_is_known():
    c = things.clean("cover", {"state": "open", "position": 140, "tilt": 20, "error": "x" * 200, "evil": 1, "online": True})
    assert c == {"state": "open", "tilt": 20, "error": "x" * 80, "online": True}
    assert things.clean("sauna", {"on": "yes", "temp": True, "target": None}) == {"target": None} and things.clean("water", None) == {}
    assert things.command("cover", ["open", "position"], "position", 40) == 40 and things.command("cover", ["open"], "open", 9) is None
    for kind, can, action, value in (("cover", ["open"], "close", None), ("cover", ["position"], "position", 101), ("oven", ["start"], "start", None),
                                     ("sauna", ["on"], "explode", None), ("hood", ["speed"], "speed", True)):
        with pytest.raises(ValueError):
            things.command(kind, can, action, value)
    assert set(things.ACTIONS) == {*things.DEVICE_KINDS, "plug"}


def test_a_blind_does_not_move_for_ever():
    d, t = {"id": "d", "kind": "cover"}, {"id": "t", "kind": "shade", "name": "x"}
    assert things.view(t, d, {"state": "opening", "at": 1000, "online": True}, 1010)["state"] == "opening"
    assert things.view(t, d, {"state": "opening", "at": 1000, "online": True}, 1000 + things.MOVING + 1)["state"] == "stopped"


@pytest.fixture
def house(monkeypatch):
    s = main.store.data
    for k, v in {"things": [], "devices": [], "rooms": [], "sensor_tiles": [], "layouts": {}, "panels": {}}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    monkeypatch.setattr(main.sink, "things", {})
    monkeypatch.setattr(main.sink, "lights", {})
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    yield s, TestClient(main.app)
    main.app.dependency_overrides.clear()


def dev(s, i, kind, **x):
    s["devices"].append({"id": i, "plugin": "p", "kind": kind, "name": i, "config": {}, "info": {"can": list(things.ACTIONS.get(kind, ()))}, **x})


def test_tile_first_device_later(house, monkeypatch):
    s, c = house
    key = c.post("/api/things", json={"kind": "shade", "name": "Shade"}).json()["key"]
    tid = key.split(":")[1]
    view = main.thing_views()[0]
    assert view["device"] is None and view["can"] == [] and c.post(f"/api/things/{tid}/control", json={"action": "open"}).status_code == 409
    dev(s, "c", "cover")
    dev(s, "m", "mower")
    assert c.put(f"/api/things/{tid}", json={"name": "Shade", "device": "m"}).status_code == 400  # a mower is not a blind
    assert c.put(f"/api/things/{tid}", json={"name": "Shade", "device": "c"}).json()["key"] == key
    sent = []

    async def told(self, d, action, value):
        sent.append((d["id"], action, value))
    monkeypatch.setattr(type(main.plugins), "set_thing", told)
    main.sink.thing_state("c", {"state": "closed", "position": 0, "online": True})
    assert c.post(f"/api/things/{tid}/control", json={"action": "open"}).json()["state"] == "opening"
    assert c.post(f"/api/things/{tid}/control", json={"action": "position", "value": 300}).status_code == 400 and sent == [("c", "open", None)]
    assert c.delete(f"/api/things/{tid}").json() == {"ok": True} and s["things"] == []


def test_a_gate_keeps_its_place(house):
    s, c = house
    key = c.post("/api/things", json={"kind": "garage", "name": "Garage"}).json()["key"]
    s["layouts"]["me"] = {"tile_order": ["tv:1", key, "plans"], "hidden_tiles": [], "tile_area": {key: "out"}}
    s["panels"]["p"] = {"tiles": [key]}
    dev(s, "g", "gate")
    assert c.put(f"/api/things/{key.split(':')[1]}", json={"name": "Garage", "device": "g"}).json()["key"] == "gate:g"
    me = s["layouts"]["me"]
    assert me["tile_order"] == ["tv:1", "gate:g", "plans"] and me["tile_area"] == {"gate:g": "out"} and s["panels"]["p"]["tiles"] == ["gate:g"]
    assert s["things"] == [] and s["devices"][0]["tile"] is True and s["devices"][0]["label"] == "Garage"


def test_switch(house, monkeypatch):
    s, c = house
    state = {"on": False}

    async def call(self, pid, fn, *args):
        if fn == "plug.set":
            state["on"] = args[1]
        return dict(state)
    monkeypatch.setattr(type(main.plugins), "call", call)
    monkeypatch.setattr(type(main.plugins), "_full", staticmethod(lambda d: d))
    dev(s, "heater", "plug")
    dev(s, "pump", "plug")
    s["rooms"].append({"id": "r", "name": "r", "heater": {"device": "heater"}})
    assert c.post("/api/things", json={"kind": "switch", "name": "x", "device": "heater"}).status_code == 400  # the room's own
    tid = c.post("/api/things", json={"kind": "switch", "name": "Pump", "device": "pump"}).json()["key"].split(":")[1]
    assert main.thing_views()[0]["on"] is False and main.thing_views()[0]["online"] is True
    assert c.post(f"/api/things/{tid}/control", json={"action": "on"}).json()["on"] is True and state["on"] is True
    state["on"] = False  # by hand
    asyncio.run(main.plugins.ask_plug(s["devices"][1]))
    assert main.thing_views()[0]["on"] is False


def test_leak_and_motion(tmp_path):
    ev = sensing.Events(tmp_path / "e.db")
    wet, pir, old = Sensor("wet"), Sensor("pir"), Sensor("old")
    wet.data, pir.data, old.data = {"leak": True}, {"occupancy": False}, {"leak": True}
    wet.last_seen = pir.last_seen = time.time()
    old.last_seen = time.time() - 2 * 86400
    have = {s.name: s for s in (wet, pir, old)}
    tile = lambda kind, *names: sensing.tile_view({"id": "1", "name": "x", "kind": kind, "sensors": list(names)}, have, ev)  # noqa: E731
    assert tile("leak", "wet", "old")["on"] and not tile("leak", "old")["on"] and not tile("leak", "old")["online"]
    assert tile("motion", "pir")["on"] is False and tile("motion", "pir")["online"] and not tile("motion")["online"]
