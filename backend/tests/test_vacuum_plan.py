"""Planned cleaning and the second radius around the house."""
import asyncio
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.automation import Scheduler
from app.presence import Presence
from app.store import Store
from app.vacuum_plan import VacuumPlan, clear_done

TZ = ZoneInfo("Europe/Prague")


class Cfg:
    timezone = "Europe/Prague"


class Sink:
    def __init__(self):
        self.v = {"online": True, "state": "docked", "error": None, "battery": 90}

    def vacuum_view(self, d):
        return self.v


class Fake:
    def __init__(self, d):
        self.devices, self.sent = [d], []

    async def set_vacuum(self, d, cmd):
        self.sent.append(cmd)


def entry(**kw):
    return {"id": "e1", "enabled": True, "days": list(range(7)), "time": "09:00", "when": "always", "end": None, "suction": None, "mop": None, **kw}


@pytest.fixture
def home(tmp_path):
    store = Store(tmp_path / "c.json")
    d = {"id": "v", "kind": "vacuum", "name": "Robot", "schedule": []}
    pres, sch, sink, pl = Presence(store), Scheduler(Cfg(), store, None), Sink(), Fake(d)
    pres.away_delay = 180
    plan = VacuumPlan(store, sink, pl, pres, sch)

    def at(hhmm, day=28):
        asyncio.run(plan.tick(datetime(2026, 12, day, int(hhmm[:2]), int(hhmm[3:]), tzinfo=TZ)))
    return d, pres, sch, sink, pl, at


def test_always(home):
    d, pres, sch, sink, pl, at = home
    d["schedule"] = [entry(suction="104", mop="202")]
    at("08:59")
    assert pl.sent == []
    at("09:00")
    at("09:01")
    assert pl.sent == [{"suction": "104", "mop": "202", "action": "start"}]  # once
    assert sch.last_runs[0]["result"] == "ok"
    sink.v["online"] = False
    at("09:00", 29)
    sink.v["online"] = True
    at("09:10", 29)  # it was not available, starts late
    assert len(pl.sent) == 2
    at("09:31", 30)  # too late (the backend was off)
    assert len(pl.sent) == 2
    sink.v["error"] = "Vysavač uvízl"
    at("09:05", 31)
    at("09:30", 31)
    assert len(pl.sent) == 2 and "uvízl" in sch.last_runs[0]["result"]
    sink.v["error"] = None
    d["schedule"][0]["enabled"] = False
    at("09:00", 27)
    assert len(pl.sent) == 2


def test_away(home, monkeypatch):
    d, pres, sch, sink, pl, at = home
    d["schedule"] = [entry(when="away", end="15:00")]
    clock = [datetime(2026, 12, 28, 8, 0, tzinfo=TZ).timestamp()]
    monkeypatch.setattr(time, "time", lambda: clock[0])

    def go(hhmm, **phones):
        clock[0] = datetime(2026, 12, 28, int(hhmm[:2]), int(hhmm[3:]), tzinfo=TZ).timestamp()
        for did, is_home in phones.items():
            pres.report(ids[did], is_home)
        at(hhmm)
    at("09:00")
    assert pl.sent == []  # no phone: nobody knows
    ids = {n: pres.register(n)[0] for n in ("a", "b")}
    go("09:10", a=False)
    go("09:20")
    assert pl.sent == []  # b has not reported yet
    go("09:30", b=True)
    go("10:00", b=False)
    assert pl.sent == []  # just left
    go("10:01", b=True)
    go("10:05", b=False)
    go("10:07")
    assert pl.sent == []
    go("10:08")
    assert pl.sent == [{"action": "start"}] and not pres.data["enabled"]  # does not depend on the heating setting
    go("11:00", a=True)
    go("12:00", a=False)
    go("12:10")
    assert len(pl.sent) == 1  # once a day
    d["plan_done"] = {}
    go("15:00")
    assert len(pl.sent) == 1  # after the window


def test_far(home):
    d, pres, *_ = home
    did, _ = pres.register("a")
    pres.report(did, False)
    now = time.time()
    assert pres.everybody_far(now)
    pres.set_far_radius(2000)
    assert not pres.everybody_far(now) and pres.far_unknown() == 1  # an older app does not say it
    pres.set_far(did, {"r": 500, "out": True})
    pres.set_far(did, "nonsense")
    assert not pres.everybody_far(now)
    pres.set_far(did, {"r": 2000, "out": False})
    assert not pres.everybody_far(now) and pres.far_unknown() == 0
    pres.set_far(did, {"r": 2000, "out": True})
    assert pres.everybody_far(now)
    pres.report(did, True)  # inside a bigger circle for the heating: only the own one counts
    assert pres.everybody_far(now)
    pres.report(did, None, True)  # on the home network
    assert not pres.everybody_far(now) and not pres.everybody_far(now + 3600)
    for bad in (10, "2000", True):
        with pytest.raises(ValueError):
            pres.set_far_radius(bad)


def test_edit(home):
    d, pres, sch, sink, pl, at = home
    now = datetime(2026, 12, 28, 9, 10, tzinfo=TZ)
    d["schedule"] = [entry(), entry(id="e2", time="10:00"), entry(id="e3", when="away", end="24:00")]
    clear_done(d, [], now)
    at("09:10")
    assert pl.sent == []  # saving a plan with a passed time does not start it
    old = [dict(e) for e in d["schedule"]]
    d["schedule"][0]["mop"] = "201"
    clear_done(d, old, now)
    assert d["plan_done"] == {"e1": "2026-12-28"}
