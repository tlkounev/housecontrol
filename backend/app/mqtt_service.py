"""MQTT: discovers SLWF air conditioners and Zigbee2MQTT devices, publishes commands."""
import asyncio
import json
import re
import logging
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

import aiomqtt

from .config import Config
from .registry import Registry, settable

log = logging.getLogger("mqtt")

# Fields every state message of the SLWF firmware contains
AC_STATE_KEYS = {"power", "mode", "target", "hostname"}
SKIP_SUFFIXES = ("/set", "/get", "/availability")


BASE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}(/[A-Za-z0-9_.-]{1,64})?$")  # module base topics, e.g. klima-obyvak


class MqttService:
    def __init__(self, cfg: Config, registry: Registry) -> None:
        self.cfg = cfg
        self.reg = registry
        self.client: aiomqtt.Client | None = None
        self.connected = False
        self.z2m_seen = False
        self.pending_avail: dict[str, bool] = {}
        self.on_sensor: Callable[[str], Awaitable[None]] | None = None
        self.on_ac: Callable[[str], Awaitable[None]] | None = None
        self.on_command: Callable[[str, dict[str, Any]], None] | None = None  # our command for an air conditioner
        self.on_sensor_renamed: Callable[[str, str], Awaitable[None]] | None = None
        self.status_topic = "housecontrol/availability"
        self.z2m_info: dict[str, Any] = {}
        self.z2m_events: deque[dict[str, Any]] = deque(maxlen=40)
        self._pending: dict[str, asyncio.Future] = {}

    async def run(self) -> None:
        z2m = self.cfg.z2m_topic
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self.cfg.mqtt_host,
                    port=self.cfg.mqtt_port,
                    username=self.cfg.mqtt_user,
                    password=self.cfg.mqtt_password,
                    identifier="housecontrol-backend",
                    will=aiomqtt.Will(self.status_topic, "offline", qos=1, retain=True),
                ) as client:
                    self.client = client
                    self.connected = True
                    log.info("Connected to MQTT %s:%s", self.cfg.mqtt_host, self.cfg.mqtt_port)
                    await client.publish(self.status_topic, "online", qos=1, retain=True)
                    for topic in ("+/state", "+/+/state", "+/availability", "+/+/availability", f"{z2m}/#"):
                        await client.subscribe(topic)
                    async for message in client.messages:
                        try:
                            await self._handle(message.topic.value, message.payload)
                        except Exception:  # never let one bad message kill the loop
                            log.exception("Error handling %s", message.topic.value)
            except aiomqtt.MqttError as e:
                log.warning("MQTT %s:%s: %s – reconnecting in 5 s", self.cfg.mqtt_host, self.cfg.mqtt_port, e)
            except Exception:  # aiomqtt 2.5+ lets errors from closing the client through; never end the loop
                log.exception("MQTT: unexpected error – reconnecting in 5 s")
            finally:
                self.connected = False
                self.client = None
            await asyncio.sleep(5)

    async def publish(self, topic: str, payload: Any, retain: bool = False) -> None:
        if not self.client or not self.connected:
            raise RuntimeError("MQTT není připojené")
        if self.on_command and isinstance(payload, dict) and topic.endswith("/set") and topic[:-4] in self.reg.acs:
            self.on_command(topic[:-4], payload)
        if not isinstance(payload, (str, bytes)):
            payload = json.dumps(payload, ensure_ascii=False)
        await self.client.publish(topic, payload, qos=1, retain=retain)

    async def z2m_request(self, path: str, payload: dict[str, Any], timeout: float = 15) -> dict[str, Any]:
        """Zigbee2MQTT bridge request (bridge/request/<path>) and its response; raises RuntimeError on error."""
        tx = uuid.uuid4().hex[:12]
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[tx] = fut
        try:
            await self.publish(f"{self.cfg.z2m_topic}/bridge/request/{path}", {**payload, "transaction": tx})
            resp = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise RuntimeError("Zigbee2MQTT neodpověděl") from None
        finally:
            self._pending.pop(tx, None)
        if resp.get("status") != "ok":
            raise RuntimeError(f"Zigbee2MQTT: {resp.get('error') or 'chyba'}")
        return resp.get("data") or {}

    def _apply_device_config(self) -> None:
        """Current device options (calibration …) from bridge/info config.devices, keyed by IEEE address."""
        for s in self.reg.sensors.values():
            cfg = getattr(self, "z2m_device_config", {}).get(s.ieee or "")
            if isinstance(cfg, dict):
                s.option_values = cfg

    def permit_join_left(self) -> int:
        """Seconds of pairing left (Zigbee2MQTT 2.x: permit_join_end in ms, 1.x: permit_join_timeout in s)."""
        i = self.z2m_info
        if not i.get("permit_join"):
            return 0
        if i.get("permit_join_end"):
            return max(0, round(i["permit_join_end"] / 1000 - time.time()))
        if i.get("permit_join_timeout"):
            return max(0, round(i["permit_join_timeout"] - (time.time() - i.get("_received", time.time()))))
        return 1

    # ------------------------------------------------------------------------
    async def _handle(self, topic: str, payload: bytes) -> None:
        z2m = self.cfg.z2m_topic
        if topic.startswith(z2m + "/"):
            await self._handle_z2m(topic[len(z2m) + 1:], payload)
            return
        if topic.endswith("/availability"):
            base = topic[: -len("/availability")]
            if base == "housecontrol":
                return
            text = payload.decode(errors="replace").strip().lower()
            if base in self.reg.acs:  # only modules that already sent a state (no phantoms from other devices)
                self.reg.ac(base).online = text == "online"
            elif text in ("online", "offline") and len(self.pending_avail) < 200:
                self.pending_avail[base] = text == "online"  # retained availability may arrive before the state
            return
        if topic.endswith("/state"):
            data = _json(payload)
            if isinstance(data, dict) and AC_STATE_KEYS <= data.keys() and BASE_RE.match(topic[: -len("/state")]):
                base = topic[: -len("/state")]
                ac = self.reg.ac(base)
                ac.state = data
                ac.last_seen = time.time()
                if base in self.pending_avail:
                    ac.online = self.pending_avail.pop(base)
                if ac.online is None:
                    ac.online = True
                if self.on_ac:
                    await self.on_ac(base)

    async def _handle_z2m(self, sub: str, payload: bytes) -> None:
        self.z2m_seen = True
        if sub == "bridge/devices":
            await self._devices(_json(payload) or [])
            return
        if sub == "bridge/info":
            info = _json(payload)
            if isinstance(info, dict):
                self.z2m_info = {k: info.get(k) for k in ("version", "permit_join", "permit_join_end", "permit_join_timeout")}
                self.z2m_info["_received"] = time.time()
                self.z2m_device_config = (info.get("config") or {}).get("devices") or {}
                self._apply_device_config()
            return
        if sub.startswith("bridge/response/"):
            data = _json(payload)
            if isinstance(data, dict) and data.get("transaction") in self._pending:
                fut = self._pending[data["transaction"]]
                if not fut.done():
                    fut.set_result(data)
            return
        if sub == "bridge/event":
            ev = _json(payload)
            if isinstance(ev, dict) and isinstance(ev.get("data"), dict):
                d = ev["data"]
                definition = d.get("definition") or {}
                self.z2m_events.appendleft({
                    "ts": time.time(), "type": ev.get("type"), "name": d.get("friendly_name"), "ieee": d.get("ieee_address"),
                    "status": d.get("status"), "model": definition.get("model"), "vendor": definition.get("vendor"),
                    "description": definition.get("description"), "supported": d.get("supported"),
                })
            return
        if sub.startswith("bridge/") or sub.endswith(SKIP_SUFFIXES):
            return
        data = _json(payload)
        if not isinstance(data, dict):
            return
        s = self.reg.sensor(sub)
        s.data.update(data)
        s.last_seen = time.time()
        self.reg.mark_sensors()
        if "temperature" in data and self.on_sensor:
            await self.on_sensor(sub)

    async def _devices(self, devices: list[dict[str, Any]]) -> None:
        names = set()
        by_ieee = {s.ieee: s.name for s in self.reg.sensors.values() if s.ieee}
        renamed: list[tuple[str, str]] = []
        for d in devices:
            if d.get("type") == "Coordinator" or not d.get("friendly_name"):
                continue
            name, ieee = d["friendly_name"], d.get("ieee_address")
            old = by_ieee.get(ieee)
            if old and old != name:  # renamed (here or in the Zigbee2MQTT frontend) – keep values and room links
                self.reg.rename_sensor(old, name)
                renamed.append((old, name))
            s = self.reg.sensor(name)
            names.add(name)
            s.ieee = ieee
            definition = d.get("definition") or {}
            s.model = definition.get("model") or d.get("model_id")
            s.vendor = definition.get("vendor") or d.get("manufacturer")
            s.description = definition.get("description")
            s.features = settable(definition.get("exposes"))
            s.options = settable(definition.get("options"), need_access=False)
        self._apply_device_config()
        removed = [n for n in self.reg.sensors if n not in names]
        for name in removed:
            del self.reg.sensors[name]
        self.reg.save_sensors()
        for old, new in renamed:
            if self.on_sensor_renamed:
                await self.on_sensor_renamed(old, new)


def _json(payload: bytes) -> Any:
    try:
        return json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
