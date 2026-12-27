"""Follow Me forwarding and weekly schedules."""
import asyncio
import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import Config
from .registry import Registry
from .store import Store, new_id

log = logging.getLogger("automation")

CONTROL_KEYS = {"power", "mode", "target", "fan", "swing", "preset", "display", "display_toggle"}


def schedule_with_ends(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plans from before 0.1.31 had only a start time. Each entry becomes a segment lasting until the next start with
    the same days (the last one until 24:00), and the night before the first start gets the last entry's action –
    which is what was in effect anyway, so behaviour does not change."""
    if all(e.get("end") for e in entries):
        return entries
    out: list[dict[str, Any]] = []
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for e in entries:
        groups.setdefault(tuple(e.get("days", [])), []).append(e)
    for days, items in groups.items():
        items = sorted(items, key=lambda x: x.get("time", ""))
        for i, e in enumerate(items):
            out.append({**e, "end": e.get("end") or (items[i + 1]["time"] if i + 1 < len(items) else "24:00")})
        if items and items[0].get("time", "00:00") != "00:00":
            last = items[-1]
            out.append({"id": new_id(), "enabled": last.get("enabled", True), "days": list(days), "time": "00:00",
                        "end": items[0]["time"], "action": dict(last.get("action", {}))})
    return sorted(out, key=lambda x: (x.get("days", [0])[:1], x["time"]))


def clean_control(cmd: dict[str, Any]) -> dict[str, Any]:
    """Keep only what a command for an air conditioner may contain."""
    return {k: v for k, v in cmd.items() if k in CONTROL_KEYS and v is not None}


class FollowMe:
    """Sends the room sensor temperature to the AC on every change and periodically."""

    def __init__(self, cfg: Config, reg: Registry, store: Store, units: Any) -> None:
        self.cfg, self.reg, self.store, self.units = cfg, reg, store  , units
        self.sent: dict[str, dict[str, Any]] = {}  # room id -> {"value", "ts"}

    async def on_sensor(self, sensor: str) -> None:
        for room in self.store.rooms_with_sensor(sensor):
            await self.send(room)

    async def send(self, room: dict[str, Any]) -> bool:
        from .control import regulation_of  # local import: control imports this module

        if not (regulation_of(room) == "ir" and room.get("ac") and room.get("sensor")):
            return False
        s = self.reg.sensors.get(room["sensor"])
        if not s or s.temperature is None or (s.age() or 1e9) > self.cfg.sensor_max_age:
            return False
        value = round(s.temperature, 1)
        try:
            await self.units.followme(room["ac"], value)
        except RuntimeError:
            return False
        self.sent[room["id"]] = {"value": value, "ts": time.time()}
        return True

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.followme_interval)
            for room in list(self.store.rooms):
                try:
                    await self.send(room)
                except Exception:
                    log.exception("Follow Me for room %s", room.get("id"))

    def status(self, room_id: str) -> dict[str, Any] | None:
        s = self.sent.get(room_id)
        return {"value": s["value"], "age": round(time.time() - s["ts"])} if s else None


class Scheduler:
    """Weekly programs: room["schedule"] = [{id, enabled, days:[0..6], time:"HH:MM", end:"HH:MM"|"24:00", action:{...}}].

    Segments cover the day; the action is applied at the start of a segment ("time") and holds until the next
    segment starts, so a manual change lasts until then. "end" is what the UI uses to keep the day covered."""

    def __init__(self, cfg: Config, store: Store, units: Any, apply=None, reg: Registry | None = None) -> None:
        self.cfg, self.store, self.units, self.reg = cfg, store, units, reg
        self.apply = apply  # async (room, cmd) -> Any; target = desired room temperature
        self.tz = ZoneInfo(cfg.timezone)
        self.retry_at: dict[str, float] = {}
        self.last_runs: list[dict[str, Any]] = []
        self.lock = asyncio.Lock()

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # --- manual hold: a manual change can last 30 min … hours, until the next segment, or until resumed --------
    @staticmethod
    def held(room: dict[str, Any], ts: float | None = None) -> bool:
        h = room.get("hold") or {}
        return bool(h.get("forever")) or (h.get("until") or 0) > (ts or time.time())

    @staticmethod
    def has_plan(room: dict[str, Any]) -> bool:
        return any(e.get("enabled", True) and e.get("days") for e in room.get("schedule") or [])

    def current_key(self, room: dict[str, Any], now: datetime | None = None) -> str | None:
        now = now or self.now()
        seg = self.active_segment(room, now)
        return self.seg_key(seg, now) if seg else None

    def active_segment(self, room: dict[str, Any], now: datetime | None = None) -> dict[str, Any] | None:
        now = now or self.now()
        hhmm = now.strftime("%H:%M")
        for e in room.get("schedule", []):
            if e.get("enabled", True) and now.weekday() in e.get("days", []) and e.get("time", "") <= hhmm < (e.get("end") or "24:00"):
                return e
        return None

    def next_start(self, room: dict[str, Any], now: datetime | None = None) -> str | None:
        """Start of the next segment today ("HH:MM") or tomorrow ("zítra HH:MM")."""
        now = now or self.now()
        hhmm = now.strftime("%H:%M")
        today = sorted(e["time"] for e in room.get("schedule", [])
                       if e.get("enabled", True) and now.weekday() in e.get("days", []) and e["time"] > hhmm)
        if today:
            return today[0]
        tw = (now.weekday() + 1) % 7
        tomorrow = sorted(e["time"] for e in room.get("schedule", []) if e.get("enabled", True) and tw in e.get("days", []))
        return f"zítra {tomorrow[0]}" if tomorrow else None

    async def run_action(self, room: dict[str, Any], action: dict[str, Any], label: str, stamp: str) -> str:
        cmd = clean_control(action)
        if "heater" in action:
            cmd["heater"] = bool(action["heater"])
        if not cmd:
            return "nic"
        try:
            if self.apply:
                await self.apply(room, cmd)
            else:
                await self.units.send(room["ac"], cmd)
            result = "ok"
        except RuntimeError as e:
            result = str(e)
        log.info("Schedule %s %s -> %s: %s", room["name"], label, cmd, result)
        self.last_runs.insert(0, {"time": stamp, "room": room["name"], "action": cmd, "result": result})
        del self.last_runs[20:]
        return result

    async def resume(self, room: dict[str, Any], now: datetime | None = None) -> str | None:
        """Back to the plan: clear the hold and apply the segment that is active now."""
        room.pop("hold", None)
        room.pop("remote", None)
        self.store.save()
        now = now or self.now()
        if not self.has_plan(room):  # no plan = the plan is "off": the manual time is over, switch off
            off: dict[str, Any] = {}
            if room.get("ac"):
                off["power"] = False
            if room.get("heater"):
                off["heater"] = False
            return await self.run_action(room, off, "ruční čas vypršel", now.strftime("%Y-%m-%d %H:%M")) if off else None
        seg = self.active_segment(room, now)
        if not seg:
            return None
        room["plan_applied"] = self.seg_key(seg, now)
        return await self.run_action(room, seg.get("action", {}), f"obnovení plánu ({seg['time']}–{seg.get('end')})",
                                     now.strftime("%Y-%m-%d %H:%M"))

    @staticmethod
    def seg_key(seg: dict[str, Any], now: datetime) -> str:
        return f"{now.strftime('%Y-%m-%d')}|{seg.get('id')}|{seg.get('time')}"

    def ac_online(self, room: dict[str, Any]) -> bool:
        if not room.get("ac") or not self.reg:
            return True
        ac = self.reg.acs.get(room["ac"])
        return bool(ac and (ac.online if ac.online is not None else ac.last_seen))

    async def edited(self, room: dict[str, Any], before: dict[str, Any] | None, now: datetime | None = None) -> None:
        """The plan was saved; before = the segment that was active in the old one. When the running segment now asks for
        something else, it is applied at once; a change of other segments leaves a manual setting alone."""
        now = now or self.now()
        async with self.lock:  # a tick in progress would mark the segment as applied with the old values
            seg = self.active_segment(room, now)
            if not seg or self.held(room, now.timestamp()) or (before and before.get("action") == seg.get("action")):
                return
            room.pop("plan_applied", None)
            self.retry_at.pop(room["id"], None)
            self.store.save()
        await self.tick(now)

    async def tick(self, now: datetime | None = None) -> list[str]:
        async with self.lock:
            return await self._tick(now)

    async def _tick(self, now: datetime | None = None) -> list[str]:
        """Level-triggered: the segment that should be active now is applied once – also when its start minute was
        missed (backend restart, MQTT down, module restarting, daylight saving). The applied segment is remembered in
        the room ("plan_applied"), so a manual change holds until the next segment, also across restarts."""
        now = now or self.now()
        stamp = now.strftime("%Y-%m-%d %H:%M")
        done = []
        for room in self.store.rooms:
            if not room.get("ac") and not room.get("heater"):
                continue
            h = room.get("hold")
            if h and not h.get("forever") and (h.get("until") or 0) <= now.timestamp():
                log.info("%s: ruční nastavení vypršelo, zpět na plán", room["name"])
                await self.resume(room, now)
                continue
            seg = self.active_segment(room, now)
            if not seg:
                continue
            key = self.seg_key(seg, now)
            if room.get("plan_applied") == key:
                continue
            rem = room.get("remote")
            if self.held(room, now.timestamp()):
                if rem and rem.get("seg") != key:  # the remote only interrupted a longer manual setting: back to it
                    if not self.ac_online(room) or self.retry_at.get(room["id"], 0) > now.timestamp():
                        continue
                    room.pop("remote")
                    back = rem.get("restore")
                    if back and await self.run_action(room, back, "konec změny z ovladače", stamp) not in ("ok", "nic"):
                        room["remote"] = rem
                        self.retry_at[room["id"]] = now.timestamp() + 60
                        continue
                    self.store.save()
                if room.get("plan_skipped") != key:
                    room["plan_skipped"] = key
                    self.last_runs.insert(0, {"time": stamp, "room": room["name"], "action": seg.get("action", {}),
                                              "result": "přeskočeno – ruční nastavení"})
                    del self.last_runs[20:]
                continue
            if not self.ac_online(room) or self.retry_at.get(room["id"], 0) > now.timestamp():
                continue  # the module is offline/restarting: apply when it is back
            room.pop("remote", None)  # before the action: the away temperature may apply again
            result = await self.run_action(room, seg.get("action", {}), f"úsek {seg.get('time')}–{seg.get('end')}", stamp)
            if result in ("ok", "nic"):
                room["plan_applied"] = key
                self.store.save()
                done.append(key)
            else:
                if rem:
                    room["remote"] = rem
                self.retry_at[room["id"]] = now.timestamp() + 60
        return done

    async def loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Scheduler tick")
            await asyncio.sleep(20)
