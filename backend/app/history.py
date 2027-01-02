"""Temperature and AC history per room (SQLite in DATA_DIR/history.db, kept for 35 days).

A sample per room every minute plus an extra one whenever the AC's power, mode or target changes,
so the switching times are exact. Queries return a downsampled temperature series and the
intervals during which the AC was switched on (with its mode).
"""
import asyncio
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .registry import Registry
from .store import Store

log = logging.getLogger("history")
RETENTION_DAYS = 35
SAMPLE_INTERVAL = 60
GAP = 600  # longer pause between samples (backend stopped) breaks lines and intervals


class History:
    def __init__(self, path: Path, reg: Registry, store: Store, sensor_max_age: int = 1800, weather=None) -> None:
        self.reg, self.store, self.sensor_max_age, self.weather = reg, store, sensor_max_age, weather
        self.heater_state = None  # callable(room) -> bool | None
        self.valve_temp = None    # callable(room) -> °C | None
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            # WAL + NORMAL: far fewer flushes on the SD card, still crash-safe for a history table
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            self.db.execute("""CREATE TABLE IF NOT EXISTS samples (
                room TEXT NOT NULL, ts INTEGER NOT NULL, temp REAL, t_sensor REAL, t_ac REAL, hum REAL,
                power INTEGER, mode TEXT, target REAL, outdoor REAL)""")
            self.db.execute("CREATE INDEX IF NOT EXISTS samples_room_ts ON samples(room, ts)")
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(samples)")}
            if "ac_target" not in cols:  # 0.1.8: target actually set on the AC (differs with sensor regulation)
                self.db.execute("ALTER TABLE samples ADD COLUMN ac_target REAL")
            if "idle" not in cols:  # 0.1.90: heating is on, only waiting for the room to cool down
                self.db.execute("ALTER TABLE samples ADD COLUMN idle INTEGER")
            self.db.commit()
        self.last: dict[str, tuple] = {}  # room -> (power, mode, target) last recorded

    # --- recording ---------------------------------------------------------------------
    def snapshot(self, room: dict[str, Any]) -> dict[str, Any]:
        s = self.reg.sensors.get(room.get("sensor") or "")
        ac = self.reg.acs.get(room.get("ac") or "")
        st = ac.state if ac else {}
        online = bool(ac and (ac.online if ac.online is not None else ac.last_seen))
        t_sensor = s.temperature if s and s.temperature is not None and (s.age() or 1e9) <= self.sensor_max_age else None
        if not room.get("sensor") and room.get("temp_from") == "valves" and self.valve_temp:
            t_sensor = self.valve_temp(room)
        hum = s.data.get("humidity") if s and t_sensor is not None else None
        t_ac = st.get("indoor") if online and isinstance(st.get("indoor"), (int, float)) else None
        if (room.get("sensor") or room.get("temp_from") == "valves") and room.get("temp_source") != "ac":
            temp = t_sensor  # never mix in the AC's own sensor (it reads several °C warmer when heating)
        else:
            temp = t_ac if t_ac is not None else t_sensor
        power = bool(st.get("power")) if online else None
        mode = st.get("mode") if power else None
        if not ac and room.get("heater") and self.heater_state:  # room heated only by a plug
            on = self.heater_state(room)
            power, mode = (None, None) if on is None else (on, "heat" if on else None)
        # the desired temperature still applies although nothing heats right now
        waits = isinstance(room.get("idle"), dict) and room["idle"].get("ac") == room.get("ac")
        idle = not power and (waits or bool((room.get("heater") or {}).get("enabled")))
        return {
            "idle": int(idle), "temp": temp, "t_sensor": t_sensor, "t_ac": t_ac, "hum": hum if isinstance(hum, (int, float)) else None,
            "power": None if power is None else int(power), "mode": mode,
            # desired ROOM temperature; with sensor regulation the AC itself is set higher/lower (ac_target)
            "target": room.get("target") if isinstance(room.get("target"), (int, float)) else
                      (st.get("target") if online and isinstance(st.get("target"), (int, float)) else None),
            "ac_target": st.get("target") if online and isinstance(st.get("target"), (int, float)) else None,
            "outdoor": st.get("outdoor") if online and isinstance(st.get("outdoor"), (int, float)) else None,
        }

    def record(self, room_id: str, row: dict[str, Any], ts: float | None = None) -> None:
        self.record_many([(room_id, row)], ts)

    def record_many(self, rows: list[tuple[str, dict[str, Any]]], ts: float | None = None) -> None:
        """All samples of one round in one transaction (one write to the card instead of one per room)."""
        t = int(ts or time.time())
        with self.lock:
            self.db.executemany(
                "INSERT INTO samples (room, ts, temp, t_sensor, t_ac, hum, power, mode, target, outdoor, ac_target, idle)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                [(rid, t, r["temp"], r["t_sensor"], r["t_ac"], r["hum"], r["power"], r["mode"], r["target"], r["outdoor"],
                  r.get("ac_target"), r.get("idle")) for rid, r in rows])
            self.db.commit()
        for rid, r in rows:
            self.last[rid] = (r["power"], r["mode"], r["target"], r.get("ac_target"))

    def collect(self) -> list[tuple[str, dict[str, Any]]]:
        """Snapshot of all rooms and temperature sources – runs in the event loop (the registry changes there)."""
        rows = []
        for room in self.store.rooms:
            row = self.snapshot(room)
            if row["temp"] is not None or row["power"] is not None:
                rows.append((room["id"], row))
        # temperature sources (outdoor chart): AC outdoor units, Zigbee sensors, weather
        for key, t, h in self.sources():
            rows.append((key, {"temp": t, "t_sensor": None, "t_ac": None, "hum": h, "power": None, "mode": None,
                               "target": None, "outdoor": None}))
        return rows

    def sample_all(self) -> None:
        self.record_many(self.collect())

    def sources(self) -> list[tuple[str, float, float | None]]:
        out = []
        for ac in self.reg.acs.values():
            online = ac.online if ac.online is not None else bool(ac.last_seen)
            v = ac.state.get("outdoor")
            if online and isinstance(v, (int, float)):
                out.append((f"src:ac:{ac.id}", float(v), None))
        for s in self.reg.sensors.values():
            if s.temperature is not None and (s.age() or 1e9) <= self.sensor_max_age:
                h = s.data.get("humidity")
                out.append((f"src:sensor:{s.name}", s.temperature, h if isinstance(h, (int, float)) else None))
        w = self.weather.public() if self.weather else None
        if w and isinstance(w.get("temp"), (int, float)):
            out.append(("src:weather", float(w["temp"]), w.get("hum")))
        return out

    async def on_ac(self, ac_id: str) -> None:
        """Extra sample right when an AC changes power, mode or target."""
        for room in self.store.rooms:
            if room.get("ac") != ac_id:
                continue
            row = self.snapshot(room)
            key = (row["power"], row["mode"], row["target"], row.get("ac_target"))
            if self.last.get(room["id"]) != key:
                self.last[room["id"]] = key
                await asyncio.to_thread(self.record, room["id"], row)

    async def loop(self) -> None:
        last_cleanup = 0.0
        while True:
            try:
                rows = self.collect()
                if rows:
                    await asyncio.to_thread(self.record_many, rows)
                if time.time() - last_cleanup > 86400:
                    with self.lock:
                        self.db.execute("DELETE FROM samples WHERE ts < ?", (int(time.time()) - RETENTION_DAYS * 86400,))
                        self.db.commit()
                    last_cleanup = time.time()
            except Exception:
                log.exception("history sample")
            await asyncio.sleep(SAMPLE_INTERVAL - time.time() % SAMPLE_INTERVAL)

    # --- queries -----------------------------------------------------------------------
    def query(self, room_id: str, start: int, end: int, max_points: int = 720) -> dict[str, Any]:
        with self.lock:
            rows = self.db.execute(
                "SELECT ts, temp, hum, power, mode, target, ac_target, idle FROM samples WHERE room=? AND ts>=? AND ts<=? ORDER BY ts",
                (room_id, start - GAP, end),
            ).fetchall()
            first = self.db.execute("SELECT MIN(ts) FROM samples WHERE room=?", (room_id,)).fetchone()[0]

        # intervals with the AC switched on (from raw samples, so switching times stay exact)
        runs: list[dict[str, Any]] = []
        cur = None
        prev_ts = None
        for ts, _t, _h, power, mode, _tg, _at, _i in rows:
            if cur and prev_ts is not None and ts - prev_ts > GAP:  # backend was down
                cur["end"] = prev_ts + SAMPLE_INTERVAL
                runs.append(cur)
                cur = None
            on = bool(power) and mode not in (None, "off")
            if cur and (not on or mode != cur["mode"]):
                cur["end"] = ts
                runs.append(cur)
                cur = None
            if on and not cur:
                cur = {"start": ts, "mode": mode}
            prev_ts = ts
        if cur:
            cur["end"] = min(int(time.time()), (prev_ts or cur["start"]) + SAMPLE_INTERVAL)
            runs.append(cur)
        merged: list[dict[str, Any]] = []
        for r in runs:  # restarts and short mode flips must not split one heating period into many
            if merged and merged[-1]["mode"] == r["mode"] and r["start"] - merged[-1]["end"] <= 2 * SAMPLE_INTERVAL:
                merged[-1]["end"] = r["end"]
            elif r["end"] - r["start"] >= 30:
                merged.append(dict(r))
        runs = [{**r, "start": max(r["start"], start), "end": min(r["end"], end)} for r in merged if r["end"] > start]
        on_seconds: dict[str, int] = {}
        for r in runs:
            on_seconds[r["mode"]] = on_seconds.get(r["mode"], 0) + r["end"] - r["start"]

        # temperature / target series, averaged into buckets; None marks a gap
        data = [r for r in rows if r[0] >= start]
        bucket = max(SAMPLE_INTERVAL, (end - start) // max_points)
        points: list[dict[str, Any]] = []
        acc: dict[int, list] = {}
        for row in data:
            acc.setdefault(row[0] // bucket, []).append(row)
        last_b = None
        for b in sorted(acc):
            if last_b is not None and (b - last_b) * bucket > max(GAP, 2 * bucket):
                points.append({"ts": (last_b + 1) * bucket, "temp": None, "target": None, "ac_target": None, "hum": None,
                               "power": None, "mode": None})
            items = acc[b]
            temps = [x[1] for x in items if x[1] is not None]
            hums = [x[2] for x in items if x[2] is not None]
            on = [x for x in items if x[3] and x[4] not in (None, "off")]
            waiting = [x for x in items if x[7] and x not in on]
            targets = [x[5] for x in on + waiting if x[5] is not None]
            ac_targets = [x[6] for x in on if x[6] is not None]
            points.append({
                "ts": b * bucket + bucket // 2,
                "temp": round(sum(temps) / len(temps), 2) if temps else None,
                "hum": round(sum(hums) / len(hums), 1) if hums else None,
                "target": round(sum(targets) / len(targets), 1) if targets else None,
                "ac_target": round(sum(ac_targets) / len(ac_targets), 1) if ac_targets else None,
                "power": bool(on) if items else None,
                "mode": on[-1][4] if on else None,
                "idle": bool(waiting) and not on,
            })
            last_b = b
        return {"start": start, "end": end, "first": first, "bucket": bucket, "points": points, "runs": runs, "on_seconds": on_seconds}
