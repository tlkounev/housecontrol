"""The backend's own address in the home network, for the Android app (nobody types it in).

A container does not see the host's address or published port, but every browser and phone at home does: the Host
header of a logged-in request that came straight from the home network is that address. The first account can only
be created from the home network, so it is known from the start.

The app must not talk to whatever sits on the same private address in another network, so it asks for a proof first:
HMAC of its random challenge with a key it got over the logged-in connection."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from .store import Store

log = logging.getLogger("lanaddr")

KEEP = 3600  # s; a host with two addresses (cable and Wi-Fi) must not make the stored one flap


class LanAddress:
    def __init__(self, store: Store, nets: Callable[[], list]) -> None:
        self.store, self.nets, self.seen = store, nets, 0.0

    @property
    def data(self) -> dict[str, Any]:
        d = self.store.data.setdefault("lan", {})
        if not d.get("key"):
            d["key"] = secrets.token_hex(32)
            self.store.save()
        return d

    def learn(self, host: str | None) -> None:
        """`host` = Host header of a logged-in request straight from the home network."""
        m = re.fullmatch(r"(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?", host or "")
        if not m:
            return
        try:
            ip = ipaddress.ip_address(m[1])
        except ValueError:
            return
        if ip.is_loopback or not any(ip in n for n in self.nets()):
            return
        url, now = f"http://{ip}" + (f":{m[2]}" if m[2] and m[2] != "80" else ""), time.time()
        if url == self.data.get("url"):
            self.seen = now
        elif not self.data.get("url") or now - self.seen > KEEP:
            log.info("Adresa backendu v domácí síti: %s", url)
            self.data["url"], self.seen = url, now
            self.store.save()

    def public(self) -> dict[str, Any]:
        return {"url": self.data.get("url"), "key": self.data["key"]}

    def proof(self, challenge: str) -> str:
        return hmac.new(self.data["key"].encode(), b"lan:" + challenge.encode(), hashlib.sha256).hexdigest()
