"""The web UI and the messages of the backend in other languages.

The program is written in Czech; i18n/<language>.json next to this file has the translations:
  {"name": "English", "locale": "en-GB", "ui": {Czech: translation}, "backend": {Czech: translation}}

- Pages (index.html, invite.html) are put together in the language when they are served: i18n/pages.json, made by i18n/extract.mjs in
  the repository, says where the texts are. {0}, {1} … are the values in a text, a translation can have them in another order.
- What the API sends goes through tr(): the same text, or a pattern with values, is looked up in the table. Only values under the
  keys that hold messages (see said()) are touched, never names typed by people.
- A plugin has its translations in its description: "i18n": {"en": {Czech: translation}}."""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi.responses import JSONResponse

HERE = Path(__file__).parent / "i18n"
STATIC = Path(__file__).parent / "static"
SOURCE = "cs"
COOKIE = "hc_lang"
RTL = {"ar"}
LANG: ContextVar[str] = ContextVar("lang", default=SOURCE)  # of the request being answered
TABLES: dict[str, dict[str, Any]] = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                                     for p in sorted(HERE.glob("*.json")) if p.stem != "pages"}
# in this order in the menu
ORDER = ["cs", "sk", "en", "uk", "de", "fr", "es", "pt", "it", "pl", "ru", "tr", "ar", "hi", "bn", "zh", "ja", "ko", "vi", "id"]
NAMES = {SOURCE: "Čeština"} | {k: t["name"] for k, t in TABLES.items()}
HOLE = re.compile(r"\{(\d+)\}")

MESSAGE_KEYS = {"error", "message", "label", "hint", "setup", "busy", "serial", "result", "description", "unit", "states", "missing",
                "login", "next", "reason", "open"}  # "open": what is open on a car
# their items have a "name" from the program, everywhere else a name is typed by people
NAMED = {"groups", "props", "suctions", "mops", "plugins", "manifest"}


def languages() -> list[list[str]]:
    return [[k, NAMES[k]] for k in ORDER if k in NAMES]


def known(lang: Any) -> str | None:
    return lang if isinstance(lang, str) and lang in NAMES else None


def accepted(header: str | None) -> str:
    """The best of Accept-Language; English when there is none we have."""
    found = []
    for part in (header or "").split(","):
        code, _, q = part.strip().partition(";q=")
        try:
            found.append((float(q or 1), code.split("-")[0].lower()))
        except ValueError:
            continue
    return next((c for _, c in sorted(found, key=lambda x: -x[0]) if c in NAMES), "en" if "en" in NAMES else SOURCE)


# --- pages -----------------------------------------------------------------------------------
def _escape(text: str, kind: str) -> str:
    if kind == "html":
        return text
    text = text.replace("\\", "\\\\").replace(kind, "\\" + kind)
    return text.replace("${", "\\${") if kind == "`" else text.replace("\n", "\\n")


def _build(src: str, texts: list[list[Any]], table: dict[str, str]) -> str:
    """texts: [start, end, kind, Czech, [[start, end] of each value]], sorted; a value can have texts inside."""
    def render(start: int, end: int, i: int) -> tuple[str, int]:
        out, at = [], start
        while i < len(texts) and texts[i][0] < end:
            s, e, kind, key, *holes = texts[i]
            out.append(src[at:s])
            values = []
            i += 1
            for a, b in holes[0] if holes else []:
                v, i = render(a, b, i)
                values.append(v)
            text = table.get(key)
            if text is None:  # as it is in the source, only with the texts inside
                parts, p = [], s
                for (a, b), v in zip(holes[0] if holes else [], values, strict=True):
                    parts += [src[p:a], v]
                    p = b
                out.append("".join(parts) + src[p:e])
            else:
                pieces = HOLE.split(text)
                out.append("".join(values[int(x)] if n % 2 else _escape(x, kind) for n, x in enumerate(pieces)))
            at = e
        out.append(src[at:end])
        return "".join(out), i
    return render(0, len(src), 0)[0]


@lru_cache(maxsize=64)
def page(file: str, lang: str) -> tuple[bytes, str]:
    """(content, etag)"""
    src = (STATIC / file).read_text(encoding="utf-8")
    if lang in TABLES:
        t = TABLES[lang]
        src = _build(src, json.loads((HERE / "pages.json").read_text(encoding="utf-8"))[file]["texts"], t["ui"])
        direction = ' dir="rtl"' if lang in RTL else ""
        src = src.replace('<html lang="cs">', f'<html lang="{lang}"{direction}>', 1).replace('LOCALE="cs-CZ"', f'LOCALE="{t["locale"]}"', 1)
    # a new address with every change, or a cache on the way (a browser, a CDN) would keep the old looks with the new page
    looks = hashlib.md5((STATIC / "skins.css").read_bytes()).hexdigest()[:12]
    src = src.replace('"skins.css"', f'"skins.css?v={looks}"')
    raw = src.encode()
    return raw, '"' + hashlib.md5(raw).hexdigest() + '"'


# --- messages --------------------------------------------------------------------------------
plugins: Callable[[], list[dict[str, Any]]] = list  # descriptions of the plugins there are, set by main.py


def _patterns(table: dict[str, str]) -> list[tuple[re.Pattern[str], list[int], str]]:
    """Texts with values as regular expressions, the most specific first."""
    out = []
    for k in sorted((k for k in table if HOLE.search(k)), key=lambda k: -len(HOLE.sub("", k))):
        parts = HOLE.split(k)
        rx = "".join("(.*?)" if n % 2 else re.escape(x) for n, x in enumerate(parts))
        out.append((re.compile(rx, re.S), [int(x) for x in parts[1::2]], table[k]))
    return out


@lru_cache(maxsize=32)
def _core(lang: str) -> tuple[dict[str, str], list[Any]]:
    t = TABLES[lang]["backend"]
    return t, _patterns(t)


_cache: dict[tuple[str, str], tuple[dict[str, str], list[Any]]] = {}


def _tables(lang: str) -> list[tuple[dict[str, str], list[Any]]]:
    out = [_core(lang)] if lang in TABLES else []
    for m in plugins():
        t = (m.get("i18n") or {}).get(lang)
        if t:
            key = (lang, m["id"] + m["version"])
            if key not in _cache:
                _cache[key] = (t, _patterns(t))
            out.append(_cache[key])
    return out


def _foreign() -> bool:
    """A plugin written in another language, with a translation to Czech"""
    return any(SOURCE in (m.get("i18n") or {}) for m in plugins())


def tr(text: str, lang: str | None = None) -> str:
    lang = lang or LANG.get()
    if not text or lang not in TABLES and not (lang == SOURCE and _foreign()):
        return text
    tables = _tables(lang)
    bare = text.strip()
    for t, _ in tables:
        if bare in t:
            return text.replace(bare, t[bare], 1)
    # the most specific of all: "Zásuvka vrátila HTTP {0}" of a plugin before "Zásuvka {0}"
    found = [x for _, patterns in tables for x in patterns if x[0].fullmatch(bare)]
    if found:
        rx, order, to = max(found, key=lambda x: len(x[0].pattern))
        values = dict(zip(order, rx.fullmatch(bare).groups(), strict=True))
        return HOLE.sub(lambda h: tr(values[int(h[1])], lang), to)
    head, sep, tail = bare.partition(": ")  # "Klimatizace: zapnutá"
    if sep and any(head in t for t, _ in tables):
        return f"{tr(head, lang)}: {tr(tail, lang)}"
    return text


def said(x: Any, inside: str = "") -> Any:
    """An answer of the API with its messages in the language of the request."""
    if isinstance(x, dict):
        # "text" is a message too, except in notifications: there it is written by the user or already translated
        own = "subject" in x or "title" in x
        named = inside in NAMED or "file" in x  # an item of the catalogue of plugins
        return {k: tr(v) if isinstance(v, str) and (k in MESSAGE_KEYS or k == "text" and not own or k == "name" and named)
                else [tr(y) if isinstance(y, str) else said(y, k) for y in v] if isinstance(v, list) and k in MESSAGE_KEYS
                else {o: tr(n) if isinstance(n, str) else said(n) for o, n in v.items()} if k == "options" and isinstance(v, dict)
                else said(v, inside if k not in NAMED and isinstance(v, dict) and inside in NAMED else k) for k, v in x.items()}
    return [said(y, inside) for y in x] if isinstance(x, list) else x


class Answer(JSONResponse):
    def render(self, content: Any) -> bytes:
        return super().render(content if LANG.get() == SOURCE and not _foreign() else said(content))
