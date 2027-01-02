"""Makes the demo inside the Android app: the real web UI with an invented house, without any backend.

    python3 android/demo/make.py        (needs the packages of backend/requirements.txt)

The house is built in the real backend, which then answers the questions of the web UI in every language; demo.js plays the backend
in the app from these answers. So the demo always matches the current UI. Output: android/app/src/main/assets/demo (not in git)."""
# ruff: noqa: E501
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / "app/src/main/assets/demo"
T = 1767182400  # 2025-12-31 12:00 UTC: every time in the answers is around this one, demo.js moves them to now
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), MQTT_HOST="127.0.0.1", MQTT_PORT="1", TZ="UTC", PUSH_RELAY="off",
                  HOST_STATUS_DIR="/nonexistent", DOCKER_SOCKET="/nonexistent", PLUGIN_CATALOG_URL="http://127.0.0.1:1/c.json",
                  BACKEND_MANIFEST_URL="http://127.0.0.1:1/", FIRMWARE_MANIFEST_URL="http://127.0.0.1:1/", OPEN_METEO_URL="http://127.0.0.1:1/", MET_URL="http://127.0.0.1:1/",
                  PHOTON_URL="http://127.0.0.1:1")
real_time = time.time
time.time = lambda: T + real_time() % 1

from fastapi.testclient import TestClient  # noqa: E402

from app import custom, i18n, main  # noqa: E402
from app.plugins import parse_manifest  # noqa: E402

NAMES = json.loads((HERE / "names.json").read_text(encoding="utf-8"))
ALL_DAYS = list(range(7))
# a tile described by a plugin, with the texts of names.json
OWN = parse_manifest((ROOT / "plugins/examples/aquarium.js").read_text(encoding="utf-8")) | {"i18n": NAMES}
FISH = OWN["tiles"][0]["kind"]


def seg(i, a, b, action, days=ALL_DAYS):
    return {"id": str(i), "enabled": True, "days": days, "time": a, "end": b, "action": action}


def light_seg(i, a, b, brightness, temp=None):
    return {"id": str(i), "enabled": True, "days": ALL_DAYS, "from": {"at": "time", "time": a}, "to": {"at": "time", "time": b},
            "when": "always", "brightness": brightness, "temp": temp}


ZONES = [{"value": x, "name": x} for x in ("Bazén", "Terasa", "Brána")]  # translated in build()
THINGS = [
    ("shade", "cover", {"state": "stopped", "position": 30}), ("blind", "cover", {"state": "open", "position": 100, "tilt": 40}),
    ("floor", "floor", {"on": True, "heats": True, "temp": 26.4, "target": 27}), ("fridge", "fridge", {"temp": 4, "freezer": -18, "target": 4, "door": False}),
    ("washer", "washer", {"state": "running", "until": T + 1920, "program": "40 °C", "programs": [{"value": x, "name": x} for x in ("Eco 40-60", "60 °C", "40 °C", "30 °C")]}), ("oven", "oven", {"state": "off", "temp": 22, "target": 180}),
    ("microwave", "microwave", {"state": "off"}), ("coffee", "coffee", {"state": "off"}), ("mower", "mower", {"state": "docked", "battery": 88, "next": T + 72000, "zones": ZONES}),
    ("lawn", "irrigation", {"on": False, "soil": 31, "next": T + 61200}), ("bed", "irrigation", {"on": False, "soil": 46, "next": T + 61200}),
    ("solar", "solar", {"power": 3240, "today": 14.6, "battery": 82, "grid": -1900, "load": 1340}), ("sauna", "sauna", {"on": False, "temp": 21, "target": 85}),
    ("hottub", "hottub", {"on": True, "heats": False, "temp": 37.5, "target": 38, "bubbles": False}),
    ("dishwasher", "dishwasher", {"state": "running", "until": T + 2700}), ("dryer", "dryer", {"state": "done"}), ("hood", "hood", {"on": False, "speed": 60}),
    ("fan", "fan", {"on": False, "speed": 40}), ("recuperation", "recuperation", {"on": True, "speed": 40, "temp": 19, "co2": 640}),
    ("purifier", "purifier", {"on": True, "speed": 35, "pm25": 8, "filter": 72}), ("humidifier", "humidifier", {"on": True, "speed": 50, "humidity": 41, "target": 50, "water": 65}),
    ("boiler", "boiler", {"on": True, "heats": True, "temp": 52, "target": 60}), ("heatpump", "heatpump", {"on": True, "heats": True, "temp": 38, "target": 42, "power": 1850}),
    ("pool", "pool", {"on": True, "heats": False, "temp": 27, "target": 28}), ("charger", "charger", {"state": "charging", "power": 7400, "energy": 12.4, "battery": 63}),
    ("electricity", "electricity", {"power": 420, "today": 3.1, "month": 96}), ("water", "water", {"flow": 0, "today": 182, "month": 5400}), ("gas", "gas", {"today": 3.41, "month": 86}),
    ("speaker", "speaker", {"state": "playing", "title": "Morning Coffee", "artist": "Demo Band", "volume": 30, "muted": False, "source": "wifi",
                            "sources": [{"value": "wifi", "name": "Wi-Fi"}, {"value": "bt", "name": "Bluetooth"}, {"value": "aux", "name": "AUX"}],
                            "favorites": [{"value": "1", "name": "Chill"}, {"value": "2", "name": "Party"}]}),
    ("yard", "camera", {"motion": False}), ("bell", "camera", {"motion": False}),
    ("tank", "tank", {"level": 68, "litres": 2040}), ("awning", "cover", {"state": "closed", "position": 0}),
    ("fish", FISH, {"water": 25.3, "ph": 7.1, "goal": 25, "light": True, "pump": 60, "program": "day", "filter": True, "fed": T - 14400})]


VALVES = (("living", "Obývák"), ("child", "Dětský pokoj"), ("bath", "Koupelna"))


def build(lang: str) -> None:
    """The invented house with names in the language."""
    n = lambda key: NAMES[lang].get(key) or (i18n.TABLES[lang]["ui"][key] if lang != i18n.SOURCE else key)  # noqa: E731
    d, reg, sink, ev = main.store.data, main.registry, main.sink, main.events
    dev = lambda i, kind, name, **x: {"id": i, "plugin": "demo", "kind": kind, "name": name, "config": {}, "info": {}, **x}  # noqa: E731
    heat = {"power": True, "mode": "heat"}
    d["rooms"] = [
        {"id": "living", "name": n("Obývák"), "icon": "sofa", "show": "both", "ac": "ac-living", "sensor": n("Obývák"), "target": 22.0,
         "heater": {"device": None, "valves": ["v_living"], "enabled": False}, "sources": [{"k": "ac", "help": False}, {"k": "valves", "help": True}],
         "regulation": "offset", "temp_source": "sensor", "followme": True,
         "schedule": [seg(1, "06:00", "22:00", {**heat, "target": 22.0}), seg(2, "22:00", "24:00", {**heat, "target": 19.5})]},
        {"id": "bedroom", "name": n("Ložnice"), "icon": "beddouble", "show": "both", "ac": "ac-bedroom", "sensor": n("Ložnice"), "target": 19.5,
         "regulation": "offset", "temp_source": "sensor", "followme": True, "schedule": []},
        {"id": "child", "name": n("Dětský pokoj"), "icon": "child", "show": "both", "ac": None, "sensor": n("Dětský pokoj"), "target": 21.0,
         "heater": {"device": "plug", "valves": ["v_child"], "enabled": True},
         "sources": [{"k": "valves", "help": False}, {"k": "plug", "help": True}], "regulation": "offset", "temp_source": "sensor", "schedule": []},
        {"id": "bath", "name": n("Koupelna"), "icon": "bath", "show": "both", "ac": None, "sensor": n("Koupelna"), "target": 23.0, "schedule": [],
         "heater": {"device": None, "valves": ["v_bath"], "enabled": True}, "sources": [{"k": "valves", "help": False}]},
    ]
    main.scheduler.last_runs.clear()
    for r in d["rooms"]:
        r["plan_applied"] = "x"
    reg.acs.clear()
    for i, name, power, target, indoor in (("ac-living", n("Obývák"), True, 22, 23), ("ac-bedroom", n("Ložnice"), False, 20, 20)):
        a = reg.ac(i)
        a.plugin, a.online, a.last_seen = "demo", True, T
        a.state = {"name": name, "power": power, "mode": "heat" if power else "off", "target": target, "indoor": indoor, "outdoor": 3.5,
                   "fan": "auto", "swing": "off", "preset": "none", "fw": "1.0.0", "power_w": 620 if power else 0}
    reg.sensors.clear()
    closed = f"{n('Dveře')} – {n('Garáž')}"
    window = lambda room: f"{n('Okno')} – {room}"  # noqa: E731
    for name, values in (
        (n("Obývák"), {"temperature": 21.6, "humidity": 46, "battery": 91}), (n("Ložnice"), {"temperature": 19.4, "humidity": 52, "battery": 84}),
        (n("Dětský pokoj"), {"temperature": 20.8, "humidity": 48, "battery": 77}), (n("Koupelna"), {"temperature": 22.9, "humidity": 63, "battery": 69}),
        (n("Dveře"), {"contact": True, "battery": 88}), (closed, {"contact": True, "battery": 95}), (window(n("Kuchyň")), {"contact": False, "battery": 93}),
        (window(n("Obývák")), {"contact": True, "battery": 90}), (window(n("Ložnice")), {"contact": True, "battery": 14}),
        (f"{n('Kouř')} – {n('Chodba')}", {"smoke": False, "carbon_monoxide": False, "battery": 96}),
        (f"{n('Kouř')} – {n('Garáž')}", {"smoke": False, "carbon_monoxide": False, "co": 2, "battery": 92}),
        (f"{n('Voda')} – {n('Koupelna')}", {"leak": False, "battery": 87}), (f"{n('Voda')} – {n('Kuchyň')}", {"leak": False, "battery": 81}),
        (f"{n('Pohyb')} – {n('Chodba')}", {"occupancy": False, "battery": 74}),
        (f"{n('Vzduch')} – {n('Obývák')}", {"co2": 640, "pm25": 6, "temperature": 21.7, "humidity": 45}),
        (f"{n('Vzduch')} – {n('Ložnice')}", {"co2": 1240, "temperature": 19.6, "humidity": 51}),
        (f"{n('Vzduch')} – {n('Garáž')}", {"no2": 21, "co": 3}),
    ):
        s = reg.sensor(name)
        s.plugin, s.data, s.last_seen, s.ieee = "demo", values, T - 20, name
        s.motion = "occupancy" in values
        s.measures = [k for k in main.sensing.MEASURES if k in values]
    white = {"brightness": True, "temp": [2200, 6500]}
    schedule = [{"id": "1", "enabled": True, "days": [0, 1, 2, 3, 4], "time": "09:30", "when": "always", "end": None, "suction": None, "mop": None}]
    where = {"tile": True, "allowed": []}
    thing = lambda i, kind, name, icon="": {"id": "t_" + i, "kind": kind, "name": n(name), "icon": icon, "show": "text", "device": i}  # noqa: E731
    d["things"] = [
        thing("shade", "shade", "Rolety"), thing("blind", "blind", "Žaluzie"), thing("awning", "awning", "Markýza"), thing("floor", "floor", "Podlahové topení"),
        thing("washer", "washer", "Pračka"), thing("dryer", "dryer", "Sušička"), thing("dishwasher", "dishwasher", "Myčka"), thing("fridge", "fridge", "Lednice"),
        thing("oven", "oven", "Trouba"), thing("microwave", "microwave", "Mikrovlnka"), thing("hood", "hood", "Digestoř"), thing("coffee", "coffee", "Kávovar"),
        thing("mower", "mower", "Sekačka"), thing("lawn", "irrigation", "Zavlažování"), thing("bed", "irrigation", "Záhon", "plant"), thing("sauna", "sauna", "Sauna"),
        thing("hottub", "hottub", "Vířivka"), thing("pool", "pool", "Bazén"), thing("solar", "solar", "Solár"), thing("electricity", "electricity", "Elektroměr"),
        thing("charger", "charger", "Nabíječka auta"), thing("heatpump", "heatpump", "Tepelné čerpadlo"), thing("boiler", "boiler", "Bojler"), thing("water", "water", "Vodoměr"),
        thing("gas", "gas", "Plynoměr"), thing("tank", "tank", "Nádrž na vodu"), thing("recuperation", "recuperation", "Rekuperace"), thing("fan", "fan", "Ventilátor"),
        thing("purifier", "purifier", "Čistička vzduchu"), thing("humidifier", "humidifier", "Zvlhčovač"), thing("switch", "switch", "Spínač"),
        thing("furnace", "furnace", "Kotel"), thing("speaker", "speaker", "Reproduktor"),
        thing("fish", FISH, "Aquarium"),
        {**thing("yard", "camera", "Kamera"), "gate": "gate"}, {**thing("bell", "doorbell", "Zvonek"), "gate": "gate", "button": None, "token": "demo"},
        {**thing("later", "garage", "Vrata"), "device": None}]  # a tile prepared for a device that is not here yet
    called = {t["device"]: t["name"] for t in d["things"]}
    d["devices"] = [
        dev("l1", "light", n("Lustr"), info=white), dev("l2", "light", n("Stolní lampa"), info=white), dev("l3", "light", n("Kuchyň"), info=white),
        dev("l4", "light", n("Ložnice"), info={"brightness": True}), dev("l5", "light", n("Venkovní světlo")), dev("plug", "plug", n("Dětský pokoj")),
        dev("vac", "vacuum", n("Vysavač"), config={"host": "demo"}, schedule=schedule), dev("tv", "tv", n("Televize"), config={"host": "demo"}),
        dev("car", "car", n("Auto")), dev("gate", "gate", n("Brána"), info={"stop": True}, icon="gate", **where),
        dev("garage", "gate", n("Garáž"), plugin="", info={"stop": False, "garage": True}, relays={"open": "r1", "close": "r2", "stop": None}, sensor=closed, time=20, **where),
        dev("r1", "plug", f"{n('Garáž')} l1"), dev("r2", "plug", f"{n('Garáž')} l2"), dev("r3", "plug", f"{n('Vrata')} l1"), dev("r4", "plug", f"{n('Vrata')} l2"),  # a relay nobody uses yet: for the tile "later"
        dev("car_button", "remote", n("Tlačítko v autě"), info={"buttons": ["one", "two", "three", "long"]}),
        dev("bed_button", "remote", n("Ložnice"), info={"buttons": ["one", "two", "long"]}), dev("dimmer", "remote", n("Obývák")),
        dev("hue", "remote", "Hue", info={"keys": [{"id": k, "native": ["click", "hold", "release"]} for k in ("power", "up", "down", "white")]}),
        dev("wash", "remote", n("Pračka"), info={"keys": [{"id": str(k), "native": ["click", "hold", "release"]} for k in range(1, 5)]}),
        dev("lock", "lock", n("Zámek"), verify=["pin", "pattern", "bio"], **where),
        dev("switch", "plug", n("Spínač"), auto=True), dev("furnace", "plug", n("Kotel"), auto=True),
        *(dev("v_" + i, "valve", f"{n('Hlavice topení')} – {n(r)}", auto=True) for i, r in VALVES),
        *(dev(i, k, called[i], info={"can": list(main.things.actions(k))}) for i, k, _ in THINGS),
    ]
    sink.things.clear()
    for i, k, values in THINGS:
        if "zones" in values:
            values = {**values, "zones": [{**z, "name": n(z["name"])} for z in ZONES]}
        sink.thing_state(i, {"online": True, **main.things.clean(k, values)})
    for i, t in (("living", 23.1), ("child", 24.3), ("bath", 25.2)):
        sink.thing_state("v_" + i, {"online": True, "temp": t, "target": 7 if i == "living" else t + 0.5, "battery": 86})
    lit = lambda i, b, t: {"k": "light:" + i, "set": {"on": True, "brightness": b, "temp": t}}  # noqa: E731
    dark = lambda i: {"k": "light:" + i, "set": {"on": False}}  # noqa: E731
    move = lambda i, *do: {"k": "thing:t_" + i, "set": {"do": [list(x) for x in do]}}  # noqa: E731
    warm = lambda i, t: {"k": "room:" + i, "set": {"mode": None, "target": t}}  # noqa: E731
    scene = lambda i, name, icon, steps, schedule=(): {"id": i, "name": n(name), "icon": icon, "show": "text", "tile": True, "at": "room:living",  # noqa: E731
                                                       "steps": steps, "schedule": list(schedule)}
    d["scenes"] = [
        scene("sc_film", "Film", "movie", [dark("l1"), lit("l2", 20, 2200), {"k": "tv:tv", "set": {"on": True}}, move("shade", ["close", None])]),
        scene("sc_night", "Dobrou noc", "moon", [*map(dark, ("l1", "l2", "l3", "l4")), {"k": "tv:tv", "set": {"on": False}}, move("shade", ["close", None]),
                                                  move("blind", ["close", None]), move("switch", ["off", None]), warm("living", 20.0)],
              [{"id": "1", "enabled": True, "days": ALL_DAYS, "at": {"at": "time", "time": "22:30"}, "when": "home"}]),
        scene("sc_morning", "Ráno", "sun", [lit("l3", 90, 4000), move("shade", ["open", None]), move("blind", ["open", None]), move("coffee", ["on", None]), warm("living", 22.0),
                                            move("speaker", ["volume", 20], ["station", "jazz"])])]
    water = {"id": "w1", "enabled": True, "days": [0, 2, 4, 6], "at": {"at": "sunrise", "offset": 0}, "minutes": 20}
    for t in d["things"]:
        if t["kind"] == "irrigation":
            t |= {"schedule": [{**water, "minutes": 20 if t["id"] == "t_lawn" else 10}], "skip": {"rain": 3, "soil": 60}}
    d["stations"] = [{"id": x.lower(), "name": x, "url": f"https://radio.example.com/{x.lower()}"} for x in ("Jazz", "Rock", "Classic")]
    press = lambda remote, key, gesture, do, back=(): {"id": f"b_{remote}_{key}_{gesture}", "remote": remote, "key": key, "gesture": gesture,  # noqa: E731
                                                       "do": do, "back": list(back)}
    act = lambda k, a: [{"k": k, "set": {"action": a}}]  # noqa: E731
    d["buttons"] = [
        press("bed_button", "main", "click", [{"k": "scene:sc_night", "set": {}}]),
        press("car_button", "main", "double", act("gate:garage", "open"), act("gate:garage", "close")), press("car_button", "main", "hold", act("lock:lock", "unlock"), act("lock:lock", "lock")),
        press("wash", "1", "click", [move("washer", ["start", "Eco 40-60"])]), press("wash", "2", "click", [move("washer", ["start", "60 °C"])]),
        press("wash", "3", "click", [move("mower", ["start", ["Bazén"]])], [move("mower", ["dock", None])]),
        press("wash", "4", "hold", [{"k": "tv:tv", "set": {"key": "vol_up"}}])]
    d["secrets"] = {"demo": {"pin": {}, "pattern": {}, "keys": []}}
    d["remote_for"] = {"hue": "tv:tv"}
    hold = lambda i, name, when, do, end=(), **x: {"id": i, "name": n(name), "enabled": True, "match": "any", "when": when, "do": do, "end": list(end),  # noqa: E731
                                                   "only": {"who": "always", "days": ALL_DAYS, "from": None, "to": None}, "for": 5, "end_for": 5,
                                                   "min_on": 15, "min_off": 10, "lost": 30, **x}
    d["rules"] = [
        hold("au_1", "Nabíjet auto z přebytku soláru", [{"subject": "thing:t_solar", "prop": "surplus", "op": "above", "value": 1500, "until": -300}],
             [move("charger", ["start", None])], [move("charger", ["stop", None])]),
        hold("au_2", "Spustit spotřebič, když nikdo není doma", [], [move("dishwasher", ["start", None])], only={"who": "away", "days": ALL_DAYS, "from": None, "to": None}),
        hold("au_3", "Zavřít bránu, když zůstane otevřená", [{"subject": "gate:gate", "prop": "closed", "op": "is", "value": False, "until": None}],
             [{"k": "gate:gate", "set": {"action": "close"}}]),
        hold("au_4", "Kotel podle hlavic topení", [{"subject": "valves:all", "prop": "demand", "op": "is", "value": True, "until": None}],
             [move("furnace", ["on", None])], [move("furnace", ["off", None])], **{"for": 1, "min_on": 10, "min_off": 5})]
    contact = lambda delay: {"home": True, "delay": delay}  # noqa: E731
    d["alarm"] = {"exit": 60, "entry": 30, "siren": 180, "auto": True, "sirens": [], "lights": ["l1", "l3"], "sensors": {
        n("Dveře"): contact(True), closed: contact(True), **{window(n(r)): contact(False) for r in ("Kuchyň", "Obývák", "Ložnice")},
        f"{n('Pohyb')} – {n('Chodba')}": {"home": False, "delay": True}}}
    d["alarm_codes"] = {"demo": {"salt": "", "hash": ""}}
    d["alarm_state"] = {"mode": "off", "since": T - 9000, "by": "Anna"}
    d["alarm_log"] = [{"at": T - a, "what": w, "who": who, "name": x} for a, w, who, x in (
        (41000, "home", "Anna", None), (28000, "off", "Anna", None), (20000, "away", "*away", None), (9020, "entry", None, n("Dveře")), (9000, "off", "Anna", None))]
    d["rule_state"] = {"au_1": {"active": True, "at": T - 5400, "todo": None, "left": []},
                       "au_4": {"active": True, "at": T - 1500, "todo": None, "left": []}}
    tile = lambda i, name, lights, **x: {"id": i, "name": name, "lights": lights, "remotes": [], **x}  # noqa: E731
    d["light_tiles"] = [
        tile("lt_1", n("Obývák"), ["l1", "l2"], remotes=["dimmer"], schedule=[light_seg(1, "17:00", "22:30", 70, 2700)]), tile("lt_2", n("Kuchyň"), ["l3"]),
        tile("lt_3", n("Ložnice"), ["l4"]), tile("lt_4", n("Zahrada"), ["l5"], icon="tree", show="both")]
    sink.lights.clear()
    for i, on, b, t in (("l1", True, 70, 2700), ("l2", True, 70, 2700), ("l3", False, 80, 4000), ("l4", False, 40, None), ("l5", False, None, None), ("switch", True, None, None),
                        ("furnace", True, None, None)):
        sink.lights[i] = {"on": on, "brightness": b, "temp": t, "online": True}
    names = lambda *k: list(k)  # noqa: E731
    d["sensor_tiles"] = [
        {"id": "s1", "name": n("Dveře"), "kind": "contact", "sensors": names(n("Dveře"))},
        {"id": "s2", "name": n("Okna"), "kind": "contact", "icon": "window", "sensors": names(*(window(n(r)) for r in ("Kuchyň", "Obývák", "Ložnice")))},
        {"id": "s3", "name": n("Kouř"), "kind": "smoke", "sensors": names(*(f"{n('Kouř')} – {n(r)}" for r in ("Chodba", "Garáž")))},
        *({"id": f"s{4 + i}", "name": n(r), "kind": "air", "sensors": [f"{n('Vzduch')} – {n(r)}"]} for i, r in enumerate(("Obývák", "Ložnice", "Garáž"))),
        {"id": "s7", "name": n("Únik vody"), "kind": "leak", "sensors": [f"{n('Voda')} – {n(r)}" for r in ("Koupelna", "Kuchyň")]},
        {"id": "s8", "name": n("Pohyb"), "kind": "motion", "sensors": [f"{n('Pohyb')} – {n('Chodba')}"]},
        *({"id": f"s{9 + i}", "name": window(n(r)), "kind": "contact", "icon": "window", "sensors": [window(n(r))]} for i, r in enumerate(("Kuchyň", "Ložnice")))]
    sink.vacuum("vac", {"state": "docked", "battery": 86, "suction": "2",
                        "suctions": [{"value": str(i), "name": x} for i, x in enumerate(("Quiet", "Balanced", "Turbo", "Max"), 1)]})
    sink.tv("tv", {"on": False})
    sink.car("car", {"vent": False, "locked": True, "lights": False, "moving": False, "open": [], "fuel": 62, "battery": None, "range": 540, "mileage": 45210,
                     "time": (T - 720) * 1000, "position": {"lat": 50.0865, "lon": 14.4114, "address": ""}})
    sink.gates.update(gate={"state": "closed", "at": T, "position": 0}, garage={"state": "closed", "at": T, "position": 0})
    sink.locks.update(lock={"locked": True, "door": False, "battery": 76})
    ev.last.clear()
    ev.db.execute("DELETE FROM events")

    def happened(key, *changes):
        for ago, value, who in changes:
            ev.db.execute("INSERT INTO events VALUES (?,?,?,?)", (key, T - ago, value, who))
            ev.last[key] = (value, T - ago)
    happened("gate:gate", (30000, "open", "Anna"), (29900, "closed", None), (5400, "open", None), (5300, "closed", None))
    happened("gate:garage", (29950, "open", "Anna"), (29700, "closed", "Anna"))
    happened("lock:lock", (30100, "unlocked", "Anna"), (30000, "locked", "Anna"), (5200, "unlocked", "Tom"), (5100, "locked", "Tom"))
    for name, *c in ((n("Dveře"), (30080, "0", None), (30050, "1", None), (5190, "0", None), (5160, "1", None)),
                     (window(n("Kuchyň")), (80000, "1", None), (720, "0", None)), (window(n("Obývák")), (31000, "0", None), (29000, "1", None)),
                     (window(n("Ložnice")), (32000, "0", None), (31500, "1", None))):
        happened(f"sensor:{name}:contact", *c)
    happened(f"sensor:{n('Pohyb')} – {n('Chodba')}:occupancy", (30120, "1", None), (30060, "0", None), (5180, "1", None), (5090, "0", None))
    ev.db.commit()
    d["location"] = {"lat": 50.0865, "lon": 14.4114, "place": n("Venku")}
    main.weather.current = {"temp": 3.4, "hum": 78, "code": 2, "day": 1, "ts": T}
    areas = [("home", n("Dům"), "home"), ("safe", n("Bezpečí"), "lock"), ("air", n("Vzduch"), "fan"), ("out", n("Venku"), "tree"), ("gear", n("Spotřebiče"), "appliances"),
             ("energy", n("Energie a voda"), "meter"),
             ("setup", n("Nastavení"), "gear")]
    single = ["sensors:s9", "sensors:s10"]  # one window on a tile, for the simple layout
    order = {"home": ["room:living", "room:bedroom", "room:child", "room:bath", "scene:sc_film", "scene:sc_night", "scene:sc_morning", "thing:t_speaker", "light:lt_1", "light:lt_2", "light:lt_3", "thing:t_shade", "thing:t_blind", "thing:t_floor", "thing:t_switch", "thing:t_fish", "tv:tv", "vacuum:vac"],
             "safe": ["alarm", "thing:t_bell", "thing:t_yard", "sensors:s3", "lock:lock", "sensors:s1", "sensors:s2", *single, "sensors:s7", "sensors:s8"], "air": ["sensors:s4", "sensors:s5", "sensors:s6", "thing:t_recuperation", "thing:t_purifier", "thing:t_humidifier", "thing:t_fan", "outdoor"],
             "out": ["gate:gate", "gate:garage", "thing:t_later", "car:car", "thing:t_awning", "thing:t_mower", "thing:t_lawn", "thing:t_bed", "thing:t_pool", "thing:t_hottub", "thing:t_sauna", "light:lt_4"],
             "gear": ["thing:t_" + i for i in ("washer", "dryer", "dishwasher", "fridge", "oven", "microwave", "hood", "coffee")],
             "energy": ["thing:t_" + i for i in ("furnace", "solar", "electricity", "charger", "heatpump", "boiler", "water", "gas", "tank")],
             "setup": ["plans", "scenes", "rules", "notify", "settings", "admin"]}
    d["layouts"] = {"demo": {"tile_order": [k for a in order.values() for k in a], "hidden_tiles": single,
                             "areas": [{"id": i, "name": name[:20], "icon": icon} for i, name, icon in areas],
                             "tile_area": {k: a for a, ks in order.items() for k in ks}}}
    # what the child does not see, and a display on a wall
    d["hidden"] = {"Tom": ["gate:gate", "gate:garage", "car:car", "thing:t_solar", "thing:t_electricity", "thing:t_charger", "plans"]}
    d["panels"] = {"p1": {"name": n("Ložnice"), "tiles": ["room:bedroom", "light:lt_3", "scene:sc_night", "outdoor"], "doors": False, "key": "", "lang": lang}}
    main.panels.seen["p1"] = T - 40
    d["langs"], d["skins"] = {"demo": lang}, {}
    sunset = n("západ slunce")
    d["looks"] = [{"id": "my_5057de50", "name": sunset[0].upper() + sunset[1:], "base": "glass", "scheme": "dark", "radius": 18, "font": "outfit", "title": 44,
                   "opacity": 35, "photo": None, "dim": 0, "blur": 0, "css": "", "light": {"bg": "#ffb37a", "bg2": "#c85b8e", "card": "#ffffff", "fg": "#2a1020", "acc": "#a8325e"},
                   "dark": {"bg": "#c2513f", "bg2": "#2a1650", "card": "#5a2f5e", "fg": "#fff3ea", "acc": "#ff9d5c"}}]


def simple(lang: str, ui: dict) -> dict:
    """The other layout of the demo: a house with a few devices, its areas are only icons."""
    area = {"room": "heat", "light": "light"}
    house = ["tv:tv", "vacuum:vac", "thing:t_washer", "sensors:s1", "sensors:s9", "sensors:s10"]
    shown = [k for k in ui["tile_order"] if k.split(":")[0] in area or k in ("outdoor", "plans", "settings", "admin")] + house
    return {"tile_order": [*shown, *(k for k in ui["tile_order"] if k not in shown)], "hidden_tiles": [k for k in ui["tile_order"] if k not in shown],
            "areas": [{"id": i, "name": "", "icon": icon} for i, icon in (("heat", "heater"), ("light", "bulb"), ("house", "smarthome"), ("setup", "gear"))],
            "tile_area": {k: "house" if k in house else area.get(k.split(":")[0], "heat" if k == "outdoor" or ":" in k else "setup") for k in ui["tile_order"]}}


def landscape(sky: tuple[str, str], hills: tuple[str, str, str], sun: tuple[int, int, str], water: bool) -> str:
    """A photo for the screensaver, drawn so that it needs nobody's permission."""
    ridge = lambda base, rise, step: "M0 900V%d" % base + "".join(f"Q{x + step // 2} {base - rise * (1 + (x // step * 7) % 3)} {x + step} {base - (x // step * 37) % 50}" for x in range(0, 1600, step)) + "V900z"  # noqa: E731
    lake = f'<path d="M0 690H1600V900H0z" fill="{sky[1]}" opacity=".75"/><ellipse cx="{sun[0]}" cy="760" rx="60" ry="90" fill="{sun[2]}" opacity=".35"/>' if water else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="s" x2="0" y2="1"><stop stop-color="{sky[0]}"/>'
            f'<stop offset=".8" stop-color="{sky[1]}"/></linearGradient></defs><path fill="url(#s)" d="M0 0h1600v900H0z"/><circle cx="{sun[0]}" cy="{sun[1]}" r="62" fill="{sun[2]}"/>'
            f'<path d="{ridge(560, 90, 400)}" fill="{hills[0]}"/><path d="{ridge(650, 50, 320)}" fill="{hills[1]}"/>{lake}<path d="{ridge(810, 30, 200)}" fill="{hills[2]}"/></svg>')


SCENERY = [landscape(("#2b1a5a", "#ff9a6b"), ("#7a3b6e", "#4b2358", "#1d0f2e"), (1120, 430, "#ffe2b0"), True), landscape(("#4aa3e0", "#d9f0fb"), ("#8fb6c9", "#5f9a6b", "#2f6b3f"), (380, 190, "#fff6cf"), False),
           landscape(("#0a1230", "#35508f"), ("#25386e", "#172650", "#0a1128"), (1240, 180, "#eef3ff"), True), landscape(("#f4a259", "#fbe3b5"), ("#d98c5f", "#a85d48", "#5d3038"), (700, 330, "#fff3d6"), False)]
NAS = {"host": "192.168.1.10", "user": "housecontrol", "password_set": True}
ASK = ["overview", "panels", "auth/status", "users", "users/Anna/sees", "users/Tom/sees", "notify", "rules", "buttons", "confirm", "alarm", "presence", "location", "updates", "backend", "plugins", "plugins/catalog", "discovery",
       "mqtt-accounts", "firmware", "stations", "weather/forecast", *(f"sensor-tiles/s{i}/log" for i in range(1, 11)),
       *(f"doors/{i}/{x}" for i in ("gate", "garage", "lock") for x in ("log", "allowed"))]


def answers(client: TestClient, lang: str) -> dict:
    out = {}
    for path in ASK:
        r = client.get("/api/" + path, headers={"Accept-Language": lang, "Cookie": client.headers["Cookie"] + f"; hc_lang={lang}"})
        assert r.status_code == 200, (path, r.status_code, r.text)
        out[path] = r.json()
    # nothing about the machine this runs on
    out |= {"lan": {}, "public": {"url": None, "suggested": None}, "logs": {"uptime": 86400, "lines": []}, "tvs/tv/inputs": []}
    out["overview"] |= {"ui_build": None, "mqtt": True, "plugins": []}
    pictures = [f"{i}.svg" for i in range(1, len(SCENERY) + 1)]
    out |= {"photos": {"items": pictures, "scanning": False}, "nas": NAS,
            "photos/setup": {"folder": "Multimedia/" + NAMES[lang]["Fotky"], "own": pictures, "found": 214, "error": "", "scanning": False, "nas": NAS},
            "autobackup": {"enabled": True, "every": "day", "day": 6, "time": "03:30", "folder": "Backup/housecontrol", "daily": 7, "weekly": 4, "password_set": True, "running": False, "nas": NAS,
                           "state": {"ok": T - 30600, "name": "", "size": 3_460_000, "missing": [], "error": None}}}
    shown = main.plugins._shown(OWN) | {"id": "demo", "name": NAMES[lang]["Demo"], "version": "1.0.0", "setup": "", "kinds": ["tv", "vacuum", "plug"],
                                        "settings": [], "device": [{**f, "label": "IP"} for f in OWN["device"] if f["key"] == "host"]}
    out["plugins"]["plugins"] = [{"id": "demo", "version": "1.0.0", "source": "catalog", "manifest": shown, "error": None, "settings": {}}]
    for x in out["plugins"]["devices"]:
        x["config"] = {"host": "192.168.1.20", "_set": []} if x["plugin"] else {}
    for x in (out["updates"]["backend"], out["backend"]):
        x |= {"latest": x["current"], "available": False, "error": None}
    return out


def main_() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    main.authm.add_user("demo", "demo-demo-demo", "admin")
    main.authm.add_user("Anna", "demo-demo-demo", "user")
    main.authm.add_user("Tom", "demo-demo-demo", "user")
    main.weather.fc_cache.clear()
    custom.installed([OWN])
    main.notify_mod.plugin_props()
    client = TestClient(main.app)
    token = main.authm.create_session("demo", True, "")[0]
    client.headers["Cookie"] = f"{main.SESSION_COOKIE}={token}"
    for lang in i18n.ORDER:
        build(lang)
        got = {"t": T, "text": NAMES[lang], "answers": answers(client, lang)}
        got["simple"] = simple(lang, got["answers"]["overview"]["ui"])
        html = i18n.page("index.html", lang)[0].decode()
        data = json.dumps(got, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        # before anything of the page itself
        html = html.replace("<head>", f'<head><script src="demo.js"></script><script>hcDemo({data})</script>', 1)
        (OUT / f"{lang}.html").write_text(html, encoding="utf-8")
    shutil.copy(HERE / "demo.js", OUT / "demo.js")
    (OUT / "api/photos/file").mkdir(parents=True)
    for i, svg in enumerate(SCENERY, 1):
        (OUT / f"api/photos/file/{i}.svg").write_text(svg, encoding="utf-8")
    static = i18n.STATIC
    for f in ("skins.css", "voice.js", "camera.js", "icon-192.png"):
        shutil.copy(static / f, OUT / f)
    for f in ("flags", "vendor", "widget/wx"):  # the last one: still weather icons for a television
        shutil.copytree(static / f, OUT / f)
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"{len(i18n.ORDER)} languages, {size / 1e6:.1f} MB (unpacked) in {OUT}")


if __name__ == "__main__":
    main_()
