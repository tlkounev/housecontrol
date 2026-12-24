"""MQTT: discovers SLWF air conditioners, publishes commands, passes messages to plugins that subscribe to them."""
import asyncio
import json
import re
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
MAX_PLUGIN_MESSAGE = 2 << 20

BASE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}(/[A-Za-z0-9_.-]{1,64})?$")  # module base topics, e.g. klima-obyvak


class MqttService:
    def __init__(self, cfg: Config, registry: Registry) -> None:
        self.cfg = cfg
        self.reg = registry
        self.client: aiomqtt.Client | None = None
        self.connected = False
        self.pending_avail: dict[str, bool] = {}
        self.on_ac: Callable[[str], Awaitable[None]] | None = None
        self.on_command: Callable[[str, dict[str, Any]], None] | None = None  # our command for an air conditioner
        self.status_topic = "housecontrol/availability"
        self.routes: dict[str, list[str]] = {}  # plugin -> topic filters it gets
        self.on_plugin: Callable[[str, str, str], None] | None = None  # (plugin, topic, text)

    async def run(self) -> None:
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
                    extra = [f for r in self.routes.values() for f in r]
                    for topic in ("+/state", "+/+/state", "+/availability", "+/+/availability", *extra):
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

    async def subscribe(self, filters: list[str]) -> None:
        """Also for topics already subscribed: the broker then sends their retained messages again (a restarted plugin)."""
        if self.client and self.connected:
            for f in filters:
                await self.client.subscribe(f)

    # ------------------------------------------------------------------------
    async def _handle(self, topic: str, payload: bytes) -> None:
        for pid, filters in list(self.routes.items()):
            if any(aiomqtt.Topic(topic).matches(f) for f in filters):
                if self.on_plugin and len(payload) <= MAX_PLUGIN_MESSAGE:
                    self.on_plugin(pid, topic, payload.decode(errors="replace"))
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

def _json(payload: bytes) -> Any:
    try:
        return json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None
