"""Remotes (wall switches, dimmers) that control the lights of one tile.

A plugin reports what was pressed (plugin_devices.py, BUTTONS); which tile a remote belongs to is the administrator's choice, stored
in the tile as "remotes"."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from .plugin_devices import PluginDevices, PluginError
from .plugins import Plugins
from .store import Store

log = logging.getLogger("remotes")
STEP = 10               # % of brightness, one press
WHITES = (2700, 4000, 6500)  # K: warm, neutral, cold
REMEMBER = 3.0          # s: a quick next press counts from what was just asked for, the light has not reported it yet


class Remotes:
    def __init__(self, store: Store, sink: PluginDevices, plugins: Plugins, manual: Callable[[list[str]], None] | None = None) -> None:
        self.store, self.sink, self.plugins, self.manual = store, sink, plugins, manual
        self.asked: dict[str, tuple[float, dict[str, Any]]] = {}  # light -> when and what was asked for
        self.moving: set[str] = set()  # lights whose brightness changes while a button is held
        self.jobs: set[asyncio.Task] = set()

    def press(self, did: str, button: str) -> None:
        tile = next((t for t in self.store.data.get("light_tiles", []) if did in t.get("remotes", [])), None)
        if tile:
            todo = self.commands(self.sink.light_tile(tile)["lights"], button)
            if self.manual:
                self.manual([x["id"] for x, _ in todo])
            for x, cmd in todo:
                t = asyncio.create_task(self._send(x, cmd))
                self.jobs.add(t)
                t.add_done_callback(self.jobs.discard)

    def commands(self, lights: list[dict[str, Any]], button: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """What to send to which light. Brightness and white change only the lights that are on."""
        now = time.monotonic()
        for x in lights:
            at, cmd = self.asked.get(x["id"], (0.0, {}))
            if at and now - at < REMEMBER:
                x.update(cmd)
        lit = [x for x in lights if x["online"] and x["on"]]
        out: list[tuple[dict[str, Any], dict[str, Any]]] = []
        if button in ("power", "one", "on", "off"):
            on = not lit if button in ("power", "one") else button == "on"
            out = [(x, {"on": on}) for x in lights]  # also the unavailable ones, they may have the power back
        elif button in ("up", "down"):
            for x in lit:
                if x["can"]["brightness"]:
                    v = (x["brightness"] or 50) + (STEP if button == "up" else -STEP)
                    out.append((x, {"brightness": max(1, min(100, v))}))
        elif button == "white":
            white = [x for x in lit if x["can"]["temp"]]
            if white:
                now_k = white[0]["temp"] or WHITES[-1]
                i = min(range(len(WHITES)), key=lambda n: abs(WHITES[n] - now_k))
                k = WHITES[(i + 1) % len(WHITES)]
                out = [(x, {"temp": max(x["temp_min"], min(x["temp_max"], k))}) for x in white]
        elif button in ("up_hold", "down_hold"):
            out = [(x, {"move": 1 if button == "up_hold" else -1}) for x in lit if x["can"]["brightness"]]
            self.moving |= {x["id"] for x, _ in out}
        elif button == "release":
            out = [(x, {"move": 0}) for x in lights if x["id"] in self.moving]
            self.moving -= {x["id"] for x, _ in out}
        for x, cmd in out:
            if "move" in cmd:
                self.asked.pop(x["id"], None)  # where it stops only the light knows
            else:
                before = self.asked.get(x["id"], (0.0, {}))
                self.asked[x["id"]] = (now, {**(before[1] if now - before[0] < REMEMBER else {}), **cmd})
        return out

    async def _send(self, x: dict[str, Any], cmd: dict[str, Any]) -> None:
        d = self.plugins.device(x["id"])
        try:
            if d and "move" in cmd:
                await self.plugins.move_light(d, cmd["move"])
            elif d:
                await self.plugins.set_light(d, cmd)
        except PluginError as e:
            self.asked.pop(x["id"], None)
            log.warning("Ovladač, %s: %s", x["name"], e)
        except Exception:
            log.exception("Ovladač, %s", x["name"])
