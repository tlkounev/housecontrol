"""Outdoor temperature from the internet (Open-Meteo, no API key) for the house location set in Settings.

Only the rounded coordinates (~1 km) are sent to api.open-meteo.com; the location is stored in /data/config.json.
"""
import asyncio
import logging
import time
from typing import Any

import httpx

from .store import Store

log = logging.getLogger("weather")
URL = "https://api.open-meteo.com/v1/forecast"
INTERVAL = 900


class Weather:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.current: dict[str, Any] | None = None
        self.error: str | None = None

    @property
    def location(self) -> dict[str, Any] | None:
        loc = self.store.data.get("location")
        return loc if isinstance(loc, dict) and loc.get("lat") is not None else None

    def set_location(self, lat: float | None, lon: float | None) -> None:
        if lat is None or lon is None:
            self.store.data["location"] = None
            self.current = None
        else:
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Neplatné souřadnice")
            self.store.data["location"] = {"lat": round(lat, 4), "lon": round(lon, 4)}
        self.store.save()

    async def fetch(self) -> None:
        loc = self.location
        if not loc:
            return
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(URL, params={"latitude": round(loc["lat"], 2), "longitude": round(loc["lon"], 2),
                                             "current": "temperature_2m,relative_humidity_2m", "timezone": "UTC"})
                r.raise_for_status()
                cur = r.json()["current"]
            self.current = {"temp": cur["temperature_2m"], "hum": cur.get("relative_humidity_2m"), "ts": time.time()}
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log.warning("Open-Meteo: %s", self.error)

    def public(self) -> dict[str, Any] | None:
        c = self.current
        if not c or time.time() - c["ts"] > 3 * INTERVAL:
            return None
        return {"temp": c["temp"], "hum": c["hum"], "age": round(time.time() - c["ts"])}

    async def loop(self) -> None:
        while True:
            await self.fetch()
            await asyncio.sleep(INTERVAL)
