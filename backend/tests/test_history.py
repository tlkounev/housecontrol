import sqlite3
import time

from app.history import History
from app.registry import Registry
from app.store import Store


def make(tmp_path):
    reg = Registry()
    store = Store(tmp_path / "config.json")
    room = store.upsert_room({"name": "Obývák", "ac": "klima", "sensor": "teplomer", "followme": False})
    return History(tmp_path / "h.db", reg, store), reg, room["id"]


def row(temp, power=None, mode=None, target=None):
    return {"temp": temp, "t_sensor": temp, "t_ac": None, "hum": 45.0, "power": power, "mode": mode, "target": target, "outdoor": None}


def test_runs_and_points(tmp_path):
    h, _, rid = make(tmp_path)
    t0 = int(time.time()) - 3 * 3600
    for i in range(0, 120):  # 2 h of minute samples: off, heat 30 min, off, cool 20 min, off
        ts = t0 + i * 60
        if 30 <= i < 60:
            h.record(rid, row(21 + i / 100, 1, "heat", 23), ts)
        elif 80 <= i < 100:
            h.record(rid, row(22, 1, "cool", 21), ts)
        else:
            h.record(rid, row(21.0, 0), ts)
    q = h.query(rid, t0, t0 + 3 * 3600)
    assert [(r["mode"], r["start"] - t0, r["end"] - t0) for r in q["runs"]] == [("heat", 1800, 3600), ("cool", 4800, 6000)]
    assert q["on_seconds"] == {"heat": 1800, "cool": 1200}
    assert len(q["points"]) == 120 and q["points"][0]["temp"] == 21.0
    assert q["points"][40]["target"] == 23 and q["points"][0]["target"] is None


def test_gap_breaks_line_and_run(tmp_path):
    h, _, rid = make(tmp_path)
    t0 = int(time.time()) - 7200
    for i in range(10):
        h.record(rid, row(20.0, 1, "heat", 22), t0 + i * 60)
    for i in range(10):  # backend was down for ~40 min
        h.record(rid, row(20.5, 1, "heat", 22), t0 + 3000 + i * 60)
    q = h.query(rid, t0, t0 + 7200, max_points=720)
    assert len(q["runs"]) == 2 and q["runs"][0]["end"] == t0 + 600
    assert any(p["temp"] is None for p in q["points"])


def test_downsampling(tmp_path):
    h, _, rid = make(tmp_path)
    now = int(time.time())
    for i in range(3000):
        h.record(rid, row(20 + (i % 10) / 10), now - 3000 * 60 + i * 60)
    q = h.query(rid, now - 3000 * 60, now, max_points=100)
    assert len(q["points"]) <= 102 and q["bucket"] == 1800


def test_snapshot_uses_selected_source(tmp_path):
    h, reg, rid = make(tmp_path)
    s = reg.sensor("teplomer")
    s.data, s.last_seen = {"temperature": 21.5, "humidity": 40}, time.time()
    ac = reg.ac("klima")
    ac.state, ac.online, ac.last_seen = {"power": True, "mode": "heat", "target": 23, "indoor": 24.0, "outdoor": 2.0}, True, time.time()
    room = h.store.room(rid)
    assert h.snapshot(room)["temp"] == 21.5
    room["temp_source"] = "ac"
    snap = h.snapshot(room)
    assert snap["temp"] == 24.0 and snap["mode"] == "heat" and snap["power"] == 1


def test_room_with_sensor_never_shows_unit_temperature(tmp_path):
    h, reg, rid = make(tmp_path)
    s = reg.sensor("teplomer")
    s.data, s.last_seen = {"temperature": 20.1}, time.time() - 5000   # stale
    ac = reg.ac("klima")
    ac.state, ac.online, ac.last_seen = {"power": True, "mode": "heat", "target": 26.0, "indoor": 25.8}, True, time.time()
    room = h.store.room(rid)
    room["target"] = 21.0
    snap = h.snapshot(room)
    assert snap["temp"] is None and snap["t_ac"] == 25.8
    assert snap["target"] == 21.0 and snap["ac_target"] == 26.0


def test_runs_merge_and_tiny_runs_dropped(tmp_path):
    h, _, rid = make(tmp_path)
    t0 = int(time.time()) - 7200
    seq = [("heat", 0), ("heat", 60), ("cool", 120), ("heat", 125), ("heat", 185), (None, 245)]
    for mode, dt in seq:
        h.record(rid, row(21.0, 1 if mode else 0, mode, 22), t0 + dt)
    q = h.query(rid, t0, t0 + 3600)
    assert [(r["mode"], r["start"] - t0, r["end"] - t0) for r in q["runs"]] == [("heat", 0, 245)]
    assert q["on_seconds"] == {"heat": 245}


def test_target_while_the_room_waits_heated(tmp_path):
    """0.1.90: the desired temperature is drawn also when the AC is off only because the room is warm."""
    h, reg, rid = make(tmp_path)
    room = h.store.room(rid)
    room["target"] = 21.5
    reg.ac("klima").state = {"power": False, "target": 24}
    reg.ac("klima").online = True
    t0 = (int(time.time()) - 3600) // 60 * 60
    assert h.snapshot(room)["idle"] == 0                       # switched off by the user or the plan
    h.record(rid, h.snapshot(room), t0)
    room["idle"] = {"ac": "klima", "ts": 0}                    # the backend waits for the room to cool down
    h.record(rid, h.snapshot(room), t0 + 60)
    reg.ac("klima").state["power"], reg.ac("klima").state["mode"] = True, "heat"
    h.record(rid, h.snapshot(room), t0 + 120)
    p = h.query(rid, t0, t0 + 180)["points"]
    assert [(x["target"], x["idle"], x["power"]) for x in p] == [(None, False, False), (21.5, True, False), (21.5, False, True)]
    assert p[1]["ac_target"] is None


def test_old_history_without_the_new_columns(tmp_path):
    db = sqlite3.connect(tmp_path / "h.db")
    db.execute("CREATE TABLE samples (room TEXT NOT NULL, ts INTEGER NOT NULL, temp REAL, t_sensor REAL, t_ac REAL, hum REAL,"
               " power INTEGER, mode TEXT, target REAL, outdoor REAL, ac_target REAL)")
    h0 = int(time.time()) - 600
    db.execute("INSERT INTO samples (room, ts, temp, power, target) VALUES ('x', ?, 21, 0, 22)", (h0,))
    db.commit()
    db.close()
    h, _, _ = make(tmp_path)
    assert h.query("x", h0 - 60, h0 + 60)["points"][0]["target"] is None
