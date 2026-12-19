"""Follow Me forwarding and weekly schedules."""
import asyncio
import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import Config
from .mqtt_service import MqttService
from .registry import Registry
from .store import Store, new_id

log = logging.getLogger("automation")

CONTROL_KEYS = {"power", "mode", "target", "fan", "swing", "preset", "display_toggle"}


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
    """Keep only keys the SLWF firmware understands."""
    return {k: v for k, v in cmd.items() if k in CONTROL_KEYS and v is not None}


class FollowMe:
    """Sends the room sensor temperature to the AC (<base>/followme) on every change and periodically."""

    def __init__(self, cfg: Config, reg: Registry, store: Store, mqtt: MqttService) -> None:
        self.cfg, self.reg, self.store, self.mqtt = cfg, reg, store, mqtt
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
            await self.mqtt.publish(f"{room['ac']}/followme", f"{value}")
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

    def __init__(self, cfg: Config, store: Store, mqtt: MqttService, apply=None) -> None:
        self.cfg, self.store, self.mqtt = cfg, store, mqtt
        self.apply = apply  # async (room, cmd) -> Any; target = desired room temperature
        self.tz = ZoneInfo(cfg.timezone)
        self.fired: set[str] = set()
        self.last_runs: list[dict[str, Any]] = []

    def now(self) -> datetime:
        return datetime.now(self.tz)

    async def tick(self, now: datetime | None = None) -> list[str]:
        now = now or self.now()
        hhmm = now.strftime("%H:%M")
        stamp = now.strftime("%Y-%m-%d ") + hhmm
        done = []
        for room in self.store.rooms:
            if not room.get("ac") and not room.get("heater"):
                continue
            for entry in room.get("schedule", []):
                if not entry.get("enabled", True) or entry.get("time") != hhmm:
                    continue
                if now.weekday() not in entry.get("days", []):
                    continue
                key = f"{stamp}/{room['id']}/{entry.get('id')}"
                if key in self.fired:
                    continue
                self.fired.add(key)
                action = entry.get("action", {})
                cmd = clean_control(action)
                if "heater" in action:
                    cmd["heater"] = bool(action["heater"])
                if not cmd:
                    continue
                try:
                    if self.apply:
                        await self.apply(room, cmd)
                    else:
                        await self.mqtt.publish(f"{room['ac']}/set", cmd)
                    result = "ok"
                except RuntimeError as e:
                    result = str(e)
                log.info("Schedule %s %s -> %s: %s", room["name"], hhmm, cmd, result)
                self.last_runs.insert(0, {"time": stamp, "room": room["name"], "action": cmd, "result": result})
                del self.last_runs[20:]
                done.append(key)
        # forget keys from previous days
        today = now.strftime("%Y-%m-%d")
        self.fired = {k for k in self.fired if k.startswith(today)}
        return done

    async def loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Scheduler tick")
            await asyncio.sleep(20)
