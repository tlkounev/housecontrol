"""TP-Link Tapo Wi-Fi plugs (P100, P110, P1xxM …) over the local network with python-kasa.

Tapo plugs need the Tapo account e-mail and password for the local (KLAP) handshake; they are stored
in /data/config.json ("tapo") and never returned by the API.
"""
import asyncio
import logging
from typing import Any

from .store import Store

log = logging.getLogger("tapo")


class TapoPlugs:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.devices: dict[str, Any] = {}
        self.lock = asyncio.Lock()

    @property
    def settings(self) -> dict[str, Any]:
        return self.store.data.setdefault("tapo", {"username": "", "password": ""})

    def public_settings(self) -> dict[str, Any]:
        return {"username": self.settings.get("username", ""), "password_set": bool(self.settings.get("password"))}

    def update_settings(self, body: dict[str, Any]) -> None:
        if "username" in body:
            self.settings["username"] = str(body["username"]).strip()
        if body.get("password"):
            self.settings["password"] = str(body["password"])
        self.store.save()
        self.devices.clear()

    async def _device(self, host: str):
        from kasa import Credentials, Discover  # imported lazily: only needed when a plug is configured

        dev = self.devices.get(host)
        if dev is None:
            s = self.settings
            if not s.get("username") or not s.get("password"):
                raise RuntimeError("Chybí přihlášení k účtu Tapo (Nastavení → Zásuvky Tapo)")
            dev = await Discover.discover_single(host, credentials=Credentials(s["username"], s["password"]), discovery_timeout=5)
            if dev is None:
                raise RuntimeError(f"Zásuvka {host} neodpovídá")
            self.devices[host] = dev
        return dev

    async def _call(self, host: str, fn):
        async with self.lock:
            for attempt in (1, 2):
                try:
                    dev = await self._device(host)
                    await dev.update()
                    return await fn(dev)
                except RuntimeError:
                    raise
                except Exception as e:
                    old = self.devices.pop(host, None)
                    if old is not None:
                        try:
                            await old.disconnect()
                        except Exception:
                            pass
                    if attempt == 2:
                        raise RuntimeError(f"Zásuvka {host}: {e or type(e).__name__}") from e

    async def state(self, host: str) -> dict[str, Any]:
        async def read(dev):
            return {"on": bool(dev.is_on), "model": dev.model, "alias": dev.alias}
        return await self._call(host, read)

    async def set(self, host: str, on: bool) -> None:
        async def switch(dev):
            if bool(dev.is_on) != on:
                await (dev.turn_on() if on else dev.turn_off())
        await self._call(host, switch)
