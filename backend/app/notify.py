"""Notifications for the Android app.

What can be watched are "subjects" (a room, a light, a vacuum cleaner …) with values ("props"), see facts(). A user turns on
ready-made groups (GROUPS) and writes own rules: [{id, enabled, subject, prop, op, value, for: minutes, when, repeat: minutes,
urgent, text}]. A rule fires when its condition has held for the whole time, once; again after it stopped being true or,
with "repeat", while it still is.

A message waits here until the phone picks it up. So that it does so at once, the phone is woken through a push relay (relay/ in
the repository) and Firebase; they only learn that there is something new, not what. Without them the phone asks by itself
about every 15 minutes."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from . import custom, i18n
from .sensing import AIR_AGE, LIMITS, alarms
from .store import Store, new_id

log = logging.getLogger("notify")
TICK = 5
KEEP = 24 * 3600     # s, an older message is not delivered any more
KEEP_LOG = 100       # messages per user
MAX_RULES = 50
MAX_DEVICES = 20
OFFLINE = 600        # s without the device before it is worth a message
LOW, LOW_OK = 15, 25  # % of a battery: worth a message, fine again
UNLOCKED = 900       # s, a car left unlocked
LASTING = {"online", "battery", "key_days", "smoke", "co_alarm", "leak", *LIMITS}  # not said at once when they change
OPEN = 900           # s, a gate left open
AIR_HOLD = 600       # s of worse air before it is worth a message
KEY_DAYS = 14        # access to a car's data ends soon
HOME, OUTDOOR = "Domácnost", "Venku (podle počasí)"
POINT = {"en", "zh", "ja", "ko", "hi", "bn", "ar"}  # languages with a decimal point
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_:\-]{20,400}$")

# key: name, unit or (text when true, text when false)
PROPS: dict[str, tuple[str, Any]] = {
    "temp": ("Teplota", "°C"), "humidity": ("Vlhkost", "%"), "ac": ("Klimatizace", ("zapnutá", "vypnutá")),
    "heater": ("Topení", ("zapnuté", "vypnuté")), "on": ("Stav", ("zapnuto", "vypnuto")),
    "cleaning": ("Úklid", ("uklízí", "neuklízí")), "error": ("Porucha", ("ano", "ne")), "battery": ("Baterie", "%"),
    "online": ("Dostupnost", ("dostupné", "nedostupné")), "anyone": ("Někdo doma", ("ano", "ne")),
    "locked": ("Zámek", ("zamčeno", "odemčeno")), "closed": ("Dveře a okna", ("zavřeno", "otevřeno")),
    "lights": ("Světla", ("svítí", "nesvítí")), "fuel": ("Palivo", "%"), "range": ("Dojezd", "km"), "mileage": ("Najeto", "km"),
    "smoke": ("Kouř", ("kouř", "bez kouře")), "co_alarm": ("Oxid uhelnatý", ("poplach", "v pořádku")),
    "leak": ("Únik vody", ("teče", "sucho")),
    "co2": ("CO₂", "ppm"), "no2": ("NO₂", "µg/m³"), "co": ("CO", "ppm"),
    "motion": ("Pohyb", ("pohyb", "klid")), "running": ("Běží", ("ano", "ne")), "done": ("Hotovo", ("ano", "ne")),
    "playing": ("Hraje", ("ano", "ne")), "ring": ("Zvonek", ("zvoní", "nezvoní")),
    "position": ("Poloha", "%"), "power": ("Výkon", "W"), "surplus": ("Přebytek", "W"), "storage": ("Nabití baterie domu", "%"),
    "today": ("Dnes", "kWh"), "soil": ("Vlhkost půdy", "%"), "level": ("Hladina", "%"), "water": ("Voda", "%"), "filter": ("Filtr", "%"),
    "guard": ("Hlídání", ("zapnuté", "vypnuté")), "intruder": ("Poplach", ("ano", "ne")),
    "demand": ("Potřeba tepla", ("ano", "ne")),
    "key_days": ("Klíč k datům platí ještě", "dní"),
}
GROUPS = {
    "climate": "Klimatizace a topení", "light": "Světla", "tv": "Televize", "vacuum": "Vysavač", "presence": "Odchod a návrat",
    "car": "Auto", "alarm": "Kouř, oxid uhelnatý a únik vody", "opening": "Dveře, okna, brány a zámky", "air": "Špatný vzduch",
    "offline": "Nedostupné zařízení", "battery": "Slabá baterie",
    "doorbell": "Zvonek u dveří",
}
ALWAYS = ("alarm", "doorbell")  # on until the user turns them off


def _num(v: Any) -> float | None:
    return round(float(v), 1) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


RUNNING = ("running", "heating", "mowing", "charging")


def thing_facts(x: dict[str, Any]) -> dict[str, Any]:
    """A blind, a washing machine, solar panels …: only what this kind of tile knows."""
    live, kind, state = bool(x["online"]), x["kind"], x.get("state")
    if kind in custom.kinds:
        return {"online": x["online"], **custom.facts(kind, x.get("values") or {}, live), "error": bool(x["error"]) if live else None}
    if kind in ("camera", "doorbell"):
        out = {"online": x["online"]} if x["device"] else {}
        if x.get("motion") is not None:
            out["motion"] = x["motion"] if live else None
        if x.get("battery") is not None:
            out["battery"] = _num(x["battery"]) if live else None
        return out | ({"ring": x.get("ring") is True} if kind == "doorbell" else {})
    p: dict[str, Any] = {"online": x["online"]}
    if "on" in x:
        p["on"] = x["on"]
    if kind in ("shade", "blind", "awning"):
        p |= {"position": _num(x["position"]),
              "closed": None if not state and x["position"] is None else x["position"] == 0 or state == "closed"}
    elif kind == "speaker":
        p["playing"] = state == "playing" if state else None
    elif "state" in x:
        p["running"] = state in RUNNING if state else None
        if kind in ("washer", "dryer", "dishwasher", "oven", "microwave", "charger"):
            p["done"] = state == "done" if state else None
    if "door" in x:
        p["closed"] = None if x["door"] is None else not x["door"]
    p |= {k: _num(x[k]) for k in ("temp", "humidity", "power", "soil", "level", "water", "filter") if k in x}
    if kind in ("solar", "electricity"):
        p["today"] = _num(x["today"])
    if kind == "solar":
        p |= {"storage": _num(x["battery"]), "surplus": None if x["grid"] is None else _num(-x["grid"])}
    elif x.get("battery") is not None and kind != "charger":  # that one is of the car
        p["battery"] = _num(x["battery"])
    if "error" in x:
        p["error"] = bool(x["error"])
    return {k: v if live or k == "online" else None for k, v in p.items()}


def facts(s: dict[str, Any]) -> list[dict[str, Any]]:
    """Subjects from the state of the house; None = not known right now."""
    out: list[dict[str, Any]] = []

    def add(kind: str, key: str, name: str, props: dict[str, Any], **more: Any) -> None:
        out.append({"id": f"{kind}:{key}", "kind": kind, "name": name, "props": props, **more})

    for r in s["rooms"]:
        ac, sensor = r.get("ac_state"), r.get("sensor_state")
        st, vals = (ac or {}).get("state") or {}, (sensor or {}).get("values") or {}
        fresh = bool(sensor) and (sensor.get("age") is None or sensor["age"] < s.get("sensor_max_age", 3900))
        p: dict[str, Any] = {}
        if sensor:
            p["temp"] = _num(vals.get("temperature")) if fresh else None
            if "humidity" in vals:
                p["humidity"] = _num(vals.get("humidity")) if fresh else None
        elif ac:
            p["temp"] = _num(st.get("indoor"))
        if ac:
            p["online"] = bool(ac.get("online"))
            # resting between two heatings is still "on" for the user
            p["ac"] = bool(st.get("power") or r["control"].get("idle")) if ac.get("online") and "power" in st else None
        if r.get("heater"):
            p["heater"] = bool(r["heater"].get("enabled"))
        add("room", r["id"], r["name"], p)
    for x in s["light_tiles"]:
        add("light", x["id"], x["name"], {"on": x.get("on"), "online": x.get("online")})
    for x in s["tvs"]:
        add("tv", x["id"], x["name"], {"on": x.get("on") if x.get("online") else None, "online": x.get("online")})
    for x in s["vacuums"]:
        live = bool(x.get("online"))
        add("vacuum", x["id"], x["name"], {"cleaning": x.get("state") == "cleaning" if live and x.get("state") else None,
                                           "error": bool(x.get("error")) if live else None,
                                           "battery": x.get("battery") if live else None, "online": x.get("online")}, detail=x.get("error"))
    for x in s["cars"]:
        keys = ("locked", "closed", "lights", "fuel", "battery", "range", "mileage", "key_days", "online")
        add("car", x["id"], x["name"], {k: x.get(k) for k in keys if x.get(k) is not None or k == "online"}, moving=x.get("moving"))
    for x in s["sensors"]:
        vals = x["values"]
        p = {"battery": _num(vals["battery"])} if "battery" in vals else {}
        if isinstance(vals.get("contact"), bool):
            p["closed"] = vals["contact"]
        for k, prop in (("smoke", "smoke"), ("co", "co_alarm")):
            if ("smoke" if k == "smoke" else "carbon_monoxide") in vals or k == "co" and "co" in vals:
                p[prop] = k in alarms(vals)
        if isinstance(vals.get("leak"), bool):
            p["leak"] = vals["leak"]
        if x.get("motion") and isinstance(vals.get("occupancy"), bool):
            p["motion"] = vals["occupancy"]
        fresh = x.get("age") is not None and x["age"] < AIR_AGE
        p |= {k: _num(vals[k]) if fresh else None for k in LIMITS if k in vals}
        if p:
            add("sensor", x["name"], x["name"], p)
    for x in s.get("doors", []):
        st = x.get("state")
        add(x["kind"], x["id"], x["name"],
            {**({"closed": None if st is None else st == "closed"} if x["kind"] == "gate" else {"locked": x.get("locked")}),
             "online": x.get("online"), **({"battery": x["battery"]} if x.get("battery") is not None else {})}, who=x.get("who"))
    for x in s.get("things", []):
        if x["device"] or x["kind"] == "doorbell":
            add("thing", x["id"], x["name"], thing_facts(x))
    if a := s.get("alarm"):
        out.append({"id": "alarm:all", "kind": "alarm", "name": "Alarm",
                    "props": {"guard": a["mode"] != "off", "intruder": bool(a["alarm"])}})
    if s.get("valves"):
        out.append({"id": "valves:all", "kind": "valves", "name": "Hlavice topení", "props": {"demand": s["valves"]["wants"]}})
    out.append({"id": "home", "kind": "home", "name": HOME, "props": {"anyone": s["anyone"]}})
    if s.get("outdoor") is not None:
        add("outdoor", "temp", OUTDOOR, {"temp": _num(s["outdoor"])})
    return out


def known(s: dict[str, Any]) -> dict[str, Any]:
    """For the UI: what can be watched."""
    props = {**PROPS, **{k: v for kind in custom.kinds for k, v in custom.watched(custom.local(kind)).items()}}
    return {"props": {k: {"name": n, "states": list(u)} if isinstance(u, tuple) else {"name": n, "unit": u} for k, (n, u) in props.items()},
            "subjects": [{**{k: f[k] for k in ("id", "kind", "props")},
                          "name": i18n.tr(f["name"]) if f["kind"] in ("home", "outdoor") else f["name"]} for f in facts(s) if f["props"]]}


def plugin_props() -> None:
    """Values of the tiles described by plugins come and go with them."""
    for k in [k for k in PROPS if k.startswith("x.")]:
        del PROPS[k]
    for kind in custom.kinds:
        PROPS.update(custom.watched(custom.kinds[kind]))


def show(prop: str, v: Any, fahrenheit: bool = False) -> str:
    unit = PROPS[prop][1]
    if prop == "temp" and fahrenheit:
        v, unit = v * 9 / 5 + 32, "°F"
    if isinstance(unit, tuple):
        return unit[0 if v else 1]
    if prop == "key_days":
        unit = "den" if v == 1 else "dny" if 1 < v < 5 else "dní"
    n = f"{v:.1f}" if prop == "temp" else f"{v:g}"
    return f"{n.replace('.', ',')} {unit}"


def validate(body: dict[str, Any]) -> dict[str, Any]:
    ready, rules, quiet = body.get("ready") or {}, body.get("rules") or [], body.get("quiet")
    if not isinstance(ready, dict) or not isinstance(rules, list) or len(rules) > MAX_RULES or not all(isinstance(r, dict) for r in rules):
        raise ValueError(f"Neplatné nastavení notifikací (max. {MAX_RULES} vlastních)")
    if quiet is not None and not (isinstance(quiet, dict) and all(TIME_RE.match(str(quiet.get(k) or "")) for k in ("from", "to"))
                                  and quiet["from"] != quiet["to"]):
        raise ValueError("Zadej začátek a konec klidu")
    out, ids = [], set()
    for r in rules:
        prop, op, v = r.get("prop"), r.get("op"), r.get("value")
        if prop not in PROPS or not isinstance(r.get("subject"), str) or not 0 < len(r["subject"]) <= 120:
            raise ValueError("Vyber, co má notifikace hlídat")
        if isinstance(PROPS[prop][1], tuple):
            if op != "is" or not isinstance(v, bool):
                raise ValueError("Vyber stav, který má notifikace hlídat")
        elif op not in ("below", "above") or isinstance(v, bool) or not isinstance(v, (int, float)) or abs(v) > 10_000_000:
            raise ValueError("Zadej hodnotu, kterou má notifikace hlídat")
        for k, hi in (("for", 1440), ("repeat", 10080)):
            m = r.get(k, 0)
            if not isinstance(m, int) or isinstance(m, bool) or not 0 <= m <= hi:
                raise ValueError("Neplatná doba")
        if r.get("when", "always") not in ("always", "home", "away"):
            raise ValueError("Neplatná podmínka")
        rid = str(r.get("id") or new_id())[:40]
        if rid in ids:
            rid = new_id()
        ids.add(rid)
        out.append({"id": rid, "enabled": bool(r.get("enabled", True)), "subject": r["subject"], "prop": prop, "op": op, "value": v,
                    "for": r.get("for", 0), "repeat": r.get("repeat", 0), "when": r.get("when", "always"), "urgent": bool(r.get("urgent")),
                    "text": str(r.get("text") or "").strip()[:200]})
    return {"ready": {k: bool(ready.get(k)) for k in GROUPS}, "rules": out,
            "quiet": {"from": quiet["from"], "to": quiet["to"]} if quiet else None}


class Notify:
    def __init__(self, store: Store, box: Store, state: Callable[[], dict[str, Any]], now: Callable[[], datetime], relay: str = "",
                 lang: Callable[[str], str | None] = lambda user: None,
                 hides: Callable[[str | None], Callable[[str], bool]] = lambda user: lambda sid: False) -> None:
        """store: settings and phones, box: messages and what has already been said (its own file, written often),
        hides: what a user does not see, see access.py"""
        self.hides = hides
        self.store, self.box, self.state, self.now, self.relay, self.lang = store, box, state, now, relay.rstrip("/"), lang
        self.last: dict[tuple[str, str], Any] = {}        # (subject, prop) -> the last known value
        self.since: dict[str, float] = {}                 # a rule or a group's condition -> since when it holds
        self.wake: set[str] = set()                        # users whose phones are to be woken
        self.waking: asyncio.Task | None = None
        self.relay_ok: bool | None = None

    # --- data -------------------------------------------------------------------------------
    @property
    def data(self) -> dict[str, Any]:
        d = self.store.data.setdefault("notify", {})
        d.setdefault("devices", {})
        d.setdefault("users", {})
        return d

    @property
    def messages(self) -> dict[str, list[dict[str, Any]]]:
        return self.box.data.setdefault("messages", {})

    @property
    def said(self) -> dict[str, float]:
        return self.box.data.setdefault("said", {})

    def settings(self, user: str | None) -> dict[str, Any]:
        own = self.data["users"].get(user or "") or {"rules": [], "quiet": None}
        return {**own, "ready": {k: own.get("ready", {}).get(k, k in ALWAYS) for k in GROUPS}}

    def set_settings(self, user: str | None, body: dict[str, Any]) -> None:
        new = validate(body)
        old = {r["id"]: r for r in self.settings(user)["rules"]}
        for r in new["rules"]:
            if old.get(r["id"]) != r:  # a changed rule starts from the beginning
                self._forget(self._key(user, r["id"]))
        self.data["users"][user or ""] = new
        self.store.save()

    @staticmethod
    def _key(user: str | None, rid: str) -> str:
        return f"{user or ''}|{rid}"

    def _forget(self, key: str) -> bool:
        self.since.pop(key, None)
        return self.said.pop(key, None) is not None

    def remove_user(self, user: str) -> None:
        self.data["users"].pop(user, None)
        for did in [k for k, d in self.data["devices"].items() if d["user"] == user]:
            del self.data["devices"][did]
        self.messages.pop(user, None)
        for k in [k for k in self.said if k.startswith(user + "|")]:
            del self.said[k]
        self.store.save()
        self.box.save()

    # --- phones -----------------------------------------------------------------------------
    def register(self, name: str, user: str | None) -> tuple[str, str]:
        devs = self.data["devices"]
        mine = sorted((d["created"], k) for k, d in devs.items() if d["user"] == (user or ""))
        for _, k in mine[:max(0, len(mine) - MAX_DEVICES + 1)]:
            del devs[k]
        did, token = new_id(), secrets.token_urlsafe(32)
        devs[did] = {"name": name.strip()[:40] or "Telefon", "user": user or "", "token": hashlib.sha256(token.encode()).hexdigest(),
                     "push": None, "created": time.time(), "seen": None}
        self.store.save()
        return did, token

    def device_for(self, token: str | None) -> str | None:
        h = hashlib.sha256((token or "").encode()).hexdigest()
        return next((k for k, d in self.data["devices"].items() if secrets.compare_digest(d["token"], h)), None)

    def remove(self, did: str) -> None:
        if self.data["devices"].pop(did, None):
            self.store.save()

    def pull(self, did: str, ack: Any, push: Any) -> dict[str, Any]:
        """A phone picks its messages up; ack = the last one it has shown, push = its address in Firebase."""
        d, now = self.data["devices"][did], time.time()
        if isinstance(push, str) and TOKEN_RE.match(push) and d["push"] != push:
            for other in self.data["devices"].values():  # the same app registered again
                if other["push"] == push:
                    other["push"] = None
            d["push"] = push
            self.store.save()
        if not d["seen"] or now - d["seen"] > 600:
            d["seen"] = now
            self.store.save()
        ack = ack if isinstance(ack, int) and not isinstance(ack, bool) else 0
        items = [m for m in self.messages.get(d["user"], []) if m["id"] > ack and m["ts"] > max(d["created"], now - KEEP)]
        keys = ("id", "ts", "title", "text", "quiet", "open", "picture")
        return {"items": [{k: m[k] for k in keys if k in m} for m in items], "instant": bool(self.relay)}

    def public(self, user: str | None) -> dict[str, Any]:
        what, hidden = known(self.state()), self.hides(user)
        what["subjects"] = [f for f in what["subjects"] if not hidden(f["id"])]
        return {**self.settings(user), "groups": [{"id": k, "name": v} for k, v in GROUPS.items()], **what,
                "devices": [{"id": k, "name": d["name"], "seen": d["seen"], "push": bool(d["push"])}
                            for k, d in self.data["devices"].items() if d["user"] == (user or "")],
                "instant": bool(self.relay) and self.relay_ok is not False,
                "log": [{k: m[k] for k in ("ts", "title", "text")} for m in reversed(self.messages.get(user or "", []))][:30]}

    # --- messages ---------------------------------------------------------------------------
    def _tr(self, user: str, text: str) -> str:
        lang = self.lang(user) or i18n.SOURCE
        text = i18n.tr(text, lang)
        return re.sub(r"(\d),(\d)", r"\1.\2", text) if lang in POINT else text

    def is_quiet(self, user: str) -> bool:
        q = self.settings(user).get("quiet")
        if not q:
            return False
        t = self.now().strftime("%H:%M")
        return q["from"] <= t < q["to"] if q["from"] < q["to"] else t >= q["from"] or t < q["to"]

    def tell_all(self, title: str, text: str, urgent: bool = False) -> None:
        """Everybody who has a phone here."""
        for user in {d["user"] for d in self.data["devices"].values()}:
            self.send(user, title, text, urgent)

    def send(self, user: str | None, title: str, text: str, urgent: bool = False, **more: str) -> None:
        """more: open = the tile opened by a tap, picture = key of a picture, see cameras.Doorbells"""
        user = user or ""
        box = self.messages.setdefault(user, [])
        n = self.box.data["last"] = max(int(time.time() * 1000), self.box.data.get("last", 0) + 1)  # also after the file is lost
        box.append({"id": n, "ts": time.time(), "title": title[:80], "text": text[:300],
                    "quiet": not urgent and self.is_quiet(user), **more})
        del box[:-KEEP_LOG]
        self.box.save()
        self._wake(user)

    def _wake(self, user: str) -> None:
        if not self.relay:
            return
        self.wake.add(user)
        if not self.waking or self.waking.done():
            self.waking = asyncio.create_task(self._ring())

    async def _ring(self) -> None:
        """Messages that come together wake the phones once."""
        await asyncio.sleep(1)
        while self.wake:
            users, self.wake = self.wake, set()
            tokens = sorted({d["push"] for d in self.data["devices"].values() if d["user"] in users and d["push"]})
            for i in range(0, len(tokens), 20):
                for wait in (0, 30, None):
                    if await self._relay(tokens[i:i + 20]):
                        break
                    if wait is None:
                        break
                    await asyncio.sleep(wait or 3)

    async def knock(self, tokens: list[str]) -> set[str] | None:
        """Wakes phones because of their widgets; returns the addresses that do not exist any more."""
        gone: set[str] = set()
        if self.relay:
            for i in range(0, len(tokens), 20):
                await self._relay(tokens[i:i + 20], gone)
        return gone

    async def _relay(self, tokens: list[str], lost: set[str] | None = None) -> bool:
        """lost: it is only for widgets, so without a hurry; gets the addresses that are gone"""
        why = None
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.post(self.relay + "/v1/push", json={"tokens": tokens, **({"calm": True} if lost is not None else {})})
            if r.status_code == 200:
                gone = set(r.json().get("gone") or [])
                if lost is not None:
                    lost |= gone
                for d in self.data["devices"].values():
                    if d["push"] in gone:  # the app was removed or got a new address, which it sends itself
                        d["push"] = None
                if gone:
                    self.store.save()
            else:
                why = f"odpověděl {r.status_code}"
        except (httpx.HTTPError, ValueError, AttributeError) as e:
            why = type(e).__name__
        if why and self.relay_ok is not False:
            log.warning("Server pro okamžité doručení notifikací: %s; telefony si je vyzvednou samy do 15 minut", why)
        self.relay_ok = why is None
        return why is None

    # --- watching ---------------------------------------------------------------------------
    def tick(self) -> None:
        s, ts = self.state(), time.time()
        subjects = {f["id"]: f for f in facts(s)}
        events = self._events(subjects, ts)
        changed = False
        for user in {*self.data["users"], *(d["user"] for d in self.data["devices"].values())}:
            conf, hidden = self.settings(user), self.hides(user)
            for group, title, text, sid in events:
                if conf["ready"].get(group) and (group == "alarm" or not hidden(sid)):  # smoke is for everybody
                    self.send(user, self._tr(user, title) if title in (HOME, OUTDOOR) else title, self._tr(user, text), group == "alarm")
            for r in conf["rules"]:
                changed |= not hidden(r["subject"]) and self._rule(user, r, subjects, s["anyone"], ts)
        if changed:
            self.box.save()

    def _events(self, subjects: dict[str, dict[str, Any]], ts: float) -> list[tuple[str, str, str, str]]:
        """(group, name, text, subject)"""
        out: list[tuple[str, str, str, str]] = []
        for f in subjects.values():
            kind, name, sid = f["kind"], f["name"], f["id"]
            for prop, v in f["props"].items():
                key = (f["id"], prop)
                if v is None:
                    continue
                old = self.last.get(key)
                self.last[key] = v
                if prop in LASTING or (kind, prop) == ("car", "locked") or old is None or old == v:
                    continue  # the first ones are handled below; a value learned after a start is not a change
                if prop in ("ac", "heater"):
                    out.append(("climate", name, f"{PROPS[prop][0]}: {show(prop, v)}", sid))
                elif prop == "on" and kind in ("light", "tv"):
                    out.append((kind, name, show(prop, v).capitalize(), sid))
                elif (prop == "closed" and kind in ("sensor", "gate")) or (kind, prop) == ("lock", "locked"):
                    out.append(("opening", name, show(prop, v).capitalize() + (f" – {f['who']}" if f.get("who") else ""), sid))
                elif prop == "cleaning":
                    out.append(("vacuum", name, "Začal uklízet" if v else "Přestal uklízet", sid))
                elif (kind, prop) == ("vacuum", "error") and v:
                    out.append(("vacuum", name, str(f.get("detail") or "Porucha"), sid))
                elif prop == "anyone":
                    out.append(("presence", name, "Někdo je doma" if v else "Všichni odešli", sid))
            p = f["props"]
            out += self._lasting("offline", f, p.get("online") is False, p.get("online") is True, OFFLINE, ts,
                                 "Je nedostupné", "Je zase dostupné")
            for prop, text, again in (("smoke", "KOUŘ!", "Kouř už není"),
                                      ("co_alarm", "OXID UHELNATÝ! Vyvětrej a odejdi ven", "Oxid uhelnatý už není"),
                                      ("leak", "UNIKÁ VODA!", "Voda už neuniká")):
                if prop in p:
                    out += self._lasting("alarm", f, p[prop] is True, p[prop] is False, 0, ts, text, again, prop)
            for prop in LIMITS:
                v = p.get(prop)
                if v is not None:  # fine again only well under the limit, so that it does not repeat around it
                    out += self._lasting("air", f, v > LIMITS[prop][0], v < LIMITS[prop][0] * .8, AIR_HOLD, ts,
                                         f"Vyvětrej ({PROPS[prop][0]} {show(prop, v)})", None, prop)
            if kind == "gate":
                out += self._lasting("opening", f, p.get("closed") is False, p.get("closed") is True, OPEN, ts, "Je pořád otevřená", None)
            b = p.get("battery")
            if b is not None and kind != "car":
                out += self._lasting("battery", f, b <= LOW, b >= LOW_OK, 0, ts, f"Slabá baterie ({show('battery', b)})", None)
            if kind == "car":
                moving, locked = f.get("moving") is True, p.get("locked")
                out += self._lasting("car", f, locked is False and not moving, locked is True or moving, UNLOCKED, ts,
                                     "Zůstalo odemčené", None)
                days = p.get("key_days")
                if days is not None:
                    out += self._lasting("car", f, days <= KEY_DAYS, days > KEY_DAYS, 0, ts,
                                         f"Klíč k datům auta přestane platit za {show('key_days', days)}", None, "key")
        return out

    def _lasting(self, group: str, f: dict[str, Any], bad: bool, good: bool, hold: int, ts: float, text: str, again: str | None,
                 what: str = "") -> list[tuple[str, str, str, str]]:
        """Said once when it lasts; what has been said survives a restart."""
        key = f"*{group}{what}|{f['id']}"
        if bad:
            if ts - self.since.setdefault(key, ts) >= hold and key not in self.said:
                self.said[key] = ts
                self.box.save()
                return [(group, f["name"], text, f["id"])]
        else:
            self.since.pop(key, None)
            if good and self.said.pop(key, None) is not None:
                self.box.save()
                return [(group, f["name"], again, f["id"])] if again else []
        return []

    def _rule(self, user: str, r: dict[str, Any], subjects: dict[str, dict[str, Any]], anyone: bool | None, ts: float) -> bool:
        """True when what has been said changed."""
        key, f = self._key(user, r["id"]), subjects.get(r["subject"])
        v = f["props"].get(r["prop"]) if f else None
        if not r["enabled"]:
            return self._forget(key)
        if v is None or not f:  # not known now: neither true nor false
            return False
        ok = v is r["value"] if r["op"] == "is" else v < r["value"] if r["op"] == "below" else v > r["value"]
        if r["when"] != "always":
            if anyone is None:
                return False
            ok = ok and anyone is (r["when"] == "home")
        if not ok:
            if r["op"] != "is" and key in self.said and r["when"] == "always":  # a value around the limit does not repeat it
                margin = {"temp": 0.3}.get(r["prop"], 1)
                if abs(v - r["value"]) < margin:
                    return False
            return self._forget(key)
        if ts - self.since.setdefault(key, ts) < r["for"] * 60:
            return False
        said = self.said.get(key)
        if said and (not r["repeat"] or ts - said < r["repeat"] * 60):
            return False
        self.said[key] = ts
        text = r["text"] or f"{PROPS[r['prop']][0]}: {show(r['prop'], v, self.state().get('temp_unit') == 'F')}"
        name = self._tr(user, f["name"]) if f["kind"] in ("home", "outdoor") else f["name"]
        self.send(user, name, text if r["text"] else self._tr(user, text), r["urgent"])
        return True

    async def loop(self) -> None:
        await asyncio.sleep(20)  # after a start devices report one after another
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("Notifikace")
            await asyncio.sleep(TICK)
