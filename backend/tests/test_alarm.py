"""The alarm: what starts it, delays, codes, sirens and what happens after a restart."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from app import alarm as alarm_mod
from app import main, scenes
from app.alarm import Alarm, AlarmError
from app.store import Store

run = asyncio.run


class House:
    def __init__(self, tmp_path, monkeypatch, **cfg):
        self.now = 1_800_000_000.0
        monkeypatch.setattr(alarm_mod.time, "time", lambda: self.now)
        self.store, self.home, self.said, self.sirens, self.lit, self.broken = Store(tmp_path / "c.json"), True, [], [], [], False
        self.sensors = {}
        for n in ("door", "window"):
            self.set(n, contact=True)
        self.set("hall", occupancy=False)
        self.a = self.make()
        self.a.setup({"exit": 60, "entry": 30, "siren": 180, "auto": True, "sirens": ["s"], "lights": ["l"], "sensors": {
            "door": {"home": True, "delay": True}, "window": {"home": True, "delay": False}, "hall": {"home": False, "delay": False}}, **cfg})
        self.a.set_code("eva", "1234")
        self.a.set_code("tom", "987654")

    def make(self):
        return Alarm(self.store, self.sensors, lambda now: self.home, self.siren, self.light, lambda *x: self.said.append(x))

    def set(self, n, age=0, **v):
        self.sensors[n] = SimpleNamespace(data=v, age=lambda: age)

    async def siren(self, i, on, minutes):
        if self.broken:
            raise RuntimeError("no")
        self.sirens.append((on, minutes))

    async def light(self, i):
        self.lit.append(i)

    def go(self, s=0):
        self.now += s
        run(self.a.tick())
        st = self.a.st
        return st["mode"], bool(st.get("entry")), bool(st.get("alarm"))

    def away(self):
        self.a.arm("away", "eva")
        assert self.go(61) == ("away", False, False)


@pytest.fixture
def h(tmp_path, monkeypatch):
    return House(tmp_path, monkeypatch)


def test_leaving_and_coming_back(h):
    h.a.arm("away", "eva")
    h.set("door", contact=False)
    h.set("hall", occupancy=True)
    assert h.go(10) == ("away", False, False)       # the time to leave
    h.set("door", contact=True)
    assert h.go(51) == ("away", False, False)       # the motion is from before
    h.set("hall", occupancy=False)
    h.go(100)
    h.set("door", contact=False)
    assert h.go(1) == ("away", True, False) and h.said == []
    with pytest.raises(AlarmError, match="Špatný"):
        run(h.a.disarm("eva", "0000"))
    run(h.a.disarm("eva", "987654"))                # a code of somebody else of the house
    assert h.a.st["by"] == "tom" and h.go(100) == ("off", False, False) and h.sirens == []
    assert [x["what"] for x in h.a.view("eva")["log"]] == ["off", "wrong", "entry", "away"]


def test_nobody_gives_a_code(h):
    h.away()
    h.set("door", contact=False)
    h.go(1)
    assert h.go(31) == ("away", False, True) and h.said == [("Poplach", "door", True)]
    assert h.sirens == [(True, 4)] and h.lit == ["l"]
    h.go(60)
    assert len(h.sirens) == 1
    h.go(121)
    assert h.sirens[-1] == (False, None) and h.a.st["alarm"]  # quiet, but it is known what happened
    h.set("window", contact=False)
    h.go(1)
    assert h.sirens[-1] == (True, 4) and h.a.st["alarm"]["sensor"] == "door"
    run(h.a.disarm("eva", "1234"))
    assert h.sirens[-1] == (False, None) and not h.a.view("eva")["alarm"]


def test_at_home_only_some_watch_and_a_loose_contact(h):
    h.a.arm("home", "eva")
    h.set("hall", occupancy=True)
    assert h.go(1) == ("home", False, False)
    for _ in range(5):                              # opens and closes all night
        h.set("window", contact=False)
        h.go(1)
        h.set("window", contact=True)
        h.go(200)
    assert len([x for x in h.said if x[0] == "Poplach"]) == alarm_mod.MAX_TIMES
    with pytest.raises(AlarmError):
        h.a.arm("away", "eva")


def test_what_is_open_or_silent(h):
    h.set("window", contact=False)
    h.set("hall", age=alarm_mod.OLD, occupancy=False)
    with pytest.raises(AlarmError) as e:
        h.a.arm("away", "eva")
    assert e.value.problems == [{"name": "window", "why": "open"}, {"name": "hall", "why": "silent"}] and h.a.st["mode"] == "off"
    h.a.arm("away", "eva", True)
    assert h.go(61) == ("away", False, False) and h.a.st["out"] == ["window", "hall"]
    h.set("window", contact=True)
    h.go(1)
    assert h.a.st["out"] == ["hall"]                # closed, so it is watched
    h.set("window", contact=False)
    assert h.go(1) == ("away", False, True)


def test_the_door_stays_open(h):
    h.a.arm("away", "eva")
    h.set("door", contact=False)
    assert h.go(61) == ("away", False, False) and h.a.st["out"] == ["door"] and h.said[0][1] == "door"


def test_everybody_left(h):
    h.go()
    h.home = None
    h.go(1)
    h.set("window", contact=False)
    h.home = False
    assert h.go(1) == ("away", False, False) and h.said == [("Alarm hlídá bez některých čidel", "window", False)]
    h.home = True                                   # a phone came back: it does not turn off
    assert h.go(1)[0] == "away"
    run(h.a.disarm("eva", "1234"))
    h.home = False
    h.go(1)
    run(h.a.disarm("eva", "1234"))
    assert h.go(50)[0] == "off"                     # turned off while nobody is at home: it does not fight


def test_codes(h):
    h.away()
    for what in (lambda: h.a.set_code("eva", "5555"), lambda: h.a.setup(None), lambda: h.a.arm("home", "eva")):
        with pytest.raises(AlarmError, match="vypni"):
            what()
    for _ in range(alarm_mod.FAILS):
        with pytest.raises(AlarmError, match="Špatný"):
            run(h.a.disarm("eva", "1"))
    with pytest.raises(AlarmError, match="Moc"):
        run(h.a.disarm("eva", "1234"))
    assert h.said == [("Alarm", "Pětkrát po sobě špatný kód", True)]
    run(h.a.disarm("tom", "987654"))                # others are not locked out
    for bad in ("123", "123456789", "12a4", 1234, None, "١٢٣٤"):
        with pytest.raises(AlarmError):
            h.a.set_code("eva", bad)
    h.a.forget("tom")
    h.away()
    h.a.forget("eva")
    assert "eva" in h.a.codes                       # the last one that can turn it off
    h.a.forgotten()
    assert h.a.st["mode"] == "off" and not h.a.codes
    with pytest.raises(AlarmError, match="kód"):
        h.a.arm("away", "eva")


def test_a_restart_and_a_siren_that_does_not_answer(h):
    h.away()
    h.broken = True
    h.set("window", contact=False)
    h.go(1)
    assert h.a.st["alarm"] and h.sirens == []
    h.broken = False
    h.go(11)
    assert h.sirens == [(True, 4)]
    h.a = h.make()                                  # the backend started again in the middle of it
    h.go(1)
    assert h.a.st["alarm"] and h.sirens[-1] == (True, 4)
    h.a = h.make()
    h.go(400)
    assert h.sirens[-1] == (False, None) and h.a.st["sounding"] == []
    run(h.a.disarm("eva", "1234"))
    h.set("window", contact=True)
    h.away()
    h.a = h.make()
    h.set("window", contact=False)                  # opened while the backend was off
    assert h.go(1) == ("away", False, True)


def test_scenes_only_turn_it_on():
    find = lambda k, i: {"name": "Alarm"} if (k, i) == ("alarm", "all") else None  # noqa: E731
    assert scenes.steps([{"k": "alarm:all", "set": {"mode": "home"}}], find)[0]["set"] == {"mode": "home"}
    for bad in ({"mode": "off"}, {}):
        with pytest.raises(ValueError):
            scenes.steps([{"k": "alarm:all", "set": bad}], find)


def test_settings(monkeypatch):
    from fastapi.testclient import TestClient
    s, now = main.store.data, time.time()
    dev = lambda i, kind, **x: {"id": i, "plugin": "p", "kind": kind, "name": i, "config": {}, "info": {}, **x}  # noqa: E731
    for k, v in {"devices": [dev("s", "plug"), dev("lp", "plug", light=True), dev("l", "light")], "rooms": [], "alarm_codes": {}, "alarm_log": [],
                 "alarm_state": {"mode": "off"}}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    x = main.registry.sensor("W")
    x.data, x.last_seen, x.measures = {"contact": True}, now, ["contact"]
    user = {"now": "me"}

    async def me(request: main.Request):
        request.state.user, request.state.role = user["now"], "admin"
    main.app.dependency_overrides |= {main.admin: me, main.auth: me}
    monkeypatch.setattr(main.authm, "check_password", lambda u, p: u if p == "secret" else None)
    try:
        c = TestClient(main.app)
        assert c.post("/api/alarm/arm", json={"mode": "away"}).status_code == 400
        good = {"sensors": {"W": {"home": True}}, "sirens": ["s"], "lights": ["l", "lp"]}
        for bad in ({"exit": -1}, {"sensors": {"?": {}}}, {"sirens": ["lp"]}, {"sirens": ["l"]}, {"lights": ["s"]}, {"siren": 5}):
            assert c.put("/api/alarm", json={**good, **bad}).status_code == 400, bad
        assert c.put("/api/alarm", json=good).json() == {"ok": True}
        assert main.sink.used("s") and c.delete("/api/devices/s").status_code == 409
        assert c.put("/api/alarm/code", json={"code": "1234", "password": "x"}).status_code == 400
        assert c.put("/api/alarm/code", json={"code": "1234", "password": "secret"}).json()["alarm"]["code"] is True
        x.data["contact"] = False
        assert c.post("/api/alarm/arm", json={"mode": "home"}).json() == {"problems": [{"name": "W", "why": "open"}]}
        assert c.post("/api/alarm/arm", json={"mode": "home", "force": True}).json()["alarm"]["mode"] == "home"
        assert c.put("/api/alarm", json=good).status_code == 400
        fact = next(f for f in main.notify_mod.facts(main.notify_state()) if f["id"] == "alarm:all")
        assert fact["props"] == {"guard": True, "intruder": False}
        assert c.post("/api/alarm/disarm", json={"code": "1"}).status_code == 400
        assert c.post("/api/alarm/disarm", json={"code": "1234"}).json()["alarm"]["by"] == "me"
        assert c.delete("/api/alarm").json() == {"ok": True} and main.alarm.view("me") is None
    finally:
        main.app.dependency_overrides.clear()
        main.registry.sensors.pop("W", None)
        s.pop("alarm", None)
