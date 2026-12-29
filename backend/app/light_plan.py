"""Lights in plans: light tile["schedule"] = [{id, enabled, days: [0..6], from, to, when: "always" | "home" | "away",
brightness: 1–100 or None, temp: K or None}], from / to = {"at": "time", "time": "HH:MM"} or
{"at": "sunrise" | "sunset", "offset": minutes}.

Only the beginning and the end of a segment do something, so a manual change (the app, a remote, a wall switch) holds until
the next one. The app can also say how long it holds: tile["hold"] = {"until": s, "minutes": n, "set": s} or {"forever": True}.
Meanwhile the plan does nothing; then the lights are as the plan wants them now, or off when the tile has no plan.

"home": the lights go off also when everybody leaves and on when somebody comes back. "away": they stay on until the end when
somebody comes meanwhile, nobody should be left in the dark."""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .automation import Scheduler
from .motion import Motion, sun_altitude
from .plugin_devices import PluginDevices, PluginError
from .plugins import Plugins
from .presence import Presence
from .store import Store, new_id

log = logging.getLogger("lights")
TICK = 5
RETRY = 60          # s, a light that did not answer
OFF_RETRY = 1800    # s, later a light with the power back is not turned off: somebody has just turned it on
HORIZON = -0.833
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_OFFSET = 180
SETTLE = 30         # s after setting the time, a light may still report the old state


def sun_event(day: date, tz: Any, lat: float, lon: float, rising: bool) -> datetime | None:
    """Sunrise or sunset of the local day, None = there is none (polar day and night)."""
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=tz).timestamp()
    up, down = noon, noon + (-43200 if rising else 43200)
    if sun_altitude(up, lat, lon) < HORIZON or sun_altitude(down, lat, lon) >= HORIZON:
        return None
    while abs(up - down) > 15:
        mid = (up + down) / 2
        if sun_altitude(mid, lat, lon) >= HORIZON:
            up = mid
        else:
            down = mid
    return datetime.fromtimestamp(up, tz)


def next_day(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Does the end belong to the day after the beginning? Decided by the kind of both, not by today's sun: "from sunset to
    21:00" must not last until the next evening in June, when the sun sets after 21:00."""
    if a["at"] == "time":
        t = a["time"]
        return b["time"] <= t if b["at"] == "time" else t >= ("12:00" if b["at"] == "sunrise" else "22:00")
    if b["at"] == "time":
        return b["time"] < ("04:00" if a["at"] == "sunrise" else "12:00")
    return a["at"] == "sunset" and b["at"] == "sunrise"


def _edge(e: Any) -> dict[str, Any]:
    if isinstance(e, dict) and e.get("at") == "time" and TIME_RE.match(str(e.get("time") or "")):
        return {"at": "time", "time": e["time"]}
    if isinstance(e, dict) and e.get("at") in ("sunrise", "sunset"):
        off = e.get("offset", 0)
        if isinstance(off, int) and not isinstance(off, bool) and abs(off) <= MAX_OFFSET:
            return {"at": e["at"], "offset": off}
    raise ValueError("Zadej začátek a konec úseku")


def validate(entries: Any, tile: dict[str, Any], located: bool) -> list[dict[str, Any]]:
    if not isinstance(entries, list) or len(entries) > 20 or not all(isinstance(e, dict) for e in entries):
        raise ValueError("Plán světel musí být seznam (max. 20 úseků)")
    out: list[dict[str, Any]] = []
    ids: set[str] = set()
    for e in entries:
        a, b, days, when = _edge(e.get("from")), _edge(e.get("to")), e.get("days"), e.get("when", "always")
        if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
            raise ValueError("Každý úsek musí mít aspoň jeden den")
        if when not in ("always", "home", "away"):
            raise ValueError("Neplatná podmínka úseku")
        if a == b or a["at"] == b["at"] != "time" and b["offset"] <= a["offset"]:
            raise ValueError("Konec úseku musí být po začátku")
        if not located and "time" not in (a["at"], b["at"]) or not located and a["at"] != b["at"]:
            raise ValueError("Pro východ a západ slunce nejdřív nastav polohu domu")
        eid = str(e.get("id") or new_id())[:40]
        if eid in ids:
            eid = new_id()
        ids.add(eid)
        x = {"id": eid, "enabled": bool(e.get("enabled", True)), "days": sorted(set(days)), "from": a, "to": b, "when": when}
        for k, lo, hi in (("brightness", 1, 100), ("temp", tile["temp_min"], tile["temp_max"])):
            v = e.get(k)
            if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi):
                raise ValueError(f"Hodnota musí být {lo}–{hi}")
            x[k] = v
        out.append(x)
    return out


class LightPlan:
    def __init__(self, store: Store, sink: PluginDevices, plugins: Plugins, presence: Presence, scheduler: Scheduler,
                 motion: Motion, location: Callable[[], dict[str, Any] | None]) -> None:
        self.store, self.sink, self.plugins, self.presence, self.scheduler = store, sink, plugins, presence, scheduler
        self.motion, self.location = motion, location
        self.todo: dict[str, dict[str, Any]] = {}  # light -> {cmd, at, until}: what it has not taken yet
        self.sun_cache: dict[tuple, datetime | None] = {}
        self.lock = asyncio.Lock()

    # --- time -------------------------------------------------------------------------------
    def sun(self, day: date, at: str) -> datetime | None:
        loc = self.location()
        if not loc:
            return None
        key = (day, at, loc["lat"], loc["lon"])
        if key not in self.sun_cache:
            if len(self.sun_cache) > 50:
                self.sun_cache.clear()
            self.sun_cache[key] = sun_event(day, self.scheduler.now().tzinfo, float(loc["lat"]), float(loc["lon"]), at == "sunrise")
        return self.sun_cache[key]

    def sun_today(self) -> dict[str, str] | None:
        out = {k: self.sun(self.scheduler.now().date(), k) for k in ("sunrise", "sunset")}
        return {k: v.strftime("%H:%M") for k, v in out.items() if v} or None

    def _moment(self, day: date, e: dict[str, Any], tz: Any) -> datetime | None:
        if e["at"] == "time":
            return datetime(day.year, day.month, day.day, int(e["time"][:2]), int(e["time"][3:]), tzinfo=tz)
        t = self.sun(day, e["at"])
        return t and (t.astimezone(timezone.utc) + timedelta(minutes=e["offset"])).astimezone(tz)

    def active(self, schedule: list[dict[str, Any]], now: datetime, current: str | None) -> tuple[str, dict[str, Any]] | None:
        """(key, segment) that applies now, of overlapping ones the one that began last."""
        best, begun = None, None
        for ago in (1, 0):
            day = (now - timedelta(days=ago)).date()
            for e in schedule:
                if not e["enabled"] or day.weekday() not in e["days"]:
                    continue
                start = self._moment(day, e["from"], now.tzinfo)
                end = self._moment(day + timedelta(days=next_day(e["from"], e["to"])), e["to"], now.tzinfo)
                if not start or not end or not start.timestamp() <= now.timestamp() < end.timestamp():
                    continue
                key = f"{e['id']}|{day}|{e['brightness']}|{e['temp']}"
                if e["when"] != "always":
                    out = self.presence.all_out(now.timestamp())
                    running = (current or "").startswith(f"{e['id']}|{day}|")
                    if e["when"] == "home" and out or e["when"] == "away" and not out and not running:
                        continue
                if begun is None or start >= begun:
                    best, begun = (key, e), start
        return best

    def edges(self, t: dict[str, Any], now: datetime | None = None) -> list[float]:
        """When the plan does something in the next 24 hours, or at least the nearest time within a week."""
        now = now or self.scheduler.now()
        found = set()
        for ahead in range(-1, 9):
            day = (now + timedelta(days=ahead)).date()
            for e in t.get("schedule") or []:
                if e["enabled"] and day.weekday() in e["days"]:
                    a, b = self._moment(day, e["from"], now.tzinfo), \
                        self._moment(day + timedelta(days=next_day(e["from"], e["to"])), e["to"], now.tzinfo)
                    if a and b and a.timestamp() < b.timestamp():
                        found |= {x.timestamp() for x in (a, b) if x.timestamp() > now.timestamp()}
        out = sorted(found)
        return [x for x in out if x <= now.timestamp() + 86400] or out[:1]

    # --- how long a manual change holds -----------------------------------------------------
    @staticmethod
    def planned(t: dict[str, Any]) -> bool:
        return any(e["enabled"] for e in t.get("schedule") or [])

    def view(self, t: dict[str, Any]) -> dict[str, Any]:
        h = t.get("hold") or {}
        return {"edges": self.edges(t), "plan": {"has_plan": self.planned(t), "hold": {
            "forever": True} if h.get("forever") else {"until": h["until"], "minutes": h["minutes"]} if h else None}}

    def hold(self, t: dict[str, Any], minutes: int | None, forever: bool = False) -> None:
        """None = until the next beginning or end in the plan, as without the setting."""
        t.pop("hold", None)
        if forever and self.planned(t):
            t["hold"] = {"forever": True}
        elif minutes:
            now = self.scheduler.now().timestamp()
            t["hold"] = {"until": now + minutes * 60, "minutes": minutes, "set": now}
        self.store.save()

    async def resume(self, t: dict[str, Any]) -> None:
        if t.get("hold"):
            t["hold"] = {"until": 0, "minutes": 0, "set": 0}
            await self.tick()

    def _held(self, t: dict[str, Any], ts: float) -> bool | None:
        """None = the time is over: the plan applies again"""
        h = t["hold"]
        if self.planned(t):
            return True if h.get("forever") or h["until"] > ts else None
        if h.get("forever"):  # the plan was deleted meanwhile
            return False
        if h["until"] <= ts:
            return None
        # turned off by hand: the time is not for the next turning on
        v = self.sink.light_tile(t)
        return not (v.get("online") and v.get("on") is False and ts - h["set"] > SETTLE)

    # --- switching --------------------------------------------------------------------------
    def manual(self, ids: list[str]) -> None:
        """A command from the app or a remote: what the plan has not managed to send is not sent any more."""
        for i in ids:
            self.todo.pop(i, None)

    async def tick(self, now: datetime | None = None) -> None:
        async with self.lock:  # also called when a plan is saved
            now = now or self.scheduler.now()
            state: dict[str, str] = self.store.data.setdefault("light_plan_on", {})  # tile -> key; a restart changes nothing
            tiles = self.store.data.get("light_tiles", [])
            changed = False
            for gone in set(state) - {t["id"] for t in tiles}:
                del state[gone]
                changed = True
            for t in tiles:
                was, over = state.get(t["id"]), False
                if t.get("hold"):
                    held = self._held(t, now.timestamp())
                    if held:
                        continue
                    del t["hold"]
                    changed, over = True, held is None
                if not over and not was and not t.get("schedule"):
                    continue
                seg = self.active(t.get("schedule") or [], now, was)
                if not over and (seg[0] if seg else None) == was:
                    continue
                if seg:
                    state[t["id"]] = seg[0]
                else:
                    state.pop(t["id"], None)
                changed = True
                self._ask(t, seg[1] if seg else None, now)
            if changed:
                self.store.save()
            await self._send(now.timestamp())

    def _ask(self, t: dict[str, Any], e: dict[str, Any] | None, now: datetime) -> None:
        lights = self.sink.light_tile(t)["lights"]
        self.motion.manual([x["id"] for x in lights])  # from now on not the motion's to turn off
        for x in lights:
            cmd: dict[str, Any] = {"on": e is not None}
            if e and e["brightness"] and x["can"]["brightness"]:
                cmd["brightness"] = e["brightness"]
            if e and e["temp"] and x["can"]["temp"]:
                cmd["temp"] = max(x["temp_min"], min(x["temp_max"], e["temp"]))
            self.todo[x["id"]] = {"cmd": cmd, "at": 0.0, "until": None if e else now.timestamp() + OFF_RETRY, "told": False}
        log.info("%s: podle plánu %s", t["name"], "rozsvítit" if e else "zhasnout")
        self.scheduler.last_runs.insert(0, {"time": now.strftime("%Y-%m-%d %H:%M"), "room": t["name"],
                                            "action": {"text": "rozsvítit" if e else "zhasnout"}, "result": "ok"})
        del self.scheduler.last_runs[20:]

    async def _send(self, ts: float) -> None:
        async def one(did: str, job: dict[str, Any]) -> None:
            d = self.plugins.device(did)
            if d and not (job["until"] and ts > job["until"]):
                job["at"] = ts + RETRY
                try:
                    await self.plugins.set_light(d, job["cmd"])
                except Exception as e:
                    if not job["told"]:
                        job["told"] = True
                        log.warning("Plán, %s: %s", d["name"], e if isinstance(e, PluginError) else repr(e))
                    return
            if self.todo.get(did) is job:
                del self.todo[did]
        await asyncio.gather(*(one(i, j) for i, j in list(self.todo.items()) if j["at"] <= ts))

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            try:
                await self.tick()
            except Exception:
                log.exception("Plán světel")
