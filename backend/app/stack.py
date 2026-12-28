"""The accounts of the other containers (Mosquitto, Zigbee2MQTT) in a backup, so that a restore on an empty server is complete.

The container cannot read the files of the host (they belong to root), but it knows everything they are made of: the passwords come
in the environment (.env written by hc-host.sh), the accounts of modules are in config.json. From that the same files as hc-host.sh
writes are made for the backup. After a restore there is no .env: the backend reads its account from stack.json and the other
containers take their files from /data/restore when they start (deploy/docker-compose.yml). A machine that already has its own
accounts in .env keeps them: the environment wins in all three containers."""
from __future__ import annotations

import json
import os
import re
import secrets
import shlex
from pathlib import Path
from typing import Any

from .mqttaccounts import mosquitto_hash, valid_user

FILE = "stack.json"
ENV = {"mqtt_user": "MQTT_USER", "mqtt_password": "MQTT_PASSWORD", "z2m_user": "HC_Z2M_MQTT_USER", "z2m_password": "HC_Z2M_MQTT_PASSWORD",
       "z2m_token": "HC_Z2M_FRONTEND_TOKEN"}
HASH_RE = re.compile(r"\$7\$[0-9]{1,7}\$[A-Za-z0-9+/=]{1,64}\$[A-Za-z0-9+/=]{1,128}")
# the same as write_acl in hc-host.sh
ACL = """# from a backup of housecontrol
user housecontrol
topic readwrite #

user zigbee2mqtt
topic readwrite zigbee2mqtt/#

# SLWF modules: the user name is the module's base topic (accounts made by the backend)
pattern write %u/state
pattern write %u/availability
pattern read %u/set
pattern read %u/followme
"""


def load(data_dir: Path) -> dict[str, str]:
    """What is known about the accounts; the environment wins as a whole, never a mixture of both."""
    env = {k: os.environ.get(v, "") for k, v in ENV.items()}
    try:
        d = json.loads((data_dir / FILE).read_text(encoding="utf-8"))
        saved = {k: str(d[k]) for k in (*ENV, "mode") if d.get(k)}
    except (OSError, ValueError, AttributeError, TypeError):
        saved = {}
    if env["mqtt_user"]:
        return {k: v for k, v in env.items() if v}
    return saved


def for_backup(data_dir: Path, mode: str | None, modules: dict[str, dict[str, Any]]) -> dict[str, bytes]:
    """mode: open | locked as the host service reports it, None = no service (then what was restored). Path in the backup -> content."""
    s = load(data_dir)
    if s.get("mqtt_user") != "housecontrol" or not s.get("mqtt_password"):
        return {}  # Mosquitto without accounts, or set up by hand
    # an older docker-compose.yml does not tell the backend this one; after a restore nobody else knows it either
    s.setdefault("z2m_user", "zigbee2mqtt")
    s.setdefault("z2m_password", secrets.token_urlsafe(18))
    s["mode"] = mode if mode in ("open", "locked") else s.get("mode", "open")
    base = "".join(f"{s[u]}:{mosquitto_hash(s[p])}\n" for u, p in (("mqtt_user", "mqtt_password"), ("z2m_user", "z2m_password")))
    mods = "".join(f"{b}:{a['hash']}\n" for b, a in sorted(modules.items())
                   if valid_user(b) and HASH_RE.fullmatch(str(a.get("hash"))))
    locked = s["mode"] == "locked"
    conf = "\n".join([f"# from a backup of housecontrol ({s['mode']}) – change with: ./hc-host.sh lock | unlock",
                      "listener 1883", "persistence true",
                      "persistence_location /mosquitto/data/", "password_file /mosquitto/config/passwd",
                      *(["allow_anonymous false", "acl_file /mosquitto/config/acl"] if locked else ["allow_anonymous true"]), ""])
    env = {"ZIGBEE2MQTT_CONFIG_MQTT_USER": s["z2m_user"], "ZIGBEE2MQTT_CONFIG_MQTT_PASSWORD": s["z2m_password"]}
    if s.get("z2m_token"):
        env["ZIGBEE2MQTT_CONFIG_FRONTEND_AUTH_TOKEN"] = s["z2m_token"]
    files = {
        f"data/{FILE}": json.dumps(s, indent=2),
        "stack/mosquitto/mosquitto.conf": conf, "stack/mosquitto/passwd.base": base, "stack/mosquitto/passwd": base + mods,
        "stack/mosquitto/acl": ACL, "stack/mosquitto/hc-mode": s["mode"] + "\n",
        "stack/zigbee2mqtt/hc.env": "".join(f"{k}={shlex.quote(v)}\n" for k, v in env.items()),
    }
    return {k: v.encode() for k, v in files.items()}
