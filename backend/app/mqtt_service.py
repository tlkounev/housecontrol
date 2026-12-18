"""MQTT: discovers SLWF air conditioners and Zigbee2MQTT devices, publishes commands."""
import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import aiomqtt

from .config import Config
from .registry import Registry

log = logging.getLogger("mqtt")

# Fields every state message of the SLWF firmware contains
AC_STATE_KEYS = {"power", "mode", "target", "hostname"}
SKIP_SUFFIXES = ("/set", "/get", "/availability")


class MqttService:
    def __init__(self, cfg: Config, registry: Registry) -> None:
        self.cfg = cfg
        self.reg = registry
        self.client: aiomqtt.Client | None = None
        self.connected = False
        self.z2m_seen = False
        self.on_sensor: Callable[[str], Awaitable[None]] | None = None
        self.on_ac: Callable[[str], Awaitable[None]] | None = None
        self.status_topic = "housecontrol/availability"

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
            finally:
                self.connected = False
                self.client = None
            await asyncio.sleep(5)

    async def publish(self, topic: str, payload: Any, retain: bool = False) -> None:
        if not self.client or not self.connected:
            raise RuntimeError("MQTT není připojené")
        if not isinstance(payload, (str, bytes)):
            payload = json.dumps(payload, ensure_ascii=False)
        await self.client.publish(topic, payload, qos=1, retain=retain)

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
            if base in self.reg.acs or text in ("online", "offline"):
                self.reg.ac(base).online = text == "online"
            return
        if topic.endswith("/state"):
            data = _json(payload)
            if isinstance(data, dict) and AC_STATE_KEYS <= data.keys():
                base = topic[: -len("/state")]
                ac = self.reg.ac(base)
                ac.state = data
                ac.last_seen = time.time()
                if ac.online is None:
                    ac.online = True
                if self.on_ac:
                    await self.on_ac(base)

    async def _handle_z2m(self, sub: str, payload: bytes) -> None:
        self.z2m_seen = True
        if sub == "bridge/devices":
            devices = _json(payload) or []
            names = set()
            for d in devices:
                if d.get("type") == "Coordinator" or not d.get("friendly_name"):
                    continue
                s = self.reg.sensor(d["friendly_name"])
                names.add(s.name)
                s.ieee = d.get("ieee_address")
                definition = d.get("definition") or {}
                s.model = definition.get("model") or d.get("model_id")
                s.vendor = definition.get("vendor") or d.get("manufacturer")
                s.description = definition.get("description")
            for name in list(self.reg.sensors):  # renamed or removed devices
                if name not in names:
                    del self.reg.sensors[name]
            return
        if sub.startswith("bridge/") or sub.endswith(SKIP_SUFFIXES):
            return
        data = _json(payload)
        if not isinstance(data, dict):
            return
        s = self.reg.sensor(sub)
        s.data.update(data)
        s.last_seen = time.time()
        if "temperature" in data and self.on_sensor:
            await self.on_sensor(sub)


def _json(payload: bytes) -> Any:
    try:
        return json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
