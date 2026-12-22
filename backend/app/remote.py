"""Someone used the air conditioner's own remote (or the module's web page).

The infrared remote talks to the unit directly, so the backend sees only the result: the unit reports a change that no
command of ours explains. RemoteWatch tells such changes from the effects of our own commands; what happens then is in
RoomControl.remote_used (control.py) and Scheduler.tick (automation.py)."""
from __future__ import annotations

import time
from collections import deque
from typing import Any

KEYS = ("power", "mode", "target", "fan", "swing", "preset")
SOFT = 120        # s: a value equal to one we asked for this recently is our own
HARD = 20         # s: after a power/mode/preset command of ours, any change is its side effect
BOOT = 60         # s: a module that has just started may still report defaults instead of the unit's state
DEFAULT_HOURS = 4  # h until switching off in a room without a plan
MAX_HOURS = 24


def off_hours(data: dict[str, Any], ac_id: str) -> int:
    """Hours after which a room without a plan is switched off again after the remote was used; 0 = never."""
    v = ((data.get("ac_settings") or {}).get(ac_id) or {}).get("remote_hours")
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= MAX_HOURS else DEFAULT_HOURS


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class RemoteWatch:
    def __init__(self) -> None:
        self.prev: dict[str, dict[str, Any]] = {}          # ac -> last good state
        self.cmds: dict[str, deque[tuple[float, dict[str, Any]]]] = {}
        self.last_target: dict[str, float] = {}

    def sent(self, ac_id: str, cmd: dict[str, Any]) -> None:
        """A command of the backend is going to the unit."""
        self.cmds.setdefault(ac_id, deque(maxlen=20)).append((time.time(), dict(cmd)))
        if _num(cmd.get("target")):
            self.last_target[ac_id] = float(cmd["target"])

    def observe(self, ac_id: str, state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """(changes made by someone else, state before them); no changes = ({}, …)."""
        up = state.get("uptime")
        prev = self.prev.get(ac_id)
        if _num(up) and (up < BOOT or (prev and _num(prev.get("uptime")) and up < prev["uptime"])):
            self.prev.pop(ac_id, None)  # the module restarted: compare only with what it reports from now on
            prev = None
            if up < BOOT:
                return {}, {}
        if state.get("link") is False:
            return {}, {}  # no contact with the unit, the values are old
        self.prev[ac_id] = {k: state.get(k) for k in (*KEYS, "uptime")}
        if not prev:
            return {}, {}
        diff = {k: state.get(k) for k in KEYS if state.get(k) is not None and prev.get(k) is not None and state[k] != prev[k]}
        if not diff or (not state.get("power") and not prev.get("power")):
            return {}, prev  # nothing, or settings of a unit that is off
        now = time.time()
        # everything that comes along with our own switching or mode change is ours, too
        if any(k in diff and self._ours(ac_id, k, diff[k], now) for k in ("power", "mode")):
            return {}, prev
        diff = {k: v for k, v in diff.items() if not self._ours(ac_id, k, v, now)}
        if "power" not in diff and "mode" not in diff:
            if state.get("preset") in (None, "none") and prev.get("preset") not in (None, "none"):
                return {}, prev  # turbo and others end by themselves and take the fan or the target along
            if set(diff) == {"target"} and state.get("preset") == "sleep" and abs(float(diff["target"]) - float(prev["target"])) <= 1:
                return {}, prev  # sleep shifts the target by itself
        return diff, prev

    def _ours(self, ac_id: str, key: str, value: Any, now: float) -> bool:
        if key == "target" and self.last_target.get(ac_id) == value:
            return True
        for ts, c in reversed(self.cmds.get(ac_id, ())):
            if now - ts > SOFT:
                break
            if key in c and c[key] == value:
                return True
            if key == "power" and value and c.get("mode"):
                return True
            if key == "mode" and "power" in c and (c["power"] or value == "off"):
                return True
            if key == "target" and _num(c.get("target")) and (c["target"] < value <= 18 or c["target"] > value >= 28):
                return True  # the unit's own limit
            if now - ts <= HARD and any(k in c for k in ("power", "mode", "preset")):
                return True
        return False
