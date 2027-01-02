"""Radiator valves, the order of the sources of heat and their help, and what a boiler learns about it."""
import asyncio
import time
from types import SimpleNamespace

from app import heating, main, notify, rules, things
from app.config import Config
from app.control import RoomControl
from app.registry import Registry
from app.store import Store

run = asyncio.run


class House:
    def __init__(self, tmp_path, **room):
        self.reg, self.store, self.sent, self.told, self.plug = Registry(), Store(tmp_path / "c.json"), [], [], []
        self.sink, self.fail = SimpleNamespace(things={}), False
        self.devices = {i: {"id": i, "name": i, "kind": "valve", "info": {"min": 5.0, "max": 30.0, "step": 0.5}} for i in ("v1", "v2")}
        self.room = self.store.upsert_room({"name": "R", "ac": None, "sensor": "t", "regulation": "offset", "target": 21.0,
                                            "heater": {"device": None, "valves": ["v1"], "enabled": True}, **room})
        self.c = RoomControl(Config(), self.reg, self.store, self, self, None, None, self.sink)
        self.h = self.c.heat

    # what the air conditioners and the plugins are for the control
    async def send(self, ac, cmd):
        self.sent.append(cmd)
        self.reg.ac(ac).state.update(cmd)

    def device(self, i):
        return self.devices.get(i)

    async def set(self, ref, on, auto_off=None):
        self.plug.append(on)
        return {}

    async def set_thing(self, d, action, value):
        if self.fail:
            raise RuntimeError("no")
        self.told.append((d["id"], value))

    def says(self, i="v1", **v):
        self.sink.things.setdefault(i, {}).update({"online": True, "ts": time.time(), **v})

    def sensor(self, t):
        s = self.reg.sensor("t")
        s.data, s.last_seen = {"temperature": t}, time.time()

    def ac(self, power, mode="heat"):
        a = self.reg.ac("ac")
        a.state, a.online, a.last_seen = {"power": power, "mode": mode, "target": 21, "indoor": 25}, True, time.time()

    def valves(self, force=False):
        run(self.h.tick_valves(self.room, force))
        return self.told[-1][1] if self.told else None

    def help(self, minutes=0):
        if minutes:
            self.h.watch[self.room["id"]]["at"] -= minutes * 60
        run(self.h.tick_help(self.room))
        return bool(self.room.get("helping"))


def test_a_valve_gets_what_is_missing_in_the_room(tmp_path):
    h = House(tmp_path)
    h.sensor(20.0)
    h.says(temp=24.0, target=18.0)
    assert h.valves() == 25.0                       # it measures 4 more than there is in the room
    h.says(temp=24.4)
    h.valves()
    assert len(h.told) == 1                         # a small correction waits
    h.says(temp=24.4, target=25.0)
    h.h.sent["v1"]["at"] -= 700
    assert h.valves() == 25.5
    h.sensor(21.3)
    h.says(temp=25.0, target=25.5)
    h.h.sent["v1"]["at"] -= 700
    assert h.valves() == 24.5 < 25.0                # warm enough: it closes
    h.reg.sensors["t"].last_seen = 0                # the sensor is silent: the valve regulates by itself
    h.says(target=24.5)
    assert h.valves() == 21.0


def test_off_means_frost_protection_and_hands_win(tmp_path):
    h = House(tmp_path, sensor=None, temp_from="valves")
    h.says(temp=20.0, target=21.0)
    assert h.valves() is None and h.c.room_temp(h.room) == 20.0  # it has it already
    h.says(target=23.0)                             # somebody turned it
    h.valves()
    assert h.room["target"] == 23.0 and h.told == []
    h.says(target=5.0)                              # an open window, nobody wants 5 degrees
    h.valves()
    assert h.room["target"] == 23.0 and h.told == []
    h.h.sent["v1"]["at"] -= 1300
    assert h.valves() == 23.0
    run(h.c.apply(h.room, {"heater": False}))
    assert h.told[-1] == ("v1", heating.FROST)
    h.says(target=heating.FROST)
    h.valves()
    h.says(target=19.0)                             # opened by hand while the heating is off
    n = len(h.told)
    h.valves()
    assert len(h.told) == n and h.room["target"] == 23.0


def test_a_silent_valve_is_asked_less_and_less(tmp_path):
    h = House(tmp_path)
    h.sensor(20.0)
    h.valves()
    assert h.told == [("v1", 21.0)]
    for late, n in ((500, 1), (700, 2), (700, 2), (700, 3)):
        h.h.sent["v1"]["at"] -= late
        h.valves()
        assert len(h.told) == n
    h.fail = True
    run(h.h.tick_valves(h.room, True))
    assert h.c.status(h.room)["heater"]["error"] == "no"
    h.devices.clear()
    h.valves()
    assert "neexistuje" in h.c.status(h.room)["heater"]["error"]


def test_who_wants_heat(tmp_path):
    h = House(tmp_path)
    assert h.h.demand() == {"wants": None}
    h.says(temp=20.0, target=22.0)
    assert h.h.demand() == {"wants": True} and h.h.heats(h.room)
    h.says(position=0)
    assert h.h.demand() == {"wants": False}
    h.says(heats=True)
    assert h.h.demand() == {"wants": True}
    h.room["heater"]["valves"].append("v2")
    h.says("v2", temp=22.0, target=20.0)
    h.sink.things["v1"]["ts"] -= heating.HEARD + 1  # the one that wanted has been silent for hours
    assert h.h.demand() == {"wants": False}
    h.says("v2", online=False)
    assert h.h.demand() == {"wants": None}
    h.room["heater"] = None
    assert h.h.demand() is None


def test_the_order(tmp_path):
    room = {"ac": "a", "heater": {"device": "p", "valves": ["v1"]}}
    assert [s["k"] for s in heating.sources(room)] == ["valves", "ac", "plug"] and not any(s["help"] for s in heating.sources(room))
    assert heating.warm(room) == "valves" and not heating.heater_first(room)  # nobody has chosen the order yet
    room["sources"] = heating.clean_sources([{"k": "plug", "help": True}, {"k": "x"}, {"k": "ac", "help": True}, {"k": "ac"}, 5])
    assert heating.sources(room) == [{"k": "plug", "help": False}, {"k": "ac", "help": True}, {"k": "valves", "help": False}]
    assert heating.warm(room) == "plug" and heating.heater_first(room)
    assert heating.sources({"ac": "a", "heater": None, "sources": room["sources"]}) == [{"k": "ac", "help": False}]


def test_the_air_conditioner_helps_and_is_turned_off_again(tmp_path):
    h = House(tmp_path, ac="ac", sources=[{"k": "valves", "help": False}, {"k": "ac", "help": True}])
    h.sensor(19.0)
    h.ac(False)
    assert not h.help() and not h.help(20)
    h.sensor(19.4)                                  # it is getting warmer
    assert not h.help(20) and not h.help(20)
    assert h.help(11) and h.sent == [{"power": True, "mode": "heat", "target": 21.0}]
    assert h.c.status(h.room)["heater"]["helping"] == ["ac"] and h.h.main(h.room) == "valves"
    h.sensor(20.9)
    assert h.help()
    h.sensor(21.0)
    assert not h.help() and h.sent[-1] == {"power": False}


def test_somebody_else_decides(tmp_path):
    def helped(name, **room):
        h = House(tmp_path / name, ac="ac", sources=[{"k": "valves"}, {"k": "ac", "help": True}], **room)
        h.sensor(18.0)
        h.ac(False)
        h.help()
        assert h.help(31)
        return h
    h = helped("a")
    h.room["helping"]["at"] -= 100
    h.ac(False)                                     # turned off by its remote: it stays off
    h.help()
    h.sensor(21.5)
    assert not h.help() and len(h.sent) == 1
    h = helped("b")
    run(h.c.apply(h.room, {"heater": False}))       # the heating is turned off, the one that helps, too
    assert h.sent[-1] == {"power": False} and "helping" not in h.room
    h = helped("c")
    run(h.c.apply(h.room, {"power": True, "mode": "cool", "heater": False}))
    assert h.sent[-1]["mode"] == "cool" and not h.help() and len(h.sent) == 2
    h = House(tmp_path / "d", ac="ac", sources=[{"k": "valves"}, {"k": "ac", "help": True}])
    h.sensor(18.0)
    h.ac(True, "cool")                              # it cools because somebody wants it: nobody touches it
    h.help()
    assert not h.help(31) and h.sent == []


def test_valves_and_a_plug_help(tmp_path):
    h = House(tmp_path, ac="ac", heater={"device": "p", "valves": ["v1"], "enabled": False},
              sources=[{"k": "ac"}, {"k": "valves", "help": True}, {"k": "plug", "help": False}])
    h.sensor(18.0)
    h.ac(True)
    h.says(temp=18.0, target=7.0)
    assert h.valves() is None
    h.help()
    assert h.help(31) and h.valves() == 21.0 and h.sent == []
    run(h.c.tick_heater(h.room))
    assert h.plug == [False]                        # not to be used
    h.sensor(21.1)
    h.says(target=21.0)
    assert not h.help() and h.valves() == heating.FROST and h.sent == []  # it was heating before, it goes on


def test_a_boiler_runs_while_a_valve_wants(tmp_path):
    fact = lambda v: next((f for f in notify.facts({  # noqa: E731
        "rooms": [], "light_tiles": [], "tvs": [], "vacuums": [], "cars": [], "sensors": [], "things": [], "anyone": None, "outdoor": None,
        "valves": v}) if f["id"] == "valves:all"), None)
    assert fact({"wants": True})["props"] == {"demand": True} and fact(None) is None
    c = rules._condition({"subject": "valves:all", "prop": "demand", "op": "is", "value": True})
    known = {"valves:all": fact({"wants": None})["props"]}
    assert rules.Rules._one(c, known, True) is None and rules.Rules._one(c, {"valves:all": {"demand": False}}, True) is False


def test_valves_in_a_room(monkeypatch):
    from fastapi.testclient import TestClient
    s = main.store.data
    dev = lambda i, kind="valve": {"id": i, "plugin": "p", "kind": kind, "name": i, "config": {}, "info": {}}  # noqa: E731
    for k, v in {"things": [], "devices": [dev("v1"), dev("v2"), dev("p", "plug")], "rooms": []}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    try:
        c = TestClient(main.app)
        r = c.post("/api/rooms", json={"name": "A", "heater": {"valves": ["v1"]}, "sources": [{"k": "valves"}]}).json()
        assert r["temp_from"] == "valves" and r["heater"] == {"device": None, "valves": ["v1"], "enabled": True} and r["heater_first"]
        assert r["sensor_state"]["values"] == {} and r["heater_name"] is None
        assert c.post("/api/rooms", json={"name": "B", "heater": {"valves": ["v1"]}}).status_code == 400  # taken
        assert c.post("/api/rooms", json={"name": "B", "heater": {"valves": ["p"]}}).status_code == 400
        assert c.put(f"/api/rooms/{r['id']}", json={"name": "A", "heater": {"valves": ["v1", "v2"], "device": "p"}}).json()["heater"]["valves"] == ["v1", "v2"]
        assert main.rooms_with({"v2"}) == ["A"] and main.sink.used("v2")
        assert ("device", "v2") in main.access.links()
    finally:
        main.app.dependency_overrides.clear()
    assert "valve" not in things.TILES
