"""Outdoor temperature and forecast from the internet (Open-Meteo, no API key) for the house location set in Settings.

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
FORECAST_DAYS = 14


def _rows(block: dict[str, Any], names: dict[str, str]) -> list[dict[str, Any]]:
    """Open-Meteo column arrays → list of rows {ts, ...} (ts = unix time of the hour / local midnight)."""
    times = block.get("time") or []
    return [{"ts": t, **{short: (block.get(k) or [None] * len(times))[i] for k, short in names.items()}}
            for i, t in enumerate(times)]


class Weather:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.current: dict[str, Any] | None = None
        self.error: str | None = None
        self.forecast: dict[str, Any] | None = None

    @property
    def location(self) -> dict[str, Any] | None:
        loc = self.store.data.get("location")
        return loc if isinstance(loc, dict) and loc.get("lat") is not None else None

    def set_location(self, lat: float | None, lon: float | None) -> None:
        if lat is None or lon is None:
            self.store.data["location"] = None
            self.current = None
            self.forecast = None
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
                                             "current": "temperature_2m,relative_humidity_2m,weather_code,is_day",
                                             "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,is_day",
                                             "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,"
                                                      "precipitation_probability_max,wind_speed_10m_max",
                                             "forecast_days": FORECAST_DAYS, "timezone": "auto", "timeformat": "unixtime"})
                r.raise_for_status()
                j = r.json()
            cur = j["current"]
            self.current = {"temp": cur["temperature_2m"], "hum": cur.get("relative_humidity_2m"),
                            "code": cur.get("weather_code"), "day": cur.get("is_day"), "ts": time.time()}
            self.forecast = {"hourly": _rows(j.get("hourly") or {}, {"temperature_2m": "temp", "precipitation_probability": "pp",
                                                                      "precipitation": "rain", "weather_code": "code", "is_day": "day"}),
                             "daily": _rows(j.get("daily") or {}, {"temperature_2m_max": "tmax", "temperature_2m_min": "tmin",
                                                                    "weather_code": "code", "precipitation_sum": "rain",
                                                                    "precipitation_probability_max": "pp", "wind_speed_10m_max": "wind"}),
                             "ts": time.time()}
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log.warning("Open-Meteo: %s", self.error)

    def public(self) -> dict[str, Any] | None:
        c = self.current
        if not c or time.time() - c["ts"] > 3 * INTERVAL:
            return None
        return {"temp": c["temp"], "hum": c["hum"], "code": c.get("code"), "day": c.get("day"), "age": round(time.time() - c["ts"])}

    def forecast_public(self) -> dict[str, Any]:
        f = self.forecast
        if not f or time.time() - f["ts"] > 6 * 3600:
            return {"hourly": [], "daily": [], "error": self.error}
        now = time.time()
        return {"hourly": [h for h in f["hourly"] if h["ts"] > now - 3600][:48], "daily": f["daily"],
                "age": round(now - f["ts"]), "error": self.error}

    async def loop(self) -> None:
        while True:
            await self.fetch()
            await asyncio.sleep(INTERVAL)
