"""What plugins tell about their devices: air conditioners, sensors, plugs found by themselves, pairing and their own condition.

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

from .registry import Registry
from .store import Store

log = logging.getLogger("plugins")
MAX_DEVICES = 500
MAX_AC_STATE = 16 * 1024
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


def device_id(pid: str, uid: str) -> str:
    return "dev_" + hashlib.sha256(f"{pid}\n{uid}".encode()).hexdigest()[:8]


class PluginDevices:
    def __init__(self, store: Store, reg: Registry) -> None:
        self.store, self.reg = store, reg
        self.status: dict[str, dict[str, Any]] = {}
        self.pairing: dict[str, dict[str, Any]] = {}
        self.on_ac: Callable[[str], Awaitable[None]] | None = None
        self.on_sensor: Callable[[str], Awaitable[None]] | None = None
        self.on_sensor_renamed: Callable[[str, str], Awaitable[None]] | None = None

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
        elif op == "status" and isinstance(arg, dict):
            self.status[pid] = {"ok": arg.get("ok") is True, "text": _str(arg.get("text"), 200) or ""}
        elif op == "pairing.status" and isinstance(arg, dict):
            until = arg.get("until")
            self._pairing(pid).update(version=_str(arg.get("version"), 40), until=until / 1000 if isinstance(until, (int, float)) else 0)
        elif op == "pairing.event" and isinstance(arg, dict):
            keys = ("type", "name", "uid", "status", "model", "vendor", "description")
            self._pairing(pid)["events"].appendleft({"ts": time.time(), **{k: _str(arg.get(k), 200) for k in keys}})

    def _pairing(self, pid: str) -> dict[str, Any]:
        return self.pairing.setdefault(pid, {"version": None, "until": 0, "events": deque(maxlen=40)})

    def pairing_view(self, pid: str) -> dict[str, Any]:
        p = self._pairing(pid)
        return {"connected": self.status.get(pid, {}).get("ok", False), "version": p["version"],
                "left": max(0, round(p["until"] - time.time())), "events": list(p["events"])}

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
        if "temperature" in values:
            self._event(self.on_sensor, name)

    # --- plugs a plugin finds by itself -----------------------------------------------------------
    def used(self, did: str) -> bool:
        return any((r.get("heater") or {}).get("device") == did for r in self.store.rooms)

    def _plugs(self, pid: str, raw: Any) -> None:
        devices = self.store.data.setdefault("devices", [])
        found = {}
        for d in raw[:MAX_DEVICES] if isinstance(raw, list) else []:
            uid = _str(d.get("uid")) if isinstance(d, dict) else None
            if uid:
                found[device_id(pid, uid)] = (uid, _str(d.get("name"), 60) or uid, _str(d.get("model"), 60) or "")
        before = [dict(d) for d in devices]
        for did, (uid, name, model) in found.items():
            d = next((x for x in devices if x["id"] == did), None)
            if not d:
                d = {"id": did, "plugin": pid, "kind": "plug", "auto": True}
                devices.append(d)
            d.update(name=name, config={"uid": uid}, info={"model": model, "auto_off": False})
        # one that disappeared stays while a room uses it (the room then shows the error)
        devices[:] = [d for d in devices if d["plugin"] != pid or not d.get("auto") or d["id"] in found or self.used(d["id"])]
        if devices != before:
            self.store.save()

    def forget(self, pid: str) -> None:
        self.status.pop(pid, None)
        self.pairing.pop(pid, None)
        for name in [n for n, s in self.reg.sensors.items() if s.plugin == pid]:
            del self.reg.sensors[name]
        for ac_id in [k for k, a in self.reg.acs.items() if a.plugin == pid]:
            del self.reg.acs[ac_id]
        self.reg.save_sensors()
