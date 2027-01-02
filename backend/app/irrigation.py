"""Watering: when a valve closes, and its plan.

The valve is a device of the kind "irrigation" or any switch or relay. Whoever opened it here for some minutes, the backend closes it –
a device may have a countdown of its own, but nothing depends on it. What runs is kept on the disk, so a restart does not forget an open
valve, and a valve that does not close is told again and again and everybody is told about it.

store["watering"] = {tile: {from, until, plan: bool, tries}}, store["water_queue"] = [{tile, minutes, before}]: planned watering goes one
after another, all valves at once would have no pressure.
A tile (things.py, kind "irrigation") has
  schedule: [{id, enabled, days: [0..6], at: a time or the sun as in light_plan.py, minutes}], done: {id: the day it was last started}
  skip: {rain: mm or None, soil: % or None} – not watered when it has rained (24 h back, 12 h ahead), or when the soil is wet enough
  soil: name of a sensor in the soil, when the valve does not have one"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from .light_plan import LightPlan, edge
from .store import Store, new_id

log = logging.getLogger("irrigation")
TICK, LATE, AGAIN, WAITS = 5, 600, 30, 6 * 3600  # s; a planned watering waits for its turn at most WAITS
SETTLE = 20       # s: until then the valve may not have reported what it was told
MAX_PLANS, MINUTES = 20, (1, 240)
RAIN = (1, 50)    # mm
OLD = 26 * 3600   # s, an older reading of the soil says nothing


def plan(raw: Any, located: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """{schedule, skip} from the page"""
    raw = raw if isinstance(raw, dict) else {}
    entries, skip = raw.get("schedule"), raw.get("skip") or {}
    if not isinstance(entries, list) or len(entries) > MAX_PLANS or not all(isinstance(e, dict) for e in entries):
        raise ValueError(f"Plán zalévání může mít nejvýš {MAX_PLANS} spuštění")
    out: list[dict[str, Any]] = []
    for e in entries:
        at, days, minutes, eid = edge(e.get("at")), e.get("days"), e.get("minutes"), str(e.get("id") or new_id())[:40]
        if not isinstance(days, list) or not days or not all(type(d) is int and 0 <= d <= 6 for d in days):
            raise ValueError("Každé spuštění musí mít aspoň jeden den")
        if type(minutes) is not int or not MINUTES[0] <= minutes <= MINUTES[1]:
            raise ValueError(f"Zalévat jde {MINUTES[0]}–{MINUTES[1]} minut")
        if at["at"] != "time" and not located:
            raise ValueError("Pro východ a západ slunce nejdřív nastav polohu domu")
        if any(x["id"] == eid for x in out):
            eid = new_id()
        out.append({"id": eid, "enabled": bool(e.get("enabled", True)), "days": sorted(set(days)), "at": at, "minutes": minutes})
    if not isinstance(skip, dict):
        raise ValueError("Neplatné nastavení")
    lim = {}
    for k, (lo, hi) in (("rain", RAIN), ("soil", (1, 100))):
        v = skip.get(k)
        if v is not None and (type(v) not in (int, float) or not lo <= v <= hi):
            raise ValueError("Neplatné nastavení")
        lim[k] = v
    if lim["rain"] is not None and not located:
        raise ValueError("Pro předpověď deště nejdřív nastav polohu domu")
    return out, lim


class Irrigation:
    """turn(tile, minutes or None to close) tells the device; view(tile) is the tile as the UI sees it; rain() = mm or None when unknown"""

    def __init__(self, store: Store, light_plan: LightPlan, now: Callable[[], datetime], view: Callable[[dict[str, Any]], dict[str, Any]],
                 turn: Callable[[dict[str, Any], int | None], Awaitable[Any]], rain: Callable[[], Awaitable[float | None]],
                 soil: Callable[[str], tuple[float, float] | None], tell: Callable[[str, str], None], runs: list[dict[str, Any]]) -> None:
        self.store, self.plan, self.now, self.view, self.turn, self.rain = store, light_plan, now, view, turn, rain
        self.soil_of, self.tell, self.runs = soil, tell, runs

    @property
    def open(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("watering", {})

    @property
    def queue(self) -> list[dict[str, Any]]:
        return self.store.data.setdefault("water_queue", [])

    @property
    def tiles(self) -> list[dict[str, Any]]:
        return [t for t in self.store.data.get("things", []) if t["kind"] == "irrigation" and t.get("device")]

    def tile(self, tid: str) -> dict[str, Any] | None:
        return next((t for t in self.tiles if t["id"] == tid), None)

    # --- by hand, by a scene, by the plan ---------------------------------------------------------
    async def start(self, t: dict[str, Any], minutes: int, planned: bool = False) -> None:
        now = time.time()
        # first written down, then opened: a crash between the two closes a closed valve, which does not matter
        before = self.open.get(t["id"])
        self.open[t["id"]] = {"from": now, "until": now + minutes * 60, "plan": planned, "tries": 0}
        self.store.save()
        try:
            await self.turn(t, minutes)
        except Exception:
            if before:
                self.open[t["id"]] = before
            else:  # it may have heard it and only not answered
                self.open[t["id"]] = {"from": now, "until": now, "plan": planned, "tries": 0, "doubt": True}
            self.store.save()
            raise

    async def stop(self, t: dict[str, Any]) -> None:
        self.queue[:] = [q for q in self.queue if q["tile"] != t["id"]]
        await self.turn(t, None)
        if self.open.pop(t["id"], None):
            self.store.save()

    def forget(self, tid: str) -> None:
        self.open.pop(tid, None)
        self.queue[:] = [q for q in self.queue if q["tile"] != tid]

    # --- what the tile shows ------------------------------------------------------------------------
    def next(self, t: dict[str, Any]) -> float | None:
        now = self.now()
        found = [at.timestamp() for ahead in range(8) for e in t.get("schedule") or [] if e["enabled"]
                 and (day := (now + timedelta(days=ahead)).date()).weekday() in e["days"]
                 and (at := self.plan.moment(day, e["at"], now.tzinfo)) and at.timestamp() > now.timestamp()]
        return min(found, default=None)

    def moisture(self, t: dict[str, Any], own: Any) -> float | None:
        got = self.soil_of(t["soil"]) if t.get("soil") else None
        return got[0] if got and time.time() - got[1] < OLD else own if not t.get("soil") else None

    def shown(self, t: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
        w = self.open.get(t["id"])
        if w and out["on"] and not w.get("doubt"):
            out["until"] = w["until"]
        return out | {"soil": self.moisture(t, out.get("soil")), "next": self.next(t) or out.get("next"),
                      "schedule": t.get("schedule") or [], "soil_from": t.get("soil"),
                      "skip": {"rain": None, "soil": None, **(t.get("skip") or {})},
                      "waits": any(q["tile"] == t["id"] for q in self.queue)}

    # --- plan ---------------------------------------------------------------------------------------
    def due(self, e: dict[str, Any], now: datetime) -> str | None:
        """The day whose start has just come."""
        for ago in (0, 1):
            day = (now - timedelta(days=ago)).date()
            at = self.plan.moment(day, e["at"], now.tzinfo) if e["enabled"] and day.weekday() in e["days"] else None
            if at and 0 <= now.timestamp() - at.timestamp() < LATE:
                return day.isoformat()
        return None

    def planned(self, t: dict[str, Any], new: list[dict[str, Any]], skip: dict[str, Any]) -> None:
        """A plan saved a minute after its time waits for the next day."""
        now, old, done = self.now(), {e["id"]: e for e in t.get("schedule") or []}, t.get("done") or {}
        t["done"] = {e["id"]: done[e["id"]] if e["id"] in done and old.get(e["id"]) == e else self.due(e, now) or "" for e in new}
        t["schedule"], t["skip"] = new, skip

    def note(self, t: dict[str, Any], result: str) -> None:
        self.runs.insert(0, {"time": self.now().strftime("%Y-%m-%d %H:%M"), "room": t["name"], "action": {"text": "zalévání"},
                             "result": result})
        del self.runs[20:]
        log.info("%s: plán – %s", t["name"], result)

    async def why_not(self, t: dict[str, Any]) -> str | None:
        skip = t.get("skip") or {}
        if skip.get("soil") is not None:
            wet = self.moisture(t, self.view(t).get("soil"))
            if wet is not None and wet >= skip["soil"]:
                return f"vynecháno – půda je vlhká ({round(wet)} %)"
        if skip.get("rain") is not None:
            mm = await self.rain()  # unknown: watered, a dry garden is worse than a wet one
            if mm is not None and mm >= skip["rain"]:
                return f"vynecháno – déšť {round(mm)} mm"
        return None

    async def _plans(self, now: datetime) -> None:
        for t in self.tiles:
            for e in t.get("schedule") or []:
                day = self.due(e, now)
                if not day or t.setdefault("done", {}).get(e["id"]) == day:
                    continue
                t["done"][e["id"]] = day
                if why := await self.why_not(t):
                    self.note(t, why)
                elif not any(q["tile"] == t["id"] for q in self.queue):
                    self.queue.append({"tile": t["id"], "minutes": e["minutes"], "before": time.time() + WAITS})
                self.store.save()
        while self.queue and not any(w["plan"] for w in self.open.values()):
            q = self.queue.pop(0)
            self.store.save()
            t = self.tile(q["tile"])
            if not t or q["before"] < time.time():
                continue
            if t["id"] in self.open:  # somebody is watering it already
                self.note(t, "vynecháno – už se zalévá")
                continue
            try:
                await self.start(t, q["minutes"], True)
                self.note(t, "ok")
            except Exception as e:
                self.note(t, str(getattr(e, "detail", "") or e)[:200])

    # --- closing --------------------------------------------------------------------------------------
    async def _close(self) -> None:
        now = time.time()
        for tid, w in list(self.open.items()):
            t = self.tile(tid)
            if not t:
                self.open.pop(tid, None)
                continue
            on = self.view(t)["on"]
            if on is False and now - w["from"] > SETTLE and not w.get("doubt"):  # closed by hand or by its own countdown
                self.open.pop(tid, None)
                self.store.save()
            elif w.get("doubt") and on is not True and w["tries"] >= 10:  # it never heard that it should open
                self.open.pop(tid, None)
                self.store.save()
            elif now >= w["until"] and now >= w.get("again", 0):
                w["again"], w["tries"] = now + AGAIN, w["tries"] + 1
                try:
                    await self.turn(t, None)
                    self.open.pop(tid, None)
                except Exception as e:
                    log.warning("%s: ventil se nezavřel: %s", t["name"], e)
                    if w["tries"] == 3 and (on or not w.get("doubt")):
                        self.tell(t["name"], "Zalévání nejde vypnout, zavři ventil ručně")
                self.store.save()

    async def tick(self) -> None:
        await self._close()
        await self._plans(self.now())

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            try:
                await self.tick()
            except Exception:
                log.exception("Zavlažování")
