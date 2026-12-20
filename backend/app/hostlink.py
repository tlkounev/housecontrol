"""Link to the host service (deploy/hc-host.sh) through files.

The backend container needs no Docker socket: it writes a request file, a systemd path unit on the Docker
host notices it and runs the job there (pulling and restarting the backend, updating Mosquitto accounts).

Requests – /data/host (belongs to the container; the host service only reads it and never follows a symlink):
  update-request.json   please update the backend (removed by the host when taken)
  mqtt-modules.passwd   Mosquitto password lines of the module accounts (hashes only)

Results – /host (host-status/ on the host: belongs to root, mounted read-only, so the container cannot point
the root service at another file):
  hc-host.json          {"version", "ts", "mqtt": accounts set up, "mqtt_mode": open|locked}
  update-result.json    after an update attempt: {"ok", "ts", "rc", "rolled_back"}
  update.log            output of the last docker compose run
  mqtt-synced.json      {"sha": sha256 of mqtt-modules.passwd it has applied}

Version 1 of the host service wrote its results into /data/host as root. They are still read from there when
/host has none, so updates keep working until the host service is reinstalled; status() then says "legacy".
"""
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("hostlink")
ALIVE_SECONDS = 3600  # the host timer refreshes hc-host.json every 15 minutes


class HostLink:
    def __init__(self, data_dir: Path, status_dir: Path | None = None) -> None:
        self.dir = data_dir / "host"  # requests (written by the backend)
        self.status_dir = status_dir if status_dir is not None else data_dir / "host-status"  # results (host)

    def _out(self) -> Path:
        """Where the host service writes its results: /host, or /data/host for host service version 1."""
        if (self.status_dir / "hc-host.json").is_file() or not (self.dir / "hc-host.json").is_file():
            return self.status_dir
        return self.dir

    def legacy(self) -> bool:
        return self._out() == self.dir

    def _read(self, name: str) -> dict[str, Any] | None:
        try:
            d = json.loads((self._out() / name).read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            return None

    def _write(self, name: str, text: str) -> None:
        """Written in place (not renamed), so that the systemd path unit sees IN_CLOSE_WRITE."""
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / name, "w", encoding="utf-8") as f:
            f.write(text)

    # --- host service -------------------------------------------------------------------------
    def info(self) -> dict[str, Any] | None:
        return self._read("hc-host.json")

    def alive(self) -> bool:
        i = self.info()
        try:
            return bool(i) and time.time() - float(i.get("ts", 0)) < ALIVE_SECONDS
        except (TypeError, ValueError):
            return False

    def status(self) -> dict[str, Any]:
        i = self.info()
        if not i:
            return {"installed": False, "alive": False}
        return {"installed": True, "alive": self.alive(), "ts": i.get("ts"), "version": i.get("version"),
                "mqtt": bool(i.get("mqtt")), "mqtt_mode": i.get("mqtt_mode"), "legacy": self.legacy()}

    def mqtt_enabled(self) -> bool:
        i = self.info()
        return bool(i and i.get("mqtt")) and self.alive()

    # --- backend update -------------------------------------------------------------------------
    def request_update(self, payload: dict[str, Any]) -> None:
        self._write("update-request.json", json.dumps(payload))

    def update_pending(self) -> bool:
        return (self.dir / "update-request.json").exists()

    def cancel_update(self) -> None:
        (self.dir / "update-request.json").unlink(missing_ok=True)

    def update_result(self) -> dict[str, Any] | None:
        return self._read("update-result.json")

    def update_log(self, lines: int = 6) -> str:
        try:
            text = (self._out() / "update.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return "\n".join([ln for ln in text.splitlines() if ln.strip()][-lines:])

    # --- Mosquitto module accounts ---------------------------------------------------------------
    def write_mqtt_modules(self, text: str) -> bool:
        """Writes the module account lines when they changed; returns True when written."""
        p = self.dir / "mqtt-modules.passwd"
        try:
            if p.read_text(encoding="utf-8") == text:
                return False
        except OSError:
            pass
        self._write("mqtt-modules.passwd", text)
        return True

    def mqtt_synced(self) -> bool:
        try:
            sha = hashlib.sha256((self.dir / "mqtt-modules.passwd").read_bytes()).hexdigest()
        except OSError:
            return False
        s = self._read("mqtt-synced.json")
        return bool(s) and s.get("sha") == sha
