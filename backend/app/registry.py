"""Live state of discovered devices (air conditioners and Zigbee sensors)."""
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


class Registry:
    def __init__(self) -> None:
        self.acs: dict[str, AirConditioner] = {}
        self.sensors: dict[str, Sensor] = {}

    def ac(self, ac_id: str) -> AirConditioner:
        if ac_id not in self.acs:
            self.acs[ac_id] = AirConditioner(ac_id)
        return self.acs[ac_id]

    def sensor(self, name: str) -> Sensor:
        if name not in self.sensors:
            self.sensors[name] = Sensor(name)
        return self.sensors[name]
