"""Scenes: what may be in them, one tap, a button of a remote and their own times."""
import asyncio
from datetime import datetime, timezone

import pytest

from app import scenes as mod
from app.light_plan import LightPlan
from app.main import app

LIGHT = {"name": "Lamp", "can": {"brightness": True, "temp": False}, "temp_min": 2200, "temp_max": 6500}
HAVE = {"light:l": LIGHT, "tv:t": {"name": "TV"}, "room:r": {"name": "Living", "ac": "a", "heater": None},
        "thing:b": {"name": "Blind", "kind": "blind", "device": "x", "can": ["open", "close", "position"]},
        "thing:s": {"name": "Sauna", "kind": "sauna", "device": "y", "can": ["on"]},
        "thing:w": {"name": "Waiting", "kind": "shade", "device": None, "can": []}}


def find(kind, i):
    return HAVE.get(f"{kind}:{i}")


def step(k, **s):
    return {"k": k, "set": s}


def test_what_may_be_in_a_scene():
    ok = mod.steps([step("light:l", on=True, brightness=20, temp=3000), step("light:l", on=False, brightness=20), step("tv:t", on=True, x=1),
                    step("room:r", mode="heat", target=22), step("thing:b", do=[["position", 30]]), step("thing:w", do=[["close", 5]])], find)
    assert [x["set"] for x in ok] == [{"on": False}, {"on": True}, {"mode": "heat", "target": 22.0}, {"do": [["position", 30]]}, {"do": [["close", None]]}]
    assert mod.steps([step("light:l", on=True, brightness=20, temp=3000)], find)[0]["set"] == {"on": True, "brightness": 20}  # it has no white
    for bad in ([], None, [step("light:x", on=True)], [step("gate:g", do=[["open", None]])], [step("thing:s", do=[["on", None]])],
                [step("room:r", mode="heater")], [step("room:r", target=50)], [step("room:r")], [step("light:l", on=True, brightness=0)],
                [step("thing:b", do=[["tilt", 5]])], [step("thing:b", do=[["position", 101]])], [step("tv:t", on="yes")], ["x"]):
        with pytest.raises(ValueError):
            mod.steps(bad, find)


def test_plans_are_checked():
    good = {"at": {"at": "time", "time": "22:30"}, "days": [6, 0, 0], "when": "home"}
    assert mod.schedule([good], False)[0]["days"] == [0, 6]
    for bad in ({**good, "days": []}, {**good, "when": "x"}, {**good, "at": {"at": "time", "time": "25:00"}}, {**good, "at": {"at": "sunset", "offset": 0}}):
        with pytest.raises(ValueError):
            mod.schedule([bad], False)


class Store:
    def __init__(self):
        self.data, self.rooms = {}, [{"id": "r"}]

    def save(self):
        pass


@pytest.fixture
def house():
    class Box:
        last_runs = []
        clock = datetime(2027, 1, 1, 22, 0, tzinfo=timezone.utc)
        out, sent, broken = False, [], set()

        def now(self):
            return self.clock

        def all_out(self, ts):
            return self.out
    b = Box()
    b.last_runs, b.sent = [], []

    def told(kind):
        async def do(i, want):
            if f"{kind}:{i}" in b.broken:
                raise RuntimeError("no answer")
            b.sent.append((f"{kind}:{i}", want))
        return do
    store = Store()
    plan = LightPlan(store, None, None, b, b, None, lambda: None)
    b.s = mod.Scenes(store, b, b, plan, find, {k: told(k) for k in ("light", "tv", "thing", "room")})
    b.scene = {"id": "1", "name": "Night", "at": "room:r", "schedule": [], "button": {"remote": "d", "button": "off"},
               "steps": [step("light:l", on=False), step("tv:t", on=False), step("thing:w", do=[["close", None]]), step("light:gone", on=True)]}
    b.s.all.append(b.scene)
    return b


def test_run_button_and_view(house):
    async def go():
        house.broken = {"tv:t"}
        failed = await house.s.run(house.scene, "tap")
        assert failed == [{"k": "tv:t", "name": "TV", "error": "no answer"}] and house.sent == [("light:l", {"on": False})]  # the rest is done, the missing is skipped
        assert not house.s.press("d", "on") and house.s.press("d", "off")
        await asyncio.gather(*house.s.jobs)
        assert len(house.sent) == 2
    asyncio.run(go())
    assert house.s.views()[0]["at"] == "room:r"
    assert [x["k"] for x in house.s.views()[0]["steps"]] == ["light:l", "tv:t", "thing:w"]
    other = {"id": "2", "name": "B", "steps": [], "at": "room:no", "button": {"remote": "d", "button": "off"}}
    house.s.button_taken("2", other["button"])
    assert house.scene["button"] is None


def test_plan_runs_once(house):
    plan = mod.schedule([{"at": {"at": "time", "time": "22:30"}, "days": list(range(7)), "when": "home"}], False)
    house.s.planned(house.scene, plan)

    def at(h, m, day=1):
        house.clock = datetime(2027, 1, day, h, m, tzinfo=timezone.utc)
        asyncio.run(house.s.tick())
        return len(house.sent)
    assert at(22, 29) == 0 and at(22, 30) == 2 and at(22, 31) == 2 and at(23, 0) == 2
    house.out = True
    assert at(22, 30, 2) == 2 and "nikdo není doma" in house.last_runs[0]["result"]
    house.out = False
    assert at(22, 35, 2) == 2  # decided at its time
    assert at(22, 45, 3) == 2  # too late after the backend was off
    assert at(22, 33, 4) == 4
    house.clock = datetime(2027, 1, 5, 22, 32, tzinfo=timezone.utc)
    house.s.planned(house.scene, mod.schedule([{**plan[0], "at": {"at": "time", "time": "22:31"}}], False))
    assert at(22, 33, 5) == 4  # saved after its time


def test_api_is_there():
    paths = {(m, r.path) for r in app.routes for m in getattr(r, "methods", ())}
    assert {("POST", "/api/scenes"), ("PUT", "/api/scenes/{sid}"), ("DELETE", "/api/scenes/{sid}"), ("POST", "/api/scenes/{sid}/run"),
            ("PUT", "/api/scenes/{sid}/schedule")} <= paths
