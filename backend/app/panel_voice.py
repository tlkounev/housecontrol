"""Commands by voice on external displays.

The display turns speech into text itself (Web Speech API of its browser) and sends only the text. What it means says the same
static/voice.js the app uses, here in QuickJS, against the tiles of that display. Gates are only closed, locks only locked, and a sauna
and an oven only turned off: anybody can shout through a window."""
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import quickjs

from . import custom, things

LANGS = ("cs", "en")  # those voice.js understands
SOURCE = (Path(__file__).parent / "static" / "voice.js").read_text(encoding="utf-8")
GO = "\nfunction go(a) { const [t, l, h] = JSON.parse(a); return JSON.stringify(hcParse(t, l, h)); }"
LISTS = {"room": "rooms", "light": "light_tiles", "tv": "tvs", "vacuum": "vacuums", "gate": "doors", "lock": "doors", "scene": "scenes",
         "thing": "things"}
ONLY = {"gate": ("close",), "lock": ("lock",), "sauna": ("off",), "oven": ("off",)}
WORDS = {"on": "Zapnout", "off": "Vypnout", "up": "Více", "down": "Méně", "open": "Otevřít", "close": "Zavřít", "stop": "Stop",
         "lock": "Zamknout", "run": "Spustit", "start": "Spustit", "pause": "Pauza", "dock": "Do doku", "play": "Přehrát",
         "next": "Další skladba", "previous": "Předchozí"}
SPEED = ("fan", "hood", "purifier", "recuperation", "humidifier")


def find(state: dict[str, Any], k: str) -> dict[str, Any] | None:
    kind, _, i = k.partition(":")
    return next((x for x in state.get(LISTS.get(kind, ""), []) if x["id"] == i), None)


def what(k: str, x: dict[str, Any]) -> str:
    """The kind voice.js knows"""
    kind = k.partition(":")[0]
    return kind if kind != "thing" else "cover" if things.TILES[x["kind"]] == "cover" else x["kind"]


def items(state: dict[str, Any], tiles: list[str], doors: bool) -> list[dict[str, Any]]:
    out = []
    for k in tiles:
        kind, x = k.partition(":")[0], find(state, k)
        if not x or kind in ("gate", "lock") and not doors or kind == "room" and not (x.get("ac") or x.get("heater")):
            continue
        if kind == "thing" and (not x.get("device") or x["kind"] in custom.kinds or x["kind"] in things.CAMERAS):
            continue
        one = {"k": k, "kind": what(k, x), "name": x["name"], "area": ""}
        if one["kind"] == "speaker":
            sets = (("station", "id", state.get("stations") or []), ("favorite", "value", x.get("favorites") or []))
            one["lists"] = [{"act": a, "v": s[key], "name": s["name"]} for a, key, known in sets if a in x["can"] for s in known]
        elif one["kind"] == "cover":
            one["sub"] = x["kind"]
        out.append(one)
    return out


def parse(texts: Any, lang: str, house: list[dict[str, Any]]) -> dict[str, Any]:
    """{do: [{k, act, v}]} | {ask: […]} | {no: "what" | "locked"}, text"""
    texts = [t[:200] for t in texts[:5] if isinstance(t, str)] if isinstance(texts, list) else []
    js = quickjs.Context()
    js.set_memory_limit(32_000_000)
    js.set_time_limit(2)
    js.eval(SOURCE + GO)
    return json.loads(js.eval(f"go({json.dumps(json.dumps([texts, lang, house]))})"))


def _clip(v: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, v))


async def run(cmd: Any, state: dict[str, Any], house: list[dict[str, Any]], do: dict[str, Callable[..., Awaitable[Any]]]) -> None:
    """One command; the same as vcRun() of the page. `do`: what changes the things, by the kind of a tile"""
    k, act, v = (cmd.get(x) for x in ("k", "act", "v")) if isinstance(cmd, dict) else (None, None, None)
    x, one = find(state, k) if isinstance(k, str) else None, next((i for i in house if i["k"] == k), None)
    if not x or not one:
        raise LookupError("Zařízení už tu není")
    kind, i = k.split(":", 1)[0], x["id"]
    if act not in ONLY.get(one["kind"], (act,)) or v is not None and type(v) not in (int, float, str):
        raise ValueError("Tohle hlasem nejde")
    if act == "set" and type(v) not in (int, float):
        raise ValueError("Neplatný příkaz")
    if kind == "room":
        heater = x.get("heater") and (x.get("heater_first") or not x.get("ac"))
        both = {**({"power": False} if x.get("ac") else {}), **({"heater": False} if x.get("heater") else {})}
        step = {"target": _clip((x.get("target") or 21) + (1 if act == "up" else -1), 16, 30)}
        await do["room"](i, {"target": v} if act == "set" else both if act == "off" else
                         ({"heater": True} if heater else {"power": True}) if act == "on" else step)
    elif kind == "light":
        now = (x.get("brightness") or 50) + (20 if act == "up" else -20)
        await do["light"](i, {"on": act == "on"} if act in ("on", "off") else {"brightness": v if act == "set" else _clip(now, 5, 100)})
    elif kind == "tv":
        if bool(x.get("on")) is not (act == "on"):
            await do["tv"](i, {"key": "power"})
    elif kind == "scene":
        if failed := await do["scene"](i, None):
            raise ValueError(", ".join(f"{f['name']}: {f['error']}" for f in failed))
    elif kind in ("gate", "lock", "vacuum"):
        await do[kind](i, act)
    else:
        if one["kind"] == "cover" and act == "set":
            act, v = "position", v if x["kind"] == "awning" else 100 - v
        elif one["kind"] == "speaker" and act in ("set", "up", "down"):
            now = x.get("volume") if x.get("volume") is not None else 30
            act, v = "volume", v if act == "set" else _clip(now + (10 if act == "up" else -10), 0, 100)
        elif one["kind"] == "speaker" and act == "off" and "off" not in x["can"]:
            act = "pause"
        elif act == "set":
            act = "speed" if x["kind"] in SPEED else "target"
        await do["thing"](i, act, v)
