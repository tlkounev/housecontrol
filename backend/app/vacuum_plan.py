"""Planned cleaning: device["schedule"] = [{id, enabled, days: [0..6], time: "HH:MM", when: "always" | "away",
end: "HH:MM" | "24:00" (only "away"), suction, mop}], the last two are values offered by the plugin or None = as it is.

"always" starts at the time (up to LATE minutes later when the vacuum cleaner or the backend was not available),
"away" once a day between time and end, as soon as nobody is home. A started cleaning is always finished."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from .automation import Scheduler
from .plugin_devices import PluginDevices, PluginError
from .plugins import Plugins
from .presence import Presence
from .store import Store

log = logging.getLogger("vacuum")
LATE = 30           # min
RETRY = 60          # s
BATTERY = 20        # %, with less it would not start or would not get far
TICK = 20


class VacuumPlan:
    def __init__(self, store: Store, sink: PluginDevices, plugins: Plugins, presence: Presence, scheduler: Scheduler) -> None:
        self.store, self.sink, self.plugins, self.presence, self.scheduler = store, sink, plugins, presence, scheduler
        self.gone_since: float | None = None
        self.retry_at: dict[str, float] = {}
        self.failed: dict[str, str] = {}  # run -> why it has not started yet, logged once

    def nobody_near(self, now: float) -> bool:
        """Everybody is out for at least the delay set for the absence, so a phone that jumps does not start it."""
        if not self.presence.everybody_far(now):
            self.gone_since = None
            return False
        if self.gone_since is None:
            self.gone_since = now
        return now - self.gone_since >= self.presence.delay()

    async def tick(self, now: datetime | None = None) -> None:
        now = now or self.scheduler.now()
        ts, day, minute = now.timestamp(), now.strftime("%Y-%m-%d"), now.hour * 60 + now.minute
        near = not self.nobody_near(ts)
        for d in list(self.plugins.devices):
            if d["kind"] != "vacuum":
                continue
            done = d.setdefault("plan_done", {})
            for e in d.get("schedule") or []:
                if not e["enabled"] or now.weekday() not in e["days"] or done.get(e["id"]) == day:
                    continue
                start = _minutes(e["time"])
                away = e["when"] == "away"
                end = _minutes(e["end"]) if away else start + LATE
                run = f"{d['id']}|{e['id']}|{day}"
                if minute < start:
                    continue
                if minute >= end:
                    why = self.failed.pop(run, None)
                    if why:
                        done[e["id"]] = day
                        self.store.save()
                        self._note(now, d, e, f"vynecháno – {why}")
                    continue
                if away and near or self.retry_at.get(run, 0) > ts:
                    continue
                why = await self._start(d, e)
                if why:
                    self.retry_at[run] = ts + RETRY
                    if self.failed.get(run) != why:
                        log.info("%s: plánovaný úklid zatím nejde spustit: %s", d["name"], why)
                    self.failed[run] = why
                    continue
                self.failed.pop(run, None)
                self.retry_at.pop(run, None)
                done[e["id"]] = day
                self.store.save()
                self._note(now, d, e, "ok")

    async def _start(self, d: dict[str, Any], e: dict[str, Any]) -> str | None:
        """None = it cleans, otherwise why not."""
        v = self.sink.vacuum_view(d)
        if not v["online"]:
            return "vysavač není dostupný"
        if v["state"] == "cleaning":
            return None
        if v["error"] or v["state"] == "error":
            return v["error"] or "porucha"
        if v["battery"] is not None and v["battery"] < BATTERY:
            return "slabá baterie"
        try:
            await self.plugins.set_vacuum(d, {**{k: e[k] for k in ("suction", "mop") if e.get(k)}, "action": "start"})
        except PluginError as x:
            return str(x)
        except Exception as x:
            log.exception("%s", d["name"])
            return type(x).__name__
        return None

    def _note(self, now: datetime, d: dict[str, Any], e: dict[str, Any], result: str) -> None:
        log.info("%s: plánovaný úklid %s: %s", d["name"], e["time"], result)
        self.scheduler.last_runs.insert(0, {"time": now.strftime("%Y-%m-%d %H:%M"), "room": d["name"],
                                            "action": {"text": f"úklid {e['time']}"}, "result": result})
        del self.scheduler.last_runs[20:]

    async def loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Plán vysavače")
            await asyncio.sleep(TICK)


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def clear_done(d: dict[str, Any], old: list[dict[str, Any]], now: datetime) -> None:
    """After an edit a run may come again today only when its time or condition changed. A time that has already passed
    waits for the next day: saving a plan must not start the vacuum cleaner."""
    before = {e["id"]: e for e in old}
    same = {e["id"] for e in d["schedule"] if e["id"] in before
            and all(e.get(k) == before[e["id"]].get(k) for k in ("time", "when", "end"))}
    d["plan_done"] = {k: v for k, v in d.get("plan_done", {}).items() if k in same}
    for e in d["schedule"]:
        if e["id"] not in same and e["when"] == "always" and _minutes(e["time"]) <= now.hour * 60 + now.minute:
            d["plan_done"][e["id"]] = now.strftime("%Y-%m-%d")

