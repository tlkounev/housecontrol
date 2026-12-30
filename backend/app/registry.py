"""Live state of discovered devices (air conditioners and sensors)."""
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any

from .sensing import MEASURES


@dataclass
class AirConditioner:
    id: str                       # given by its plugin; for SLWF modules the MQTT base topic, e.g. "klima-obyvak"
    plugin: str | None = None
    state: dict[str, Any] = field(default_factory=dict)
    online: bool | None = None
    last_seen: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "plugin": self.plugin,
            "name": self.state.get("name") or self.id,
            "online": self.online if self.online is not None else bool(self.last_seen),
            "age": round(time.time() - self.last_seen) if self.last_seen else None,
            "state": self.state,
        }


@dataclass
class Sensor:
    name: str
    plugin: str | None = None     # the plugin it comes from; None = saved by a version before plugins
    ieee: str | None = None       # permanent identification of the device (for Zigbee its IEEE address)
    model: str | None = None
    vendor: str | None = None
    description: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    last_seen: float = 0.0
    motion: bool = False          # reports motion as the value "occupancy"
    measures: list[str] = field(default_factory=list)   # which of sensing.MEASURES it has, known before it reports them
    features: list[dict[str, Any]] = field(default_factory=list)   # values that can be set on the device
    options: list[dict[str, Any]] = field(default_factory=list)    # adjustments made by the bridge (calibration, precision …)
    option_values: dict[str, Any] = field(default_factory=dict)

    @property
    def temperature(self) -> float | None:
        t = self.data.get("temperature")
        return float(t) if isinstance(t, (int, float)) else None

    def age(self) -> float | None:
        return time.time() - self.last_seen if self.last_seen else None

    def to_dict(self) -> dict[str, Any]:
        keys = ("temperature", "humidity", "battery", "voltage", "linkquality", "pressure", "occupancy", *MEASURES)
        return {
            "name": self.name,
            "plugin": self.plugin,
            "ieee": self.ieee,
            "model": self.model,
            "vendor": self.vendor,
            "description": self.description,
            "motion": self.motion,
            "measures": [k for k in MEASURES if k in self.measures or k in self.data],
            "values": {k: self.data[k] for k in keys if k in self.data},
            "age": round(self.age()) if self.last_seen else None,
            "features": [{**f, "value": self.data.get(f["property"])} for f in self.features],
            "options": [{**o, "value": self.option_values.get(o["property"])} for o in self.options],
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
            s.plugin, s.measures = d.get("plugin"), d.get("measures") or []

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
        data = {n: {"plugin": s.plugin, "ieee": s.ieee, "model": s.model, "vendor": s.vendor, "description": s.description,
                    "measures": s.measures, "data": s.data, "last_seen": s.last_seen} for n, s in self.sensors.items()}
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
        if target:  # already announced the new name – keep its metadata, take the measurements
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
