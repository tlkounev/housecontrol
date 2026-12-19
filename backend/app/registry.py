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
    features: list[dict[str, Any]] = field(default_factory=list)   # settable device features (Zigbee2MQTT exposes)
    options: list[dict[str, Any]] = field(default_factory=list)    # Zigbee2MQTT device options (calibration, precision …)
    option_values: dict[str, Any] = field(default_factory=dict)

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
            "features": [{**f, "value": self.data.get(f["property"])} for f in self.features],
            "options": [{**o, "value": self.option_values.get(o["property"])} for o in self.options],
        }


FIELD_KEYS = ("property", "name", "label", "type", "unit", "value_min", "value_max", "value_step", "values",
              "value_on", "value_off", "description")


def settable(exposes: list[Any] | None, need_access: bool = True) -> list[dict[str, Any]]:
    """Flatten Zigbee2MQTT exposes into simple fields (numeric / binary / enum) that can be set."""
    out: list[dict[str, Any]] = []
    for e in exposes or []:
        if not isinstance(e, dict):
            continue
        if e.get("features"):
            out += settable(e["features"], need_access)
            continue
        if e.get("type") not in ("numeric", "binary", "enum") or not e.get("property"):
            continue
        if need_access and not (int(e.get("access", 0)) & 2):
            continue
        out.append({k: e[k] for k in FIELD_KEYS if k in e})
    return out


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

    def mark_sensors(self) -> None:
        """Sensor values changed: written by flush_sensors() at most once a minute (SD card wear)."""
        self.sensors_dirty = True

    def flush_sensors(self) -> None:
        if getattr(self, "sensors_dirty", False):
            self.sensors_dirty = False
            self.save_sensors()

    def prune_acs(self, keep: set[str], max_age: float = 7 * 86400) -> list[str]:
        """Forget air conditioners not heard of for a week that no room uses (removed modules, fake topics)."""
        now = time.time()
        gone = [k for k, a in self.acs.items() if k not in keep and now - (a.last_seen or 0) > max_age]
        for k in gone:
            del self.acs[k]
        return gone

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
