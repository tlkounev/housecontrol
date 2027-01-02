"""Displays on a wall: an e-reader, an old tablet, whatever has a browser.

A panel is a device, not an area of somebody's main page: it has a name and a list of tiles that exist anyway. Its page /panel is put
together here and needs next to nothing of the browser (the one of a Kindle Paperwhite knows neither flexbox nor ES6, maybe not SVG).

Pairing: the display shows a code, an administrator types it in Settings. The secret of the panel is in a cookie from the beginning,
the code only says which one it is. The cookie is sent to /panel only, so the rest of the API does not know a panel at all, and here it
can do what is on its tiles; gates and locks only when it was allowed to."""

from __future__ import annotations

import hashlib
import html
import re
import secrets
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .i18n import LANG, tr
from .store import Store, new_id
from .widgets import ICONS, LISTS, Widgets, wx_name

FILES = Path(__file__).parent / "static" / "panel"
BUILD = hashlib.md5(b"".join((FILES / f).read_bytes() for f in ("panel.css", "panel.js")), usedforsecurity=False).hexdigest()[:10]
COOKIE = "hc_panel"
COOKIE_AGE = 400 * 86400  # browsers keep no cookie longer; every opening of the page prolongs it
CODE_TTL = 600
MAX_CODES, MAX_CODES_PER_ADDRESS = 200, 5
MAX_PANELS, MAX_TILES = 20, 40
MODE_WORD = {"heat": "Topí", "cool": "Chladí", "dry": "Odvlhčuje", "fan_only": "Větrá", "auto": "Auto režim"}


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def esc(x: Any) -> str:
    return html.escape(str(x), quote=True)


class Panels:
    def __init__(self, store: Store, widgets: Widgets, now: Callable[[], datetime]) -> None:
        self.store, self.widgets, self.now = store, widgets, now
        self.codes: dict[str, dict[str, Any]] = {}  # code -> key of the waiting display, until, address
        self.seen: dict[str, float] = {}

    @property
    def all(self) -> dict[str, dict[str, Any]]:
        return self.store.data.get("panels", {})

    # --- pairing ------------------------------------------------------------------------------
    def find(self, token: str | None) -> tuple[str, dict[str, Any]] | None:
        if not token:
            return None
        key = digest(token)
        return next(((i, p) for i, p in self.all.items() if secrets.compare_digest(p["key"], key)), None)

    def code(self, token: str | None, address: str) -> tuple[str, str]:
        """The code a display shows, and its secret."""
        now = time.time()
        self.codes = {c: x for c, x in self.codes.items() if x["until"] > now}
        if token:
            for c, x in self.codes.items():
                if x["key"] == digest(token):
                    return c, token
        mine = [c for c, x in self.codes.items() if x["address"] == address]
        for c in [*mine[: max(0, len(mine) - MAX_CODES_PER_ADDRESS + 1)], *list(self.codes)[: max(0, len(self.codes) - MAX_CODES + 1)]]:
            self.codes.pop(c, None)
        code = next(c for c in iter(lambda: f"{secrets.randbelow(10**6):06d}", None) if c not in self.codes)
        token = secrets.token_urlsafe(32)
        self.codes[code] = {"key": digest(token), "until": now + CODE_TTL, "address": address}
        return code, token

    def waits(self, token: str | None) -> bool:
        return bool(token) and any(x["key"] == digest(token or "") and x["until"] > time.time() for x in self.codes.values())

    # --- settings -----------------------------------------------------------------------------
    def check(self, body: Any, pid: str | None = None) -> dict[str, Any]:
        body = body if isinstance(body, dict) else {}
        name, tiles, doors = str(body.get("name") or "").strip(), body.get("tiles"), body.get("doors", False)
        voice = body.get("voice", bool(pid and self.all.get(pid, {}).get("voice")))
        if not 1 <= len(name) <= 30:
            raise ValueError("Název musí mít 1–30 znaků")
        if any(p["name"].lower() == name.lower() for i, p in self.all.items() if i != pid):
            raise ValueError("Zobrazovač s tímto názvem už existuje")
        if not isinstance(tiles, list) or len(tiles) > MAX_TILES or not all(isinstance(k, str) and len(k) < 100 for k in tiles):
            raise ValueError("Neplatné dlaždice")
        if not isinstance(doors, bool) or not isinstance(voice, bool):
            raise ValueError("Neplatné nastavení")
        tiles = [k for k in dict.fromkeys(tiles) if k in ("outdoor", "alarm") or k.partition(":")[0] in LISTS]
        return {"name": name, "tiles": tiles, "doors": doors, "voice": voice}

    def add(self, body: Any) -> str:
        new = self.check(body)
        code = re.sub(r"\s", "", str(body.get("code") or ""))
        got = self.codes.get(code)
        if not got or got["until"] < time.time():
            raise LookupError("Kód neplatí. Opiš ten, který displej ukazuje teď.")
        if len(self.all) >= MAX_PANELS:
            raise ValueError("Zobrazovačů může být nejvýš 20")
        del self.codes[code]
        pid = new_id()
        self.store.data.setdefault("panels", {})[pid] = {**new, "key": got["key"], "lang": LANG.get()}
        self.store.save()
        return pid

    def edit(self, pid: str, body: Any) -> None:
        if pid not in self.all:
            raise LookupError("Zobrazovač už tu není")
        self.all[pid].update(self.check(body, pid))
        self.store.save()

    def remove(self, pid: str) -> None:
        if self.all.pop(pid, None) is None:
            raise LookupError("Zobrazovač už tu není")
        self.seen.pop(pid, None)
        self.store.save()

    def public(self) -> list[dict[str, Any]]:
        return [{"id": i, **{k: p[k] for k in ("name", "tiles", "doors")}, "voice": bool(p.get("voice")),
                 "seen": self.seen.get(i)} for i, p in self.all.items()]

    def confirms(self, p: dict[str, Any], what: Any) -> bool:
        """An opening that needs a PIN or something like it."""
        k = what.get("k") if isinstance(what, dict) else None
        if not isinstance(k, str) or k not in p["tiles"] or k.partition(":")[0] not in ("gate", "lock") or not p["doors"] \
                or what.get("a") == "shut":
            return False
        self.widgets.load(p["name"], True)
        return bool((self.widgets.item(k) or {}).get("verify"))

    # --- what a panel does -----------------------------------------------------------------------
    async def act(self, p: dict[str, Any], what: Any) -> None:
        k = what.get("k") if isinstance(what, dict) else None
        if k not in p["tiles"]:
            raise LookupError("Zařízení už tu není")
        if k.partition(":")[0] in ("gate", "lock") and not p["doors"]:
            raise PermissionError("Ovládání ti musí povolit administrátor")
        await self.widgets.act(p["name"], True, what)

    # --- what it shows ----------------------------------------------------------------------------
    def view(self, pid: str, p: dict[str, Any], room: str = "") -> dict[str, Any]:
        """{html, v: its checksum, time}; the page replaces what it has only when the checksum is another one: e-paper blinks."""
        LANG.set(p.get("lang") or "cs")
        self.seen[pid] = time.time()
        self.widgets.load(p["name"], True)
        items = [v for v in (self.widgets.item(k) for k in p["tiles"]) if v]
        for v in items:
            if v["kind"] in ("gate", "lock") and not p["doors"]:
                v["can"] = False
        one = next((v for v in items if v["k"] == room and v["kind"] == "room"), None)
        gate = next((v for v in items if v["k"] == room and v.get("can") and v.get("verify") and v["shut"]), None)
        guard = next((v for v in items if v["k"] == room == "alarm"), None)
        if one:
            out = self._room(one)
        elif guard:
            out = self._alarm(guard)
        elif gate:
            out = self._door(gate)
        else:
            out = f'<div class="h"><b>{esc(p["name"])}</b></div><div id="g">{"".join(map(self._tile, items))}</div>'
            if not items:
                out += f'<p class="none">{esc(tr("Vyber dlaždice v Housecontrolu: Administrace → Externí zobrazovače."))}</p>'
        out = out.replace("\u202f", "&nbsp;")  # not in the fonts of old readers
        return {"html": out, "v": hashlib.md5(out.encode(), usedforsecurity=False).hexdigest(), "time": self.now().strftime("%H:%M"),
                "room": room if one or gate or guard else "", "build": BUILD,
                "voice": bool(p.get("voice"))}

    @staticmethod
    def _icon(name: str, white: bool) -> str:
        n = name if name in ICONS else "a:shapes" if name.startswith("x.") else "a:home"
        return f'<img class="i" src="/panel/{n.replace(":", "-")}{"-w" if white else ""}.png" alt="">'

    def _degrees(self, v: float) -> str:
        return self.widgets.deg(v, True).replace(",0°", "°").replace(".0°", "°")

    def _tile(self, v: dict[str, Any]) -> str:
        kind, on, k = v["kind"], v.get("on"), v["k"]
        black = bool(on) and kind != "outdoor"
        cls, attr, state = "t on" if black else "t", "", v["state"]
        middle = self._icon(v["icon"] if kind != "outdoor" else "", black) if kind != "outdoor" else ""
        if kind == "room":
            middle = f'<div class="v">{esc(self.widgets.deg(v["t"]))}</div>'
            if on:
                goal = f" · {self._degrees(v['target'])}" if v["target"] is not None and on in ("heat", "cool", "auto") else ""
                state = tr(MODE_WORD[on]) + goal
            if v["can"]:
                attr = f' data-room="{esc(k)}"'
        elif kind == "outdoor":
            pic = f'<img class="i wx" src="/widget/wx/mono-{wx_name(v["code"], v["day"], "mono")}.png" alt="">'
            middle = f'{pic}<div class="v o">{esc(self.widgets.deg(v["t"]))}</div>'
            cls += " wide"
        elif v.get("air"):
            value, unit, word = v["air"]
            middle, state = f'<div class="v s">{esc(value)}<small>{esc(unit)}</small></div>', word
        elif kind == "car":
            state = " · ".join(x for x in (state, self.widgets.km(v["range"]) if v.get("range") is not None else "") if x)
        if kind == "alarm":
            attr = ' data-room="alarm"'
        elif v.get("ask"):
            yes, no = (f'<span class="q" data-k="{esc(k)}" data-a="{a}">{esc(tr(x))}</span>' for a, x in (("yes", "Ano"), ("no", "Ne")))
            middle = f'<div class="ask">{yes}{no}</div>'
        elif v.get("can") and kind != "room":
            if v.get("verify") and v["shut"]:
                attr = f' data-room="{esc(k)}"'
                return f'<div class="{cls}"{attr}><div class="n">{esc(v["name"])}</div>{middle}<div class="s">{esc(state)}</div></div>'
            act = ("ask" if v["shut"] else "shut") if kind in ("gate", "lock") else "toggle"
            attr = f' data-k="{esc(k)}" data-a="{act}"'
        return f'<div class="{cls}"{attr}><div class="n">{esc(v["name"])}</div>{middle}<div class="s">{esc(state)}</div></div>'

    def _alarm(self, v: dict[str, Any]) -> str:
        head = f'<div class="h r" data-room=""><span class="back"><i></i></span><b>{esc(v["name"])}</b></div>'
        state = f'<div class="big al">{esc(v["state"])}</div>' + (f'<div class="hum">{esc(v["sensor"])}</div>' if v.get("sensor") else "")
        if v["off"]:
            hint = "" if v["can"] else f'<p class="none">{esc(tr("Nejdřív si nastav kód, jinak by alarm nešel vypnout"))}</p>'
            modes = "".join(f'<span class="m" data-k="alarm" data-a="{a}">{esc(t)}</span>'
                            for a, t in (("home", tr("Doma")), ("away", tr("Pryč"))))
            return head + state + (hint or f'<div class="ms ms2">{modes}</div>')
        return head + state + self._pad("alarm", ["pin"], tr("Zadej kód"))

    def _door(self, v: dict[str, Any]) -> str:
        """A PIN pad, dots of a pattern, and a button for a finger where the display can do it (panel.js shows it)."""
        return (f'<div class="h r" data-room=""><span class="back"><i></i></span><b>{esc(v["name"])}</b></div>'
                + self._pad(esc(v["k"]), v["verify"], tr("Zadej PIN")))

    @staticmethod
    def _pad(k: str, ways: list[str], ask: str) -> str:
        digits = [*((str(n), str(n)) for n in range(1, 10)), ("del", "⌫"), ("0", "0"), ("ok", "OK")]
        keys = "".join(f'<span class="k" data-n="{n}">{t}</span>' for n, t in digits)
        dots = "".join(f'<span class="k d" data-d="{n}"><i></i></span>' for n in range(1, 10))
        names = {"pin": "PIN", "pattern": tr("Gesto")}
        tabs = "".join(f'<span class="m{" on" if w == "pin" else ""}" data-w="{w}">{esc(t)}</span>' for w, t in names.items()) \
            if "pin" in ways and "pattern" in ways else ""
        first = ask if "pin" in ways else tr("Spoj body svého gesta") if "pattern" in ways else ""
        pin, pat = ("" if yes else ' style="display:none"' for yes in ("pin" in ways, "pin" not in ways and "pattern" in ways))
        learn, no = tr("Zadej PIN, pak si displej zapamatuje tvůj otisk nebo obličej"), tr("Ověření se nepovedlo")
        return (f'<div id="lk" data-k="{k}" data-ways="{" ".join(ways)}" data-learn="{esc(learn)}" data-no="{esc(no)}">'
                f'<div id="lt" class="ms ms2">{tabs}</div><div id="ln" data-pin="{esc(ask)}"'
                f' data-pattern="{esc(tr("Spoj body svého gesta"))}">{esc(first)}</div>'
                f'<div id="lp" class="pad"{pin}>{keys}</div>'
                f'<div id="lg" class="pad"{pat}>{dots}<span class="k w" data-d="ok">OK</span></div>'
                f'<div id="lb" class="ms" style="display:none"><span class="m">{esc(tr("Otisk nebo obličej"))}</span></div></div>')

    def _room(self, v: dict[str, Any]) -> str:
        k, on = esc(v["k"]), v["on"]
        rows = [("heater", "Topení")] if v["heat"] else []
        rows += [("heat", "Klimatizace topí" if v["heat"] else "Topení"), ("cool", "Chlazení")] if v["ac"] else []
        # the heater and the air conditioner can both heat, then the widget says only that it is heated
        now = "off" if not on else "heater" if v.get("heater_on") else on
        buttons = "".join(f'<span class="m{" on" if a == now else ""}" data-k="{k}" data-a="mode" data-v="{a}">{esc(tr(t))}</span>'
                          for a, t in [*rows, ("off", "Vypnuto")])
        hum = f'<div class="hum">{esc(tr("Vlhkost"))} {round(v["h"])} %</div>' if v.get("h") is not None else ""
        goal = "" if v["target"] is None else (
            f'<div class="goal"><span class="c" data-k="{k}" data-a="down"><i></i></span>'
            f'<span class="w"><small>{esc(tr("Cílová teplota"))}</small>{esc(self.widgets.deg(v["target"], True))}</span>'
            f'<span class="c" data-k="{k}" data-a="up"><i></i><i class="up"></i></span></div>')
        return (f'<div class="h r" data-room=""><span class="back"><i></i></span><b>{esc(v["name"])}</b></div>'
                f'<div class="big">{esc(self.widgets.deg(v["t"]))}</div>{hum}{goal}<div class="ms ms{len(rows) + 1}">{buttons}</div>')

    # --- pages ------------------------------------------------------------------------------------------
    def page(self, view: dict[str, Any]) -> str:
        says = {"on": "Poslouchám…", "none": "Nic jsem neslyšel.", "perm": "Povol téhle stránce mikrofon v prohlížeči.",
                "net": "Rozpoznávání řeči teď nefunguje.",
                "what": "Tomu nerozumím.", "locked": "Tohle hlasem nejde.", "ask": "Co jsi myslel?"}
        words = "".join(f' data-{k}="{esc(tr(t))}"' for k, t in says.items())
        yes = " data-yes" if view["voice"] else ""
        mic = f'<div id="m" style="display:none"{yes}{words}><img src="/panel/a-mic.png" alt=""></div><div id="h"></div>'
        return self._html(f'<div id="p">{view["html"]}</div><div id="c">{view["time"]}</div><div id="e"></div>{mic}', view["v"])

    def code_page(self, code: str) -> str:
        text = esc(tr("V Housecontrolu otevři Administrace → Externí zobrazovače → Přidat a opiš tenhle kód."))
        return self._html(f'<div class="pair"><p>Housecontrol</p><div>{code[:3]} {code[3:]}</div><p>{text}</p></div>', "")

    @staticmethod
    def _html(body: str, v: str) -> str:
        return (f'<!DOCTYPE html><html lang="{LANG.get()}"><head><meta charset="utf-8"><title>Housecontrol</title>'
                '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">'
                f'<link rel="stylesheet" href="/panel/panel.css?{BUILD}"></head>'
                f'<body data-v="{v}" data-build="{BUILD}" data-off="{esc(tr("Bez spojení"))}">{body}'
                f'<script src="/panel/panel.js?{BUILD}"></script></body></html>')
