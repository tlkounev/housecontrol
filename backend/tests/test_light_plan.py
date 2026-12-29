"""Lights in plans: sun, segments over midnight, presence, manual changes, lights that do not answer."""
import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.automation import Scheduler
from app.light_plan import LightPlan, next_day, sun_event, validate
from app.plugin_devices import PluginError
from app.presence import Presence
from app.store import Store

TZ = ZoneInfo("Europe/Prague")
PRAGUE = {"lat": 50.08, "lon": 14.43}
TILE = {"temp_min": 2200, "temp_max": 6500}


def at(t):
    return {"at": "time", "time": t}


def sun(kind, offset=0):
    return {"at": kind, "offset": offset}


def seg(a, b, **kw):
    return {"id": "s1", "days": list(range(7)), "from": a, "to": b, **kw}


class Cfg:
    timezone = "Europe/Prague"


class World:
    """One tile with a bulb and a wall switch."""
    def __init__(self, tmp_path):
        self.store = Store(tmp_path / "c.json")
        self.tile = {"id": "lt", "name": "Venku", "lights": ["a", "b"]}
        self.store.data["light_tiles"] = [self.tile]
        self.sent, self.down, self.forgot = [], set(), []
        self.presence = Presence(self.store)
        self.presence.away_delay = 180
        self.again()

    def again(self):
        self.plan = LightPlan(self.store, self, self, self.presence, Scheduler(Cfg(), self.store, None), self, lambda: PRAGUE)

    def light_tile(self, t):
        return {"lights": [{"id": i, "can": {"brightness": i == "a", "temp": i == "a"}, "temp_min": 2200, "temp_max": 5000} for i in t["lights"]]}

    def device(self, did):
        return {"id": did, "name": did}

    async def set_light(self, d, cmd):
        if d["id"] in self.down:
            raise PluginError("neodpovídá")
        self.sent.append((d["id"], cmd))

    def manual(self, ids):
        self.forgot.append(ids)

    def set(self, *entries):
        self.tile["schedule"] = validate(list(entries), TILE, True)

    def go(self, when, day=28, month=12):
        self.sent.clear()
        asyncio.run(self.plan.tick(datetime(2026, month, day, int(when[:2]), int(when[3:]), tzinfo=TZ)))
        return sorted((i, c["on"]) for i, c in self.sent)


ON, OFF = [("a", True), ("b", True)], [("a", False), ("b", False)]


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_sun_event():
    for day, rise, sets in ((date(2026, 12, 28), "08:00", "16:06"), (date(2026, 6, 21), "04:53", "21:15")):
        for kind, want in ((True, rise), (False, sets)):
            got = sun_event(day, TZ, 50.08, 14.43, kind)
            expected = datetime.combine(day, datetime.strptime(want, "%H:%M").time(), TZ)
            assert abs(got - expected) < timedelta(minutes=4), (day, got)
    assert sun_event(date(2026, 12, 21), TZ, 78, 15, True) is None


def test_next_day():
    for a, b, want in ((at("18:00"), at("22:00"), False), (at("22:00"), at("06:00"), True), (at("06:00"), at("00:00"), True),
                       (sun("sunset"), at("23:00"), False), (sun("sunset"), at("01:00"), True), (sun("sunset"), sun("sunrise"), True),
                       (at("06:00"), sun("sunrise"), False), (at("22:00"), sun("sunrise"), True), (at("15:00"), sun("sunset"), False),
                       (sun("sunrise"), sun("sunset"), False), (sun("sunset", -30), sun("sunset", 30), False)):
        assert next_day(a, b) is want, (a, b)


def test_day_and_values(w):
    w.set(seg(sun("sunset", 15), at("22:00"), brightness=40, temp=6000))
    assert w.go("16:00") == []
    assert w.go("16:25") == ON
    assert dict(w.sent) == {"a": {"on": True, "brightness": 40, "temp": 5000}, "b": {"on": True}}  # each what it can
    assert w.forgot == [["a", "b"]]
    assert w.go("18:00") == []  # a manual change meanwhile holds
    w.again()  # restart
    assert w.go("19:00") == []
    w.tile["schedule"][0]["brightness"] = 80  # an edit of the running segment is used at once
    assert w.go("19:01") == ON
    assert w.go("22:00") == OFF
    assert w.go("22:01") == []
    # the end before the sunset: the segment is left out, it does not last until the next day
    w.set(seg(sun("sunset", 15), at("21:00")))
    assert w.go("21:45", 21, 6) == [] and w.go("12:00", 22, 6) == []


def test_midnight_and_overlap(w):
    w.set(seg(sun("sunset"), sun("sunrise"), days=[0]), seg(at("22:00"), at("23:00"), id="s2", days=[0], brightness=5))
    assert w.go("17:00") == ON  # Monday
    assert w.go("22:00") == ON and dict(w.sent)["a"]["brightness"] == 5
    assert w.go("23:00") == ON  # back to the longer one
    assert w.go("03:00", 29) == []
    assert w.go("08:30", 29) == OFF
    assert w.go("17:00", 29) == []


def test_presence(w):
    did, _ = w.presence.register("phone")
    d = w.presence.data["devices"][did]

    def phone(home, when):
        ts = datetime(2026, 12, 28, int(when[:2]), int(when[3:]), tzinfo=TZ).timestamp()
        d.update(home=home, ts=ts, since=ts, lan_ts=None)
    w.set(seg(at("16:00"), at("22:00"), when="home"))
    phone(True, "15:00")
    assert w.go("16:00") == ON
    phone(False, "17:00")
    assert w.go("17:01") == []
    assert w.go("17:03") == OFF
    phone(True, "18:00")
    assert w.go("18:00") == ON
    assert w.go("22:00") == OFF
    w.set(seg(at("16:00"), at("22:00"), id="s3", when="away"))
    assert w.go("18:01") == []
    phone(False, "18:10")
    assert w.go("18:20") == ON
    phone(True, "19:00")
    assert w.go("19:01") == []  # stays on until the end
    assert w.go("22:00") == OFF


def test_unavailable(w):
    w.set(seg(at("16:00"), at("22:00")))
    w.down = {"b"}
    assert w.go("16:00") == [("a", True)]
    w.down = set()
    assert w.go("16:02") == [("b", True)]
    w.down = {"b"}
    assert w.go("22:00") == [("a", False)]
    w.down = set()
    assert w.go("22:45") == [] and not w.plan.todo  # powered again much later: on by hand
    w.down = {"b"}
    w.go("16:00", 29)
    w.plan.manual(["b"])
    w.down = set()
    assert w.go("16:05", 29) == []


def test_validate():
    ok = validate([seg(at("16:00"), sun("sunrise", -30))], TILE, True)
    assert ok[0]["when"] == "always" and ok[0]["brightness"] is None and ok[0]["enabled"]
    assert validate([seg(at("16:00"), at("17:00"))], TILE, False)
    for bad, located in ((seg(at("16:00"), at("16:00")), True), (seg(at("25:00"), at("16:00")), True), (seg(at("16:00"), at("17:00"), days=[]), True),
                         (seg(sun("sunset", 30), sun("sunset")), True), (seg(at("16:00"), at("17:00"), brightness=0), True),
                         (seg(at("16:00"), at("17:00"), temp=9000), True), (seg(at("16:00"), at("17:00"), when="x"), True),
                         (seg(sun("sunset", 999), at("17:00")), True), (seg(sun("sunset"), at("17:00")), False),
                         (seg(sun("sunset"), sun("sunset", 30)), False), ("x", True)):
        with pytest.raises(ValueError):
            validate([bad], TILE, located)


def hold(w, minutes, when, day=28):
    w.tile["hold"] = {"until": datetime(2026, 12, day, int(when[:2]), int(when[3:]), tzinfo=TZ).timestamp() + minutes * 60,
                      "minutes": minutes, "set": 0}


def test_hold(w):
    w.set(seg(at("17:00"), at("22:00")))
    assert w.go("17:00") == ON
    hold(w, 60, "18:00")
    assert w.go("18:30") == []
    assert w.go("19:00") == ON and "hold" not in w.tile  # back to the plan
    hold(w, 180, "20:00")
    assert w.go("22:00") == []  # the end of the segment is skipped
    assert w.go("23:00") == OFF
    w.tile["hold"] = {"forever": True}
    assert w.go("18:00", 29) == []
    w.again()
    asyncio.run(w.plan.resume(w.tile))
    assert "hold" not in w.tile


def test_hold_without_plan(w):
    hold(w, 30, "18:00")
    assert w.go("18:29") == []
    assert w.go("18:30") == OFF and "hold" not in w.tile
    assert w.go("18:31") == []
    w.plan.hold(w.tile, None, forever=True)
    assert "hold" not in w.tile  # nothing to stop
    view = w.light_tile
    w.light_tile = lambda t: {**view(t), "online": True, "on": False}
    hold(w, 30, "19:00")
    assert w.go("19:10") == [] and "hold" not in w.tile  # turned off by hand meanwhile


def test_edges(w):
    w.set(seg(at("22:00"), at("06:00"), days=[0]))  # 28 December 2026 is a Monday
    now = datetime(2026, 12, 28, 23, 0, tzinfo=TZ)
    assert [datetime.fromtimestamp(x, TZ).strftime("%d %H:%M") for x in w.plan.edges(w.tile, now)] == ["29 06:00"]
    assert [datetime.fromtimestamp(x, TZ).strftime("%d %H:%M") for x in w.plan.edges(w.tile, now + timedelta(days=1))] == ["04 22:00"]
    assert w.plan.edges({"schedule": []}, now) == []
