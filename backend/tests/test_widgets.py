"""Widgets of the Android app: what is painted, what a tap does, when a phone is woken."""
import asyncio
import functools
import json
import re

import pytest

from app.i18n import LANG
from app.widgets import ICONS, NIGHT_MAP, QUICK, SLOW, TYPES, Widgets

GOOD_PATH = re.compile(r"(M[-\d. ]+|L[-\d. ]+|C[-\d. ]+|Z)+")


def light(i, name, on, brightness, dim=True):
    return {"id": i, "name": name, "icon": "", "show": "text", "online": True, "on": on, "brightness": brightness, "temp": None,
            "can": {"brightness": dim, "temp": False}}


def room(i, name, t, target, ac=None, heater=None):
    return {"id": i, "name": name, "icon": "bed", "show": "both", "ac": "x" if ac else None, "ac_state": ac, "heater": heater, "target": target,
            "control": {}, "sensor_state": {"values": {"temperature": t, "humidity": 50}}, "regulation": "offset"}


def run(f):
    @functools.wraps(f)
    def test(*a, **k):
        asyncio.run(f(*a, **k))
    return test


class Store:
    def __init__(self):
        self.data, self.saved = {}, 0

    def save(self):
        self.saved += 1


class House:
    def __init__(self):
        unit = {"online": True, "state": {"power": True, "mode": "heat", "target": 21}}
        self.s = {"ui": {"skin": "", "temp_unit": "C", "outdoor_sources": None}, "acs": [], "sensors": [], "place": "Praha",
                  "weather": {"temp": -2.4, "hum": 81, "code": 61, "day": 1},
                  "rooms": [room("r0", "Obývák", 20.7, 21.0, unit), room("r1", "Ložnice", 18.0, 21.0, None, {"device": "q", "enabled": False})],
                  "light_tiles": [light("lt_1", "Lustr", True, 70), light("lt_2", "Sklep", False, None, False)],
                  "vacuums": [{"id": "v", "name": "Vysavač", "icon": "", "show": "text", "address": True, "online": True, "state": "docked",
                               "error": None, "battery": 86}],
                  "tvs": [{"id": "t", "name": "TV", "icon": "", "show": "text", "online": True, "on": True}],
                  "cars": [{"id": "o", "name": "Octavia", "icon": "", "show": "text", "online": True, "moving": False, "closed": True, "locked": True,
                            "fuel": 62, "battery": 62, "range": 540, "open": [], "windows": [], "lights": False, "time": 1.7e9,
                            "position": {"lat": 50.0, "lon": 14.4, "address": "Sokolovská 12"}}],
                  "sensor_tiles": [{"id": "s1", "name": "Okna", "kind": "contact", "icon": "window", "show": "text", "online": True, "open": 1, "sensors": [1, 2]},
                                   {"id": "s2", "name": "Kouř", "kind": "smoke", "icon": "", "show": "text", "online": True, "alarm": ["smoke"], "sensors": [1]},
                                   {"id": "s3", "name": "Ložnice", "kind": "air", "icon": "", "show": "text", "online": True, "sensors": [1],
                                    "main": {"key": "co2", "value": 1240, "level": 1}}],
                  "doors": [{"id": "g", "kind": "gate", "name": "Brána", "icon": "gate", "show": "text", "online": True, "state": "closed", "may": True},
                            {"id": "z", "kind": "lock", "name": "Branka", "icon": "", "show": "text", "online": True, "locked": True, "may": False}]}
        self.sent, self.woken, self.store = [], [], Store()

        async def do(kind, i, cmd):
            self.sent.append((kind, i, cmd))

        async def wake(tokens):
            self.woken.append(tokens)
            return {t for t in tokens if t.startswith("gone")}

        def state(user, admin):
            return self.s if admin else {**self.s, "cars": [{**c, "position": None} for c in self.s["cars"]]}
        self.w = Widgets(self.store, state, {k: lambda i, c, k=k: do(k, i, c) for k in ("room", "light", "vacuum", "tv", "gate", "lock")}, wake,
                         {"ondra": "admin", "eva": "user"}.get)

    def paint(self, kind, items, size=(150, 200), user="ondra", **k):
        body = {"widgets": [{"n": 1, "type": kind, "items": items, "sizes": [list(size)], "night": [False], **k}]}
        return self.w.paint(user, user == "ondra", body)["widgets"][0]["views"][0]


def texts(ops):
    return [o[8] for o in ops if o[0] == "t"] + [t for o in ops if o[0] == "c" for t in texts(o[6])]


def test_icons():
    assert len(ICONS) > 80
    for i in ICONS.values():
        assert i["p"] and all(GOOD_PATH.fullmatch(d) and 0 <= fill <= 1 for d, fill in i["p"])
    assert len(NIGHT_MAP) == 20


@pytest.mark.parametrize("skin", ["", "glass", "oneui", "mat", "aura"])
@pytest.mark.parametrize("night", [False, True])
def test_everything_fits_in_every_size(skin, night):
    h = House()
    h.s["ui"]["skin"] = skin
    every = ["room:r0", "room:r1", "light:lt_1", "light:lt_2", "vacuum:v", "tv:t", "car:o", "sensors:s1", "sensors:s2", "sensors:s3", "gate:g", "lock:z", "outdoor"]
    for kind in TYPES:
        for items in ([k] for k in every) if kind != "tiles" else (every, every[:2], every[:1]):
            for size in ((57, 102), (127, 51), (40, 40), (130, 102), (203, 102), (276, 102), (130, 220), (203, 220), (349, 220), (349, 455), (697, 250)):
                v = h.paint(kind, items, size, night=[night])
                assert v["ops"] and v["taps"] and (kind == "tiles" or v["taps"][0][:4] == [0, 0, *size])
                for x, y, w, hh, what in v["taps"]:
                    assert w > 0 and hh > 0 and x >= 0 and y >= 0 and x + w <= size[0] + .2 and y + hh <= size[1] + .2 and ("do" in what) != ("open" in what)
                for o in v["ops"]:
                    if o[0] in "rtc" and o[0] != "t":
                        assert o[3] >= 0 and o[4] >= 0, (kind, items, size, o)
                json.dumps(v)


def test_what_is_shown():
    h = House()
    assert texts(h.paint("device", ["light:lt_1"], (57, 102))["ops"]) == ["70 %", "Lustr"]
    assert "20,7°" in texts(h.paint("device", ["room:r0"])["ops"]) and "21,0°" in texts(h.paint("device", ["room:r0"])["ops"])
    assert texts(h.paint("car", ["car:o"], (57, 102))["ops"])[0] == "540 km"
    assert texts(h.paint("car", ["car:o"], (57, 102), opt={"show": "percent"})["ops"])[0] == "62 %"
    assert "-2,4°" in texts(h.paint("weather", [])["ops"]) and "Déšť" in texts(h.paint("weather", [])["ops"])
    assert "Zařízení už tu není" in texts(h.paint("device", ["light:gone"])["ops"])
    h.s["ui"]["temp_unit"] = "F"
    assert "69,3°" in texts(h.paint("device", ["room:r0"])["ops"])
    LANG.set("en")
    try:
        assert "27.7°" in texts(h.paint("weather", [])["ops"]) and "Rain" in texts(h.paint("weather", [])["ops"])
    finally:
        LANG.set("cs")


def test_only_the_administrator_sees_where_the_car_is():
    h = House()
    assert any("openstreetmap" in o[5] for c in h.paint("carmap", ["car:o"], (349, 455))["ops"] if c[0] == "c" for o in c[6] if o[0] == "i")
    v = h.paint("carmap", ["car:o"], (349, 455), user="eva")
    assert "Sokolovská" not in json.dumps(v, ensure_ascii=False) and not any(o[0] == "c" for o in v["ops"])
    assert h.w.choices("ondra", True, "carmap")["items"] and not h.w.choices("eva", False, "carmap")["items"]


def test_choices():
    h = House()
    assert [x["id"] for x in h.w.choices("eva", False, "device")["items"]] == ["room:r0", "room:r1", "light:lt_1", "light:lt_2", "vacuum:v", "tv:t",
                                                                       "gate:g", "lock:z", "sensors:s1", "sensors:s2", "sensors:s3"]
    assert h.w.choices("eva", False, "tiles")["multi"] and h.w.choices("eva", False, "tiles")["items"][-1]["id"] == "outdoor"
    assert [x[0] for x in h.w.choices("eva", False, "car")["show"]] == ["range", "percent"]


@run
async def test_taps():
    h = House()

    async def act(k, a, v=None):
        h.sent.clear()
        await h.w.act("eva", False, {"k": k, "a": a, "v": v})
        return h.sent[0][2]
    assert await act("room:r0", "up") == {"target": 21.5} and await act("room:r0", "up") == {"target": 22.0}  # faster than the unit answers
    assert await act("room:r0", "toggle") == {"power": False} and await act("room:r0", "toggle") == {"power": True}
    assert await act("room:r1", "toggle") == {"heater": True}
    assert await act("light:lt_1", "brightness", 25) == {"brightness": 25} and "25 %" in texts(h.paint("device", ["light:lt_1"])["ops"])
    assert await act("light:lt_1", "toggle") == {"on": False} and await act("light:lt_1", "up") == {"brightness": 20}
    assert await act("vacuum:v", "toggle") == {"action": "start"} and await act("vacuum:v", "toggle") == {"action": "dock"}
    assert await act("tv:t", "key", "vol_up") == {"key": "vol_up"} and await act("tv:t", "toggle") == {"key": "power"}
    for bad in ({"k": "tv:t", "a": "key", "v": "bum"}, {"k": "light:lt_2", "a": "brightness", "v": 20}, {"k": "light:lt_1", "a": "brightness", "v": 0}, {}, 5):
        with pytest.raises(ValueError):
            await h.w.act("eva", False, bad)
    for gone in ("light:x", "car:o", "nic:1"):
        with pytest.raises(LookupError):
            await h.w.act("eva", False, {"k": gone, "a": "toggle"})


@run
async def test_a_failed_tap_is_not_shown():
    h = House()

    async def fail(i, c):
        raise RuntimeError("nejde")
    h.w.do["light"] = fail
    with pytest.raises(RuntimeError):
        await h.w.act("eva", False, {"k": "light:lt_1", "a": "toggle"})
    assert "70 %" in texts(h.paint("device", ["light:lt_1"])["ops"])


@run
async def test_phones_are_woken(monkeypatch):
    h, now = House(), [1000.0]
    monkeypatch.setattr("app.widgets.time.time", lambda: now[0])
    ask = {"phone": "telefon-1", "push": "t" * 30, "all": True,
           "widgets": [{"type": "device", "items": ["light:lt_1", "room:r0"], "sizes": [[150, 200]], "night": [False, True]}]}
    h.w.paint("ondra", True, ask)
    assert h.w.phones["telefon-1"] == {"user": "ondra", "push": "t" * 30, "items": ["light:lt_1", "room:r0"]} and h.store.saved == 1
    h.w.paint("ondra", True, ask)
    assert h.store.saved == 1
    await h.w.tick()
    assert not h.woken
    h.s["light_tiles"][0]["on"] = False
    await h.w.tick()
    await h.w.tick()
    assert h.woken == [["t" * 30]]  # once, until the time for another one comes
    h.w.paint("ondra", True, ask)
    h.s["rooms"][0]["sensor_state"]["values"]["temperature"] = 22.0
    now[0] += QUICK + 1
    await h.w.tick()
    assert len(h.woken) == 1  # a temperature is in no hurry
    now[0] += SLOW
    await h.w.tick()
    assert len(h.woken) == 2
    h.w.paint("ondra", True, {**ask, "phone": "telefon-2", "push": "gone" * 8})
    assert set(h.w.phones) == {"telefon-1", "telefon-2"}
    h.s["light_tiles"][0]["on"] = True
    now[0] += QUICK + 1
    await h.w.tick()
    assert h.w.phones["telefon-2"]["push"] is None and h.w.phones["telefon-1"]["push"]
    h.w.paint("ondra", True, {"phone": "telefon-1", "all": True, "widgets": []})
    assert set(h.w.phones) == {"telefon-2"}
    h.w.role = lambda u: None
    await h.w.tick()
    assert not h.w.phones


def test_bad_requests():
    h = House()
    ok = {"type": "device", "items": ["light:lt_1"], "sizes": [[150, 200]], "night": [False]}
    for bad in ({**ok, "type": "x"}, {**ok, "sizes": []}, {**ok, "sizes": [[1, 1]]}, {**ok, "sizes": [["a", 5]]}, {**ok, "items": [5]}, {**ok, "night": ["x"]}, 5):
        with pytest.raises(ValueError):
            h.w.paint("eva", False, {"widgets": [bad]})
    with pytest.raises(ValueError):
        h.w.paint("eva", False, {"widgets": 5})
    assert asyncio.iscoroutinefunction(h.w.loop)


@run
async def test_gate_asks_first(monkeypatch):
    h, now = House(), [1000.0]
    monkeypatch.setattr("app.widgets.time.time", lambda: now[0])

    async def act(k, a, user="eva"):
        await h.w.act(user, False, {"k": k, "a": a})
    shown = lambda user="eva": " ".join(texts(h.paint("device", ["gate:g"], user=user)["ops"]))  # noqa: E731
    assert "Zavřená" in shown() and "Otevřít" in shown() and "?" not in shown()
    await act("gate:g", "ask")
    assert "Otevřít?" in shown() and "Ano" in shown() and "?" not in shown("ondra") and not h.sent  # asked on the phone of one person
    await act("gate:g", "no")
    assert "?" not in shown()
    await act("gate:g", "yes")  # nobody asked: only a question
    assert "Otevřít?" in shown() and not h.sent
    now[0] += 20
    await act("gate:g", "yes")  # too late
    assert not h.sent
    body = {"widgets": [{"type": "tiles", "items": ["gate:g"], "sizes": [[60, 100]], "night": [False]}]}
    assert h.w.paint("eva", False, body)["again"] > 10 and h.w.paint("ondra", True, body)["again"] == 0
    await act("gate:g", "yes")
    assert h.sent == [("gate", "g", ("open", "eva", False))]
    h.s["doors"][0]["state"] = "opening"
    assert "Otevírá se" in shown() and h.w.paint("eva", False, body)["again"] == 10
    await act("gate:g", "shut")
    assert h.sent[-1] == ("gate", "g", ("close", "eva", False))
    with pytest.raises(ValueError):
        await act("lock:z", "ask")  # she may not
    assert not [t for t in h.paint("device", ["lock:z"])["taps"] if "do" in t[4]]


def test_sensors():
    h = House()
    assert "1 otevřené" in texts(h.paint("device", ["sensors:s1"])["ops"]) and "KOUŘ!" in texts(h.paint("device", ["sensors:s2"])["ops"])
    assert ["1\u202f240", "ppm CO₂", "Vyvětrej"] == texts(h.paint("device", ["sensors:s3"])["ops"])[1:]
    h.w.load("eva", False)
    before = h.w.marks(["sensors:s3"])
    h.s["sensor_tiles"][2]["main"]["value"] = 1250
    h.w.load("eva", False)
    after = h.w.marks(["sensors:s3"])
    assert before[0] == after[0] and before[1] != after[1]  # in no hurry


def test_a_speaker_and_a_boiler_tile():
    h = House()
    base = {"icon": "", "show": "text", "device": "d", "online": True, "error": None, "model": ""}
    h.s["things"] = [{**base, "id": "sp", "kind": "speaker", "name": "Speaker", "can": ["play", "pause"], "state": "playing", "volume": 30, "title": "X"},
                     {**base, "id": "fu", "kind": "furnace", "name": "Boiler", "can": ["on", "off"], "on": True}]
    sent = []

    async def told(i, x):
        sent.append((i, x))
    h.w.do["thing"] = told
    assert any("30 %" in t for t in texts(h.paint("device", ["thing:sp"])["ops"])) and h.paint("device", ["thing:fu"])["ops"]
    for k in ("sp", "fu"):
        asyncio.run(h.w.act("ondra", True, {"k": f"thing:{k}", "a": "toggle"}))
    assert sent == [("sp", ("pause", None)), ("fu", ("off", None))]
