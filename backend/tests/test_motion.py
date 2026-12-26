"""Lights turned on by a motion sensor, wall switches as lights and the switch-off timer of a Zigbee plug."""
import asyncio
import json
import time

from app import motion as motion_mod
from app.motion import Motion, sun_altitude
from app.store import Store
from test_plugins import FOLDER, FakeMqtt, plugins, until, z2m_device

SW = {"type": "switch", "features": [{"type": "binary", "property": "state", "value_on": "ON", "value_off": "OFF"}]}
PIR = {"type": "binary", "property": "occupancy", "value_on": True, "value_off": False, "access": 1}


class Relay(FakeMqtt):
    """A plug behind Zigbee2MQTT; timer: "ok" = counts down, "none" = ignores the time, "error" = refuses the command."""
    timer, down, state, end, cache = "ok", False, "OFF", 0.0, None

    async def publish(self, topic, payload, retain=False):
        p = json.loads(payload)
        self.sent.append((topic, p))
        if not topic.startswith("z/Relé/") or self.down:
            return
        self.cache = self.cache or {}
        if "read" in p:
            if self.timer == "error":
                return
            left = max(0, round((self.end - time.time()) * 10)) if self.timer == "ok" and self.end else 0
            self.cache[p["read"]["state_property"]] = {"onTime": left}
        elif "on_time" in p:
            if self.timer == "error":
                return
            self.state, self.end = "ON", time.time() + p["on_time"]
        elif topic.endswith("/set"):
            self.state, self.end = p["state"], 0.0
        self.say("z/Relé", {**self.cache, "state": self.state})


async def start(tmp_path, mq):
    store = Store(tmp_path / "c.json")
    pl = mq.pl = plugins(store, tmp_path, mq)
    await pl.install((FOLDER / "zigbee2mqtt.js").read_text(encoding="utf-8"), "catalog")
    await pl.prepare("zigbee2mqtt")
    pl.set_settings("zigbee2mqtt", {"topic": "z"})
    task = asyncio.create_task(pl.loop())
    await until(lambda: "z/#" in mq.subscribed and (w := pl.workers.get("zigbee2mqtt")) and w.running)
    mq.say("z/bridge/devices", [z2m_device("Relé", "0x1", SW), z2m_device("Dvůr", "0x2", PIR)])
    await until(lambda: len(pl.devices) == 1)
    return store, pl, task


def test_sun():
    prague = (50.08, 14.43)
    noon = 1798283400  # 2026-12-26 11:10 UTC
    assert 16 < sun_altitude(noon, *prague) < 17.2
    assert sun_altitude(noon + 12 * 3600, *prague) < -50
    assert abs(sun_altitude(noon + 3 * 3600 + 53 * 60, *prague) + 0.833) < 0.5  # sunset at 15:03 UTC


def test_plug_timer(tmp_path):
    async def main():
        mq = Relay()
        store, pl, task = await start(tmp_path, mq)
        did = pl.devices[0]["id"]
        r = await pl.set(did, True, 60)
        assert r["auto_off"] and 3400 < r["remain"] <= 3600
        r = await pl.set(did, True, 60)  # renewed; the value Zigbee2MQTT remembers from before is not taken for the new one
        assert r["auto_off"] and 3400 < r["remain"] <= 3600
        assert (await pl.set(did, False, 60))["auto_off"] is False and mq.state == "OFF"
        assert mq.sent[-1] == ("z/Relé/set", {"state": "OFF"})
        mq.down = True  # not reachable: an error, and the timer is tried again next time
        try:
            await pl.set(did, True, 60)
            raise AssertionError
        except ValueError as e:
            assert "neodpověděla" in str(e)
        mq.down = False
        assert (await pl.set(did, True, 60))["auto_off"]
        await pl.set(did, False, None)
        mq.timer = "none"
        r = await pl.set(did, True, 60)
        assert r["on"] and r["auto_off"] is False and mq.state == "ON"
        n = len(mq.sent)
        await pl.set(did, True, 60)  # not tried again
        assert mq.sent[n:] == [("z/Relé/set", {"state": "ON"})]
        task.cancel()
        await pl.close()
    asyncio.run(main())


def test_plug_timer_refused(tmp_path):
    async def main():
        mq = Relay()
        mq.timer = "error"
        store, pl, task = await start(tmp_path, mq)
        r = await pl.set(pl.devices[0]["id"], True, 60)
        assert r["on"] and r["auto_off"] is False and mq.state == "ON"
        task.cancel()
        await pl.close()
    asyncio.run(main())


def test_motion(tmp_path, monkeypatch):
    async def main():
        mq = Relay()
        store, pl, task = await start(tmp_path, mq)
        (d,) = pl.devices
        did, sink = d["id"], pl.sink
        assert sink.reg.sensors["Dvůr"].motion and not sink.reg.sensors["Relé"].motion
        assert sink.light_tile({"id": "x", "name": "x", "lights": [did]})["lights"] == []  # a plug is no light until it is said so
        d["light"] = True
        night = [True]
        m = Motion(store, sink, pl, lambda: None)
        monkeypatch.setattr(m, "dark", lambda: night[0])
        sink.on_motion, sink.on_light = m.sensor, m.light
        store.data["light_tiles"] = [{"id": "lt_1", "name": "Venku", "lights": [did], "motion": {"sensor": "Dvůr", "minutes": 5}}]

        def view():
            return sink.light_tile(store.data["light_tiles"][0])

        async def pir(on):
            mq.say("z/Dvůr", {"occupancy": on, "battery": 90})
            await until(lambda: m.seen.get("Dvůr") is on)
            await asyncio.sleep(0.3)

        def left():
            return m.lit["lt_1"]["off_at"] - time.time()

        async def expire():
            m.lit["lt_1"]["off_at"] = 0
            await m.tick()
        await until(lambda: view()["on"] is False)  # asked for its state at the start
        # by day nothing
        night[0] = False
        await pir(True)
        assert mq.state == "OFF" and not m.lit
        night[0] = True
        await pir(True)  # the same motion repeated with another value
        assert mq.state == "OFF"
        await pir(False)
        # by night on, and off five minutes after the end
        await pir(True)
        assert mq.state == "ON" and view()["on"] and left() > 3000
        await m.tick()
        assert mq.state == "ON"
        await pir(False)
        assert 290 < left() <= 300
        before = m.lit["lt_1"]["off_at"]
        await pir(False)  # a repeated "no motion" does not start the time again
        assert m.lit["lt_1"]["off_at"] == before
        await pir(True)
        assert left() > 3000
        await pir(False)
        assert json.loads((tmp_path / "c.json").read_text())["motion_lit"]["lt_1"]["lights"] == [did]  # survives a restart
        await expire()
        assert mq.state == "OFF" and not m.lit
        # turned on by the wall switch: the motion leaves it alone
        mq.state = "ON"
        mq.say("z/Relé", {"state": "ON"})
        await until(lambda: view()["on"])
        await pir(True)
        await pir(False)
        assert not m.lit and mq.state == "ON"
        mq.state = "OFF"
        mq.say("z/Relé", {"state": "OFF"})
        await until(lambda: view()["on"] is False)
        # turned off by hand during the motion: on again only with a new one
        await pir(True)
        assert mq.state == "ON"
        mq.state = "OFF"
        mq.say("z/Relé", {"state": "OFF"})
        await until(lambda: not m.lit)
        await pir(True)
        assert mq.state == "OFF"
        await pir(False)
        # then on by hand: stays
        await pir(True)
        m.manual([did])
        await pir(False)
        assert not m.lit and mq.state == "ON"
        await pl.set_light(d, {"on": False})
        await until(lambda: view()["on"] is False)
        # it does not answer when it should go off: tried again
        await pir(True)
        await pir(False)
        mq.down = True
        await expire()
        assert 50 < left() <= motion_mod.RETRY and mq.state == "ON"
        mq.down = False
        await expire()
        assert mq.state == "OFF" and not m.lit
        # renamed and removed sensor
        assert m.renamed("Dvůr", "Zahrada") and view()["motion"]["sensor"] == "Zahrada"
        assert m.removed("Zahrada") and view()["motion"] is None
        task.cancel()
        await pl.close()
    asyncio.run(main())
