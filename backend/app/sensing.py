"""Tiles with sensors (opened doors and windows, smoke and CO detectors, air quality) and the log of what happened to them,
to gates and to locks."""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("sensing")
TILE_KINDS = {"contact": ("contact",), "smoke": ("smoke", "carbon_monoxide", "co"), "air": ("co2", "no2", "co", "pm25", "voc"),
              "leak": ("leak",), "motion": ("occupancy",)}
AIR = TILE_KINDS["air"]
YES_NO = ("contact", "smoke", "carbon_monoxide", "leak", "occupancy")
MEASURES = (*YES_NO, *AIR, "soil")  # soil: moisture in %, for irrigation
# up to the first number the air is good, up to the second one it is time to open a window, above it the air is bad
# co2 [ppm]: hygienic guide values of the German Environment Agency; no2 [µg/m³]: WHO, 24 hours (2021) and 1 hour (2010);
# co [ppm]: WHO, 8 hours (10 mg/m³) and 1 hour (35 mg/m³)
LIMITS = {"co2": (1000, 2000), "no2": (25, 200), "co": (9, 30)}
CO_ALARM = 50       # ppm, for a detector that reports only a number: where alarms by EN 50291 start to count the time
AIR_AGE = 3 * 3600  # s, an older value is not the air of now
OLD = 26 * 3600     # s without a word from a battery sensor: it reports at least once a day
RETENTION = 35 * 86400
AIR_EVERY = 300     # s between two samples of the air


def level(key: str, v: Any) -> int | None:
    """0 = good, 1 = open a window, 2 = bad"""
    if key not in LIMITS or isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    lo, hi = LIMITS[key]
    return 0 if v <= lo else 1 if v <= hi else 2


def alarms(values: dict[str, Any]) -> list[str]:
    out = ["smoke"] if values.get("smoke") is True else []
    co = values.get("co")
    if values.get("carbon_monoxide") is True or "carbon_monoxide" not in values and level("co", co) is not None and co >= CO_ALARM:
        out.append("co")
    return out


def tile_view(t: dict[str, Any], sensors: dict[str, Any], events: Events) -> dict[str, Any]:
    """The sensors of a tile and what they say together."""
    kind, out = t["kind"], []
    for name in t["sensors"]:
        s = sensors.get(name)
        vals, age = (s.data if s else {}), (s.age() if s else None)
        x: dict[str, Any] = {"name": name, "battery": vals.get("battery"), "low": vals.get("battery_low") is True}
        if kind == "contact":
            v = vals.get("contact")
            x |= {"online": bool(s) and isinstance(v, bool) and (age or 0) < OLD, "open": None if not isinstance(v, bool) else not v,
                  "since": events.since(f"sensor:{name}:contact")}
        elif kind == "smoke":
            known = any(k in vals for k in TILE_KINDS["smoke"])
            x |= {"online": bool(s) and known and (age or 0) < OLD, "alarm": alarms(vals), "co": vals.get("co"),
                  "since": max((events.since(f"sensor:{name}:{k}") or 0 for k in ("smoke", "carbon_monoxide")), default=0) or None}
        elif kind in ("leak", "motion"):
            key = TILE_KINDS[kind][0]
            v = vals.get(key)
            x |= {"online": bool(s) and isinstance(v, bool) and (age or 0) < OLD, "on": v if isinstance(v, bool) else None,
                  "since": events.since(f"sensor:{name}:{key}")}
        else:
            fresh = bool(s) and age is not None and age < AIR_AGE
            air = {k: vals[k] for k in AIR if fresh and isinstance(vals.get(k), (int, float)) and not isinstance(vals.get(k), bool)}
            x |= {"online": bool(air), "values": air, "levels": {k: level(k, v) for k, v in air.items()},
                  **{k: vals.get(k) if fresh else None for k in ("temperature", "humidity")}}
        out.append(x)
    view = {"id": t["id"], "name": t["name"], "kind": kind, "icon": t.get("icon", ""), "show": t.get("show", "text"), "sensors": out,
            "online": any(x["online"] for x in out)}
    if kind == "contact":
        view["open"] = sum(x["open"] is True for x in out)
    elif kind == "smoke":
        view["alarm"] = sorted({a for x in out for a in x["alarm"]}, reverse=True)
    elif kind in ("leak", "motion"):
        view["on"] = any(x["on"] for x in out if x["online"])
    else:  # the worst one is on the tile
        best = [(lv, -AIR.index(k), k, x["values"][k]) for x in out for k, lv in x["levels"].items() if lv is not None]
        rest = [(0, -AIR.index(k), k, v) for x in out for k, v in x["values"].items()]
        top = max(best or rest, default=None)
        view["main"] = {"key": top[2], "value": top[3], "level": top[0] if best else None} if top else None
    return view


class Events:
    """key ("sensor:<name>:contact", "gate:<id>", "lock:<id>") -> its changes: when, to what, by whom."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("CREATE TABLE IF NOT EXISTS events (key TEXT NOT NULL, ts INTEGER NOT NULL, value TEXT NOT NULL, who TEXT)")
            self.db.execute("CREATE INDEX IF NOT EXISTS events_key_ts ON events(key, ts)")
            self.db.execute("CREATE TABLE IF NOT EXISTS air (sensor TEXT NOT NULL, ts INTEGER NOT NULL, key TEXT NOT NULL,"
                            " v REAL NOT NULL)")
            self.db.execute("CREATE INDEX IF NOT EXISTS air_sensor_ts ON air(sensor, ts)")
            self.db.commit()
            rows = self.db.execute("SELECT key, value, MAX(ts) FROM events GROUP BY key").fetchall()
        self.last: dict[str, tuple[str, int]] = {k: (v, ts) for k, v, ts in rows}
        self.sampled = self.cleaned = 0.0

    def since(self, key: str) -> int | None:
        return self.last[key][1] if key in self.last else None

    def put(self, key: str, value: str, who: str | None = None) -> bool:
        """True when it is a change."""
        if key in self.last and self.last[key][0] == value:
            return False
        ts = int(time.time())
        self.last[key] = (value, ts)
        with self.lock:
            self.db.execute("INSERT INTO events (key, ts, value, who) VALUES (?,?,?,?)", (key, ts, value, who))
            self.db.commit()
        return True

    def of(self, keys: list[str], limit: int = 30) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(f"SELECT key, ts, value, who FROM events WHERE key IN ({','.join('?' * len(keys))})"
                                   " ORDER BY ts DESC, rowid DESC LIMIT ?", (*keys, limit)).fetchall()
        return [{"key": k, "ts": ts, "value": v, "who": who} for k, ts, v, who in rows]

    def renamed(self, old: str, new: str) -> None:
        with self.lock:
            for k in MEASURES:
                a, b = f"sensor:{old}:{k}", f"sensor:{new}:{k}"
                self.db.execute("UPDATE events SET key=? WHERE key=?", (b, a))
                if a in self.last:
                    self.last[b] = self.last.pop(a)
            self.db.execute("UPDATE air SET sensor=? WHERE sensor=?", (new, old))
            self.db.commit()

    def sample(self, sensors: dict[str, Any], more: dict[str, dict[str, float]] | None = None) -> None:
        """more: device id -> its values for a chart (the power of solar panels …), kept as "thing:<id>"."""
        now = time.time()
        if now - self.sampled < AIR_EVERY:
            return
        self.sampled = now
        rows = [(s.name, int(now), k, float(s.data[k])) for s in sensors.values() if s.last_seen and s.age() < AIR_AGE
                for k in AIR if isinstance(s.data.get(k), (int, float)) and not isinstance(s.data.get(k), bool)]
        rows += [(f"thing:{did}", int(now), k, float(v)) for did, vs in (more or {}).items() for k, v in vs.items()]
        with self.lock:
            self.db.executemany("INSERT INTO air (sensor, ts, key, v) VALUES (?,?,?,?)", rows)
            if now - self.cleaned > 86400:
                self.cleaned = now
                for table in ("events", "air"):
                    self.db.execute(f"DELETE FROM {table} WHERE ts < ?", (int(now) - RETENTION,))
            self.db.commit()

    def air(self, sensor: str, hours: int, points: int = 144) -> dict[str, list[dict[str, Any]]]:
        """Averages; a pause is None."""
        now = int(time.time())
        start, step = now - hours * 3600, max(AIR_EVERY, hours * 3600 // points)
        with self.lock:
            rows = self.db.execute("SELECT key, ts / ? AS b, AVG(v) FROM air WHERE sensor=? AND ts>=?"
                                   " GROUP BY key, b ORDER BY key, b", (step, sensor, start)).fetchall()
        out: dict[str, list[dict[str, Any]]] = {}
        for k, b, v in rows:
            line = out.setdefault(k, [])
            if line and b * step - line[-1]["ts"] > 3 * step:
                line.append({"ts": line[-1]["ts"] + step, "v": None})
            line.append({"ts": b * step + step // 2, "v": round(v, 1)})
        return out
