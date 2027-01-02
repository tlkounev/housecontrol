"""The alarm of the house: watches doors, windows and motion while it is on, one for the whole house.

store["alarm"] = {exit, entry, siren: s, auto: turn it on when everybody has left, sensors: {name: {home: it watches also in the mode
    "home", delay: it waits for the code first}}, sirens: [plugs or relays], lights: [lights to turn on]}; missing = no alarm here
store["alarm_codes"] = {user: {salt, hash}}
store["alarm_state"] = {mode: "off" | "home" | "away", since, by, exit: until when one can leave, entry: until when a code is waited for,
    sensor: what started the entry, alarm: {at, sensor} | None, out: [sensors left out, until they are closed or speak again],
    seen: {sensor: opened / motion}, times: {sensor: alarms}, siren: until when, sounding: [sirens that may be on], home: bool}
store["alarm_log"] = [{at, what, who, name}]; who = a user, "*away" = everybody has left, "*scene", "*rule"

It is turned on without a code and turned off only with one. It never turns itself off: a lost phone would open the house. While it is
on nobody can change its settings or codes."""
from __future__ import annotations

import asyncio
import hmac
import logging
import math
import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .auth import _hash
from .sensing import OLD
from .store import Store

log = logging.getLogger("alarm")
MODES = ("home", "away")
TIMES = {"exit": (0, 300, 60), "entry": (0, 300, 30), "siren": (10, 900, 180)}
MAX_LOG = 200
MAX_TIMES = 3        # alarms one sensor may start before it is turned off again: a loose contact must not howl all night
FAILS, LOCK = 5, 300  # wrong codes of one user, s without another attempt
RETRY = 10           # s between attempts to switch a siren
TICK = 1


class AlarmError(ValueError):
    def __init__(self, text: str, problems: list[dict[str, str]] | None = None) -> None:
        super().__init__(text)
        self.problems = problems


def clean(body: dict[str, Any], sensors: dict[str, Any], device: Callable[[str], dict[str, Any] | None]) -> dict[str, Any]:
    out: dict[str, Any] = {"auto": body.get("auto") is True, "sensors": {}}
    for k, (lo, hi, usual) in TIMES.items():
        v = body.get(k, usual)
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise AlarmError("Neplatná doba")
        out[k] = v
    for name, x in (body.get("sensors") or {}).items() if isinstance(body.get("sensors"), dict) else ():
        if name not in sensors or not isinstance(x, dict):
            raise AlarmError("Čidlo neexistuje")
        out["sensors"][name] = {"home": x.get("home") is True, "delay": x.get("delay") is True}
    for k, kinds in (("sirens", ("plug",)), ("lights", ("light", "plug"))):
        ids = [str(i) for i in body[k]][:50] if isinstance(body.get(k), list) else []
        for i in ids:
            d = device(i)
            if not d or d["kind"] not in kinds or d["kind"] == "plug" and bool(d.get("light")) is (k == "sirens"):
                raise AlarmError("Zařízení neexistuje")
        out[k] = list(dict.fromkeys(ids))
    return out


class Alarm:
    def __init__(self, store: Store, sensors: dict[str, Any], anyone: Callable[[float], bool | None],
                 siren: Callable[[str, bool, int | None], Awaitable[Any]], light: Callable[[str], Awaitable[Any]],
                 tell: Callable[[str, str, bool], None]) -> None:
        self.store, self.sensors, self.anyone, self.siren, self.light, self.tell = store, sensors, anyone, siren, light, tell
        self.fails: dict[str, list[float]] = {}
        self.retry: dict[str, float] = {}
        self.sounds: set[str] = set()   # sirens that took the command to sound

    @property
    def cfg(self) -> dict[str, Any] | None:
        return self.store.data.get("alarm")

    @property
    def st(self) -> dict[str, Any]:
        return self.store.data.setdefault("alarm_state", {"mode": "off"})

    @property
    def codes(self) -> dict[str, dict[str, str]]:
        return self.store.data.setdefault("alarm_codes", {})

    def note(self, what: str, who: str | None = None, name: str | None = None) -> None:
        rows = self.store.data.setdefault("alarm_log", [])
        rows.append({"at": time.time(), "what": what, "who": who, "name": name})
        del rows[:-MAX_LOG]
        self.store.save()
        log.info("Alarm: %s %s %s", what, who or "", name or "")

    # --- sensors --------------------------------------------------------------------------------
    def opened(self, name: str) -> bool | None:
        """Opened or somebody moves there; None = it has not said anything yet."""
        s = self.sensors.get(name)
        v = s.data if s else {}
        if isinstance(v.get("contact"), bool):
            return not v["contact"]
        return v["occupancy"] if isinstance(v.get("occupancy"), bool) else None

    def silent(self, name: str) -> bool:
        s = self.sensors.get(name)
        return self.opened(name) is None or (s.age() if s.age() is not None else OLD) >= OLD

    def watched(self, mode: str) -> list[str]:
        return [n for n, x in (self.cfg or {}).get("sensors", {}).items() if mode == "away" or x["home"]]

    def problems(self, mode: str) -> list[dict[str, str]]:
        """Opened doors and windows and sensors that say nothing; motion does not matter, somebody is just leaving."""
        out = []
        for n in self.watched(mode):
            if self.silent(n):
                out.append({"name": n, "why": "silent"})
            elif self.opened(n) and "contact" in self.sensors[n].data:
                out.append({"name": n, "why": "open"})
        return out

    # --- turning on and off ---------------------------------------------------------------------
    def arm(self, mode: str, who: str, force: bool = False, at_once: bool = False) -> None:
        st, now = self.st, time.time()
        if not self.cfg:
            raise AlarmError("Alarm tu není nastavený")
        if mode not in MODES:
            raise AlarmError("Neplatný režim")
        if st.get("alarm") or st.get("entry") or st["mode"] == "away" and mode == "home":
            raise AlarmError("Nejdřív alarm vypni kódem")
        if st["mode"] == mode:
            return
        if not self.codes:
            raise AlarmError("Nejdřív si nastav kód, jinak by alarm nešel vypnout")
        if not self.watched(mode):
            raise AlarmError("V tomhle režimu nic nehlídá, vyber čidla v nastavení alarmu")
        bad = self.problems(mode)
        # through doors that wait for the code one leaves, so they may still be open now
        later = mode == "away" and not at_once and self.cfg["exit"] > 0
        block = [p for p in bad if not (later and p["why"] == "open" and self.cfg["sensors"][p["name"]]["delay"])]
        if block and not force:
            raise AlarmError("Něco je otevřené nebo se nehlásí", block)
        st.update(mode=mode, since=now, by=who, exit=now + self.cfg["exit"] if later else None, entry=None, sensor=None, alarm=None,
                  out=[p["name"] for p in block], times={}, seen={n: self.opened(n) for n in self.watched(mode)})
        self.note(mode, who)
        if block and at_once:
            self._left_out([p["name"] for p in block])

    def _left_out(self, names: list[str]) -> None:
        self.tell("Alarm hlídá bez některých čidel", ", ".join(names), False)

    def wait(self, user: str) -> int:
        """s before another attempt with a code, 0 = now"""
        last = self.fails[user] = [t for t in self.fails.get(user, []) if time.time() - t < LOCK]
        return math.ceil(LOCK - (time.time() - last[0])) if len(last) >= FAILS else 0

    async def disarm(self, user: str, code: Any) -> None:
        """A code of anybody of the house; the log says whose it was."""
        if self.st["mode"] == "off":
            return
        if (w := self.wait(user)) > 0:
            raise AlarmError(f"Moc špatných pokusů, zkus to za {math.ceil(w / 60)} min")
        self.fails[user].append(time.time())  # counted first, so that many attempts at once do not help
        who = await asyncio.to_thread(self._whose, user, str(code or ""))
        if not who:
            self.note("wrong", user)
            if len(self.fails[user]) == FAILS:
                self.tell("Alarm", "Pětkrát po sobě špatný kód", True)
            raise AlarmError("Špatný kód")
        self.fails.pop(user, None)
        self._off(who)
        await self.sirens()

    def _off(self, who: str) -> None:
        self.st.update(mode="off", since=time.time(), by=who, exit=None, entry=None, sensor=None, alarm=None, out=[], seen={}, times={},
                       siren=None)
        self.note("off", who)

    def forgotten(self) -> None:
        """Nobody knows a code any more; only from the server itself, see README."""
        self.codes.clear()
        self._off("*server")

    def _whose(self, user: str, code: str) -> str | None:
        rows = sorted(list(self.codes.items()), key=lambda x: x[0] != user)
        return next((u for u, c in rows if hmac.compare_digest(_hash(code, bytes.fromhex(c["salt"])), c["hash"])), None)

    def set_code(self, user: str, code: Any) -> None:
        if self.st["mode"] != "off":
            raise AlarmError("Nejdřív alarm vypni kódem")
        if not isinstance(code, str) or not code.isascii() or not code.isdigit() or not 4 <= len(code) <= 8:
            raise AlarmError("Kód musí mít 4–8 číslic")
        salt = secrets.token_bytes(16)
        self.codes[user] = {"salt": salt.hex(), "hash": _hash(code, salt)}
        self.store.save()

    def setup(self, cfg: dict[str, Any] | None) -> None:
        if self.st["mode"] != "off":
            raise AlarmError("Nejdřív alarm vypni kódem")
        if cfg is None:
            self.store.data.pop("alarm", None)
        else:
            self.store.data["alarm"] = cfg
        self.store.save()

    def forget(self, user: str) -> None:
        if self.st["mode"] == "off" or len(self.codes) > 1:  # somebody has to be able to turn it off
            self.codes.pop(user, None)

    def renamed(self, old: str, new: str) -> bool:
        at = [x for x in ((self.cfg or {}).get("sensors"), self.st.get("seen"), self.st.get("times")) if x and old in x]
        for x in at:
            x[new] = x.pop(old)
        if old in (self.st.get("out") or []):
            self.st["out"] = [new if n == old else n for n in self.st["out"]]
        return bool(at)

    def view(self, user: str | None) -> dict[str, Any] | None:
        if not self.cfg:
            return None
        st = self.st
        return {"mode": st["mode"], "since": st.get("since"), "by": st.get("by"), "exit": st.get("exit"), "entry": st.get("entry"),
                "alarm": st.get("alarm"), "out": st.get("out") or [], "code": (user or "") in self.codes, "codes": bool(self.codes),
                "sensors": len(self.cfg["sensors"]), "log": self.store.data.get("alarm_log", [])[:-31:-1]}

    # --- watching -------------------------------------------------------------------------------
    async def tick(self) -> None:
        if not self.cfg:
            return
        st, now = self.st, time.time()
        self._leaving(now)
        if st["mode"] != "off":
            if st.get("exit") and now >= st["exit"]:
                st["exit"] = None
                st["seen"] = {n: self.opened(n) for n in self.watched(st["mode"])}
                left = [n for n in self.watched(st["mode"]) if n not in st["out"] and self.opened(n) and "contact" in self.sensors[n].data]
                if left:  # somebody did not close the door
                    st["out"] += left
                    self._left_out(left)
                self.store.save()
            if not st.get("exit"):
                for name in self._moved():
                    await self._broken(name, now)
            if st.get("entry") and now >= st["entry"] and not st.get("alarm"):
                await self.fire(st.get("sensor") or "", now)
        await self.sirens()

    def _leaving(self, now: float) -> None:
        home, st = self.anyone(now), self.st
        if home is None or home is st.get("home"):
            return
        before, st["home"] = st.get("home"), home
        self.store.save()
        if before and not home and self.cfg["auto"] and st["mode"] != "away" and not st.get("alarm") and not st.get("entry"):
            try:
                self.arm("away", "*away", True, True)
            except AlarmError as e:
                self.tell("Alarm se nezapnul", str(e), False)

    def _moved(self) -> list[str]:
        """Sensors that have just been opened or seen somebody."""
        st, out, before = self.st, [], dict(self.st["seen"])
        for n in self.watched(st["mode"]):
            v = self.opened(n)
            if v is None:
                continue
            if v and st["seen"].get(n) is not True and n not in st["out"]:
                out.append(n)
            st["seen"][n] = v
            if not v and n in st["out"] and not self.silent(n):
                st["out"].remove(n)  # closed now, so it is watched again
                before = {}
        if st["seen"] != before:
            self.store.save()
        return out

    async def _broken(self, name: str, now: float) -> None:
        st, wait = self.st, self.cfg["entry"]
        if self.cfg["sensors"][name]["delay"] and wait and not st.get("alarm"):
            if not st.get("entry"):
                st.update(entry=now + wait, sensor=name)
                self.note("entry", None, name)
        elif st["times"].get(name, 0) < MAX_TIMES and not (st.get("siren") and st["siren"] > now):
            await self.fire(name, now)

    async def fire(self, name: str, now: float) -> None:
        st, first = self.st, not self.st.get("alarm")
        st["times"][name] = st["times"].get(name, 0) + 1
        st.update(alarm=st.get("alarm") or {"at": now, "sensor": name}, entry=None, siren=now + self.cfg["siren"])
        self.note("alarm", None, name)
        self.tell("Poplach", name, True)
        if first and self.cfg["lights"]:
            done = await asyncio.gather(*map(self.light, self.cfg["lights"]), return_exceptions=True)
            for i, r in zip(self.cfg["lights"], done, strict=True):
                if isinstance(r, Exception):
                    log.warning("Alarm, světlo %s: %s", i, r)
        await self.sirens()

    async def sirens(self) -> None:
        """Sirens sound while they should, and one that did not take the command gets it again."""
        st, now = self.st, time.time()
        on = bool(st.get("siren") and st["siren"] > now)
        on_now = set(st.get("sounding") or [])
        todo = [i for i in (self.cfg or {}).get("sirens", []) if i not in self.sounds] if on else list(on_now)
        todo = [i for i in todo if self.retry.get(i, 0) <= now]
        if on and not on_now >= set(todo):
            st["sounding"] = sorted(on_now | set(todo))  # written down first: after a restart they are turned off
            self.store.save()

        async def one(i: str) -> None:
            self.retry[i] = now + RETRY
            try:
                # the plug turns itself off also without the backend, when it can
                await self.siren(i, on, math.ceil(self.cfg["siren"] / 60) + 1 if on and self.cfg else None)
            except Exception as e:
                log.warning("Alarm, siréna %s: %s", i, e)
                return
            self.retry.pop(i, None)
            if on:
                self.sounds.add(i)
            else:
                self.sounds.discard(i)
                st["sounding"] = [x for x in st.get("sounding") or [] if x != i]
                self.store.save()
        await asyncio.gather(*map(one, todo))
        if not on and not st.get("sounding"):
            self.sounds.clear()

    async def loop(self) -> None:
        await asyncio.sleep(15)  # the sensors first
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Alarm")
            await asyncio.sleep(TICK)
