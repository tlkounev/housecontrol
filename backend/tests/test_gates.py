"""Gates made of two relays, and buttons that open gates and locks."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import gates as gates_mod
from app import main
from app.plugin_devices import PluginError
from app.registry import Sensor


@pytest.fixture
def house(monkeypatch):
    s = main.store.data
    plug = lambda i, **x: {"id": i, "plugin": "p", "kind": "plug", "name": i, "config": {"uid": i}, "info": {}, "auto": True, **x}  # noqa: E731
    remote = {"id": "car", "plugin": "p", "kind": "remote", "name": "Car", "config": {}, "info": {"buttons": ["one", "two", "three"]}}
    lock = {"id": "lock", "plugin": "p", "kind": "lock", "name": "Lock", "config": {}, "info": {}, "tile": True}
    for k, v in {"things": [], "rooms": [], "scenes": [], "light_tiles": [], "sensor_tiles": [], "layouts": {}, "panels": {},
                 "devices": [plug("o"), plug("c"), plug("x"), plug("lamp", light=True), remote, lock]}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    for k in ("gates", "lights", "locks", "asked"):
        monkeypatch.setattr(main.sink, k, {})
    monkeypatch.setattr(main.events, "put", lambda *a: False)
    sensor = Sensor("Gate sensor")
    sensor.measures, sensor.data = ["contact"], {"contact": True}
    monkeypatch.setitem(main.registry.sensors, "Gate sensor", sensor)
    monkeypatch.setattr(gates_mod, "PULSE", 0.01)
    sent = []

    async def switch(self, did, on, auto_off):
        sent.append((did, on))
        main.sink.lights.setdefault(did, {}).update(on=on, online=True)
        return {"on": on}
    monkeypatch.setattr(type(main.plugins), "set", switch)
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    yield s, TestClient(main.app), sent, sensor
    main.app.dependency_overrides.clear()


GATE = {"name": "Gate", "open": "o", "close": "c", "sensor": "Gate sensor", "time": 20}


def test_only_free_relays(house):
    s, c, _, _ = house
    for bad in ({"open": None}, {"close": "o"}, {"open": "car"}, {"open": "lamp"}, {"open": ["o"]}, {"sensor": "no"}, {"time": 1}, {"time": True}, {"name": ""}):
        assert c.post("/api/gates", json={**GATE, **bad}).status_code == 400, bad
    did = c.post("/api/gates", json=GATE).json()["id"]
    assert c.post("/api/gates", json={**GATE, "open": "x"}).status_code == 400  # "c" belongs to the first one
    assert c.put(f"/api/gates/{did}", json={**GATE, "stop": "x"}).status_code == 200
    # nobody gets to the relay around the gate
    assert c.post("/api/things", json={"kind": "switch", "name": "Hole", "device": "o"}).status_code == 400
    assert c.put("/api/devices/o/light", json={"light": True}).status_code == 400
    assert c.delete(f"/api/gates/{did}").status_code == 200 and c.delete(f"/api/gates/{did}").status_code == 404
    assert c.post("/api/things", json={"kind": "switch", "name": "Free", "device": "o"}).status_code == 200


def test_from_closed_to_open_and_back(house, monkeypatch):
    s, c, sent, sensor = house
    did = c.post("/api/gates", json=GATE).json()["id"]
    assert c.post("/api/things", json={"kind": "gate", "name": "Front gate", "device": did}).json()["key"] == f"gate:{did}"
    state = lambda: main.sink.gates[did]["state"]  # noqa: E731
    assert state() == "closed"
    asyncio.run(main.door_go("open", "me", True, did))
    assert sent == [("o", True), ("o", False)] and state() == "opening"
    sensor.data["contact"] = False
    main.gates.contact("Gate sensor", False)
    main.gates.tick()
    assert state() == "opening"  # on its way
    main.sink.gates[did]["at"] -= 21
    main.gates.tick()
    assert state() == "open"
    sent.clear()
    main.sink.lights["o"]["on"] = True  # stuck: never both at once
    asyncio.run(main.door_go("close", "me", True, did))
    assert sent == [("o", False), ("c", True), ("c", False)] and state() == "closing"
    main.sink.gates[did]["at"] -= 21
    main.gates.tick()
    assert state() == "open"  # something was in the way, the sensor did not see it closed
    sensor.data["contact"] = True
    main.gates.contact("Gate sensor", True)
    assert state() == "closed"
    main.gates.contact("Gate sensor", False)  # somebody used the remote of the motor
    assert state() == "opening"
    assert main.gates.renamed("Gate sensor", "New") and s["devices"][-1]["sensor"] == "New"


def test_without_a_sensor_and_with_a_dead_relay(house, monkeypatch):
    s, c, sent, _ = house
    did = c.post("/api/gates", json={**GATE, "sensor": None}).json()["id"]
    asyncio.run(main.door_go("close", "me", True, did))
    main.sink.gates[did]["at"] = time.time() - 30
    main.gates.tick()
    assert main.sink.gates[did]["state"] == "closed" and main.sink.gates[did]["online"] is True
    main.sink.lights["o"] = {"online": False}
    main.gates.tick()
    assert main.sink.gates[did]["online"] is False

    async def dead(self, did, on, auto_off):
        raise PluginError("no answer")
    monkeypatch.setattr(type(main.plugins), "set", dead)
    with pytest.raises(Exception) as e:
        asyncio.run(main.door_go("open", "me", True, did))
    assert "no answer" in str(e.value.detail) and main.sink.gates[did]["state"] == "closed"


def test_buttons(house, monkeypatch):
    """A gate and a lock opened by a remote: who it was, and nothing blindly"""
    s, c, sent, _ = house
    for k, v in {"buttons": [], "remote_for": {}}.items():
        monkeypatch.setitem(s, k, v)
    did = c.post("/api/gates", json=GATE).json()["id"]
    step = lambda k, a: [{"k": k, "set": {"action": a}}]  # noqa: E731
    put = lambda do, back=(): c.post("/api/buttons/car", json={"key": "main", "gesture": "double", "do": do, "back": list(back)})  # noqa: E731
    assert put(step("gate:" + did, "unlock")).status_code == 400 and put(step("gate:" + did, "open")).status_code == 200
    who, real = [], main.door_go

    async def go(action, name, *more):
        who.append((action, name))
        await real(action, name, *more)
    monkeypatch.setattr(main, "door_go", go)

    async def press(gesture):
        main.sink.on_remote("car", "main", gesture)
        await asyncio.gather(*main.buttons.jobs)
    asyncio.run(press("click"))
    assert not sent  # nobody gave it any work
    asyncio.run(press("double"))
    assert sent == [("o", True), ("o", False)] and who == [("open", "Car")]
    put(step("lock:lock", "unlock"), step("lock:lock", "lock"))
    told = []

    async def door(self, d, action):
        told.append(action)
    monkeypatch.setattr(type(main.plugins), "set_door", door)
    asyncio.run(press("double"))
    assert told == []  # an unknown state: rather nothing
    main.sink.locks["lock"] = {"locked": True}
    asyncio.run(press("double"))
    assert told == ["unlock"]


def test_others_do_not_see_what_is_inside(house):
    s, c, _, _ = house
    did = c.post("/api/gates", json=GATE).json()["id"]
    main.plugins.device(did)["tile"] = True
    assert "relays" in main.doors("me", True)[-1] and not {"relays", "buttons", "sensor"} & set(main.doors("guest", False)[-1])
