"""How a button was pressed: a key of a remote and a gesture, as plugins report it."""
from __future__ import annotations

from typing import Any

GESTURES = ("click", "double", "triple", "hold")
# names of older plugins and of remotes.py: a small remote with one button says how it was pressed
OLD = {"one": ("main", "click"), "two": ("main", "double"), "three": ("main", "triple"), "long": ("main", "hold"),
       "up_hold": ("up", "hold"), "down_hold": ("down", "hold"), "release": ("", "release")}
FOR_LIGHTS = ("power", "on", "off", "up", "down", "white", "one", "up_hold", "down_hold")
NEW = {v: k for k, v in OLD.items()}


def parse(button: str) -> tuple[str, str]:
    return OLD.get(button, (button, "click"))


def old_name(key: str, gesture: str) -> str | None:
    """What remotes.py knows."""
    if gesture == "release":
        return "release"
    key = {"turn_left": "down", "turn_right": "up"}.get(key, key)
    return NEW.get((key, gesture)) or (key if gesture == "click" else None)


def keys(d: dict[str, Any]) -> list[dict[str, Any]]:
    """[{id, native: [gestures the remote tells itself]}]"""
    info = d.get("info") or {}
    if info.get("keys"):
        return info["keys"]
    names = info.get("buttons")
    if not isinstance(names, list):
        names = ["on", "off", "up", "down"]
    out: dict[str, list[str]] = {}
    for n in names:
        k, g = parse(n)
        out.setdefault(k, []).append(g)
    return [{"id": k, "native": g + (["hold", "release"] if k in ("up", "down") and "hold" not in g else [])} for k, g in out.items() if k]


def clean_keys(raw: Any) -> list[dict[str, Any]]:
    """From a plugin: [{id, native}]"""
    out: dict[str, dict[str, Any]] = {}
    for x in raw[:40] if isinstance(raw, list) else []:
        i, g = (x.get("id"), x.get("gestures")) if isinstance(x, dict) else (None, None)
        if isinstance(i, str) and 0 < len(i) <= 40 and i.isprintable() and isinstance(g, list):
            native = [k for k in (*GESTURES, "release") if k in g]
            if native and native != ["release"]:
                out.setdefault(i, {"id": i, "native": native})
    return list(out.values())
