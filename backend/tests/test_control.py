import asyncio
import time

import pytest

from app.config import Config
from app.control import RoomControl, regulation_of
from app.registry import Registry
from app.store import Store


class FakeMqtt:
    def __init__(self):
        self.sent = []

    async def send(self, ac_id, cmd):
        self.sent.append((f"{ac_id}/set", cmd))


class FakePlugs:
    def __init__(self):
        self.calls = []

    async def set(self, host, on, auto_off=None):
        self.calls.append((host, on))
        self.auto_off = auto_off
        return {"auto_off": True, "remain": auto_off * 60 if on and auto_off else None}


def setup(tmp_path, room_extra=None):
    reg, store, mqtt, plugs = Registry(), Store(tmp_path / "c.json"), FakeMqtt(), FakePlugs()
    room = store.upsert_room({"name": "Obývák", "ac": "klima", "sensor": "t", "regulation": "offset", "target": 21.5,
                              "warm_off": False, **(room_extra or {})})
    ctl = RoomControl(Config(), reg, store, mqtt, plugs)
    return ctl, reg, room, mqtt, plugs


def set_state(reg, room_t, unit_t, target, power=True, mode="heat"):
    s = reg.sensor("t")
    s.data, s.last_seen = {"temperature": room_t}, time.time()
    ac = reg.ac("klima")
    ac.state, ac.online, ac.last_seen = {"power": power, "mode": mode, "target": target, "indoor": unit_t}, True, time.time()


def test_thermostat_works_until_room_reaches_target(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path)
    set_state(reg, room_t=20.5, unit_t=24.6, target=21.5)   # cold room, warm unit (screenshot of 18 Dec)
    asyncio.run(ctl.tick_room(room))
    # work: 21.5 + 5 + 1*(21.5-20.5) = 27.5
    assert mqtt.sent == [("klima/set", {"target": 27.5})]
    asyncio.run(ctl.tick_room(room))                         # nothing new within the resend interval
    assert len(mqtt.sent) == 1


def test_thermostat_rests_when_room_is_warm(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 21.0})
    set_state(reg, room_t=22.2, unit_t=27.0, target=25.5)   # screenshot of 19 Dec: overshoot
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent == [("klima/set", {"target": 18.0})]    # rest: 21 - 3
    assert ctl.status(room)["working"] is False


def test_thermostat_hysteresis_and_dwell(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 21.0})
    set_state(reg, room_t=20.0, unit_t=24.0, target=21.0)
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent[-1][1]["target"] == 27.0                # work: 21 + 5 + 1
    # room reaches 21.3 (>= target + 0.2) but the minimum work time is not over -> keep working
    set_state(reg, room_t=21.3, unit_t=26.0, target=27.0)
    asyncio.run(ctl.tick_room(room))
    assert ctl.phase[room["id"]]["work"] is True
    ctl.phase[room["id"]]["ts"] -= 600
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent[-1] == ("klima/set", {"target": 18.0}) and ctl.phase[room["id"]]["work"] is False
    # inside the band (20.9): keep resting
    set_state(reg, room_t=20.9, unit_t=22.0, target=18.0)
    ctl.phase[room["id"]]["ts"] -= 600
    asyncio.run(ctl.tick_room(room))
    assert ctl.phase[room["id"]]["work"] is False
    set_state(reg, room_t=20.7, unit_t=22.0, target=18.0)
    asyncio.run(ctl.tick_room(room))
    assert ctl.phase[room["id"]]["work"] is True and mqtt.sent[-1][1]["target"] == 26.5


def test_thermostat_cooling_and_limits(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 24.0})
    set_state(reg, room_t=27.0, unit_t=25.0, target=24.0, mode="cool")
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent[-1][1]["target"] == 16.0                # 24 - 5 - 3 = 16 (limit)
    ctl2, reg2, room2, mqtt2, _ = setup(tmp_path / "b", {"target": 26.0})
    set_state(reg2, room_t=15.0, unit_t=20.0, target=21.5)
    asyncio.run(ctl2.tick_room(room2))
    assert mqtt2.sent[-1][1]["target"] == 30.0


def test_no_regulation_without_fresh_sensor_or_when_off(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path)
    set_state(reg, room_t=20.0, unit_t=24.0, target=21.5, power=False)
    asyncio.run(ctl.tick_room(room))
    set_state(reg, room_t=20.0, unit_t=24.0, target=21.5, mode="fan_only")   # target already = desired
    asyncio.run(ctl.tick_room(room))
    set_state(reg, room_t=20.0, unit_t=24.0, target=21.5)
    reg.sensors["t"].last_seen = time.time() - 7200
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent == []


def test_regulation_defaults():
    assert regulation_of({"sensor": "x"}) == "offset"
    assert regulation_of({"sensor": None}) == "ac"
    assert regulation_of({"sensor": "x", "temp_source": "ac"}) == "ac"
    assert regulation_of({"sensor": "x", "regulation": "ir"}) == "ir"


def test_heater_thermostat(tmp_path):
    ctl, reg, room, _, plugs = setup(tmp_path, {"ac": None, "heater": {"device": "10.0.0.50", "enabled": True}})
    s = reg.sensor("t")
    s.data, s.last_seen = {"temperature": 20.0}, time.time()
    asyncio.run(ctl.tick_heater(room))
    assert plugs.calls == [("10.0.0.50", True)]
    s.data["temperature"] = 21.6          # inside hysteresis -> keep on, no call
    asyncio.run(ctl.tick_heater(room))
    assert plugs.calls == [("10.0.0.50", True)]
    s.data["temperature"] = 21.8          # above target + 0.2, but minimum switching interval not over yet
    asyncio.run(ctl.tick_heater(room))
    assert len(plugs.calls) == 1
    ctl.heater[room["id"]]["ts"] -= 300
    asyncio.run(ctl.tick_heater(room))
    assert plugs.calls[-1] == ("10.0.0.50", False)
    # stale sensor -> off for safety (forced)
    s.last_seen = time.time() - 7200
    asyncio.run(ctl.tick_heater(room, force=True))
    assert plugs.calls[-1] == ("10.0.0.50", False)


def test_away_lowers_heated_rooms(tmp_path):
    from app.presence import Presence
    reg, store, mqtt, plugs = Registry(), Store(tmp_path / "c.json"), FakeMqtt(), FakePlugs()
    pres = Presence(store)
    pres.away_delay = 0
    pres.update_settings({"enabled": True, "away_temp": 17})
    a, _ = pres.register("Ondra")
    b, _ = pres.register("Jana")
    off = store.upsert_room({"name": "Obývák", "ac": "klima", "sensor": "t", "regulation": "offset", "target": 21.5,
                             "warm_off": False})
    heat = store.upsert_room({"name": "Pracovna", "ac": None, "sensor": "t", "regulation": "ac", "target": 21.0,
                              "heater": {"device": "10.0.0.50", "enabled": True}})
    ctl = RoomControl(Config(), reg, store, mqtt, plugs, None, pres)
    set_state(reg, room_t=19.0, unit_t=22.0, target=21.5)
    pres.report(a, False)
    assert not pres.away                      # Jana unknown -> not away
    pres.report(b, False)
    assert pres.away
    assert ctl.effective_target(off, True) == 17.0 and ctl.effective_target(off, False) == 21.5
    asyncio.run(ctl.tick_room(off))
    # away: 19 °C in the room is above 17 -> rest at 17 - 3 = 14 -> limit 16
    assert mqtt.sent[-1] == ("klima/set", {"target": 16.0})
    asyncio.run(ctl.tick_heater(heat))
    assert plugs.calls[-1] == ("10.0.0.50", False)   # 19 °C >= 17 + 0.2 -> heater off
    off["away_temp"] = 19.0                    # the room's own away temperature
    assert ctl.effective_target(off, True) == 19.0 and ctl.effective_target(heat, True) == 17.0
    off["away_temp"] = None
    pres.report(b, True)
    assert not pres.away and ctl.effective_target(off, True) == 21.5
    assert ctl.status(off).get("effective_target") is None


def test_away_switches_ac_regulated_room(tmp_path):
    from app.presence import Presence
    reg, store, mqtt = Registry(), Store(tmp_path / "c.json"), FakeMqtt()
    pres = Presence(store)
    pres.away_delay = 0
    pres.update_settings({"enabled": True, "away_temp": 17})
    a, _ = pres.register("Ondra")
    room = store.upsert_room({"name": "Ložnice", "ac": "klima", "sensor": "t", "regulation": "ac", "target": 22.5})
    ctl = RoomControl(Config(), reg, store, mqtt, None, None, pres)
    set_state(reg, room_t=21.0, unit_t=23.0, target=22.5)
    asyncio.run(ctl.tick_away(room))
    assert mqtt.sent == []
    pres.report(a, False)
    asyncio.run(ctl.tick_away(room))
    assert mqtt.sent[-1] == ("klima/set", {"target": 17.0})
    reg.acs["klima"].state["target"] = 17.0
    asyncio.run(ctl.on_ac("klima"))
    assert room["target"] == 22.5             # the AC's away target must not overwrite the room's own
    pres.report(a, True)
    asyncio.run(ctl.tick_away(room))
    assert mqtt.sent[-1] == ("klima/set", {"target": 22.5})


def test_scheduler_applies_missed_segment(tmp_path):
    """F1: a segment whose start minute was missed (backend down at 06:00) is applied at 12:00, once."""
    import asyncio
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.automation import Scheduler
    from app.store import Store

    class Cfg:
        timezone = "Europe/Prague"
    store = Store(tmp_path / "c.json")
    room = {"id": "r", "name": "R", "ac": "ac1", "schedule": [
        {"id": "s1", "enabled": True, "days": list(range(7)), "time": "06:00", "end": "22:00", "action": {"power": True, "mode": "heat", "target": 21}}]}
    store.data["rooms"] = [room]
    applied = []

    async def apply(r, cmd):
        applied.append(cmd)
    sch = Scheduler(Cfg(), store, None, apply=apply)
    noon = datetime(2026, 12, 21, 12, 0, tzinfo=ZoneInfo("Europe/Prague"))
    asyncio.run(sch.tick(noon))
    asyncio.run(sch.tick(noon))
    assert applied == [{"power": True, "mode": "heat", "target": 21}]
    room["hold"] = {"forever": True}
    room["plan_applied"] = ""
    asyncio.run(sch.tick(noon))
    assert len(applied) == 1  # held: skipped


def test_edited_plan_applies_at_once(tmp_path):
    """A new temperature of the running segment is applied when the plan is saved, not only from the next day."""
    import asyncio
    import copy
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.automation import Scheduler
    from app.store import Store

    class Cfg:
        timezone = "Europe/Prague"
    store = Store(tmp_path / "c.json")
    days = list(range(7))
    room = {"id": "r", "name": "R", "ac": "ac1", "schedule": [
        {"id": "s1", "enabled": True, "days": days, "time": "00:00", "end": "08:00", "action": {"power": True, "mode": "heat", "target": 22}},
        {"id": "s2", "enabled": True, "days": days, "time": "08:00", "end": "24:00", "action": {"power": False}}]}
    store.data["rooms"] = [room]
    applied = []

    async def apply(r, cmd):
        await asyncio.sleep(0.01)
        applied.append(cmd)
    sch = Scheduler(Cfg(), store, None, apply=apply)
    now = datetime(2026, 12, 27, 7, 24, tzinfo=ZoneInfo("Europe/Prague"))

    async def edit(change):
        before = sch.active_segment(room, now)
        room["schedule"] = copy.deepcopy(room["schedule"])
        change(room["schedule"])
        await sch.edited(room, before, now)

    async def main():
        # saved while the old value is just being applied: the new one still gets through
        t = asyncio.create_task(sch.tick(now))
        await asyncio.sleep(0)
        await edit(lambda s: s[0]["action"].update(target=23))
        await t
        assert [c["target"] for c in applied] == [22, 23]
        await sch.tick(now)
        assert len(applied) == 2
        await edit(lambda s: s[1]["action"].update(power=True, mode="heat", target=20))  # another segment
        await edit(lambda s: s[0].update(end="07:30"))
        assert len(applied) == 2
        room["hold"] = {"forever": True}
        await edit(lambda s: s[0]["action"].update(target=24))
        assert len(applied) == 2  # a manual setting has priority
        await sch.resume(room, now)
        assert applied[-1]["target"] == 24
    asyncio.run(main())


def test_presence_stale_and_delay(tmp_path):
    import time
    from app.presence import STALE, Presence
    store = Store(tmp_path / "c.json")
    pres = Presence(store)
    pres.away_delay = 600
    pres.update_settings({"enabled": True})
    a, _ = pres.register("Ondra")
    b, _ = pres.register("Jana")
    pres.report(a, False)
    pres.report(b, True)
    assert not pres.away
    store.data["presence"]["devices"][b]["ts"] = time.time() - STALE - 1   # Jana's phone went silent
    assert not pres.away and pres.all_away_since                           # nobody home, waiting for the delay
    pres.all_away_since -= 601
    assert pres.away
    pres.report(b, True)                                                    # back home: at once
    assert not pres.away and pres.all_away_since is None


def test_presence_delay_survives_restart(tmp_path):
    import time
    from app.presence import Presence
    store = Store(tmp_path / "c.json")
    pres = Presence(store)
    pres.update_settings({"enabled": True})
    a, _ = pres.register("Ondra")
    pres.report(a, False)
    assert not pres.away
    store.data["presence"]["all_away_since"] = time.time() - 700
    store.save()
    again = Presence(Store(tmp_path / "c.json"))   # backend restarted
    assert again.away


def test_heater_auto_off_safety(tmp_path):
    """F3: the plug switches itself off after 60 min unless the backend renews it; expiry -> on again at once."""
    import time
    reg, store, mqtt, plugs = Registry(), Store(tmp_path / "c.json"), FakeMqtt(), FakePlugs()
    room = store.upsert_room({"name": "Pokoj", "ac": None, "sensor": "t", "regulation": "ac", "target": 21.0,
                              "heater": {"device": "10.0.0.61", "enabled": True}})
    ctl = RoomControl(Config(), reg, store, mqtt, plugs, None, None)
    set_state(reg, room_t=19.0, unit_t=22.0, target=21.0)
    asyncio.run(ctl.tick_heater(room))
    assert plugs.calls == [("10.0.0.61", True)] and plugs.auto_off == 60
    st = ctl.heater[room["id"]]
    assert st["off_at"] and st["off_at"] - time.time() > 3500
    asyncio.run(ctl.tick_heater(room))
    assert len(plugs.calls) == 1                  # nothing to do
    st["off_at"] = time.time() - 1                # the plug's timer ran out
    asyncio.run(ctl.tick_heater(room))
    assert len(plugs.calls) == 2 and plugs.calls[-1] == ("10.0.0.61", True)
    room["heater"]["enabled"] = False             # thermostat off: off once, auto-off removed
    st["ts"] -= 200                               # past the minimum switching interval
    asyncio.run(ctl.tick_heater(room))
    assert plugs.calls[-1] == ("10.0.0.61", False) and plugs.auto_off is None


def test_presence_ping_keeps_state(tmp_path):
    """A ping without a position (network change, heartbeat) must not change home/away nor restart the delay."""
    import time
    from app.presence import Presence
    store = Store(tmp_path / "c.json")
    pres = Presence(store)
    pres.update_settings({"enabled": True})
    a, _ = pres.register("Ondra")
    pres.report(a, False)
    assert not pres.away and pres.all_away_since
    since = pres.all_away_since
    pres.report(a, None, lan=False)
    assert not pres.away and pres.all_away_since == since
    store.data["presence"]["all_away_since"] = time.time() - 601
    pres.report(a, None)
    assert pres.away


def test_presence_state_age_not_reset_by_reports(tmp_path):
    import time
    from app.presence import Presence
    store = Store(tmp_path / "c.json")
    pres = Presence(store)
    pres.update_settings({"enabled": True})
    a, _ = pres.register("Ondra")
    pres.report(a, False)
    store.data["presence"]["devices"][a]["since"] = time.time() - 1800   # away for 30 min
    pres.report(a, False)                                                  # a new position, still away
    pres.report(a, None)                                                   # a ping
    dev = pres.public()["devices"][0]
    assert dev["state_age"] >= 1799 and dev["age"] < 5
    pres.report(a, True)
    assert pres.public()["devices"][0]["state_age"] < 5


# --- N3: target range of the unit (the firmware sends caps only over HTTP, not in the MQTT state) -----------------
class FakeModules:
    def __init__(self, status):
        self.status, self.calls = status, []

    async def module_request(self, ip, method, path, timeout=8.0, json=None):
        self.calls.append((ip, method, path))

        class R:
            def __init__(self, j):
                self._j = j

            def json(self):
                return self._j
        if isinstance(self.status, Exception):
            raise self.status
        return R(self.status)


def _ticks(ctl, reg, room, n, unit_answer):
    """n control ticks 150 s apart; the unit answers every target with unit_answer(sent) like the firmware."""
    import app.control as C
    now = [time.time()]
    real = C.time.time
    C.time.time = lambda: now[0]
    try:
        for _ in range(n):
            asyncio.run(ctl.tick_room(room))
            ac = reg.acs["klima"]
            if ctl.sent.get(room["id"]):
                ac.state["target"] = unit_answer(ctl.sent[room["id"]]["target"])
            now[0] += 150
            ac.last_seen = now[0] - 1
    finally:
        C.time.time = real


def test_unit_limit_learned_from_its_answer(tmp_path):
    """Room warm, heating at rest: 19 - 3 = 16 °C, but the unit takes 17 at least (state without caps)."""
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 19.0})
    set_state(reg, room_t=20.0, unit_t=24.0, target=17.0)
    _ticks(ctl, reg, room, 10, lambda t: max(17.0, t))
    assert len(mqtt.sent) <= 1  # before: a {"target": 16} every 2 minutes
    assert ctl.limits["klima"]["heat"]["min"] == 17.0 and ctl.limits["klima"]["heat"]["src"] == "answer"
    assert tmp_path.joinpath("c.json").read_text().count('"ac_limits"') == 1  # kept across restarts


def test_unit_limit_read_from_module(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 19.0})
    set_state(reg, room_t=20.0, unit_t=24.0, target=20.0)
    reg.acs["klima"].state["wifi"] = {"ip": "10.0.0.202"}
    ctl.modules = FakeModules({"mode": "heat", "caps": {"ok": True, "min": 17, "max": 30}})
    asyncio.run(ctl.refresh_limits(reg.acs["klima"]))
    assert ctl.limits["klima"]["heat"] == {**ctl.limits["klima"]["heat"], "min": 17.0, "max": 30.0, "src": "module"}
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent == [("klima/set", {"target": 17.0})]  # 17 at once, never 16
    asyncio.run(ctl.refresh_limits(reg.acs["klima"]))
    assert len(ctl.modules.calls) == 1  # read once, not every tick


def test_unit_limit_not_from_defaults_or_unreachable_module(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 19.0})
    set_state(reg, room_t=20.0, unit_t=24.0, target=20.0)
    ac = reg.acs["klima"]
    ac.state["wifi"] = {"ip": "10.0.0.202"}
    ctl.modules = FakeModules({"mode": "heat", "caps": {"ok": False, "min": 17, "max": 30}})  # firmware defaults
    asyncio.run(ctl.refresh_limits(ac))
    ctl.modules = FakeModules(PermissionError("heslo"))
    ctl.lim_try.clear()
    asyncio.run(ctl.refresh_limits(ac))
    assert "klima" not in ctl.limits
    from app.control import ac_limits
    ac.state["caps"] = {"ok": False, "min": 17, "max": 30}
    assert ac_limits(ac) == (16.0, 30.0)
    ac.state["caps"] = {"ok": True, "min": 17, "max": 30}
    assert ac_limits(ac) == (17.0, 30.0) and ac_limits(ac, "cool") == (16.0, 30.0)  # caps are for the state's mode


def test_unit_change_on_remote_is_not_a_limit(tmp_path):
    """Someone sets 22 °C on the remote right after the backend sent 16: no lower limit 22."""
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 19.0})
    set_state(reg, room_t=20.0, unit_t=24.0, target=20.0)
    _ticks(ctl, reg, room, 3, lambda t: 22.0)
    assert "klima" not in ctl.limits


def test_unit_limit_only_for_modes_with_a_target(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"target": 19.0})
    set_state(reg, room_t=20.0, unit_t=24.0, target=20.0, power=False, mode="off")
    ac = reg.acs["klima"]
    ac.state["wifi"] = {"ip": "10.0.0.202"}
    ctl.modules = FakeModules({"mode": "off", "caps": {"ok": True, "min": 16, "max": 30}})
    asyncio.run(ctl.refresh_limits(ac))
    ac.state["mode"] = "fan_only"
    asyncio.run(ctl.refresh_limits(ac))
    assert ctl.modules.calls == [] and "klima" not in ctl.limits
    # a range stored by 0.1.63 for "off" is dropped on start, real modes are kept
    ctl.store.data["ac_limits"] = {"klima": {"off": {"min": 16.0, "max": 30.0, "src": "module", "ts": 1},
                                             "heat": {"min": 17.0, "max": 30.0, "src": "module", "ts": 1}}}
    ctl2 = RoomControl(Config(), reg, ctl.store, mqtt, FakePlugs())
    assert list(ctl2.limits["klima"]) == ["heat"]


def test_presence_away_delay_setting(tmp_path, monkeypatch):
    monkeypatch.delenv("PRESENCE_AWAY_DELAY", raising=False)
    from app.presence import Presence
    from app.store import Store
    p = Presence(Store(tmp_path / "c.json"))
    assert p.delay() == 180  # default 3 minutes
    p.update_settings({"away_delay": 1.5})
    assert p.delay() == 90 and p.public()["away_delay"] == 1.5
    with pytest.raises(ValueError):
        p.update_settings({"away_delay": 500})


def test_presence_home_network_beats_position(tmp_path, monkeypatch):
    """At home on Wi-Fi, the position jumps out of a 50 m radius: home, also after the phone sleeps past LAN_TTL."""
    from app import presence as pm
    from app.store import Store
    p = pm.Presence(Store(tmp_path / "c.json"))
    p.away_delay = 0
    p.update_settings({"enabled": True})
    did, _ = p.register("S25")
    now = [1_800_000_000.0]
    monkeypatch.setattr(pm.time, "time", lambda: now[0])
    p.report(did, False, lan=True)
    assert p.away is False
    now[0] += pm.LAN_TTL + 600  # Doze: no report for a while
    assert p.device_state(p.data["devices"][did], now[0])[0] is True and p.away is False
    p.report(did, False, lan=False)  # really left: reported from mobile data
    assert p.away is True
    p.report(did, None, lan=True)  # back on the home Wi-Fi, no position yet
    assert p.away is False


# --- heated: the AC is switched off, so its fan does not blow unheated air ----------------------------
def _idle_room(tmp_path, **extra):
    """A room at 22 °C that wants 21.5: the backend has just switched the AC off."""
    ctl, reg, room, mqtt, plugs = setup(tmp_path, {"warm_off": True, **extra})
    ctl.started -= 1000
    set_state(reg, 22.0, 26.0, 26.5)
    reg.ac("klima").state.update(fan="silent", swing="vertical")
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent == [("klima/set", {"power": False})] and ctl.status(room)["idle"] is True
    mqtt.sent.clear()
    return ctl, reg, room, mqtt


def _off(reg, room_t):
    set_state(reg, room_t, 24.0, 26.5, power=False)


def _tick(ctl, room):
    asyncio.run(ctl.tick_room(room))


def test_idle_switches_off_and_on(tmp_path):
    ctl, reg, room, mqtt = _idle_room(tmp_path)
    _tick(ctl, room)                         # not confirmed yet: no second command
    _off(reg, 21.6)
    _tick(ctl, room)                         # warm enough
    _off(reg, 21.2)
    _tick(ctl, room)                         # cold, but it has to rest at least 5 minutes
    assert mqtt.sent == []
    room["idle"]["ts"] -= 301
    _tick(ctl, room)
    assert mqtt.sent == [("klima/set", {"power": True, "mode": "heat", "target": 27.0, "fan": "silent", "swing": "vertical"})]
    _tick(ctl, room)                         # waiting for the confirmation
    assert len(mqtt.sent) == 1
    room["idle"]["start"] -= 61              # the command got lost: once more, even if it is warmer now
    _off(reg, 21.4)
    _tick(ctl, room)
    assert len(mqtt.sent) == 2 and mqtt.sent[1][1]["power"] is True
    set_state(reg, 21.8, 24.0, mqtt.sent[1][1]["target"])
    mqtt.sent.clear()
    _tick(ctl, room)                         # it runs: at least 8 minutes, although the room is warm
    assert "idle" not in room and ctl.status(room)["working"] is True and all("power" not in c for _, c in mqtt.sent)
    ctl.phase[room["id"]]["ts"] -= 481
    _tick(ctl, room)
    assert mqtt.sent[-1] == ("klima/set", {"power": False})


def test_idle_survives_restart_and_lost_sensor(tmp_path):
    ctl, reg, room, mqtt = _idle_room(tmp_path)
    _off(reg, 21.0)
    store = Store(tmp_path / "c.json")       # a new backend reads it from the disk
    room = store.rooms[0]
    ctl = RoomControl(Config(), reg, store, mqtt, FakePlugs())
    room["idle"]["ts"] -= 400
    reg.sensor("t").last_seen -= 100000
    _tick(ctl, room)                         # just started: the sensor may still report
    assert mqtt.sent == []
    ctl.started -= 301
    _tick(ctl, room)                         # without a sensor the AC heats by its own
    assert mqtt.sent[0][1]["power"] is True and mqtt.sent[0][1]["target"] == 21.5
    set_state(reg, 21.0, 24.0, 21.5)
    reg.sensor("t").last_seen -= 100000
    _tick(ctl, room)
    _tick(ctl, room)
    assert "idle" not in room and len(mqtt.sent) == 1


def test_idle_and_the_user(tmp_path):
    ctl, reg, room, mqtt = _idle_room(tmp_path)
    _off(reg, 21.4)

    async def act(cmd):
        mqtt.sent.clear()
        ctl._later = lambda delay, coro: coro.close()
        await ctl.apply(room, cmd)
        return [c for _, c in mqtt.sent]
    assert asyncio.run(act({"fan": "low"})) == [] and room["idle"]["fan"] == "low"      # kept for later
    assert asyncio.run(act({"power": True, "mode": "heat"})) == [] and room["idle"]     # the plan heats, but it is warm
    want = {"power": True, "mode": "heat", "target": 29.5, "fan": "low", "swing": "vertical"}
    assert asyncio.run(act({"target": 23})) == [want]                                    # wanted warmer: at once
    _tick(ctl, room)
    assert len(mqtt.sent) == 1 and ctl.status(room)["idle"]                              # waits for the confirmation
    assert asyncio.run(act({"power": False})) == [{"power": False}] and "idle" not in room
    room["target"] = 20
    _tick(ctl, room)
    assert [c for _, c in mqtt.sent] == [{"power": False}]                               # stays off


def test_idle_other_mode_and_settings(tmp_path):
    ctl, reg, room, mqtt = _idle_room(tmp_path)
    _off(reg, 22.0)
    ctl._later = lambda delay, coro: coro.close()
    asyncio.run(ctl.apply(room, {"mode": "cool"}))
    assert mqtt.sent == [("klima/set", {"power": True, "fan": "silent", "swing": "vertical", "mode": "cool"})] and "idle" not in room
    # the function or the regulation turned off while waiting: the AC goes on again
    for change in ({"warm_off": False}, {"regulation": "ac"}):
        mqtt.sent.clear()
        room.pop("idle", None)
        room.update({"warm_off": True, "regulation": "offset"})
        room["idle"] = {"ac": "klima", "ts": time.time(), "fan": "auto", "swing": "off"}
        room.update(change)
        _tick(ctl, room)
        assert mqtt.sent == [("klima/set", {"power": True, "mode": "heat", "target": 21.5, "fan": "auto", "swing": "off"})]


def test_idle_not_for_cooling(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"warm_off": True})
    set_state(reg, 20.0, 20.0, 17.0, mode="cool")
    asyncio.run(ctl.tick_room(room))
    assert mqtt.sent == [("klima/set", {"target": 24.5})]   # cooling rests as before


def test_ac_is_not_switched_off_by_default(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path, {"off_when_warm": True})  # as stored by the versions where it was the default
    room.pop("warm_off", None)
    assert ctl.off_when_warm(room) is False
    room["warm_off"] = True
    assert ctl.off_when_warm(room) is True
