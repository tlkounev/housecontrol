"""The unit's own infrared remote: recognizing it and what the rooms do then."""
import asyncio
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.automation import Scheduler
from app.config import Config
from app.control import RoomControl
from app.registry import Registry
from app.remote import RemoteWatch
from app.store import Store

DAY = [{"id": i, "enabled": True, "days": list(range(7)), "time": a, "end": b, "action": {"power": True, "mode": "heat", "target": t}}
       for i, a, b, t in (("d", "00:00", "22:00", 21), ("n", "22:00", "24:00", 18))]


def at(h, m=0):
    return datetime(2026, 12, 21, h, m, tzinfo=ZoneInfo("Europe/Prague"))


class Away:
    away = True

    def away_temp(self):
        return 17.0


@pytest.fixture
def home(tmp_path, monkeypatch):
    class H:
        pass
    h = H()
    h.now = [at(18).timestamp()]
    monkeypatch.setattr(time, "time", lambda: h.now[0])
    h.reg, h.store, h.sent = Registry(), Store(tmp_path / "c.json"), []

    class Mqtt:
        async def send(self, ac_id, cmd):
            h.sent.append(cmd)
            h.ctl.remote.sent(ac_id, cmd)
    h.ctl = RoomControl(Config(), h.reg, h.store, Mqtt())
    h.ctl._later = lambda delay, coro: coro.close()
    h.sch = Scheduler(Config(), h.store, None, apply=h.ctl.apply, reg=h.reg)
    h.sch.now = lambda: datetime.fromtimestamp(h.now[0], ZoneInfo("Europe/Prague"))
    h.ctl.scheduler = h.sch
    ac = h.reg.ac("klima")
    ac.online = True

    def state(wait=300, **kw):
        h.now[0] += wait
        ac.state = {"power": True, "mode": "heat", "target": 27.0, "fan": "auto", "swing": "off", "preset": "none", "link": True, **ac.state, **kw}
        ac.last_seen = h.now[0]
        s = h.reg.sensor("t")
        s.data, s.last_seen = {"temperature": 20.0}, h.now[0]
        asyncio.run(h.ctl.on_ac("klima"))
    h.state = state

    def room(**kw):
        r = h.store.upsert_room({"name": "Obývák", "ac": "klima", "sensor": "t", "regulation": "offset", "target": 21.0, **kw})
        state(0)
        return r
    h.room = room
    return h


def test_guest_temperature_holds_until_next_segment(home):
    r = home.room(schedule=DAY)
    asyncio.run(home.sch.tick(at(18)))
    home.state(5, target=27.0)
    assert "remote" not in r
    home.state(target=23.0)
    assert r["target"] == 23.0 and r["remote"]
    n = len(home.sent)
    asyncio.run(home.ctl.tick_room(r))
    assert len(home.sent) == n                      # still pressing buttons
    home.now[0] += 15
    asyncio.run(home.ctl.tick_room(r))
    assert home.sent[-1] == {"target": 30.0}        # 23 + 5 + 3 missing, unit maximum: regulates to the guest's 23
    home.state(3, target=30.0)
    assert r["target"] == 23.0
    asyncio.run(home.sch.tick(at(21, 59)))
    assert r["target"] == 23.0
    asyncio.run(home.sch.tick(at(22)))
    assert r["target"] == 18.0 and "remote" not in r


def test_guest_beats_away_temperature(home):
    home.ctl.presence = Away()
    r = home.room(schedule=DAY)
    asyncio.run(home.sch.tick(at(18)))
    assert home.ctl.effective_target(r, True) == 17.0
    home.state(target=23.0)
    assert home.ctl.effective_target(r, True) == 23.0
    asyncio.run(home.sch.tick(at(22)))
    assert home.ctl.effective_target(r, True) == 17.0


def test_room_without_plan_switches_off(home):
    r = home.room(schedule=[])
    home.state(power=False, mode="off")
    assert "hold" not in r and "remote" not in r    # switched off by the remote: nothing to end
    home.state(power=True, mode="heat", target=24.0)
    assert r["hold"]["until"] == home.now[0] + 4 * 3600 and r["target"] == 24.0
    home.now[0] += 3600
    asyncio.run(home.sch.tick())
    assert r["remote"]
    home.now[0] += 3 * 3600
    asyncio.run(home.sch.tick())
    assert home.sent[-1] == {"power": False} and "remote" not in r and "hold" not in r


def test_hours_are_set_per_unit(home):
    r = home.room(schedule=[])
    home.store.data["ac_settings"] = {"klima": {"remote_hours": 2}}
    home.state(target=24.0)
    assert r["hold"]["until"] == home.now[0] + 2 * 3600
    home.store.data["ac_settings"]["klima"]["remote_hours"] = 0
    home.state(target=25.0)
    assert r["remote"] and "hold" not in r
    home.ctl.app_used(r)                             # taken over in the app
    assert "remote" not in r


def test_permanent_manual_setting_comes_back(home):
    r = home.room(schedule=DAY, hold={"forever": True}, target=20.0)
    home.state(mode="cool", target=24.0, fan="high")
    home.state(target=25.0)
    assert r["remote"]["restore"] == {"power": True, "mode": "heat", "fan": "auto", "swing": "off", "target": 20.0}
    asyncio.run(home.sch.tick(at(21)))
    assert r["target"] == 25.0
    asyncio.run(home.sch.tick(at(22)))
    assert r["target"] == 20.0 and home.sent[-1]["mode"] == "heat" and r["hold"] == {"forever": True} and "remote" not in r


def test_own_sensor_room_takes_the_guest_temperature_while_away(home):
    home.ctl.presence = Away()
    r = home.room(schedule=DAY, regulation="ac", target=22.0)
    home.state(target=24.0)
    assert r["target"] == 24.0
    asyncio.run(home.ctl.tick_away(r))
    assert home.sent == []


def watch(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])
    w = RemoteWatch()
    st = {"power": True, "mode": "heat", "target": 27.0, "fan": "auto", "preset": "none", "uptime": 5000, "link": True}
    w.observe("k", st)

    def step(dt, **kw):
        now[0] += dt
        st.update(uptime=st["uptime"] + dt)
        st.update(kw)
        return w.observe("k", dict(st))[0]
    return w, step


def test_own_commands_are_not_the_remote(monkeypatch):
    w, step = watch(monkeypatch)
    w.sent("k", {"target": 16.0})
    assert step(3, target=17.0) == {}                       # the unit's lower limit
    w.sent("k", {"power": False})
    assert step(40, power=False, mode="off", fan="low") == {}
    assert step(500, target=22.0) == {}                     # off: nobody cares
    w.sent("k", {"mode": "cool", "target": 24.0})
    assert step(10, power=True, mode="cool", target=24.0, fan="high") == {}
    assert step(60) == {}
    w.sent("k", {"target": 20.0})
    assert step(5, target=25.0) == {"target": 25.0}         # pressed right after our command
    assert step(500, target=20.0) == {}                     # our target arrived late


def test_unit_and_module_changes_are_not_the_remote(monkeypatch):
    w, step = watch(monkeypatch)
    assert step(500, preset="turbo", fan="turbo") == {"preset": "turbo", "fan": "turbo"}
    assert step(1200, preset="none", fan="auto") == {}      # turbo ended by itself
    assert step(10, link=False, power=False) == {}
    assert step(10, link=True, power=True) == {}
    assert step(1, uptime=5, power=False, target=17.0) == {}  # restart: defaults first
    assert step(70, power=True, target=27.0) == {}
    assert step(300, power=False, mode="off") == {"power": False, "mode": "off"}


def test_remote_while_the_room_waits_with_the_ac_off(home):
    """Heated, the backend switched the AC off; then somebody switches it on by the remote."""
    room = home.store.upsert_room({"name": "A", "ac": "klima", "sensor": "t", "regulation": "offset", "target": 19.0, "schedule": DAY,
                                   "hold": {"forever": True}, "warm_off": True})
    home.state()
    home.now[0] += 1
    asyncio.run(home.ctl.tick_room(room))
    assert home.sent == [{"power": False}] and room["idle"]
    home.state(wait=5, power=False)
    assert not room.get("remote") and room["idle"]          # our own switching off is not the remote
    home.state(wait=600, power=True, target=23.0)
    assert "idle" not in room and room["target"] == 23.0
    assert room["remote"]["restore"]["power"] is True and room["remote"]["restore"]["target"] == 19.0
