"""Automations: what may be in them, when they hold, what they do and how they protect devices."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app import rules as mod
from app.light_plan import LightPlan

HAVE = {"light:l": {"name": "Lamp", "can": {"brightness": True, "temp": False}, "temp_min": 2200, "temp_max": 6500},
        "thing:c": {"name": "Charger", "kind": "charger", "device": "x", "can": ["start", "stop"]},
        "thing:s": {"name": "Sauna", "kind": "sauna", "device": "y", "can": ["on", "off"]}, "thing:o": {"name": "Oven", "kind": "oven", "device": "z", "can": []},
        "thing:i": {"name": "Lawn", "kind": "irrigation", "device": "w", "can": ["start", "stop"]},
        "gate:g": {"name": "Gate"}, "lock:k": {"name": "Lock"}, "vacuum:v": {"name": "Robot"}, "scene:n": {"name": "Night"}, "notify:all": {"name": "N"}}
START, STOP = {"k": "thing:c", "set": {"do": [["start", None]]}}, {"k": "thing:c", "set": {"do": [["stop", None]]}}
SUN = {"subject": "thing:sun", "prop": "surplus", "op": "above", "value": 1500, "until": -300}


def find(kind, i):
    return HAVE.get(f"{kind}:{i}")


def make(**x):
    return mod.new_rule(mod.validate({"name": "R", "when": [SUN], "do": [START], "end": [STOP], **x}, find, False))


def test_what_may_be_done():
    ok = mod._steps([{"k": "light:l", "set": {"on": True, "brightness": 40}}, START, {"k": "thing:s", "set": {"do": [["off", None]]}},
                     {"k": "thing:i", "set": {"do": [["start", 15]]}}, {"k": "gate:g", "set": {"action": "close"}}, {"k": "lock:k", "set": {"action": "lock"}},
                     {"k": "vacuum:v", "set": {"action": "dock"}}, {"k": "scene:n", "set": {"x": 1}}, {"k": "notify:all", "set": {"text": " Hi ", "urgent": 1}}], find)
    assert [x["set"] for x in ok[3:]] == [{"do": [["start", 15]]}, {"action": "close"}, {"action": "lock"}, {"action": "dock"}, {}, {"text": "Hi", "urgent": False}]
    for bad in ({"k": "gate:g", "set": {"action": "open"}}, {"k": "lock:k", "set": {"action": "unlock"}}, {"k": "thing:s", "set": {"do": [["on", None]]}},
                {"k": "thing:o", "set": {"do": [["start", 180]]}}, {"k": "thing:i", "set": {"do": [["start", None]]}}, {"k": "notify:all", "set": {"text": " "}},
                {"k": "thing:x", "set": {"do": [["on", None]]}}, {"k": "vacuum:v", "set": {"action": "fly"}}, {"k": "", "set": {}}, "x"):
        with pytest.raises(ValueError):
            mod._steps([bad], find)


def test_what_is_refused():
    night = {"from": {"at": "time", "time": "22:00"}, "to": {"at": "time", "time": "06:00"}}
    assert make(when=[], only=night)["only"]["who"] == "always" and make(when=[], only={"who": "away"})["when"] == []
    for bad in ({"name": ""}, {"when": []}, {"do": [], "end": []}, {"when": [{**SUN, "op": "is"}]}, {"when": [{**SUN, "until": 2000}]}, {"when": [{**SUN, "value": None}]},
                {"when": [{"subject": "gate:g", "prop": "closed", "op": "is", "value": "no"}]}, {"for": -1}, {"lost": 1.5}, {"match": "x"}, {"only": {"days": []}},
                {"only": {**night, "to": None}}, {"only": {"from": {"at": "sunset", "offset": 0}, "to": {"at": "sunrise", "offset": 0}}}):
        with pytest.raises(ValueError):
            make(**bad)


class House:
    def __init__(self, *rules):
        self.data, self.rooms, self.last_runs, self.sent, self.broken, self.home = {"rules": list(rules)}, [], [], [], False, True
        self.clock, self.props = datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc), {"thing:sun": {"surplus": 0}}

        async def thing(i, want):
            if self.broken:
                raise RuntimeError("no answer")
            self.sent.append(want["do"][0][0])
        self.r = mod.Rules(self, self, self, LightPlan(self, None, None, self, self, None, lambda: None),
                           lambda: [{"id": k, "props": v} for k, v in self.props.items()], find, {"thing": thing})

    def save(self):
        pass

    def now(self):
        return self.clock

    def anyone(self, ts):
        return self.home

    def go(self, minutes=0.0, **sun):
        """Time passes in steps of half a minute with the given values."""
        if sun:
            self.props["thing:sun"] = sun
        for _ in range(max(1, int(minutes * 2))):
            asyncio.run(self.r.tick())
            self.clock += timedelta(seconds=30)
        return self.sent


def test_charging_from_the_sun():
    h = House(make(**{"for": 5, "end_for": 5, "min_on": 15}))
    assert h.go(4, surplus=2000) == [] and h.r.views()[0]["waits"]
    assert h.go(1, surplus=100) == [] and h.go(4, surplus=2000) == []  # a cloud: it counts from the beginning
    assert h.go(2) == ["start"] and h.r.views()[0]["active"]
    assert h.go(30, surplus=-200) == ["start"]  # the car has eaten the surplus
    assert h.go(4, surplus=-900) == ["start"] and h.go(2) == ["start", "stop"] and h.last_runs[0]["result"] == "ok"


def test_the_shortest_time_on_and_off():
    h = House(make(min_on=10, min_off=10))
    assert h.go(1, surplus=2000) == ["start"] and h.go(8, surplus=-900) == ["start"] and h.go(2) == ["start", "stop"]
    assert h.go(8, surplus=2000) == ["start", "stop"] and h.go(3) == ["start", "stop", "start"]


def test_a_device_that_stops_reporting():
    h = House(make(lost=30), )
    h.go(1, surplus=2000)
    assert h.go(29, surplus=None) == ["start"] and h.go(2) == ["start", "stop"]
    h = House(make(lost=0))
    h.go(1, surplus=2000)
    assert h.go(300, surplus=None) == ["start"]
    h = House(make())
    assert h.go(5, surplus=None) == []  # unknown from the beginning


def test_a_command_that_failed_is_tried_again_and_a_restart_changes_nothing():
    h = House(make())
    h.broken = True
    assert h.go(3, surplus=2000) == [] and h.r.views()[0]["error"] == "Charger: no answer"
    h.broken = False
    assert h.go(2) == ["start"] and h.r.views()[0]["error"] is None
    again = House()
    again.data = h.data
    assert again.go(5, surplus=2000) == [] and again.go(1, surplus=-900) == ["stop"]


def test_who_is_home_days_and_hours():
    night = {"who": "away", "days": [0], "from": {"at": "time", "time": "22:00"}, "to": {"at": "time", "time": "02:00"}}
    h = House(make(when=[], only=night))
    assert h.go(600 - 1) == [] and h.go(5) == []  # Monday after 22:00, but somebody is home
    h.home = False
    assert h.go(1) == ["start"] and h.go(200) == ["start"] and h.go(60) == ["start", "stop"]  # until 2:00 on Tuesday
    assert h.go(24 * 60) == ["start", "stop"]


def test_any_and_all():
    a, b = ({"subject": f"gate:{i}", "prop": "closed", "op": "is", "value": False} for i in "ab")
    for match, states in (("any", [(None, None, False), (True, False, True), (None, False, True), (True, True, False)]),
                          ("all", [(False, False, True), (None, False, False), (True, None, False)])):
        for x, y, runs in states:
            h = House(make(match=match, when=[a, b]))
            h.props = {"gate:a": {"closed": x}, "gate:b": {"closed": y}}
            assert (h.go(1) == ["start"]) is runs, (match, x, y)


def test_two_rules_that_fight_are_stopped():
    h = House(make(when=[{**SUN, "until": None}]))
    for _ in range(40):
        h.go(0.5, surplus=2000)
        h.go(0.5, surplus=0)
    assert h.data["rules"][0]["enabled"] is False and "často" in h.r.views()[0]["error"] and h.sent[-1] == "stop" and len(h.sent) <= 62
