"""Watering: a valve is always closed in time, and its plan."""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from test_things import dev, house  # noqa: F401

from app import main
from app.irrigation import Irrigation, plan

pytestmark = pytest.mark.anyio
TZ = ZoneInfo("Europe/Prague")


class Garden:
    def __init__(self, monkeypatch):
        self.clock = datetime(2027, 6, 7, 5, 0, tzinfo=TZ).timestamp()  # Monday
        monkeypatch.setattr(time, "time", lambda: self.clock)
        self.sent, self.told, self.on, self.broken, self.mm, self.wet = [], [], {}, set(), None, None

        class S:
            data = {"things": [{"id": i, "kind": "irrigation", "name": i, "device": "d" + i} for i in "ab"]}

            def save(self):
                pass

        class P:
            def moment(self, day, e, tz):
                return datetime(day.year, day.month, day.day, int(e["time"][:2]), int(e["time"][3:]), tzinfo=tz)

        async def turn(t, minutes):
            if t["id"] in self.broken:
                raise RuntimeError("neodpovídá")
            self.on[t["id"]] = minutes is not None
            self.sent.append((t["id"], minutes))

        async def rain():
            return self.mm
        self.store, self.runs = S(), []
        self.make = lambda: Irrigation(self.store, P(), lambda: datetime.fromtimestamp(self.clock, TZ), lambda t: {"on": self.on.get(t["id"]), "soil": None},
                                       turn, rain, lambda name: self.wet, lambda *a: self.told.append(a), self.runs)
        self.w = self.make()

    def t(self, i):
        return next(t for t in self.store.data["things"] if t["id"] == i)

    async def go(self, seconds, step=5):
        for _ in range(int(seconds // step)):
            self.clock += step
            await self.w.tick()


@pytest.fixture
def g(monkeypatch):
    return Garden(monkeypatch)


def at(t, minutes=10, **x):
    return {"enabled": True, "days": list(range(7)), "at": {"at": "time", "time": t}, "minutes": minutes, **x}


async def test_it_closes_also_after_a_restart(g):
    await g.w.start(g.t("a"), 10)
    assert g.sent == [("a", 10)] and g.w.shown(g.t("a"), {"on": True})["until"] == g.clock + 600
    await g.go(300)
    g.w = g.make()  # the backend was restarted
    await g.go(290)
    assert len(g.sent) == 1
    await g.go(15)
    assert g.sent[-1] == ("a", None) and not g.w.open
    await g.w.start(g.t("a"), 10)
    g.on["a"] = False  # closed by hand
    await g.go(10)
    assert g.w.open  # it may only not have reported yet
    await g.go(20)
    assert not g.w.open and g.sent[-1] == ("a", 10)


async def test_a_valve_that_does_not_close(g):
    await g.w.start(g.t("a"), 1)
    g.broken.add("a")
    await g.go(120)
    assert len(g.told) == 1 and g.w.open
    await g.go(600)
    assert len(g.told) == 1  # once is enough
    g.broken.clear()
    await g.go(40)
    assert not g.w.open and g.sent[-1] == ("a", None)
    g.broken.add("b")  # it did not answer: maybe it has opened, maybe not
    with pytest.raises(RuntimeError):
        await g.w.start(g.t("b"), 20)
    assert g.w.open["b"]["until"] <= g.clock
    await g.go(600)
    assert not g.w.open and len(g.told) == 1


async def test_plan_goes_one_after_another(g):
    for i in "ab":
        g.w.planned(g.t(i), *plan({"schedule": [at("05:10")], "skip": {}}, True))
    assert g.w.next(g.t("a")) == g.clock + 600
    await g.go(660)
    assert g.sent == [("a", 10)] and g.w.shown(g.t("b"), {"on": False})["waits"]
    await g.go(600)
    assert g.sent == [("a", 10), ("a", None), ("b", 10)]
    await g.go(700)
    assert g.sent[-1] == ("b", None) and [r["result"] for r in g.runs] == ["ok", "ok"] and len(g.sent) == 4
    g.clock += 86400 - 2000
    await g.go(700)
    assert g.sent[-1] == ("a", 10)  # the next day again


async def test_not_when_it_is_wet(g):
    g.w.planned(g.t("a"), *plan({"schedule": [at("05:10"), at("05:40")], "skip": {"rain": 3, "soil": 60}}, True))
    g.t("a")["soil"] = "Záhon"
    g.wet, g.mm = (72, g.clock), 0.0
    await g.go(620)
    assert not g.sent and "72 %" in g.runs[0]["result"]
    g.wet, g.mm = (20, g.clock), 4.2
    await g.go(1800)
    assert not g.sent and "4 mm" in g.runs[0]["result"]
    g.clock, g.mm, g.wet = g.clock + 86400 - 2500, None, (99, 0)  # nobody knows: it is watered
    await g.go(700)
    assert g.sent == [("a", 10)]


def test_what_a_plan_may_be():
    ok = plan({"schedule": [at("06:00", id="x"), at("07:00", id="x")], "skip": None}, False)
    assert ok[0][0]["id"] == "x" != ok[0][1]["id"] and ok[1] == {"rain": None, "soil": None}
    sun = {**at("06:00"), "at": {"at": "sunrise", "offset": 0}}
    for raw, located in (({"schedule": "x"}, True), ({"schedule": [at("06:00", 0)]}, True), ({"schedule": [at("06:00", 241)]}, True), ({"schedule": [at("6")]}, True),
                         ({"schedule": [at("06:00", days=[])]}, True), ({"schedule": [sun]}, False), ({"schedule": [], "skip": {"rain": 3}}, False),
                         ({"schedule": [], "skip": {"soil": 900}}, True), (None, True), ({"schedule": [at("06:00", True)]}, True)):
        with pytest.raises(ValueError):
            plan(raw, located)


def test_a_relay_as_a_valve(house, monkeypatch):  # noqa: F811
    s, c = house
    monkeypatch.setitem(s, "watering", {})
    monkeypatch.setitem(s, "water_queue", [])
    dev(s, "r", "plug")
    dev(s, "m", "mower")
    sent = []

    async def told(self, did, on, auto_off):
        sent.append((did, on, auto_off))
        if did == "dead":
            raise main.PluginError("neodpovídá")
    monkeypatch.setattr(type(main.plugins), "set", told)
    assert c.post("/api/things", json={"kind": "irrigation", "name": "Lawn", "device": "m"}).status_code == 400
    assert c.post("/api/things", json={"kind": "irrigation", "name": "Lawn", "device": "r", "soil": "nothing"}).status_code == 400
    tid = c.post("/api/things", json={"kind": "irrigation", "name": "Lawn", "device": "r"}).json()["key"].split(":")[1]
    url = f"/api/things/{tid}"
    assert c.post(url + "/control", json={"action": "on"}).status_code == 400 and c.post(url + "/control", json={"action": "start"}).status_code == 400
    v = c.post(url + "/control", json={"action": "start", "value": 15}).json()
    assert sent == [("r", True, 15)] and v["on"] is True and v["until"] > time.time() + 890 and v["can"] == ["start", "stop"]
    assert c.put(url + "/schedule", json={"schedule": [at("06:00", 20)], "skip": {"soil": 50}}).json()["skip"]["soil"] == 50
    assert main.thing_views()[0]["next"] > time.time()
    assert c.put(url, json={"name": "Lawn", "device": None}).status_code == 200 and sent[-1] == ("r", False, None) and not s["watering"]
    assert c.put(url, json={"name": "Lawn", "device": "r"}).status_code == 200 and main.thing_views()[0]["schedule"]
    c.post(url + "/control", json={"action": "start", "value": 15})
    assert c.delete(url).status_code == 200 and sent[-1] == ("r", False, None)
    key = c.post("/api/things", json={"kind": "shade", "name": "x"}).json()["key"].split(":")[1]
    assert c.put(f"/api/things/{key}/schedule", json={"schedule": []}).status_code == 404 and isinstance(c, TestClient) and timedelta


def test_blinds_are_offered_once(house):  # noqa: F811
    s, c = house
    from app.plugin_devices import device_id
    ids = {k: device_id("p", f"{k}:0x1") for k in ("gate", "cover")}
    for k, i in ids.items():
        dev(s, i, k, auto=True, config={"uid": "0x1"})
    spare = lambda: {d["kind"]: main.sink.spare(d) for d in s["devices"]}  # noqa: E731
    assert spare() == {"gate": False, "cover": False}
    s["things"].append({"id": "t", "kind": "shade", "name": "x", "device": ids["cover"]})
    assert spare() == {"gate": True, "cover": False} and main.doors("me", True, True) == []
    s["things"].clear()
    s["devices"][0]["tile"] = True
    assert spare() == {"gate": False, "cover": True}
