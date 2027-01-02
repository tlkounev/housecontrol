"""Buttons: any press of any remote can do anything.

A plugin reports a key and a gesture; what the remote does not know itself (two or three quick presses) is counted here, and only where it
is used, because a single press then has to wait whether another one comes.

store["buttons"] = [{id, remote: device, key, gesture: "click" | "double" | "triple" | "hold", do: [step …], back: [step …]}]
store["remote_for"] = {remote: "tv:…" | "thing:…" | "room:…"}: what the rest of the keys controls, see whole(); a tile with lights has its
remotes itself ("remotes", see remotes.py).
store["offs"] = {tile: when it is turned off}: a sauna and an oven are turned on only for a time.

Steps are those of automations and, because somebody stands there with the button, also these: a gate opens, a lock unlocks, a sauna and
an oven turn on (with "minutes"), {"key": …} of a television, {"by": [what, how much]} changes a value from where it is, and while the
button is held it goes on. "back" is done instead of "do" when what "do" asks for already holds; what nobody knows alternates, but
never a gate or a lock: with those nothing is done then.
Only an administrator sets buttons. The alarm is never turned off by one."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from . import custom, rules, scenes, things
from .presses import GESTURES, keys, old_name, parse
from .store import Store, new_id

log = logging.getLogger("buttons")
AGAIN = 0.4                 # s in which another press belongs to the one before
REPEAT, LONGEST = 0.35, 15.0  # s between two changes while a button is held; longer it is not held, its release was lost
MAX_BUTTONS, MAX_STEPS = 300, 20
MINUTES = (1, 240)          # a sauna, an oven
HOT = {"sauna": "on", "oven": "start"}
TV_KEYS = ("power", "guide", "settings", "up", "down", "left", "right", "ok", "back", "home", "vol_up", "vol_down", "mute", "ch_up",
           "ch_down", "enter")
TV_HELD = ("vol_up", "vol_down", "ch_up", "ch_down", "up", "down", "left", "right")
RANGE = {"brightness": (1, 100), "temp": (1000, 10000), "target": (16, 30)}

WHO: ContextVar[str] = ContextVar("who", default="Tlačítko")  # the remote, for the history of a gate

Find = Callable[[str, str], dict[str, Any] | None]


# --- steps ---------------------------------------------------------------------------------------
def steps(raw: Any, find: Find) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_STEPS:
        raise ValueError("Vyber, co má tlačítko udělat")
    out: dict[str, dict[str, Any]] = {}
    for x in raw:
        k, want = (str(x.get("k")), x.get("set")) if isinstance(x, dict) else ("", None)
        kind, _, i = k.partition(":")
        v = find(kind, i)
        if not v or not isinstance(want, dict):
            raise ValueError("Tlačítko ovládá zařízení, které už neexistuje")
        own = _own(kind, v, want)
        out |= {k: {"k": k, "set": own}} if own is not None else {s["k"]: s for s in rules._steps([x], find)}
    return list(out.values())


def _own(kind: str, v: dict[str, Any], want: dict[str, Any]) -> dict[str, Any] | None:
    """What only a button can do; None = the same as an automation."""
    if "by" in want:
        by = want["by"]
        ok = isinstance(by, list) and len(by) == 2 and isinstance(by[0], str) and isinstance(by[1], (int, float)) \
            and not isinstance(by[1], bool) and 0 < abs(by[1]) <= 5000
        if not ok or limits(kind, v, by[0]) is None:
            raise ValueError("Neplatný příkaz")
        return {"by": [by[0], by[1]]}
    if kind == "tv" and "key" in want:
        if want["key"] not in TV_KEYS:
            raise ValueError("Neplatný příkaz pro televizi")
        return {"key": want["key"]}
    if (kind, want.get("action")) in (("gate", "open"), ("gate", "stop"), ("lock", "unlock")):
        return {"action": want["action"]}
    if kind == "ring":
        return {}
    todo = want.get("do")
    if kind == "thing" and v["kind"] in HOT and isinstance(todo, list) and any(isinstance(a, list) and a and a[0] != "off" for a in todo):
        m, dev = want.get("minutes"), things.takes(v["kind"])
        if not isinstance(m, int) or isinstance(m, bool) or not MINUTES[0] <= m <= MINUTES[1]:
            raise ValueError(f"Nastav, za jak dlouho se má samo vypnout ({MINUTES[0]}–{MINUTES[1]} min)")
        if len(todo) > 2 or not all(isinstance(a, list) and len(a) == 2 for a in todo) or HOT[v["kind"]] not in [a[0] for a in todo]:
            raise ValueError("Neplatný příkaz")
        return {"do": [[a[0], things.command(dev, v["can"] or list(things.ACTIONS[dev]), a[0], a[1])] for a in todo], "minutes": m}
    return None


def limits(kind: str, v: dict[str, Any], what: str) -> tuple[float, float] | None:
    """Between which numbers a value can move."""
    if kind == "light":
        return RANGE["brightness"] if what == "brightness" and v["can"]["brightness"] else \
            (v["temp_min"], v["temp_max"]) if what == "temp" and v["can"]["temp"] else None
    if kind == "room":
        return RANGE["target"] if what == "target" else None
    if kind != "thing" or v["kind"] in HOT:
        return None
    own = custom.kinds.get(v["kind"])
    if own:
        a = own["actions"].get(what)
        return (a["min"], a["max"]) if a and a["type"] == "number" and a["auto"] else None
    lim = things.NUMBER.get((things.takes(v["kind"]) or "", what))
    return lim if lim and lim[1] > 1 and what != "start" and (not v["can"] or what in v["can"]) else None


def value(kind: str, v: dict[str, Any], what: str) -> float | None:
    """Where it is now."""
    if kind == "thing" and "values" in v:
        a = custom.kinds[v["kind"]]["actions"][what]
        return v["values"].get(a["value"]) if a.get("value") else None
    return v.get(what)


def moved(kind: str, v: dict[str, Any], what: str, by: float) -> float | None:
    """The new value, None = it is at its end already."""
    lim, now = limits(kind, v, what), value(kind, v, what)
    if lim is None:
        return None
    if not isinstance(now, (int, float)) or isinstance(now, bool):
        now = sum(lim) / 2
    new = max(lim[0], min(lim[1], now + by))
    new = round(new * 2) / 2 if kind == "room" or what == "target" else round(new, 2)
    return None if new == now else int(new) if new == int(new) else new


RUNS = {"running", "heating", "mowing", "charging", "playing", "cleaning", "ready"}


def holds(step: dict[str, Any], v: dict[str, Any]) -> bool | None:
    """Is it already so? None = nobody knows."""
    kind, want = step["k"].partition(":")[0], step["set"]
    if "by" in want or "key" in want or kind in ("scene", "notify", "ring"):
        return None
    if kind in ("light", "tv"):
        return None if v.get("on") is None else v["on"] is want["on"]
    if kind == "gate":
        goal = {"open": ("open", "opening"), "close": ("closed", "closing")}.get(want["action"], ())
        return None if not v.get("state") else v["state"] in goal
    if kind == "lock":
        return None if v.get("locked") is None else v["locked"] is (want["action"] == "lock")
    if kind == "vacuum":
        on = None if not v.get("state") else v["state"] == "cleaning"
        return None if on is None else on is (want["action"] == "start")
    if kind == "alarm":
        return v.get("mode") == want["mode"]
    if kind == "room":
        now = v.get("mode")
        return None if now is None or want["mode"] is None else now == want["mode"]
    a, x = next((a for a in want["do"] if a[0] not in ("volume", "target", "speed", "tilt")), want["do"][0])
    if "values" in v:
        act = custom.kinds[v["kind"]]["actions"].get(a) or {}
        now = v["values"].get(act["value"]) if act.get("value") else None
        return None if now is None else now == x
    if a in ("on", "off") and v.get("on") is not None:
        return v["on"] is (a == "on")
    state = v.get("state")
    if a in ("open", "close", "position"):
        p = v.get("position")
        if state in ("opening", "closing"):
            return state == ("opening" if a == "open" else "closing") if a != "position" else None
        if a == "position":
            return None if p is None else abs(p - x) < 3
        goal = 100 if a == "open" else 0
        return p == goal if p is not None else None if not state else state == ("open" if a == "open" else "closed")
    if a in ("start", "on", "play", "station", "favorite") and state:
        return state in RUNS
    if a == "start" and v.get("on") is not None:
        return v["on"]
    if a in ("pause", "stop", "off", "dock") and (state or v.get("on") is not None):
        return state not in RUNS if state else not v["on"]
    return None


# --- one remote for one thing ------------------------------------------------------------------------
def whole(k: str, v: dict[str, Any], key: str, gesture: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    """What a key does when the whole remote was given to a tile: (do, back)"""
    kind = k.partition(":")[0]
    s = lambda **x: [{"k": k, "set": x}]  # noqa: E731
    key = {"turn_left": "down", "turn_right": "up"}.get(key, key)
    way = {"up": 1, "down": -1, "right": 1, "left": -1}.get(key, 0)
    toggle = key in ("power", "main", "toggle") and gesture == "click"
    if kind == "tv":
        if gesture in ("click", "hold") and way or key == "main" and gesture in ("double", "triple"):
            up = way > 0 or gesture == "double"
            return s(key=("vol_" if key in ("up", "down", "main") else "ch_") + ("up" if up else "down")), []
        if key in ("white", "mute") and gesture == "click" or key == "main" and gesture == "hold":
            return s(key="mute"), []
        return (s(on=True), s(on=False)) if toggle else (s(on=key == "on"), []) if key in ("on", "off") and gesture == "click" else None
    if kind == "room":
        if way and gesture in ("click", "hold"):
            return s(by=["target", way * 0.5]), []
        mode = "heater" if v.get("heater") and not v.get("ac") else "heat"
        on, off = s(mode=mode, target=None), s(mode="off", target=None)
        return (on, off) if toggle else (on if key == "on" else off, []) if key in ("on", "off") and gesture == "click" else None
    if kind != "thing" or v["kind"] in HOT or "values" in v:
        return None
    can, dev = v["can"], things.takes(v["kind"])
    do = lambda a: s(do=[[a, None]])  # noqa: E731
    if dev == "speaker":
        if key in ("up", "down") and gesture in ("click", "hold"):
            return s(by=["volume", way * 5]), []
        track = {("right", "click"): "next", ("left", "click"): "previous", ("main", "double"): "next", ("main", "triple"): "previous",
                 ("white", "click"): "next"}.get((key, gesture))
        if track:
            return do(track), []
        return (do("play"), do("pause")) if toggle else (do("play" if key == "on" else "pause"), []) if key in ("on", "off") \
            and gesture == "click" else None
    if dev == "cover":
        if key in ("up", "on") and gesture == "click":
            return do("open"), do("stop") if "stop" in can else []
        if key in ("down", "off") and gesture == "click":
            return do("close"), do("stop") if "stop" in can else []
        return (do("open"), do("close")) if toggle else (do("stop"), []) if key == "white" and "stop" in can else None
    if way and gesture in ("click", "hold"):
        for what, by in (("speed", 10), ("target", 1 if dev in ("boiler", "heatpump", "humidifier") else 0.5)):
            if what in can:
                return s(by=[what, way * by]), []
    on, off = ("start", "pause" if "pause" in can else "stop") if "start" in can else ("on", "off")
    if on in can:
        return (do(on), do(off) if off in can else []) if toggle else (do(on), []) if key == "on" and gesture == "click" else \
            (do(off), []) if key == "off" and gesture == "click" and off in can else None
    return None


class Buttons:
    def __init__(self, store: Store, device: Callable[[str], dict[str, Any] | None], find: Find,
                 do: dict[str, Callable[[str, dict[str, Any]], Awaitable[Any]]], lights: Callable[[str, str], None],
                 move: Callable[[str, int], Awaitable[None]]) -> None:
        """lights(remote, old name of the press): a tile with lights the remote belongs to; move(light, 1 | -1 | 0): smoothly, while held"""
        self.store, self.device, self.find, self.do, self.lights, self.move = store, device, find, do, lights, move
        self.last: dict[str, tuple[str, str, float]] = {}  # remote -> the last press, for the page where it is set
        self.count: dict[tuple[str, str], tuple[int, asyncio.TimerHandle]] = {}
        self.flip: dict[str, bool] = {}
        self.held: dict[str, asyncio.Task] = {}
        self.jobs: set[asyncio.Task] = set()
        self.ran: set[str] = set()

    @property
    def all(self) -> list[dict[str, Any]]:
        return self.store.data.setdefault("buttons", [])

    def get(self, remote: str, key: str, gesture: str) -> dict[str, Any] | None:
        return next((b for b in self.all if (b["remote"], b["key"], b["gesture"]) == (remote, key, gesture)), None)

    def put(self, remote: str, key: str, gesture: str, do: list[dict[str, Any]], back: list[dict[str, Any]]) -> None:
        b = self.get(remote, key, gesture)
        if b:
            b.update(do=do, back=back)
            self.flip.pop(b["id"], None)
        else:
            self.all.append({"id": new_id(), "remote": remote, "key": key, "gesture": gesture, "do": do, "back": back})

    def convert(self) -> bool:
        """Buttons that used to belong to scenes, gates, locks and doorbells; also those of an old backup."""
        n = len(self.all)
        found = False

        def take(b: dict[str, Any], do: list[dict[str, Any]], back: list[dict[str, Any]] | None = None) -> None:
            key, gesture = parse(b["button"])
            if not self.get(b["remote"], key, gesture):
                self.put(b["remote"], key, gesture, do, back or [])
        for d in self.store.data.get("devices", []):
            if "buttons" in d:
                found = True
                for b in d.pop("buttons") or []:
                    k = f"{d['kind']}:{d['id']}"
                    there, home = ("open", "close") if d["kind"] == "gate" else ("unlock", "lock")
                    one = lambda a, k=k: [{"k": k, "set": {"action": a}}]  # noqa: E731
                    take(b, one(there), one(home)) if b["action"] == "toggle" else take(b, one(b["action"]))
        for what, kind in (("things", "ring"), ("scenes", "scene")):
            for x in self.store.data.get(what, []):
                if "button" in x:
                    found = True
                    b = x.pop("button")
                    if b:
                        take(b, [{"k": f"{kind}:{x['id']}", "set": {}}])
        if len(self.all) != n:
            log.info("Převedeno tlačítek: %d", len(self.all) - n)
        return found

    def forget(self, k: str) -> None:
        """A deleted scene, tile or device."""
        for b in self.all:
            for part in ("do", "back"):
                b[part] = [x for x in b[part] if x["k"] != k]
        self.store.data["buttons"] = [b for b in self.all if b["do"]]
        self.store.data["remote_for"] = {r: t for r, t in self.store.data.get("remote_for", {}).items() if t != k}

    def view(self, b: dict[str, Any]) -> dict[str, Any]:
        """Without what is not here any more."""
        return {**b, **{p: [x for x in b[p] if self.find(*x["k"].split(":", 1))] for p in ("do", "back")}}

    # --- presses -----------------------------------------------------------------------------------
    def press(self, remote: str, key: str, gesture: str) -> None:
        if gesture != "release":
            self.last[remote] = key, gesture, time.time()
        if gesture == "release":
            self._release(remote)
            self.lights(remote, "release")
            return
        native = next((x["native"] for x in keys(self.device(remote) or {}) if x["id"] == key), [])
        most = max((n for n, g in ((2, "double"), (3, "triple")) if g not in native and self.get(remote, key, g)), default=1)
        at = remote, key
        n, timer = self.count.pop(at, (0, None))
        if timer:
            timer.cancel()
        if gesture != "click" or most == 1:
            if n:  # presses before a long one
                self.fire(remote, key, GESTURES[n - 1])
            self.fire(remote, key, gesture)
        elif n + 1 >= most:
            self.fire(remote, key, GESTURES[n])
        else:
            self.count[at] = n + 1, asyncio.get_running_loop().call_later(AGAIN, self._enough, at)

    def _enough(self, at: tuple[str, str]) -> None:
        n, _ = self.count.pop(at, (0, None))
        if n:
            g = GESTURES[n - 1]
            self.last[at[0]] = at[1], g, time.time()
            self.fire(*at, g)

    def _release(self, remote: str) -> None:
        t = self.held.pop(remote, None)
        if t:
            t.cancel()

    def fire(self, remote: str, key: str, gesture: str) -> None:
        self._release(remote)
        b, released = self.get(remote, key, gesture), self._released(remote, key)
        if b:
            return self._run(remote, gesture, b["id"], b["do"], b["back"], released)
        k = self.store.data.get("remote_for", {}).get(remote)
        v = self.find(*k.split(":", 1)) if k else None
        todo = whole(k, v, key, gesture) if k and v else None
        if todo:
            return self._run(remote, gesture, f"{remote}|{key}|{gesture}", *todo, released)
        name = old_name(key, gesture)
        if name and not k:
            self.lights(remote, name)

    def _released(self, remote: str, key: str) -> bool:
        return any("release" in x["native"] for x in keys(self.device(remote) or {}) if x["id"] == key)

    def _run(self, remote: str, gesture: str, bid: str, do: list[dict[str, Any]], back: list[dict[str, Any]], released: bool) -> None:
        smooth = gesture == "hold" and released and [x for x in do if "by" in x["set"] or x["set"].get("key") in TV_HELD]
        t = asyncio.create_task(self._hold(smooth) if smooth else self.act(remote, bid, do, back))
        self.jobs.add(t)
        t.add_done_callback(self._done)
        if smooth:
            self.held[remote] = t

    def _done(self, t: asyncio.Task) -> None:
        self.jobs.discard(t)
        if not t.cancelled() and t.exception():
            log.error("Tlačítko: %r", t.exception())

    async def act(self, remote: str, bid: str, do: list[dict[str, Any]], back: list[dict[str, Any]]) -> list[dict[str, str]]:
        """What did not work: [{k, name, error}]"""
        todo = do
        WHO.set((self.device(remote) or {}).get("name") or "Tlačítko")
        if back:
            now = {x["k"]: holds(x, v) for x in do if (v := self.find(*x["k"].split(":", 1)))}
            if any(h is None and k.startswith(("gate:", "lock:")) for k, h in now.items()):
                log.warning("%s: neznámý stav brány nebo zámku, tlačítko nic neudělá", WHO.get())
                return []
            known = [h for h in now.values() if h is not None]
            undo = all(known) if known else self.flip.get(bid, False)
            self.flip[bid] = not undo
            todo = back if undo else do
        failed = await scenes.carry_out(todo, self.find, self.do)
        if failed:
            log.warning("%s: %s", WHO.get(), ", ".join(f"{f['name']} – {f['error']}" for f in failed))
        return failed

    async def _hold(self, todo: list[dict[str, Any]]) -> None:
        """Until the release; the brightness of lights goes smoothly by itself."""
        smooth = [x for x in todo if x["k"].startswith("light:") and x["set"]["by"][0] == "brightness"]
        rest, end = [x for x in todo if x not in smooth], time.monotonic() + LONGEST
        try:
            for x in smooth:
                await self.move(x["k"][6:], 1 if x["set"]["by"][1] > 0 else -1)
            while time.monotonic() < end:
                began = time.monotonic()
                if rest and await scenes.carry_out(rest, self.find, self.do):
                    break
                await asyncio.sleep(max(0.05, REPEAT - (time.monotonic() - began)))
        finally:
            for x in smooth:
                t = asyncio.create_task(self.move(x["k"][6:], 0))
                self.jobs.add(t)
                t.add_done_callback(self._done)

    # --- a sauna and an oven turn off by themselves ------------------------------------------------------
    def off_at(self, tid: str, minutes: int) -> None:
        self.store.data.setdefault("offs", {})[tid] = time.time() + minutes * 60
        self.store.save()

    async def tick(self) -> None:
        offs, now = self.store.data.get("offs") or {}, time.time()
        for tid, at in list(offs.items()):
            v = self.find("thing", tid)
            known = bool(v and v["online"]) and (v.get("on") is not None or bool(v.get("state")))
            runs = known and (v.get("on") is True or v.get("state") in RUNS)
            if runs:
                self.ran.add(tid)
            if v and now < at and (not known or runs or tid not in self.ran):
                continue  # until it reports that it is on, "off" means nothing
            if v and now >= at and (runs or not known):
                if await scenes.carry_out([{"k": "thing:" + tid, "set": {"do": [["off", None]]}}], self.find, self.do):
                    continue  # again in a moment
                log.info("%s: vypnuto po nastavené době", v["name"])
            offs.pop(tid)
            self.ran.discard(tid)
            self.store.save()

    async def loop(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Vypínání po době")
            await asyncio.sleep(10)
