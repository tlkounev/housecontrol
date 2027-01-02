"""Widgets of the Android app for the home screen of a phone.

The app knows nothing about lights or cars: it sends what its widgets show and how big they are, and gets back a list of shapes and
texts to paint and the places that can be tapped. A new widget or a change of the look is therefore only a change of this file.

What is painted, everything in dp from the top left corner; a colour is "#AARRGGBB":
  ["r", x, y, w, h, radius, fill, stroke, stroke width]      a rectangle; a fill or a stroke can also be a gradient,
                                                             {"g": [x0, y0, x1, y1], "s": [[0–1, colour], …]}
  ["t", x, y, width, size, weight, colour, "l" | "c" | "r", text]   y = the middle of the line; a longer text is made smaller, then cut
  ["p", x, y, scale, colour, line width, path, fill 0–1]     a path of M L C Z in absolute numbers
  ["i", x, y, w, h, address, colour matrix or null]          a picture, from this server or from a map
  ["c", x, y, w, h, [radius of 4 corners], [shapes]]         shapes cut to a rectangle
Taps: [x, y, w, h, {"do": {…}}] is sent back to act(), {"open": key} opens the window of a tile in the app; later ones are on top."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from . import custom, looks
from .i18n import LANG, TABLES, tr
from .store import Store

log = logging.getLogger("widgets")

ICONS: dict[str, dict[str, Any]] = json.loads((Path(__file__).parent / "widget_icons.json").read_text(encoding="utf-8"))
TYPES = ("device", "tiles", "tv", "car", "carmap", "weather")
ID_RE = re.compile(r"[A-Za-z0-9-]{8,64}")
PUSH_RE = re.compile(r"[A-Za-z0-9_:-]{20,400}")
WX_SETS = ("color", "line", "simple", "white")
TV_WIDGET_KEYS = {"power", "up", "down", "left", "right", "ok", "vol_up", "vol_down", "ch_up", "ch_down", "back", "home", "mute"}
WTXT = [
    (0, "Jasno"),
    (1, "Skoro jasno"),
    (2, "Polojasno"),
    (3, "Zataženo"),
    (45, "Mlha"),
    (51, "Mrholení"),
    (56, "Mrznoucí mrholení"),
    (61, "Déšť"),
    (66, "Mrznoucí déšť / déšť se sněhem"),
    (71, "Sněžení"),
    (80, "Přeháňky"),
    (85, "Sněhové přeháňky"),
    (95, "Bouřka"),
    (96, "Bouřka s deštěm"),
]
VACUUM = {
    "docked": "V doku",
    "cleaning": "Uklízí",
    "paused": "Pozastaven",
    "returning": "Vrací se",
    "idle": "Připraven",
    "error": "Porucha",
}
LISTS = {
    "room": "rooms",
    "light": "light_tiles",
    "vacuum": "vacuums",
    "tv": "tvs",
    "car": "cars",
    "sensors": "sensor_tiles",
    "gate": "doors",
    "lock": "doors",
    "thing": "things",
    "scene": "scenes",
}
THING: dict[str, str] = {  # kind of a tile -> its icon
    "shade": "a:shade", "blind": "a:blind", "mower": "a:mower", "irrigation": "a:sprinkler", "solar": "a:solar", "floor": "a:floorheat",
    "sauna": "a:sauna", "hottub": "a:hottub", "fridge": "a:fridge", "washer": "a:washer", "oven": "a:oven", "microwave": "a:microwave",
    "coffee": "a:coffee", "awning": "a:awning", "switch": "a:switch", "furnace": "a:furnace", "speaker": "a:speaker",
    "camera": "a:camera", "doorbell": "a:doorbell",
    "dishwasher": "a:dishwasher", "dryer": "a:dryer", "hood": "a:hood",
    "fan": "a:fan", "recuperation": "a:recuperation", "purifier": "a:purifier", "humidifier": "a:humidifier", "boiler": "a:boiler",
    "heatpump": "a:heatpump", "pool": "a:pool", "charger": "a:charger", "electricity": "a:meter", "water": "a:water", "gas": "a:fire",
    "tank": "a:tank", "tv": "a:tv", "vacuum": "a:vacuum", "car": "a:car", "gate": "a:gate", "garage": "x:garage", "lock": "a:lock",
}
THING_DO = {  # what a tap does in which state
    "washer": {"running": "pause", "paused": "start", "idle": "start"}, "oven": {"running": "off", "heating": "off"},
    "microwave": {"running": "off", "paused": "off"}, "coffee": {"off": "on", "heating": "off", "ready": "off", "running": "off"},
    "charger": {"off": "start", "charging": "stop"},
}
THING_DO["dryer"] = THING_DO["dishwasher"] = THING_DO["washer"]
THING_STATE: dict[tuple[str, str], tuple[str | None, str]] = {  # colour, text
    ("mower", "mowing"): ("vac", "Seká"), ("mower", "returning"): ("vac", "Vrací se"), ("mower", "paused"): (None, "Pozastavená"),
    ("mower", "docked"): (None, "V doku"), ("washer", "running"): ("car", "Pere"), ("oven", "running"): ("heat", "Peče"),
    ("oven", "heating"): ("heat", "Předehřívá"), ("microwave", "running"): ("car", "Ohřívá"), ("coffee", "off"): (None, "Vypnutý"),
    ("dryer", "running"): ("car", "Suší"), ("dishwasher", "running"): ("car", "Myje"), ("charger", "off"): (None, "Vypnutá"),
    ("charger", "idle"): (None, "Bez auta"), ("charger", "charging"): ("good", "Nabíjí"), ("charger", "done"): ("good", "Nabito"),
    ("coffee", "heating"): ("warn", "Nahřívá se"), ("coffee", "ready"): ("good", "Připravený"),
    ("coffee", "running"): ("warn", "Připravuje kávu"), ("", "off"): (None, "Vypnuto"), ("", "idle"): (None, "Připraveno"),
    ("", "paused"): (None, "Pozastaveno"), ("", "done"): ("good", "Hotovo"),
}
GATE = {"open": "Otevřená", "closed": "Zavřená", "opening": "Otevírá se", "closing": "Zavírá se", "stopped": "Zastavená"}
AIR = {"co2": ("CO₂", "ppm"), "no2": ("NO₂", "µg/m³"), "co": ("CO", "ppm"), "pm25": ("PM2.5", "µg/m³"), "voc": ("VOC", "")}
ROOM_MODES: dict[str, dict[str, Any]] = {  # of a room on a panel: one of them
    "heater": {"heater": True, "power": False},
    "heat": {"power": True, "mode": "heat", "heater": False},
    "cool": {"power": True, "mode": "cool", "heater": False},
    "off": {"power": False, "heater": False},
}
ASK = 12  # seconds a question "Open?" waits for its answer
LOCAL = 12  # seconds a value just sent is shown before the device confirms it
QUICK, SLOW = 120, 900  # a phone is woken at most this often: something was switched; a temperature moved
PIN = "M22 52C9 35 3 28 3 21C3 10.507 11.507 2 22 2C32.493 2 41 10.507 41 21C41 28 35 35 22 52Z"

# colours of the web UI: static/index.html and static/skins.css
BASE = {
    "light": {"card": "#ffffff", "fg": "#1d2330", "mut": "#6b7280", "line": "#e3e6eb"},
    "dark": {"card": "#1b2027", "fg": "#e8eaed", "mut": "#9aa3ae", "line": "#2c333d"},
}
SKIN = {
    "oneui": {
        "light": {"card": "#fcfcfe", "fg": "#0b0b0d", "mut": "#6d6d74", "line": "#e4e4ea"},
        "dark": {"card": "#17171a", "fg": "#fafafa", "mut": "#98989f", "line": "#2a2a2f"},
    },
    "mat": {
        "light": {"card": "#f1e6dc", "fg": "#231a13", "mut": "#66564a", "line": "#e2d3c5"},
        "dark": {"card": "#2a221b", "fg": "#f3e5d9", "mut": "#c9b5a5", "line": "#443930"},
    },
    "aura": {
        "light": {"card": "#ffffff", "fg": "#101317", "mut": "#656c75", "line": "#e4e7ea"},
        "dark": {"card": "#0f1115", "fg": "#f4f6f8", "mut": "#8b929c", "line": "#23272f"},
    },
    "glass": {
        "light": {"card": "#ffffff", "fg": "#0c1320", "mut": "#3c4658", "line": "#ffffff"},
        "dark": {"card": "#161b36", "fg": "#ffffff", "mut": "#c3c7d6", "line": "#ffffff"},
    },
}
KIND = {
    "heat": "#f97316",
    "cool": "#3b82f6",
    "dry": "#14b8a6",
    "fan_only": "#64748b",
    "auto": "#8b5cf6",
    "light": "#f5b301",
    "vac": "#10a37f",
    "tv": "#6366f1",
    "car": "#0ea5e9",
    "bad": "#e5484d",
    "open": "#f59e0b",
    "warn": "#f59e0b",
    "ask": "#f97316",
    "move": "#3b82f6",
    "alarm": "#e5383b",
    "good": "#16a34a",
}
KIND_MAT = {"heat": "#d9480f", "cool": "#1f6fe0", "dry": "#0f857a", "vac": "#0b7d62", "car": "#0878b0"}
SECOND = {"heat": "#e0218a", "cool": "#19c2c2", "light": "#ff7a3d", "vac": "#2f8fff", "tv": "#c04bff", "car": "#22d3a6"}  # aura
FONTS = {"mat": "roboto-flex", "aura": "outfit"}


def rgb(c: str) -> tuple[int, int, int]:
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def al(c: str, a: float) -> str:
    """#RRGGBB with an opacity"""
    return f"#{round(max(0.0, min(1.0, a)) * 255):02x}{c[1:]}"


def mix(a: str, b: str, p: float) -> str:
    """p of the first colour"""
    return "#" + "".join(f"{round(x * p + y * (1 - p)):02x}" for x, y in zip(rgb(a), rgb(b), strict=True))


# the map at night: inverted, with the hues turned back, and a bit darker
_HUE = ((-0.574, 1.43, 0.144), (0.426, 0.43, 0.144), (0.426, 1.43, -0.856))
NIGHT_MAP = [round(v, 3) for row in _HUE for v in (*(-0.85 * x for x in row), 0, 0.85 * 255 * sum(row) + 14)] + [0, 0, 0, 1, 0]


class Paint:
    """The look of one widget; collects its shapes and taps."""

    def __init__(
        self, w: float, h: float, skin: str, night: bool, wx: str = "color", look: dict[str, Any] | None = None
    ) -> None:
        """look: one made by an administrator, see looks.py; skin is then the one it starts from"""
        self.w, self.h, self.skin, self.night, self.wx, self.look = w, h, skin, night, wx, look or {}
        t = SKIN.get(skin, BASE)["dark" if night else "light"]
        if look:
            c = look["dark" if night else "light"]
            t = {"card": c["card"], "fg": c["fg"], "mut": mix(c["fg"], c["card"], 0.62), "line": mix(c["fg"], c["card"], 0.14)}
        self.card, self.fg, self.mut, self.line = t["card"], t["fg"], t["mut"], t["line"]
        self.soft = al("#ffffff", 0.14) if night else al("#0b1430", 0.10)  # the circle of a button
        self.ops: list[list[Any]] = []
        self.taps: list[list[Any]] = []

    def mc(self, kind: str) -> str:
        return (KIND_MAT.get(kind) if self.skin == "mat" else None) or KIND.get(kind, "#64748b")

    # --- shapes -----------------------------------------------------------------------------
    def rect(self, x: float, y: float, w: float, h: float, r: float, fill: Any, stroke: Any = None, sw: float = 0) -> None:
        self.ops.append(["r", *(round(v, 1) for v in (x, y, w, h, r)), full(fill), full(stroke), sw])

    def text(
        self, x: float, y: float, w: float, size: float, s: str, color: str | None = None, weight: int = 500, align: str = "l"
    ) -> None:
        if s and w > 4:
            self.ops.append(["t", *(round(v, 1) for v in (x, y, w, size)), weight, full(color or self.fg), align, s])

    def icon(self, name: str, cx: float, cy: float, size: float, color: str | None = None, lit: bool = False) -> None:
        i = ICONS.get(name) or custom.icons.get(name) or ICONS["a:home"]
        for d, fill in i["p"]:
            self.ops.append(
                [
                    "p",
                    round(cx - size / 2, 1),
                    round(cy - size / 2, 1),
                    round(size / 24, 3),
                    full(color or self.fg),
                    i["w"],
                    d,
                    fill if fill == 1 or lit else 0,
                ]
            )

    def picture(self, x: float, y: float, w: float, h: float, src: str, matrix: list[float] | None = None) -> None:
        self.ops.append(["i", *(round(v, 1) for v in (x, y, w, h)), src, matrix])

    def tap(self, x: float, y: float, w: float, h: float, what: dict[str, Any], grow: float = 0) -> None:
        x0, y0 = max(0.0, x - grow), max(0.0, y - grow)
        self.taps.append([round(v, 1) for v in (x0, y0, min(self.w, x + w + grow) - x0, min(self.h, y + h + grow) - y0)] + [what])

    # --- parts ------------------------------------------------------------------------------
    def box(self, x: float, y: float, w: float, h: float, kind: str | None = None) -> Box:
        """The background of a tile; kind = it is on, in the colour of that kind."""
        r = min(26.0, w * 0.3, h * 0.36)
        if self.look.get("radius") is not None:
            r = min(float(self.look["radius"]), w / 2, h / 2)
        card = al(self.card, self.look["opacity"] / 100) if self.look.get("opacity") is not None else self.card
        dark, mc = self.night, self.mc(kind) if kind else ""
        if self.skin == "glass":  # a widget cannot blur the wallpaper, so the glass is thicker than in the app to stay legible
            base = al(self.card, (0.4 if kind else 0.56) if dark else (0.55 if kind else 0.66))
            self.rect(x, y, w, h, r, base)
            if kind:
                self.rect(x, y, w, h, r, al(mc, 0.34 if dark else 0.26))
            edge = min(0.45, 16 / h)
            self.rect(
                x,
                y,
                w,
                h,
                r,
                {
                    "g": [x, y, x, y + h],
                    "s": [
                        [0, al("#ffffff", 0.2 if dark else 0.5)],
                        [edge, al("#ffffff", 0.04)],
                        [1 - edge, al("#ffffff", 0.03)],
                        [1, al("#ffffff", 0.1 if dark else 0.3)],
                    ],
                },
            )
            light = (0.8, 0.26, 0.08, 0.2, 0.55) if dark else (1, 0.6, 0.35, 0.55, 0.95)
            self.rect(
                x + 0.7,
                y + 0.7,
                w - 1.4,
                h - 1.4,
                r - 0.7,
                None,
                {"g": [x, y, x + w, y + h], "s": [[p, al("#ffffff", a)] for p, a in zip((0, 0.26, 0.5, 0.74, 1), light, strict=True)]},
                1.4,
            )
        elif self.skin == "mat":
            self.rect(x, y, w, h, r, mc or card)
        elif self.skin == "oneui":
            self.rect(x, y, w, h, r, card)
        elif self.skin == "aura":
            self.rect(x, y, w, h, r, card)
            if kind:
                m2 = SECOND.get(kind, mc)
                a = 0.42 if dark else 0.34
                self.rect(
                    x, y, w, h, r, {"g": [x, y + h * 0.1, x + w, y + h], "s": [[0, al(mc, a)], [0.5, al(m2, a * 0.8)], [1, al(m2, 0.04)]]}
                )
            self.rect(x + 0.5, y + 0.5, w - 1, h - 1, r - 0.5, None, al(mc, 0.45) if kind else self.line, 1)
        else:
            self.rect(
                x + 1, y + 1, w - 2, h - 2, r - 1, mix(mc, self.card, 0.16 if dark else 0.12) if kind else card, mc or self.line, 2
            )
        return Box(self, x, y, w, h, kind)


def full(c: Any) -> Any:
    return "#ff" + c[1:] if isinstance(c, str) and len(c) == 7 else c


class Box:
    """A tile with its colours: what lies on it is put relative to its edges."""

    def __init__(self, p: Paint, x: float, y: float, w: float, h: float, kind: str | None) -> None:
        self.p, self.x, self.y, self.w, self.h, self.kind = p, x, y, w, h, kind
        solid = p.skin == "mat" and kind is not None
        self.fg = ("#2b1d00" if kind == "light" else "#ffffff") if solid else p.fg
        self.mut = mix(self.fg, p.mc(kind or ""), 0.78) if solid else mix(p.fg, p.mut, 0.3) if kind and p.skin == "glass" else p.mut
        self.soft = al("#ffffff", 0.26) if solid else p.soft
        self.accent = p.mc(kind) if kind and not solid and p.skin != "glass" else self.fg

    def circle(
        self, cx: float, cy: float, d: float, icon: str, on: bool, what: dict[str, Any] | None, lit: bool = False, size: float = 0.58
    ) -> None:
        """A round button; on = filled with the colour of the tile."""
        p = self.p
        filled = on and self.kind and not (p.skin == "mat")
        self.p.rect(cx - d / 2, cy - d / 2, d, d, d / 2, p.mc(self.kind) if filled and self.kind else self.soft)
        p.icon(icon, cx, cy, d * size, ("#2a1f00" if self.kind == "light" else "#ffffff") if filled else self.fg, lit)
        if what:
            p.tap(cx - d / 2, cy - d / 2, d, d, what, 6)

    def pill(
        self, x: float, y: float, w: float, h: float, what: dict[str, Any] | None, text: str = "", icon: str = "", sel: bool = False
    ) -> None:
        p = self.p
        fill = p.mc(self.kind) if sel and self.kind and p.skin != "mat" else al("#ffffff", 0.5) if sel else self.soft
        color = "#2a1f00" if sel and self.kind == "light" else "#ffffff" if sel and p.skin != "mat" else self.fg
        p.rect(x, y, w, h, h / 2, fill)
        if icon:
            p.icon(icon, x + w / 2, y + h / 2, min(h * 0.5, 24), color)
        if text:
            p.text(x + 4, y + h / 2, w - 8, min(14, h * 0.36), text, color, 700, "c")
        if what:
            p.tap(x, y, w, h, what, 3)

    def stepper(self, x: float, y: float, w: float, d: float, text: str, k: str, size: float = 17) -> None:
        self.circle(x + d / 2, y + d / 2, d, "minus", False, {"do": {"k": k, "a": "down"}}, size=0.5)
        self.circle(x + w - d / 2, y + d / 2, d, "plus", False, {"do": {"k": k, "a": "up"}}, size=0.5)
        self.p.text(x + d + 2, y + d / 2, w - 2 * d - 4, size, text, self.fg, 700, "c")

    def bar(self, x: float, y: float, w: float, h: float, part: float) -> None:
        self.p.rect(x, y, w, h, h / 2, self.soft)
        if part > 0:
            self.p.rect(x, y, max(h, w * min(1.0, part)), h, h / 2, "#2fbf71" if part > 0.15 else KIND["bad"])


def wx_name(c: int | None, day: Any, s: str) -> str:
    """The picture of a weather code in a set of icons."""
    d = "night" if day in (0, False) else "day"
    if c is None:
        return "thermometer"
    if c <= 2:
        return f"clear-{d}" if c == 0 else f"mostly-clear-{d}" if c == 1 and s in ("simple", "mono") else f"partly-cloudy-{d}"
    if c == 3:
        return "overcast"
    if c < 50:
        return f"fog-{d}"
    if c < 80:
        return "drizzle" if c < 56 else "sleet" if c < 60 or 66 <= c < 70 else "rain" if c < 66 else "snow"
    if c < 90:
        return f"partly-cloudy-{d}-{'rain' if c < 85 else 'snow'}"
    return f"thunderstorms-{d}" + ("" if c == 95 else "-rain")


class Widgets:
    """state(user, admin) = what the web UI gets in /api/overview; do = the functions that control things, by the kind of the tile."""

    def __init__(
        self,
        store: Store,
        state: Callable[[str, bool], dict[str, Any]],
        do: dict[str, Callable[[str, dict[str, Any]], Awaitable[Any]]],
        wake: Callable[[list[str]], Awaitable[set[str] | None]],
        role: Callable[[str], str | None],
    ) -> None:
        self.store, self.state, self.do, self.wake, self.role = store, state, do, wake, role
        self.sent: dict[str, tuple[dict[str, Any], float]] = {}  # key of a tile -> what was just asked for, until when it is believed
        self.seen: dict[str, dict[str, Any]] = {}  # phone -> what it has painted and when it was woken
        self.s: dict[str, Any] = {}
        self.user = ""
        self.asks: dict[tuple[str, str], float] = {}  # (user, tile) -> until when an answer is waited for

    # --- data -------------------------------------------------------------------------------
    def load(self, user: str, admin: bool) -> dict[str, Any]:
        s = self.state(user, admin)
        now = time.time()
        self.sent = {k: v for k, v in self.sent.items() if v[1] > now}
        self.asks = {k: v for k, v in self.asks.items() if v > now}
        self.s, self.user = s, user
        return s

    def _patched(self, k: str, v: dict[str, Any]) -> dict[str, Any]:
        return {**v, **self.sent[k][0]} if k in self.sent else v

    def item(self, k: str) -> dict[str, Any] | None:
        """One tile in the words of the widgets: what it is, whether it is on, its texts."""
        kind, _, i = k.partition(":")
        if kind == "outdoor":
            if kind in self.s["ui"].get("denied", []):
                return None
            return {"k": k, "kind": kind, **self.outdoor()}
        if k == "alarm":
            a = self.s.get("alarm")
            return {"k": k, "kind": kind, "name": tr("Alarm"), "look": "", **self._alarm(a)} if a else None
        got = next(
            (x for x in self.s.get(LISTS.get(kind, ""), []) if x["id"] == i),
            None,
        )
        if got is None:
            return None
        v = getattr(self, "_" + kind)(got, k)
        name = got.get("name") or ""
        return {"k": k, "kind": kind, "name": name, "look": got.get("icon") if got.get("show") in ("icon", "both") else "", **v}

    def _room(self, r: dict[str, Any], k: str) -> dict[str, Any]:
        ac = r.get("ac_state") if r.get("ac") else None
        st = dict((ac or {}).get("state") or {})
        ctl, heater = r.get("control") or {}, r.get("heater")
        if ctl.get("idle"):  # a warm room waits with the unit switched off, for people the heating is on
            st |= {"power": True, "mode": "heat"}
        vals = (r.get("sensor_state") or {}).get("values") or {}
        t = (
            vals.get("temperature")
            if vals.get("temperature") is not None and (r.get("regulation") != "ac" or not r.get("ac"))
            else st.get("indoor")
        )
        target = ctl.get("effective_target")
        target = r.get("target") if target is None else target
        p = self._patched(
            k,
            {
                "power": bool(ac and ac.get("online") and st.get("power")),
                "heater": bool(heater and heater.get("enabled")),
                "target": st.get("target") if target is None else target,
                "mode": st.get("mode"),
            },
        )
        on = p["power"] or p["heater"]
        mode = p["mode"] if ac and p["mode"] in ("cool", "dry", "heat", "fan_only", "auto") else "heat"
        if p["heater"] and not p["power"]:
            mode = "heat"
        state = (
            ""
            if on
            else tr("Čeká na data")
            if r.get("ac") and not ac
            else tr("Nedostupné")
            if ac and not ac.get("online") and not heater
            else tr("Vypnuto")
            if ac or heater
            else ""
        )
        return {
            "on": mode if on else None,
            "t": t,
            "h": vals.get("humidity"),
            "target": p["target"],
            "state": state,
            "icon": "m:" + mode,
            "can": bool(ac or heater),
            "ac": bool(ac),
            "heat": bool(heater),
            "heat_first": bool(heater) and (not ac or bool(r.get("heater_first"))),
            "heater_on": p["heater"] and not p["power"],
            "warm": self._warm(t, p["target"]),
        }

    @staticmethod
    def _warm(t: float | None, d: float | None) -> str:
        if t is None or d is None:
            return ""
        x = t - d
        return "cold" if x < -1 else "" if x <= 1 else "warm" if x <= 2 else "hot"

    def _light(self, v: dict[str, Any], k: str) -> dict[str, Any]:
        v = self._patched(k, v)
        on, dim = bool(v.get("online") and v.get("on")), v["can"]["brightness"]
        pct = round(v["brightness"]) if on and dim and v.get("brightness") is not None else None
        state = tr("Nedostupné") if not v.get("online") else f"{pct} %" if pct is not None else tr("Svítí") if on else tr("Zhasnuto")
        return {"on": "light" if on else None, "state": state, "icon": "bulb", "dim": dim, "pct": pct, "can": True}

    def _vacuum(self, v: dict[str, Any], k: str) -> dict[str, Any]:
        v = self._patched(k, v)
        down = not v.get("address") or v.get("online") is False
        bad = not down and (v.get("error") or v.get("state") == "error")
        state = (
            tr("Nedostupný")
            if down
            else tr("Zjišťuji stav")
            if v.get("online") is None
            else tr("Porucha")
            if bad
            else tr(VACUUM.get(v.get("state") or "", ""))
        )
        return {
            "on": "vac" if not down and v.get("state") in ("cleaning", "returning") else None,
            "state": state,
            "icon": "vacuum",
            "runs": v.get("state") == "cleaning",
            "battery": None if down else v.get("battery"),
            "can": not down,
            "bad": bool(bad or down),
        }

    def _tv(self, v: dict[str, Any], k: str) -> dict[str, Any]:
        v = self._patched(k, v)
        on = bool(v.get("online") and v.get("on"))
        return {
            "on": "tv" if on else None,
            "icon": "tv",
            "can": True,
            "bad": v.get("online") is False,
            "state": tr("Nedostupná")
            if v.get("online") is False
            else tr("Zjišťuji stav")
            if v.get("online") is None
            else tr("Zapnuto")
            if on
            else tr("Vypnuto"),
        }

    def _car(self, v: dict[str, Any], k: str) -> dict[str, Any]:
        up = v.get("online")
        state = (
            tr("Nedostupné")
            if up is False
            else tr("Zjišťuji stav")
            if up is None
            else tr("Jede")
            if v.get("moving")
            else tr("Otevřené")
            if v.get("closed") is False
            else ""
            if v.get("locked") is None
            else tr("Zamčené")
            if v["locked"]
            else tr("Odemčené")
        )
        bad = up is False or bool(up and not v.get("moving") and (v.get("closed") is False or v.get("locked") is False))
        part = v.get("fuel") if v.get("fuel") is not None else v.get("battery")
        return {
            "on": "car" if up and v.get("moving") else None,
            "state": state,
            "icon": "a:car",
            "can": False,
            "bad": bad,
            "part": part,
            "electric": v.get("fuel") is None and v.get("battery") is not None,
            **{x: v.get(x) for x in ("range", "locked", "lights", "open", "windows", "position", "time", "online")},
        }

    def _sensors(self, t: dict[str, Any], k: str) -> dict[str, Any]:
        kind, icon = t["kind"], t.get("icon") or ""
        off = {"on": None, "can": False, "bad": not t["online"], "state": tr("Nedostupné" if t["sensors"] else "Bez zařízení")}
        if kind == "contact":
            n, own = t["open"], icon if "a:" + icon in ICONS else "door"
            pic = ("x:" + own + ("O" if n else "")) if own in ("door", "window") else "a:" + own
            if not t["online"]:
                return {**off, "icon": pic}
            text = (
                tr("Zavřené")
                if not n
                else tr("Otevřené")
                if len(t["sensors"]) == 1
                else tr(f"{n} otevřené" if n < 5 else f"{n} otevřených")
            )
            return {"on": "open" if n else None, "can": False, "icon": pic, "state": text}
        if not t["online"]:
            return {**off, "icon": "x:" + kind}
        if kind == "smoke":
            a = t["alarm"]
            text = tr("KOUŘ!") if "smoke" in a else tr("Oxid uhelnatý") if a else tr("V pořádku")
            return {"on": "alarm" if a else None, "can": False, "icon": "x:smoke", "state": text}
        if kind in ("leak", "motion"):
            words = ("TEČE!", "Sucho") if kind == "leak" else ("Pohyb", "Klid")
            on = ("alarm" if kind == "leak" else "move") if t["on"] else None
            return {"on": on, "can": False, "icon": "x:" + kind, "state": tr(words[0 if t["on"] else 1])}
        m = t["main"]
        name, unit = AIR[m["key"]]
        value = f"{round(m['value']):,}".replace(",", "\u202f") if abs(m["value"]) >= 10 else self.num(m["value"])
        word = {0: tr("Dobrý"), 1: tr("Vyvětrej"), 2: tr("Špatný")}.get(m["level"], "")
        return {
            "on": {1: "warn", 2: "bad"}.get(m["level"]),
            "can": False,
            "icon": "x:air",
            "state": f"{value} {unit}".strip(),
            "air": (value, " ".join(z for z in (unit, name) if z), word),
            "mark": word,
        }

    def _alarm(self, a: dict[str, Any]) -> dict[str, Any]:
        """Turned on from a widget and a display; turned off only with a code, in the window of the tile."""
        off, mode = a["mode"] == "off", {"off": tr("Vypnuto"), "home": tr("Doma"), "away": tr("Pryč")}[a["mode"]]
        on = "alarm" if a.get("alarm") else "warn" if a.get("entry") or a.get("exit") else None if off else "good"
        word = tr("POPLACH") if a.get("alarm") else tr("Zadej kód") if a.get("entry") else tr("Odejdi") if a.get("exit") else mode
        return {"on": on, "state": word, "icon": "a:shield", "can": off and bool(a.get("codes")), "off": off,
                "sensor": (a.get("alarm") or {}).get("sensor"), "moves": bool(a.get("entry") or a.get("exit"))}

    def _gate(self, d: dict[str, Any], k: str) -> dict[str, Any]:
        d = self._patched(k, d)
        gate, up, ask = d["kind"] == "gate", d.get("online") is not False, (self.user, k) in self.asks
        icon = d.get("icon") or ""
        shut = d.get("state") == "closed" if gate else d.get("locked")
        if gate:
            state, pic = tr(GATE.get(d.get("state") or "", "Zjišťuji stav")), "x:garage" if d.get("garage") else "a:gate"
            on = {"open": "bad", "stopped": "bad", "opening": "move", "closing": "move"}.get(d.get("state") or "")
        else:
            state = tr("Zjišťuji stav") if shut is None else tr("Zamčené") if shut else tr("Odemčené")
            pic, on = "c:lock" if shut is not False else "c:unlock", "open" if shut is False else None
        if ask:
            state, on = tr("Otevřít?") if gate else tr("Odemknout?"), "ask"
        return {
            "on": on if up else None,
            "can": up and bool(d.get("may")),
            "bad": not up,
            "ask": ask,
            "verify": d.get("verify") or [],
            "shut": shut is not False if not gate else d.get("state") not in ("open", "opening"),
            "moves": gate and d.get("state") in ("opening", "closing"),
            "icon": "a:" + icon if "a:" + icon in ICONS else pic,
            "state": state if up else tr("Nedostupné"),
        }

    _lock = _gate

    def _scene(self, s: dict[str, Any], k: str) -> dict[str, Any]:
        """Nothing is on or off; for a while it says that it was done."""
        done, icon = k in self.sent, "a:" + (s.get("icon") or "scene")
        return {"on": "good" if done else None, "can": True, "bad": False, "moves": done, "icon": icon if icon in ICONS else "a:scene",
                "state": tr("Hotovo" if done else "Spustit")}

    def _thing(self, t: dict[str, Any], k: str) -> dict[str, Any]:
        """do = what a tap does; what needs a question first (a sauna, an oven) is switched on only in the app."""
        t, kind, icon = self._patched(k, t), t["kind"], "a:" + (t.get("icon") or "")
        own = custom.kinds.get(kind)
        icon = icon if icon in ICONS else THING.get(kind) or (kind if kind in custom.icons else "a:" + own["icon"] if own else "a:shapes")
        out: dict[str, Any] = {"on": None, "can": False, "bad": False, "icon": icon, "state": "", "do": None}
        if kind == "doorbell" and (t["ring"] or not t["device"]):  # a button alone can ring as well
            return {**out, "on": "bad" if t["ring"] else None, "state": tr("Zvoní") if t["ring"] else ""}
        if not t["device"] or not t["online"] or t["error"]:
            text = "Bez zařízení" if not t["device"] else "Nedostupné" if not t["online"] else "Porucha"
            return {**out, "state": tr(text), "bad": bool(t["device"]), "on": "bad" if t["device"] and t["online"] else None}
        if own:
            f, tap = custom.face(kind, t["values"]), custom.tap(kind, t["can"], t["values"])
            value, unit = f["main"] or ("", "")
            # what a tap does is decided again when it comes, see act()
            return {**out, "on": f["color"], "state": f["chip"] or f"{value} {unit}".strip(), "can": bool(tap), "do": tap and tap[0],
                    **({"air": (value.replace(".", ",") if self.comma() else value, unit, f["chip"])} if f["main"] else {})}
        on, state, do, p = None, "", None, t.get("position")
        if kind in ("shade", "blind"):
            moves = t["state"] in ("opening", "closing")
            shut = p == 0 or p is None and t["state"] == "closed"
            on = "move" if moves else "light" if shut or p is not None and p < 100 else None
            state = (
                {"opening": tr("Otevírají se"), "closing": tr("Zavírají se")}[t["state"]]
                if moves
                else f"{tr('Zatažené')} {100 - p:g} %"
                if p is not None and 0 < p < 100
                else tr("Zatažené" if shut else "Otevřené" if p is not None or t["state"] else "Zjišťuji stav")
            )
            do = "stop" if moves else "open" if shut else "close"
            out["moves"] = moves
        elif kind == "awning":
            moves, shut = t["state"] in ("opening", "closing"), p == 0 or p is None and t["state"] == "closed"
            out["moves"] = moves
            on = "move" if moves else None if shut or p is None and not t["state"] else "light"
            part = f" {p:g} %" if p is not None and 0 < p < 100 and not moves else ""
            state = tr({"opening": "Vysouvá se", "closing": "Zasouvá se"}[t["state"]] if moves else "Zasunutá" if shut
                       else "Vysunutá" if p is not None or t["state"] else "Zjišťuji stav") + part
            do = "stop" if moves else "open" if shut else "close"
        elif kind in ("switch", "furnace", "fan", "hood", "recuperation", "purifier", "humidifier"):
            on = None if not t["on"] else "light" if kind == "switch" else "heat" if kind == "furnace" else "move"
            state = f"{t['speed']:g} %" if t["on"] and t.get("speed") is not None else tr("Zapnuto" if t["on"] else "Vypnuto")
            do = "off" if t["on"] else "on"
        elif kind in ("electricity", "water", "gas", "tank"):
            value, unit, word = self._meter(t)
            low = kind == "tank" and t["level"] is not None and t["level"] < 10
            return {**out, "on": "bad" if low else None, "state": f"{value} {unit}", "air": (value, unit, word)}
        elif kind == "irrigation":
            left = max(0, math.ceil((t["until"] - time.time()) / 60)) if t["until"] else None
            on, state = ("move", tr("Zalévá") + (f" · {left} min" if left else "")) if t["on"] else (None, tr("Vypnuto"))
            do = "stop" if t["on"] else "start"
        elif kind == "solar":
            w = t["power"]
            value, unit = ("–", "") if w is None else (str(round(w)), "W") if w < 1000 else (self.num(w / 1000), "kW")
            today = f"{self.num(t['today'])} kWh" if t["today"] is not None else ""
            return {**out, "on": "light" if (w or 0) >= 50 else None, "state": f"{value} {unit}".strip(), "air": (value, unit, today)}
        elif kind in ("floor", "sauna", "hottub", "boiler", "heatpump", "pool"):
            on = "move" if t.get("bubbles") or kind == "pool" and t["on"] and not t["heats"] else "heat" if t["on"] else None
            state = self.deg(t["temp"]) if t["temp"] is not None else tr("Zapnuto" if t["on"] else "Vypnuto")
            do = "off" if t["on"] else None if kind == "sauna" else "on"
        elif kind == "fridge":
            on, state = "bad" if t["door"] else None, self.deg(t["temp"], True) if t["temp"] is not None else ""
            state = tr("Otevřená") if t["door"] else state or tr("Zavřená")
        elif kind in ("washer", "dryer", "dishwasher", "oven", "microwave", "coffee", "charger"):
            s = t["state"] or ""
            on, text = THING_STATE.get((kind, s)) or THING_STATE.get(("", s)) or (None, "Zjišťuji stav")
            state = tr(text)
            if t.get("until") and s in ("running", "heating"):
                state += f" · {max(0, math.ceil((t['until'] - time.time()) / 60))} min"
            do = THING_DO[kind].get(s)
        elif kind == "speaker":
            s, vol = t["state"], "" if t["volume"] is None else f" · {t['volume']:g} %"
            on = "move" if s == "playing" else None
            state = tr("Hraje") + vol if s == "playing" else tr(
                {"paused": "Pozastaveno", "stopped": "Nehraje", "off": "Vypnuto"}.get(s, "Zjišťuji stav"))
            do = "pause" if s == "playing" else "play"
        elif kind in ("camera", "doorbell"):
            on, state = ("move", tr("Pohyb")) if t["motion"] else (None, "")
        elif kind == "mower":
            on, text = THING_STATE.get((kind, t["state"] or "")) or (None, "Zjišťuji stav")
            state, do = tr(text), "dock" if t["state"] == "mowing" else "start"
        do = do if do in t["can"] else None
        return {**out, "on": on, "state": state, "can": bool(do), "do": do}

    def _meter(self, t: dict[str, Any]) -> tuple[str, str, str]:
        """The number, its unit and what it is."""
        kind, v = t["kind"], t.get({"electricity": "power", "tank": "level"}.get(t["kind"], "today"))
        if kind == "electricity":
            today = f"{self.num(t['today'])} kWh" if t["today"] is not None else ""
            big = abs(v or 0) >= 1000
            return "–" if v is None else self.num(v / 1000) if big else str(round(v)), "kW" if big else "W", today
        if kind == "tank":
            return "–" if v is None else str(round(v)), "%", f"{t['litres']:.0f} l" if t["litres"] is not None else ""
        return "–" if v is None else str(round(v)) if v >= 10 else self.num(v), "l" if kind == "water" else "m³", tr("Dnes")

    def outdoor(self) -> dict[str, Any]:
        """The same as the tile with the outdoor temperature: the average of the chosen sources."""
        s, ui, w = self.s, self.s["ui"], self.s.get("weather") or {}
        sel = ui.get("outdoor_sources")
        if sel is None:
            sel = ["ac:" + a["id"] for a in s["acs"]] or ["weather"]
        ts, hs = [], []
        for a in s["acs"]:
            if "ac:" + a["id"] in sel and a.get("online") and isinstance((a.get("state") or {}).get("outdoor"), (int, float)):
                ts.append(a["state"]["outdoor"])
        for x in s["sensors"]:
            if "sensor:" + x["name"] in sel:
                ts += [x["values"]["temperature"]] if x["values"].get("temperature") is not None else []
                hs += [x["values"]["humidity"]] if x["values"].get("humidity") is not None else []
        if "weather" in sel or not ts:
            ts += [w["temp"]] if w.get("temp") is not None else []
            hs += [w["hum"]] if w.get("hum") is not None else []
        code = w.get("code")
        text = next((t for c, t in reversed(WTXT) if code is not None and code >= c), "")
        return {
            "name": s.get("place") or tr("Venku"),
            "look": "",
            "t": sum(ts) / len(ts) if ts else None,
            "h": sum(hs) / len(hs) if hs else w.get("hum"),
            "code": code,
            "day": w.get("day"),
            "state": tr(text) if text else "",
            "on": None,
            "can": False,
        }

    # --- texts ------------------------------------------------------------------------------
    @staticmethod
    def comma() -> bool:
        lang = LANG.get()
        return lang == "cs" or TABLES.get(lang, {}).get("locale", "en")[:2] in (
            "sk",
            "uk",
            "de",
            "fr",
            "es",
            "pt",
            "it",
            "pl",
            "ru",
            "tr",
            "id",
            "vi",
        )

    def num(self, v: float) -> str:
        comma = self.comma()
        s = f"{v:.1f}"
        return ("-" + s[1:] if s != "-0.0" else "0.0").replace(".", ",") if comma and s[0] == "-" else s.replace(".", ",") if comma else s

    def deg(self, v: float | None, target: bool = False) -> str:
        if v is None:
            return "–"
        if self.s["ui"].get("temp_unit") == "F":
            f = v * 9 / 5 + 32
            return (str(round(f)) if target else self.num(f)) + "°"
        return self.num(v) + "°"

    @staticmethod
    def km(v: float | None) -> str:
        return "–" if v is None else f"{round(v):,} km".replace(",", "\u202f")

    @staticmethod
    def ago(ts: float | None) -> str:
        if not ts:
            return ""
        s = max(0, time.time() - ts)
        return f"{round(s / 60)} min" if s < 3600 else f"{round(s / 3600)} h" if s < 172800 else f"{round(s / 86400)} d"

    def look(self) -> tuple[str, dict[str, Any] | None]:
        """The chosen look: the built-in one it starts from and the own one, if it is such."""
        k = self.s["ui"].get("skin") or ""
        own = looks.find(self.s.get("looks") or [], k)
        return (own["base"], own) if own else (k, None)

    def font(self) -> str:
        skin, look = self.look()
        own = (look or {}).get("font")
        return {"roboto": FONTS["mat"], "outfit": FONTS["aura"], "system": ""}[own] if own else FONTS.get(skin, "")

    # --- one device ---------------------------------------------------------------------------
    def draw(self, spec: dict[str, Any], w: float, h: float, night: bool, wx: str) -> dict[str, Any]:
        skin, look = self.look()
        if look and look["scheme"] != "auto":
            night = look["scheme"] == "dark"
        p = Paint(w, h, skin, night, wx, look)
        items = [x for x in (self.item(k) for k in spec["items"]) if x]
        kind = spec["type"]
        if kind == "weather":
            items = [{"k": "outdoor", "kind": "outdoor", **self.outdoor()}]
        if not items:
            p.box(0, 0, w, h)
            p.text(12, h / 2, w - 24, 13, tr("Zařízení už tu není"), p.mut, 500, "c")
            p.tap(0, 0, w, h, {"open": ""})
        elif kind == "tiles" and len(items) > 1:
            self.grid(p, items, w, h)
        elif kind == "tv" and w >= 170 and h >= 190:
            self.remote(p, items[0], w, h)
        elif kind == "carmap" and w >= 150 and h >= 150 and items[0].get("position"):
            self.car_map(p, items[0], w, h)
        elif items[0]["kind"] == "car":
            self.car(p, items[0], w, h, (spec.get("opt") or {}).get("show") != "percent")
        elif items[0]["kind"] == "outdoor":
            self.weather(p, items[0], w, h)
        else:
            self.device(p, items[0], 0, 0, w, h)
        return {"w": w, "h": h, "night": night, "ops": p.ops, "taps": p.taps}

    @staticmethod
    def _toggle(v: dict[str, Any]) -> dict[str, Any] | None:
        if v["kind"] == "alarm":
            return {"open": v["k"]}
        if v["kind"] in ("gate", "lock") and v.get("can"):
            if v["shut"] and v["verify"]:  # a PIN or a finger is asked for by the window of the tile
                return {"open": v["k"]}
            return {"do": {"k": v["k"], "a": "yes" if v["ask"] else "ask" if v["shut"] else "shut"}}
        return {"do": {"k": v["k"], "a": "toggle"}} if v.get("can") else None

    def _tcolor(self, b: Box, v: dict[str, Any]) -> str:
        c = {"cold": ("#1c4fd0", "#7fb0ff"), "warm": ("#c2540a", "#ffab70"), "hot": ("#c42121", "#ff8d86")}.get(v.get("warm") or "")
        return b.fg if not c or b.p.skin == "mat" and b.kind else c[b.p.night]

    def small(self, p: Paint, v: dict[str, Any], x: float, y: float, w: float, h: float, value: str, name: str) -> None:
        """One field of the grid: a round button (or an icon), a value and a name."""
        b = p.box(x, y, w, h, v.get("on"))
        what, lit, cx = self._toggle(v), v["kind"] == "light" and bool(v.get("on")), x + w / 2
        if h < 78:  # a phone lying on its side
            d = min(h - 12, 40, w * 0.42)
            if what:
                b.circle(x + 8 + d / 2, y + h / 2, d, v["icon"], bool(v.get("on")), what, lit)
            else:
                p.icon(v["icon"], x + 8 + d / 2, y + h / 2, d * 0.75, b.fg)
            p.text(x + 14 + d, y + h / 2 - 8, w - d - 20, 14, value, b.fg, 700)
            p.text(x + 14 + d, y + h / 2 + 9, w - d - 20, 11, name, b.mut)
            return
        d = min(46, w - 14, h * 0.46)
        top = y + (h - d - 36) / 2
        if what:
            b.circle(cx, top + d / 2, d, v["icon"], bool(v.get("on")), what, lit)
        else:
            p.icon(v["icon"], cx, top + d / 2, d * 0.8, b.fg)
        p.text(x + 4, top + d + 12, w - 8, 14, value, b.fg, 700, "c")
        p.text(x + 5, top + d + 29, w - 10, 11.5, name, b.mut, 500, "c")

    def device(self, p: Paint, v: dict[str, Any], x: float, y: float, w: float, h: float) -> None:
        p.tap(x, y, w, h, {"open": v["k"]})
        kind, on, lit = v["kind"], bool(v.get("on")), v["kind"] == "light" and bool(v.get("on"))
        room = kind == "room"
        if w < 116:
            value = (
                (
                    self.deg(v["target"], True)
                    if on
                    else self.deg(v["t"])
                    if not v["can"] or v["t"] is not None and h >= 78 and not v["state"]
                    else v["state"]
                )
                if room
                else v["state"]
            )
            return self.small(p, v if not room or v["can"] else {**v, "icon": "drop"}, x, y, w, h, value, v["name"])
        b = p.box(x, y, w, h, v.get("on"))
        steps = room and v["can"] and v["target"] is not None
        if h < 135:  # one row
            d = min(44, h - 16)
            big = w >= 300
            if steps and not big:
                d = min(36, d)
            m = 14 if big or not steps else 10
            cy = y + h / 2
            if v["can"]:
                b.circle(x + m + d / 2, cy, d, v["icon"], on, self._toggle(v), lit)
            else:
                p.icon("drop" if room else v["icon"], x + m + d / 2, cy, d * 0.75, b.fg)
            tx, right = x + m + d + (11 if big or not steps else 7), x + w - m
            if steps and w >= 185:
                sd = min(44 if big else 34, h - 16)
                sw = 2 * sd + (62 if big else 44)
                b.stepper(right - sw, cy - sd / 2, sw, sd, self.deg(v["target"], True), v["k"], 18 if big else 14)
                right -= sw + 6
            elif kind == "light" and v["dim"] and w >= 270:
                sd = min(44, h - 16)
                sw = 2 * sd + 10
                b.stepper(right - sw, cy - sd / 2, sw, sd, "", v["k"])
                right -= sw + 6
            elif kind == "alarm" and v["can"] and w >= 310:
                sd = min(44, h - 16)
                for a, t in (("away", tr("Pryč")), ("home", tr("Doma"))):
                    b.pill(right - 66, cy - sd / 2, 66, sd, {"do": {"k": v["k"], "a": a}}, t)
                    right -= 72
            value = self.deg(v["t"]) if room else v["state"]
            p.text(tx, cy - 9, right - tx, 20 if big or not steps else 16, value, self._tcolor(b, v) if room else b.fg, 700)
            p.text(tx, cy + 12, right - tx, 13 if big or not steps else 11.5, v["name"], b.mut)
            return None
        # a square and bigger
        m, d = 14, min(46, h * 0.27)
        wide = w >= 200
        bottom = min(44.0, h * 0.24)
        p.text(x + m, y + m + d / 2, w - 2 * m - d - 6, 15 if not wide else 17, v["name"], b.fg, 600)
        if v["can"] and kind != "alarm":
            b.circle(x + w - m - d / 2, y + m + d / 2, d, v["icon"], on, self._toggle(v), lit)
        mid = y + m + d + (h - 2 * m - d - bottom) / 2
        cx, fw = x + w / 2, w - 2 * m
        if room:
            p.text(x + m, mid, fw, min(58, h * 0.22, w * 0.27), self.deg(v["t"]), self._tcolor(b, v), 600, "c")
            if steps:
                b.stepper(x + m, y + h - m - bottom, fw, bottom, self.deg(v["target"], True), v["k"], 18)
            elif v["h"] is not None:
                p.text(x + m, y + h - m - bottom / 2, fw, 14, f"{round(v['h'])} %", b.mut, 500, "c")
            return None
        if kind == "light" and v["dim"]:
            p.text(x + m, mid, fw, min(46, h * 0.18, w * 0.2), v["state"], b.fg, 600, "c")
            if wide:
                n, gap = 4, 8.0
                bw = (fw - gap * (n - 1)) / n
                near = min((25, 50, 75, 100), key=lambda q: abs(q - v["pct"])) if v["pct"] else 0
                for i, q in enumerate((25, 50, 75, 100)):
                    b.pill(
                        x + m + i * (bw + gap),
                        y + h - m - bottom,
                        bw,
                        bottom,
                        {"do": {"k": v["k"], "a": "brightness", "v": q}},
                        f"{q} %",
                        sel=q == near,
                    )
            else:
                b.stepper(x + m, y + h - m - bottom, fw, bottom, "", v["k"])
            return None
        if v.get("air"):
            value, unit, word = v["air"]
            p.text(x + m, mid - 8, fw, min(58, h * 0.22, w * 0.27), value, b.fg, 700, "c")
            p.text(x + m, mid + min(58, h * 0.22, w * 0.27) * 0.62, fw, 13, unit, b.mut, 500, "c")
            p.text(x + m, y + h - m - bottom / 2, fw, 17, word, b.fg, 600, "c")
            return None
        if kind in ("gate", "lock") and v["can"]:
            size = min(84, h * 0.25, w * 0.4)
            p.icon(v["icon"], cx, mid - 13, size, b.accent)
            p.text(x + m, mid + size / 2 + 1, fw, 17, v["state"], b.fg, 600, "c")
            hw, by, do = (fw - 8) / 2, y + h - m - bottom, lambda a: {"do": {"k": v["k"], "a": a}}
            if v["ask"]:
                b.pill(x + m, by, hw, bottom, do("no"), tr("Ne"))
                b.pill(x + m + hw + 8, by, hw, bottom, do("yes"), tr("Ano"), sel=True)
            else:
                opens, closes = (tr("Otevřít"), tr("Zavřít")) if kind == "gate" else (tr("Odemknout"), tr("Zamknout"))
                b.pill(x + m, by, fw, bottom, self._toggle(v), opens if v["shut"] else closes)
            return None
        if kind == "alarm":
            size = min(84, h * 0.25, w * 0.4)
            p.icon(v["icon"], cx, mid - 13, size, b.accent)
            p.text(x + m, mid + size / 2 + 1, fw, 17, v["state"], b.fg, 600, "c")
            hw, by = (fw - 8) / 2, y + h - m - bottom
            if v["can"]:
                for i, (a, t) in enumerate((("home", tr("Doma")), ("away", tr("Pryč")))):
                    b.pill(x + m + i * (hw + 8), by, hw, bottom, {"do": {"k": v["k"], "a": a}}, t)
            elif not v["off"]:
                b.pill(x + m, by, fw, bottom, {"open": v["k"]}, tr("Vypnout"))
            return None
        run = kind == "vacuum" and v["can"]
        size = min(84, h * (0.25 if run else 0.32), w * 0.4)
        p.icon(v["icon"], cx, mid - (13 if run else 6), size, b.accent if kind != "light" else b.fg, lit)
        if run:
            p.text(
                x + m,
                mid + size / 2 + 1,
                fw,
                15,
                " · ".join(z for z in (v["state"], f"{v['battery']} %" if v["battery"] is not None else "") if z),
                b.fg,
                600,
                "c",
            )
            hw = (fw - 8) / 2
            b.pill(
                x + m,
                y + h - m - bottom,
                hw,
                bottom,
                {"do": {"k": v["k"], "a": "pause" if v["runs"] else "start"}},
                icon="pause" if v["runs"] else "play",
            )
            b.pill(x + m + hw + 8, y + h - m - bottom, hw, bottom, {"do": {"k": v["k"], "a": "dock"}}, icon="a:home")
        else:
            p.text(x + m, y + h - m - bottom / 2, fw, 18, v["state"], b.fg, 600, "c")
        return None

    # --- more tiles ---------------------------------------------------------------------------
    def grid(self, p: Paint, items: list[dict[str, Any]], w: float, h: float) -> None:
        gap = 8.0
        items = items[: max(1, int((w + gap) / (48 + gap)) * int((h + gap) / (48 + gap)))]  # only what fits
        best = max(
            range(1, len(items) + 1),
            key=lambda c: min((w - gap * (c - 1)) / c, (h - gap * (math.ceil(len(items) / c) - 1)) / math.ceil(len(items) / c) * 0.85),
        )
        rows = math.ceil(len(items) / best)
        th = (h - gap * (rows - 1)) / rows
        for i, v in enumerate(items):
            r, c = divmod(i, best)
            n = best if r < rows - 1 else len(items) - best * (rows - 1)  # the last row fills the width
            tw = (w - gap * (n - 1)) / n
            self.tile(p, v, c * (tw + gap), r * (th + gap), tw, th)

    def tile(self, p: Paint, v: dict[str, Any], x: float, y: float, w: float, h: float) -> None:
        """A tile of the web UI."""
        if h < 100 or w < 84:
            if v["kind"] == "outdoor":
                return self.weather(p, v, w, h, x, y)
            if v["kind"] == "car":
                p.tap(x, y, w, h, {"open": v["k"]})
                return self.small(p, v, x, y, w, h, f"{v['part']} %" if v["part"] is not None else v["state"], v["name"])
            return self.device(p, v, x, y, w, h)
        p.tap(x, y, w, h, {"open": v["k"]})
        b = p.box(x, y, w, h, v.get("on"))
        m, cx, u = 11.0, x + w / 2, min(w, h * 0.8)
        ty = y + m + 8
        left = x + m
        if v["look"]:
            p.icon("a:" + v["look"], left + 8, ty, 17, b.fg)
            left += 22
        p.text(left, ty, x + w - m - left, 13.5, v["name"], b.fg, 600)
        foot = y + h - m - 13
        mid = (ty + 10 + foot - 13) / 2
        if v["kind"] in ("room", "outdoor"):
            if v["kind"] == "outdoor" and v["code"] is not None:
                self.wx(p, v, x + w - m - 26, y + 4, 30)
            p.text(x + 8, mid, w - 16, min(52, u * 0.31), self.deg(v["t"]), self._tcolor(b, v), 600, "c")
            if v.get("can"):
                on = bool(v["on"])
                label = self.deg(v["target"], True) if on else v["state"]
                cw = min(w - 2 * m, 40 + 7.6 * len(label))
                fill = p.mc(v["on"]) if on and p.skin in ("", "oneui") else al("#ffffff", 0.92) if on and p.skin == "glass" else b.soft
                color = "#ffffff" if on and p.skin in ("", "oneui") else "#15181d" if on and p.skin == "glass" else b.fg
                p.rect(x + w - m - cw, foot - 14, cw, 28, 14, fill)
                p.icon(v["icon"], x + w - m - cw + 15, foot, 17, color)
                p.text(x + w - m - cw + 27, foot, cw - 34, 13, label, color, 700)
                p.tap(x + w - m - cw, foot - 14, cw, 28, self._toggle(v) or {}, 8)
                if v["h"] is not None and w - cw > 80:
                    p.text(x + m, foot, w - cw - 2 * m - 4, 12, f"{round(v['h'])} %", b.mut)
            elif v["h"] is not None:
                p.text(x + m, foot, w - 2 * m, 12, f"{round(v['h'])} %", b.mut)
            return None
        size = min(62, u * 0.42)
        if v["kind"] == "light":
            b.circle(cx, mid, size, "bulb", bool(v["on"]), self._toggle(v), bool(v["on"]))
            p.text(x + m, foot, w - 2 * m, 13, v["state"], b.fg if v["on"] else b.mut, 600, "c")
            return None
        if v.get("air"):
            p.text(x + 8, mid - 6, w - 16, min(48, u * 0.29), v["air"][0], b.fg, 700, "c")
            p.text(x + 8, mid + min(48, u * 0.29) * 0.62, w - 16, 11.5, v["air"][1], b.mut, 500, "c")
            v = {**v, "state": v["air"][2]}
        else:
            p.icon(v["icon"], cx, mid, size, b.accent if v["kind"] != "car" else b.fg)
        more = f"{v['part']} %" if v.get("part") is not None else f"{v['battery']} %" if v.get("battery") is not None else ""
        on_bad = v.get("on") in ("bad", "alarm")
        both = more and w - 2 * m - 42 >= 20 + 7.6 * len(v["state"])
        if both:
            p.text(x + m, foot, 44, 12, more, b.mut)
        if v["state"]:
            cw = min(w - 2 * m - (42 if both else 0), 20 + 7.6 * len(v["state"]))
            bad = v.get("bad") or on_bad
            p.rect(x + w - m - cw, foot - 13, cw, 26, 13, KIND["bad"] if bad else b.soft)
            p.text(x + w - m - cw + 6, foot, cw - 12, 12.5, v["state"], "#ffffff" if bad else b.fg, 700, "c")
        return None

    # --- television ---------------------------------------------------------------------------
    def remote(self, p: Paint, v: dict[str, Any], w: float, h: float) -> None:
        b = p.box(0, 0, w, h)
        p.tap(0, 0, w, h, {"open": v["k"]})
        m = 14.0
        key = lambda name: {"do": {"k": v["k"], "a": "key", "v": name}}  # noqa: E731
        head = min(48.0, h * 0.15) if h >= 250 else 0.0
        foot = min(52.0, h * 0.17)
        if head:
            p.icon("tv", m + 15, m + head / 2, 30, b.fg)
            p.text(m + 40, m + head / 2 - 9, w - 2 * m - 48 - head, 18, v["name"], b.fg, 700)
            p.text(m + 40, m + head / 2 + 11, w - 2 * m - 48 - head, 12.5, v["state"], b.mut)
            b.circle(w - m - head / 2, m + head / 2, head, "power", False, key("power"), size=0.48)
        top, end = m + head + (10 if head else 0), h - m - foot - 10
        area = end - top
        rocker = min(62.0, w * 0.16)
        wide = w >= 260
        d = min(area, w - 2 * m - (2 * (rocker + 10) if wide else 0), 260)
        cx, cy = w / 2, top + area / 2
        p.rect(cx - d / 2, cy - d / 2, d, d, d / 2, b.soft)
        ok = d * 0.42
        p.rect(cx - ok / 2, cy - ok / 2, ok, ok, ok / 2, al("#ffffff", 0.2 if p.night else 0.75))
        p.text(cx - ok / 2, cy, ok, min(20, ok * 0.3), "OK", b.fg, 700, "c")
        far, a = d * 0.355, d * 0.29
        for name, dx, dy in (("up", 0, -1), ("down", 0, 1), ("left", -1, 0), ("right", 1, 0)):
            px, py = cx + dx * far, cy + dy * far
            p.icon(name, px, py, min(30, d * 0.15), b.fg)
            p.tap(
                px - (d * 0.3 if dx == 0 else a / 2),
                py - (d * 0.3 if dy == 0 else a / 2),
                d * 0.6 if dx == 0 else a,
                d * 0.6 if dy == 0 else a,
                key(name),
            )
        p.tap(cx - ok / 2, cy - ok / 2, ok, ok, key("ok"))
        if wide:
            rh = min(d, 206.0)
            for rx, label, up, down, i1, i2 in (
                (m, "VOL", "vol_up", "vol_down", "plus", "minus"),
                (w - m - rocker, "CH", "ch_up", "ch_down", "up", "down"),
            ):
                p.rect(rx, cy - rh / 2, rocker, rh, rocker / 2, b.soft)
                p.icon(i1, rx + rocker / 2, cy - rh / 2 + rocker * 0.5, 25, b.fg)
                p.icon(i2, rx + rocker / 2, cy + rh / 2 - rocker * 0.5, 25, b.fg)
                p.text(rx, cy, rocker, 12, label, b.mut, 700, "c")
                p.tap(rx, cy - rh / 2, rocker, rh / 2, key(up))
                p.tap(rx, cy, rocker, rh / 2, key(down))
        row = [("back", "back"), ("home", "house"), ("mute", "mute")]
        if not wide:
            row = [("vol_down", "minus"), ("back", "back"), ("home", "house"), ("vol_up", "plus")]
        if not head:
            row = [("power", "power"), *row]
        bw = (w - 2 * m - 8 * (len(row) - 1)) / len(row)
        for i, (name, icon) in enumerate(row):
            b.pill(m + i * (bw + 8), h - m - foot, bw, foot, key(name), icon=icon)

    # --- cars -----------------------------------------------------------------------------------
    def car(self, p: Paint, v: dict[str, Any], w: float, h: float, km: bool) -> None:
        p.tap(0, 0, w, h, {"open": v["k"]})
        part = f"{v['part']} %" if v["part"] is not None else "–"
        value = self.km(v["range"]) if km and v["range"] is not None else part
        if w < 116:
            return self.small(p, v, 0, 0, w, h, value, v["name"])
        b = p.box(0, 0, w, h, v.get("on"))
        lock = "c:unlock" if v["locked"] is False else "c:lock"
        good, alarm = ("#5be08a", "#ff8d86") if p.night else ("#13804a", "#c42121")
        tone = b.fg if p.skin == "mat" and v["on"] else alarm if v["bad"] else good
        if h < 135:
            p.icon("a:car", 34, h / 2, 34, b.fg)
            right = w - 14
            if w >= 230 and v["state"]:
                p.icon(lock, w - 26, h / 2, 24, tone)
                right -= 34
            if w >= 300 and km:
                p.text(right - 62, h / 2, 60, 17, part, b.fg, 700, "r")
                right -= 68
            p.text(60, h / 2 - 9, right - 60, 20, value, b.fg, 700)
            p.text(60, h / 2 + 12, right - 60, 13, v["name"], b.mut)
            return None
        if w < 230:
            m = 14
            p.text(m, m + 9, w - 2 * m, 15, v["name"], b.fg, 600)
            size = min(74, h * 0.3, w * 0.45)
            p.icon("a:car", w / 2, m + 24 + (h * 0.5 - 44) / 2 + 6, size, b.fg)
            p.text(m, h * 0.62, w - 2 * m, min(34, h * 0.15), value, b.fg, 700, "c")
            b.bar(m, h * 0.755, w - 2 * m, 8, (v["part"] or 0) / 100)
            if v["state"]:
                tw = min(w - 2 * m, 28 + 7.4 * len(v["state"]))
                p.icon(lock, w / 2 - tw / 2 + 10, h - m - 11, 19, tone)
                p.text(w / 2 - tw / 2 + 25, h - m - 11, tw - 25, 13, v["state"], tone, 700)
            return None
        self._car_head(p, b, v, 16, 16, w - 32)
        box = min(66.0, h * 0.33)
        b.bar(16, (16 + 46 + h - 16 - box) / 2 - 4, w - 32, 8, (v["part"] or 0) / 100)
        self._car_state(p, b, v, 16, h - 16 - box, w - 32, box)
        return None

    def _car_head(self, p: Paint, b: Box, v: dict[str, Any], x: float, y: float, w: float) -> None:
        p.icon("a:car", x + 17, y + 22, 34, b.fg)
        p.text(x + 45, y + 13, w * 0.5, 21, self.km(v["range"]) if v["range"] is not None else v["name"], b.fg, 700)
        p.text(x + 45, y + 34, w * 0.5, 13, v["name"] if v["range"] is not None else v["state"], b.mut)
        if v["part"] is not None:
            p.icon("c:bat" if v["electric"] else "c:fuel", x + w - 74, y + 22, 26, b.fg)
            p.text(x + w - 56, y + 22, 56, 20, f"{v['part']} %", b.fg, 700, "r")

    def _car_state(self, p: Paint, b: Box, v: dict[str, Any], x: float, y: float, w: float, h: float) -> None:
        opened, wins = v["open"], v["windows"] or []
        doors = None if opened is None else [n for i, n in enumerate(opened) if i not in wins]
        glass = None if opened is None else [n for i, n in enumerate(opened) if i in wins]
        cells = [
            (
                None if v["locked"] is None else v["locked"],
                "c:unlock" if v["locked"] is False else "c:lock",
                tr("Zámek") if v["locked"] is None else tr("Zamčené") if v["locked"] else tr("Odemčené"),
            ),
            (None if doors is None else not doors, "c:door", ", ".join(tr(n) for n in doors) if doors else tr("Dveře")),
            (
                None if glass is None else not glass,
                "c:winO" if glass else "c:win",
                ", ".join(tr(n) for n in glass) if glass else tr("Okna"),
            ),
            (None if v["lights"] is None else not v["lights"], "c:lamp", tr("Světla")),
        ]
        cw = (w - 24) / 4
        for i, (ok, icon, label) in enumerate(cells):
            cx = x + i * (cw + 8)
            p.rect(
                cx,
                y,
                cw,
                h,
                16,
                b.soft if ok is None else al("#2fbf71", 0.24 if p.night else 0.2) if ok else al(KIND["bad"], 0.42 if p.night else 0.24),
            )
            p.icon(icon, cx + cw / 2, y + h * 0.38, min(27, h * 0.42), b.fg)
            p.text(cx + 3, y + h * 0.78, cw - 6, 12, label, b.fg, 500, "c")

    def car_map(self, p: Paint, v: dict[str, Any], w: float, h: float) -> None:
        p.tap(0, 0, w, h, {"open": v["k"]})
        b = p.box(0, 0, w, h, None)
        pos = v["position"]
        full_info = h >= 250 and w >= 230
        info = 112.0 if full_info else 46.0
        r = min(26.0, w * 0.3, h * 0.36)
        mh = h - info
        z, size = 17, 160.0
        n = 2**z
        lat = math.radians(max(-85.0, min(85.0, float(pos["lat"]))))
        tx, ty = (float(pos["lon"]) + 180) / 360 * n, (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n
        ox, oy = w / 2 - tx * size, mh * 0.55 - ty * size
        q = Paint(w, h, p.skin, p.night, look=p.look or None)
        q.rect(0, 0, w, mh, 0, "#242a3d" if p.night else "#eef0ec")
        for i in range(math.floor(-ox / size), math.floor((w - ox) / size) + 1):
            for j in range(math.floor(-oy / size), math.floor((mh - oy) / size) + 1):
                if 0 <= j < n:
                    q.picture(
                        ox + i * size,
                        oy + j * size,
                        size + 0.4,
                        size + 0.4,
                        f"https://tile.openstreetmap.org/{z}/{i % n}/{j}.png",
                        NIGHT_MAP if p.night else None,
                    )
        px, py = w / 2 - 25, mh * 0.55 - 60
        for color, fill in (("#2f6bff", 1), ("#ffffff", 0)):
            q.ops.append(["p", round(px, 1), round(py, 1), 1.14, full(color), 2.5, PIN, fill])
        q.icon("a:car", w / 2, mh * 0.55 - 36, 27, "#ffffff")
        q.rect(w - 112, mh - 20, 106, 15, 6, al("#101422" if p.night else "#ffffff", 0.75))
        q.text(w - 109, mh - 12.4, 100, 9.5, "© OpenStreetMap", p.fg, 500, "c")
        p.ops.append(["c", 0, 0, w, mh, [r, r, 0, 0], q.ops])
        if not full_info:
            p.text(14, mh + 15, w - 28, 14, self.km(v["range"]) if v["range"] is not None else v["name"], b.fg, 700)
            p.text(14, mh + 33, w - 28, 11.5, pos.get("address") or v["name"], b.mut)
            return
        self._car_head(p, b, v, 16, mh + 10, w - 32)
        tone = ("#ff8d86" if p.night else "#c42121") if v["bad"] else ("#5be08a" if p.night else "#13804a")
        sw = min(w * 0.4, 30 + 7.4 * len(v["state"])) if v["state"] else 0
        p.text(16, mh + 72, w - 40 - sw, 15, pos.get("address") or f"{float(pos['lat']):.5f}, {float(pos['lon']):.5f}", b.fg, 600)
        if v["time"]:
            p.text(16, mh + 91, w - 40 - sw, 12, tr(f"Údaje z auta před {self.ago(v['time'])}"), b.mut)
        if sw:
            p.icon("c:unlock" if v["locked"] is False else "c:lock", w - 16 - sw + 10, mh + 81, 20, tone)
            p.text(w - 16 - sw + 25, mh + 81, sw - 25, 13, v["state"], tone, 700)

    # --- weather --------------------------------------------------------------------------------
    def wx(self, p: Paint, v: dict[str, Any], x: float, y: float, size: float) -> None:
        s = "mono" if p.wx == "white" else p.wx
        name = wx_name(v["code"], v["day"], s)
        r, g, b = rgb(p.fg)
        p.picture(
            x,
            y,
            size,
            size,
            f"/widget/wx/{s}-{name}.png",
            [0, 0, 0, 0, r, 0, 0, 0, 0, g, 0, 0, 0, 0, b, 0, 0, 0, 1, 0] if s == "mono" else None,
        )

    def weather(self, p: Paint, v: dict[str, Any], w: float, h: float, x: float = 0, y: float = 0) -> None:
        p.tap(x, y, w, h, {"open": "outdoor"})
        b = p.box(x, y, w, h)
        cx = x + w / 2
        if w < 116 and h >= 78:
            s = min(w - 6, h * 0.58, 62)
            self.wx(p, v, cx - s / 2, y + h * 0.42 - s / 2 - 2, s)
            p.text(x + 4, y + h * 0.8, w - 8, 18, self.deg(v["t"]), b.fg, 700, "c")
        elif h < 135:
            s = min(h - 8, w * 0.4, 64)
            self.wx(p, v, x + 8, y + h / 2 - s / 2, s)
            tx = x + 14 + s
            p.text(tx, y + h / 2 - (9 if h >= 60 else 0), x + w - 8 - tx, min(25, h * 0.4), self.deg(v["t"]), b.fg, 700)
            if h >= 60:
                p.text(tx, y + h / 2 + 14, x + w - 8 - tx, 12.5, v["state"] or v["name"], b.mut)
        else:
            m = 14
            p.text(x + m, y + m + 9, w - 2 * m, 15, v["name"], b.fg, 600)
            more = " · ".join(z for z in (v["state"], f"{round(v['h'])} %" if v["h"] is not None and w >= 200 else "") if z)
            p.text(x + m, y + h - m - 8, w - 2 * m, 13.5, more, b.mut, 500, "c")
            top, room = y + m + 20, h - 2 * m - 40
            if w >= 200:
                s = min(room, w * 0.4, 130)
                self.wx(p, v, cx - s - 2, top + room / 2 - s / 2, s)
                p.text(cx + 8, top + room / 2, w / 2 - m - 4, min(56, w * 0.17), self.deg(v["t"]), b.fg, 700)
            else:
                s = min(room * 0.62, w * 0.66)
                self.wx(p, v, cx - s / 2, top, s)
                p.text(x + m, top + room * 0.82, w - 2 * m, min(42, room * 0.36), self.deg(v["t"]), b.fg, 700, "c")

    # --- what a phone asks for --------------------------------------------------------------------
    @staticmethod
    def spec(raw: Any) -> dict[str, Any]:
        """{"n": number of the widget, "type", "items": [keys], "opt": {"show"}, "sizes": [[w, h], …], "night": [true, false]}"""
        if not isinstance(raw, dict) or raw.get("type") not in TYPES:
            raise ValueError("Neznámý widget")
        items, sizes, night = raw.get("items") or [], raw.get("sizes") or [], raw.get("night") or [False]
        if not isinstance(items, list) or len(items) > 40 or not all(isinstance(x, str) and len(x) < 100 for x in items):
            raise ValueError("Neznámý widget")
        ok = (
            isinstance(sizes, list)
            and 1 <= len(sizes) <= 8
            and all(
                isinstance(s, list)
                and len(s) == 2
                and all(isinstance(q, (int, float)) and not isinstance(q, bool) and 30 <= q <= 3000 for q in s)
                for s in sizes
            )
        )
        if not ok or not isinstance(night, list) or not all(isinstance(x, bool) for x in night) or not 1 <= len(night) <= 2:
            raise ValueError("Neznámý widget")
        opt = raw.get("opt") if isinstance(raw.get("opt"), dict) else {}
        return {
            "n": raw.get("n") if isinstance(raw.get("n"), int) else 0,
            "type": raw["type"],
            "items": items,
            "opt": {"show": "percent" if opt.get("show") == "percent" else "range"},
            "sizes": sizes,
            "night": night,
        }

    def paint(self, user: str, admin: bool, body: dict[str, Any]) -> dict[str, Any]:
        raw = body.get("widgets")
        if not isinstance(raw, list) or len(raw) > 60:
            raise ValueError("Neznámý widget")
        specs = [self.spec(x) for x in raw]
        self.load(user, admin)
        icons = body.get("icons") if body.get("icons") in WX_SETS else "color"
        out = [
            {"n": x["n"], "views": [self.draw(x, float(w), float(h), n, icons) for w, h in x["sizes"] for n in x["night"]]} for x in specs
        ]
        phone = body.get("phone")
        if isinstance(phone, str) and ID_RE.fullmatch(phone) and body.get("all") is True:
            self.remember(phone, user, body.get("push"), specs)
        again = 0  # seconds after which the app asks again by itself: a question ends, a gate arrives
        for v in (self.item(k) for x in specs for k in x["items"]):
            if v and (v.get("ask") or v.get("moves")):
                again = max(again, ASK + 1 if v.get("ask") else 10)
        return {"font": self.font(), "widgets": out, "again": again}

    def choices(self, user: str, admin: bool, kind: str) -> dict[str, Any]:
        """What a widget of this type can show, for the screen the app opens when it is added."""
        s = self.load(user, admin)
        rooms = [("room:" + r["id"], r["name"], tr("Topení a klimatizace")) for r in s["rooms"]
                 if kind == "tiles" or r.get("ac") or r.get("heater")]
        lights = [("light:" + x["id"], x["name"], tr("Světla")) for x in s["light_tiles"]]
        vacuums = [("vacuum:" + x["id"], x["name"], tr("Vysavače")) for x in s["vacuums"]]
        tvs = [("tv:" + x["id"], x["name"], tr("Televize")) for x in s["tvs"]]
        cars = [("car:" + x["id"], x["name"], tr("Auta")) for x in s["cars"] if kind != "carmap" or x.get("position")]
        safe = [("sensors:" + x["id"], x["name"], tr("Senzory")) for x in s["sensor_tiles"]]
        doors = [(f"{x['kind']}:{x['id']}", x["name"], tr("Brány a zámky")) for x in s["doors"]]
        doors += [("thing:" + x["id"], x["name"], tr("Zařízení")) for x in s.get("things", [])]
        doors += [("scene:" + x["id"], x["name"], tr("Scény")) for x in s.get("scenes", [])]
        guard = [("alarm", tr("Alarm"), tr("Dveře, okna a bezpečí"))] if s.get("alarm") else []
        got = {
            "device": rooms + lights + vacuums + tvs + doors + safe + guard,
            "tv": tvs,
            "car": cars,
            "carmap": cars,
            "tiles": rooms + lights + vacuums + tvs + cars + doors + safe
            + guard + [("outdoor", tr("Venkovní teplota"), tr("Dům"))] * ("outdoor" not in s["ui"].get("denied", [])),
        }.get(kind, [])
        none = (
            tr("Mapu auta vidí jen administrátor a jen u auta, které posílá svou polohu.")
            if kind == "carmap"
            else tr("Není tu žádné zařízení, které by tenhle widget mohl ukázat.")
        )
        return {
            "title": tr("Vyber dlaždice") if kind == "tiles" else tr("Co má widget ukazovat"),
            "multi": kind == "tiles",
            "add": tr("Přidat"),
            "none": none,
            "items": [{"id": k, "name": n, "group": g} for k, n, g in got],
            "show": [["range", tr("Dojezd v km")], ["percent", tr("Palivo nebo baterie v %")]] if kind == "car" else [],
        }

    def _kind(self, i: str) -> str:
        return next((x["kind"] for x in self.s.get("things", []) if x["id"] == i), "")

    # --- taps -------------------------------------------------------------------------------------
    async def act(self, user: str, admin: bool, what: Any) -> None:
        if not isinstance(what, dict) or not isinstance(what.get("k"), str):
            raise ValueError("Neznámý widget")
        self.load(user, admin)
        k, a, val = what["k"], what.get("a"), what.get("v")
        v = self.item(k)
        kind, _, i = k.partition(":")
        if v is None or kind not in self.do:
            raise LookupError("Zařízení už tu není")
        if kind == "alarm" and a in ("home", "away"):
            await self.do[kind](user, a)
            return
        cmd: dict[str, Any] | None = None
        shown: dict[str, Any] = {}
        if kind == "room" and a == "toggle" and v["can"]:
            key = "heater" if v["heat_first"] else "power"
            cmd = {"power": False, "heater": False} if v["on"] and v["ac"] and v["heat"] else {key: not v["on"]}
            shown = {"power": False, "heater": False, **cmd}
        elif kind == "room" and a in ("up", "down") and v["target"] is not None:
            step = 5 / 9 if self.s["ui"].get("temp_unit") == "F" else 0.5
            t = max(16.0, min(30.0, round((v["target"] + (step if a == "up" else -step)) * 2) / 2))
            cmd = shown = {"target": t}
        elif kind == "room" and a == "mode" and val in ROOM_MODES and v["can"]:
            cmd = {k: x for k, x in ROOM_MODES[val].items() if v["ac"] or k == "heater"}
            shown = {"power": False, "heater": False, **cmd}
        elif kind == "light" and a == "toggle":
            cmd = shown = {"on": not v["on"]}
        elif kind == "light" and v["dim"] and (a in ("up", "down") or a == "brightness" and isinstance(val, int) and 1 <= val <= 100):
            b = val if a == "brightness" else max(5, min(100, round(((v["pct"] or 0) + (20 if a == "up" else -20)) / 10) * 10))
            cmd, shown = {"brightness": b}, {"brightness": b, "on": True}
        elif kind == "vacuum" and a in ("toggle", "start", "pause", "dock"):
            act = ("dock" if v["runs"] else "start") if a == "toggle" else a
            cmd, shown = {"action": act}, {"state": {"start": "cleaning", "pause": "paused", "dock": "returning"}[act]}
        elif kind == "scene" and a == "toggle":
            failed = await self.do[kind](i, None)
            if not failed:
                self.sent[k] = ({}, time.time() + LOCAL)
            return
        elif kind == "thing" and a == "toggle" and v["can"]:
            own = self._kind(i) in custom.kinds
            if own:
                x = next(x for x in self.s["things"] if x["id"] == i)
                await self.do[kind](i, custom.tap(x["kind"], x["can"], x["values"]))
                return
            await self.do[kind](i, (v["do"], 15 if v["do"] == "start" and self._kind(i) == "irrigation" else None))
            return
        elif kind == "tv" and (a == "toggle" or a == "key" and val in TV_WIDGET_KEYS):
            cmd = {"key": "power" if a == "toggle" else val}
            shown = {"on": not v["on"], "online": True} if cmd["key"] == "power" else {}
        elif kind in ("gate", "lock") and v["can"] and a in ("ask", "no", "yes", "shut"):
            waits = self.asks.pop((user, k), None)
            if a == "ask" or a == "yes" and waits is None:  # an answer that came too late is only a new question
                self.asks[user, k] = time.time() + ASK
                return
            if a == "no":
                return
            action = ("open" if a == "yes" else "close") if kind == "gate" else "unlock" if a == "yes" else "lock"
            await self.do[kind](i, (action, user, admin))
            return
        if cmd is None:
            raise ValueError("Neznámý widget")
        if shown:  # taps come faster than the device answers, the next one starts from this
            self.sent[k] = ({**(self.sent[k][0] if k in self.sent else {}), **shown}, time.time() + LOCAL)
        try:
            await self.do[kind](i, cmd)
        except BaseException:
            self.sent.pop(k, None)
            raise

    # --- phones that show them --------------------------------------------------------------------
    @property
    def phones(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("widgets", {})

    def remember(self, phone: str, user: str, push: Any, specs: list[dict[str, Any]]) -> None:
        keys = sorted({k for x in specs for k in (["outdoor"] if x["type"] == "weather" else x["items"])})
        new = {"user": user, "push": push if isinstance(push, str) and PUSH_RE.fullmatch(push) else None, "items": keys}
        old = self.phones.get(phone)
        if not specs:
            self.seen.pop(phone, None)
            if self.phones.pop(phone, None):
                self.store.save()
            return
        if old != new:
            if new["push"]:  # one phone has one address
                for k in [k for k, x in self.phones.items() if k != phone and x["push"] == new["push"]]:
                    del self.phones[k]
            self.phones[phone] = new
            while len(self.phones) > 100:
                del self.phones[next(iter(self.phones))]
            self.store.save()
        q, sl = self.marks(keys)
        self.seen[phone] = {**self.seen.get(phone, {"woken": 0.0}), "quick": q, "slow": sl}

    def marks(self, keys: list[str]) -> tuple[Any, Any]:
        """What of these tiles is on a widget: what changes when somebody does something, and what moves by itself."""
        quick, slow = [], []
        for k in keys:
            v = self.item(k)
            if not v:
                quick.append(None)
                continue
            if v["kind"] == "scene":  # "done" disappears by itself, nobody is woken because of it
                v = {**v, "on": None, "state": ""}
            part = v.get("part") if v.get("part") is not None else v.get("battery")
            quick.append(
                [
                    v.get("on"),
                    v["mark"] if "mark" in v else v.get("state") if v["kind"] != "outdoor" else "",
                    v.get("target"),
                    v.get("locked"),
                    v.get("open"),
                    v["name"],
                    v["look"],
                ]
            )
            slow.append(
                [
                    round(v["t"] * 2) if v.get("t") is not None else None,
                    v.get("code"),
                    v["state"] if "mark" in v else None,
                    part,
                    v.get("range"),
                    [round(v["position"][q], 4) for q in ("lat", "lon")] if v.get("position") else None,
                ]
            )
        ui = self.s["ui"]
        return [*quick, ui.get("skin"), self.look()[1], ui.get("temp_unit")], slow

    async def tick(self) -> None:
        """Wakes the phones whose widgets show something old."""
        now, tokens = time.time(), {}
        for phone, x in list(self.phones.items()):
            role = self.role(x["user"])
            if role is None:  # the account is gone
                del self.phones[phone]
                self.store.save()
                continue
            if not x["push"]:
                continue
            self.load(x["user"], role == "admin")
            q, sl = self.marks(x["items"])
            had = self.seen.setdefault(phone, {"woken": 0.0, "quick": q, "slow": sl})
            wait = QUICK if had["quick"] != q else SLOW if had["slow"] != sl else None
            if wait is not None and now - had["woken"] >= wait:
                had.update(woken=now)
                tokens[x["push"]] = phone
        if not tokens:
            return
        gone = await self.wake(list(tokens)) or set()
        for t in gone:
            if t in tokens and tokens[t] in self.phones:
                self.phones[tokens[t]]["push"] = None
                self.store.save()

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(5)
            try:
                await self.tick()
            except Exception:
                log.exception("Widgety")
