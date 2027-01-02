"""Room control: desired room temperature, regulation by the room sensor, heater plug thermostat.

Room fields used here:
  target      desired room temperature (°C)
  regulation  "offset" – regulate by the room sensor without any hardware change: a thermostat with hysteresis on
                         the ROOM temperature switches the AC between "work" (target well above the desired
                         temperature when heating, below when cooling) and "rest" (target on the other side), so the
                         AC's own sensor under the ceiling no longer decides when to stop
              "ir"     – Follow Me over IR (needs the soldered FOLLOW ME pad); the AC gets the desired target as is
              "ac"     – the AC regulates by its own sensor; desired target is sent as is
  heater      {"device": "<dev_…>" | None, "valves": [...], "enabled": bool} – plug (any plugin) switching a heater by the room
              sensor and radiator valves; valves, the order of the sources of heat and their help: see heating.py
"""
import asyncio
import math
import logging
import time
from typing import Any

from .automation import Scheduler, clean_control
from .config import Config
from .heating import Heating
from .registry import Registry
from .remote import RemoteWatch, off_hours
from .store import Store

log = logging.getLogger("control")

REGULATIONS = ("offset", "ir", "ac")
MODULE_PLUGINS = (None, "slwf01pro")  # units with the module's web API (discovery.py)
OFFSET_MODES = ("heat", "cool")
TARGET_MODES = ("heat", "cool", "auto", "dry")  # modes with a target temperature (not off / fan_only)
TARGET_MIN, TARGET_MAX = 16.0, 30.0
HYST = 0.2            # °C around the desired room temperature
BOOST = 5.0           # "work": target this far beyond the desired temperature (the AC's sensor reads 4–6 °C warmer when heating)
GAIN = 1.0            # … plus this much per °C the room is still missing
SETBACK = 3.0         # "rest": target this far on the other side, so the AC stops
MIN_WORK = 480        # s the AC keeps working before it may rest (inverter: avoid short cycles)
MIN_REST = 300        # s the AC rests before it may work again
IDLE_CONFIRM = 60     # s for the AC to report that it was switched off / on, then the command counts as lost
IDLE_SENSOR_GRACE = 300  # s after a start of the backend before a missing sensor switches the AC on again
FAN_VALUES = ("auto", "silent", "low", "medium", "high", "turbo")
SWING_VALUES = ("off", "vertical", "horizontal", "both")
MIN_RESEND = 120      # s between automatic target changes within one phase
HEATER_HYST = 0.2     # °C below/above the desired temperature to switch the heater on/off
HEATER_MIN_SWITCH = 120
HEATER_REASSERT = 600
HEATER_AUTO_OFF = 60  # min: the plug switches itself off unless the backend switches it on again (safety, F3)
LIMITS_MAX_AGE = 7 * 86400  # s: limits read from the module are read again after a week
LIMITS_RETRY = 600          # s between attempts to read them (module unreachable, wrong password ...)
REMOTE_SETTLE = 10          # s after the last press on the remote before the backend adjusts the target
LEARN_MAX_MIN = 18.0        # °C: an answer above this is a change on the unit, not its lower limit


def regulation_of(room: dict[str, Any]) -> str:
    r = room.get("regulation")
    if r in REGULATIONS:
        return r
    if not room.get("sensor") and room.get("temp_from") != "valves" or room.get("temp_source") == "ac":
        return "ac"
    return "offset"


def half(v: float) -> float:
    """Nearest 0.5 °C, halves rounded up (like the UI; Python's round() rounds halves to even)."""
    return math.floor(v * 2 + 0.5) / 2


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def ac_limits(ac, mode: str | None = None, known: dict[str, Any] | None = None) -> tuple[float, float]:
    """Target range the unit accepts in a mode (e.g. heating 17–30 °C), within 16–30 °C.

    The firmware sends caps.min/max only over HTTP (not in the MQTT state, which has a size limit), so the range
    comes from, in this order: caps in the state (valid for the state's mode; caps.ok false = firmware defaults,
    not the unit's), the range the backend read from the module's /api/status or learned from the unit's answers
    (known[mode], RoomControl.limits), otherwise 16–30 °C."""
    st = (ac.state or {}) if ac else {}
    mode = mode or st.get("mode")
    lo = hi = None
    caps = st.get("caps")
    if isinstance(caps, dict) and caps.get("ok") is not False and mode == st.get("mode"):
        lo, hi = caps.get("min"), caps.get("max")
    k = (known or {}).get(mode) if mode else None
    if isinstance(k, dict):
        lo = lo if _num(lo) else k.get("min")
        hi = hi if _num(hi) else k.get("max")
    lo = max(TARGET_MIN, float(lo)) if _num(lo) else TARGET_MIN
    hi = min(TARGET_MAX, float(hi)) if _num(hi) else TARGET_MAX
    return (lo, hi) if hi > lo else (TARGET_MIN, TARGET_MAX)


def clamp_for(ac, t: float, mode: str | None = None, known: dict[str, Any] | None = None) -> float:
    lo, hi = ac_limits(ac, mode, known)
    return max(lo, min(hi, half(t)))


class RoomControl:
    def __init__(self, cfg: Config, reg: Registry, store: Store, units: Any, plugs=None, modules=None, presence=None,
                 sink=None) -> None:
        self.cfg, self.reg, self.store, self.units = cfg, reg, store, units
        self.presence = presence    # Presence: lower heated rooms while nobody is home
        self.away_applied: dict[str, bool] = {}
        self.plugs = plugs          # Plugins
        self.modules = modules      # Discovery (module HTTP API)
        self.phase: dict[str, dict[str, Any]] = {}      # room -> {"work": bool, "ts"} sensor thermostat
        self.sent: dict[str, dict[str, Any]] = {}       # room -> {"target", "ts"} last automatic AC target
        self.heater: dict[str, dict[str, Any]] = {}     # room -> {"on", "ts", "error"}
        self.fm_sync: dict[str, float] = {}             # ac -> last attempt
        # ac -> mode -> {"min", "max", "src": "module" | "answer", "ts"}: target range the unit accepts (N3)
        self.limits: dict[str, dict[str, Any]] = store.data.setdefault("ac_limits", {})
        for per_mode in self.limits.values():  # 0.1.63 also stored a range for "off"
            for m in [m for m in per_mode if m not in TARGET_MODES] if isinstance(per_mode, dict) else []:
                del per_mode[m]
        self.lim_try: dict[tuple[str, str], float] = {}  # (ac, mode) -> last attempt to read the range
        self._tasks: set[asyncio.Task] = set()
        self.started = time.time()
        self.remote = RemoteWatch()
        self.heat = Heating(self, sink)
        self.scheduler: Scheduler | None = None  # set in main (the current plan segment)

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
    def clamp(self, ac, t: float, mode: str | None = None) -> float:
        """t within the range the unit accepts, otherwise it would answer with another target and get it again."""
        return clamp_for(ac, t, mode, self.limits.get(ac.id) if ac else None)

    async def refresh_limits(self, ac) -> None:
        """Read the unit's target range for its current mode from the module's /api/status (caps.min/max)."""
        st = ac.state or {}
        mode, ip = st.get("mode"), (st.get("wifi") or {}).get("ip")
        if not self.modules or ac.plugin not in MODULE_PLUGINS or mode not in TARGET_MODES or not ip:
            return
        k = (self.limits.get(ac.id) or {}).get(mode) or {}
        now = time.time()
        if k.get("src") == "module" and now - float(k.get("ts") or 0) < LIMITS_MAX_AGE:
            return
        if now - self.lim_try.get((ac.id, mode), 0) < LIMITS_RETRY:
            return
        self.lim_try[(ac.id, mode)] = now
        try:
            j = (await self.modules.module_request(ip, "GET", "/api/status", timeout=5)).json()
        except Exception as e:
            log.debug("%s: rozsah teplot z modulu: %s", ac.id, e)
            return
        caps = j.get("caps") if isinstance(j, dict) else None
        if not isinstance(caps, dict) or caps.get("ok") is not True or j.get("mode") != mode:
            return  # capabilities not read from the unit yet, or the mode changed meanwhile
        lo, hi = caps.get("min"), caps.get("max")
        if not (_num(lo) and _num(hi) and hi > lo):
            return
        new = {"min": float(lo), "max": float(hi), "src": "module", "ts": now}
        if (k.get("min"), k.get("max"), k.get("src")) != (new["min"], new["max"], "module"):
            log.info("%s: klimatizace v režimu %s přijímá %.1f–%.1f °C", ac.id, mode, new["min"], new["max"])
        self.limits.setdefault(ac.id, {})[mode] = new
        self.store.save()

    def learn_limit(self, room: dict[str, Any], ac, target: float) -> float:
        """The unit answered the target we sent last with a higher one: below its lower limit, which the firmware
        enforces. Remember that limit (unless the module told it), so the same target is not sent every 2 minutes.
        Fallback for modules whose /api/status the backend cannot read."""
        last = self.sent.get(room["id"])
        st = ac.state or {}
        cur, mode = st.get("target"), st.get("mode")
        if not (last and mode in TARGET_MODES and last.get("mode") == mode and abs(float(last["target"]) - target) < 0.25
                and _num(cur) and target < float(cur) <= LEARN_MAX_MIN and ac.last_seen > last["ts"] + 2):
            return target
        k = (self.limits.get(ac.id) or {}).get(mode) or {}
        if k.get("src") != "module":
            self.limits.setdefault(ac.id, {})[mode] = {"min": float(cur), "max": k.get("max", TARGET_MAX),
                                                       "src": "answer", "ts": time.time()}
            self.store.save()
            log.info("%s: klimatizace nepřijala %.1f °C (drží %.1f °C) – v režimu %s beru %.1f °C jako minimum",
                     ac.id, target, float(cur), mode, float(cur))
        return self.clamp(ac, target, mode)

    def room_temp(self, room: dict[str, Any]) -> float | None:
        s = self.reg.sensors.get(room.get("sensor") or "")
        if s and s.temperature is not None and (s.age() or 1e9) <= self.cfg.sensor_max_age:
            return s.temperature
        if room.get("sensor"):
            return None
        if room.get("temp_from") == "valves":
            return self.heat.temp(room)
        if room.get("temp_from") == "ac" and (ac := self.ac_of(room)) and _num(ac.state.get("indoor")):
            return float(ac.state["indoor"])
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
        if d is None or a is None or not heating or room.get("remote"):  # remote used = somebody is in the room
            return d
        return min(float(d), a)

    def heating(self, room: dict[str, Any]) -> bool:
        ac = self.ac_of(room)
        return bool(room.get("heater")) or self.idle(room) is not None or bool(ac and ac.state.get("mode") == "heat")

    # --- heated: the AC is switched off so that its fan does not blow unheated air ----------------------------
    # room["idle"] = {"ac", "ts", "fan", "swing", "start"?}: the backend switched the AC off because the room is warm
    # and switches it on again. Stored, so that a restart of the backend does not leave the room without heating.
    @staticmethod
    def idle(room: dict[str, Any]) -> dict[str, Any] | None:
        i = room.get("idle")
        return i if isinstance(i, dict) and i.get("ac") == room.get("ac") else None

    @staticmethod
    def off_when_warm(room: dict[str, Any]) -> bool:
        # off by default: the unit moves its louvers at every switching, which is noisy. ("off_when_warm" of 0.1.89-0.1.93
        # is ignored on purpose, every room edit stored it as true.)
        return regulation_of(room) == "offset" and room.get("warm_off") is True

    def idle_end(self, room: dict[str, Any]) -> None:
        if room.pop("idle", None) is not None:
            self.store.save()

    async def idle_enter(self, room: dict[str, Any], ac, r: float, d: float) -> None:
        st = ac.state
        await self.units.send(room["ac"], {"power": False})
        room["idle"] = {"ac": room["ac"], "ts": time.time(), "fan": st.get("fan"), "swing": st.get("swing")}
        self.store.save()
        self.sent.pop(room["id"], None)
        log.info("%s: místnost %.1f °C, chci %.1f °C -> natopeno, klimatizace vypnuta", room["name"], r, d)

    async def tick_idle(self, room: dict[str, Any], ac, r: float | None, d: float | None) -> bool:
        """The room waits with the AC off. True = nothing more to do now."""
        i, now = self.idle(room), time.time()
        if i is None:
            room.pop("idle", None)  # the room has got another AC meanwhile
            return False
        if ac.state.get("power"):
            if not i.get("start") and now - i["ts"] < IDLE_CONFIRM:
                return True  # it has not reported yet that it is off
            self.idle_end(room)  # on again: by us, by the remote, or the command to switch off got lost
            if i.get("start") and self.off_when_warm(room):
                self.phase[room["id"]] = {"work": True, "ts": i["start"], "mode": "heat"}
            return False
        if i.get("start") and now - i["start"] < IDLE_CONFIRM:
            return True
        if d is None:
            return True
        if self.off_when_warm(room):
            if r is None:
                if now - self.started < IDLE_SENSOR_GRACE:
                    return True
            elif not i.get("start") and (d - r < HYST or now - i["ts"] < MIN_REST):
                return True
        # cold again, no fresh room temperature (better to heat by the AC's own sensor), or the function was turned off
        cmd = self.idle_wake(room, ac, r, d)
        await self.units.send(room["ac"], cmd)
        return True

    def idle_wake(self, room: dict[str, Any], ac, r: float | None, d: float) -> dict[str, Any]:
        """The command that starts the heating again."""
        i, now = room["idle"], time.time()
        shift = BOOST + GAIN * max(0.0, d - r) if r is not None and self.off_when_warm(room) else 0.0
        cmd = {"power": True, "mode": "heat", "target": self.clamp(ac, d + shift, "heat")}
        if i.get("fan") in FAN_VALUES:
            cmd["fan"] = i["fan"]
        if i.get("swing") in SWING_VALUES:
            cmd["swing"] = i["swing"]
        i["start"] = now
        self.store.save()
        self.sent[room["id"]] = {"target": cmd["target"], "ts": now, "mode": "heat"}
        log.info("%s: místnost %s °C, chci %.1f °C -> klimatizace zapnuta, %.1f °C", room["name"], r, d, cmd["target"])
        return cmd

    def idle_command(self, room: dict[str, Any], cmd: dict[str, Any], ac_cmd: dict[str, Any]) -> dict[str, Any]:
        """A command for a room that waits with the AC off: for the user the heating is on."""
        i = self.idle(room)
        if i is None:
            return ac_cmd
        if ac_cmd.get("power") is False or ac_cmd.get("mode") == "off":
            self.idle_end(room)  # switched off for good
            return ac_cmd
        if ac_cmd.get("mode") not in (None, "heat"):
            self.idle_end(room)
            return {"power": True, **{k: i[k] for k in ("fan", "swing") if i.get(k) in FAN_VALUES + SWING_VALUES}, **ac_cmd}
        for k in ("fan", "swing"):
            if k in ac_cmd:
                i[k] = ac_cmd[k]
        self.store.save()
        rest = {k: v for k, v in ac_cmd.items() if k in ("display", "display_toggle")}
        ac, r, d = self.ac_of(room), self.room_temp(room), self.effective_target(room, True)
        if any(k in cmd for k in ("target", "power", "mode")) and ac and r is not None and d is not None and d - r >= HYST:
            return {**self.idle_wake(room, ac, r, d), **rest}  # somebody wants it warmer: at once
        return rest

    def status(self, room: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"regulation": regulation_of(room)}
        eff = self.effective_target(room, self.heating(room))
        if eff is not None and eff != room.get("target"):
            out["effective_target"] = eff
        if room["id"] in self.sent:
            out["ac_target"] = self.sent[room["id"]]["target"]
        if room["id"] in self.phase:
            out["working"] = self.phase[room["id"]]["work"]
        if self.idle(room):
            out["idle"], out["working"] = True, False
        if room.get("heater"):
            out["heater"] = {**self.heater.get(room["id"], {}), **self.heat.view(room)}
        return out

    # --- commands from the UI and schedules ---------------------------------------------
    async def apply(self, room: dict[str, Any], cmd: dict[str, Any]) -> dict[str, Any]:
        """power/mode/fan/... go to the AC, target is the desired ROOM temperature, heater switches the thermostat."""
        changed, cmd = False, self.heat.commanded(room, cmd)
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
            ac_cmd = self.idle_command(room, cmd, ac_cmd)
            if "target" in cmd and regulation_of(room) != "offset" and not self.idle(room):
                ac = self.ac_of(room)
                mode = cmd.get("mode") or (ac.state.get("mode") if ac else None)
                eff = self.effective_target(room, mode == "heat")
                ac_cmd["target"] = self.clamp(ac, eff, mode) if eff is not None else None
                if ac_cmd["target"] is None:
                    del ac_cmd["target"]
            if ac_cmd:
                await self.units.send(room["ac"], ac_cmd)
        if regulation_of(room) == "offset":
            self.sent.pop(room["id"], None)  # recompute right away (also after a mode/power change)
            if "target" in cmd:
                self.phase.pop(room["id"], None)  # a new desired temperature may switch work/rest at once
            self._later(3, self.tick_room(room))
        if room.get("heater"):
            await self.tick_heater(room, force=True)
            await self.heat.tick_valves(room, force=True)
        return {"target": room.get("target"), "ac": ac_cmd}

    async def on_ac(self, ac_id: str) -> None:
        """Keep the desired target in step with the AC when it regulates by itself (remote control, module UI)."""
        ac = self.reg.acs[ac_id]
        changes, before = self.remote.observe(ac_id, ac.state or {})
        for room in self.store.rooms:
            if room.get("ac") != ac_id:
                continue
            if changes:
                self.remote_used(room, before, ac.state, changes)
            if regulation_of(room) == "offset":
                continue
            if self.presence and self.presence.away and not room.get("remote"):
                continue  # the AC carries the away temperature now, not the room's own one
            t = (self.reg.acs[ac_id].state or {}).get("target")
            if isinstance(t, (int, float)) and room.get("target") != float(t):
                room["target"] = float(t)
                self.store.save()

    # --- the unit's own remote ------------------------------------------------------------
    def remote_used(self, room: dict[str, Any], before: dict[str, Any], state: dict[str, Any], changes: dict[str, Any]) -> None:
        """Settings from the remote hold until the next plan segment; without a plan the AC is switched off after
        some hours (off_hours). A longer manual setting is only interrupted: "restore" is what it goes back to."""
        now, old, on = time.time(), room.get("remote"), bool(state.get("power"))
        if on and self.idle(room):
            before = {**before, "power": True, "mode": "heat"}  # it was only waiting for the room to cool down
            self.idle_end(room)
        hold = room.get("hold") or {}
        if Scheduler.has_plan(room):
            rem = {"ts": now, "seg": old.get("seg") if old else self.scheduler.current_key(room) if self.scheduler else None}
            if old and old.get("restore"):
                rem["restore"] = old["restore"]
            elif not old and Scheduler.held(room):
                rem["restore"] = {k: before[k] for k in ("mode", "fan", "swing") if before.get("power") and before.get(k)}
                rem["restore"]["power"] = bool(before.get("power"))
                if room.get("target") is not None:
                    rem["restore"]["target"] = room["target"]
            room["remote"] = rem
        elif not on:
            self.remote_end(room)
        else:
            room["remote"] = {"ts": now}
            hours = off_hours(self.store.data, room["ac"])
            if hold.get("remote") or not Scheduler.held(room):
                room.pop("hold", None)
                if hours:
                    room["hold"] = {"until": now + hours * 3600, "minutes": hours * 60, "remote": True}
        t = changes.get("target")
        if on and _num(t) and state.get("mode") in TARGET_MODES and TARGET_MIN <= t <= TARGET_MAX:
            room["target"] = half(float(t))
        self.store.save()
        log.info("%s: změna mimo backend (ovladač): %s", room["name"], ", ".join(f"{k}={v}" for k, v in changes.items()))
        if on and regulation_of(room) == "offset":
            self.sent.pop(room["id"], None)
            if "target" in changes or "mode" in changes:
                self.phase.pop(room["id"], None)
            self._later(REMOTE_SETTLE + 1, self.tick_room(room))

    def remote_end(self, room: dict[str, Any]) -> None:
        room.pop("remote", None)
        if (room.get("hold") or {}).get("remote"):
            room.pop("hold")

    def app_used(self, room: dict[str, Any]) -> None:
        """Changed in the app: without a plan nothing switches it off any more, and a permanent manual setting is
        now what was set in the app, not the one from before the remote."""
        rem = room.get("remote")
        if rem and (rem.get("restore") or not Scheduler.has_plan(room)):
            self.remote_end(room)
            self.store.save()

    # --- regulation by the room sensor ---------------------------------------------------
    async def tick_room(self, room: dict[str, Any]) -> None:
        if regulation_of(room) != "offset" and not room.get("idle"):
            return
        ac = self.ac_of(room)
        if not ac:
            return
        if time.time() - (room.get("remote") or {}).get("ts", 0) < REMOTE_SETTLE:
            return  # somebody may still be pressing buttons
        st = ac.state
        if room.get("target") is None and isinstance(st.get("target"), (int, float)):
            room["target"] = float(st["target"])  # first start: take over the AC's current target
            self.store.save()
        r, d = self.room_temp(room), self.effective_target(room, self.idle(room) is not None or st.get("mode") == "heat")
        if room.get("idle") and await self.tick_idle(room, ac, r, d) or regulation_of(room) != "offset":
            return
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
            want = self.learn_limit(room, ac, self.clamp(ac, d, mode))
            if isinstance(cur, (int, float)) and abs(float(cur) - want) >= 0.5 and (not last or time.time() - last["ts"] >= MIN_RESEND):
                await self.units.send(room["ac"], {"target": want})
                self.sent[room["id"]] = {"target": want, "ts": time.time(), "mode": mode}
            return
        heat = mode == "heat"
        missing = (d - r) if heat else (r - d)   # > 0: the room still needs heating/cooling
        now = time.time()
        ph = self.phase.get(room["id"])
        if ph is None or ph.get("mode") != mode:
            ph = {"work": missing > (-HYST if heat and self.off_when_warm(room) else 0), "ts": now, "mode": mode}
        elif ph["work"] and missing <= -HYST and now - ph["ts"] >= MIN_WORK:
            ph = {"work": False, "ts": now, "mode": mode}
        elif not ph["work"] and missing >= HYST and now - ph["ts"] >= MIN_REST:
            ph = {"work": True, "ts": now, "mode": mode}
        switched = self.phase.get(room["id"]) is not ph
        self.phase[room["id"]] = ph
        if heat and not ph["work"] and self.off_when_warm(room):
            await self.idle_enter(room, ac, r, d)
            return
        if ph["work"]:
            shift = BOOST + GAIN * max(0.0, missing)
            target = d + shift if heat else d - shift
        else:
            target = d - SETBACK if heat else d + SETBACK
        # within what the unit accepts, otherwise it would answer with another target and get this one forever
        target = self.learn_limit(room, ac, self.clamp(ac, target, mode))
        last = self.sent.get(room["id"])
        cur = st.get("target")
        if isinstance(cur, (int, float)) and abs(float(cur) - target) < 0.5:
            self.sent[room["id"]] = {"target": target, "ts": last["ts"] if last else now, "mode": mode}
            return
        if last and not switched and now - last["ts"] < MIN_RESEND:
            return
        await self.units.send(room["ac"], {"target": target})
        self.sent[room["id"]] = {"target": target, "ts": now, "mode": mode}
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
        away = self.presence.away and not room.get("remote")
        applied = self.away_applied.get(room["id"])
        if applied == away or (applied is None and not away):
            self.away_applied[room["id"]] = away
            return
        want = self.effective_target(room, True)
        if want is not None:
            want = self.clamp(ac, want, "heat")
        cur = ac.state.get("target")
        if want is not None and (not isinstance(cur, (int, float)) or abs(float(cur) - want) >= 0.5):
            await self.units.send(room["ac"], {"target": want})
            log.info("%s: %s -> cílová teplota %.1f °C", room["name"], "nikdo doma" if away else "někdo doma", want)
        self.away_applied[room["id"]] = away

    async def sync_followme(self, room: dict[str, Any]) -> None:
        """Turn the module's Follow Me setting on exactly for rooms regulated by IR Follow Me."""
        ac = self.ac_of(room)
        if not ac or not self.modules or ac.plugin not in MODULE_PLUGINS:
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
        ref = (h or {}).get("device")
        if not ref or not self.plugs:
            return
        st = self.heater.setdefault(room["id"], {"on": None, "ts": 0.0, "error": None})
        r, d = self.room_temp(room), self.effective_target(room, True)
        enabled = "plug" in self.heat.active(room)
        if not enabled or d is None:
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
        if not enabled and st["on"] is False and not force:
            return  # thermostat off: switched off once, a manual switch-on elsewhere is left alone
        # the plug's own auto-off has just switched it off while it should heat: on again right away
        expired = bool(want and st["on"] and st.get("off_at") and now >= st["off_at"])
        if st["on"] == want and not force and not expired and now - st["ts"] < HEATER_REASSERT:
            return
        if st["on"] is not None and st["on"] != want and not force and now - st["ts"] < HEATER_MIN_SWITCH:
            return
        try:
            # with the thermostat on, the plug switches itself off after HEATER_AUTO_OFF minutes unless renewed;
            # with the thermostat off, a manual switch-on elsewhere stays on
            res = await self.plugs.set(ref, want, HEATER_AUTO_OFF if enabled else None) or {}
            if st["on"] != want:
                log.info("%s: topení %s (místnost %s °C, chci %s °C)", room["name"], "ZAP" if want else "VYP", r, d)
            if res.get("auto_off") is False and st.get("auto_off") is not False:
                log.warning("%s: zásuvka %s neumí automatické vypnutí – bez backendu by zůstala zapnutá", room["name"], ref)
            remain = res.get("remain")
            st.update(on=want, ts=now, error=None, auto_off=res.get("auto_off"),
                      off_at=now + remain + 5 if want and remain else None)
        except Exception as e:
            st.update(error=str(e) or type(e).__name__, ts=now)
            log.warning("%s: zásuvka %s: %s", room["name"], ref, e)

    async def loop(self) -> None:
        while True:
            async def one(room: dict[str, Any]) -> None:
                try:
                    ac = self.ac_of(room)
                    if ac:
                        await self.refresh_limits(ac)
                    await self.heat.tick_help(room)
                    await self.tick_room(room)
                    await self.tick_away(room)
                    await self.sync_followme(room)
                    await self.tick_heater(room)
                    await self.heat.tick_valves(room)
                except Exception:
                    log.exception("control %s", room.get("id"))
            # rooms in parallel: a slow or unreachable heater plug does not delay the others
            await asyncio.gather(*(one(r) for r in list(self.store.rooms)))
            await asyncio.sleep(30)
