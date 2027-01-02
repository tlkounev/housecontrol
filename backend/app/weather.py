"""Outdoor temperature and forecast from the internet (Open-Meteo, no API key) for the house location set in Settings.

Only rounded coordinates leave the backend: ~1 km to Open-Meteo / MET Norway, ~100 m to Photon (name of the
town or village for the outdoor tile). The exact location stays in /data/config.json.
"""
import asyncio
import os
import logging
import time
from typing import Any

import httpx

from .store import Store

log = logging.getLogger("weather")
URL = os.environ.get("OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast")
INTERVAL = 900
FORECAST_DAYS = 14
RAIN_TTL = 1800


FORECAST_TTL = 1800
PHOTON_URL = os.environ.get("PHOTON_URL", "https://photon.komoot.io")
MET_URL = os.environ.get("MET_URL", "https://api.met.no/weatherapi/locationforecast/2.0/complete")
# MET Norway terms: outside the Nordic region a forecast may be fetched at most every 3 hours
TTL = {"yr": 3 * 3600}
# id -> (name, Open-Meteo model); "yr" comes from MET Norway directly
SOURCES: dict[str, tuple[str, str | None]] = {
    "ecmwf": ("ECMWF", "ecmwf_ifs"),
    "icon": ("ICON", "icon_seamless"),
    "aladin": ("ALADIN", "chmi_aladin_seamless"),
    "gfs": ("GFS", "gfs_seamless"),
    "yr": ("Yr.no", None),
}


def fnum(v: Any) -> float | None:
    """Only numbers from outside services (the UI puts them into the page)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def parse_open_meteo(j: dict[str, Any]) -> list[dict[str, Any]]:
    """Open-Meteo hourly column arrays -> rows {ts, temp, code, day, rain, pp}; hours past the model's range are dropped."""
    h = j.get("hourly") or {}
    times = h.get("time") or []
    col = lambda k: h.get(k) or [None] * len(times)  # noqa: E731
    t, code, day, rain, pp, hum = (col(k) for k in ("temperature_2m", "weather_code", "is_day", "precipitation",
                                                    "precipitation_probability", "relative_humidity_2m"))
    return [{"ts": int(ts), "temp": fnum(t[i]), "code": int(code[i]) if fnum(code[i]) is not None else None,
             "day": int(day[i]) if fnum(day[i]) is not None else None, "rain": fnum(rain[i]), "pp": fnum(pp[i]),
             "hum": fnum(hum[i]), "h": 1}
            for i, ts in enumerate(times) if fnum(t[i]) is not None and fnum(ts) is not None]


# MET Norway symbol (without _day/_night) -> WMO weather code, so all sources share one icon mapping
MET_CODES = {"clearsky": 0, "fair": 1, "partlycloudy": 2, "cloudy": 3, "fog": 45,
             "lightrain": 61, "rain": 63, "heavyrain": 65, "lightrainshowers": 80, "rainshowers": 81, "heavyrainshowers": 82,
             "lightsleet": 66, "sleet": 66, "heavysleet": 67, "lightsleetshowers": 66, "sleetshowers": 66, "heavysleetshowers": 67,
             "lightsnow": 71, "snow": 73, "heavysnow": 75, "lightsnowshowers": 85, "snowshowers": 85, "heavysnowshowers": 86}


def met_code(symbol: str | None) -> tuple[int | None, int | None]:
    if not symbol:
        return None, None
    base, _, part = symbol.partition("_")
    day = 0 if part == "night" else 1 if part in ("day", "polartwilight") else None
    if "thunder" in base:
        return (96 if any(w in base for w in ("rain", "sleet", "snow")) else 95), day
    return MET_CODES.get(base), day


def parse_met(j: dict[str, Any]) -> list[dict[str, Any]]:
    """MET Norway locationforecast/complete -> rows; hourly for ~2.5 days, then 6-hour steps (h = hours the row covers)."""
    from datetime import datetime
    out = []
    for e in (j.get("properties") or {}).get("timeseries") or []:
        d = e.get("data") or {}
        inst = (d.get("instant") or {}).get("details") or {}
        temp = inst.get("air_temperature")
        nxt, hrs = (d.get("next_1_hours"), 1) if d.get("next_1_hours") else (d.get("next_6_hours"), 6)
        if fnum(temp) is None or not nxt:
            continue
        code, day = met_code((nxt.get("summary") or {}).get("symbol_code"))
        det = nxt.get("details") or {}
        row = {"ts": int(datetime.fromisoformat(e["time"].replace("Z", "+00:00")).timestamp()), "temp": fnum(temp),
               "code": code, "day": day, "rain": fnum(det.get("precipitation_amount")), "pp": fnum(det.get("probability_of_precipitation")),
               "hum": fnum(inst.get("relative_humidity")), "h": hrs}
        if fnum(det.get("probability_of_thunder")) is not None:
            row["thunder"] = fnum(det["probability_of_thunder"])
        out.append(row)
    return out


class Weather:
    def __init__(self, store: Store, version: str = "dev") -> None:
        self.store, self.version = store, version
        self.current: dict[str, Any] | None = None
        self.error: str | None = None
        self.fc_cache: dict[tuple, dict[str, Any]] = {}
        self.fc_locks: dict[str, asyncio.Lock] = {}
        self.rained: tuple[Any, float, float] | None = None  # place, when, mm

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

    async def ensure_place(self, version: str = "dev") -> None:
        """Name of the town/village at the house location (for the outdoor tile), via Photon reverse geocoding."""
        loc = self.location
        if not loc or loc.get("place") is not None:
            return
        try:
            ua = {"User-Agent": f"housecontrol/{version} github.com/tlkounev/housecontrol"}
            async with httpx.AsyncClient(timeout=10, headers=ua) as c:
                r = await c.get(PHOTON_URL + "/reverse", params={"lat": round(loc["lat"], 3), "lon": round(loc["lon"], 3), "limit": 1})
                r.raise_for_status()
                feats = r.json().get("features") or []
            p = (feats[0].get("properties") or {}) if feats else {}
            loc["place"] = p.get("city") or p.get("town") or p.get("village") or p.get("locality") or p.get("district") or ""
            self.store.save()
        except Exception as e:
            log.warning("Název místa: %s", e)

    async def fetch(self) -> None:
        loc = self.location
        if not loc:
            return
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(URL, params={"latitude": round(loc["lat"], 2), "longitude": round(loc["lon"], 2),
                                             "current": "temperature_2m,relative_humidity_2m,weather_code,is_day",
                                             "timezone": "UTC"})
                r.raise_for_status()
                cur = r.json()["current"]
            self.current = {"temp": cur["temperature_2m"], "hum": cur.get("relative_humidity_2m"),
                            "code": cur.get("weather_code"), "day": cur.get("is_day"), "ts": time.time()}
            self.error = None
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log.warning("Open-Meteo: %s", self.error)

    # --- forecasts from several sources, fetched on demand and cached --------------------------
    async def forecast_of(self, source: str, version: str) -> dict[str, Any]:
        if source not in SOURCES:
            raise ValueError("Neznámý zdroj předpovědi")
        loc = self.location
        if not loc:
            return {"hourly": [], "error": None}
        key = (source, round(loc["lat"], 2), round(loc["lon"], 2))
        hit = self.fc_cache.get(key)
        if hit and time.time() - hit["ts"] < TTL.get(source, FORECAST_TTL):
            return hit
        lock = self.fc_locks.setdefault(source, asyncio.Lock())
        async with lock:
            hit = self.fc_cache.get(key)
            if hit and time.time() - hit["ts"] < TTL.get(source, FORECAST_TTL):
                return hit
            try:
                async with httpx.AsyncClient(timeout=20, headers={
                        "User-Agent": f"housecontrol/{version} github.com/tlkounev/housecontrol"}) as c:
                    if source == "yr":
                        r = await c.get(MET_URL, params={"lat": key[1], "lon": key[2]})
                        r.raise_for_status()
                        rows = parse_met(r.json())
                    else:
                        r = await c.get(URL, params={"latitude": key[1], "longitude": key[2], "models": SOURCES[source][1],
                                                     "hourly": "temperature_2m,relative_humidity_2m,precipitation_probability,"
                                                               "precipitation,weather_code,is_day",
                                                     "forecast_days": FORECAST_DAYS, "timezone": "UTC", "timeformat": "unixtime"})
                        r.raise_for_status()
                        rows = parse_open_meteo(r.json())
                res = {"hourly": rows, "error": None, "ts": time.time()}
                self.fc_cache[key] = res
                return res
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                log.warning("Forecast %s: %s", source, err)
                if hit:  # keep showing the last good forecast
                    return {**hit, "error": err}
                return {"hourly": [], "error": err}

    async def rain(self) -> float | None:
        """mm in the last 24 and the next 12 hours; None = not known"""
        loc = self.location
        if not loc:
            return None
        key = (round(loc["lat"], 2), round(loc["lon"], 2))
        if self.rained and self.rained[0] == key and time.time() - self.rained[1] < RAIN_TTL:
            return self.rained[2]
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(URL, params={"latitude": key[0], "longitude": key[1], "hourly": "precipitation", "past_days": 2,
                                             "forecast_days": 2, "timezone": "UTC", "timeformat": "unixtime"})
                r.raise_for_status()
                h, now = r.json()["hourly"], time.time()
            mm = sum(v for t, v in zip(h["time"], h["precipitation"], strict=False)
                     if fnum(v) is not None and now - 86400 <= t <= now + 12 * 3600)
        except Exception as e:
            log.warning("Déšť: %s: %s", type(e).__name__, e)
            return None
        self.rained = (key, time.time(), round(mm, 1))
        return self.rained[2]

    def public(self) -> dict[str, Any] | None:
        """Current weather at the house; when the current-conditions request fails, the hour from a cached forecast."""
        c = self.current
        if c and time.time() - c["ts"] <= 3 * INTERVAL:
            return {"temp": c["temp"], "hum": c["hum"], "code": c.get("code"), "day": c.get("day"), "age": round(time.time() - c["ts"])}
        return self.forecast_now()

    def forecast_now(self) -> dict[str, Any] | None:
        loc = self.location
        if not loc:
            return None
        now = time.time()
        for src in SOURCES:
            f = self.fc_cache.get((src, round(loc["lat"], 2), round(loc["lon"], 2)))
            if not f:
                continue
            for h in f["hourly"]:
                if h["ts"] <= now < h["ts"] + h.get("h", 1) * 3600 and h.get("temp") is not None:
                    return {"temp": h["temp"], "hum": None, "code": h.get("code"), "day": h.get("day"),
                            "age": round(now - f["ts"]), "forecast": SOURCES[src][0]}
        return None

    async def loop(self) -> None:
        while True:
            await self.fetch()
            await self.ensure_place(self.version)
            if self.error and self.location:  # keep an outdoor value from a forecast when current conditions fail
                for src in ("ecmwf", "icon", "yr"):
                    if not (await self.forecast_of(src, self.version)).get("error"):
                        break
            await asyncio.sleep(INTERVAL)
