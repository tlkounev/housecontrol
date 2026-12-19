"""Presence: phones with the Android app report whether they are inside the radius around the house.

When every registered phone is away (and the feature is on), all heated rooms – heating by an AC or by a heater
plug, whatever their regulation – use the away temperature (if it is lower than the room's own one).
As soon as one phone comes home, the rooms go back to their own temperatures.

Each phone gets its own random token (only its SHA-256 is stored), used only for the two endpoints the app
calls in the background: /api/presence/config and /api/presence/report.
"""
import hashlib
import hmac
import secrets
import time
from typing import Any

from .store import Store

DEFAULTS = {"enabled": False, "radius": 300, "away_temp": 17.0}


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Presence:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.changed_at = 0.0

    @property
    def data(self) -> dict[str, Any]:
        p = self.store.data.setdefault("presence", {})
        for k, v in DEFAULTS.items():
            p.setdefault(k, v)
        p.setdefault("devices", {})
        return p

    # --- settings ---------------------------------------------------------------------------
    def update_settings(self, body: dict[str, Any]) -> None:
        p = self.data
        if "enabled" in body:
            p["enabled"] = bool(body["enabled"])
        if "radius" in body:
            r = int(body["radius"])
            if not 50 <= r <= 50000:
                raise ValueError("Okruh musí být 50–50 000 m")
            p["radius"] = r
        if "away_temp" in body:
            t = float(body["away_temp"])
            if not 5 <= t <= 30:
                raise ValueError("Teplota při nepřítomnosti musí být 5–30 °C")
            p["away_temp"] = round(t * 2) / 2
        self.store.save()

    # --- devices ----------------------------------------------------------------------------
    def register(self, name: str, user: str | None = None) -> tuple[str, str]:
        name = name.strip()[:40] or "Telefon"
        did, token = secrets.token_hex(6), secrets.token_urlsafe(32)
        self.data["devices"][did] = {"name": name, "user": user, "token": _h(token), "home": None, "ts": None, "created": time.time()}
        self.store.save()
        return did, token

    def radius_for(self, user: str | None) -> int:
        return int(self.data.setdefault("user_radius", {}).get(user or "", self.data["radius"]))

    def set_user_radius(self, user: str | None, radius: Any) -> None:
        r = int(radius)
        if not 50 <= r <= 50000:
            raise ValueError("Okruh musí být 50–50 000 m")
        self.data.setdefault("user_radius", {})[user or ""] = r
        self.store.save()

    def device_radius(self, did: str) -> int:
        return self.radius_for((self.data["devices"].get(did) or {}).get("user"))

    def remove_user(self, user: str) -> None:
        p = self.data
        p["devices"] = {k: d for k, d in p["devices"].items() if d.get("user") != user}
        p.setdefault("user_radius", {}).pop(user, None)
        self.store.save()

    def remove(self, did: str) -> bool:
        ok = self.data["devices"].pop(did, None) is not None
        if ok:
            self.store.save()
        return ok

    def device_for(self, token: str | None) -> tuple[str, dict[str, Any]] | None:
        if not token:
            return None
        h = _h(token)
        for did, d in self.data["devices"].items():
            if hmac.compare_digest(d.get("token", ""), h):
                return did, d
        return None

    def report(self, did: str, home: bool) -> None:
        was = self.away
        d = self.data["devices"][did]
        d["home"], d["ts"] = bool(home), time.time()
        self.store.save()
        if self.away != was:
            self.changed_at = time.time()

    # --- state ------------------------------------------------------------------------------
    @property
    def away(self) -> bool:
        p = self.data
        devs = list(p["devices"].values())
        return bool(p["enabled"] and devs and all(d.get("home") is False for d in devs))

    def away_temp(self) -> float | None:
        return float(self.data["away_temp"]) if self.away else None

    def public(self) -> dict[str, Any]:
        p = self.data
        now = time.time()
        return {
            "enabled": p["enabled"], "radius": p["radius"], "away_temp": p["away_temp"], "away": self.away,
            "devices": [{"id": k, "name": d["name"], "user": d.get("user"), "radius": self.radius_for(d.get("user")), "home": d.get("home"),
                         "age": round(now - d["ts"]) if d.get("ts") else None} for k, d in p["devices"].items()],
        }
