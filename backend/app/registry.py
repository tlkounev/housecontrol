"""Live state of discovered devices (air conditioners and Zigbee sensors)."""
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AirConditioner:
    id: str                       # MQTT base topic of the SLWF module, e.g. "klima-obyvak"
    state: dict[str, Any] = field(default_factory=dict)
    online: bool | None = None    # from <base>/availability
    last_seen: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.state.get("name") or self.id,
            "online": self.online if self.online is not None else bool(self.last_seen),
            "age": round(time.time() - self.last_seen) if self.last_seen else None,
            "state": self.state,
        }


@dataclass
class Sensor:
    name: str                     # Zigbee2MQTT friendly name
    ieee: str | None = None
    model: str | None = None
    vendor: str | None = None
    description: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    last_seen: float = 0.0

    @property
    def temperature(self) -> float | None:
        t = self.data.get("temperature")
        return float(t) if isinstance(t, (int, float)) else None

    def age(self) -> float | None:
        return time.time() - self.last_seen if self.last_seen else None

    def to_dict(self) -> dict[str, Any]:
        keys = ("temperature", "humidity", "battery", "voltage", "linkquality", "pressure")
        return {
            "name": self.name,
            "ieee": self.ieee,
            "model": self.model,
            "vendor": self.vendor,
            "description": self.description,
            "values": {k: self.data[k] for k in keys if k in self.data},
            "age": round(self.age()) if self.last_seen else None,
        }


log = logging.getLogger("registry")


class Registry:
    def __init__(self) -> None:
        self.acs: dict[str, AirConditioner] = {}
        self.sensors: dict[str, Sensor] = {}
        self.sensor_path = None  # Path; last sensor values survive a restart (battery sensors report only every few minutes)

    def load_sensors(self, path) -> None:
        self.sensor_path = path
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for name, d in saved.items():
            s = self.sensor(name)
            s.ieee, s.model, s.vendor, s.description = d.get("ieee"), d.get("model"), d.get("vendor"), d.get("description")
            s.data, s.last_seen = d.get("data") or {}, d.get("last_seen") or 0.0

    def save_sensors(self) -> None:
        if not self.sensor_path:
            return
        data = {n: {"ieee": s.ieee, "model": s.model, "vendor": s.vendor, "description": s.description,
                    "data": s.data, "last_seen": s.last_seen} for n, s in self.sensors.items()}
        try:
            self.sensor_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.sensor_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.sensor_path)
        except OSError as e:
            log.warning("sensors.json: %s", e)

    def rename_sensor(self, old: str, new: str) -> None:
        s = self.sensors.pop(old, None)
        if not s:
            return
        target = self.sensors.get(new)
        if target:  # z2m already announced the new name – keep its metadata, take the measurements
            if not target.last_seen or s.last_seen > target.last_seen:
                target.data, target.last_seen = {**s.data, **target.data}, max(s.last_seen, target.last_seen)
        else:
            s.name = new
            self.sensors[new] = s

    def ac(self, ac_id: str) -> AirConditioner:
        if ac_id not in self.acs:
            self.acs[ac_id] = AirConditioner(ac_id)
        return self.acs[ac_id]

    def sensor(self, name: str) -> Sensor:
        if name not in self.sensors:
            self.sensors[name] = Sensor(name)
        return self.sensors[name]
