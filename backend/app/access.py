"""What a user may see: an administrator hides tiles from him, one by one.

A hidden tile does not exist for that user: nothing about it is sent to him (web UI, widgets, notifications) and its commands are
refused as if it was not here. Administrators always see everything. Devices, sensors and air conditioners that only hidden tiles use
are hidden with them; what no tile uses stays. Alarms (smoke, carbon monoxide, a water leak) reach everybody, see notify.py."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .heating import valves_of
from .store import Store

PAGES = ("outdoor", "alarm", "plans", "scenes", "notify")  # tiles of the web UI that can be hidden too
LISTS = {"rooms": "room", "light_tiles": "light", "tvs": "tv", "vacuums": "vacuum", "cars": "car", "sensor_tiles": "sensors",
         "things": "thing", "scenes": "scene"}
# the beginning of an address with the id of a tile -> its kind; "" = a device, "ac" = an air conditioner
PATHS = {"/api/rooms/{room_id}": "room", "/api/light-tiles/{tid}": "light", "/api/sensor-tiles/{tid}": "sensors",
         "/api/things/{tid}": "thing", "/api/scenes/{sid}": "scene", "/api/vacuums/{did}": "vacuum",
         "/api/tvs/{did}": "tv", "/api/cars/{did}": "car",
         "/api/doors/{did}": "door", "/api/lights/{did}": "", "/api/acs/{ac_id:path}": "ac"}
PAGE_PATHS = {"/api/outdoor/history": "outdoor", "/api/weather/forecast": "outdoor", "/api/notify": "notify",
              **{"/api/alarm" + x: "alarm" for x in ("", "/arm", "/disarm", "/code")}}
NOT_HERE = "Zařízení nenalezeno"


def merge(old: list[Any], new: list[Any], lost: Callable[[Any], bool]) -> list[Any]:
    """What a user saves does not contain what he does not see: that stays where it was."""
    out = [x for x in new if not lost(x)]
    for i, x in enumerate(old):
        if lost(x):
            before = next((y for y in reversed(old[:i]) if y in out), None)
            out.insert(out.index(before) + 1 if before is not None else 0, x)
    return out


class Access:
    def __init__(self, store: Store, devices: Callable[[], list[dict[str, Any]]], is_admin: Callable[[str], bool]) -> None:
        self.store, self.devices, self.is_admin = store, devices, is_admin

    def chosen(self, user: str) -> set[str]:
        return set(self.store.data.get("hidden", {}).get(user) or [])

    def hidden(self, user: str | None) -> set[str]:
        """Tiles this user does not see."""
        return set() if not user or self.is_admin(user) else self.chosen(user)

    def door(self, did: str) -> str:
        return next((f"{d['kind']}:{did}" for d in self.devices() if d["id"] == did and d["kind"] in ("gate", "lock")), "")

    def tiles(self) -> set[str]:
        """Everything that can be hidden."""
        d = self.store.data
        out = {f"{kind}:{x['id']}" for name, kind in LISTS.items() for x in (self.store.rooms if name == "rooms" else d.get(name, []))}
        out |= {f"{x['kind']}:{x['id']}" for x in self.devices()
                if x["kind"] in ("tv", "vacuum", "car") or x["kind"] in ("gate", "lock") and x.get("tile") is True}
        return out | set(PAGES)

    def save(self, user: str, keys: Any) -> None:
        if not isinstance(keys, list) or len(keys) > 500 or not all(isinstance(k, str) for k in keys):
            raise ValueError("Neplatné dlaždice")
        keep = sorted(set(keys) & self.tiles())
        self.forget(user)
        if keep:
            self.store.data.setdefault("hidden", {})[user] = keep
        self.store.save()

    def forget(self, user: str) -> None:
        self.store.data.get("hidden", {}).pop(user, None)

    def renamed(self, old: str, new: str) -> None:
        for user, keys in self.store.data.get("hidden", {}).items():
            self.store.data["hidden"][user] = [new if k == old else k for k in keys]

    # --- what belongs to hidden tiles ---------------------------------------------------------
    def links(self) -> dict[tuple[str, str], set[str]]:
        """("device" | "sensor" | "ac", its id) -> tiles that use it"""
        out: dict[tuple[str, str], set[str]] = {}

        def add(what: str, i: Any, tile: str) -> None:
            if i:
                out.setdefault((what, str(i)), set()).add(tile)

        for r in self.store.rooms:
            key = "room:" + r["id"]
            add("ac", r.get("ac"), key)
            add("sensor", r.get("sensor"), key)
            for i in ((r.get("heater") or {}).get("device"), *valves_of(r)):
                add("device", i, key)
        d = self.store.data
        for t in d.get("light_tiles", []):
            key = "light:" + t["id"]
            for i in (*t.get("lights", []), *(t.get("remotes") or [])):
                add("device", i, key)
            add("sensor", (t.get("motion") or {}).get("sensor"), key)
        for t in d.get("sensor_tiles", []):
            for name in t.get("sensors", []):
                add("sensor", name, "sensors:" + t["id"])
        for t in d.get("things", []):
            add("device", t.get("device"), "thing:" + t["id"])
        for s in (d.get("ui") or {}).get("outdoor_sources") or []:
            what, _, i = s.partition(":")
            add(what, i, "outdoor") if what in ("sensor", "ac") else None
        for x in self.devices():
            if x["kind"] not in ("tv", "vacuum", "car", "gate", "lock"):
                continue
            key = f"{x['kind']}:{x['id']}"
            for i in (x["id"], *(x.get("relays") or {}).values()):
                add("device", i, key)
            add("sensor", x.get("sensor"), key)
        return out

    def gone(self, hidden: set[str]) -> Callable[[str, str], bool]:
        links = self.links() if hidden else {}

        def check(what: str, i: str) -> bool:
            keys = links.get((what, i))
            return bool(keys) and keys <= hidden
        return check

    def step(self, k: str, hidden: set[str], gone: Callable[[str, str], bool]) -> bool:
        """A step of a scene is hidden; its lights are devices, not tiles."""
        kind, _, i = k.partition(":")
        return gone("device", i) if kind == "light" else (kind if kind == "alarm" else k) in hidden

    # --- what is sent -------------------------------------------------------------------------
    def view(self, user: str | None, s: dict[str, Any]) -> dict[str, Any]:
        """The state of the house (the overview, the state for widgets) as this user sees it."""
        hidden = self.hidden(user)
        if not hidden:
            return s
        gone, out = self.gone(hidden), dict(s)
        for name, kind in LISTS.items():
            if name in s:
                out[name] = [x for x in s[name] if f"{kind}:{x['id']}" not in hidden]
        out["doors"] = [x for x in s.get("doors", []) if f"{x['kind']}:{x['id']}" not in hidden]
        out["scenes"] = [{**x, "at": None if x["at"] in hidden else x["at"],
                          "steps": [y for y in x["steps"] if not self.step(y["k"], hidden, gone)]}
                         for x in out.get("scenes", [])]
        out["sensors"] = [x for x in s.get("sensors", []) if not gone("sensor", x["name"])]
        for name in ("devices", "lights"):
            if name in s:
                out[name] = [x for x in s[name] if not gone("device", x["id"])]
        # the temperature outside is measured by the air conditioners: of a hidden one only that is left
        out["acs"] = [x if not gone("ac", x["id"]) else
                      {"id": x["id"], "name": "", "online": x.get("online"), "state": {"outdoor": (x.get("state") or {}).get("outdoor")}}
                      for x in s.get("acs", []) if "outdoor" not in hidden or not gone("ac", x["id"])]
        if "schedule_log" in s:
            names = {x["name"] for name in ("rooms", "vacuums", "scenes", "light_tiles") for x in s.get(name, []) if x not in out[name]}
            names -= {x["name"] for name in ("rooms", "vacuums", "scenes", "light_tiles") for x in out.get(name, [])}
            names |= {x["name"] for x in s.get("scenes", []) if f"scene:{x['id']}" in hidden}
            out["schedule_log"] = [x for x in s["schedule_log"] if x.get("room") not in names]
        if "alarm" in hidden:
            out["alarm"] = None
        if "outdoor" in hidden:
            out["weather"] = None
        return out

    def ui(self, user: str | None, ui: dict[str, Any]) -> dict[str, Any]:
        """The layout of his page without hidden tiles and without areas that have nothing else."""
        hidden = self.hidden(user)
        if not hidden:
            return ui
        empty = self.empty(ui, hidden)
        return {**ui, "denied": [k for k in PAGES if k in hidden], "areas": [a for a in ui["areas"] if a["id"] not in empty],
                **{k: [x for x in ui[k] if x not in hidden] for k in ("tile_order", "hidden_tiles")},
                "tile_area": {k: v for k, v in ui["tile_area"].items() if k not in hidden}}

    def empty(self, ui: dict[str, Any], hidden: set[str]) -> set[str]:
        ids = [a["id"] for a in ui["areas"]]
        if not ids:
            return set()
        where = {k: a if (a := ui["tile_area"].get(k)) in ids else ids[0] for k in (*self.tiles(), "settings")}
        return {where[k] for k in where if k in hidden} - {a for k, a in where.items() if k not in hidden}

    def saved(self, user: str | None, old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
        """A layout sent by somebody who does not see all of it."""
        hidden = self.hidden(user)
        if not hidden:
            return new
        empty, out = self.empty(old, hidden), dict(new)
        for k in ("tile_order", "hidden_tiles"):
            if k in new:
                out[k] = merge(old[k], new[k], lambda x: x in hidden)
        if "areas" in new:
            out["areas"] = merge(old["areas"], new["areas"], lambda a: a["id"] in empty)
        if "tile_area" in new:
            out["tile_area"] = {**{k: v for k, v in old["tile_area"].items() if k in hidden},
                                **{k: v for k, v in new["tile_area"].items() if k not in hidden}}
        return out

    def subject(self, user: str | None) -> Callable[[str], bool]:
        """For notifications: does this user not see it? The subject: see notify.facts()"""
        hidden = self.hidden(user)
        gone = self.gone(hidden)

        def check(sid: str) -> bool:
            kind, _, i = sid.partition(":")
            return gone("sensor", i) if kind == "sensor" else (kind if kind in ("outdoor", "alarm") else sid) in hidden
        return check

    # --- what may be asked ----------------------------------------------------------------------
    def refuses(self, user: str | None, method: str, path: str, params: dict[str, Any]) -> bool:
        """path: as it is written in the decorator of the endpoint"""
        hidden = self.hidden(user)
        if not hidden:
            return False
        if path in PAGE_PATHS and (method != "GET" or path != "/api/notify"):
            return PAGE_PATHS[path] in hidden
        start = next((p for p in PATHS if path == p or path.startswith(p + "/")), None)
        if start is None:
            return False
        if path.endswith("/schedule") and "plans" in hidden:
            return True
        kind, i = PATHS[start], str(next(iter(params.values()), ""))
        if kind in ("", "ac"):
            return self.gone(hidden)("ac" if kind else "device", i)
        return (self.door(i) if kind == "door" else f"{kind}:{i}") in hidden
