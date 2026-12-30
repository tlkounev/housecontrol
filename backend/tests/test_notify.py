"""Notifications: ready-made ones, own rules, quiet hours, picking up by the phone and waking it through the relay."""
import asyncio
import time
from datetime import datetime

import httpx
import pytest

from app import notify as mod
from app.notify import GROUPS, Notify, validate
from app.store import Store


class House:
    def __init__(self, tmp_path, monkeypatch, relay=""):
        self.t = 1.8e9
        monkeypatch.setattr(mod.time, "time", lambda: self.t)
        self.clock = datetime(2026, 12, 28, 12, 0)
        self.s = {"rooms": [{"id": "r", "name": "Obývák", "heater": None, "control": {},
                             "ac_state": {"online": True, "state": {"power": False}},
                             "sensor_state": {"age": 5, "values": {"temperature": 22.0, "humidity": 50}}}],
                  "light_tiles": [{"id": "l", "name": "Lampa", "on": False, "online": True}],
                  "tvs": [{"id": "t", "name": "TV", "on": False, "online": True}],
                  "vacuums": [{"id": "v", "name": "Robot", "online": True, "state": "docked", "error": None, "battery": 90}],
                  "cars": [{"id": "c", "name": "Auto", "online": True, "locked": True, "closed": True, "fuel": 50, "key_days": 90, "moving": False}],
                  "sensors": [{"name": "čidlo", "values": {"battery": 80}}], "sensor_max_age": 3900, "outdoor": 3.0, "anyone": True}
        self.store = Store(tmp_path / "c.json")
        self.n = Notify(self.store, Store(tmp_path / "n.json"), lambda: self.s, lambda: self.clock, relay)

    def tick(self, after=5):
        self.t += after
        self.n.tick()

    def got(self, user="ondra"):
        m = [(x["title"], x["text"]) for x in self.n.messages.get(user, [])]
        self.n.messages.pop(user, None)
        return m

    def set(self, rules=(), quiet=None, **ready):
        self.n.set_settings("ondra", {"ready": ready, "rules": list(rules), "quiet": quiet})


@pytest.fixture
def house(tmp_path, monkeypatch):
    return House(tmp_path, monkeypatch)


def rule(**kw):
    return {"id": "x", "subject": "room:r", "prop": "temp", "op": "below", "value": 20, **kw}


def test_ready_made(house):
    h = house
    h.set(**dict.fromkeys(GROUPS, True))
    h.tick()
    assert h.got() == []  # the state after a start is not news
    room, vac, car = h.s["rooms"][0], h.s["vacuums"][0], h.s["cars"][0]
    room["ac_state"]["state"]["power"] = h.s["light_tiles"][0]["on"] = h.s["tvs"][0]["on"] = True
    vac["state"] = "cleaning"
    h.tick()
    assert h.got() == [("Obývák", "Klimatizace: zapnutá"), ("Lampa", "Zapnuto"), ("TV", "Zapnuto"), ("Robot", "Začal uklízet")]
    room["ac_state"]["state"]["power"], room["control"]["idle"] = False, True  # a rest between two heatings
    vac.update(state="error", error="Zaseknutý kartáč")
    h.s["anyone"] = None
    h.tick()
    assert h.got() == [("Robot", "Přestal uklízet"), ("Robot", "Zaseknutý kartáč")]
    h.s["anyone"] = False
    h.tick()
    assert h.got() == [("Domácnost", "Všichni odešli")]
    h.s["sensors"][0]["values"]["battery"] = 12
    car["key_days"] = 14
    h.tick()
    assert h.got() == [("Auto", "Klíč k datům auta přestane platit za 14 dní"), ("čidlo", "Slabá baterie (12 %)")]
    car["locked"] = False
    h.tick()
    h.tick(800)
    assert h.got() == []
    h.tick(200)
    h.tick(1000)
    assert h.got() == [("Auto", "Zůstalo odemčené")]
    h.set(climate=True)
    h.s["light_tiles"][0]["on"] = False
    h.tick()
    assert h.got() == []


def test_unavailable_is_said_once_even_after_a_restart(house, tmp_path):
    h = house
    h.set(offline=True)
    h.tick()
    h.s["tvs"][0]["online"] = False
    h.tick()
    h.tick(300)
    assert h.got() == []
    h.tick(400)
    assert h.got() == [("TV", "Je nedostupné")]
    h.n = Notify(h.store, Store(tmp_path / "n.json"), lambda: h.s, lambda: h.clock)
    h.n.messages.clear()
    h.tick()
    h.tick(1000)
    assert h.got() == []
    h.s["tvs"][0]["online"] = True
    h.tick()
    assert h.got() == [("TV", "Je zase dostupné")]


def test_rule(house):
    h, vals = house, house.s["rooms"][0]["sensor_state"]["values"]
    h.set([rule(**{"for": 10})])
    h.tick()
    vals["temperature"] = 19.5
    h.tick()
    h.tick(590)
    assert h.got() == []
    h.tick(20)
    h.tick(9000)
    assert h.got() == [("Obývák", "Teplota: 19,5 °C")]
    vals["temperature"] = 20.1  # around the limit
    h.tick()
    vals["temperature"] = 19.9
    h.tick(700)
    assert h.got() == []
    vals["temperature"] = 20.5
    h.tick()
    vals["temperature"] = 19.0
    h.tick()
    h.s["rooms"][0]["sensor_state"]["age"] = 9999  # silent: neither true nor false
    h.tick(300)
    h.s["rooms"][0]["sensor_state"]["age"] = 1
    h.tick(400)
    assert h.got() == [("Obývák", "Teplota: 19,0 °C")]
    h.set([rule(**{"for": 10, "text": "Zima!"})])  # changed: from the beginning
    h.tick()
    h.tick(700)
    assert h.got() == [("Obývák", "Zima!")]


def test_rule_with_presence_and_repeating(house):
    h = house
    h.set([rule(subject="light:l", prop="on", op="is", value=True, when="away", repeat=60)])
    h.s["light_tiles"][0]["on"] = True
    h.tick()
    h.s["anyone"] = None
    h.tick()
    assert h.got() == []
    h.s["anyone"] = False
    h.tick()
    h.tick(3000)
    assert h.got() == [("Lampa", "Stav: zapnuto")]
    h.tick(700)
    assert len(h.got()) == 1
    h.set([rule(subject="light:nic", prop="on", op="is", value=True), rule(id="y", enabled=False)])
    h.tick()
    assert h.got() == []


def test_quiet_hours(house):
    h = house
    h.set(quiet={"from": "22:00", "to": "07:00"})
    n = h.n
    n.send("ondra", "a", "b")
    h.clock = datetime(2026, 12, 28, 23, 0)
    n.send("ondra", "a", "b")
    n.send("ondra", "a", "b", urgent=True)
    h.clock = datetime(2026, 12, 28, 6, 59)
    n.send("ondra", "a", "b")
    assert [m["quiet"] for m in n.messages["ondra"]] == [False, True, False, True]


def test_phone(house):
    h, n = house, house.n
    n.send("ondra", "starší", "než telefon")
    h.t += 10
    did, token = n.register("Telefon", "ondra")
    n.register("Cizí", "eva")
    assert n.device_for(token) == did and n.device_for("x") is None and n.device_for(None) is None
    assert token not in str(h.store.data)
    h.t += 10
    n.send("ondra", "A", "1")
    n.send("eva", "B", "2")
    r = n.pull(did, 0, "T" * 30)
    assert [(m["title"], m["text"], m["quiet"]) for m in r["items"]] == [("A", "1", False)] and r["instant"] is False
    assert n.pull(did, r["items"][-1]["id"], "T" * 30)["items"] == []
    h.t += 25 * 3600
    assert n.pull(did, 0, None)["items"] == []
    assert n.public("ondra")["devices"][0]["push"] and len(n.public("ondra")["devices"]) == 1
    did2, _ = n.register("Znovu", "ondra")
    n.pull(did2, 0, "T" * 30)  # the same app
    assert n.data["devices"][did]["push"] is None
    n.remove_user("ondra")
    assert "ondra" not in n.messages and [d["user"] for d in n.data["devices"].values()] == ["eva"]


def test_nonsense():
    for r in ({"prop": "x"}, {"value": True}, {"value": "a"}, {"op": "is"}, {"prop": "on"}, {"for": -1}, {"repeat": True}, {"when": "x"},
              {"subject": 5}):
        with pytest.raises(ValueError):
            validate({"rules": [rule(**r)]})
    for q in ({"from": "22:00"}, {"from": "25:00", "to": "07:00"}, {"from": "07:00", "to": "07:00"}, "x"):
        with pytest.raises(ValueError):
            validate({"quiet": q})
    a, b = validate({"rules": [rule(), rule()]})["rules"]
    assert a["id"] != b["id"]


def test_waking(tmp_path, monkeypatch):
    h = House(tmp_path, monkeypatch, "https://relay.example/")
    asked, answers = [], []
    real = httpx.AsyncClient

    def relay(req):
        asked.append(req)
        return httpx.Response(200, json=answers.pop(0))
    monkeypatch.setattr(mod.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(relay)))

    async def main():
        a, _ = h.n.register("A", "ondra")
        b, _ = h.n.register("B", "ondra")
        h.n.pull(a, 0, "A" * 30)
        h.n.pull(b, 0, "B" * 30)
        answers.append({"ok": 1, "gone": ["B" * 30]})
        h.n.send("ondra", "tajné", "text")
        h.n.send("ondra", "tajné", "text")
        await h.n.waking
        (r,) = asked  # two messages, one wake-up, nothing about what is in them
        assert str(r.url) == "https://relay.example/v1/push" and r.content.decode() == '{"tokens":["' + "A" * 30 + '","' + "B" * 30 + '"]}'
        assert h.n.data["devices"][a]["push"] and h.n.data["devices"][b]["push"] is None and h.n.relay_ok
    asyncio.run(main())
    assert time.time() == h.t


def test_alarms_doors_and_air(house):
    s = house.s
    s["sensors"] = [{"name": "chodba", "age": 5, "values": {"smoke": False, "carbon_monoxide": False}},
                    {"name": "okno", "age": 5, "values": {"contact": True}}, {"name": "ložnice", "age": 5, "values": {"co2": 700}}]
    s["doors"] = [{"kind": "gate", "id": "g", "name": "Brána", "state": "closed", "online": True, "who": None},
                  {"kind": "lock", "id": "k", "name": "Branka", "locked": True, "online": True, "who": None}]
    house.n.register("telefon", "eva")  # never opened the settings of notifications: alarms come to her as well
    house.set(opening=True, air=True, alarm=True, quiet={"from": "00:00", "to": "23:59"})
    house.tick()
    assert not house.got() and house.n.settings("eva")["ready"]["alarm"] and not house.n.settings("eva")["ready"]["air"]
    s["sensors"][0]["values"]["smoke"] = True
    s["sensors"][1]["values"]["contact"] = False
    s["doors"][0].update(state="opening", who="eva")
    s["doors"][1]["locked"] = False
    s["sensors"][2]["values"]["co2"] = 1500
    house.tick()
    loud = {m["title"]: not m["quiet"] for m in house.n.messages["ondra"]}
    assert loud == {"chodba": True, "okno": False, "Brána": False, "Branka": False}  # an alarm sounds also at night
    assert house.got("eva") == [("chodba", "KOUŘ!")]
    assert ("Brána", "Otevřeno – eva") in house.got()
    house.tick(mod.AIR_HOLD)
    assert house.got() == [("ložnice", "Vyvětrej (CO₂ 1500 ppm)")]
    house.tick(mod.OPEN)
    assert house.got() == [("Brána", "Je pořád otevřená")]
    s["sensors"][2]["values"]["co2"] = 950  # not enough to say it again
    house.tick()
    s["sensors"][2]["values"]["co2"] = 1100
    house.tick()
    house.tick(mod.AIR_HOLD)
    assert not house.got()
    s["sensors"][0]["values"].update(smoke=False, carbon_monoxide=True)
    house.tick()
    assert house.got("eva") == [("chodba", "Kouř už není"), ("chodba", "OXID UHELNATÝ! Vyvětrej a odejdi ven")]
    house.got()
    house.set(alarm=False)
    s["sensors"][0]["values"]["carbon_monoxide"] = False
    house.tick()
    assert not house.got()
