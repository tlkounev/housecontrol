"""MQTT connection of the backend; plugins get the messages of the topics they subscribe to and publish through it."""
import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

import aiomqtt

from .config import Config

log = logging.getLogger("mqtt")

MAX_PLUGIN_MESSAGE = 2 << 20


class MqttService:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.client: aiomqtt.Client | None = None
        self.connected = False
        self.status_topic = "housecontrol/availability"
        self.routes: dict[str, list[str]] = {}  # plugin -> topic filters it gets
        self.on_plugin: Callable[[str, str, str, bool], None] | None = None  # (plugin, topic, text, retained)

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
                    for topic in sorted({f for r in self.routes.values() for f in r}):
                        await client.subscribe(topic)
                    async for message in client.messages:
                        try:
                            await self._handle(message.topic.value, message.payload, bool(message.retain))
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
        if not isinstance(payload, (str, bytes)):
            payload = json.dumps(payload, ensure_ascii=False)
        await self.client.publish(topic, payload, qos=1, retain=retain)

    async def subscribe(self, filters: list[str]) -> None:
        """Also for topics already subscribed: the broker then sends their retained messages again (a restarted plugin)."""
        if self.client and self.connected:
            for f in filters:
                await self.client.subscribe(f)

    # ------------------------------------------------------------------------
    async def _handle(self, topic: str, payload: bytes, retained: bool) -> None:
        for pid, filters in list(self.routes.items()):
            if any(aiomqtt.Topic(topic).matches(f) for f in filters):
                if self.on_plugin and len(payload) <= MAX_PLUGIN_MESSAGE:
                    self.on_plugin(pid, topic, payload.decode(errors="replace"), retained)
