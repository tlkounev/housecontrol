"""TP-Link Tapo Wi-Fi plugs (P100, P110, P1xxM …) over the local network with python-kasa.

Tapo plugs need the Tapo account e-mail and password for the local (KLAP) handshake; they are stored
in /data/config.json ("tapo") and never returned by the API.
"""
import asyncio
import logging
from typing import Any

from .store import Store

log = logging.getLogger("tapo")
AUTH_ERROR = "Zásuvka odmítla přihlášení – zkontroluj e-mail a heslo účtu Tapo (stejné jako v aplikaci Tapo)"


class TapoPlugs:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.devices: dict[str, Any] = {}
        self.locks: dict[str, asyncio.Lock] = {}  # one per plug: an unreachable plug does not hold up the others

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
        from kasa import AuthenticationError, Credentials, Discover  # imported lazily: only needed when a plug is configured

        dev = self.devices.get(host)
        if dev is None:
            s = self.settings
            if not s.get("username") or not s.get("password"):
                raise RuntimeError("Chybí přihlášení k účtu Tapo (Nastavení → Zásuvky Tapo)")
            creds = Credentials(s["username"], s["password"])
            first: Exception | None = None
            try:  # UDP discovery first (tells the protocol), then a direct connection – some networks drop the UDP reply
                dev = await Discover.discover_single(host, credentials=creds, discovery_timeout=5, timeout=10)
            except AuthenticationError as e:
                raise RuntimeError(AUTH_ERROR) from e
            except Exception as e:
                first = e
                dev = None
            if dev is None:
                log.info("Zásuvka %s: hledání bez odpovědi (%s), zkouším přímé připojení", host, first)
                try:
                    dev = await Discover.try_connect_all(host, credentials=creds, timeout=10)
                except AuthenticationError as e:
                    raise RuntimeError(AUTH_ERROR) from e
            if dev is None and first is not None and ("TPAP" in str(first) or type(first).__name__ == "UnsupportedEncryptionError"):
                raise RuntimeError("Zásuvka používá nové šifrování, které místní ovládání nepodporuje – v aplikaci Tapo zapni "
                                   "„Kompatibilita s třetími stranami“ a zkus to znovu")
            if dev is None:
                raise RuntimeError(f"Zásuvka {host} neodpovídá – zkontroluj IP adresu a že je backend ve stejné síti"
                                   + (f" ({first})" if first else ""))
            self.devices[host] = dev
        return dev

    async def _call(self, host: str, fn):
        async with self.locks.setdefault(host, asyncio.Lock()):
            for attempt in (1, 2):
                try:
                    dev = await self._device(host)
                    await dev.update()
                    return await fn(dev)
                except RuntimeError:
                    raise
                except Exception as e:
                    from kasa import AuthenticationError
                    if isinstance(e, AuthenticationError):
                        self.devices.pop(host, None)
                        raise RuntimeError(AUTH_ERROR) from e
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

    async def set(self, host: str, on: bool, auto_off: int | None = None) -> dict[str, Any]:
        """Switches the plug. auto_off: minutes after which the plug switches itself off (safety when the backend is
        gone), None = no auto-off. Returns {"auto_off": supported, "remain": seconds until the auto-off or None}."""
        async def switch(dev):
            from kasa import Module
            ao = dev.modules.get(Module.AutoOff)
            out: dict[str, Any] = {"auto_off": ao is not None, "remain": None}
            if ao is not None:
                want = auto_off is not None
                if bool(ao.enabled) != want or (want and int(ao.delay) != auto_off):
                    await ao.call("set_auto_off_config", {"enable": want, "delay_min": auto_off if want else int(ao.delay)})
                    log.info("Zásuvka %s: automatické vypnutí %s", host, f"po {auto_off} min" if want else "vypnuto")
            if bool(dev.is_on) != on:
                await (dev.turn_on() if on else dev.turn_off())
                if on and auto_off is not None and ao is not None:
                    out["remain"] = auto_off * 60
            elif on and ao is not None and dev.sys_info.get("auto_off_status") == "on":
                out["remain"] = int(dev.sys_info.get("auto_off_remain_time") or 0)
            return out
        return await self._call(host, switch)
