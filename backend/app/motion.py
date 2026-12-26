"""Lights turned on by a motion sensor.

A tile with lights can have "motion": {"sensor": name, "minutes": n}. A new motion between sunset and sunrise turns the
lights of the tile on when all of them are off; they go off "minutes" after the sensor stops reporting motion. Only lights
turned on by the motion are turned off: whatever is changed by hand (the app, a remote, a wall switch) is left alone."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Callable
from typing import Any

from .plugin_devices import PluginDevices, PluginError
from .plugins import Plugins
from .store import Store

log = logging.getLogger("motion")
SILENT = 3600       # s, a sensor that reported motion and then went silent (battery) does not keep the lights on for ever
RETRY = 60          # s, a light that did not answer when it was to go off
TICK = 5


def sun_altitude(ts: float, lat: float, lon: float) -> float:
    """Degrees above the horizon, accurate to about 0.1°."""
    n = ts / 86400 - 10957.5  # days since 2000-01-01 12:00 UTC
    g = math.radians(357.529 + 0.98560028 * n)
    q = 280.459 + 0.98564736 * n
    ecl = math.radians(q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    tilt = math.radians(23.439 - 0.00000036 * n)
    ra = math.atan2(math.cos(tilt) * math.sin(ecl), math.cos(ecl))
    dec = math.asin(math.sin(tilt) * math.sin(ecl))
    hour = math.radians((280.46062 + 360.98564737 * n + lon) % 360) - ra
    la = math.radians(lat)
    return math.degrees(math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(hour)))


class Motion:
    def __init__(self, store: Store, sink: PluginDevices, plugins: Plugins, location: Callable[[], dict[str, Any] | None]) -> None:
        self.store, self.sink, self.plugins, self.location = store, sink, plugins, location
        self.seen: dict[str, bool] = {}   # sensor -> the last reported value
        self.busy: set[str] = set()       # tiles whose lights are just being turned on
        self.jobs: set[asyncio.Task] = set()

    @property
    def lit(self) -> dict[str, dict[str, Any]]:
        """Tile -> {"lights": turned on by the motion, "off_at": when they go off}; stored, a restart must not leave them on."""
        return self.store.data.setdefault("motion_lit", {})

    def dark(self) -> bool:
        loc = self.location()
        return not loc or sun_altitude(time.time(), float(loc["lat"]), float(loc["lon"])) < -0.833

    # --- what happens around ----------------------------------------------------------------
    def sensor(self, name: str, on: bool) -> None:
        """Sensors repeat the last value with every other one (battery …); only a change is a new motion or its end."""
        now, new = time.time(), self.seen.get(name) != on
        self.seen[name] = on
        for t in self.store.data.get("light_tiles", []):
            m, rec = t.get("motion"), self.lit.get(t["id"])
            if not m or m["sensor"] != name:
                continue
            if rec and (on or new):
                rec["off_at"] = now + (SILENT if on else m["minutes"] * 60)
                if new:
                    self.store.save()
            elif on and new and not rec:
                self._start(t)

    def light(self, did: str, on: bool) -> None:
        """A light reports its state. Turned off meanwhile = by hand; from now on it is not ours."""
        if not on:
            self._forget([did], self.busy)

    def manual(self, ids: list[str]) -> None:
        """A command from the app or a remote."""
        self._forget(ids, set())

    def _forget(self, ids: list[str], keep: set[str]) -> None:
        changed = False
        for tid, rec in list(self.lit.items()):
            left = [i for i in rec["lights"] if i not in ids]
            if tid not in keep and left != rec["lights"]:
                rec["lights"], changed = left, True
                if not left:
                    del self.lit[tid]
        if changed:
            self.store.save()

    def edited(self, tid: str, minutes: int = 0) -> None:
        """The tile was changed or deleted: what is on goes off even when its sensor does not control it any more."""
        if tid in self.lit:
            self.lit[tid]["off_at"] = time.time() + minutes * 60

    def renamed(self, old: str, new: str) -> bool:
        if old in self.seen:
            self.seen[new] = self.seen.pop(old)
        tiles = [t for t in self.store.data.get("light_tiles", []) if (t.get("motion") or {}).get("sensor") == old]
        for t in tiles:
            t["motion"]["sensor"] = new
        return bool(tiles)

    def removed(self, name: str) -> bool:
        self.seen.pop(name, None)
        tiles = [t for t in self.store.data.get("light_tiles", []) if (t.get("motion") or {}).get("sensor") == name]
        for t in tiles:
            t["motion"] = None
            self.edited(t["id"])
        return bool(tiles)

    # --- switching --------------------------------------------------------------------------
    def _start(self, t: dict[str, Any]) -> None:
        lights = self.sink.light_tile(t)["lights"]
        if not lights or not self.dark() or any(x["on"] and x["online"] for x in lights):
            return
        rec = self.lit[t["id"]] = {"lights": [x["id"] for x in lights], "off_at": time.time() + SILENT}
        self.busy.add(t["id"])
        self._spawn(self._on(t["id"], rec))

    def _spawn(self, coro: Any) -> None:
        job = asyncio.create_task(coro)
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)

    async def _on(self, tid: str, rec: dict[str, Any]) -> None:
        try:
            ok = await self._switch(list(rec["lights"]), True)
            if self.lit.get(tid) is rec:  # else changed by hand in the meantime
                rec["lights"] = [i for i in rec["lights"] if i in ok]
                if not rec["lights"]:
                    del self.lit[tid]
            self.store.save()
        finally:
            self.busy.discard(tid)

    async def _switch(self, ids: list[str], on: bool) -> set[str]:
        async def one(did: str) -> str | None:
            d = self.plugins.device(did)
            if not d:
                return did  # removed, nothing to repeat
            try:
                await self.plugins.set_light(d, {"on": on})
                return did
            except PluginError as e:
                log.warning("Pohyb, %s: %s", d["name"], e)
            except Exception:
                log.exception("Pohyb, %s", d["name"])
            return None
        return {i for i in await asyncio.gather(*(one(i) for i in ids)) if i}

    async def tick(self) -> None:
        now = time.time()
        for tid, rec in list(self.lit.items()):
            if rec["off_at"] > now or tid in self.busy:
                continue
            del self.lit[tid]
            ok = await self._switch(rec["lights"], False)
            left = [i for i in rec["lights"] if i not in ok]
            if left and tid not in self.lit:
                self.lit[tid] = {"lights": left, "off_at": time.time() + RETRY}
            self.store.save()

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(TICK)
            try:
                await self.tick()
            except Exception:
                log.exception("Pohyb")
