"""Switching plugs for the heater thermostat: devices from plugins ("dev_…"), and until they are moved to the plugin,
Tapo plugs of older versions given by their IP address (tapo.py)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from .plugins import Plugins
from .store import Store
from .tapo import TapoPlugs

log = logging.getLogger("plugs")


class Plugs:
    def __init__(self, store: Store, plugins: Plugins, legacy: TapoPlugs) -> None:
        self.store, self.plugins, self.legacy = store, plugins, legacy

    async def set(self, ref: str, on: bool, auto_off: int | None = None) -> dict[str, Any]:
        if ref.startswith("dev_"):
            return await self.plugins.plug_set(ref, on, auto_off)
        return await self.legacy.set(ref, on, auto_off)

    def name(self, ref: str) -> str:
        d = self.plugins.device(ref)
        return d["name"] if d else ref

    def legacy_rooms(self) -> list[dict[str, Any]]:
        return [r for r in self.store.rooms if (r.get("heater") or {}).get("host")]

    async def adopt_tapo(self) -> list[dict[str, Any]]:
        """Moves rooms from the built-in Tapo support to the Tapo plugin. A room moves only after the plugin has read the
        state of its plug, so the heating keeps working either way."""
        p = self.plugins.installed.get("tapo")
        if not p:
            return []
        s = self.legacy.settings
        if not p.get("settings") and s.get("username") and s.get("password"):
            self.plugins.set_settings("tapo", {"username": s["username"], "password": s["password"]})

        async def one(room: dict[str, Any]) -> dict[str, Any]:
            host = room["heater"]["host"].lower()
            try:
                info = await self.plugins.test("tapo", {"host": host})
            except Exception as e:
                log.warning("%s: zásuvka %s zůstává na vestavěné podpoře Tapo: %s", room["name"], host, e)
                return {"room": room["name"], "ok": False, "error": str(e) or type(e).__name__}
            d = next((d for d in self.plugins.devices if d["plugin"] == "tapo" and d["config"].get("host") == host), None)
            if not d:
                d = self.plugins.save_device("tapo", "plug", (info["name"] or f"Zásuvka {room['name']}")[:40], {"host": host}, info=info)
            room["heater"] = {"device": d["id"], "enabled": room["heater"].get("enabled", True)}
            self.store.save()
            log.info("%s: zásuvka %s převedena na plugin Tapo", room["name"], host)
            return {"room": room["name"], "ok": True}
        return list(await asyncio.gather(*(one(r) for r in self.legacy_rooms())))
