"""What plugins tell about their devices: air conditioners, sensors, plugs and lights found by themselves, pairing and their own condition.

Everything here comes from a plugin, so it is checked and cut to size; a plugin can change only its own devices."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from . import things
from .heating import valves_of
from .presses import GESTURES, clean_keys, parse
from .registry import Registry
from .sensing import MEASURES, YES_NO
from .store import Store

log = logging.getLogger("plugins")
MAX_DEVICES = 500
MAX_AC_STATE = 16 * 1024
WHITE = (1000, 10000)       # K, what is accepted from a plugin
WHITE_DEFAULT = (2200, 6500)  # K, for a light the administrator says can change its white, but the plugin does not know the range
BUTTONS = {"power", "on", "off", "up", "down", "up_hold", "down_hold", "release", "white",  # of a remote
           "one", "two", "three", "long"}  # of a small one with a single button
GATE_STATES = {"open", "closed", "opening", "closing", "stopped"}
MOVING = 90                 # s, a gate that does not say it has arrived is not moving any more
VACUUM_STATES = {"docked", "cleaning", "paused", "returning", "idle", "error"}
VALVE = {"min": (0, 15), "max": (20, 40), "step": (0.1, 1)}  # °C, what a radiator valve takes
LOST_AFTER = 2              # unanswered questions in a row, then a vacuum cleaner is shown as unavailable
AC_ID_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}(/[A-Za-z0-9_.-]{1,64})?")
FIELD_KEYS = {"property", "name", "label", "type", "unit", "value_min", "value_max", "value_step", "values", "value_on", "value_off",
              "description"}


def _str(v: Any, limit: int = 120) -> str | None:
    return v.strip()[:limit] or None if isinstance(v, str) else None


def _scalar(v: Any) -> bool:
    return v is None or isinstance(v, (bool, int, float)) or isinstance(v, str) and len(v) <= 500


def _fields(raw: Any) -> list[dict[str, Any]]:
    out = []
    for f in raw if isinstance(raw, list) else []:
        if isinstance(f, dict) and _str(f.get("property")) and f.get("type") in ("numeric", "binary", "enum"):
            out.append({k: v for k, v in f.items() if k in FIELD_KEYS
                        and (_scalar(v) or k == "values" and isinstance(v, list) and len(v) <= 100 and all(map(_scalar, v)))})
    return out[:60]


def _values(raw: Any) -> dict[str, Any]:
    """Values of a sensor; one level of nesting (e.g. the state of a firmware update)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in list(raw.items())[:100]:
        if _scalar(v):
            out[str(k)[:60]] = v
        elif isinstance(v, dict) and len(v) <= 20 and all(map(_scalar, v.values())):
            out[str(k)[:60]] = v
    return out


def _int(v: Any, lo: int, hi: int) -> int | None:
    return max(lo, min(hi, round(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e9 else None


def _range(v: Any, lo: float, hi: float) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else None


def device_id(pid: str, uid: str) -> str:
    return "dev_" + hashlib.sha256(f"{pid}\n{uid}".encode()).hexdigest()[:8]


def is_light(d: dict[str, Any]) -> bool:
    """A light, or a switch the administrator says controls one."""
    return d["kind"] == "light" or d["kind"] == "plug" and d.get("light") is True


class PluginError(ValueError):
    """Something the administrator should read."""


class PluginDevices:
    def __init__(self, store: Store, reg: Registry) -> None:
        self.store, self.reg = store, reg
        self.status: dict[str, dict[str, Any]] = {}
        self.pairing: dict[str, dict[str, Any]] = {}
        self.lights: dict[str, dict[str, Any]] = {}  # device id -> {on, brightness, temp, online}; not stored, the plugin asks for it
        self.vacuums: dict[str, dict[str, Any]] = {}  # device id -> the last state; not stored, the backend asks for it
        self.tvs: dict[str, dict[str, Any]] = {}  # device id -> the same for televisions
        self.cars: dict[str, dict[str, Any]] = {}  # device id -> the same for cars
        self.gates: dict[str, dict[str, Any]] = {}  # device id -> {state, position, battery, online}; not stored
        self.things: dict[str, dict[str, Any]] = {}  # device id -> what it reports, things.FIELDS
        self.locks: dict[str, dict[str, Any]] = {}  # device id -> {locked, door, battery, online}
        self.asked: dict[str, tuple[str, str | None, float]] = {}  # device id -> (action, who, when): to know who opened a gate
        self.on_change: Callable[[str, str, str | None], None] | None = None  # (key of sensing.Events, value, who)
        self.on_ac: Callable[[str], Awaitable[None]] | None = None
        self.on_sensor: Callable[[str], Awaitable[None]] | None = None
        self.on_sensor_renamed: Callable[[str, str], Awaitable[None]] | None = None
        self.on_motion: Callable[[str, bool], None] | None = None  # (sensor, motion)
        self.on_light: Callable[[str, bool], None] | None = None  # (device id, on)
        self.on_remote: Callable[[str, str, str], None] | None = None  # (device id, key, gesture)
        self.on_ring: Callable[[str], None] | None = None  # (device id of a camera)

        self._events: deque[tuple[Callable[[str], Awaitable[None]], str]] = deque()
        self._runner: asyncio.Task | None = None

    def _event(self, what: Callable[[str], Awaitable[None]] | None, arg: str) -> None:
        """Reactions to a new value run one after another outside of the plugin's reader: they send commands through
        plugins, and the reader has to be free to receive the answer."""
        if what:
            self._events.append((what, arg))
            if not self._runner or self._runner.done():
                self._runner = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while self._events:
            what, arg = self._events.popleft()
            try:
                await what(arg)
            except Exception:
                log.exception("Reakce na %s", arg)

    async def tell(self, pid: str, op: str, arg: Any) -> None:
        if op == "sensors.replace":
            await self._sensors(pid, arg)
        elif op == "sensors.update" and isinstance(arg, dict):
            await self._update(pid, arg.get("name"), arg.get("values"))
        elif op == "acs.update" and isinstance(arg, dict):
            self._ac(pid, arg.get("id"), arg.get("state"))
        elif op == "acs.online" and isinstance(arg, dict):
            ac = self.reg.acs.get(arg.get("id")) if isinstance(arg.get("id"), str) else None
            if ac and ac.plugin == pid:
                ac.online = arg.get("online") is True
        elif op == "plugs.replace":
            self._plugs(pid, arg)
        elif op == "lights.replace":
            self._lights(pid, arg)
        elif op == "lights.update" and isinstance(arg, dict):
            self._light(pid, device_id(pid, f"light:{arg.get('uid')}"), arg.get("values"))
        elif op == "plugs.update" and isinstance(arg, dict):
            self._light(pid, device_id(pid, str(arg.get("uid"))), arg.get("values"))
        elif op in ("gates.replace", "locks.replace"):
            self._doors(pid, op[:4], arg)
        elif op in ("gates.update", "locks.update") and isinstance(arg, dict):
            self._door(pid, op[:4], device_id(pid, f"{op[:4]}:{arg.get('uid')}"), arg.get("values"))
        elif op == "things.replace" and isinstance(arg, dict) and (kind := things.of_plugin(pid, arg.get("kind"))):
            self._things(pid, kind, arg.get("list"))
        elif op == "things.update" and isinstance(arg, dict) and (kind := things.of_plugin(pid, arg.get("kind"))):
            self._thing(pid, kind, device_id(pid, f"{kind}:{arg.get('uid')}"), arg.get("values"))
        elif op == "remotes.replace":
            self._found(pid, "remote", arg, lambda d: {"keys": k} if (k := clean_keys(d.get("keys"))) else
                        {"buttons": [b for b in d["buttons"] if b in BUTTONS]} if isinstance(d.get("buttons"), list) else {})
        elif op == "remotes.press" and isinstance(arg, dict):
            did = device_id(pid, f"remote:{arg.get('uid')}")
            mine = any(d["id"] == did and d["plugin"] == pid for d in self.store.data.get("devices", []))
            key, gesture, old = (arg.get(k) if isinstance(arg.get(k), str) else "" for k in ("key", "gesture", "button"))
            if old in BUTTONS:
                key, gesture = parse(old)
            if mine and self.on_remote and len(key) <= 40 and (key and gesture in GESTURES or gesture == "release"):
                self.on_remote(did, key, gesture)
        elif op == "status" and isinstance(arg, dict):
            self.status[pid] = {"ok": arg.get("ok") is True, "text": _str(arg.get("text"), 200) or ""}
        elif op == "pairing.status" and isinstance(arg, dict):
            until = arg.get("until")
            self._pairing(pid).update(version=_str(arg.get("version"), 40), until=until / 1000 if isinstance(until, (int, float)) else 0,
                                      **{k: _str(arg.get(k), 400) or "" for k in ("busy", "error", "serial")})
        elif op == "pairing.event" and isinstance(arg, dict):
            keys = ("type", "name", "uid", "status", "model", "vendor", "description")
            self._pairing(pid)["events"].appendleft({"ts": time.time(), **{k: _str(arg.get(k), 200) for k in keys}})

    def _pairing(self, pid: str) -> dict[str, Any]:
        return self.pairing.setdefault(pid, {"version": None, "until": 0, "events": deque(maxlen=40)})

    def pairing_view(self, pid: str) -> dict[str, Any]:
        p = self._pairing(pid)
        return {"connected": self.status.get(pid, {}).get("ok", False), "version": p["version"],
                "left": max(0, round(p["until"] - time.time())), "events": list(p["events"]),
                **{k: p.get(k, "") for k in ("busy", "error", "serial")}}

    # --- air conditioners -------------------------------------------------------------------------
    def _ac(self, pid: str, ac_id: Any, state: Any) -> None:
        """The complete state of a unit. What the control relies on has the right type, the rest is only shown."""
        if not isinstance(ac_id, str) or not AC_ID_RE.fullmatch(ac_id) or not isinstance(state, dict):
            return
        if not isinstance(state.get("power"), bool) or not isinstance(state.get("mode"), str) or len(json.dumps(state)) > MAX_AC_STATE:
            return
        for k in ("target", "indoor", "outdoor"):
            if k in state and (isinstance(state[k], bool) or not isinstance(state[k], (int, float))):
                state[k] = None
        for k in ("wifi", "caps"):
            if k in state and not isinstance(state[k], dict):
                del state[k]
        ac = self.reg.acs.get(ac_id)
        if not ac:
            if len(self.reg.acs) >= MAX_DEVICES:
                return
            ac = self.reg.ac(ac_id)
            ac.plugin = pid
        elif ac.plugin != pid:
            return
        ac.state, ac.last_seen = state, time.time()
        if ac.online is None:
            ac.online = True
        self._event(self.on_ac, ac_id)

    # --- sensors -------------------------------------------------------------------------------
    async def _sensors(self, pid: str, raw: Any) -> None:
        """The complete list of the plugin's sensors. A known uid under another name = renamed: values and rooms follow."""
        by_uid = {s.ieee: s.name for s in self.reg.sensors.values() if s.ieee and s.plugin == pid}
        names, renamed, before = set(), [], self._known()
        for d in raw[:MAX_DEVICES] if isinstance(raw, list) else []:
            name, uid = (_str(d.get("name")), _str(d.get("uid"))) if isinstance(d, dict) else (None, None)
            if not name:
                continue
            other = self.reg.sensors.get(name)
            if other and other.plugin != pid:
                log.warning("Čidlo %s už patří pluginu %s, od pluginu %s ho neberu", name, other.plugin, pid)
                continue
            old = by_uid.get(uid) if uid else None
            if old and old != name:
                self.reg.rename_sensor(old, name)
                renamed.append((old, name))
            s = self.reg.sensor(name)
            names.add(name)
            s.plugin, s.ieee = pid, uid
            s.motion = d.get("motion") is True
            s.measures = [k for k in MEASURES if k in d["measures"]] if isinstance(d.get("measures"), list) else []
            if s.motion and "occupancy" not in s.measures:
                s.measures.append("occupancy")
            s.model, s.vendor, s.description = _str(d.get("model")), _str(d.get("vendor")), _str(d.get("description"), 300)
            s.features, s.options, s.option_values = _fields(d.get("features")), _fields(d.get("options")), _values(d.get("option_values"))
        for name in [n for n, s in self.reg.sensors.items() if s.plugin == pid and n not in names]:
            del self.reg.sensors[name]
        if self._known() != before:
            self.reg.save_sensors()
        for old, new in renamed:
            if self.on_sensor_renamed:
                await self.on_sensor_renamed(old, new)

    def _known(self) -> list[tuple[Any, ...]]:
        return sorted((s.name, s.plugin or "", s.ieee or "", s.model or "", s.vendor or "") for s in self.reg.sensors.values())

    async def _update(self, pid: str, name: Any, values: Any) -> None:
        s = self.reg.sensors.get(name) if isinstance(name, str) else None
        if not s or s.plugin != pid:
            return
        values = _values(values)
        s.data.update(values)
        s.last_seen = time.time()
        self.reg.mark_sensors()
        for k in YES_NO:
            if isinstance(values.get(k), bool) and self.on_change:
                self.on_change(f"sensor:{name}:{k}", "1" if values[k] else "0", None)
        if "temperature" in values:
            self._event(self.on_sensor, name)
        if s.motion and isinstance(values.get("occupancy"), bool) and self.on_motion:
            self.on_motion(name, values["occupancy"])

    # --- plugs and lights a plugin finds by itself ------------------------------------------------
    def used(self, did: str, gates: bool = True) -> bool:
        return gates and self.in_gate(did) or any(did in ((r.get("heater") or {}).get("device"), *valves_of(r)) for r in self.store.rooms) \
            or did in (self.store.data.get("alarm") or {}).get("sirens", []) \
            or any(t.get("device") == did for t in self.store.data.get("things", []))

    def in_gate(self, did: str) -> bool:
        """A relay that presses the button of a gate; nobody else may switch it."""
        return any(did in d["relays"].values() for d in self.store.data.get("devices", []) if d.get("relays"))

    def _plugs(self, pid: str, raw: Any) -> None:
        self._found(pid, "plug", raw, lambda d: {"auto_off": False})

    def _lights(self, pid: str, raw: Any) -> None:
        def info(d: dict[str, Any]) -> dict[str, Any]:
            t = d.get("temp") if isinstance(d.get("temp"), dict) else {}
            lo, hi = _int(t.get("min"), *WHITE), _int(t.get("max"), *WHITE)
            return {"brightness": d.get("brightness") is True, "temp": [lo, hi] if lo and hi and lo < hi else None}
        self._found(pid, "light", raw, info)
        known = {d["id"] for d in self.store.data["devices"]}
        self.lights = {k: v for k, v in self.lights.items() if k in known}

    def _found(self, pid: str, kind: str, raw: Any, info: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        """The complete list of the plugin's devices of one kind."""
        devices = self.store.data.setdefault("devices", [])
        found = {}
        for d in raw[:MAX_DEVICES] if isinstance(raw, list) else []:
            uid = _str(d.get("uid")) if isinstance(d, dict) else None
            if uid:
                found[device_id(pid, uid if kind == "plug" else f"{kind}:{uid}")] = (
                    uid, _str(d.get("name"), 60) or uid, {"model": _str(d.get("model"), 60) or "", **info(d)})
        before = [dict(d) for d in devices]
        for did, (uid, name, about) in found.items():
            d = next((x for x in devices if x["id"] == did), None)
            if not d:
                d = {"id": did, "plugin": pid, "kind": kind, "auto": True}
                devices.append(d)
            d.update(name=name, config={"uid": uid}, info=about)
        # one that disappeared stays while a room uses it (the room then shows the error)
        devices[:] = [d for d in devices if d["plugin"] != pid or d["kind"] != kind or not d.get("auto")
                      or d["id"] in found or self.used(d["id"])]
        if devices != before:
            self.store.save()

    # --- lights --------------------------------------------------------------------------------
    def _light(self, pid: str, did: str, values: Any) -> None:
        """What a light or a switch reports."""
        if not isinstance(values, dict) or not any(d["id"] == did and d["plugin"] == pid for d in self.store.data.get("devices", [])):
            return
        st = self.lights.setdefault(did, {})
        for k in ("on", "online"):
            if isinstance(values.get(k), bool):
                st[k] = values[k]
        for k, (lo, hi) in (("brightness", (1, 100)), ("temp", WHITE), ("battery", (0, 100))):
            v = _int(values.get(k), lo, hi)
            if v is not None:
                st[k] = v
        if isinstance(values.get("on"), bool) and self.on_light:
            self.on_light(did, values["on"])

    def light(self, d: dict[str, Any]) -> dict[str, Any]:
        """A light for the UI. What it can do is found by the plugin; the administrator's own choice wins."""
        info, own, st = d.get("info") or {}, d.get("can") or {}, self.lights.get(d["id"], {})
        lo, hi = info.get("temp") or WHITE_DEFAULT
        return {"id": d["id"], "plugin": d["plugin"], "uid": d["config"].get("uid"), "name": d["name"], "model": info.get("model") or "",
                "plug": d["kind"] == "plug",
                "on": st.get("on"), "brightness": st.get("brightness"), "temp": st.get("temp"), "online": st.get("online", True),
                "can": {"brightness": own.get("brightness", bool(info.get("brightness"))), "temp": own.get("temp", bool(info.get("temp")))},
                "temp_min": lo, "temp_max": hi}

    def light_tile(self, t: dict[str, Any]) -> dict[str, Any]:
        """Lights joined under one tile look like one light: on when any is on, the values are the average of those that are on."""
        by_id = {d["id"]: d for d in self.store.data.get("devices", []) if is_light(d)}
        lights = [self.light(by_id[i]) for i in t["lights"] if i in by_id]
        up = [x for x in lights if x["online"]]
        lit = [x for x in up if x["on"]]

        def avg(k: str) -> int | None:
            v = [x[k] for x in lit or up if x["can"][k] and x[k] is not None]
            return round(sum(v) / len(v)) if v else None
        white = [x for x in lights if x["can"]["temp"]]
        remotes = {d["id"] for d in self.store.data.get("devices", []) if d["kind"] == "remote"}
        return {"id": t["id"], "name": t["name"], "icon": t.get("icon", ""), "show": t.get("show", "text"),
                "lights": lights, "online": bool(up),
                "motion": t.get("motion"), "schedule": t.get("schedule") or [],
                "remotes": [i for i in t.get("remotes", []) if i in remotes],
                "on": bool(lit) if any(x["on"] is not None for x in up) else None, "brightness": avg("brightness"), "temp": avg("temp"),
                "can": {k: any(x["can"][k] for x in lights) for k in ("brightness", "temp")},
                "temp_min": min((x["temp_min"] for x in white), default=WHITE_DEFAULT[0]),
                "temp_max": max((x["temp_max"] for x in white), default=WHITE_DEFAULT[1])}

    def twin(self, d: dict[str, Any]) -> str | None:
        """Blinds of Zigbee are also offered as a gate: many a gate is moved by a module sold for blinds. Id of the other one."""
        kind = {"cover": "gate", "gate": "cover"}.get(d["kind"])
        other = device_id(d["plugin"], f"{kind}:{d['config'].get('uid')}") if kind and d.get("auto") else None
        return other if any(x["id"] == other for x in self.store.data.get("devices", [])) else None

    def spare(self, d: dict[str, Any]) -> bool:
        """The other one is used, or this is a gate nobody has made a tile of: the device is offered only once."""
        other = self.twin(d)
        if not other:
            return False
        blinds = {t.get("device") for t in self.store.data.get("things", [])}
        if d["kind"] == "cover":
            return d["id"] not in blinds and any(x["id"] == other and x.get("tile") is True for x in self.store.data["devices"])
        return d.get("tile") is not True and other in blinds

    # --- gates and locks -------------------------------------------------------------------------
    def _doors(self, pid: str, kind: str, raw: Any) -> None:
        self._found(pid, kind, raw, lambda d: {"garage": d.get("garage") is True, "stop": d.get("stop") is True} if kind == "gate" else {})
        known = {d["id"] for d in self.store.data["devices"]}
        for states in (self.gates, self.locks):
            for did in [k for k in states if k not in known]:
                del states[did]

    def _door(self, pid: str, kind: str, did: str, values: Any) -> None:
        """What a gate or a lock reports. "opening" and "closing" are also set by ourselves when it is told to go."""
        if not isinstance(values, dict) or not any(d["id"] == did and d["plugin"] == pid for d in self.store.data.get("devices", [])):
            return
        st = (self.gates if kind == "gate" else self.locks).setdefault(did, {})
        if isinstance(values.get("online"), bool):
            st["online"] = values["online"]
        if values.get("battery") is not None:
            st["battery"] = _int(values["battery"], 0, 100)
        if kind == "gate":
            if values.get("position") is not None:
                st["position"] = _int(values["position"], 0, 100)
            if values.get("state") in GATE_STATES:
                self.gate_state(did, values["state"])
        else:
            if isinstance(values.get("door"), bool):
                st["door"] = values["door"]
            if isinstance(values.get("locked"), bool):
                st["locked"] = values["locked"]
                now = ("locked", "lock") if values["locked"] else ("unlocked", "unlock")
                self._happened(did, f"lock:{did}", *now)

    def gate_state(self, did: str, state: str) -> None:
        st = self.gates.setdefault(did, {})
        st.update(state=state, at=time.time())
        self._happened(did, f"gate:{did}", "closed" if state == "closed" else "open", "close" if state in ("closed", "closing") else "open")

    def _happened(self, did: str, key: str, value: str, action: str) -> None:
        what, who, when = self.asked.get(did, ("", None, 0.0))
        if self.on_change:
            self.on_change(key, value, who if what == action and time.time() - when < 2 * MOVING else None)

    def door_view(self, d: dict[str, Any], user: str | None, is_admin: bool) -> dict[str, Any]:
        info, gate = d.get("info") or {}, d["kind"] == "gate"
        st = (self.gates if gate else self.locks).get(d["id"], {})
        out = {"id": d["id"], "name": d.get("label") or d["name"], "model": info.get("model") or "", "icon": d.get("icon", ""),
               "show": d.get("show", "text"), "tile": d.get("tile") is True, "online": st.get("online", True), "battery": st.get("battery"),
               "may": is_admin or user in d.get("allowed", []), "verify": d.get("verify", [])}
        if is_admin:
            if d.get("relays"):
                out |= {k: d[k] for k in ("relays", "sensor", "time")}
        if not gate:
            return {**out, "locked": st.get("locked"), "door": st.get("door")}
        state = st.get("state")
        if state in ("opening", "closing") and time.time() - st.get("at", 0) > MOVING and not d.get("relays"):
            state = "stopped"
        return {**out, "state": state, "position": st.get("position"),
                **{k: info.get(k) is True for k in ("garage", "stop")}}

    # --- blinds, garden, appliances: see things.py ----------------------------------------------------
    def _things(self, pid: str, kind: str, raw: Any) -> None:
        def can(d: dict[str, Any]) -> dict[str, Any]:
            own = d.get("can")
            lim = {k: _range(d.get(k), *v) for k, v in VALVE.items()} if kind == "valve" else {}
            return {"can": [a for a in things.actions(kind) if not isinstance(own, list) or a in own], **lim}
        self._found(pid, kind, raw, can)
        known = {d["id"] for d in self.store.data["devices"]}
        self.things = {k: v for k, v in self.things.items() if k in known}

    def _thing(self, pid: str, kind: str, did: str, values: Any) -> None:
        if any(d["id"] == did and d["plugin"] == pid for d in self.store.data.get("devices", [])):
            self.things.get(did, {}).pop("ring", None)  # said by the plugin itself: every time it is a new ring
            self.thing_state(did, {"online": True, **things.clean(kind, values)})

    def thing_state(self, did: str, values: dict[str, Any]) -> None:
        st = self.things.setdefault(did, {})
        if values.get("online") is not False:
            st["ts"] = time.time()
        if "state" in values and values["state"] != st.get("state"):
            st["at"] = time.time()
        if "values" in values:  # of a tile described by a plugin
            values = {**values, "values": {**(st.get("values") or {}), **values["values"]}}
        if values.get("ring") is True and st.get("ring") is not True and self.on_ring:
            self.on_ring(did)
        st.update(values)

    # --- vacuum cleaners -------------------------------------------------------------------------
    @staticmethod
    def vacuum_state(raw: Any) -> dict[str, Any]:
        """Only the agreed answer goes on; anything else is the plugin's mistake."""
        if not isinstance(raw, dict) or raw.get("state") not in VACUUM_STATES:
            raise PluginError("plugin nevrátil stav vysavače")
        def levels(k: str) -> list[dict[str, Any]]:
            v = [{"value": _str(x.get("value"), 20), "name": _str(x.get("name"), 30)}
                 for x in (raw.get(k) if isinstance(raw.get(k), list) else [])[:10] if isinstance(x, dict)]
            return [x for x in v if x["value"] and x["name"]]
        return {"state": raw["state"], "text": _str(raw.get("text"), 80) or "", "error": _str(raw.get("error"), 200),
                "battery": _int(raw.get("battery"), 0, 100), "suction": _str(raw.get("suction"), 20),
                "suctions": levels("suctions"), "mop": _str(raw.get("mop"), 20), "mops": levels("mops")}

    def vacuum(self, did: str, raw: Any) -> None:
        self.vacuums[did] = {**self.vacuum_state(raw), "online": True, "lost": 0}

    def vacuum_lost(self, did: str) -> bool:
        """True when it has just become unavailable (to be logged once)."""
        v = self.vacuums.setdefault(did, {"online": None, "lost": 0})
        v["lost"] += 1
        gone = v["lost"] >= LOST_AFTER and v["online"] is not False
        if gone:
            v["online"] = False
        return gone

    def vacuum_view(self, d: dict[str, Any]) -> dict[str, Any]:
        v = self.vacuums.get(d["id"], {})
        return {"id": d["id"], "name": d["name"], "model": (d.get("info") or {}).get("model") or "",
                "icon": d.get("icon", ""), "show": d.get("show", "text"),
                "address": bool(d["config"].get("host")), "online": v.get("online"),
                **{k: v.get(k) for k in ("state", "text", "error", "battery", "suction", "mop")},
                "suctions": v.get("suctions") or [], "mops": v.get("mops") or [], "schedule": d.get("schedule") or []}

    # --- televisions -------------------------------------------------------------------------------
    @staticmethod
    def tv_state(raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict) or not isinstance(raw.get("on"), bool):
            raise PluginError("plugin nevrátil stav televize")
        return {"on": raw["on"], "typed": _str(raw.get("typed"), 500) or ""}

    def tv(self, did: str, raw: Any) -> None:
        self.tvs[did] = {**self.tv_state(raw), "online": True, "lost": 0, "error": None}

    def tv_lost(self, did: str, why: str) -> bool:
        return self._gone(self.tvs, did, why)

    @staticmethod
    def _gone(states: dict[str, dict[str, Any]], did: str, why: str) -> bool:
        """True when it has just become unavailable (to be logged once)."""
        v = states.setdefault(did, {"online": None, "lost": 0})
        v["lost"] += 1
        v["error"] = why
        gone = v["lost"] >= LOST_AFTER and v["online"] is not False
        if gone:
            v["online"] = False
        return gone

    def tv_view(self, d: dict[str, Any]) -> dict[str, Any]:
        v = self.tvs.get(d["id"], {})
        return {"id": d["id"], "name": d["name"], "model": (d.get("info") or {}).get("model") or "", "icon": d.get("icon", ""),
                "show": d.get("show", "text"), "online": v.get("online"), "on": v.get("on"), "typed": v.get("typed", ""),
                "error": v.get("error") if v.get("online") is False else None}

    # --- cars ------------------------------------------------------------------------------------
    @staticmethod
    def car_state(raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise PluginError("plugin nevrátil stav auta")

        def when(k: str) -> float | None:  # ms -> s
            v = raw.get(k)
            return v / 1000 if isinstance(v, (int, float)) and not isinstance(v, bool) and 1e12 < v < 1e13 else None
        out: dict[str, Any] = {k: raw[k] if isinstance(raw.get(k), bool) else None for k in ("locked", "lights", "moving", "vent")}
        opened = raw.get("open")
        out["open"] = [x for x in (_str(v, 30) for v in opened[:12]) if x] if isinstance(opened, list) else None
        out |= {"fuel": _int(raw.get("fuel"), 0, 100), "battery": _int(raw.get("battery"), 0, 100),
                "range": _int(raw.get("range"), 0, 5000), "mileage": _int(raw.get("mileage"), 0, 10_000_000),
                "time": when("time"), "expires": when("expires"), "position": None}
        p = raw.get("position")
        if isinstance(p, dict):
            lat, lon = p.get("lat"), p.get("lon")
            if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lat, lon)) and abs(lat) <= 90 and abs(lon) <= 180:
                out["position"] = {"lat": lat, "lon": lon, "address": _str(p.get("address"), 200) or ""}
        return out

    def car(self, did: str, raw: Any) -> None:
        self.cars[did] = {**self.car_state(raw), "online": True, "lost": 0, "error": None}

    def car_lost(self, did: str, why: str) -> bool:
        return self._gone(self.cars, did, why)

    def car_view(self, d: dict[str, Any], admin: bool = False) -> dict[str, Any]:
        """The last known values stay when the car is unavailable; where it stands is only for the administrator."""
        v = self.cars.get(d["id"], {})
        exp = v.get("expires")
        return {"id": d["id"], "name": d["name"], "model": (d.get("info") or {}).get("model") or "", "icon": d.get("icon", ""),
                "show": d.get("show", "text"), "online": v.get("online"), "error": v.get("error"),
                **{k: v.get(k) for k in ("locked", "lights", "moving", "vent", "open", "fuel", "battery", "range", "mileage", "time")},
                "closed": None if v.get("open") is None else not v["open"],
                # before the names are translated: which of them are windows
                "windows": None if v.get("open") is None else [i for i, x in enumerate(v["open"]) if "okn" in x.lower()],
                "key_days": max(0, int((exp - time.time()) // 86400)) if exp else None,
                "position": v.get("position") if admin else None}

    def forget(self, pid: str) -> None:
        self.status.pop(pid, None)
        self.pairing.pop(pid, None)
        for name in [n for n, s in self.reg.sensors.items() if s.plugin == pid]:
            del self.reg.sensors[name]
        for ac_id in [k for k, a in self.reg.acs.items() if a.plugin == pid]:
            del self.reg.acs[ac_id]
        self.reg.save_sensors()
