"""Radiator valves of a room and which source of heat comes first.

room["heater"] = {device: a plug with a heater or None, valves: [devices of the kind "valve"], enabled}: one switch for both
room["sources"] = [{k: "valves" | "plug" | "ac", help}], the first one heats; the others only when somebody turns them on, and with
    "help" also when the first one is not enough: more than HELP_MISS is missing and the room has not got warmer for HELP_AFTER
room["helping"] = {at, ac}: they help now; ac = the air conditioner was turned on for it and is to be turned off again
room["temp_from"] = "valves" | "ac" | None: where the temperature comes from in a room without a sensor

A valve is only told a temperature, it opens and closes by itself. It sits on a hot radiator and measures more than there is in
the room, so with a sensor in the room it gets its own reading plus what is missing in the room. A valve that is not to heat
gets FROST, never "off": the radiator must not freeze."""
from __future__ import annotations

import logging
import math
import time
from typing import Any

log = logging.getLogger("heating")

SOURCES = ("valves", "ac", "plug")
FROST = 7.0
HYST = 0.2
SHIFT = (-3.0, 8.0)      # °C a valve may be told less or more than is wanted in the room
RESEND = 600             # s between two small corrections, a valve runs on batteries
BIG = 1.5                # °C, this one does not wait
RETRY_MAX = 7200         # s between attempts when a valve does not confirm what it was told
KNOB_MIN = 12.0          # °C: less than this was not set by a person (an open window, frost protection)
HEARD = 3 * 3600         # s without a word, then a valve does not count any more
HELP_MISS, HELP_AFTER, HELP_RISE = 1.0, 1800, 0.3
AC_CONFIRM = 60          # s for the air conditioner to report that it is on


def valves_of(room: dict[str, Any]) -> list[str]:
    return list((room.get("heater") or {}).get("valves") or [])


def sources(room: dict[str, Any]) -> list[dict[str, Any]]:
    """What the room can be heated by, in the order of the user; the first one never "helps"."""
    h = room.get("heater") or {}
    have = {"valves": bool(h.get("valves")), "ac": bool(room.get("ac")), "plug": bool(h.get("device"))}
    saved = {s["k"]: bool(s.get("help")) for s in room.get("sources") or []}
    order = [k for k in saved if have.get(k)] + [k for k in SOURCES if have[k] and k not in saved]
    return [{"k": k, "help": n > 0 and saved.get(k, False)} for n, k in enumerate(order)]


def clean_sources(raw: Any) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for s in raw if isinstance(raw, list) else []:
        if isinstance(s, dict) and s.get("k") in SOURCES:
            out.setdefault(s["k"], {"k": s["k"], "help": s.get("help") is True})
    return list(out.values())


def warm(room: dict[str, Any]) -> str | None:
    """What the switch "heating" of the room turns on."""
    return next((s["k"] for s in sources(room) if s["k"] != "ac"), None)


def heater_first(room: dict[str, Any]) -> bool:
    """Heating comes before the air conditioner when the whole room is turned on."""
    return bool(warm(room)) and (not room.get("ac") or bool(room.get("sources")) and sources(room)[0]["k"] != "ac")


def rounded(t: float, step: float) -> float:
    return round(math.floor(t / step + 0.5) * step, 2)


class Heating:
    def __init__(self, control: Any, sink: Any) -> None:
        self.c, self.sink = control, sink       # RoomControl, PluginDevices
        self.sent: dict[str, dict[str, Any]] = {}   # valve -> {t, d, at, ok, tries, error}
        self.watch: dict[str, dict[str, float]] = {}  # room -> {at, temp}: since when it is not getting warmer

    # --- what the valves say ----------------------------------------------------------------------
    def reports(self, did: str) -> dict[str, Any] | None:
        """The last values of a valve; None = nothing for so long that they say nothing."""
        v = self.sink.things.get(did) if self.sink else None
        return v if v and v.get("online") is not False and time.time() - v.get("ts", 0) < HEARD else None

    def temp(self, room: dict[str, Any]) -> float | None:
        t = [v["temp"] for d in valves_of(room) if (v := self.reports(d)) and v.get("temp") is not None]
        return round(sum(t) / len(t), 1) if t else None

    def wants(self, did: str) -> bool | None:
        """Does the valve want heat?"""
        v = self.reports(did)
        if not v:
            return None
        if v.get("heats") is not None:
            return v["heats"]
        if v.get("position") is not None:
            return v["position"] > 5
        if v.get("temp") is None or v.get("target") is None:
            return None
        return v["target"] >= v["temp"] + HYST

    @staticmethod
    def _any(each: list[bool | None]) -> bool | None:
        return True if True in each else False if False in each else None

    def demand(self) -> dict[str, Any] | None:
        """For automations (a boiler): does any valve of the house want heat? None = there are no valves in rooms."""
        mine = [d for r in self.c.store.rooms for d in valves_of(r)]
        return {"wants": self._any([self.wants(d) for d in mine])} if mine else None

    def heats(self, room: dict[str, Any]) -> bool | None:
        """Is the room being heated now by its valves or the plug?"""
        h, each = room.get("heater") or {}, []
        if h.get("device"):
            each.append(self.c.heater.get(room["id"], {}).get("on"))
        if "valves" in self.active(room):
            each += [self.wants(d) for d in h["valves"]]
        elif h.get("valves"):
            each.append(False)
        return self._any(each)

    def view(self, room: dict[str, Any]) -> dict[str, Any]:
        """Added to the state of the heater in the room."""
        out: dict[str, Any] = {"on": self.heats(room)}
        if valves_of(room):
            out["valves"] = []
            for did in valves_of(room):
                v, d, s = self.reports(did), self.c.plugs.device(did) if self.c.plugs else None, self.sent.get(did) or {}
                out["valves"].append({"id": did, "name": (d or {}).get("name") or "neznámá", "online": bool(v), "wants": self.wants(did),
                                      **{k: (v or {}).get(k) for k in ("temp", "target", "position", "battery")}})
                if s.get("error"):
                    out["error"] = s["error"]
        if room.get("helping"):
            out["helping"] = self.helpers(room)
        return out

    # --- who heats ----------------------------------------------------------------------------------
    def main(self, room: dict[str, Any]) -> str | None:
        """What is heating the room because somebody (or a plan) wanted it."""
        if (room.get("heater") or {}).get("enabled") and warm(room):
            return warm(room)
        ac = self.c.ac_of(room)
        mine = not (room.get("helping") or {}).get("ac")
        on = ac and ac.state.get("power") and ac.state.get("mode") == "heat"
        return "ac" if mine and (on or self.c.idle(room)) else None

    def helpers(self, room: dict[str, Any]) -> list[str]:
        m = self.main(room)
        return [s["k"] for s in sources(room) if s["help"] and s["k"] != m] if m else []

    def active(self, room: dict[str, Any]) -> set[str]:
        """Which of the valves and the plug keep the wanted temperature."""
        on = {warm(room)} if (room.get("heater") or {}).get("enabled") else set()
        return (on | set(self.helpers(room)) if room.get("helping") else on) - {"ac", None}

    async def tick_help(self, room: dict[str, Any]) -> None:
        h, helpers = room.get("helping"), self.helpers(room)
        r, d, now = self.c.room_temp(room), self.c.effective_target(room, True), time.time()
        if not helpers or d is None:
            self.watch.pop(room["id"], None)
            if h:
                await self.end(room)
            return
        if r is None:
            self.watch.pop(room["id"], None)
            if h and now - self.c.started > 300:  # after a start the sensor may not have said anything yet
                await self.end(room)
            return
        if h:
            ac = self.c.ac_of(room)
            if h.get("ac") and ac and now - h["at"] > AC_CONFIRM and not self.c.idle(room) and \
                    (not ac.state.get("power") or ac.state.get("mode") != "heat"):
                h["ac"] = False  # somebody has turned it off or to another mode, so it is his now
                self.c.store.save()
            if r >= d:
                await self.end(room)
            return
        w = self.watch.get(room["id"])
        if d - r <= HELP_MISS:
            self.watch.pop(room["id"], None)
        elif not w or r - w["temp"] >= HELP_RISE:
            self.watch[room["id"]] = {"at": now, "temp": r}
        elif now - w["at"] >= HELP_AFTER:
            await self.start(room, helpers, r, d)

    async def start(self, room: dict[str, Any], helpers: list[str], r: float, d: float) -> None:
        ac, mine = self.c.ac_of(room) if "ac" in helpers else None, False
        if ac and not ac.state.get("power"):
            await self.c.units.send(room["ac"], {"power": True, "mode": "heat", "target": self.c.clamp(ac, d, "heat")})
            mine = True
        elif helpers == ["ac"]:
            return  # it cannot be reached, or it is on already
        room["helping"] = {"at": time.time(), "ac": mine}
        self.watch.pop(room["id"], None)
        self.c.store.save()
        log.info("%s: místnost %.1f °C, chci %.1f °C, neotepluje se -> přitápí i další zdroj", room["name"], r, d)

    async def end(self, room: dict[str, Any]) -> None:
        if room["helping"].get("ac") and room.get("ac"):
            self.c.idle_end(room)
            await self.c.units.send(room["ac"], {"power": False})
        room.pop("helping", None)
        self.c.store.save()
        log.info("%s: další zdroj tepla už nepřitápí", room["name"])

    def commanded(self, room: dict[str, Any], cmd: dict[str, Any]) -> dict[str, Any]:
        """Somebody (or a plan) decides what heats: the help is over, and with it the air conditioner it has turned on."""
        h = room.get("helping")
        if not any(cmd.get(k) is not None for k in ("power", "mode", "heater")):
            return cmd
        self.watch.pop(room["id"], None)
        if h:
            room.pop("helping")
            self.c.store.save()
            if h.get("ac") and cmd.get("power") is None and cmd.get("mode") is None:
                return {**cmd, "power": False}
        return cmd

    # --- valves -------------------------------------------------------------------------------------
    def wanted(self, room: dict[str, Any], did: str, info: dict[str, Any], d: float | None) -> float:
        """The temperature a valve is to be told."""
        v, step = self.reports(did) or {}, info.get("step") or 0.5
        if d is None:
            t = FROST
        else:
            r, own, t = self.c.room_temp(room) if room.get("sensor") or room.get("temp_from") == "ac" else None, v.get("temp"), d
            if r is not None and own is not None:
                t = rounded(d + max(SHIFT[0], min(SHIFT[1], own - r)), step)
                if d - r >= HYST and t <= own:
                    t = rounded(own, step) + step
                elif r - d >= HYST and t >= own:
                    t = rounded(own, step) - step
        return max(info.get("min") or 5.0, min(info.get("max") or 30.0, rounded(t, step)))

    async def tick_valves(self, room: dict[str, Any], force: bool = False) -> None:
        on = "valves" in self.active(room)
        for did in valves_of(room):
            dev = self.c.plugs.device(did) if self.c.plugs else None
            if not dev:
                self.sent[did] = {"error": "hlavice už neexistuje"}
                continue
            d = self.c.effective_target(room, True) if on else None
            s = self.sent.setdefault(did, {})
            if "t" not in s:
                s.update(t=None, d=None, at=0.0, ok=False, tries=0, error=None)
            try:
                await self._valve(room, dev, d, s, force)
            except Exception as e:
                s.update(at=time.time(), ok=False, error=str(e) or type(e).__name__, tries=s["tries"] + 1)
                log.warning("%s: hlavice %s: %s", room["name"], dev["name"], e)

    async def _valve(self, room: dict[str, Any], dev: dict[str, Any], d: float | None, s: dict[str, Any], force: bool) -> None:
        did, now = dev["id"], time.time()
        cur = (self.reports(did) or {}).get("target")
        if cur is not None and s["t"] is not None:
            if abs(cur - s["t"]) < 0.3:
                s.update(ok=True, tries=0, error=None)
            elif s["ok"] and not force:  # it kept what it was told and now it is different: turned by hand
                if d is None:
                    return  # the heating is off here, a radiator opened by hand is left alone
                if cur >= KNOB_MIN and d == room.get("target"):
                    room["target"] = d = max(16.0, min(30.0, math.floor((d + cur - s["t"]) * 2 + 0.5) / 2))
                    self.c.store.save()
                    log.info("%s: na hlavici %s nastaveno ručně, chci %.1f °C", room["name"], dev["name"], d)
                    s.update(t=cur, d=d, at=now)
                else:
                    s.update(ok=False, at=now, tries=1)
        want = self.wanted(room, did, dev.get("info") or {}, d)
        if s["t"] is None and cur is not None and abs(cur - want) < 0.3:
            s.update(t=cur, d=d, at=now, ok=True)  # after a start of the backend
        same = s["t"] is not None and abs(want - s["t"]) < 0.3
        if same and s["ok"]:
            s["d"] = d
            return
        if not force:
            wait = 60 * 2 ** s["tries"] if s["error"] else RESEND * 2 ** s["tries"] if same \
                else RESEND if s["d"] == d and s["t"] is not None and abs(want - s["t"]) < BIG else 0
            if now - s["at"] < min(wait, RETRY_MAX):
                return
        await self.c.plugs.set_thing(dev, "target", want)
        s.update(t=want, d=d, at=now, ok=False, tries=s["tries"] + 1 if same else 0, error=None)
