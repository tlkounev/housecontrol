"""Room control: desired room temperature, regulation by the room sensor, heater plug thermostat.

Room fields used here:
  target      desired room temperature (°C)
  regulation  "offset" – regulate by the room sensor without any hardware change: a thermostat with hysteresis on
                         the ROOM temperature switches the AC between "work" (target well above the desired
                         temperature when heating, below when cooling) and "rest" (target on the other side), so the
                         AC's own sensor under the ceiling no longer decides when to stop
              "ir"     – Follow Me over IR (needs the soldered FOLLOW ME pad); the AC gets the desired target as is
              "ac"     – the AC regulates by its own sensor; desired target is sent as is
  heater      {"host": "<plug IP>", "enabled": bool} – Tapo plug switching a heater by the room sensor
"""
import asyncio
import math
import logging
import time
from typing import Any

from .automation import clean_control
from .config import Config
from .mqtt_service import MqttService
from .registry import Registry
from .store import Store

log = logging.getLogger("control")

REGULATIONS = ("offset", "ir", "ac")
OFFSET_MODES = ("heat", "cool")
TARGET_MIN, TARGET_MAX = 16.0, 30.0
HYST = 0.2            # °C around the desired room temperature
BOOST = 5.0           # "work": target this far beyond the desired temperature (the AC's sensor reads 4–6 °C warmer when heating)
GAIN = 1.0            # … plus this much per °C the room is still missing
SETBACK = 3.0         # "rest": target this far on the other side, so the AC stops
MIN_WORK = 480        # s the AC keeps working before it may rest (inverter: avoid short cycles)
MIN_REST = 300        # s the AC rests before it may work again
MIN_RESEND = 120      # s between automatic target changes within one phase
HEATER_HYST = 0.2     # °C below/above the desired temperature to switch the heater on/off
HEATER_MIN_SWITCH = 120
HEATER_REASSERT = 600
HEATER_AUTO_OFF = 60  # min: the plug switches itself off unless the backend switches it on again (safety, F3)


def regulation_of(room: dict[str, Any]) -> str:
    r = room.get("regulation")
    if r in REGULATIONS:
        return r
    if not room.get("sensor") or room.get("temp_source") == "ac":
        return "ac"
    return "offset"


def half(v: float) -> float:
    """Nearest 0.5 °C, halves rounded up (like the UI; Python's round() rounds halves to even)."""
    return math.floor(v * 2 + 0.5) / 2


def ac_limits(ac) -> tuple[float, float]:
    """Target range the unit accepts (caps.min/max from the module, e.g. 17–30 °C), within 16–30 °C."""
    caps = (ac.state.get("caps") or {}) if ac else {}
    lo, hi = caps.get("min"), caps.get("max")
    lo = float(lo) if isinstance(lo, (int, float)) else TARGET_MIN
    hi = float(hi) if isinstance(hi, (int, float)) else TARGET_MAX
    return max(TARGET_MIN, lo), min(TARGET_MAX, hi) if hi > lo else TARGET_MAX


def clamp_for(ac, t: float) -> float:
    lo, hi = ac_limits(ac)
    return max(lo, min(hi, half(t)))


class RoomControl:
    def __init__(self, cfg: Config, reg: Registry, store: Store, mqtt: MqttService, plugs=None, modules=None, presence=None) -> None:
        self.cfg, self.reg, self.store, self.mqtt = cfg, reg, store, mqtt
        self.presence = presence    # Presence: lower heated rooms while nobody is home
        self.away_applied: dict[str, bool] = {}
        self.plugs = plugs          # TapoPlugs
        self.modules = modules      # Discovery (module HTTP API)
        self.phase: dict[str, dict[str, Any]] = {}      # room -> {"work": bool, "ts"} sensor thermostat
        self.sent: dict[str, dict[str, Any]] = {}       # room -> {"target", "ts"} last automatic AC target
        self.heater: dict[str, dict[str, Any]] = {}     # room -> {"on", "ts", "error"}
        self.fm_sync: dict[str, float] = {}             # ac -> last attempt
        self._tasks: set[asyncio.Task] = set()

    def _later(self, delay: float, coro) -> None:
        """Run a coroutine a bit later, keeping a reference and logging its errors."""
        async def run():
            await asyncio.sleep(delay)
            await coro
        t = asyncio.create_task(run())
        self._tasks.add(t)
        t.add_done_callback(lambda task: (self._tasks.discard(task),
                                          task.cancelled() or not task.exception() or log.error("control: %r", task.exception())))

    # --- helpers -------------------------------------------------------------------------
    def room_temp(self, room: dict[str, Any]) -> float | None:
        s = self.reg.sensors.get(room.get("sensor") or "")
        if s and s.temperature is not None and (s.age() or 1e9) <= self.cfg.sensor_max_age:
            return s.temperature
        return None

    def ac_of(self, room: dict[str, Any]):
        ac = self.reg.acs.get(room.get("ac") or "")
        if not ac:
            return None
        online = ac.online if ac.online is not None else bool(ac.last_seen)
        return ac if online else None

    def effective_target(self, room: dict[str, Any], heating: bool) -> float | None:
        """Desired temperature, lowered to the away temperature while nobody is home (heating only)."""
        d = room.get("target")
        a = self.presence.away_temp() if self.presence else None
        if a is not None and room.get("away_temp") is not None:
            a = float(room["away_temp"])  # the room's own away temperature
        if d is None or a is None or not heating:
            return d
        return min(float(d), a)

    def heating(self, room: dict[str, Any]) -> bool:
        ac = self.ac_of(room)
        return bool(room.get("heater")) or bool(ac and ac.state.get("mode") == "heat")

    def status(self, room: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"regulation": regulation_of(room)}
        eff = self.effective_target(room, self.heating(room))
        if eff is not None and eff != room.get("target"):
            out["effective_target"] = eff
        if room["id"] in self.sent:
            out["ac_target"] = self.sent[room["id"]]["target"]
        if room["id"] in self.phase:
            out["working"] = self.phase[room["id"]]["work"]
        if room.get("heater"):
            out["heater"] = self.heater.get(room["id"], {})
        return out

    # --- commands from the UI and schedules ---------------------------------------------
    async def apply(self, room: dict[str, Any], cmd: dict[str, Any]) -> dict[str, Any]:
        """power/mode/fan/... go to the AC, target is the desired ROOM temperature, heater switches the thermostat."""
        changed = False
        if "target" in cmd and cmd["target"] is not None:
            t = max(TARGET_MIN, min(TARGET_MAX, half(float(cmd["target"]))))
            if room.get("target") != t:
                room["target"], changed = t, True
        if "heater" in cmd and room.get("heater"):
            room["heater"]["enabled"] = bool(cmd["heater"])
            changed = True
        elif not room.get("ac") and room.get("heater") and cmd.get("power") is not None:
            room["heater"]["enabled"] = bool(cmd["power"])  # schedules of rooms with only a heater
            changed = True
        if changed:
            self.store.save()
        ac_cmd = clean_control({k: v for k, v in cmd.items() if k != "target"})
        if room.get("ac"):
            if "target" in cmd and regulation_of(room) != "offset":
                ac = self.ac_of(room)
                mode = cmd.get("mode") or (ac.state.get("mode") if ac else None)
                eff = self.effective_target(room, mode == "heat")
                ac_cmd["target"] = clamp_for(ac, eff) if eff is not None else None
                if ac_cmd["target"] is None:
                    del ac_cmd["target"]
            if ac_cmd:
                await self.mqtt.publish(f"{room['ac']}/set", ac_cmd)
        if regulation_of(room) == "offset":
            self.sent.pop(room["id"], None)  # recompute right away (also after a mode/power change)
            if "target" in cmd:
                self.phase.pop(room["id"], None)  # a new desired temperature may switch work/rest at once
            self._later(3, self.tick_room(room))
        if room.get("heater"):
            await self.tick_heater(room, force=True)
        return {"target": room.get("target"), "ac": ac_cmd}

    async def on_ac(self, ac_id: str) -> None:
        """Keep the desired target in step with the AC when it regulates by itself (remote control, module UI)."""
        for room in self.store.rooms:
            if room.get("ac") != ac_id or regulation_of(room) == "offset":
                continue
            if self.presence and self.presence.away:
                continue  # the AC carries the away temperature now, not the room's own one
            t = (self.reg.acs[ac_id].state or {}).get("target")
            if isinstance(t, (int, float)) and room.get("target") != float(t):
                room["target"] = float(t)
                self.store.save()

    # --- regulation by the room sensor ---------------------------------------------------
    async def tick_room(self, room: dict[str, Any]) -> None:
        if regulation_of(room) != "offset":
            return
        ac = self.ac_of(room)
        if not ac:
            return
        st = ac.state
        if room.get("target") is None and isinstance(st.get("target"), (int, float)):
            room["target"] = float(st["target"])  # first start: take over the AC's current target
            self.store.save()
        r, d = self.room_temp(room), self.effective_target(room, st.get("mode") == "heat")
        if r is None or d is None:
            return
        mode = st.get("mode")
        if not st.get("power"):
            self.phase.pop(room["id"], None)
            return
        if mode not in OFFSET_MODES:  # auto / dry / fan: the AC gets the desired temperature as is
            self.phase.pop(room["id"], None)
            cur = st.get("target")
            last = self.sent.get(room["id"])
            want = clamp_for(ac, d)
            if isinstance(cur, (int, float)) and abs(float(cur) - want) >= 0.5 and (not last or time.time() - last["ts"] >= MIN_RESEND):
                await self.mqtt.publish(f"{room['ac']}/set", {"target": want})
                self.sent[room["id"]] = {"target": want, "ts": time.time()}
            return
        heat = mode == "heat"
        missing = (d - r) if heat else (r - d)   # > 0: the room still needs heating/cooling
        now = time.time()
        ph = self.phase.get(room["id"])
        if ph is None or ph.get("mode") != mode:
            ph = {"work": missing > 0, "ts": now, "mode": mode}
        elif ph["work"] and missing <= -HYST and now - ph["ts"] >= MIN_WORK:
            ph = {"work": False, "ts": now, "mode": mode}
        elif not ph["work"] and missing >= HYST and now - ph["ts"] >= MIN_REST:
            ph = {"work": True, "ts": now, "mode": mode}
        switched = self.phase.get(room["id"]) is not ph
        self.phase[room["id"]] = ph
        if ph["work"]:
            shift = BOOST + GAIN * max(0.0, missing)
            target = d + shift if heat else d - shift
        else:
            target = d - SETBACK if heat else d + SETBACK
        target = clamp_for(ac, target)  # within what the unit accepts, otherwise it would be resent forever
        last = self.sent.get(room["id"])
        cur = st.get("target")
        if isinstance(cur, (int, float)) and abs(float(cur) - target) < 0.5:
            self.sent[room["id"]] = {"target": target, "ts": last["ts"] if last else now}
            return
        if last and not switched and now - last["ts"] < MIN_RESEND:
            return
        await self.mqtt.publish(f"{room['ac']}/set", {"target": target})
        self.sent[room["id"]] = {"target": target, "ts": now}
        log.info("%s: místnost %.1f °C, chci %.1f °C -> %s, klimatizace %.1f °C",
                 room["name"], r, d, "pracuje" if ph["work"] else "odpočívá", target)

    async def tick_away(self, room: dict[str, Any]) -> None:
        """Rooms whose AC gets the desired temperature as is (Follow Me / own sensor): switch it on presence changes."""
        if not self.presence or regulation_of(room) == "offset" or not room.get("ac"):
            return
        ac = self.ac_of(room)
        if not ac or not ac.state.get("power") or ac.state.get("mode") != "heat":
            self.away_applied.pop(room["id"], None)
            return
        away = self.presence.away
        applied = self.away_applied.get(room["id"])
        if applied == away or (applied is None and not away):
            self.away_applied[room["id"]] = away
            return
        want = self.effective_target(room, True)
        if want is not None:
            want = clamp_for(ac, want)
        cur = ac.state.get("target")
        if want is not None and (not isinstance(cur, (int, float)) or abs(float(cur) - want) >= 0.5):
            await self.mqtt.publish(f"{room['ac']}/set", {"target": want})
            log.info("%s: %s -> cílová teplota %.1f °C", room["name"], "nikdo doma" if away else "někdo doma", want)
        self.away_applied[room["id"]] = away

    async def sync_followme(self, room: dict[str, Any]) -> None:
        """Turn the module's Follow Me setting on exactly for rooms regulated by IR Follow Me."""
        ac = self.ac_of(room)
        if not ac or not self.modules:
            return
        fm = ac.state.get("followme")
        ip = (ac.state.get("wifi") or {}).get("ip")
        if not isinstance(fm, dict) or not ip:
            return
        want = regulation_of(room) == "ir"
        if bool(fm.get("enabled")) == want or time.time() - self.fm_sync.get(ac.id, 0) < 600:
            return
        self.fm_sync[ac.id] = time.time()
        try:
            await self.modules.module_request(ip, "POST", "/api/settings", json={"followme_enabled": want})
            log.info("%s: Follow Me na modulu %s", ac.id, "zapnuto" if want else "vypnuto")
        except Exception as e:
            log.warning("%s: nastavení Follow Me selhalo: %s", ac.id, e)

    # --- heater plug thermostat ---------------------------------------------------------
    async def tick_heater(self, room: dict[str, Any], force: bool = False) -> None:
        h = room.get("heater")
        if not h or not h.get("host") or not self.plugs:
            return
        st = self.heater.setdefault(room["id"], {"on": None, "ts": 0.0, "error": None})
        r, d = self.room_temp(room), self.effective_target(room, True)
        if not h.get("enabled") or d is None:
            want = False
        elif r is None:
            want = False  # no fresh room temperature -> safe state
        elif r < d - HEATER_HYST:
            want = True
        elif r >= d + HEATER_HYST:
            want = False
        else:
            want = bool(st["on"])  # inside the hysteresis band: keep
        now = time.time()
        if not h.get("enabled") and st["on"] is False and not force:
            return  # thermostat off: switched off once, a manual switch-on in the Tapo app is left alone
        # the plug's own auto-off has just switched it off while it should heat: on again right away
        expired = bool(want and st["on"] and st.get("off_at") and now >= st["off_at"])
        if st["on"] == want and not force and not expired and now - st["ts"] < HEATER_REASSERT:
            return
        if st["on"] is not None and st["on"] != want and not force and now - st["ts"] < HEATER_MIN_SWITCH:
            return
        try:
            # with the thermostat on, the plug switches itself off after HEATER_AUTO_OFF minutes unless renewed;
            # with the thermostat off, a manual switch-on in the Tapo app stays on
            res = await self.plugs.set(h["host"], want, HEATER_AUTO_OFF if h.get("enabled") else None) or {}
            if st["on"] != want:
                log.info("%s: topení %s (místnost %s °C, chci %s °C)", room["name"], "ZAP" if want else "VYP", r, d)
            if res.get("auto_off") is False and st.get("auto_off") is not False:
                log.warning("%s: zásuvka %s neumí automatické vypnutí – bez backendu by zůstala zapnutá", room["name"], h["host"])
            remain = res.get("remain")
            st.update(on=want, ts=now, error=None, auto_off=res.get("auto_off"),
                      off_at=now + remain + 5 if want and remain else None)
        except Exception as e:
            st.update(error=str(e) or type(e).__name__, ts=now)
            log.warning("%s: zásuvka %s: %s", room["name"], h["host"], e)

    async def loop(self) -> None:
        while True:
            async def one(room: dict[str, Any]) -> None:
                try:
                    await self.tick_room(room)
                    await self.tick_away(room)
                    await self.sync_followme(room)
                    await self.tick_heater(room)
                except Exception:
                    log.exception("control %s", room.get("id"))
            # rooms in parallel: a slow or unreachable heater plug does not delay the others
            await asyncio.gather(*(one(r) for r in list(self.store.rooms)))
            await asyncio.sleep(30)
