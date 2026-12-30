"""Tiles with sensors, the log of events and samples of the air."""
import time

from app import sensing
from app.registry import Sensor
from app.sensing import Events, alarms, level, tile_view


def sensor(name, age=5, **data):
    return Sensor(name, data=data, last_seen=time.time() - age)


def view(tmp_path, kind, *sensors):
    return tile_view({"id": "t", "name": "T", "kind": kind, "sensors": [s.name for s in sensors] + ["zmizel"]},
                     {s.name: s for s in sensors}, Events(tmp_path / "e.db"))


def test_levels():
    assert [level("co2", v) for v in (400, 1000, 1001, 2000, 2001)] == [0, 0, 1, 1, 2]
    assert level("voc", 5) is None and level("co2", True) is None and level("no2", "x") is None
    assert alarms({"smoke": True, "co": 80}) == ["smoke", "co"] and alarms({"co": 80, "carbon_monoxide": False}) == [] and alarms({"co": 20}) == []


def test_tiles(tmp_path):
    v = view(tmp_path, "contact", sensor("a", contact=True), sensor("b", contact=False, battery=9), sensor("c", age=3 * 86400, contact=True))
    assert v["open"] == 1 and [s["online"] for s in v["sensors"]] == [True, True, False, False]
    v = view(tmp_path, "smoke", sensor("a", smoke=False), sensor("b", carbon_monoxide=True))
    assert v["alarm"] == ["co"] and v["online"]
    v = view(tmp_path, "air", sensor("a", co2=700, voc=3, temperature=21.0), sensor("b", co2=2500), sensor("old", age=86400, no2=900))
    assert v["main"] == {"key": "co2", "value": 2500, "level": 2} and v["sensors"][0]["temperature"] == 21.0
    assert view(tmp_path, "air", sensor("a", voc=3))["main"] == {"key": "voc", "value": 3, "level": None}
    assert view(tmp_path, "air")["main"] is None and view(tmp_path, "air")["online"] is False


def test_events_survive_a_restart(tmp_path, monkeypatch):
    e, now = Events(tmp_path / "e.db"), [1.8e9]
    monkeypatch.setattr(sensing.time, "time", lambda: now[0])
    assert e.put("gate:g", "closed") and not e.put("gate:g", "closed")
    now[0] += 60
    e.put("gate:g", "open", "eva")
    e.put("sensor:okno:contact", "0")
    e.renamed("okno", "dveře")
    e = Events(tmp_path / "e.db")
    assert e.since("gate:g") == 1.8e9 + 60 and not e.put("gate:g", "open")
    assert [(x["value"], x["who"]) for x in e.of(["gate:g"])] == [("open", "eva"), ("closed", None)]
    assert e.since("sensor:dveře:contact") and not e.since("sensor:okno:contact")


def test_air_history(tmp_path, monkeypatch):
    e, now = Events(tmp_path / "e.db"), [1.8e9]
    monkeypatch.setattr(sensing.time, "time", lambda: now[0])
    s = Sensor("a", data={"co2": 600, "temperature": 20})
    for i in range(40):
        if i == 20:
            now[0] += 7200
        s.last_seen = now[0]
        s.data["co2"] = 600 + i
        e.sample({"a": s})
        e.sample({"a": s})  # too early for another one
        now[0] += 300
    line = e.air("a", 24)["co2"]
    assert e.air("a", 24).keys() == {"co2"} and sum(p["v"] is None for p in line) == 1
    assert max(p["v"] for p in line if p["v"]) <= 639 and e.air("jiný", 24) == {}
