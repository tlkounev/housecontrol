"""Gates made of relays, and buttons for gates and locks.

Many motors have only terminals for a button that opens and another that closes. Any two switches a plugin knows (two channels of one
Zigbee relay, two plugs of another make …) can press them: the relay is switched on for a moment and off again. A contact sensor says
whether the gate is closed; without it the gate is believed to have arrived after its time.

Such a gate is a device like the others, {"plugin": "", "kind": "gate", "relays": {"open", "close", "stop"}, "sensor", "time"}.
Every gate and lock can have "buttons": [{"remote", "button", "action"}]; only an administrator sets them, in contrast to scenes, which
never open anything."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .plugin_devices import BUTTONS, PluginDevices, PluginError
from .plugins import Plugins
from .store import Store, new_id

log = logging.getLogger("gates")
PULSE = 0.8        # s the relay is on
RELAYS = ("open", "close", "stop")
TIMES = (3, 180)   # s a gate may take
ACTIONS = {"gate": ("open", "close", "stop", "toggle"), "lock": ("lock", "unlock", "toggle")}
MAX_BUTTONS = 10


class GateError(ValueError):
    pass


class Gates:
    def __init__(self, store: Store, sink: PluginDevices, plugins: Plugins,
                 go: Callable[[str, str, str], Awaitable[None]]) -> None:
        """go(action, who, device id): the same way as a tap on the tile"""
        self.store, self.sink, self.plugins, self._go = store, sink, plugins, go
        self.busy: dict[str, asyncio.Lock] = {}
        self.jobs: set[asyncio.Task] = set()

    @property
    def all(self) -> list[dict[str, Any]]:
        return [d for d in self.store.data.get("devices", []) if d.get("relays")]

    # --- settings ------------------------------------------------------------------------------
    def clean(self, body: dict[str, Any], did: str | None = None) -> dict[str, Any]:
        relays = {k: body.get(k) or None for k in RELAYS}
        if not relays["open"] or not relays["close"]:
            raise GateError("Vyber relé pro otevření i zavření")
        chosen = [x for x in relays.values() if x]
        if len(set(map(str, chosen))) != len(chosen):
            raise GateError("Každá akce potřebuje vlastní relé")
        taken = {x for d in self.all if d["id"] != did for x in d["relays"].values()}
        for x in chosen:
            d = self.plugins.device(x) if isinstance(x, str) else None
            if not d or d["kind"] != "plug":
                raise GateError("Relé neexistuje")
            if x in taken or d.get("light") or self.sink.used(x, False):
                raise GateError(f"{d['name']}: relé už ovládá něco jiného")
        name, t = body.get("sensor") or None, body.get("time", 30)
        s = self.sink.reg.sensors.get(name) if isinstance(name, str) else None
        if name is not None and (not s or "contact" not in s.measures):
            raise GateError("Čidlo neexistuje")
        if type(t) not in (int, float) or not TIMES[0] <= t <= TIMES[1]:
            raise GateError(f"Doba pohybu musí být {TIMES[0]}–{TIMES[1]} s")
        return {"relays": relays, "sensor": name, "time": round(t),
                "info": {"model": "", "stop": bool(relays["stop"]), "garage": body.get("garage") is True}}

    def save(self, body: dict[str, Any], did: str | None = None) -> dict[str, Any]:
        new = self.clean(body, did)
        d = next((d for d in self.all if d["id"] == did), None)
        if did and not d:
            raise KeyError(did)
        if d is None:
            name = str(body.get("name") or "").strip()
            if not 1 <= len(name) <= 40:
                raise GateError("Název musí mít 1–40 znaků")
            d = {"id": "dev_" + new_id(), "plugin": "", "kind": "gate", "name": name, "config": {}}
            self.store.data.setdefault("devices", []).append(d)
        d.update(new)
        self.store.save()
        self.sink.gates.pop(d["id"], None)
        self.tick()
        return d

    def delete(self, did: str) -> None:
        d = next((d for d in self.all if d["id"] == did), None)
        if not d:
            raise KeyError(did)
        self.store.data["devices"].remove(d)
        self.sink.gates.pop(did, None)
        self.store.save()

    def buttons(self, d: dict[str, Any], raw: Any) -> list[dict[str, str]]:
        if not isinstance(raw, list) or len(raw) > MAX_BUTTONS:
            raise GateError("Neplatné tlačítko")
        out: list[dict[str, str]] = []
        for b in raw:
            r = self.plugins.device(b["remote"]) if isinstance(b, dict) and isinstance(b.get("remote"), str) else None
            if not r or r["kind"] != "remote" or b.get("button") not in BUTTONS or b.get("action") not in ACTIONS[d["kind"]]:
                raise GateError("Neplatné tlačítko")
            if any((x["remote"], x["button"]) == (r["id"], b["button"]) for x in out):
                raise GateError("Jeden stisk může mít jen jednu akci")
            out.append({"remote": r["id"], "button": b["button"], "action": b["action"]})
        return out

    def taken(self, did: str, buttons: list[dict[str, str]]) -> None:
        """One press does one thing, the last choice applies."""
        mine = {(b["remote"], b["button"]) for b in buttons}
        for d in self.store.data.get("devices", []):
            if d["id"] != did and d.get("buttons"):
                d["buttons"] = [b for b in d["buttons"] if (b["remote"], b["button"]) not in mine]

    # --- what happens ----------------------------------------------------------------------------
    def press(self, remote: str, button: str) -> bool:
        """True = it belongs to a gate or a lock and nobody else should react to it."""
        for d in self.store.data.get("devices", []):
            b = next((b for b in d.get("buttons") or [] if (b["remote"], b["button"]) == (remote, button)), None)
            if b:
                self._job(self._pressed(d, b["action"], (self.plugins.device(remote) or {}).get("name") or ""))
                return True
        return False

    async def _pressed(self, d: dict[str, Any], action: str, who: str) -> None:
        if action == "toggle":
            gate = d["kind"] == "gate"
            st = (self.sink.gates if gate else self.sink.locks).get(d["id"], {})
            shut = st.get("state") in ("closed", "closing") if gate else st.get("locked")
            if gate and st.get("state") is None or not gate and shut is None:
                log.warning("%s: neznámý stav, tlačítko nic neudělá", d.get("label") or d["name"])
                return
            action = ("open" if shut else "close") if gate else "unlock" if shut else "lock"
        try:
            await self._go(action, who, d["id"])
        except Exception as e:
            log.warning("%s, tlačítko %s: %s", d.get("label") or d["name"], who, getattr(e, "detail", None) or e)

    def _job(self, coro: Any) -> None:
        t = asyncio.create_task(coro)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)

    async def go(self, d: dict[str, Any], action: str) -> None:
        """A press of the button on the motor."""
        relay = d["relays"].get(action)
        if not relay or not self.plugins.device(relay):
            raise PluginError("relé brány už neexistuje")
        async with self.busy.setdefault(d["id"], asyncio.Lock()):
            for other in d["relays"].values():  # two at once would tell the motor two things
                if other and other != relay and self.sink.lights.get(other, {}).get("on"):
                    await self.plugins.set(other, False, None)
            try:
                await self.plugins.set(relay, True, None)
            except BaseException:
                self._job(self._release(relay))  # it might have heard it and only not answered
                raise
            await asyncio.sleep(PULSE)
            await asyncio.shield(self._release(relay))

    async def _release(self, relay: str) -> None:
        for _ in range(4):
            try:
                await self.plugins.set(relay, False, None)
                return
            except PluginError as e:
                log.warning("Relé brány se nevypnulo: %s", e)
                await asyncio.sleep(2)

    def contact(self, name: str, closed: bool) -> None:
        """The sensor moved; also when somebody used the remote of the motor."""
        for d in self.all:
            if d.get("sensor") == name:
                now = self.sink.gates.get(d["id"], {}).get("state")
                if closed:
                    self.sink.gate_state(d["id"], "closed")
                elif now in (None, "closed"):
                    self.sink.gate_state(d["id"], "opening")

    def tick(self) -> None:
        """Gates that should have arrived, and whether their relays answer."""
        for d in self.all:
            st = self.sink.gates.setdefault(d["id"], {})
            up = [self.sink.lights.get(r, {}).get("online", True) for r in d["relays"].values() if r]
            st["online"] = all(up) and all(self.plugins.device(r) for r in d["relays"].values() if r)
            s = self.sink.reg.sensors.get(d.get("sensor") or "")
            closed = s.data.get("contact") if s else None
            if st.get("state") in ("opening", "closing"):
                if time.time() - st.get("at", 0) < d["time"]:
                    continue
                arrived = "open" if st["state"] == "opening" else "closed"
                # the sensor knows better: it did not get there
                self.sink.gate_state(d["id"], arrived if not isinstance(closed, bool) else "closed" if closed else "open")
            elif isinstance(closed, bool) and (closed != (st.get("state") == "closed")) and st.get("state") != "stopped":
                self.sink.gate_state(d["id"], "closed" if closed else "open")

    def renamed(self, old: str, new: str) -> bool:
        hit = [d for d in self.all if d.get("sensor") == old]
        for d in hit:
            d["sensor"] = new
        return bool(hit)

    async def loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("Brány")
            await asyncio.sleep(1)
