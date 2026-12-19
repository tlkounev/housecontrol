import asyncio
import time

from app.config import Config
from app.control import RoomControl, regulation_of
from app.registry import Registry
from app.store import Store


class FakeMqtt:
    def __init__(self):
        self.sent = []

    async def publish(self, topic, payload, retain=False):
        self.sent.append((topic, payload))


class FakePlugs:
    def __init__(self):
        self.calls = []

    async def set(self, host, on):
        self.calls.append((host, on))


def setup(tmp_path, room_extra=None):
    reg, store, mqtt, plugs = Registry(), Store(tmp_path / "c.json"), FakeMqtt(), FakePlugs()
    room = store.upsert_room({"name": "Obývák", "ac": "klima", "sensor": "t", "regulation": "offset", "target": 21.5, **(room_extra or {})})
    ctl = RoomControl(Config(), reg, store, mqtt, plugs)
    return ctl, reg, room, mqtt, plugs


def set_state(reg, room_t, unit_t, target, power=True, mode="heat"):
    s = reg.sensor("t")
    s.data, s.last_seen = {"temperature": room_t}, time.time()
    ac = reg.ac("klima")
    ac.state, ac.online, ac.last_seen = {"power": power, "mode": mode, "target": target, "indoor": unit_t}, True, time.time()


def test_offset_raises_ac_target_when_unit_reads_warmer(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path)
    set_state(reg, room_t=20.5, unit_t=24.6, target=21.5)   # the situation from the screenshot
    asyncio.run(ctl.tick_room(room))
    # 21.5 + (24.6-20.5) + 0.5*(21.5-20.5) = 26.1 -> 26.0
    assert mqtt.sent == [("klima/set", {"target": 26.0})]
    # inside the resend interval nothing more is sent
    asyncio.run(ctl.tick_room(room))
    assert len(mqtt.sent) == 1


def test_offset_stops_when_room_is_warm_and_respects_limits(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path)
    set_state(reg, room_t=22.5, unit_t=23.0, target=26.0)    # room above desired -> target below unit temperature
    asyncio.run(ctl.tick_room(room))
    t = mqtt.sent[-1][1]["target"]
    assert t < 23.0
    ctl2, reg2, room2, mqtt2, _ = setup(tmp_path / "b")
    set_state(reg2, room_t=15.0, unit_t=28.0, target=21.5)
    asyncio.run(ctl2.tick_room(room2))
    assert mqtt2.sent[-1][1]["target"] == 30.0


def test_no_regulation_without_fresh_sensor_or_when_off(tmp_path):
    ctl, reg, room, mqtt, _ = setup(tmp_path)
    set_state(reg, room_t=20.0, unit_t=24.0, target=21.5, power=False)
    asyncio.run(ctl.tick_room(room))
    set_state(reg, room_t=20.0, unit_t=24.0, target=21.5, mode="fan_only")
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
    ctl, reg, room, _, plugs = setup(tmp_path, {"ac": None, "heater": {"host": "10.0.0.50", "enabled": True}})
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
    pres.update_settings({"enabled": True, "away_temp": 17})
    a, _ = pres.register("Ondra")
    b, _ = pres.register("Jana")
    off = store.upsert_room({"name": "Obývák", "ac": "klima", "sensor": "t", "regulation": "offset", "target": 21.5})
    heat = store.upsert_room({"name": "Pracovna", "ac": None, "sensor": "t", "regulation": "ac", "target": 21.0,
                              "heater": {"host": "10.0.0.50", "enabled": True}})
    ctl = RoomControl(Config(), reg, store, mqtt, plugs, None, pres)
    set_state(reg, room_t=19.0, unit_t=22.0, target=21.5)
    pres.report(a, False)
    assert not pres.away                      # Jana unknown -> not away
    pres.report(b, False)
    assert pres.away
    assert ctl.effective_target(off, True) == 17.0 and ctl.effective_target(off, False) == 21.5
    asyncio.run(ctl.tick_room(off))
    # 17 + (22-19) + 0.5*(17-19) = 19.0
    assert mqtt.sent[-1] == ("klima/set", {"target": 19.0})
    asyncio.run(ctl.tick_heater(heat))
    assert plugs.calls[-1] == ("10.0.0.50", False)   # 19 °C >= 17 + 0.2 -> heater off
    pres.report(b, True)
    assert not pres.away and ctl.effective_target(off, True) == 21.5
    assert ctl.status(off).get("effective_target") is None


def test_away_switches_ac_regulated_room(tmp_path):
    from app.presence import Presence
    reg, store, mqtt = Registry(), Store(tmp_path / "c.json"), FakeMqtt()
    pres = Presence(store)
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
