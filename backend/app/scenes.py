"""Scenes: one tap sets lights, televisions, blinds, switches and rooms as somebody prepared them.

store["scenes"] = [{id, name, icon, show, tile, at: the tile ("room:…", "light:…") whose window offers it too, or None,
steps: [{"k": "light:<device>" | "tv:<device>" | "thing:<tile>" | "room:<room>", "set": …}],
schedule: [{id, enabled, days: [0..6], at: a time or the sun as in light_plan.py, when: "always" | "home" | "away"}],
button: {"remote": device, "button": "on" …} or None, done: {plan id: the day it ran}}]

set: a light {on, brightness, temp}, a television {on}, a room {mode, target}, a thing {do: [[action, value], …]}.
Gates, locks, saunas and ovens are not here on purpose: nobody should open or heat them by one tap."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from . import custom, things
from .automation import Scheduler
from .light_plan import LightPlan, edge
from .presence import Presence
from .store import Store, new_id

log = logging.getLogger("scenes")
TICK = 5
LATE = 600          # s, a scene is still started when the backend was off at its time
PATIENCE = 20       # s for one device
MAX_DO = 8
MAX_STEPS, MAX_PLANS, MAX_SCENES = 60, 20, 60
MODES = ("heat", "cool", "heater", "off")
THINGS = ("shade", "blind", "awning", "switch", "furnace", "fan", "hood", "recuperation", "purifier", "humidifier", "floor", "coffee",
          "speaker")
BUTTONS = ("power", "on", "off", "up", "down", "white", "one", "two", "three", "long")


def steps(raw: Any, find: Callable[[str, str], dict[str, Any] | None]) -> list[dict[str, Any]]:
    """find(kind, id) = what the UI sees of the light, television, thing or room."""
    if not isinstance(raw, list) or not raw or len(raw) > MAX_STEPS:
        raise ValueError("Vyber, co má scéna nastavit")
    out: dict[str, dict[str, Any]] = {}
    for x in raw:
        k, want = (str(x.get("k")), x.get("set")) if isinstance(x, dict) else ("", None)
        kind, _, i = k.partition(":")
        v = find(kind, i) if kind in ("light", "tv", "thing", "room", "alarm") else None
        if not v or not isinstance(want, dict):
            raise ValueError("Scéna obsahuje zařízení, které už neexistuje")
        out[k] = {"k": k, "set": {"light": _light, "tv": _tv, "thing": _thing, "room": _room, "alarm": _alarm}[kind](v, want)}
    return list(out.values())


def _alarm(v: dict[str, Any], want: dict[str, Any]) -> dict[str, Any]:
    """Only on: it is turned off with a code."""
    if want.get("mode") not in ("home", "away"):
        raise ValueError("Neplatný režim")
    return {"mode": want["mode"]}


def _number(v: Any, lo: float, hi: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _light(v: dict[str, Any], want: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(want.get("on"), bool):
        raise ValueError("Neplatný příkaz pro světlo")
    out: dict[str, Any] = {"on": want["on"]}
    for k, lo, hi in (("brightness", 1, 100), ("temp", v["temp_min"], v["temp_max"])):
        if want["on"] and want.get(k) is not None and v["can"][k]:
            if not _number(want[k], lo, hi):
                raise ValueError(f"Hodnota musí být {lo}–{hi}")
            out[k] = round(want[k])
    return out


def _tv(v: dict[str, Any], want: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(want.get("on"), bool):
        raise ValueError("Neplatný příkaz pro televizi")
    return {"on": want["on"]}


def _room(v: dict[str, Any], want: dict[str, Any]) -> dict[str, Any]:
    mode, target = want.get("mode"), want.get("target")
    if mode not in (None, *MODES) or mode in ("heat", "cool") and not v.get("ac") or mode == "heater" and not v.get("heater"):
        raise ValueError("Neplatný režim")
    if target is not None and not _number(target, 16, 30):
        raise ValueError("Teplota musí být číslo 16–30 °C")
    if mode == "off":
        target = None
    if mode is None and target is None:
        raise ValueError("Vyber, co má scéna v místnosti změnit")
    return {"mode": mode, "target": None if target is None else float(target)}


def _thing(v: dict[str, Any], want: dict[str, Any]) -> dict[str, Any]:
    todo, kind, own = want.get("do"), things.takes(v["kind"]) or "", custom.kinds.get(v["kind"])
    if not own and v["kind"] not in THINGS or not isinstance(todo, list) or not 1 <= len(todo) <= MAX_DO:
        raise ValueError("Neplatný příkaz")
    out = []
    for x in todo:
        if not isinstance(x, list) or len(x) != 2:
            raise ValueError("Neplatný příkaz")
        if own and not own["actions"].get(str(x[0]), {}).get("auto"):  # its author wants a person to be there
            raise ValueError("Neplatný příkaz")
        out.append([x[0], things.command(kind, v["can"] or list(things.actions(kind)), x[0], x[1])])
    return {"do": out}


def schedule(raw: Any, located: bool) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_PLANS or not all(isinstance(e, dict) for e in raw):
        raise ValueError(f"Plán scény může mít nejvýš {MAX_PLANS} spuštění")
    out: list[dict[str, Any]] = []
    for e in raw:
        at, days, when, eid = edge(e.get("at")), e.get("days"), e.get("when", "always"), str(e.get("id") or new_id())[:40]
        if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
            raise ValueError("Každé spuštění musí mít aspoň jeden den")
        if when not in ("always", "home", "away"):
            raise ValueError("Neplatná podmínka úseku")
        if at["at"] != "time" and not located:
            raise ValueError("Pro východ a západ slunce nejdřív nastav polohu domu")
        if any(x["id"] == eid for x in out):
            eid = new_id()
        out.append({"id": eid, "enabled": bool(e.get("enabled", True)), "days": sorted(set(days)), "at": at, "when": when})
    return out


Do = Callable[[str, dict[str, Any]], Awaitable[Any]]


async def carry_out(todo: list[dict[str, Any]], find: Callable[[str, str], dict[str, Any] | None],
                    do: dict[str, Do]) -> list[dict[str, str]]:
    """Everything at once; what did not work: [{k, name, error}]"""
    async def one(x: dict[str, Any]) -> dict[str, str] | None:
        kind, _, i = x["k"].partition(":")
        v = find(kind, i)
        if not v or kind == "thing" and not v["device"]:  # gone, or a tile that waits for its device
            return None
        try:
            await asyncio.wait_for(do[kind](i, x["set"]), PATIENCE)
        except TimeoutError:
            return {"k": x["k"], "name": v["name"], "error": "neodpovídá"}
        except Exception as e:
            return {"k": x["k"], "name": v["name"], "error": str(getattr(e, "detail", "") or e) or type(e).__name__}
        return None
    return [f for f in await asyncio.gather(*map(one, todo)) if f]


class Scenes:
    """do = what sends a command to a light, a television, a thing or a room; the same as a tap in the app."""

    def __init__(self, store: Store, scheduler: Scheduler, presence: Presence, plan: LightPlan,
                 find: Callable[[str, str], dict[str, Any] | None], do: dict[str, Do]) -> None:
        self.store, self.scheduler, self.presence, self.plan, self.find, self.do = store, scheduler, presence, plan, find, do
        self.jobs: set[asyncio.Task] = set()

    @property
    def all(self) -> list[dict[str, Any]]:
        return self.store.data.setdefault("scenes", [])

    def get(self, sid: str) -> dict[str, Any] | None:
        return next((s for s in self.all if s["id"] == sid), None)

    def views(self) -> list[dict[str, Any]]:
        """Without what is not here any more."""
        places = self.places()
        return [{**{k: s.get(k) for k in ("id", "name", "icon", "show", "tile", "schedule", "button")},
                 "at": s["at"] if s.get("at") in places else None,
                 "steps": [x for x in s["steps"] if self.find(*x["k"].split(":", 1))]} for s in self.all]

    def places(self) -> set[str]:
        """Tiles whose windows can offer a scene."""
        return {f"room:{r['id']}" for r in self.store.rooms} | {f"light:{t['id']}" for t in self.store.data.get("light_tiles", [])}

    def button_taken(self, sid: str, button: dict[str, str] | None) -> None:
        """One button starts one scene, the last choice applies."""
        for s in self.all:
            if button and s["id"] != sid and s.get("button") == button:
                s["button"] = None

    # --- running --------------------------------------------------------------------------------
    async def run(self, s: dict[str, Any], why: str) -> list[dict[str, str]]:
        """What did not work: [{k, name, error}]"""
        failed = await carry_out(s["steps"], self.find, self.do)
        bad = ", ".join(f"{f['name']} – {f['error']}" for f in failed)
        log.info("%s (%s)%s", s["name"],
                 {"tap": "ručně", "plan": "plán", "remote": "ovladač", "rule": "automatizace"}[why], bad and ": " + bad)
        return failed

    def press(self, did: str, button: str) -> bool:
        """A button of a remote; True = it belongs to a scene and nobody else should react to it."""
        s = next((s for s in self.all if s.get("button") == {"remote": did, "button": button}), None)
        if s:
            t = asyncio.create_task(self.run(s, "remote"))
            self.jobs.add(t)
            t.add_done_callback(self.jobs.discard)
        return s is not None

    # --- plans ----------------------------------------------------------------------------------
    def due(self, e: dict[str, Any], now: datetime) -> str | None:
        """The day whose start has just come."""
        for ago in (0, 1):  # with an offset from the sunset it can be after midnight
            day = (now - timedelta(days=ago)).date()
            at = self.plan.moment(day, e["at"], now.tzinfo) if e["enabled"] and day.weekday() in e["days"] else None
            if at and 0 <= now.timestamp() - at.timestamp() < LATE:
                return day.isoformat()
        return None

    def planned(self, s: dict[str, Any], new: list[dict[str, Any]]) -> None:
        """A plan saved a minute after its time waits for the next day."""
        now, old = self.scheduler.now(), {e["id"]: e for e in s.get("schedule") or []}
        done = s.get("done") or {}
        s["done"] = {e["id"]: done[e["id"]] if e["id"] in done and old.get(e["id"]) == e else self.due(e, now) or "" for e in new}
        s["schedule"] = new

    async def tick(self, now: datetime | None = None) -> None:
        now = now or self.scheduler.now()
        for s in list(self.all):
            for e in s.get("schedule") or []:
                day = self.due(e, now)
                if not day or s.setdefault("done", {}).get(e["id"]) == day:
                    continue
                s["done"][e["id"]] = day
                self.store.save()
                out = e["when"] != "always" and self.presence.all_out(now.timestamp())
                if e["when"] == "home" and out or e["when"] == "away" and not out:
                    result = "vynecháno – někdo je doma" if e["when"] == "away" else "vynecháno – nikdo není doma"
                else:
                    failed = await self.run(s, "plan")
                    result = "ok" if not failed else ", ".join(f"{f['name']}: {f['error']}" for f in failed)[:200]
                self.scheduler.last_runs.insert(0, {"time": now.strftime("%Y-%m-%d %H:%M"), "room": s["name"],
                                                    "action": {"text": "scéna"}, "result": result})
                del self.scheduler.last_runs[20:]

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            try:
                await self.tick()
            except Exception:
                log.exception("Plán scén")
