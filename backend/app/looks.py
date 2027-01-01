"""Looks of the web UI made by an administrator, for everybody to choose from.

A look starts from one of the built-in ones (static/skins.css) and changes its colours, background, corners and letters. It is stored
as numbers and colours; the page makes its CSS from them (lookCss in static/index.html) and widgets.py paints with the same colours.

{id, name, base, scheme: auto | light | dark, radius, font, title, opacity: None = as the base has it, photo: a file in looks/, dim, blur,
light and dark: {bg, bg2: None = no gradient, card, fg, acc}, css: own rules, only for the page with tiles}"""
from __future__ import annotations

import re
import secrets
import time
from pathlib import Path
from typing import Any

BASES = ("", "glass", "oneui", "mat", "aura")
FONTS = ("", "system", "roboto", "outfit")
RANGES = {"radius": (0, 60), "title": (18, 80), "opacity": (5, 100), "dim": (0, 95), "blur": (0, 40)}
ALWAYS = ("dim", "blur")  # these have a number even when nothing is chosen
COLORS = ("bg", "bg2", "card", "fg", "acc")
COLOR = re.compile(r"#[0-9a-f]{6}")
ID = re.compile(r"my_[0-9a-f]{8}")
PHOTO = re.compile(r"[0-9a-f]{24}\.(jpg|png)")
KINDS = {b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"\x89PNG\r\n\x1a\n": ("png", "image/png")}
MAX_LOOKS, MAX_PHOTO, MAX_CSS = 30, 8 << 20, 20000
UNSAVED = 3600  # s, a photo that was uploaded and the look with it not saved
# a picture or a font from elsewhere would tell somebody who looks at the page; "<" could end the style of the page
FORBIDDEN = re.compile(r"<|\\|@import|url\s*\(|image-set|expression\s*\(", re.I)


class LookError(ValueError):
    pass


def clean(raw: dict[str, Any], folder: Path) -> dict[str, Any]:
    name = str(raw.get("name") or "").strip()
    if not 1 <= len(name) <= 30:
        raise LookError("Název musí mít 1–30 znaků")
    out: dict[str, Any] = {"name": name, "base": raw.get("base", ""), "scheme": raw.get("scheme", "auto"), "font": raw.get("font", "")}
    if out["base"] not in BASES or out["scheme"] not in ("auto", "light", "dark") or out["font"] not in FONTS:
        raise LookError("Neplatný vzhled")
    for k, (lo, hi) in RANGES.items():
        v = raw.get(k)
        if v is None and k in ALWAYS:
            v = 0
        if v is not None and (type(v) not in (int, float) or not lo <= v <= hi):
            raise LookError("Neplatný vzhled")
        out[k] = None if v is None else round(v)
    for mode in ("light", "dark"):
        m = raw.get(mode)
        if not isinstance(m, dict):
            raise LookError("Neplatný vzhled")
        out[mode] = {}
        for k in COLORS:
            c = m.get(k)
            if c is None and k == "bg2":
                out[mode][k] = None
                continue
            if not isinstance(c, str) or not COLOR.fullmatch(c.lower()):
                raise LookError("Neplatná barva")
            out[mode][k] = c.lower()
    photo, css = raw.get("photo"), raw.get("css") or ""
    if photo is not None and not (isinstance(photo, str) and PHOTO.fullmatch(photo) and (folder / photo).is_file()):
        raise LookError("Obrázek už není uložený, nahraj ho znovu")
    if not isinstance(css, str) or len(css) > MAX_CSS:
        raise LookError("Vlastní CSS je příliš dlouhé")
    if FORBIDDEN.search(css) or css.count("{") != css.count("}"):
        raise LookError("Vlastní CSS nesmí načítat nic odjinud a musí mít uzavřené závorky")
    return out | {"photo": photo, "css": css.strip()}


def save_photo(data: bytes, folder: Path) -> str:
    kind = next((k for head, (k, _) in KINDS.items() if data.startswith(head)), None)
    if not kind:
        raise LookError("Obrázek musí být PNG nebo JPG")
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(12)}.{kind}"
    (folder / name).write_bytes(data)
    return name


def tidy(looks: list[dict[str, Any]], folder: Path) -> None:
    """Photos that belong to no look go away."""
    used = {x["photo"] for x in looks}
    for f in folder.glob("*") if folder.is_dir() else ():
        if PHOTO.fullmatch(f.name) and f.name not in used and time.time() - f.stat().st_mtime > UNSAVED:
            f.unlink(missing_ok=True)


def find(looks: list[dict[str, Any]], i: str | None) -> dict[str, Any] | None:
    return next((x for x in looks if x["id"] == i), None)
