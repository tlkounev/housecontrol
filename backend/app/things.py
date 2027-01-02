"""Tiles for devices of the house that need nothing of their own here: blinds, mower, irrigation, solar panels, appliances …

A tile (store "things") has a kind, a name and a place on the main page; the device from a plugin is chosen now or any time later and
can be changed, the tile stays. Gates, garage doors and locks are here only until they get their device: then the device takes over the
name and the place (kinds "gate" and "lock" of plugins, who may open them is set there).

FIELDS says what a plugin reports about each kind and ACTIONS what it can be told; everything else is dropped or refused."""
from __future__ import annotations

import re
from typing import Any

from . import custom

ID, URL = re.compile(r"[A-Za-z0-9_-]{1,40}"), re.compile(r"https?://[^\s/\"'<>`\\]+(/[^\s\"'<>`\\]*)?", re.I)

STATES = {
    "cover": ("open", "closed", "opening", "closing", "stopped"),
    "mower": ("mowing", "paused", "returning", "docked"),
    "washer": ("off", "idle", "running", "paused", "done"),
    "oven": ("off", "heating", "running", "done"),
    "microwave": ("off", "running", "paused", "done"),
    "coffee": ("off", "heating", "ready", "running"),
    "charger": ("off", "idle", "charging", "done"),  # idle = no car
    "speaker": ("off", "stopped", "paused", "playing"),
}
STATES["dishwasher"] = STATES["dryer"] = STATES["washer"]
PERCENT, TIME = (0, 100), (0, 1e11)
MAX_TEXT, MAX_CHOICES = 200, 100
FIELDS: dict[str, dict[str, Any]] = {  # bool, a range, a text, [{value, name}] or the allowed states; °C, W, kWh, %, s from 1970
    "cover": {"state": STATES["cover"], "position": PERCENT, "tilt": PERCENT, "battery": PERCENT},  # position 100 = open
    "mower": {"state": STATES["mower"], "battery": PERCENT, "next": TIME, "zones": list},  # zones it can be sent to
    "irrigation": {"on": bool, "until": TIME, "soil": PERCENT, "next": TIME, "battery": PERCENT},
    "solar": {"power": (0, 1e7), "today": (0, 1e5), "battery": PERCENT, "grid": (-1e7, 1e7), "load": (0, 1e7)},  # grid > 0 = bought
    "floor": {"on": bool, "heats": bool, "temp": (-50, 100), "target": (5, 35)},
    "sauna": {"on": bool, "temp": (-50, 150), "target": (40, 110), "until": TIME},
    "hottub": {"on": bool, "heats": bool, "temp": (-50, 60), "target": (10, 42), "bubbles": bool},  # on = it is kept warm
    "fridge": {"temp": (-50, 50), "freezer": (-50, 50), "target": (1, 12), "door": bool},  # door: true = open
    "washer": {"state": STATES["washer"], "until": TIME, "programs": list},  # programs it can be started with
    "oven": {"state": STATES["oven"], "temp": (-50, 400), "target": (30, 300), "until": TIME},
    "microwave": {"state": STATES["microwave"], "until": TIME},
    "coffee": {"state": STATES["coffee"], "programs": list},  # drinks
    "dishwasher": {"state": STATES["washer"], "until": TIME, "programs": list},
    "dryer": {"state": STATES["washer"], "until": TIME, "programs": list},
    "hood": {"on": bool, "speed": PERCENT},
    "fan": {"on": bool, "speed": PERCENT},
    "recuperation": {"on": bool, "speed": PERCENT, "temp": (-50, 60), "co2": (0, 1e5)},  # temp = of the air blown in
    "purifier": {"on": bool, "speed": PERCENT, "pm25": (0, 1e4), "filter": PERCENT},
    "humidifier": {"on": bool, "speed": PERCENT, "humidity": PERCENT, "target": (30, 80), "water": PERCENT},
    "valve": {"heats": bool, "temp": (-50, 100), "target": (0, 40), "position": PERCENT, "battery": PERCENT},  # of a radiator, in a room
    "boiler": {"on": bool, "heats": bool, "temp": (-50, 100), "target": (30, 80)},
    "heatpump": {"on": bool, "heats": bool, "temp": (-50, 100), "target": (20, 65), "power": (0, 1e6)},
    "pool": {"on": bool, "temp": (-50, 60), "target": (10, 40), "heats": bool},  # on = the filter runs
    "charger": {"state": STATES["charger"], "power": (0, 1e6), "energy": (0, 1e4), "battery": PERCENT},  # energy = of this charging
    "speaker": {"state": STATES["speaker"], "title": str, "artist": str, "volume": PERCENT, "muted": bool,  # anything that plays music
                "source": str, "sources": list, "favorites": list},  # source = the value of one of the sources
    "electricity": {"power": (-1e7, 1e7), "today": (-1e5, 1e6), "month": (-1e6, 1e7)},  # kWh
    "water": {"flow": (0, 1e4), "today": (0, 1e7), "month": (0, 1e8)},  # litres a minute, litres
    "gas": {"today": (0, 1e5), "month": (0, 1e6)},  # m³
    "tank": {"level": PERCENT, "litres": (0, 1e7)},
    "camera": {"battery": PERCENT, "motion": bool, "ring": bool},  # the picture: cameras.py; ring = somebody rings at it right now
}
NUMBER: dict[tuple[str, str], tuple[float, float]] = {
    ("cover", "position"): PERCENT, ("cover", "tilt"): PERCENT, ("irrigation", "start"): (1, 240), ("floor", "target"): (5, 35),
    ("valve", "target"): (4, 35),
    ("sauna", "target"): (40, 110), ("hottub", "target"): (10, 42), ("hottub", "bubbles"): (0, 1),
    ("speaker", "volume"): PERCENT, ("speaker", "mute"): (0, 1),
    ("fridge", "target"): (1, 12), ("oven", "start"): (30, 300),
    ("humidifier", "target"): (30, 80), ("boiler", "target"): (30, 80), ("heatpump", "target"): (20, 65), ("pool", "target"): (10, 40),
    **{(k, "speed"): (1, 100) for k in ("hood", "fan", "recuperation", "purifier", "humidifier")}}
TEXT = (("speaker", "source"), ("speaker", "favorite"), ("speaker", "station"))  # with a text; station: see store "stations"
CHOICE = {**{(k, "start"): "programs" for k in ("washer", "dishwasher", "dryer", "coffee")}, ("mower", "start"): "zones"}  # can be left out
ACTIONS: dict[str, tuple[str, ...]] = {
    "plug": ("on", "off"), "cover": ("open", "close", "stop", "position", "tilt"),
    "mower": ("start", "pause", "dock"), "irrigation": ("start", "stop"), "solar": (),
    "floor": ("on", "off", "target"), "valve": ("target",), "sauna": ("on", "off", "target"), "fridge": ("target",),
    "hottub": ("on", "off", "target", "bubbles"), "washer": ("start", "pause"),
    "oven": ("start", "off"), "microwave": ("off",), "coffee": ("on", "off", "start"),
    "dishwasher": ("start", "pause"), "dryer": ("start", "pause"), "charger": ("start", "stop"),
    "speaker": ("on", "off", "play", "pause", "next", "previous", "volume", "mute", "source", "favorite", "station"),
    "electricity": (), "water": (), "gas": (),
    "tank": (), "camera": (), **{k: ("on", "off", "speed") for k in ("hood", "fan", "recuperation", "purifier")},
    "humidifier": ("on", "off", "speed", "target"), **{k: ("on", "off", "target") for k in ("boiler", "heatpump", "pool")}}
DEVICE_KINDS = tuple(FIELDS)
# kind of a tile -> kind of the device it takes
TILES = {"shade": "cover", "blind": "cover", "awning": "cover", "switch": "plug", "furnace": "plug",  # a relay of a boiler
         **{k: k for k in DEVICE_KINDS if k not in ("cover", "valve")},
         "doorbell": "camera",  # needs none when a button or the address of the tile rings
         "gate": "gate", "garage": "gate", "lock": "lock", "tv": "tv", "vacuum": "vacuum", "car": "car"}
PLUGS = ("switch", "furnace")
CAMERAS = ("camera", "doorbell")
# these devices have a tile of their own; what was prepared for them only waits and then gives it its name and place
WAITING = ("gate", "garage", "lock", "tv", "vacuum", "car")
MOVING = 120  # s: a blind that says nothing for so long after "opening" does not move any more


def takes(kind: str) -> str | None:
    """The kind of the device a tile of the kind takes."""
    return kind if kind in custom.kinds else TILES.get(kind)


def fits(kind: str, device: str) -> bool:
    """A valve of irrigation is often just a switch or a relay; the backend then closes it in time (irrigation.py)."""
    return device == takes(kind) or kind == "irrigation" and device == "plug"


def actions(kind: str) -> tuple[str, ...]:
    return tuple(custom.kinds[kind]["actions"]) if kind in custom.kinds else ACTIONS.get(kind, ())


def of_plugin(pid: str, name: Any) -> str | None:
    """What a plugin calls its kind: one of the common ones, or a tile it describes itself."""
    return name if name in DEVICE_KINDS else f"x.{pid}.{name}" if f"x.{pid}.{name}" in custom.kinds else None


def clean(kind: str, raw: Any) -> dict[str, Any]:
    """Only what the kind knows; None = the value is not known any more."""
    out: dict[str, Any] = {}
    if kind in custom.kinds:
        raw = raw if isinstance(raw, dict) else {}
        out = {"online": raw["online"]} if isinstance(raw.get("online"), bool) else {}
        if "error" in raw:
            out["error"] = str(raw["error"])[:80] if raw["error"] else None
        return out | {"values": custom.clean(kind, raw)}
    for k, v in raw.items() if isinstance(raw, dict) else ():
        rule: Any = bool if k == "online" else FIELDS[kind].get(k)
        number = isinstance(v, (int, float)) and not isinstance(v, bool)
        if k in ("error", "program"):
            out[k] = str(v)[:80] if v else None
        elif rule is None:
            continue
        elif v is None and k != "online":
            out[k] = None
        elif rule is bool:
            if isinstance(v, bool):
                out[k] = v
        elif rule is str:
            if isinstance(v, str):
                out[k] = text(v)
        elif rule is list:
            out[k] = choices(v)
        elif isinstance(rule[0], str):
            if v in rule:
                out[k] = v
        elif number and rule[0] <= v <= rule[1]:
            out[k] = v
    return out


def text(v: str) -> str:
    return "".join(c for c in v if c.isprintable()).strip()[:MAX_TEXT]


def choices(raw: Any) -> list[dict[str, str]]:
    """What can be chosen from, as a plugin says it: [{value, name}]"""
    out: dict[str, dict[str, str]] = {}
    for x in raw if isinstance(raw, list) else []:
        v, name = (x.get("value"), x.get("name")) if isinstance(x, dict) else (None, None)
        if isinstance(v, str) and 0 < len(v) <= MAX_TEXT and isinstance(name, str) and text(name):
            out.setdefault(v, {"value": v, "name": text(name)[:80]})
    return list(out.values())[:MAX_CHOICES]


def stations(raw: Any, new_id: Any) -> list[dict[str, str]]:
    """Internet radios of the house, for all speakers: [{id, name, url}]"""
    if not isinstance(raw, list) or len(raw) > MAX_CHOICES or not all(isinstance(x, dict) for x in raw):
        raise ValueError(f"Stanic může být nejvíc {MAX_CHOICES}")
    out, seen = [], set()
    for x in raw:
        name, url, i = str(x.get("name") or "").strip(), str(x.get("url") or "").strip(), str(x.get("id") or "")
        if not 1 <= len(name) <= 40:
            raise ValueError("Název stanice musí mít 1–40 znaků")
        if not URL.fullmatch(url):
            raise ValueError("Adresa stanice musí začínat http:// nebo https://")
        i = i if ID.fullmatch(i) and i not in seen else new_id()
        seen.add(i)
        out.append({"id": i, "name": name, "url": url})
    return out


def command(kind: str, can: list[str], action: Any, value: Any) -> Any:
    """The number that goes with the action; ValueError when the device does not know it."""
    if kind in custom.kinds:
        return custom.command(kind, can, action, value)
    if action not in can or action not in ACTIONS.get(kind, ()):
        raise ValueError("Neplatný příkaz")
    if (kind, action) in TEXT:
        if not isinstance(value, str) or not 0 < len(value) <= MAX_TEXT:
            raise ValueError("Neplatný příkaz")
        return value
    if (kind, action) in CHOICE and value is not None:
        many = CHOICE[kind, action] == "zones"
        if not (isinstance(value, list) if many else isinstance(value, str)):
            raise ValueError("Neplatný příkaz")
        got = value if many else [value]
        if not 1 <= len(got) <= 30 or not all(isinstance(x, str) and 0 < len(x) <= MAX_TEXT for x in got):
            raise ValueError("Neplatný příkaz")
        return list(dict.fromkeys(got)) if many else value
    lim = NUMBER.get((kind, action))
    if lim is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lim[0] <= value <= lim[1]:
        raise ValueError("Hodnota je mimo rozsah")
    return value


def view(t: dict[str, Any], d: dict[str, Any] | None, st: dict[str, Any], now: float) -> dict[str, Any]:
    """A tile for the UI; without a device "device" is None and there is nothing but the name."""
    out = {"id": t["id"], "kind": t["kind"], "name": t["name"], "icon": t.get("icon", ""), "show": t.get("show", "text"),
           "device": d["id"] if d else None, "online": None, "can": [], "model": ""}
    if not d:
        return out
    if d["kind"] == "plug" and t["kind"] == "irrigation":
        return out | {"online": st.get("online", bool(st)), "on": st.get("on"), "until": None, "soil": None, "next": None, "error": None,
                      "battery": st.get("battery"), "can": list(ACTIONS["irrigation"]), "model": (d.get("info") or {}).get("model") or ""}
    if d["kind"] == "plug":  # a plug or a switch in the wall, its plugin knows it as such
        return out | {"online": st.get("online", bool(st)), "on": st.get("on"), "error": None, "can": ["on", "off"],
                      "model": (d.get("info") or {}).get("model") or ""}
    info = d.get("info") or {}
    if d["kind"] in custom.kinds:
        own = custom.kinds[d["kind"]]["values"]
        return out | {"online": st.get("online", bool(st)), "error": st.get("error"), "can": info.get("can") or [],
                      "model": info.get("model") or "",
                      "values": {k: (st.get("values") or {}).get(k) for k in own}}
    if d["kind"] not in FIELDS:  # its plugin was removed or describes it differently now
        return out | {"online": False, "error": None}
    out |= {k: st.get(k) for k in (*FIELDS[d["kind"]], "error", "program") if k != "ring"}
    out |= {"online": st.get("online", bool(st)), "can": info.get("can") or [], "model": info.get("model") or ""}
    if d["kind"] == "cover" and out["state"] in ("opening", "closing") and now - st.get("at", 0) > MOVING:
        out["state"] = "stopped"
    return out
