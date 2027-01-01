"""Tiles described by plugins: the plugin says what its device knows and can do, how its tile looks and what its window shows, all
as data in the description ("tiles"). Nothing of it runs in the page, so it works in every look, on widgets and panels, in scenes,
automations and notifications, and a plugin cannot break the UI or read anything from it. The author's guide: plugins/README.md.

A kind is "x.<plugin>.<tile>"; here a definition after parse():
{kind, id, name, icon, paths, poll, values: {id: {name, type, …}}, actions: {id: {name, type, value, …}}, tile: {main, chip, small, tap},
color: [{when, is | above | below, color}], window: [{show, …}]}"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import i18n

KEY = re.compile(r"[a-z][a-z0-9_]{0,30}")
OPTION = re.compile(r"[A-Za-z0-9_.:+-]{1,40}")
PATH = re.compile(r"[MmLlHhVvCcSsQqTtAaZz0-9eE ,.+-]{1,800}")
ICONS = {k[2:] for k in json.loads((Path(__file__).parent / "widget_icons.json").read_text(encoding="utf-8")) if k.startswith("a:")}
TAKEN = {"mqtt", "server", "login", "pairing", "backup"}  # other functions of plugins
COLORS = {"yellow": "light", "blue": "move", "orange": "heat", "green": "good", "teal": "vac", "sky": "car", "amber": "warn", "red": "bad",
          "alarm": "alarm"}
TYPES = ("number", "bool", "choice", "text", "time")
SHOWS = {"big": "value", "chart": "value", "values": "of", "switch": "action", "slider": "action", "stepper": "action", "choice": "action",
         "buttons": "of", "text": "text"}
WANTS = {"switch": "switch", "slider": "number", "stepper": "number", "choice": "choice"}  # block -> type of its action
MAX = {"tiles": 10, "values": 40, "actions": 20, "options": 20, "window": 30, "color": 20}
LIMIT = 1e9
TIME = 1e11  # s since 1970; more are milliseconds, a common mistake
POLL = (10, 3600)
YES, NO = "zapnuto", "vypnuto"

kinds: dict[str, dict[str, Any]] = {}  # of the installed plugins, filled in by plugins.py
icons: dict[str, dict[str, Any]] = {}  # own icons, as the widgets paint them
_texts: dict[str, dict[str, dict[str, str]]] = {}  # kind -> {language: {text: its translation}}
_local: dict[tuple[str, str], dict[str, Any]] = {}


def installed(manifests: list[dict[str, Any]]) -> None:
    for x in (kinds, icons, _texts, _local):
        x.clear()
    for m in manifests:
        for t in m["tiles"]:
            kinds[t["kind"]], _texts[t["kind"]] = t, m["i18n"]
            if t["paths"]:
                icons[t["kind"]] = {"p": [[p, 0] for p in t["paths"]], "w": 1.8}


def local(kind: str) -> dict[str, Any]:
    """The description in the language of the one who asks."""
    lang = i18n.LANG.get()
    if (kind, lang) not in _local:
        own = _texts[kind].get(lang) or {}

        def every(x: Any, key: str = "") -> Any:
            if isinstance(x, dict):
                return {k: every(v, "name" if key == "options" else k) for k, v in x.items()}
            if isinstance(x, list):
                return [every(v) for v in x]
            return own.get(x) or i18n.tr(x) if isinstance(x, str) and key in ("name", "on", "off", "unit", "confirm", "text") else x
        _local[kind, lang] = every(kinds[kind])
    return _local[kind, lang]


class Bad(ValueError):
    """Where the description is wrong, for the author of the plugin."""


def _need(ok: Any, where: str) -> None:
    if not ok:
        raise Bad(where)


def _text(v: Any, where: str, limit: int = 60, empty: bool = False) -> str:
    _need(v is None and empty or isinstance(v, str) and len(v) <= limit and (empty or v.strip()), where)
    return (v or "").strip()


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= LIMIT


def absolute(path: str) -> str:
    """An SVG path in M L C Z and absolute numbers, which is what the widgets paint; ValueError when it is not a path."""
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", path)
    count = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
    out: list[str] = []
    x = y = sx = sy = px = py = 0.0
    last, cmd, i = "", "", 0

    def put(c: str, *v: float) -> None:
        out.append(c + " ".join(f"{n:.3f}".rstrip("0").rstrip(".") for n in v))
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd, i = tokens[i], i + 1
        elif not cmd or cmd in "Zz":
            raise ValueError(path)
        up, n = cmd.upper(), count[cmd.upper()]
        if not out and up != "M" or len(tokens) < i + n or any(t.isalpha() for t in tokens[i:i + n]):
            raise ValueError(path)
        a, i = [float(t) for t in tokens[i:i + n]], i + n
        if cmd.islower() and up != "Z":
            a = ([a[0] + y] if up == "V" else [*a[:5], a[5] + x, a[6] + y] if up == "A"
                 else [v + (y if k % 2 else x) for k, v in enumerate(a)])
        if up == "M":
            put("M", *a)
            sx, sy, cmd = a[0], a[1], "l" if cmd == "m" else "L"
        elif up == "Z":
            put("Z")
            a = [sx, sy]
        elif up in "LHV":
            a = [a[0], y] if up == "H" else [x, a[0]] if up == "V" else a
            put("L", *a)
        elif up in "CS":
            c1 = a[:2] if up == "C" else [2 * x - px, 2 * y - py] if last in ("C", "S") else [x, y]
            put("C", *c1, *a[-4:])
            px, py = a[-4], a[-3]
        elif up in "QT":
            q = a[:2] if up == "Q" else [2 * x - px, 2 * y - py] if last in ("Q", "T") else [x, y]
            ex, ey = a[-2:]
            put("C", x + 2 / 3 * (q[0] - x), y + 2 / 3 * (q[1] - y), ex + 2 / 3 * (q[0] - ex), ey + 2 / 3 * (q[1] - ey), ex, ey)
            px, py = q
        else:
            for c in _arc(x, y, *a):
                put("C", *c)
        last, x, y = up, a[-2], a[-1]
    if not out:
        raise ValueError(path)
    return "".join(out)


def _arc(x: float, y: float, rx: float, ry: float, turn: float, large: float, sweep: float, ex: float, ey: float) -> list[list[float]]:
    """An elliptical arc as curves (SVG 1.1, F.6)."""
    rx, ry = abs(rx), abs(ry)
    if not rx or not ry or (x, y) == (ex, ey):
        return [[x, y, ex, ey, ex, ey]]
    co, si = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    dx, dy = (x - ex) / 2, (y - ey) / 2
    u, v = co * dx + si * dy, co * dy - si * dx
    big = math.hypot(u / rx, v / ry)
    if big > 1:
        rx, ry = rx * big, ry * big
    k = math.sqrt(max(0.0, 1 / ((u / rx) ** 2 + (v / ry) ** 2) - 1)) * (-1 if bool(large) == bool(sweep) else 1)
    cu, cv = k * rx * v / ry, -k * ry * u / rx
    cx, cy = co * cu - si * cv + (x + ex) / 2, si * cu + co * cv + (y + ey) / 2
    t0 = math.atan2((v - cv) / ry, (u - cu) / rx)
    d = math.atan2((-v - cv) / ry, (-u - cu) / rx) - t0
    d += 2 * math.pi if sweep and d < 0 else -2 * math.pi if not sweep and d > 0 else 0
    n = max(1, math.ceil(abs(d) / (math.pi / 2) - 1e-9))
    h, out = 4 / 3 * math.tan(d / n / 4), []

    def at(px: float, py: float) -> list[float]:
        return [cx + co * rx * px - si * ry * py, cy + si * rx * px + co * ry * py]
    for j in range(n):
        a, b = t0 + d * j / n, t0 + d * (j + 1) / n
        out.append([*at(math.cos(a) - h * math.sin(a), math.sin(a) + h * math.cos(a)),
                    *at(math.cos(b) + h * math.sin(b), math.sin(b) - h * math.cos(b)), *at(math.cos(b), math.sin(b))])
    return out


def options(raw: Any, where: str) -> dict[str, str]:
    _need(isinstance(raw, dict) and 1 <= len(raw) <= MAX["options"], where)
    _need(all(OPTION.fullmatch(k) for k in raw), where)
    return {k: _text(v, where) for k, v in raw.items()}


def _values(raw: Any, at: str) -> dict[str, dict[str, Any]]:
    _need(isinstance(raw, dict) and 1 <= len(raw) <= MAX["values"], at)
    out = {}
    for k, v in raw.items():
        w = f"{at}.{k}"
        _need(KEY.fullmatch(str(k)) and isinstance(v, dict) and v.get("type") in TYPES, w)
        x: dict[str, Any] = {"name": _text(v.get("name"), w + ".name"), "type": v["type"]}
        if x["type"] == "number":
            lo, hi, digits = v.get("min", -LIMIT), v.get("max", LIMIT), v.get("digits", 0)
            _need(_num(lo) and _num(hi) and lo < hi and type(digits) is int and 0 <= digits <= 3, w)
            x |= {"unit": _text(v.get("unit"), w + ".unit", 12, True), "min": lo, "max": hi, "digits": digits,
                  "chart": v.get("chart") is True}
        elif x["type"] == "bool":
            x |= {"on": _text(v.get("on"), w + ".on", 30, True) or YES, "off": _text(v.get("off"), w + ".off", 30, True) or NO}
        elif x["type"] == "choice":
            x["options"] = options(v.get("options"), w + ".options")
        out[k] = x
    return out


def _actions(raw: Any, values: dict[str, dict[str, Any]], at: str) -> dict[str, dict[str, Any]]:
    _need(isinstance(raw, dict) and len(raw) <= MAX["actions"], at)
    out = {}
    for k, a in raw.items():
        w, kind = f"{at}.{k}", a.get("type") if isinstance(a, dict) else None
        _need(KEY.fullmatch(str(k)) and kind in ("switch", "number", "choice", "button"), w)
        x = {"name": _text(a.get("name"), w + ".name"), "type": kind, "value": a.get("value"),
             "confirm": _text(a.get("confirm"), w + ".confirm", 120, True),
             "auto": a.get("auto", True) is True and not a.get("confirm")}
        v = values.get(str(a.get("value")))
        _need(a.get("value") is None or v, w + ".value")
        if kind == "switch":
            _need(v and v["type"] == "bool", w + ".value")
        elif kind == "number":
            _need(v is None or v["type"] == "number", w + ".value")
            lo, hi, step = a.get("min"), a.get("max"), a.get("step", 1)
            _need(_num(lo) and _num(hi) and _num(step) and lo < hi and 0 < step <= hi - lo, w)
            x |= {"min": lo, "max": hi, "step": step, "unit": _text(a.get("unit", v["unit"] if v else ""), w + ".unit", 12, True),
                  "digits": v["digits"] if v else 0 if step == int(step) else 1}
        elif kind == "choice":
            _need(v is None or v["type"] == "choice", w + ".value")
            x["options"] = options(a["options"] if "options" in a else v and v["options"], w + ".options")
        out[k] = x
    return out


def _tile(raw: Any, values: dict[str, Any], actions: dict[str, Any], at: str) -> dict[str, Any]:
    """What is not said is chosen: the first number in the middle, the first state at the bottom."""
    _need(isinstance(raw, dict), at)
    first = lambda *types: next((k for k, v in values.items() if v["type"] in types), None)  # noqa: E731
    out = {"main": raw.get("main", first("number")), "small": raw.get("small"),
           "tap": raw.get("tap", next((k for k, a in actions.items() if a["type"] == "switch" and a["auto"]), None))}
    chip = first("bool", "choice", "text")
    out["chip"] = raw.get("chip", chip if chip != out["main"] else None)
    for k in ("main", "chip", "small"):
        _need(out[k] is None or out[k] in values, f"{at}.{k}")
    _need(out["main"] is None or values[out["main"]]["type"] in ("number", "time"), at + ".main")
    act = actions.get(str(out["tap"]))
    _need(out["tap"] is None or act and act["type"] in ("switch", "button") and act["auto"], at + ".tap")
    return out


def _color(raw: Any, values: dict[str, Any], at: str) -> list[dict[str, Any]]:
    _need(isinstance(raw, list) and len(raw) <= MAX["color"], at)
    out = []
    for r in raw:
        v = values.get(str(r.get("when"))) if isinstance(r, dict) else None
        _need(v and r.get("color") in COLORS, at)
        x = {"when": r["when"], "color": COLORS[r["color"]]}
        if v["type"] == "number":
            _need((_num(r.get("above")) or _num(r.get("below"))) and all(r.get(k) is None or _num(r[k]) for k in ("above", "below")), at)
            x |= {k: r[k] for k in ("above", "below") if r.get(k) is not None}
        else:
            _need(isinstance(r.get("is"), bool) if v["type"] == "bool" else r.get("is") in v.get("options", {}), at)
            x["is"] = r["is"]
        out.append(x)
    return out


def _window(raw: Any, values: dict[str, Any], actions: dict[str, Any], main: str | None, at: str) -> list[dict[str, Any]]:
    if raw is None:  # everything, in a sensible order
        rest = [k for k in values if k != main and not any(a["value"] == k for a in actions.values())]
        raw = [*([{"show": "big", "value": main}] if main else []),
               *({"show": "chart", "value": k} for k, v in values.items() if v.get("chart")),
               *({"show": {"switch": "switch", "number": "stepper", "choice": "choice"}[a["type"]], "action": k} for k, a in actions.items()
                 if a["type"] != "button"), *([{"show": "values", "of": rest}] if rest else []),
               *([{"show": "buttons", "of": b}] if (b := [k for k, a in actions.items() if a["type"] == "button"]) else [])]
    _need(isinstance(raw, list) and len(raw) <= MAX["window"], at)
    out = []
    for i, b in enumerate(raw):
        w, show = f"{at}[{i}]", b.get("show") if isinstance(b, dict) else None
        _need(show in SHOWS, w)
        part = b.get(SHOWS[show])
        if show == "text":
            part = _text(part, w, 300)
        elif show in ("values", "buttons"):
            _need(isinstance(part, list) and 1 <= len(part) <= 12, w)
            _need(all(k in values if show == "values" else k in actions and actions[k]["type"] == "button" for k in part), w)
        elif show in WANTS:
            _need(part in actions and actions[part]["type"] == WANTS[show], w)
        else:
            _need(part in values and (show == "big" or values[part].get("chart")), w)
        out.append({"show": show, SHOWS[show]: part})
    return out


def parse(pid: str, raw: Any, others: set[str] | None = None) -> list[dict[str, Any]]:
    """others: names of the common kinds"""
    try:
        return _parse(pid, raw, TAKEN | (others or set()))
    except TypeError:  # a list or an object where a name belongs
        raise Bad("tiles") from None


def _parse(pid: str, raw: Any, taken: set[str]) -> list[dict[str, Any]]:
    _need(isinstance(raw, list) and len(raw) <= MAX["tiles"], "tiles")
    out: list[dict[str, Any]] = []
    for i, t in enumerate(raw):
        w = f"tiles[{i}]"
        _need(isinstance(t, dict) and KEY.fullmatch(str(t.get("id"))) and t["id"] not in taken, w + ".id")
        _need(all(t["id"] != x["id"] for x in out), w + ".id")
        icon, poll = t.get("icon", "shapes"), t.get("poll", 30)
        paths = icon if isinstance(icon, list) else []
        drawn = len(paths) <= 12 and all(isinstance(p, str) and PATH.fullmatch(p) for p in paths)
        _need(drawn if paths else str(icon) in ICONS, w + ".icon")
        try:
            paths = [absolute(p) for p in paths]
        except ValueError:
            raise Bad(w + ".icon") from None
        _need(isinstance(poll, int) and not isinstance(poll, bool) and POLL[0] <= poll <= POLL[1], w + ".poll")
        values = _values(t.get("values"), w + ".values")
        actions = _actions(t.get("actions", {}), values, w + ".actions")
        tile = _tile(t.get("tile", {}), values, actions, w + ".tile")
        lit = actions[tile["tap"]]["value"] if tile["tap"] and actions[tile["tap"]]["type"] == "switch" else None
        color = t.get("color", [{"when": lit, "is": True, "color": "yellow"}] if lit else [])
        out.append({"kind": f"x.{pid}.{t['id']}", "id": t["id"], "name": _text(t.get("name"), w + ".name", 40),
                    "icon": "" if paths else icon,
                    "paths": paths, "poll": poll, "values": values, "actions": actions, "tile": tile,
                    "color": _color(color, values, w + ".color"),
                    "window": _window(t.get("window"), values, actions, tile["main"], w + ".window")})
    return out


# --- values of a device ---------------------------------------------------------------------------
def clean(kind: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Only what is described and has the described type; None = not known any more."""
    out: dict[str, Any] = {}
    for k, d in kinds[kind]["values"].items():
        if k not in raw:
            continue
        v, t = raw[k], d["type"]
        if t == "bool":
            good = isinstance(v, bool)
        elif t == "number":
            good = _num(v) and d["min"] <= v <= d["max"]
        elif t == "time":
            good = type(v) in (int, float) and 0 < v < TIME
        else:
            good = isinstance(v, str) and (t == "text" or v in d["options"])
        if v is None or good:
            out[k] = v[:80] if isinstance(v, str) else v
    return out


def command(kind: str, can: list[str], action: Any, value: Any) -> Any:
    a = kinds[kind]["actions"].get(action) if isinstance(action, str) and action in can else None
    if not a:
        raise ValueError("Neplatný příkaz")
    if a["type"] == "button":
        return None
    known = isinstance(value, str) and value in a.get("options", ())
    if a["type"] == "switch" and not isinstance(value, bool) or a["type"] == "choice" and not known:
        raise ValueError("Neplatný příkaz")
    if a["type"] == "number" and not (_num(value) and a["min"] <= value <= a["max"]):
        raise ValueError("Hodnota je mimo rozsah")
    return value


def say(d: dict[str, Any], v: Any, now: datetime | None = None) -> tuple[str, str]:
    """(the value in words, its unit); d = its description"""
    if v is None:
        return "–", d.get("unit", "")
    if d["type"] == "number":
        return f"{v:.{d['digits']}f}", d["unit"]
    if d["type"] == "bool":
        return d["on" if v else "off"], ""
    if d["type"] == "choice":
        return d["options"][v], ""
    if d["type"] == "time":
        return datetime.fromtimestamp(v, now.tzinfo if now else None).strftime("%H:%M"), ""
    return v, ""


def face(kind: str, values: dict[str, Any]) -> dict[str, Any]:
    """The tile in words: {main: (value, unit) or None, chip, small, color}"""
    d = local(kind)
    v, t = d["values"], d["tile"]
    said = {k: say(v[t[k]], values.get(t[k])) if t[k] else None for k in ("main", "chip", "small")}
    return {"main": said["main"], "color": color(kind, values), **{k: " ".join(x for x in said[k] or () if x) for k in ("chip", "small")}}


def tap(kind: str, can: list[str], values: dict[str, Any]) -> tuple[str, Any] | None:
    """What a tap on the button of the tile does now."""
    k = kinds[kind]["tile"]["tap"]
    if k not in can:
        return None
    a = kinds[kind]["actions"][k]
    return (k, not values.get(a["value"])) if a["type"] == "switch" else (k, None)


def color(kind: str, values: dict[str, Any]) -> str | None:
    for r in kinds[kind]["color"]:
        v = values.get(r["when"])
        if v is not None and (v == r["is"] if "is" in r else v > r.get("above", -LIMIT * 2) and v < r.get("below", LIMIT * 2)):
            return r["color"]
    return None


def watched(t: dict[str, Any]) -> dict[str, tuple[str, Any]]:
    """For notifications and automations: a key -> its name and its unit or its two words."""
    out: dict[str, tuple[str, Any]] = {}
    kind = t["kind"]
    for k, d in t["values"].items():
        if d["type"] == "number":
            out[f"{kind}.{k}"] = (d["name"], d["unit"])
        elif d["type"] == "bool":
            out[f"{kind}.{k}"] = (d["name"], (d["on"], d["off"]))
        elif d["type"] == "choice":
            out |= {f"{kind}.{k}={o}": (f"{d['name']}: {n}", ("ano", "ne")) for o, n in d["options"].items()}
    return out


def facts(kind: str, values: dict[str, Any], live: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, d in kinds[kind]["values"].items():
        v = values.get(k) if live else None
        if d["type"] in ("number", "bool"):
            out[f"{kind}.{k}"] = v
        elif d["type"] == "choice":
            out |= {f"{kind}.{k}={o}": None if v is None else v == o for o in d["options"]}
    return out


def charted(kind: str, values: dict[str, Any]) -> dict[str, float]:
    return {k: float(values[k]) for k, d in kinds[kind]["values"].items() if d.get("chart") and values.get(k) is not None}
