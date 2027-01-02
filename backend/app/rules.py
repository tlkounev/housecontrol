"""Automations: as long as something holds, do something; when it stops holding, possibly something else.

store["rules"] = [{id, name, enabled, match: "any" | "all",
when: [{subject, prop, op: "is" | "above" | "below", value, until}], what notify.facts() knows about the tiles; until = a started number
    condition holds until this value (charging a car eats the surplus that started it),
only: {who: "always" | "home" | "away", days: [0..6], from, to: a time or the sun as in light_plan.py, or both None},
for, end_for: minutes it has to hold / not to hold, min_on, min_off: the shortest time between the two changes,
lost: minutes without a word from the devices after which it is taken as the end, 0 = it stays as it is,
do, end: what to do, steps as in scenes.py and a few more}]
state["rule_state"] = {id: {active, at, todo: "do" | "end" | None, left: [keys of the steps that failed]}}; survives a restart.

Without "when" the rule holds for the time in "only". A gate is never opened, a lock never unlocked, a sauna and an oven never
turned on: nobody would be there to look."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from . import custom, scenes, things
from .automation import Scheduler
from .light_plan import LightPlan, edge, next_day
from .notify import PROPS
from .presence import Presence
from .store import Store, new_id

log = logging.getLogger("rules")
TICK = 5
START = 20          # s after a start before the devices have reported
RETRY = 60          # s, a device that did not take a command
MAX_RULES, MAX_WHEN = 100, 10
OFTEN = 30          # starts an hour: two rules are fighting each other, or the limits are too close
TIMES = {"for": 1440, "end_for": 1440, "min_on": 720, "min_off": 720, "lost": 1440}
MARGIN = {"temp": 0.3}
NEVER = {"sauna": ("on", "target"), "oven": ("start",)}


def _steps(raw: Any, find: Callable[[str, str], dict[str, Any] | None]) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > scenes.MAX_STEPS:
        raise ValueError("Vyber, co má automatizace udělat")
    out: dict[str, dict[str, Any]] = {}
    for x in raw:
        k, want = (str(x.get("k")), x.get("set")) if isinstance(x, dict) else ("", None)
        kind, _, i = k.partition(":")
        v = find(kind, i)
        if not v or not isinstance(want, dict):
            raise ValueError("Automatizace obsahuje zařízení, které už neexistuje")
        if kind in ("light", "tv", "room", "alarm") or kind == "thing" and (v["kind"] in scenes.THINGS or v["kind"] in custom.kinds):
            out |= {s["k"]: s for s in scenes.steps([x], find)}
            continue
        if kind == "thing":
            todo, takes = want.get("do"), things.TILES.get(v["kind"], "")
            if takes not in things.ACTIONS or not isinstance(todo, list) or not 1 <= len(todo) <= 3:
                raise ValueError("Neplatný příkaz")
            did = []
            for a in todo:
                if not isinstance(a, list) or len(a) != 2 or a[0] in NEVER.get(v["kind"], ()):
                    raise ValueError("Neplatný příkaz")
                did.append([a[0], things.command(takes, v["can"] or list(things.ACTIONS[takes]), a[0], a[1])])
            want = {"do": did}
        elif kind == "notify":
            text = str(want.get("text") or "").strip()[:200]
            if not text:
                raise ValueError("Napiš text notifikace")
            want = {"text": text, "urgent": want.get("urgent") is True}
        elif kind == "scene":
            want = {}
        elif (kind, want.get("action")) in (("gate", "close"), ("lock", "lock"), *(("vacuum", a) for a in ("start", "pause", "dock"))):
            want = {"action": want["action"]}
        else:
            raise ValueError("Neplatný příkaz")
        out[k] = {"k": k, "set": want}
    return list(out.values())


def _condition(c: Any) -> dict[str, Any]:
    prop, op, v, until = (c.get(k) for k in ("prop", "op", "value", "until")) if isinstance(c, dict) else (None,) * 4
    if prop not in PROPS or not isinstance(c.get("subject"), str) or not 0 < len(c["subject"]) <= 120:
        raise ValueError("Vyber, co má automatizace hlídat")
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) <= 10_000_000  # noqa: E731
    if isinstance(PROPS[prop][1], tuple):
        if op != "is" or not isinstance(v, bool):
            raise ValueError("Vyber stav, který má automatizace hlídat")
        until = None
    elif op not in ("above", "below") or not number(v) or until is not None and not number(until):
        raise ValueError("Zadej hodnotu, kterou má automatizace hlídat")
    elif until is not None and (until > v if op == "above" else until < v):
        raise ValueError("Hodnota pro konec musí být na druhé straně než hodnota pro začátek")
    return {"subject": c["subject"], "prop": prop, "op": op, "value": v, "until": until}


def _only(o: Any, located: bool) -> dict[str, Any]:
    o = o if isinstance(o, dict) else {}
    who, days = o.get("who") or "always", o.get("days", list(range(7)))
    if who not in ("always", "home", "away"):
        raise ValueError("Neplatná podmínka")
    if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
        raise ValueError("Vyber aspoň jeden den")
    a, b = o.get("from"), o.get("to")
    if a or b:
        a, b = edge(a), edge(b)
        if a == b or a["at"] == b["at"] != "time" and b["offset"] <= a["offset"]:
            raise ValueError("Konec musí být po začátku")
        if not located and {a["at"], b["at"]} != {"time"}:
            raise ValueError("Pro východ a západ slunce nejdřív nastav polohu domu")
    return {"who": who, "days": sorted(set(days)), "from": a or None, "to": b or None}


def validate(body: dict[str, Any], find: Callable[[str, str], dict[str, Any] | None], located: bool) -> dict[str, Any]:
    name, when = str(body.get("name") or "").strip(), body.get("when")
    if not 1 <= len(name) <= 60:
        raise ValueError("Název musí mít 1–60 znaků")
    if not isinstance(when, list) or len(when) > MAX_WHEN or body.get("match", "any") not in ("any", "all"):
        raise ValueError("Vyber, co má automatizace hlídat")
    out = {"name": name, "enabled": body.get("enabled") is not False, "match": body.get("match", "any"),
           "when": [_condition(c) for c in when], "only": _only(body.get("only"), located),
           "do": _steps(body.get("do"), find), "end": _steps(body.get("end") or [], find)}
    if not out["when"] and not out["only"]["from"] and out["only"]["who"] == "always":
        raise ValueError("Vyber, kdy se má automatizace spustit")
    if not out["do"] and not out["end"]:
        raise ValueError("Vyber, co má automatizace udělat")
    for k, hi in TIMES.items():
        v = body.get(k, 0)
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= hi:
            raise ValueError("Neplatná doba")
        out[k] = v
    return out


class Rules:
    def __init__(self, store: Store, scheduler: Scheduler, presence: Presence, plan: LightPlan, facts: Callable[[], list[dict[str, Any]]],
                 find: Callable[[str, str], dict[str, Any] | None], do: dict[str, scenes.Do]) -> None:
        self.store, self.scheduler, self.presence, self.plan = store, scheduler, presence, plan
        self.facts, self.find, self.do = facts, find, do
        self.since: dict[str, tuple[bool | None, float]] = {}  # rule -> what its conditions say and since when
        self.retry: dict[str, float] = {}
        self.starts: dict[str, list[float]] = {}
        self.errors: dict[str, str] = {}

    @property
    def all(self) -> list[dict[str, Any]]:
        return self.store.data.setdefault("rules", [])

    @property
    def states(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("rule_state", {})

    def get(self, rid: str) -> dict[str, Any] | None:
        return next((r for r in self.all if r["id"] == rid), None)

    def state(self, rid: str) -> dict[str, Any]:
        return self.states.setdefault(rid, {"active": False, "at": 0.0, "todo": None, "left": []})

    def views(self) -> list[dict[str, Any]]:
        out = []
        for r in self.all:
            s, (holds, since) = self.states.get(r["id"]) or {}, self.since.get(r["id"], (None, 0.0))
            out.append({**r, "active": bool(s.get("active")), "at": s.get("at") or None, "error": self.errors.get(r["id"]),
                        "waits": holds is not None and r["enabled"] and holds is not bool(s.get("active")), "since": since or None})
        return out

    def edited(self, rid: str) -> None:
        """A changed rule starts from the beginning; what it has turned on stays on until it holds and stops holding again."""
        self.since.pop(rid, None)
        self.retry.pop(rid, None)
        self.starts.pop(rid, None)
        self.errors.pop(rid, None)
        self.states.pop(rid, None)

    # --- does it hold ---------------------------------------------------------------------------
    @staticmethod
    def _one(c: dict[str, Any], known: dict[str, dict[str, Any]], active: bool) -> bool | None:
        v = (known.get(c["subject"]) or {}).get(c["prop"])
        if v is None:
            return None
        if c["op"] == "is":
            return v is c["value"]
        up, limit = c["op"] == "above", c["value"]
        if active:  # around one limit it would switch back and forth
            m = MARGIN.get(c["prop"], 1)
            limit = c["until"] if c["until"] is not None else limit - m if up else limit + m
        return v > limit if up else v < limit

    def _inside(self, o: dict[str, Any], now: datetime) -> bool | None:
        if o["who"] != "always":
            anyone = self.presence.anyone(now.timestamp())
            if anyone is None:
                return None
            if anyone is not (o["who"] == "home"):
                return False
        if not o["from"]:
            return now.weekday() in o["days"]
        for ago in (0, 1):
            day = (now - timedelta(days=ago)).date()
            a = self.plan.moment(day, o["from"], now.tzinfo)
            b = self.plan.moment(day + timedelta(days=next_day(o["from"], o["to"])), o["to"], now.tzinfo)
            if day.weekday() in o["days"] and a and b and a.timestamp() <= now.timestamp() < b.timestamp():
                return True
        return False

    def holds(self, r: dict[str, Any], known: dict[str, dict[str, Any]], now: datetime) -> bool | None:
        """None = it cannot be said now"""
        inside = self._inside(r["only"], now)
        if inside is False:
            return False
        active = bool((self.states.get(r["id"]) or {}).get("active"))
        each = [self._one(c, known, active) for c in r["when"]] or [True]
        ok = (True if True in each else None if None in each else False) if r["match"] == "any" else \
            (False if False in each else None if None in each else True)
        return None if ok and inside is None else ok

    # --- running --------------------------------------------------------------------------------
    async def tick(self, now: datetime | None = None) -> None:
        now = now or self.scheduler.now()
        ts, known = now.timestamp(), {f["id"]: f["props"] for f in self.facts()}
        for r in list(self.all):
            if not r["enabled"]:
                self.since.pop(r["id"], None)
                continue
            s, ok = self.state(r["id"]), self.holds(r, known, now)
            was, since = self.since.get(r["id"], (ok, ts))
            if was is not ok:
                since = ts
            self.since[r["id"]] = (ok, since)
            want = ok
            if ok is None:  # nothing is known: after a while it counts as the end, a boiler must not run for ever
                want = False if s["active"] and r["lost"] and ts - since >= r["lost"] * 60 else s["active"]
            elif ok is not s["active"] and ts - since < r["for" if ok else "end_for"] * 60:
                want = s["active"]
            if want is not s["active"]:
                if ts - s["at"] < r["min_off" if want else "min_on"] * 60:
                    continue
                s.update(active=want, at=ts, todo="do" if want else "end", left=[])
                self.retry.pop(r["id"], None)
                if want and not self._calm(r, ts):
                    continue
                self.store.save()
                await self._carry_out(r, s, now, True)
            elif s["todo"] and self.retry.get(r["id"], 0) <= ts:
                await self._carry_out(r, s, now, False)

    def _calm(self, r: dict[str, Any], ts: float) -> bool:
        last = self.starts[r["id"]] = [t for t in self.starts.get(r["id"], []) if ts - t < 3600] + [ts]
        if len(last) <= OFTEN:
            return True
        r["enabled"] = False
        self.errors[r["id"]] = "Vypnuto, spínalo se příliš často"
        self.states.pop(r["id"], None)
        self.store.save()
        log.warning("%s: %d× za hodinu, vypínám", r["name"], len(last))
        return False

    async def _carry_out(self, r: dict[str, Any], s: dict[str, Any], now: datetime, first: bool) -> None:
        part = s["todo"]
        steps = [x for x in r[part] if first or x["k"] in s["left"]]
        failed = await scenes.carry_out(steps, self.find, self.do) if steps else []
        if self.get(r["id"]) is not r or s["todo"] != part:  # edited meanwhile
            return
        s["left"] = [f["k"] for f in failed]
        text = ", ".join(f"{f['name']}: {f['error']}" for f in failed)[:200]
        if failed:  # only what did not work is tried again, for as long as it is to be so
            self.retry[r["id"]] = now.timestamp() + RETRY
            self.errors[r["id"]] = text
        else:
            s["todo"] = None
            self.errors.pop(r["id"], None)
        if steps and (first or not failed):
            log.info("%s: %s%s", r["name"], "platí" if part == "do" else "skončilo", f" – {text}" if text else "")
            self.scheduler.last_runs.insert(0, {"time": now.strftime("%Y-%m-%d %H:%M"), "room": r["name"],
                                                "action": {"text": "automatizace" if part == "do" else "konec automatizace"},
                                                "result": text or "ok"})
            del self.scheduler.last_runs[20:]
        self.store.save()

    async def loop(self) -> None:
        await asyncio.sleep(START)
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Automatizace")
            await asyncio.sleep(TICK)


def new_rule(body: dict[str, Any]) -> dict[str, Any]:
    return {"id": "au_" + new_id(), **body}
