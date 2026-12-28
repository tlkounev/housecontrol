"""Configuration from environment variables (everything has a sensible default)."""
import ipaddress
import os
from pathlib import Path


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _version() -> str:
    for p in (Path(__file__).resolve().parent.parent / "VERSION", Path("/app/VERSION")):
        if p.exists():
            return p.read_text().strip()
    return "dev"



def default_gateway() -> str | None:
    """IPv4 default gateway of this container/host from /proc/net/route (None when unknown)."""
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                return str(ipaddress.IPv4Address(bytes.fromhex(f[2])[::-1]))
    except (OSError, ValueError):
        pass
    return None


def default_proxies() -> str:
    gw = default_gateway()
    return "127.0.0.0/8,::1" + (f",{gw}/32" if gw else "")


class Config:
    def __init__(self) -> None:
        self.version = _version()
        self.mqtt_host = _env("MQTT_HOST", "mosquitto")
        self.mqtt_port = int(_env("MQTT_PORT", "1883"))
        self.mqtt_user = _env("MQTT_USER")
        self.mqtt_password = _env("MQTT_PASSWORD")
        self.z2m_topic = _env("Z2M_BASE_TOPIC", "zigbee2mqtt").strip("/")  # only for moving older installations to the plugin
        self.data_dir = Path(_env("DATA_DIR", "/data"))
        # results of the host service (deploy/hc-host.sh): host-status/ mounted read-only
        self.host_status_dir = Path(_env("HOST_STATUS_DIR", "/host"))
        self.http_port = int(_env("HTTP_PORT", "8000"))
        self.timezone = _env("TZ", "Europe/Prague")
        self.api_token = _env("API_TOKEN")
        # Built-in login (account created in the web UI on first start); AUTH=off disables it (trusted LAN only)
        self.auth_enabled = (_env("AUTH", "on") or "on").lower() not in ("off", "0", "false", "no")
        # wakes phones when there is a notification (relay/ in the repository); "off" = they ask every 15 minutes
        relay = _env("PUSH_RELAY", "https://housecontrol-push.tlkounev.workers.dev") or ""
        self.push_relay = relay if relay.startswith(("https://", "http://")) else ""
        self.firmware_manifest_url = _env(
            "FIRMWARE_MANIFEST_URL",
            "https://raw.githubusercontent.com/tlkounev/housecontrol/main/firmware/manifest.json",
        )
        # Self-update: newest version (written by CI) and the Docker socket (optional, enables one-click update)
        self.backend_manifest_url = _env(
            "BACKEND_MANIFEST_URL",
            "https://raw.githubusercontent.com/tlkounev/housecontrol/main/backend/manifest.json",
        )
        self.android_manifest_url = _env(
            "ANDROID_MANIFEST_URL",
            "https://raw.githubusercontent.com/tlkounev/housecontrol/main/android/manifest.json",
        )
        # list of ready-made plugins; their files are next to it. The same plugins come with the backend (works offline)
        self.plugin_catalog_url = _env(
            "PLUGIN_CATALOG_URL",
            "https://raw.githubusercontent.com/tlkounev/housecontrol/main/plugins/catalog.json",
        )
        self.docker_socket = _env("DOCKER_SOCKET", "/var/run/docker.sock")
        # reverse proxies whose CF-Connecting-IP / X-Forwarded-For are believed (cloudflared on the same host or
        # in a docker network); a LAN client cannot fake its address any more
        # reverse proxies whose CF-Connecting-IP is believed: loopback and the container's own gateway (cloudflared on the
        # host reaches the backend through it), not the whole Docker range 172.16.0.0/12 (N11)
        self.trusted_proxies = [ipaddress.ip_network(x.strip(), strict=False) for x in
                                (_env("TRUSTED_PROXIES", "") or default_proxies()).split(",") if x.strip()]
        self.home_nets = [ipaddress.ip_network(x.strip(), strict=False) for x in _env("HOME_NETS", "").split(",") if x.strip()]
        self.allow_remote_setup = (_env("ALLOW_REMOTE_SETUP", "") or "").lower() in ("1", "true", "yes", "on")
        self.update_check_interval = int(_env("UPDATE_CHECK_INTERVAL", "3600"))
        # Follow Me: how often the last room temperature is re-sent, and how old it may be
        self.followme_interval = int(_env("FOLLOWME_INTERVAL", "60"))
        self.sensor_max_age = int(_env("SENSOR_MAX_AGE", "3900"))  # battery sensors report a stable value only ~hourly
        # Discovery of SLWF modules in the LAN (HTTP port of the modules, automatic re-scan period)
        self.module_http_port = int(_env("MODULE_HTTP_PORT", "80"))
        self.discovery_interval = int(_env("DISCOVERY_INTERVAL", "600"))


cfg = Config()

