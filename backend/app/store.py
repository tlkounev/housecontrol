"""Persistent configuration (rooms and schedules) in a human-readable JSON file."""
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

WEEKDAYS = range(7)  # 0 = Monday … 6 = Sunday


def new_id() -> str:
    return uuid.uuid4().hex[:8]


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.data: dict[str, Any] = {"rooms": []}
        self.load()

    def load(self) -> None:
        if self.path.exists():
            with self.path.open(encoding="utf-8") as f:
                self.data = json.load(f)
        self.data.setdefault("rooms", [])

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.chmod(tmp, 0o600)  # holds the Tapo account and the module passwords
            os.replace(tmp, self.path)

    # --- rooms ---------------------------------------------------------------
    @property
    def rooms(self) -> list[dict[str, Any]]:
        return self.data["rooms"]

    def room(self, room_id: str) -> dict[str, Any] | None:
        return next((r for r in self.rooms if r["id"] == room_id), None)

    def rooms_with_sensor(self, sensor: str) -> list[dict[str, Any]]:
        return [r for r in self.rooms if r.get("sensor") == sensor]

    def upsert_room(self, room: dict[str, Any]) -> dict[str, Any]:
        existing = self.room(room.get("id", "")) if room.get("id") else None
        if existing:
            existing.update(room)
            result = existing
        else:
            room = {"schedule": [], **room, "id": new_id()}
            self.rooms.append(room)
            result = room
        self.save()
        return result

    def delete_room(self, room_id: str) -> bool:
        before = len(self.rooms)
        self.data["rooms"] = [r for r in self.rooms if r["id"] != room_id]
        if len(self.rooms) != before:
            self.save()
            return True
        return False
