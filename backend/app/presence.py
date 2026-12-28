"""Presence: phones with the Android app report whether they are inside the radius around the house.

When every registered phone is away (and the feature is on), all heated rooms – heating by an AC or by a heater
plug, whatever their regulation – use the away temperature (if it is lower than the room's own one).
As soon as one phone comes home, the rooms go back to their own temperatures.

A phone counts as home when
- its last report came straight through the home network (not through the tunnel) less than LAN_TTL ago – the
  app reports every 15 minutes and tries the home address first, or
- it is inside the radius according to its last report, when that report is fresher than STALE.
A phone that has not reported for STALE (dead battery, app removed) is left out; a phone that has never reported
counts as home (as before). "Nobody home" needs at least one phone with a known state and must hold for the
away delay (setting "away_delay", minutes, default 3); coming home applies at once.

Each phone gets its own random token (only its SHA-256 is stored), used only for the two endpoints the app
calls in the background: /api/presence/config and /api/presence/report.
"""
import hashlib
import hmac
import os
import secrets
import time
from typing import Any

from .store import Store

DEFAULTS = {"enabled": False, "radius": 300, "away_temp": 17.0, "away_delay": 3}
LAN_TTL = 25 * 60
STALE = 12 * 3600


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Presence:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.changed_at = 0.0
        env = os.environ.get("PRESENCE_AWAY_DELAY")  # seconds, overrides the setting (tests)
        self.away_delay: float | None = float(env) if env else None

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
        if "away_delay" in body:
            m = float(body["away_delay"])
            if not 0 <= m <= 120:
                raise ValueError("Odpočet nepřítomnosti musí být 0–120 minut")
            p["away_delay"] = round(m, 1)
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

    def report(self, did: str, home: bool | None, lan: bool | None = None) -> None:
        """lan: True = the report came straight through the home network, False = the app could not reach the
        home address, None = unknown (no home address configured in the app)."""
        was = self.away
        d = self.data["devices"][did]
        now = time.time()
        before = self.device_state(d, now)[0]
        if home is not None:  # None = only "still alive" / home-network ping, the position state stays
            d["home"] = bool(home)
        if lan is True:
            # On the home network = at home, even when the position jumped out of the radius. Stored as the state, so
            # it also holds when the phone sleeps longer than LAN_TTL; only a report from elsewhere can say "away".
            d["home"] = True
            if d.get("far"):
                d["far"]["out"] = False
        d["ts"] = now
        if lan is True:
            d["lan_ts"] = now
        elif lan is False:
            d["lan_ts"] = None
        if self.device_state(d, now)[0] != before or not d.get("since"):
            d["since"] = now  # since when the phone is in its current state (home / away)
        self.store.save()
        if self.away != was:
            self.changed_at = now

    def set_far(self, did: str, far: Any) -> None:
        """{"r": radius the phone was given, "out": it is farther} – the phone says only this, not where it is."""
        if isinstance(far, dict) and isinstance(far.get("out"), bool) and far.get("r") == self.data.get("far_radius"):
            self.data["devices"][did]["far"] = {"r": far["r"], "out": far["out"]}

    def set_far_radius(self, radius: Any) -> None:
        """Own radius for planned cleaning; None = the radius of each user."""
        if radius is not None and (not isinstance(radius, int) or isinstance(radius, bool) or not 50 <= radius <= 50000):
            raise ValueError("Okruh musí být 50–50 000 m")
        self.data["far_radius"] = radius
        self.store.save()

    def far_unknown(self) -> int:
        """Phones that have not said yet whether they are farther (older version of the app)."""
        r = self.data.get("far_radius")
        return sum((d.get("far") or {}).get("r") != r for d in self.data["devices"].values()) if r else 0

    def all_out(self, now: float) -> bool:
        """Everybody has been away for at least the set delay; does not depend on "enabled", survives a restart."""
        states = [(self.device_state(d, now), d) for d in self.data["devices"].values()]
        known = [(h, d) for (h, _), d in states if h is not None]
        return (bool(known) and not any(h for h, _ in known) and not any(why == "new" for (_, why), _ in states)
                and now - max(d.get("since") or 0 for _, d in known) >= self.delay())

    def anyone(self, now: float) -> bool | None:
        """Somebody is at home; None = not known (no phones, or they have just left)."""
        if any(self.device_state(d, now)[0] for d in self.data["devices"].values()):
            return True
        return False if self.all_out(now) else None

    def everybody_far(self, now: float) -> bool:
        """All phones are outside the radius for cleaning (without an own one: outside the radius of each user) and none
        is on the home network; does not depend on "enabled"."""
        r, known = self.data.get("far_radius"), []
        for d in self.data["devices"].values():
            home, why = self.device_state(d, now)
            if why == "new":
                return False
            if home is not None:
                known.append(d.get("far") != {"r": r, "out": True} if r and why != "lan" else home)
        return bool(known) and not any(known)

    def set_loc(self, did: str, loc: dict[str, Any] | None) -> None:
        """Last position of a phone whose owner turned on sharing in the app (None = sharing off). Only
        administrators see it, on the house map."""
        d = self.data["devices"][did]
        if loc is None:
            if d.pop("loc", None) is not None:
                self.store.save()
            return
        d["loc"] = loc
        self.store.save()

    # --- state ------------------------------------------------------------------------------
    @property
    def all_away_since(self) -> float | None:
        """Since when nobody has been home – stored, so a backend restart does not start the delay again."""
        return self.data.get("all_away_since")

    @all_away_since.setter
    def all_away_since(self, v: float | None) -> None:
        if self.data.get("all_away_since") != v:
            self.data["all_away_since"] = v
            self.store.save()

    @staticmethod
    def device_state(d: dict[str, Any], now: float) -> tuple[bool | None, str]:
        """(home, why): home None = unknown (never reported or stale)."""
        if d.get("lan_ts") and now - d["lan_ts"] < LAN_TTL:
            return True, "lan"
        if d.get("home") is None or not d.get("ts") or now - d["ts"] >= STALE:
            return None, "stale" if d.get("ts") else "new"
        return bool(d["home"]), "radius"

    @property
    def away(self) -> bool:
        p = self.data
        now = time.time()
        states = [self.device_state(d, now) for d in p["devices"].values()]
        known = [h for h, _ in states if h is not None]
        all_away = bool(p["enabled"] and known and not any(known) and not any(w == "new" for _, w in states))
        if not all_away:
            if self.all_away_since is not None:
                self.all_away_since = None
            return False
        if self.all_away_since is None:
            self.all_away_since = now
        return now - self.all_away_since >= self.delay()

    def delay(self) -> float:
        return self.away_delay if self.away_delay is not None else float(self.data["away_delay"]) * 60

    def away_temp(self) -> float | None:
        return float(self.data["away_temp"]) if self.away else None

    def public(self) -> dict[str, Any]:
        p = self.data
        now = time.time()
        return {
            "enabled": p["enabled"], "radius": p["radius"], "away_temp": p["away_temp"], "away": self.away,
            "away_pending": bool(self.all_away_since) and not self.away, "away_delay": p["away_delay"],
            "away_left": max(0, round(self.all_away_since + self.delay() - now)) if self.all_away_since else None,
            "devices": [{"id": k, "name": d["name"], "user": d.get("user"), "radius": self.radius_for(d.get("user")),
                         "home": self.device_state(d, now)[0], "why": self.device_state(d, now)[1],
                         "age": round(now - d["ts"]) if d.get("ts") else None,
                         "state_age": round(now - d["since"]) if d.get("since") else None,
                         "loc": {**d["loc"], "age": round(now - d["loc"]["ts"])} if d.get("loc") else None}
                        for k, d in p["devices"].items()],
        }
