"""housecontrol backend – REST API + web UI."""
import asyncio
import base64
import collections
import copy
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import re
import secrets
import signal
import time
import unicodedata
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .access import NOT_HERE, Access
from .auth import SESSION_COOKIE, Auth
from .autobackup import AutoBackup
from .automation import FollowMe, Scheduler, clean_control, schedule_with_ends
from .control import REGULATIONS, RoomControl, regulation_of
from .config import cfg
from .discovery import Discovery
from .mqttaccounts import ModuleAccounts
from .gates import GateError, Gates
from .firmware import Firmware, fw_tuple, push_to_module
from .history import RETENTION_DAYS, History
from . import backup as backup_mod
from . import stack
from . import i18n
from . import invite as invite_mod
from . import confirm as confirm_mod
from . import panel_voice
from . import panels as panels_mod
from .lanaddr import LanAddress
from .nas import Nas, NasError, folder as nas_folder
from .photos import MAX_PHOTO, PhotoError, Photos
from .motion import Motion
from .mqtt_service import MqttService
from .remotes import Remotes
from .registry import Registry
from .remote import MAX_HOURS, off_hours
from .selfupdate import SelfUpdate
from .screens import Screens
from . import sensing
from . import alarm as alarm_mod
from . import buttons as buttons_mod
from . import cameras as cameras_mod
from . import custom
from . import heating
from . import irrigation as irrigation_mod
from . import looks
from . import notify as notify_mod
from . import rules as rules_mod
from . import scenes as scenes_mod
from . import presses
from . import things
from .store import Store, new_id
from .geo import photon_item
from .ghfetch import fetch_json
from . import weather as weather_mod
from .weather import SOURCES, Weather
from .notify import Notify
from .panels import Panels
from .plugins import TV_KEYS, PluginError, Plugins
from .plugin_devices import PluginDevices, is_light
from .presence import Presence
from .light_plan import LightPlan
from .light_plan import validate as validate_lights
from .vacuum_plan import VacuumPlan, clear_done
from .widgets import ROOM_MODES, Widgets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("housecontrol")

STATIC = Path(__file__).parent / "static"
# an open page reloads itself when it changes
UI_FILES = (STATIC / "index.html", STATIC / "skins.css", STATIC / "voice.js", STATIC / "camera.js", *sorted(i18n.HERE.glob("*.json")))
UI_BUILD = hashlib.md5(b"".join(f.read_bytes() for f in UI_FILES)).hexdigest()[:12]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MODES = {"off", "auto", "cool", "dry", "heat", "fan_only"}
FANS = {"auto", "silent", "low", "medium", "high", "turbo"}
SWINGS = {"off", "vertical", "horizontal", "both"}
PRESETS = {"none", "sleep", "eco", "turbo", "freeze_protection"}


def check_control(body: dict[str, Any], target_required: bool = False) -> dict[str, Any]:
    """Validate an AC / room command; wrong values are a 400, never a 500."""
    if not isinstance(body, dict):
        raise HTTPException(400, "Očekávám objekt")
    for key, allowed, msg in (("mode", MODES, "Neplatný režim"), ("fan", FANS, "Neplatný ventilátor"),
                              ("swing", SWINGS, "Neplatné lamely"), ("preset", PRESETS, "Neplatná předvolba")):
        if body.get(key) is not None and body[key] not in allowed:
            raise HTTPException(400, msg)
    for key in ("power", "heater", "display", "display_toggle"):
        if body.get(key) is not None and not isinstance(body[key], bool):
            raise HTTPException(400, f"{key} musí být true/false")
    if body.get("target") is not None:
        t = body["target"]
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not 16 <= float(t) <= 30:
            raise HTTPException(400, "Teplota musí být číslo 16–30 °C")
    return body

registry = Registry()
backup_mod.apply_pending(cfg.data_dir)  # before anything reads the data
cfg.mqtt_user, cfg.mqtt_password = (stack.load(cfg.data_dir).get(k) or None for k in ("mqtt_user", "mqtt_password"))
store = Store(cfg.data_dir / "config.json")
mqtt = MqttService(cfg)
firmware = Firmware(cfg)
discovery = Discovery(store, cfg.module_http_port)
selfupdate = SelfUpdate(cfg)
mqtt_accounts = ModuleAccounts(store, registry, discovery, selfupdate.host)
discovery.locked = lambda: (selfupdate.host.info() or {}).get("mqtt_mode") == "locked"
discovery.claims = lambda ip: [k for k, a in registry.acs.items()
                               if a.plugin == "slwf01pro" and (a.state.get("wifi") or {}).get("ip") == ip]
discovery.active = lambda: "slwf01pro" in plugins.installed
authm = Auth(cfg.data_dir, cfg.auth_enabled)
registry.load_sensors(cfg.data_dir / "sensors.json")
weather = Weather(store, cfg.version)
lan_address = LanAddress(store, lambda: home_nets())
public_address = invite_mod.PublicAddress(store)
history = History(cfg.data_dir / "history.db", registry, store, cfg.sensor_max_age, weather)
sink = PluginDevices(store, registry)
events = sensing.Events(cfg.data_dir / "events.db")
plugins = Plugins(store, cfg.data_dir, cfg.plugin_catalog_url, sink, mqtt)
access = Access(store, lambda: plugins.devices, lambda user: not authm.enabled or authm.role(user) != "user")
mqtt.on_plugin = plugins.on_message
i18n.plugins = plugins.descriptions
motion = Motion(store, sink, plugins, lambda: weather.location)
sink.on_motion, sink.on_light = motion.sensor, motion.light
remotes = Remotes(store, sink, plugins, lambda ids: lights_by_hand(ids))
followme = FollowMe(cfg, registry, store, plugins)
presence = Presence(store)
screens = Screens(store, authm)
control = RoomControl(cfg, registry, store, plugins, plugins, discovery, presence, sink)
scheduler = Scheduler(cfg, store, plugins, apply=control.apply, reg=registry)
control.scheduler = scheduler
vacuum_plan = VacuumPlan(store, sink, plugins, presence, scheduler)
notify = Notify(store, Store(cfg.data_dir / "notifications.json"), lambda: notify_state(), scheduler.now, cfg.push_relay,
                lambda user: store.data["langs"].get(user or "local") or store.data.get("langs_seen", {}).get(user or "local"),
                access.subject)
light_plan = LightPlan(store, sink, plugins, presence, scheduler, motion, lambda: weather.location)
plugins.on_command = control.remote.sent
scenes = scenes_mod.Scenes(store, scheduler, presence, light_plan, lambda kind, i: scene_target(kind, i),
                           {"light": lambda i, x: light_control(i, x), "tv": lambda i, x: scene_tv(i, x),
                            "thing": lambda i, x: scene_thing(i, x), "room": lambda i, x: scene_room(i, x)})
rules = rules_mod.Rules(store, scheduler, presence, light_plan, lambda: notify_mod.facts(notify_state()),
                        lambda kind, i: rule_target(kind, i),
                        {**scenes.do, "scene": lambda i, x: rule_scene(i), "vacuum": lambda i, x: vacuum_control(i, x),
                         "gate": lambda i, x: door_go(x["action"], "Automatizace", True, i, True),
                         "lock": lambda i, x: door_go(x["action"], "Automatizace", True, i, True), "notify": lambda i, x: rule_notify(x)})
nas = Nas(store)
photos = Photos(store, cfg.data_dir / "photos", nas)
autobackup = AutoBackup(store, cfg.data_dir / "backups", nas, scheduler.now, lambda password: make_backup(password),
                        lambda title, text: tell_admins(title, text))
alarm = alarm_mod.Alarm(store, registry.sensors, presence.anyone, lambda i, on, off: alarm_siren(i, on, off), lambda i: alarm_light(i),
                        lambda title, text, urgent: tell_phones(title, text, urgent))
scenes.do["alarm"] = lambda i, x: alarm_step(x, "*scene")
rules.do["alarm"] = lambda i, x: alarm_step(x, "*rule")
gates = Gates(store, sink, plugins)
cameras = cameras_mod.Cameras(plugins)
doorbells = cameras_mod.Doorbells(lambda: store.data.get("things", []), lambda t: ring_picture(t), lambda t, key: ring_tell(t, key))
sink.on_ring = doorbells.camera
irrigation = irrigation_mod.Irrigation(
    store, light_plan, scheduler.now, lambda t: thing_view(t), lambda t, minutes: water(t, minutes), weather.rain, lambda name: soil(name),
    lambda title, text: tell_phones(title, text, True), scheduler.last_runs)
buttons = buttons_mod.Buttons(
    store, plugins.device, lambda kind, i: button_target(kind, i),
    {**rules.do, "light": lambda i, x: button_light(i, x), "tv": lambda i, x: button_tv(i, x), "thing": lambda i, x: button_thing(i, x),
     "room": lambda i, x: button_room(i, x), "gate": lambda i, x: door_go(x["action"], buttons_mod.WHO.get(), True, i, True),
     "lock": lambda i, x: door_go(x["action"], buttons_mod.WHO.get(), True, i, True), "ring": lambda i, x: button_ring(i)},
    remotes.press, lambda did, way: button_move(did, way))
sink.on_remote = buttons.press
history.heater_state, history.valve_temp = control.heat.heats, control.heat.temp


def house_event(key: str, value: str, who: str | None) -> None:
    """A door was opened, smoke detected, a gate or a lock moved …"""
    if key.startswith("sensor:") and key.endswith(":contact"):
        gates.contact(key[7:-8], value == "1")
    if key.endswith((":contact", ":occupancy")) and alarm.st["mode"] != "off":
        spawn(alarm.tick())
    if events.put(key, value, who) and key.startswith("sensor:") and not key.endswith(":contact") and value == "1":
        asyncio.get_running_loop().call_soon(notify.tick)  # an alarm does not wait


sink.on_change = house_event


def sensor_tile_view(t: dict[str, Any]) -> dict[str, Any]:
    return sensing.tile_view(t, registry.sensors, events)


def doors(user: str | None, is_admin: bool, every: bool = False) -> list[dict[str, Any]]:
    """Gates and locks; "every" also those without a tile."""
    return [{**sink.door_view(d, user, is_admin), "kind": d["kind"], "since": events.since(f"{d['kind']}:{d['id']}")}
            for d in plugins.devices if d["kind"] in ("gate", "lock") and (every and not sink.spare(d) or d.get("tile") is True)]


def thing_view(t: dict[str, Any]) -> dict[str, Any]:
    d = plugins.device(t["device"]) if t.get("device") else None
    st = sink.lights if d and d["kind"] == "plug" else sink.things
    out = things.view(t, d, st.get(t.get("device") or "", {}), time.time())
    if t["kind"] in things.CAMERAS:
        gate = plugins.device(t["gate"]) if t.get("gate") else None
        out |= {"gate": gate["id"] if gate else None, } | (doorbells.view(t) if t["kind"] == "doorbell" else {})
    return irrigation.shown(t, out) if t["kind"] == "irrigation" and d else out


def soil(name: str) -> tuple[float, float] | None:
    """(%, when) of a sensor in the soil"""
    s = registry.sensors.get(name)
    v = s.data.get("soil") if s else None
    return (float(v), s.last_seen) if s and isinstance(v, (int, float)) and not isinstance(v, bool) else None


async def water(t: dict[str, Any], minutes: int | None) -> None:
    """Opens the valve of a tile for some minutes, None closes it. A relay gets the time too, when it can count it itself."""
    d = plugins.device(t["device"])
    if not d:
        raise PluginError("zařízení už neexistuje")
    if d["kind"] == "plug":
        await plugins.set(d["id"], minutes is not None, minutes)
        sink.lights.setdefault(d["id"], {}).update(on=minutes is not None, online=True)
    else:
        await plugins.set_thing(d, "stop" if minutes is None else "start", minutes)


def thing_charts() -> dict[str, dict[str, float]]:
    """Values kept for charts, by the device."""
    out = {}
    for did, v in sink.things.items():
        d = plugins.device(did) if v.get("online") else None
        if d and d["kind"] in custom.kinds:
            out[did] = custom.charted(d["kind"], v.get("values") or {})
        elif d and v.get("power") is not None:
            out[did] = {"power": v["power"]}
    return out


def tile_kinds() -> dict[str, dict[str, Any]]:
    """Tiles described by plugins, in the language of the one who asks."""
    return {k: custom.local(k) for k in custom.kinds}


def thing_views() -> list[dict[str, Any]]:
    return [thing_view(t) for t in store.data.get("things", [])]


def notify_state() -> dict[str, Any]:
    """What notifications can watch, see notify.facts()"""
    return {
        "rooms": [room_view(r) for r in store.rooms],
        "light_tiles": [sink.light_tile(t) for t in store.data.get("light_tiles", [])],
        "tvs": [sink.tv_view(d) for d in plugins.devices if d["kind"] == "tv"],
        "vacuums": [sink.vacuum_view(d) for d in plugins.devices if d["kind"] == "vacuum"],
        "cars": [sink.car_view(d) for d in plugins.devices if d["kind"] == "car"],
        "sensors": [s.to_dict() for s in sorted(registry.sensors.values(), key=lambda s: s.name)],
        "doors": [{**x, "who": next((e["who"] for e in events.of([f"{x['kind']}:{x['id']}"], 1)), None)}
                  for x in doors(None, False)],
        "sensor_max_age": cfg.sensor_max_age, "outdoor": (weather.public() or {}).get("temp"),
        "things": thing_views(), "valves": control.heat.demand(), "alarm": alarm.view(None), "anyone": presence.anyone(time.time()),
        "temp_unit": ui_settings()["temp_unit"],
    }


def lights_by_hand(ids: list[str]) -> None:
    motion.manual(ids)
    light_plan.manual(ids)


async def on_ac(ac_id: str) -> None:
    await control.on_ac(ac_id)
    await history.on_ac(ac_id)

sink.on_ac = on_ac
buttons.convert()
if "langs" not in store.data:  # people who used it before there were languages keep Czech
    store.data["langs"] = dict.fromkeys(authm.users, "cs") if authm.users else {}
for _room in store.rooms:  # rooms from versions before 0.1.7
    if _room.get("regulation") not in REGULATIONS:
        _room["regulation"] = regulation_of(_room)
store.save()
sink.on_sensor = followme.on_sensor


def ui_settings() -> dict[str, Any]:
    ui = store.data.setdefault("ui", {})
    ui.setdefault("tile_order", [])
    ui.setdefault("outdoor_sources", None)  # None = all AC outdoor sensors
    ui.setdefault("hidden_tiles", [])
    ui.setdefault("tile_looks", {})
    ui.setdefault("temp_unit", "C")          # display only; everything is stored and controlled in °C
    return ui


# the layout of the main page belongs to a user: order and hiding of tiles, areas (pages with tiles) and which tile is where
SETUP_TILES = ("plans", "scenes", "rules", "notify", "settings", "admin")
LAYOUT: dict[str, Any] = {"tile_order": [], "hidden_tiles": [], "areas": [], "tile_area": {}}
AREA_ID_RE = re.compile(r"[a-z0-9]{1,16}")
ICON_RE = re.compile(r"[a-z]{0,20}")
SKINS = ("", "glass", "oneui", "mat", "aura")  # looks of the web UI, see static/skins.css; "" = Simple, without that file
SKIN = "glass"  # until a user chooses


def user_layout(user: str) -> dict[str, Any]:
    """Until a user changes something, he has two areas: the household and the tiles that set things up."""
    own = store.data.get("layouts", {}).get(user)
    if own is None:
        own = {"areas": [{"id": "home", "name": i18n.tr("Domácnost"), "icon": "home"},
                         {"id": "setup", "name": i18n.tr("Nastavení"), "icon": "gear"}],
               "tile_area": dict.fromkeys(SETUP_TILES, "setup")}
    return {k: own.get(k, v) for k, v in LAYOUT.items()}


def new_tiles(own: dict[str, Any], *pairs: tuple[str, str]) -> None:
    """(a new tile, the one it belongs next to)"""
    order, area = own.get("tile_order") or [], own.get("tile_area") or {}
    for tile, beside in pairs:
        if beside in order and tile not in order:
            order.insert(order.index(beside) + 1, tile)
        if beside in area and tile not in area:
            area = own["tile_area"] = {**area, tile: area[beside]}


def keep_layouts() -> None:
    """Whoever uses a house from an older version keeps what he sees and gets only the new tiles; new users start with two areas."""
    version = store.data.get("layout_version", 0)
    if version >= 2:
        return
    if version == 1:  # 1.0.11
        for own in store.data.get("layouts", {}).values():
            new_tiles(own, ("rules", "scenes"))
        store.data["layout_version"] = 2
        store.save()
        return
    used = {k: v for k, v in ui_settings().items() if k in LAYOUT}  # common to all, from versions before 0.1.97
    if authm.users or store.rooms or store.data.get("devices") or any(used.values()):
        for user in (*authm.users, "local", "api"):
            own = store.data.setdefault("layouts", {}).setdefault(user, {k: copy.deepcopy(used.get(k, v)) for k, v in LAYOUT.items()})
            new_tiles(own, ("scenes", "plans"), ("rules", "scenes"), ("admin", "settings"))
    for s in store.data.get("scenes", []):
        s["at"] = f"room:{s['room']}" if s.get("room") else None
        s.pop("room", None)
    store.data["layout_version"] = 2
    store.save()


def user_ui(user: str) -> dict[str, Any]:
    return {**access.ui(user, {**ui_settings(), **user_layout(user)}), "lang": store.data.get("langs", {}).get(user),
            "skin": known_skin(store.data.get("skins", {}).get(user, SKIN)),
            "hand": "left" if user in store.data.get("lefties", []) else "right"}


def known_skin(k: str) -> str:
    """A look that was deleted is not anybody's any more."""
    return k if k in SKINS or looks.find(my_looks(), k) else SKIN


def my_looks() -> list[dict[str, Any]]:
    return store.data.setdefault("looks", [])


def tile_keys(v: Any, error: str) -> list[str]:
    if not isinstance(v, list) or len(v) > 200 or not all(isinstance(x, str) and len(x) < 100 for x in v):
        raise HTTPException(400, error)
    return list(dict.fromkeys(v))


def tile_look(body: dict[str, Any]) -> dict[str, Any]:
    """How the name of a tile is shown, common to all users: {"icon": name in the web UI, "show": text | icon | both}."""
    if "icon" not in body and "show" not in body:
        return {}
    icon, show = body.get("icon") or "", body.get("show") or "text"
    if not isinstance(icon, str) or not ICON_RE.fullmatch(icon) or show not in ("text", "icon", "both"):
        raise HTTPException(400, "Neplatná ikona")
    return {"icon": icon, "show": show if icon else "text"}


def layout_areas(v: Any) -> list[dict[str, str]]:
    if not isinstance(v, list) or len(v) > 12 or not all(isinstance(a, dict) for a in v):
        raise HTTPException(400, "Ploch může být nejvýš 12")
    out = []
    for a in v:
        aid, name, icon = a.get("id"), str(a.get("name") or "").strip(), a.get("icon") or ""
        if not isinstance(aid, str) or not AREA_ID_RE.fullmatch(aid) or not isinstance(icon, str) or not ICON_RE.fullmatch(icon):
            raise HTTPException(400, "Neplatná plocha")
        if len(name) > 20 or not (name or icon):
            raise HTTPException(400, "Plocha potřebuje název (nejvýš 20 znaků) nebo ikonu")
        out.append({"id": aid, "name": name, "icon": icon})
    if len({a["id"] for a in out}) != len(out):
        raise HTTPException(400, "Neplatná plocha")
    return out


async def sensor_renamed(old: str, new: str) -> None:
    changed = False
    src = ui_settings()["outdoor_sources"]
    if src and f"sensor:{old}" in src:
        ui_settings()["outdoor_sources"] = [f"sensor:{new}" if x == f"sensor:{old}" else x for x in src]
        changed = True
    for room in store.rooms:
        if room.get("sensor") == old:
            room["sensor"] = new
            changed = True
    for t in store.data.get("sensor_tiles", []):
        if old in t["sensors"]:
            t["sensors"] = [new if x == old else x for x in t["sensors"]]
            changed = True
    events.renamed(old, new)
    changed = motion.renamed(old, new) or changed
    changed = gates.renamed(old, new) or changed
    changed = alarm.renamed(old, new) or changed
    if changed:
        store.save()
        log.info("Čidlo %s přejmenováno na %s – místnosti upraveny", old, new)

sink.on_sensor_renamed = sensor_renamed


@asynccontextmanager
async def lifespan(_: FastAPI):
    changed = False
    for room in store.rooms:  # plans from before 0.1.31 had only a start time
        if room.get("schedule") and not all(e.get("end") for e in room["schedule"]):
            room["schedule"] = schedule_with_ends(room["schedule"])
            changed = True
    for room in store.rooms:  # upgrade to the level-triggered plan: what is active now counts as already applied
        if "plan_applied" not in room:
            seg = scheduler.active_segment(room)
            room["plan_applied"] = scheduler.seg_key(seg, scheduler.now()) if seg else ""
            changed = True
    if changed:
        store.save()
    if (cfg.data_dir / "alarm-off").exists():  # put there by somebody who can get to the server and has forgotten his code
        (cfg.data_dir / "alarm-off").unlink()
        alarm.forgotten()
    try:
        await plugins.prepare(cfg.z2m_topic)
    except Exception:
        log.exception("Příprava pluginů")
    tasks = [asyncio.create_task(t) for t in (
        mqtt.run(), followme.loop(), scheduler.loop(), discovery.loop(cfg.discovery_interval),
        selfupdate.loop(cfg.update_check_interval), history.loop(), control.loop(), gates.loop(), weather.loop(), housekeeping(),
        mqtt_accounts.loop(), plugins.loop(), plugins.poll(), motion.loop(), vacuum_plan.loop(), light_plan.loop(), scenes.loop(),
        rules.loop(), notify.loop(), alarm.loop(), buttons.loop(), irrigation.loop(),
        widgets.loop(), autobackup.loop())]
    log.info("housecontrol backend %s, MQTT %s:%s, data %s", cfg.version, cfg.mqtt_host, cfg.mqtt_port, cfg.data_dir)
    yield
    for t in tasks:
        t.cancel()
    await cameras.close()
    await plugins.close()
    registry.flush_sensors()


async def housekeeping() -> None:
    """Sensor values to disk at most once a minute; forget air conditioners gone for a week."""
    n = 0
    while True:
        await asyncio.sleep(60)
        switched = (*things.PLUGS, "irrigation")
        for d in [plugins.device(t["device"]) for t in store.data.get("things", []) if t["kind"] in switched and t.get("device")]:
            if d and d["kind"] == "plug" and not d.get("auto"):  # a plug with an address does not report by itself
                await plugins.ask_plug(d)
        try:
            registry.flush_sensors()
            events.sample(registry.sensors, thing_charts())
            n += 1
            if n % 60 == 0:
                gone = registry.prune_acs({r.get("ac") for r in store.rooms if r.get("ac")})
                if gone:
                    log.info("Odebrány klimatizace bez zpráv přes týden: %s", ", ".join(gone))
        except Exception:
            log.exception("housekeeping")


bg_tasks: set[asyncio.Task] = set()


def spawn(coro) -> asyncio.Task:
    """Background task with a kept reference (not collected mid-run) and its exception logged."""
    t = asyncio.create_task(coro)
    bg_tasks.add(t)

    def done(task: asyncio.Task) -> None:
        bg_tasks.discard(task)
        if not task.cancelled() and task.exception():
            log.error("Úloha na pozadí selhala: %r", task.exception())
    t.add_done_callback(done)
    return t


class RingLog(logging.Handler):
    """Last lines of the backend log for Administrace → Stav (no need for docker logs when something fails)."""
    def __init__(self, size: int = 400) -> None:
        super().__init__(logging.INFO)
        self.lines: collections.deque[str] = collections.deque(maxlen=size)
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.lines.append(self.format(record))
        except Exception:
            pass


ring_log = RingLog()
logging.getLogger().addHandler(ring_log)
STARTED = time.time()

app = FastAPI(title="housecontrol", version=cfg.version, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
              default_response_class=i18n.Answer)


def bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


def session_token(request: Request) -> str | None:
    return bearer(request) or request.cookies.get(SESSION_COOKIE)


def auth(request: Request) -> None:
    """Session cookie / session token from the login, or the optional shared API_TOKEN (Bearer).
    Sets request.state.user and request.state.role."""
    request.state.user, request.state.role = None, None
    tok = bearer(request)
    if cfg.api_token and tok and hmac.compare_digest(cfg.api_token.encode(), tok.encode()):
        request.state.user, request.state.role = "api", "admin"
        return
    if not authm.enabled:
        if cfg.api_token:
            raise HTTPException(401, "Chybí nebo nesouhlasí API token")
        request.state.user, request.state.role = "local", "admin"
        return
    if authm.setup_required():
        # until the account exists, an already open page of the previous version (no login) may still
        # poll these two read-only endpoints, so it notices the update and reloads into the login form
        if request.method == "GET" and request.url.path in ("/api/backend", "/api/overview"):
            return
        raise HTTPException(401, "Nejdřív vytvoř účet")
    user = authm.session_user(tok or request.cookies.get(SESSION_COOKIE))
    if user:
        request.state.user, request.state.role = user, authm.role(user)
        if access.refuses(user, request.method, getattr(request.scope.get("route"), "path", ""), request.path_params):
            raise HTTPException(404, NOT_HERE)
        if from_lan(request):
            lan_address.learn(request.headers.get("host"))
        elif request.state.role == "admin" and request.headers.get("cf-connecting-ip"):
            public_address.learn(request.headers.get("host"))
        return
    raise HTTPException(401, "Nepřihlášeno")


def admin(request: Request) -> None:
    auth(request)
    if request.state.role != "admin":
        raise HTTPException(403, "Jen pro administrátora")


def from_proxy(request: Request) -> bool:
    """The connection comes from a trusted reverse proxy (cloudflared): loopback or TRUSTED_PROXIES."""
    host = request.client.host if request.client else ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(ip in net for net in cfg.trusted_proxies)


def client_addr(request: Request) -> str:
    """Real client address; CF-Connecting-IP is believed only when the connection comes from the proxy."""
    peer = request.client.host if request.client else "?"
    cf = request.headers.get("cf-connecting-ip")
    return cf.strip()[:64] if cf and from_proxy(request) else peer


def home_nets() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """The home network: HOME_NETS, else the subnet set for module search, else the networks of the known modules
    (/24 around their addresses). Empty = unknown (then nothing counts as home)."""
    if cfg.home_nets:
        return cfg.home_nets
    nets = []
    if discovery.settings.get("subnet"):
        try:
            nets.append(ipaddress.ip_network(discovery.settings["subnet"], strict=False))
        except ValueError:
            pass
    for ac in registry.acs.values():
        ip = (ac.state.get("wifi") or {}).get("ip")
        try:
            n = ipaddress.ip_network(f"{ip}/24", strict=False)
        except ValueError:
            continue
        if n.is_private and n not in nets:
            nets.append(n)
    return nets


def from_lan(request: Request) -> bool:
    """Direct connection from the home network (not through the tunnel, not from any other private address such as
    a VPN or a Docker network)."""
    if request.headers.get("cf-connecting-ip") or request.headers.get("cf-ray"):
        return False
    try:
        ip = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    return ip.is_loopback or any(ip in n for n in home_nets())


def login_response(request: Request, user: str, remember: bool) -> JSONResponse:
    token, ttl = authm.create_session(user, remember, request.headers.get("user-agent", ""))
    resp = JSONResponse({"ok": True, "token": token, "username": user, "role": authm.role(user)})
    resp.set_cookie(SESSION_COOKIE, token, max_age=ttl if remember else None, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https", path="/")
    return resp


# --- helpers ------------------------------------------------------------------
def valve_sensor(room: dict[str, Any]) -> dict[str, Any] | None:
    """The valves stand in for the sensor of a room that has none."""
    if room.get("sensor") or room.get("temp_from") != "valves":
        return None
    t = control.heat.temp(room)
    return {"name": "", "values": {} if t is None else {"temperature": t}, "age": 0}


def room_view(room: dict[str, Any]) -> dict[str, Any]:
    ac = registry.acs.get(room.get("ac") or "")
    sensor = registry.sensors.get(room.get("sensor") or "")
    plug = (room.get("heater") or {}).get("device")
    return {
        **room,
        "sources": heating.sources(room),
        "heater_first": heating.heater_first(room),
        "heater_name": (plugins.device(plug) or {}).get("name", "neznámá") if plug else None,
        "ac_state": ac.to_dict() if ac else None,
        "sensor_state": sensor.to_dict() if sensor else valve_sensor(room),
        "followme_status": followme.status(room["id"]),
        "control": control.status(room),
        "plan": plan_view(room),
    }


def plan_view(room: dict[str, Any]) -> dict[str, Any] | None:
    if not room.get("ac") and not room.get("heater"):
        return None
    seg = scheduler.active_segment(room)
    h = room.get("hold") or {}
    held = scheduler.held(room)
    remote = None
    if room.get("remote"):  # how long the setting from the remote lasts: next segment, or switching off without a plan
        remote = {"until": h.get("until") if held and not scheduler.has_plan(room) else None, "next": scheduler.next_start(room)}
    return {"has_plan": bool(room.get("schedule")), "remote": remote,
            "segment": {k: seg.get(k) for k in ("time", "end", "action")} if seg else None, "next": scheduler.next_start(room),
            "hold": ({"forever": True} if h.get("forever") else {"until": h.get("until"), "minutes": h.get("minutes")}) if held else None}


def room_valves(raw: Any, room_id: str | None) -> list[str]:
    out = list(dict.fromkeys(str(x) for x in raw)) if isinstance(raw, list) else []
    if len(out) > 20:
        raise HTTPException(400, "V jedné dlaždici může být nejvíc 20 hlavic")
    for did in out:
        d = plugins.device(did)
        if not d or d["kind"] != "valve":
            raise HTTPException(400, "Hlavice neexistuje")
        if other := next((r for r in store.rooms if r["id"] != room_id and did in heating.valves_of(r)), None):
            raise HTTPException(400, f"Hlavice {d['name']} už je v dlaždici {other['name']}")
    return out


def validate_room(body: dict[str, Any], room_id: str | None = None) -> dict[str, Any]:
    name = str(body.get("name", "")).strip()
    if not name or len(name) > 40:
        raise HTTPException(400, "Název místnosti musí mít 1–40 znaků")
    sensor = body.get("sensor") or None
    regulation = body.get("regulation")
    if regulation not in REGULATIONS:  # older clients
        regulation = "ac" if body.get("temp_source") == "ac" else ("ir" if body.get("followme") else "offset")
    heater = body.get("heater") if isinstance(body.get("heater"), dict) else {}
    valves = room_valves(heater.get("valves"), room_id)
    source = None if sensor else "ac" if body.get("temp_from") == "ac" and body.get("ac") else "valves" if valves else None
    if not sensor and source != "valves":
        regulation = "ac"
    out = {
        "name": name,
        **tile_look(body),
        "ac": (body.get("ac") or None),
        "sensor": sensor,
        "temp_from": source,
        "sources": heating.clean_sources(body.get("sources")),
        "regulation": regulation,
        "followme": regulation == "ir",
        "temp_source": "ac" if regulation == "ac" else "sensor",
    }
    if "warm_off" in body:
        out["warm_off"] = bool(body["warm_off"])
    out["heater"] = {"device": None, "valves": valves, "enabled": bool(heater.get("enabled", True))} if valves else None
    if heater.get("device"):
        d = plugins.device(str(heater["device"]))
        if not d or d["kind"] != "plug":
            raise HTTPException(400, "Zásuvka neexistuje")
        if d.get("light"):
            raise HTTPException(400, "Tenhle spínač ovládá světlo, nemůže být topením")
        if sink.in_gate(d["id"]):
            raise HTTPException(400, "Tohle relé ovládá bránu")
        out["heater"] = {"device": d["id"], "valves": valves, "enabled": bool(heater.get("enabled", True))}
    away = body.get("away_temp")  # own temperature while nobody is home; None = the house-wide one
    if away in (None, ""):
        out["away_temp"] = None
    else:
        try:
            t = float(away)
        except (TypeError, ValueError):
            raise HTTPException(400, "Neplatná teplota při nepřítomnosti") from None
        if isinstance(away, bool) or not 5 <= t <= 30:
            raise HTTPException(400, "Teplota při nepřítomnosti musí být 5–30 °C")
        out["away_temp"] = round(t * 2) / 2
    return out


def validate_schedule(entries: Any) -> list[dict[str, Any]]:
    if not isinstance(entries, list) or len(entries) > 80:
        raise HTTPException(400, "Plán musí být seznam (max. 80 úseků)")
    out = []
    for e in entries:
        if not isinstance(e, dict):
            raise HTTPException(400, "Úsek plánu musí být objekt")
        t = str(e.get("time", ""))
        raw_days = e.get("days")
        if not isinstance(raw_days, list):
            raise HTTPException(400, "Dny úseku plánu musí být seznam čísel 0–6 (0 = pondělí)")
        days = sorted({int(d) for d in raw_days if str(d).isdigit() and 0 <= int(d) <= 6})
        if not TIME_RE.match(t):
            raise HTTPException(400, f"Neplatný čas '{t}' (HH:MM)")
        end = str(e.get("end") or "24:00")
        if not (end == "24:00" or TIME_RE.match(end)) or end <= t:
            raise HTTPException(400, f"Úsek {t}–{end}: konec musí být po začátku")
        if not days:
            raise HTTPException(400, "Každá položka plánu musí mít aspoň jeden den")
        action = check_control(clean_control(e.get("action") or {}))
        if "target" in action:
            action["target"] = float(action["target"])
        if not action:
            raise HTTPException(400, "Položka plánu nemá žádnou akci")
        out.append({"id": str(e.get("id") or new_id())[:40], "enabled": bool(e.get("enabled", True)), "days": days, "time": t,
                    "end": end, "action": action})
    on = [x for x in out if x["enabled"]]
    for i, a in enumerate(on):  # two enabled segments must not overlap on the same day
        for b in on[i + 1:]:
            if set(a["days"]) & set(b["days"]) and a["time"] < b["end"] and b["time"] < a["end"]:
                raise HTTPException(400, f"Úseky {a['time']}–{a['end']} a {b['time']}–{b['end']} se překrývají")
    return sorted(out, key=lambda x: (x["days"][:1], x["time"]))


keep_layouts()

# --- API ------------------------------------------------------------------------
@app.get("/api/info", dependencies=[Depends(auth)])
async def info() -> dict[str, Any]:
    return {
        "version": cfg.version,
        "mqtt": {"connected": mqtt.connected, "host": cfg.mqtt_host, "port": cfg.mqtt_port},
        "plugins": {k: sink.status.get(k) for k in plugins.installed},
        "time": scheduler.now().isoformat(timespec="seconds"),
        "timezone": cfg.timezone,
    }


@app.get("/api/overview", dependencies=[Depends(auth)])
async def overview(request: Request) -> dict[str, Any]:
    token = session_token(request)
    if token and authm.session_user(token) == request.state.user:
        screens.touch(request.state.user, authm.session_key(token), request.headers.get("user-agent", ""))
    return access.view(request.state.user, {
        "ui_build": UI_BUILD,
        "rooms": [room_view(r) for r in store.rooms],
        "acs": [{**a.to_dict(), "remote_hours": off_hours(store.data, a.id)} for a in sorted(registry.acs.values(), key=lambda a: a.id)],
        "sensors": [s.to_dict() for s in sorted(registry.sensors.values(), key=lambda s: s.name)],
        "devices": [{k: d.get(k) for k in ("id", "kind", "name", "plugin", "light")} | ({"spare": True} if sink.spare(d) else {})
                    | {"uid": d["config"].get("uid"), "keys": presses.keys(d) if d["kind"] == "remote" else None}
                    | ({"gate": True} if d["kind"] == "plug" and sink.in_gate(d["id"]) else {}) for d in plugins.devices],
        "lights": [sink.light(d) for d in plugins.devices if is_light(d)],
        "light_tiles": [light_tile_view(t) for t in store.data.get("light_tiles", [])],
        "sensor_tiles": [sensor_tile_view(t) for t in store.data.get("sensor_tiles", [])],
        "things": thing_views(), "tile_kinds": tile_kinds(), "alarm": alarm.view(request.state.user),
        "stations": [{"id": x["id"], "name": x["name"]} for x in store.data.get("stations", [])],
        "scenes": scenes.views(),
        "doors": doors(request.state.user, request.state.role == "admin", request.state.role == "admin"),
        "sun": light_plan.sun_today(),
        "far_radius": presence.data.get("far_radius"), "far_unknown": presence.far_unknown(),
        "tvs": [sink.tv_view(d) for d in plugins.devices if d["kind"] == "tv"],
        "vacuums": [sink.vacuum_view(d) for d in plugins.devices if d["kind"] == "vacuum"],
        "cars": [sink.car_view(d, request.state.role == "admin") for d in plugins.devices if d["kind"] == "car"],
        "mqtt": mqtt.connected,
        "plugins": [{"id": k, "name": m["name"], "pairing": m["pairing"], "status": sink.status.get(k), "error": plugins.broken.get(k),
                     "listens": bool(m["mqtt_topics"])} for k, m in plugins.manifests.items()],
        "schedule_log": scheduler.last_runs,
        "ui": user_ui(request.state.user), "looks": my_looks(),
        "weather": weather.public(),
        "location_set": weather.location is not None,
        "place": (weather.location or {}).get("place") or None,
        "presence": {"enabled": presence.data["enabled"], "away": presence.away, "away_temp": presence.data["away_temp"]},
    })


# --- widgets of the Android app -----------------------------------------------------------
def widget_state(user: str, is_admin: bool) -> dict[str, Any]:
    return access.view(None if is_admin else user, {
            "ui": {**user_ui(user), **({"denied": []} if is_admin else {})}, "looks": my_looks(),
            "rooms": [room_view(r) for r in store.rooms], "acs": [a.to_dict() for a in registry.acs.values()],
            "sensors": [x.to_dict() for x in registry.sensors.values()],
            "light_tiles": [sink.light_tile(t) for t in store.data.get("light_tiles", [])],
            "tvs": [sink.tv_view(d) for d in plugins.devices if d["kind"] == "tv"],
            "vacuums": [sink.vacuum_view(d) for d in plugins.devices if d["kind"] == "vacuum"],
            "cars": [sink.car_view(d, is_admin) for d in plugins.devices if d["kind"] == "car"],
            "sensor_tiles": [sensor_tile_view(t) for t in store.data.get("sensor_tiles", [])], "doors": doors(user, is_admin),
            "things": thing_views(), "alarm": alarm.view(None), "scenes": scenes.views(),
            "weather": weather.public(), "place": (weather.location or {}).get("place") or None})


def widget_role(user: str) -> str | None:
    return "admin" if not authm.enabled or user == "api" else authm.role(user) if user in authm.users else None


widgets = Widgets(store, widget_state, {"room": lambda i, c: room_control(i, c), "light": lambda i, c: light_tile_control(i, c),
                                        "vacuum": lambda i, c: vacuum_control(i, c), "tv": lambda i, c: tv_control(i, c),
                                        "gate": lambda i, c: door_go(*c, i),
                                        "lock": lambda i, c: door_go(*c, i),
                                        "thing": lambda i, c: thing_go(i, *c),
                                        "scene": lambda i, c: scene_run(i),
                                        "alarm": lambda user, mode: alarm_on(user, mode)},
                  notify.knock, widget_role)


# --- displays on a wall, see panels.py ----------------------------------------------------------
panels = Panels(store, widgets, scheduler.now)


def panel_cookie(request: Request, resp: Response, token: str) -> Response:
    """Only for /panel: the API does not get it."""
    resp.set_cookie(panels_mod.COOKIE, token, max_age=panels_mod.COOKIE_AGE, httponly=True, samesite="lax",
                    secure=request.url.scheme == "https", path="/panel")
    return resp


@app.get("/panel")
async def panel_page(request: Request) -> Response:
    token = request.cookies.get(panels_mod.COOKIE)
    if got := panels.find(token):
        page = panels.page(panels.view(*got))
    elif authm.setup_required():
        raise HTTPException(401, "Nejdřív vytvoř účet")
    else:
        code, token = panels.code(token, client_addr(request))
        page = panels.code_page(code)
    return panel_cookie(request, Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"}), token or "")


@app.post("/panel/view")
async def panel_view(request: Request, body: dict[str, Any]) -> Response:
    """{room: the window that is open, do: a tap to carry out first}. The header keeps pages of other sites out."""
    if request.headers.get("x-housecontrol") != "panel":
        raise HTTPException(403, "Neplatný požadavek")
    token = request.cookies.get(panels_mod.COOKIE)
    got = panels.find(token)
    if not got:  # waits for its code to be typed in; without a valid one the page is loaded again and shows a new one
        return JSONResponse({"code": True} if panels.waits(token) else {"reload": True})
    failed, more, room = None, {}, str(body.get("room") or "")
    if body.get("do") is not None:
        try:
            if isinstance(body["do"], dict) and ("say" in body["do"] or "cmd" in body["do"]):
                more = {"heard": await panel_said(got[1], body["do"])}
            elif isinstance(body["do"], dict) and body["do"].get("k") == "alarm" and "alarm" in got[1]["tiles"]:
                more = await panel_alarm(*got, body["do"])
                room = "" if more.get("opened") else room
            elif panels.confirms(got[1], body["do"]):
                more = await panel_door(got[0], got[1], body["do"], page_origins(request))
                room = "" if more.get("opened") else room
            else:
                await panels.act(got[1], body["do"])
        except (LookupError, ValueError, PermissionError) as e:
            failed = str(e.args[0] if e.args else e)
        except HTTPException as e:
            failed = str(e.detail)
        except Exception:
            log.exception("Panel %s", got[1]["name"])
            failed = "Nepovedlo se"
    out = panels.view(*got, room)
    return JSONResponse({**out, **more, **({"failed": html.escape(i18n.tr(failed))} if failed else {})})


@app.get("/api/panels", dependencies=[Depends(admin)])
async def panel_list(request: Request) -> dict[str, Any]:
    return {"panels": panels.public(), "address": lan_address.public().get("url"),
            "choices": widgets.choices(request.state.user, True, "tiles")["items"]}


def panel_errors(f: Callable[[], Any]) -> Any:
    try:
        return f()
    except LookupError as e:
        raise HTTPException(404, str(e.args[0])) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/panels", dependencies=[Depends(admin)])
async def panel_add(body: dict[str, Any]) -> dict[str, Any]:
    """{code: what the display shows, name, tiles: [keys of tiles], doors: may it open gates and locks}"""
    return {"ok": True, "id": panel_errors(lambda: panels.add(body))}


@app.put("/api/panels/{pid}", dependencies=[Depends(admin)])
async def panel_edit(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    panel_errors(lambda: panels.edit(pid, body))
    return {"ok": True}


@app.delete("/api/panels/{pid}", dependencies=[Depends(admin)])
async def panel_remove(pid: str) -> dict[str, Any]:
    panel_errors(lambda: panels.remove(pid))
    confirm.forget_panel(pid)
    store.save()
    return {"ok": True}


@app.get("/api/widgets/choices", dependencies=[Depends(auth)])
async def widget_choices(request: Request, type: str) -> dict[str, Any]:
    return widgets.choices(request.state.user, request.state.role == "admin", type)


@app.post("/api/widgets", dependencies=[Depends(auth)])
async def widget_draw(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """{widgets: [see Widgets.spec()], do: a tap to carry out first, icons: the set of weather icons, phone: its own random name, push: its
    address in Firebase, all: these are all the widgets it has}"""
    user, is_admin = request.state.user, request.state.role == "admin"
    try:
        if body.get("do") is not None:
            await widgets.act(user, is_admin, body["do"])
        return widgets.paint(user, is_admin, body)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/acs", dependencies=[Depends(auth)])
async def acs(request: Request) -> list[dict[str, Any]]:
    return access.view(request.state.user, {"acs": [a.to_dict() for a in registry.acs.values()]})["acs"]


@app.put("/api/acs/{ac_id:path}/settings", dependencies=[Depends(admin)])
async def ac_settings(ac_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """remote_hours: switch off this long after the remote was used in a room without a plan (0 = never)."""
    if ac_id not in registry.acs:
        raise HTTPException(404, "Klimatizace nenalezena")
    h = body.get("remote_hours")
    if not isinstance(h, int) or isinstance(h, bool) or not 0 <= h <= MAX_HOURS:
        raise HTTPException(400, f"remote_hours musí být celé číslo 0–{MAX_HOURS}")
    store.data.setdefault("ac_settings", {}).setdefault(ac_id, {})["remote_hours"] = h
    store.save()
    return {"ok": True, "remote_hours": h}


@app.post("/api/acs/{ac_id:path}/control", dependencies=[Depends(auth)])
async def ac_control(ac_id: str, body: dict[str, Any]) -> dict[str, Any]:
    if ac_id not in registry.acs:
        raise HTTPException(404, "Klimatizace nenalezena")
    cmd = check_control(clean_control(body))
    if not cmd:
        raise HTTPException(400, "Žádný platný příkaz")
    try:
        await plugins.send(ac_id, cmd)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    return {"ok": True, "sent": cmd}


@app.get("/api/sensors", dependencies=[Depends(auth)])
async def sensors(request: Request) -> list[dict[str, Any]]:
    return access.view(request.state.user, {"sensors": [s.to_dict() for s in registry.sensors.values()]})["sensors"]


@app.get("/api/rooms", dependencies=[Depends(auth)])
async def rooms(request: Request) -> list[dict[str, Any]]:
    return access.view(request.state.user, {"rooms": [room_view(r) for r in store.rooms]})["rooms"]


@app.post("/api/rooms", dependencies=[Depends(admin)])
async def room_create(body: dict[str, Any]) -> dict[str, Any]:
    room = store.upsert_room(validate_room(body))
    await followme.send(room)
    return room_view(room)


@app.put("/api/rooms/{room_id}", dependencies=[Depends(admin)])
async def room_update(room_id: str, body: dict[str, Any]) -> dict[str, Any]:
    if not store.room(room_id):
        raise HTTPException(404, "Místnost nenalezena")
    new = validate_room(body, room_id)
    await help_over(store.room(room_id))
    room = store.upsert_room({**new, "id": room_id})
    await followme.send(room)
    return room_view(room)


async def help_over(room: dict[str, Any] | None) -> None:
    """Before a room changes: the air conditioner that was turned on to help must not stay on."""
    if room and room.get("helping"):
        try:
            await control.heat.end(room)
        except Exception as e:
            log.warning("%s: %s", room["name"], e)


@app.delete("/api/rooms/{room_id}", dependencies=[Depends(admin)])
async def room_delete(room_id: str) -> dict[str, Any]:
    await help_over(store.room(room_id))
    if not store.delete_room(room_id):
        raise HTTPException(404, "Místnost nenalezena")
    return {"ok": True}


@app.put("/api/rooms/{room_id}/schedule", dependencies=[Depends(auth)])
async def room_schedule(room_id: str, body: list[dict[str, Any]]) -> dict[str, Any]:
    room = store.room(room_id)
    if not room:
        raise HTTPException(404, "Místnost nenalezena")
    new, before = validate_schedule(body), scheduler.active_segment(room)
    room["schedule"] = new
    store.save()
    await scheduler.edited(room, before)
    return room_view(room)


@app.get("/api/firmware", dependencies=[Depends(auth)])
async def firmware_info(request: Request, refresh: bool = False) -> dict[str, Any]:
    # refresh=1 when Settings are opened: GitHub is asked at most every 10 min (P6), otherwise the hourly cache
    m = await firmware.get_manifest(force=refresh and time.time() - firmware.fetched > 600)
    gone = access.gone(access.hidden(request.state.user))
    modules = [
        {"id": a.id, "name": a.state.get("name") or a.id, "fw": a.state.get("fw"), "ip": (a.state.get("wifi") or {}).get("ip")}
        for a in registry.acs.values() if a.plugin == "slwf01pro" and not gone("ac", a.id)
    ]
    return {
        "latest": m.get("version") if m else None,
        "size": m.get("size") if m else None,
        "sha256": m.get("sha256") if m else None,
        "download": f"/firmware/{firmware.filename(m['version'])}" if m else None,
        "github": m.get("url") if m else None,
        "error": firmware.error,
        "modules": modules,
    }


@app.get("/firmware/{name}", dependencies=[Depends(auth)])
async def firmware_file(name: str) -> FileResponse:
    try:
        path = await firmware.file(name)
    except Exception as e:
        raise HTTPException(502, f"Stažení z GitHubu selhalo: {e}") from None
    if not path:
        raise HTTPException(404, "Firmware nenalezen")
    return FileResponse(path, media_type="application/octet-stream", filename=name)


@app.get("/api/rooms/{room_id}/history", dependencies=[Depends(auth)])
async def room_history(room_id: str, hours: int = 24, end: int | None = None) -> dict[str, Any]:
    if not store.room(room_id):
        raise HTTPException(404, "Místnost nenalezena")
    hours = max(1, min(hours, RETENTION_DAYS * 24))
    now = int(time.time())
    end = min(now, end or now)
    end = max(end, now - RETENTION_DAYS * 86400 + hours * 3600)
    return await asyncio.to_thread(history.query, room_id, end - hours * 3600, end)


@app.post("/api/rooms/{room_id}/control", dependencies=[Depends(auth)])
async def room_control(room_id: str, body: dict[str, Any]) -> dict[str, Any]:
    room = store.room(room_id)
    if not room:
        raise HTTPException(404, "Místnost nenalezena")
    check_control(body)
    control.app_used(room)
    try:
        sent = await control.apply(room, body)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from None
    return {"ok": True, **sent, "room": room_view(room)}


@app.post("/api/rooms/{room_id}/hold", dependencies=[Depends(auth)])
async def room_hold(room_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """How long a manual setting lasts: "next" (until the next plan segment), minutes (30–1440), "forever",
    or "resume" (back to the plan now)."""
    room = store.room(room_id)
    if not room:
        raise HTTPException(404, "Místnost nenalezena")
    h = body.get("hold")
    if h != "resume" and room.get("remote"):  # the current setting is confirmed: nothing older to go back to
        room["remote"].pop("restore", None)
        if h != "next" or not scheduler.has_plan(room):
            control.remote_end(room)
    if h == "resume":
        await scheduler.resume(room)
    elif h == "next":
        room.pop("hold", None)
    elif h == "forever":
        room["hold"] = {"forever": True}
    elif isinstance(h, (int, float)) and not isinstance(h, bool) and 1 <= h <= 1440:
        room["hold"] = {"until": time.time() + float(h) * 60, "minutes": int(h)}
    else:
        raise HTTPException(400, "hold: next | forever | resume | minuty 1–1440")
    store.save()
    return {"ok": True, "room": room_view(room)}


@app.get("/api/outdoor/history", dependencies=[Depends(auth)])
async def outdoor_history(hours: int = 24, end: int | None = None) -> dict[str, Any]:
    hours = max(1, min(hours, RETENTION_DAYS * 24))
    now = int(time.time())
    end = min(now, end or now)
    end = max(end, now - RETENTION_DAYS * 86400 + hours * 3600)
    start = end - hours * 3600
    keys = [f"src:ac:{a}" for a in sorted(registry.acs)] + [f"src:sensor:{n}" for n in sorted(registry.sensors)]
    if weather.location:
        keys.append("src:weather")

    def run():
        out = []
        for k in keys:
            q = history.query(k, start, end, max_points=480)
            if any(p["temp"] is not None for p in q["points"]):
                out.append({"key": k[4:], "points": [{"ts": p["ts"], "temp": p["temp"]} for p in q["points"]]})
        return out
    return {"start": start, "end": end, "series": await asyncio.to_thread(run)}


_geo_lock = asyncio.Lock()


@app.get("/api/geocode", dependencies=[Depends(auth)])
async def geocode(q: str) -> list[dict[str, Any]]:
    """Address suggestions while typing (Photon by komoot, OpenStreetMap data, built for search-as-you-type)."""
    q = q.strip()
    if not 3 <= len(q) <= 200:
        return []
    loc = weather.location or {"lat": 49.8, "lon": 15.5}
    async with _geo_lock:
        try:
            async with httpx.AsyncClient(timeout=8, headers={
                    "User-Agent": f"housecontrol/{cfg.version} (+https://github.com/tlkounev/housecontrol)"}) as c:
                r = await c.get(weather_mod.PHOTON_URL + "/api/", params={
                    "q": q, "limit": 7, "lat": round(loc["lat"], 1), "lon": round(loc["lon"], 1), "location_bias_scale": 0.3})
                r.raise_for_status()
                data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise HTTPException(502, f"Vyhledání adresy selhalo: {e}") from None
    return [x for x in (photon_item(f) for f in data.get("features") or []) if x]


@app.get("/api/weather/forecast", dependencies=[Depends(auth)])
async def weather_forecast(source: str = "ecmwf") -> dict[str, Any]:
    try:
        f = await weather.forecast_of(source, cfg.version)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    now = time.time()
    return {"location": weather.location is not None, "source": source,
            "sources": [{"id": k, "name": v[0]} for k, v in SOURCES.items()],
            "hourly": [h for h in f["hourly"] if h["ts"] > now - 3600], "error": f.get("error"),
            "age": round(now - f["ts"]) if f.get("ts") else None}


@app.get("/api/location", dependencies=[Depends(auth)])
async def location_get() -> dict[str, Any]:
    return {"location": weather.location, "weather": weather.public(), "error": weather.error}


@app.put("/api/location", dependencies=[Depends(auth), Depends(admin)])
async def location_put(body: dict[str, Any]) -> dict[str, Any]:
    try:
        lat, lon = body.get("lat"), body.get("lon")
        weather.set_location(None if lat in (None, "") else float(lat), None if lon in (None, "") else float(lon))
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e) or "Neplatné souřadnice") from None
    await weather.fetch()
    await weather.ensure_place(cfg.version)
    return await location_get()


# --- presence (Android app geofence) ----------------------------------------------------
@app.get("/api/presence", dependencies=[Depends(auth)])
async def presence_get(request: Request) -> dict[str, Any]:
    p = presence.public()
    if request.state.role != "admin":  # users see only their own phones, admins all (and their shared positions)
        p["devices"] = [{**d, "loc": None} for d in p["devices"] if d.get("user") == request.state.user]
    token = session_token(request)
    tvs = screens.public(authm.session_key(token) if token else None)
    p["screens"] = [d for d in tvs if request.state.role == "admin" or d["user"] == request.state.user]
    return {**p, "location": weather.location, "my_radius": presence.radius_for(request.state.user)}


def own_device(did: str, request: Request) -> dict[str, Any]:
    d = presence.data["devices"].get(did) or screens.data.get(did)
    if not d:
        raise HTTPException(404, "Zařízení nenalezeno")
    if request.state.role != "admin" and d.get("user") != request.state.user:
        raise HTTPException(403, "Cizí zařízení")
    return d


@app.put("/api/presence/devices/{did}", dependencies=[Depends(auth)])
async def presence_rename(did: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    d = own_device(did, request)
    name = str(body.get("name", "")).strip()[:40]
    if not name:
        raise HTTPException(400, "Zadej název")
    d["name"] = name
    store.save()
    return await presence_get(request)


@app.put("/api/presence", dependencies=[Depends(auth)])
async def presence_put(body: dict[str, Any], request: Request) -> dict[str, Any]:
    try:
        if "my_radius" in body:  # every user sets the radius for his own phones
            presence.set_user_radius(request.state.user, body.pop("my_radius"))
        if body and request.state.role != "admin":
            raise HTTPException(403, "Nepřítomnost pro celý dům nastavuje administrátor")
        presence.update_settings(body)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e)) from None
    return await presence_get(request)


@app.post("/api/presence/devices", dependencies=[Depends(auth)])
async def presence_register(body: dict[str, Any], request: Request) -> dict[str, Any]:
    did, token = presence.register(str(body.get("name", "")), request.state.user)
    return {"id": did, "token": token, **presence_config_for(did)}


@app.delete("/api/presence/devices/{did}", dependencies=[Depends(auth)])
async def presence_remove(did: str, request: Request) -> dict[str, Any]:
    own_device(did, request)
    if did in screens.data:
        screens.remove(did)
    elif not presence.remove(did):
        raise HTTPException(404, "Zařízení nenalezeno")
    return await presence_get(request)


def presence_config_for(did: str) -> dict[str, Any]:
    loc = weather.location or {}
    return {"enabled": presence.data["enabled"], "lat": loc.get("lat"), "lon": loc.get("lon"), "radius": presence.device_radius(did),
            "far": presence.data.get("far_radius") or 0}


def device_auth(request: Request) -> str:
    found = presence.device_for(bearer(request))
    if not found:
        raise HTTPException(401, "Neznámé zařízení")
    if from_lan(request):
        lan_address.learn(request.headers.get("host"))
    return found[0]


# --- notifications ----------------------------------------------------------------------
@app.get("/api/notify", dependencies=[Depends(auth)])
async def notify_get(request: Request) -> dict[str, Any]:
    return notify.public(request.state.user)


@app.put("/api/notify", dependencies=[Depends(auth)])
async def notify_put(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{ready: {group: bool}, rules: […], quiet: {from, to} or null}, always all of it (see notify.py)"""
    try:
        notify.set_settings(request.state.user, body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return notify.public(request.state.user)


@app.post("/api/notify/test", dependencies=[Depends(auth)])
async def notify_test(request: Request) -> dict[str, Any]:
    notify.send(request.state.user, "Housecontrol", i18n.tr("Zkušební notifikace"), urgent=True)
    return {"ok": True}


@app.post("/api/notify/devices", dependencies=[Depends(auth)])
async def notify_register(body: dict[str, Any], request: Request) -> dict[str, Any]:
    did, token = notify.register(str(body.get("name", "")), request.state.user)
    return {"id": did, "token": token}


@app.delete("/api/notify/devices/{did}", dependencies=[Depends(auth)])
async def notify_remove(did: str, request: Request) -> dict[str, Any]:
    d = notify.data["devices"].get(did)
    if not d or d["user"] != (request.state.user or ""):
        raise HTTPException(404, "Zařízení nenalezeno")
    notify.remove(did)
    return notify.public(request.state.user)


@app.post("/api/notify/pull")
async def notify_pull(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """A phone picks up its messages with its own token, see Notify.pull"""
    did = notify.device_for(bearer(request))
    if not did:
        raise HTTPException(401, "Neznámé zařízení")
    return notify.pull(did, body.get("ack"), body.get("push"))


@app.get("/api/lan", dependencies=[Depends(auth)])
async def lan_info() -> dict[str, Any]:
    """For the Android app: this backend's address in the home network and the key it proves itself with there,
    and the public address set by the administrator."""
    return {**lan_address.public(), "public": public_address.url, "domain": public_address.domain}


# --- public address and invitations to the app ---------------------------------------------
def public_view() -> dict[str, Any]:
    return {"url": public_address.url, "suggested": public_address.data.get("seen")}


@app.get("/api/public", dependencies=[Depends(admin)])
async def public_get() -> dict[str, Any]:
    return public_view()


@app.get("/api/public/ident")
async def public_ident() -> dict[str, Any]:
    return {"ident": public_address.ident}


@app.put("/api/public", dependencies=[Depends(admin)])
async def public_put(body: dict[str, Any]) -> dict[str, Any]:
    """All phones take the address over, so a wrong one must not get through unnoticed: it is checked first
    (force = the administrator insists, e.g. behind Cloudflare Access)."""
    raw = str(body.get("url") or "")[:300]
    if not raw.strip():
        public_address.set(None)
        return public_view()
    try:
        url = invite_mod.clean_url(raw)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    if body.get("force") is not True and not await public_address.check(url):
        return {**public_view(), "unverified": url}
    public_address.set(url)
    log.info("Veřejná adresa: %s", url)
    return public_view()


@app.get("/api/invite", dependencies=[Depends(admin)])
async def invite_get() -> dict[str, Any]:
    base = public_address.url or lan_address.public()["url"]
    if not base:
        raise HTTPException(409, "Nejdřív vyplň veřejnou adresu")
    link = base + invite_mod.PAGE
    return {"link": link, "home_only": invite_mod.is_home_url(base), "qr": invite_mod.qr_svg(link)}


@app.get(invite_mod.PAGE)
async def invite_page(request: Request) -> Response:
    return localized(request, "invite.html")


@app.get(invite_mod.PAGE + "/aplikace")
async def invite_apk() -> RedirectResponse:
    """The newest signed APK from GitHub releases."""
    await android_manifest(False)
    url = str((_app_manifest["m"] or {}).get("url") or "")
    if not url.startswith("https://github.com/tlkounev/housecontrol/releases/download/"):
        url = "https://github.com/tlkounev/housecontrol/releases?q=app-v&expanded=true"
    return RedirectResponse(url, 302, headers={"Cache-Control": "no-store"})


@app.get("/api/lan/proof")
async def lan_proof(request: Request, n: str = "") -> dict[str, Any]:
    """Only straight from the home network: otherwise a stranger's server could forward the app's challenge here."""
    if not from_lan(request) or not re.fullmatch(r"[0-9a-f]{32}", n):
        raise HTTPException(403, "Jen z domácí sítě")
    return {"proof": lan_address.proof(n)}


@app.get("/api/presence/config")
async def presence_config(request: Request) -> dict[str, Any]:
    return presence_config_for(device_auth(request))


def parse_loc(v: Any) -> dict[str, Any] | None:
    if v is None:
        return None
    try:
        lat, lon = float(v["lat"]), float(v["lon"])
        acc = max(0.0, min(float(v.get("acc") or 0), 100000.0))
        ts = min(float(v["ts"]) / 1000, time.time())  # the phone's fix time (ms)
    except (TypeError, KeyError, ValueError):
        raise HTTPException(400, "Neplatná poloha") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(400, "Neplatná poloha")
    return {"lat": round(lat, 6), "lon": round(lon, 6), "acc": round(acc), "ts": ts}


@app.post("/api/presence/report")
async def presence_report(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    did = device_auth(request)
    if "home" in body and not isinstance(body["home"], bool):
        raise HTTPException(400, "home musí být true/false")
    if "loc" in body:  # the owner shares the position with administrators (null = sharing turned off)
        presence.set_loc(did, parse_loc(body["loc"]))
    presence.set_far(did, body.get("far"))
    was = presence.away
    # straight through the home network = the phone is at home, whatever its position says
    lan = True if from_lan(request) else (False if body.get("lan") is False else None)
    presence.report(did, body.get("home"), lan)
    if presence.away != was:
        log.info("Nepřítomnost: %s", "nikdo není doma" if presence.away else "někdo je doma")
        control.sent.clear()  # apply right away, not after the usual resend interval
        for room in store.rooms:
            await control.tick_room(room)
            await control.tick_away(room)
            await control.tick_heater(room, force=True)
    return {"ok": True, "away": presence.away, **presence_config_for(did)}


# --- plugins and their devices ----------------------------------------------------------------
_plugin_lock = asyncio.Lock()


def plugin_errors(e: Exception) -> HTTPException:
    return HTTPException(400, str(e) or type(e).__name__)


async def confirm_password(request: Request, password: Any) -> None:
    """A plugin is somebody's program: a signed-in phone alone is not enough to install one."""
    if not authm.enabled:
        return
    user = request.state.user
    if not user or user == "api" and not authm.find("api"):
        raise HTTPException(403, "Plugin může nainstalovat jen přihlášený administrátor")
    client = client_addr(request)
    wait = authm.begin_attempt(client, user, count_user=not from_lan(request))
    if wait:
        raise HTTPException(429, f"Příliš mnoho pokusů – zkus to za {wait} s")
    if not await check_password(user, str(password or "")[:200]):
        raise HTTPException(403, "Špatné heslo")
    authm.attempt_ok(client, user)


@app.get("/api/plugins", dependencies=[Depends(admin)])
async def plugins_get() -> dict[str, Any]:
    return plugins.public()


@app.get("/api/plugins/catalog", dependencies=[Depends(admin)])
async def plugins_catalog() -> list[dict[str, Any]]:
    try:
        return await plugins.catalog()
    except Exception as e:
        raise HTTPException(502, f"Katalog se nepodařilo načíst: {type(e).__name__}") from None


@app.post("/api/plugins/inspect", dependencies=[Depends(admin)])
async def plugins_inspect(body: dict[str, Any]) -> dict[str, Any]:
    """What a plugin (from the catalogue or a file) wants, before anything of it runs."""
    try:
        source = await plugins.from_catalog(str(body["catalog"])) if body.get("catalog") else str(body.get("source") or "")
        return {**plugins.inspect(source), "source": source, "official": await plugins.is_official(source)}
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Stažení pluginu selhalo: {type(e).__name__}") from None
    except ValueError as e:
        raise plugin_errors(e) from None


@app.post("/api/plugins/install", dependencies=[Depends(admin)])
async def plugins_install(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    await confirm_password(request, body.get("password"))
    source = str(body.get("source") or "")
    try:
        async with _plugin_lock:
            official = await plugins.is_official(source)
            info = await plugins.install(source, "catalog" if official else "upload")
    except PluginError as e:
        raise plugin_errors(e) from None
    return {"ok": True, "id": info["manifest"]["id"]}


@app.put("/api/plugins/{pid}/settings", dependencies=[Depends(admin)])
async def plugins_settings(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        plugins.set_settings(pid, body)
    except PluginError as e:
        raise plugin_errors(e) from None
    return plugins.public()


def rooms_with(devices: set[str]) -> list[str]:
    return [r["name"] for r in store.rooms if devices & {(r.get("heater") or {}).get("device"), *heating.valves_of(r)}]


@app.delete("/api/plugins/{pid}", dependencies=[Depends(admin)])
async def plugins_delete(pid: str) -> dict[str, Any]:
    used = rooms_with({d["id"] for d in plugins.devices if d["plugin"] == pid})
    used += [r["name"] for r in store.rooms if (s := registry.sensors.get(r.get("sensor") or "")) and s.plugin == pid]
    used += [r["name"] for r in store.rooms if (a := registry.acs.get(r.get("ac") or "")) and a.plugin == pid]
    if used:
        raise HTTPException(409, f"Plugin používají místnosti: {', '.join(sorted(set(used)))}")
    try:
        async with _plugin_lock:
            await plugins.remove(pid)
    except KeyError:
        raise HTTPException(404, "Plugin není nainstalovaný") from None
    return plugins.public()


@app.post("/api/plugins/{pid}/login", dependencies=[Depends(admin)])
async def plugins_login(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    """{user} = the vendor sends a code, {user, code} = the devices of the account. Errors as a normal answer, see devices_test."""
    user, code = str(body.get("user") or "").strip(), str(body.get("code") or "").strip()
    if not 3 <= len(user) <= 200 or len(code) > 40:
        return {"ok": False, "error": "Vyplň přihlašovací údaje"}
    try:
        return {"ok": True, "devices": await plugins.login(pid, user, code)}
    except PluginError as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/plugins/{pid}/signin", dependencies=[Depends(admin)])
async def plugins_signin(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    """{config: values of the fields "device" and "signin"} → the devices that were added; errors as a normal answer, see devices_test"""
    try:
        return {"ok": True, "devices": await plugins.signin(pid, body.get("config") or {})}
    except PluginError as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/devices/test", dependencies=[Depends(admin)])
async def devices_test(body: dict[str, Any]) -> dict[str, Any]:
    # errors as a normal answer: a 5xx status can be replaced by a proxy (Cloudflare) and the reason lost
    try:
        return {"ok": True, **await plugins.test(str(body.get("plugin")), body.get("config") or {}, body.get("id"), body.get("kind"))}
    except PluginError as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/devices", dependencies=[Depends(admin)])
async def devices_save(body: dict[str, Any]) -> dict[str, Any]:
    did = body.get("id")
    d = plugins.device(str(did)) if did else None
    if did and not d:
        raise HTTPException(404, "Zařízení neexistuje")
    look = tile_look(body)
    try:
        saved = plugins.save_device(d["plugin"] if d else str(body.get("plugin")), d["kind"] if d else str(body.get("kind", "plug")),
                                    str(body.get("name", "")), body.get("config") or {}, did, body.get("info"))
    except PluginError as e:
        raise plugin_errors(e) from None
    if look:
        saved.update(look)
        store.save()
    return {"ok": True, "id": saved["id"]}


@app.delete("/api/devices/{did}", dependencies=[Depends(admin)])
async def devices_delete(did: str) -> dict[str, Any]:
    used = rooms_with({did})
    if did in (store.data.get("alarm") or {}).get("sirens", []):
        raise HTTPException(409, "Zařízení používá alarm jako sirénu")
    if used:
        raise HTTPException(409, f"Zařízení používá místnost {', '.join(used)}")
    try:
        plugins.delete_device(did)
    except KeyError:
        raise HTTPException(404, "Zařízení neexistuje") from None
    except PluginError as e:
        raise plugin_errors(e) from None
    return plugins.public()


# --- vacuum cleaners --------------------------------------------------------------------
@app.post("/api/vacuums/{did}/control", dependencies=[Depends(auth)])
async def vacuum_control(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """{action: start | pause | dock}, {suction: …} or {mop: one of the offered values}."""
    d = plugins.device(did)
    if not d or d["kind"] != "vacuum":
        raise HTTPException(404, "Vysavač nenalezen")
    v = sink.vacuum_view(d)
    levels = {k: [x["value"] for x in v[k + "s"]] for k in ("suction", "mop")}
    known = body.get("action") in ("start", "pause", "dock") or any(body.get(k) in allowed for k, allowed in levels.items())
    if len(body) != 1 or not known:
        raise HTTPException(400, "Neplatný příkaz pro vysavač")
    try:
        await plugins.set_vacuum(d, body)
    except PluginError as e:
        raise plugin_errors(e) from None
    return sink.vacuum_view(d)


def validate_cleaning(entries: Any, v: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(entries, list) or len(entries) > 20 or not all(isinstance(e, dict) for e in entries):
        raise HTTPException(400, "Plán úklidu musí být seznam (max. 20 spuštění)")
    out, ids = [], set()
    for e in entries:
        t, when, days = str(e.get("time") or ""), e.get("when", "always"), e.get("days")
        if not TIME_RE.match(t):
            raise HTTPException(400, "Zadej čas spuštění")
        if when not in ("always", "away"):
            raise HTTPException(400, "Neplatná podmínka úklidu")
        if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
            raise HTTPException(400, "Každé spuštění musí mít aspoň jeden den")
        end = str(e.get("end") or "24:00") if when == "away" else None
        if end and (not (end == "24:00" or TIME_RE.match(end)) or end <= t):
            raise HTTPException(400, f"Úklid {t}–{end}: konec musí být po začátku")
        x = {"id": str(e.get("id") or new_id())[:40], "enabled": bool(e.get("enabled", True)), "days": sorted(set(days)),
             "time": t, "when": when, "end": end}
        if x["id"] in ids:
            x["id"] = new_id()
        ids.add(x["id"])
        for k in ("suction", "mop"):
            val = e.get(k) or None
            # what the plan already has stays also while the vacuum cleaner is unavailable and offers nothing
            allowed = [o["value"] for o in v[k + "s"]] + [o.get(k) for o in v["schedule"]]
            if val is not None and val not in allowed:
                raise HTTPException(400, "Neplatné nastavení úklidu")
            x[k] = val
        out.append(x)
    return sorted(out, key=lambda x: (x["days"][0], x["time"]))


@app.put("/api/vacuums/{did}/schedule", dependencies=[Depends(auth)])
async def vacuum_schedule(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """{schedule: [...], far_radius: metres or null = the radius of each user}"""
    d = plugins.device(did)
    if not d or d["kind"] != "vacuum":
        raise HTTPException(404, "Vysavač nenalezen")
    new, old = validate_cleaning(body.get("schedule"), sink.vacuum_view(d)), d.get("schedule") or []
    if "far_radius" in body:
        try:
            presence.set_far_radius(body["far_radius"])
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
    d["schedule"] = new
    clear_done(d, old, scheduler.now())
    store.save()
    return sink.vacuum_view(d)


# --- cars -------------------------------------------------------------------------------
@app.post("/api/cars/{did}/control", dependencies=[Depends(auth)])
async def car_control(did: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{vent: true | false}: ventilation of a parked car, when it can be started from afar"""
    d = plugins.device(did)
    if not d or d["kind"] != "car":
        raise HTTPException(404, "Zařízení nenalezeno")
    if not isinstance(body.get("vent"), bool) or sink.car_view(d).get("vent") is None:
        raise HTTPException(400, "Neplatný příkaz")
    try:
        await plugins.car_vent(d, body["vent"])
    except PluginError as e:
        raise plugin_errors(e) from None
    log.info("%s: větrání %s (%s)", d["name"], "zapnuto" if body["vent"] else "vypnuto", request.state.user)
    return sink.car_view(d, request.state.role == "admin")


# --- televisions ------------------------------------------------------------------------
def tv_device(did: str) -> dict[str, Any]:
    d = plugins.device(did)
    if not d or d["kind"] != "tv":
        raise HTTPException(404, "Televize nenalezena")
    return d


@app.post("/api/tvs/{did}/control", dependencies=[Depends(auth)])
async def tv_control(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """{key, how: press | down | up}, {text: the whole content of the text field} or {input: a value from /inputs}"""
    d = tv_device(did)
    key, how, text, inp = body.get("key"), body.get("how", "press"), body.get("text"), body.get("input")
    try:
        if key in TV_KEYS and how in ("press", "down", "up"):
            await plugins.tv_key(d, key, how)
        elif isinstance(text, str) and len(text) <= 500:
            await plugins.tv_text(d, text)
        elif isinstance(inp, str) and 0 < len(inp) <= 300:
            await plugins.tv_input(d, inp)
        else:
            raise HTTPException(400, "Neplatný příkaz pro televizi")
    except PluginError as e:
        raise plugin_errors(e) from None
    return {"ok": True}


@app.get("/api/tvs/{did}/inputs", dependencies=[Depends(auth)])
async def tv_inputs(did: str) -> list[dict[str, str]]:
    try:
        return await plugins.tv_inputs(tv_device(did))
    except PluginError as e:
        raise plugin_errors(e) from None


# --- lights -----------------------------------------------------------------------------
def light_device(did: str) -> dict[str, Any]:
    d = plugins.device(did)
    if not d or not is_light(d):
        raise HTTPException(404, "Světlo nenalezeno")
    return d


def light_command(v: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """{on, brightness: 1–100 %, temp: K} – only what is to change; v = the light or the joined lights as the UI sees them."""
    cmd: dict[str, Any] = {}
    for k, val in body.items():
        if k == "on" and isinstance(val, bool):
            cmd[k] = val
        elif k in ("brightness", "temp") and isinstance(val, (int, float)) and not isinstance(val, bool):
            if not v["can"][k]:
                raise HTTPException(400, "Tohle světlo neumí měnit jas" if k == "brightness" else "Tohle světlo neumí měnit teplotu bílé")
            lo, hi = (1, 100) if k == "brightness" else (v["temp_min"], v["temp_max"])
            if not lo <= val <= hi:
                raise HTTPException(400, f"Hodnota musí být {lo}–{hi}")
            cmd[k] = round(val)
        else:
            raise HTTPException(400, "Neplatný příkaz pro světlo")
    if not cmd:
        raise HTTPException(400, "Neplatný příkaz pro světlo")
    return cmd


@app.post("/api/lights/{did}/control", dependencies=[Depends(auth)])
async def light_control(did: str, body: dict[str, Any]) -> dict[str, Any]:
    d = light_device(did)
    cmd = light_command(sink.light(d), body)
    lights_by_hand([did])
    try:
        await plugins.set_light(d, cmd)
    except PluginError as e:
        raise plugin_errors(e) from None
    return sink.light(d)


@app.put("/api/lights/{did}/settings", dependencies=[Depends(admin)])
async def light_settings(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """What the light can do; the sliders in the UI follow it."""
    d = light_device(did)
    if not body or not set(body) <= {"brightness", "temp"} or not all(isinstance(x, bool) for x in body.values()):
        raise HTTPException(400, "Neplatné nastavení světla")
    d["can"] = {**(d.get("can") or {}), **body}
    store.save()
    return sink.light(d)


@app.put("/api/devices/{did}/light", dependencies=[Depends(admin)])
async def device_light(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """A switch in the wall that controls a light then behaves like a light."""
    d = plugins.device(did)
    if not d or d["kind"] != "plug":
        raise HTTPException(404, "Spínač nenalezen")
    if not isinstance(body.get("light"), bool):
        raise HTTPException(400, "light musí být true/false")
    if body["light"] and sink.in_gate(did):
        raise HTTPException(400, "Tohle relé ovládá bránu")
    if body["light"] and sink.used(did):
        raise HTTPException(400, "Tenhle spínač je topením v místnosti, nejdřív ho z ní odeber")
    d["light"] = body["light"]
    if not d["light"]:
        lights_by_hand([did])
    store.save()
    return {"ok": True}


# --- tiles with lights: one or more lights under one name -------------------------------
def light_tile(tid: str) -> dict[str, Any]:
    t = next((t for t in store.data.get("light_tiles", []) if t["id"] == tid), None)
    if not t:
        raise HTTPException(404, "Dlaždice nenalezena")
    return t


def light_tile_view(t: dict[str, Any]) -> dict[str, Any]:
    return {**sink.light_tile(t), **light_plan.view(t)}


def light_tile_body(body: dict[str, Any]) -> dict[str, Any]:
    name, ids = str(body.get("name") or "").strip(), body.get("lights")
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Název musí mít 1–40 znaků")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 50:
        raise HTTPException(400, "Vyber aspoň jedno světlo")
    for i in ids:
        light_device(str(i))
    out = {"name": name, "lights": list(dict.fromkeys(ids)), **tile_look(body)}
    if "remotes" in body:
        known = {d["id"] for d in plugins.devices if d["kind"] == "remote"}
        if not isinstance(body["remotes"], list) or not all(isinstance(i, str) and i in known for i in body["remotes"]):
            raise HTTPException(400, "Ovladač nenalezen")
        out["remotes"] = list(dict.fromkeys(body["remotes"]))
    if "motion" in body:
        m = body["motion"]
        if m is not None:
            s = registry.sensors.get(str(m.get("sensor"))) if isinstance(m, dict) else None
            minutes = m.get("minutes", 5) if s and s.motion else None
            if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 240:
                raise HTTPException(400, "Vyber pohybový senzor a dobu 1–240 minut")
            m = {"sensor": s.name, "minutes": minutes}
        out["motion"] = m
    return out


def take_remotes(t: dict[str, Any]) -> None:
    """A remote controls one tile: the one it was given to last."""
    for other in store.data["light_tiles"]:
        if other is not t and other.get("remotes"):
            other["remotes"] = [i for i in other["remotes"] if i not in t.get("remotes", [])]
    store.data["remote_for"] = {r: k for r, k in store.data.get("remote_for", {}).items() if r not in t.get("remotes", [])}


@app.post("/api/light-tiles", dependencies=[Depends(admin)])
async def light_tile_add(body: dict[str, Any]) -> dict[str, Any]:
    t = {"id": "lt_" + secrets.token_hex(4), **light_tile_body(body)}
    store.data.setdefault("light_tiles", []).append(t)
    take_remotes(t)
    store.save()
    return light_tile_view(t)


@app.put("/api/light-tiles/{tid}", dependencies=[Depends(admin)])
async def light_tile_edit(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    t = light_tile(tid)
    t.update(light_tile_body(body))
    take_remotes(t)
    motion.edited(tid, (t.get("motion") or {}).get("minutes", 0))
    store.save()
    return light_tile_view(t)


@app.delete("/api/light-tiles/{tid}", dependencies=[Depends(admin)])
async def light_tile_delete(tid: str) -> dict[str, Any]:
    store.data["light_tiles"].remove(light_tile(tid))
    motion.edited(tid)
    store.save()
    return {"ok": True}


@app.put("/api/light-tiles/{tid}/schedule", dependencies=[Depends(auth)])
async def light_tile_schedule(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    """{schedule: [...]}, see light_plan.py; a segment that applies right now is used at once"""
    t = light_tile(tid)
    try:
        t["schedule"] = validate_lights(body.get("schedule"), sink.light_tile(t), bool(weather.location))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    store.save()
    await light_plan.tick()
    return light_tile_view(t)


@app.post("/api/light-tiles/{tid}/hold", dependencies=[Depends(auth)])
async def light_tile_hold(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    """How long the setting made by hand lasts, as in a room: "next", minutes (1–1440), "forever" or "resume"."""
    t = light_tile(tid)
    h = body.get("hold")
    if h == "resume":
        await light_plan.resume(t)
    elif h in ("next", "forever") or isinstance(h, (int, float)) and not isinstance(h, bool) and 1 <= h <= 1440:
        lights_by_hand(t["lights"])
        light_plan.hold(t, None if isinstance(h, str) else round(h), h == "forever")
    else:
        raise HTTPException(400, "hold: next | forever | resume | minuty 1–1440")
    return light_tile_view(t)


@app.post("/api/light-tiles/{tid}/control", dependencies=[Depends(auth)])
async def light_tile_control(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    """The same command as for one light. Brightness and white change only the lights that are on; brightness with all off turns them on."""
    t = light_tile(tid)
    v = sink.light_tile(t)
    cmd = light_command(v, body)
    lights_by_hand([x["id"] for x in v["lights"]])
    lit = [x for x in v["lights"] if x["on"] and x["online"]]
    jobs = []
    for x in v["lights"]:
        c: dict[str, Any] = {}
        if "on" in cmd:
            c["on"] = cmd["on"]
        elif lit and x not in lit or not x["online"]:
            continue
        elif not lit and "brightness" in cmd:
            c["on"] = True
        if "brightness" in cmd and x["can"]["brightness"]:
            c["brightness"] = cmd["brightness"]
        if "temp" in cmd and x["can"]["temp"]:
            c["temp"] = max(x["temp_min"], min(x["temp_max"], cmd["temp"]))
        if c:
            jobs.append((x["name"], plugins.set_light(light_device(x["id"]), c)))
    failed = []
    for (name, _), r in zip(jobs, await asyncio.gather(*(j for _, j in jobs), return_exceptions=True), strict=True):
        if isinstance(r, PluginError):
            failed.append(f"{name}: {r}")
        elif isinstance(r, BaseException):
            raise r
    if failed:
        raise HTTPException(400, "; ".join(failed))
    return light_tile_view(t)


# --- tiles with sensors: opened doors and windows, smoke and CO, air ---------------------
def sensor_tile(tid: str) -> dict[str, Any]:
    t = next((t for t in store.data.get("sensor_tiles", []) if t["id"] == tid), None)
    if not t:
        raise HTTPException(404, "Dlaždice nenalezena")
    return t


def sensor_tile_body(body: dict[str, Any], old: dict[str, Any] | None = None) -> dict[str, Any]:
    name, names, kind = str(body.get("name") or "").strip(), body.get("sensors"), old["kind"] if old else body.get("kind")
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Název musí mít 1–40 znaků")
    if kind not in sensing.TILE_KINDS:
        raise HTTPException(400, "Neznámý druh dlaždice")
    if not isinstance(names, list) or len(names) > 50 or not all(isinstance(n, str) for n in names):
        raise HTTPException(400, "Vyber aspoň jeden senzor")
    for n in names:
        s = registry.sensors.get(n)
        if (not s or not set(sensing.TILE_KINDS[kind]) & {*s.measures, *s.data}) and n not in (old or {}).get("sensors", []):
            raise HTTPException(400, "Vyber aspoň jeden senzor")
    return {"name": name, "kind": kind, "sensors": list(dict.fromkeys(names)), **tile_look(body)}


@app.post("/api/sensor-tiles", dependencies=[Depends(admin)])
async def sensor_tile_add(body: dict[str, Any]) -> dict[str, Any]:
    t = {"id": "st_" + secrets.token_hex(4), **sensor_tile_body(body)}
    store.data.setdefault("sensor_tiles", []).append(t)
    store.save()
    return sensor_tile_view(t)


@app.put("/api/sensor-tiles/{tid}", dependencies=[Depends(admin)])
async def sensor_tile_edit(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    t = sensor_tile(tid)
    t.update(sensor_tile_body(body, t))
    store.save()
    return sensor_tile_view(t)


@app.delete("/api/sensor-tiles/{tid}", dependencies=[Depends(admin)])
async def sensor_tile_delete(tid: str) -> dict[str, Any]:
    store.data["sensor_tiles"].remove(sensor_tile(tid))
    store.save()
    return {"ok": True}


@app.get("/api/sensor-tiles/{tid}/log", dependencies=[Depends(auth)])
async def sensor_tile_log(tid: str, hours: int = 24) -> dict[str, Any]:
    """What happened (newest first), or the measured air: {sensor: {co2: [{ts, v}], …}}"""
    t = sensor_tile(tid)
    if t["kind"] == "air":
        hours = max(1, min(hours, 24 * 30))
        return {"air": await asyncio.to_thread(lambda: {n: events.air(n, hours) for n in t["sensors"]})}
    keys = {f"sensor:{n}:{k}": (n, k) for n in t["sensors"] for k in sensing.TILE_KINDS[t["kind"]]}
    return {"events": [{"sensor": keys[e["key"]][0], "what": keys[e["key"]][1], "ts": e["ts"], "on": e["value"] == "1"}
                       for e in events.of(list(keys))]}


# --- blinds, garden, solar panels, appliances: see things.py ------------------------------
def thing(tid: str) -> dict[str, Any]:
    t = next((t for t in store.data.get("things", []) if t["id"] == tid), None)
    if not t:
        raise HTTPException(404, "Dlaždice neexistuje")
    return t


def thing_body(body: dict[str, Any], kind: Any, old: bool = False) -> dict[str, Any]:
    name, did = str(body.get("name") or "").strip(), body.get("device")
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Název musí mít 1–40 znaků")
    if not isinstance(kind, str) or not things.takes(kind) and not (old and did is None):  # an old one: its plugin was removed
        raise HTTPException(400, "Neznámý druh dlaždice")
    if did is not None:
        d = plugins.device(did) if isinstance(did, str) else None
        if not d or not things.fits(kind, d["kind"]):
            raise HTTPException(400, "Zařízení se k téhle dlaždici nehodí")
        if d["kind"] == "plug" and any((r.get("heater") or {}).get("device") == did for r in store.rooms):
            raise HTTPException(400, "Tahle zásuvka ovládá topení v místnosti")  # the room turns it on and off itself
        if sink.in_gate(did):
            raise HTTPException(400, "Tohle relé ovládá bránu")
    return {"kind": kind, "name": name, "device": did, **(camera_body(body) if kind in things.CAMERAS else {}),
            **(soil_body(body) if kind == "irrigation" else {}), **tile_look(body)}


def soil_body(body: dict[str, Any]) -> dict[str, Any]:
    name = body.get("soil") or None
    if name is not None and (not isinstance(name, str) or not soil_sensor(name)):
        raise HTTPException(400, "Čidlo neexistuje")
    return {"soil": name}


def soil_sensor(name: str) -> bool:
    s = registry.sensors.get(name)
    return bool(s) and "soil" in {*s.measures, *s.data}


async def water_ends(t: dict[str, Any]) -> None:
    """Before its tile goes away: nobody else would close the valve."""
    if t["id"] in irrigation.open:
        try:
            await irrigation.stop(t)
        except Exception:
            raise HTTPException(409, "Nejdřív zastav zalévání") from None
    irrigation.forget(t["id"])


def camera_body(body: dict[str, Any]) -> dict[str, Any]:
    """gate = a gate or a lock with a tile that is offered next to the picture"""
    gate = body.get("gate") or None
    if gate is not None:
        d = plugins.device(gate) if isinstance(gate, str) else None
        if not d or d["kind"] not in ("gate", "lock"):
            raise HTTPException(400, "Vyber bránu nebo zámek")
    return {"gate": gate}


def tile_renamed(old: str, new: str) -> None:
    """Another key of the same tile: it stays where everybody has it."""
    for ui in (ui_settings(), *store.data.get("layouts", {}).values()):
        for k in ("tile_order", "hidden_tiles"):
            if old in (ui.get(k) or []):
                ui[k] = [new if x == old else x for x in ui[k] if x != new]
        if old in (ui.get("tile_area") or {}):
            ui["tile_area"][new] = ui["tile_area"].pop(old)
    access.renamed(old, new)
    for p in store.data.get("panels", {}).values():
        p["tiles"] = list(dict.fromkeys(new if x == old else x for x in p["tiles"]))


def thing_saved(t: dict[str, Any]) -> dict[str, Any]:
    """A gate, a television … that has got its device is from now on the tile of that device."""
    if t["device"] and t["kind"] in things.WAITING:
        d = plugins.device(t["device"])
        d.update(**({"label": t["name"], "tile": True} if d["kind"] in ("gate", "lock") else {"name": t["name"]}),
                 **{k: t[k] for k in ("icon", "show") if k in t})
        store.data["things"] = [x for x in store.data["things"] if x["id"] != t["id"]]
        tile_renamed("thing:" + t["id"], f"{d['kind']}:{d['id']}")
        store.save()
        return {"ok": True, "key": f"{d['kind']}:{d['id']}"}
    store.save()
    return {"ok": True, "key": "thing:" + t["id"]}


async def thing_ready(t: dict[str, Any]) -> dict[str, Any]:
    d = plugins.device(t["device"]) if t["device"] else None
    if d and d["kind"] == "plug" and not d.get("auto"):
        await plugins.ask_plug(d)
    return thing_saved(t)


@app.post("/api/things", dependencies=[Depends(admin)])
async def thing_add(body: dict[str, Any]) -> dict[str, Any]:
    """{kind: things.TILES, name, icon, show, device: id of a device or null}"""
    t = {"id": "th_" + secrets.token_hex(4), **thing_body(body, body.get("kind"))}
    if t["kind"] == "doorbell":
        t["token"] = secrets.token_urlsafe(24)
    store.data.setdefault("things", []).append(t)
    return await thing_ready(t)


@app.put("/api/things/{tid}", dependencies=[Depends(admin)])
async def thing_edit(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    t = thing(tid)
    new = thing_body(body, t["kind"], True)
    if t["kind"] == "irrigation" and new["device"] != t.get("device"):
        await water_ends(t)
    t.update(new)
    return await thing_ready(t)


@app.delete("/api/things/{tid}", dependencies=[Depends(admin)])
async def thing_delete(tid: str) -> dict[str, Any]:
    await water_ends(thing(tid))
    store.data["things"].remove(thing(tid))
    buttons.forget("thing:" + tid)
    buttons.forget("ring:" + tid)
    store.save()
    return {"ok": True}


async def thing_go(tid: str, action: Any, value: Any = None) -> None:
    t = thing(tid)
    d = plugins.device(t["device"]) if t.get("device") else None
    if not d:
        raise HTTPException(409, "Dlaždice zatím nemá zařízení")
    try:
        kind = "irrigation" if t["kind"] == "irrigation" else d["kind"]
        can = things.ACTIONS[kind] if d["kind"] == "plug" else (d.get("info") or {}).get("can") or []
        value = things.command(kind, can, action, value)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    shown = value
    if (d["kind"], action) in things.CHOICE and value is not None:
        offered = {x["value"] for x in sink.things.get(d["id"], {}).get(things.CHOICE[d["kind"], action]) or []}
        if not offered >= set(value if isinstance(value, list) else [value]):
            raise HTTPException(400, "Tenhle program nebo zónu zařízení nenabízí")
    if action == "station":  # the plugin gets its address
        x = next((x for x in store.data.get("stations", []) if x["id"] == value), None)
        if not x:
            raise HTTPException(404, "Stanice už neexistuje")
        value, shown = {"url": x["url"], "name": x["name"]}, x["name"]
    before = dict(sink.things.get(d["id"], {}))
    try:
        if kind == "irrigation":
            await (irrigation.start(t, round(value)) if action == "start" else irrigation.stop(t))
        elif d["kind"] == "plug":
            await plugins.set_light(d, {"on": action == "on"})
        else:
            await plugins.set_thing(d, action, value)
    except PluginError as e:
        raise plugin_errors(e) from None
    log.info("%s: %s%s", t["name"], action, "" if shown is None else f" {shown}")
    if d["kind"] == "cover" and action in ("open", "close") and sink.things.get(d["id"], {}).get("state") == before.get("state"):
        goal = "open" if action == "open" else "closed"  # until it reports something itself
        if before.get("state") != goal:
            sink.thing_state(d["id"], {"state": "opening" if action == "open" else "closing"})


@app.put("/api/things/{tid}/schedule", dependencies=[Depends(auth)])
async def thing_schedule(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    """{schedule: [{id, enabled, days, at, minutes}], skip: {rain, soil}} of irrigation, see irrigation.py"""
    t = thing(tid)
    if t["kind"] != "irrigation":
        raise HTTPException(404, "Dlaždice neexistuje")
    try:
        irrigation.planned(t, *irrigation_mod.plan(body, weather.location is not None))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    store.save()
    return thing_view(t)


@app.post("/api/things/{tid}/control", dependencies=[Depends(auth)])
async def thing_control(tid: str, body: dict[str, Any]) -> dict[str, Any]:
    """{action: things.ACTIONS, value: a number or a text when the action needs one}"""
    await thing_go(tid, body.get("action"), body.get("value"))
    return thing_view(thing(tid))


# --- cameras and doorbells, see cameras.py --------------------------------------------------
def camera(tid: str) -> dict[str, Any]:
    t = thing(tid)
    d = plugins.device(t["device"]) if t.get("device") else None
    if not d or d["kind"] != "camera":
        raise HTTPException(409, "Dlaždice zatím nemá zařízení")
    return d


@app.get("/api/things/{tid}/picture", dependencies=[Depends(auth)])
async def camera_picture(tid: str) -> Response:
    """What the camera sees, at most a few seconds old; the same for everybody who asks at that moment."""
    try:
        data, at = await cameras.picture(camera(tid))
    except cameras_mod.CameraError as e:
        raise HTTPException(424, str(e)) from None  # not 5xx: a proxy would replace the reason with its own page
    return Response(data, media_type=cameras_mod.kind_of(data), headers={"Cache-Control": "no-store", "X-Taken": str(round(at)),
                                                                         "Content-Security-Policy": "default-src 'none'; sandbox"})


@app.get("/api/things/{tid}/live", dependencies=[Depends(auth)])
async def camera_live(tid: str) -> StreamingResponse:
    """Blocks of camera_worker.py, as long as the page reads them"""
    try:
        blocks = await cameras.live(camera(tid))
    except cameras_mod.CameraError as e:
        raise HTTPException(424, str(e)) from None  # not 5xx: a proxy would replace the reason with its own page
    return StreamingResponse(blocks, media_type="application/octet-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


async def ring_picture(t: dict[str, Any]) -> bytes | None:
    d = plugins.device(t["device"]) if t.get("device") else None
    return (await cameras.picture(d, True))[0] if d and d["kind"] == "camera" else None


def ring_tell(t: dict[str, Any], key: str | None) -> None:
    """To the phones of those who see the tile, at any time of the day."""
    for user in {d["user"] for d in notify.data["devices"].values()}:
        if notify.settings(user)["ready"]["doorbell"] and f"thing:{t['id']}" not in access.hidden(user):
            lang = store.data.get("langs", {}).get(user) or i18n.SOURCE
            notify.send(user, t["name"], i18n.tr("Někdo zvoní", lang), True, open=f"thing:{t['id']}", **({"picture": key} if key else {}))


@app.get("/api/notify/picture/{key}")
async def notify_picture(key: str, request: Request) -> Response:
    """The picture of a ring for a phone, with its own token like notify_pull"""
    did = notify.device_for(bearer(request))
    if not did:
        raise HTTPException(401, "Neznámé zařízení")
    got = await doorbells.shot(key)
    if not got or f"thing:{got[0]}" in access.hidden(notify.data["devices"][did]["user"]):
        raise HTTPException(404, "Obrázek už není")
    return Response(got[1], media_type=cameras_mod.kind_of(got[1]), headers={"Cache-Control": "no-store"})


@app.get("/api/things/{tid}/ring", dependencies=[Depends(admin)])
async def ring_address(tid: str) -> dict[str, Any]:
    """What a doorbell opens when somebody rings; {path, url: in the home network}"""
    t = thing(tid)
    if t["kind"] != "doorbell":
        raise HTTPException(404, "Dlaždice nenalezena")
    return {"path": "/api/ring/" + t["token"], "url": (lan_address.public()["url"] or "") + "/api/ring/" + t["token"]}


@app.post("/api/things/{tid}/ring", dependencies=[Depends(admin)])
async def ring_try(tid: str) -> dict[str, Any]:
    """A trial: the same as when somebody rings"""
    t = thing(tid)
    if t["kind"] != "doorbell":
        raise HTTPException(404, "Dlaždice nenalezena")
    doorbells.ring(t)
    return thing_view(t)


@app.get("/api/ring/{token}")
@app.post("/api/ring/{token}")
async def ring_called(token: str) -> dict[str, Any]:
    """Opened by the doorbell itself, which cannot sign in: it knows the secret address"""
    if not doorbells.called(token):
        raise HTTPException(404, "Dlaždice nenalezena")
    return {"ok": True}


@app.get("/api/stations", dependencies=[Depends(admin)])
async def stations_get() -> list[dict[str, str]]:
    """Internet radios, the same for all speakers: [{id, name, url}]"""
    return store.data.get("stations", [])


@app.put("/api/stations", dependencies=[Depends(admin)])
async def stations_put(body: list[dict[str, Any]]) -> list[dict[str, str]]:
    try:
        store.data["stations"] = things.stations(body, new_id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    store.save()
    return store.data["stations"]


@app.get("/api/things/{tid}/log", dependencies=[Depends(auth)])
async def thing_log(tid: str, hours: int = 24) -> dict[str, Any]:
    """The power of solar panels or of an electricity meter, or what a plugin wants in a chart: {power: [{ts, v}]}"""
    t, hours = thing(tid), max(1, min(hours, 24 * 30))
    own = custom.kinds.get(t["kind"])
    got = await asyncio.to_thread(events.air, f"thing:{t.get('device')}", hours) if own or t["kind"] in ("solar", "electricity") else {}
    return {k: got.get(k, []) for k in ([k for k, v in own["values"].items() if v.get("chart")] if own else ["power"])}


# --- scenes, see scenes.py ---------------------------------------------------------------
def scene_target(kind: str, i: str) -> dict[str, Any] | None:
    """What a scene can set, as the UI sees it."""
    if kind == "alarm":
        return {"name": "Alarm"} if alarm.cfg and i == "all" else None
    if kind == "room":
        r = store.room(i)
        return {"name": r["name"], "ac": r.get("ac"), "heater": r.get("heater")} if r and (r.get("ac") or r.get("heater")) else None
    if kind == "thing":
        t = next((t for t in store.data.get("things", []) if t["id"] == i), None)
        return thing_view(t) if t else None
    d = plugins.device(i)
    if d and kind == "light" and is_light(d):
        return sink.light(d)
    return sink.tv_view(d) if d and kind == "tv" and d["kind"] == "tv" else None


async def scene_tv(did: str, want: dict[str, Any]) -> None:
    """A television has only one button for on and off, so it is pressed only when it is needed."""
    if bool(sink.tv_view(tv_device(did)).get("on")) != want["on"]:
        await tv_control(did, {"key": "power"})


async def scene_thing(tid: str, want: dict[str, Any]) -> None:
    for action, value in want["do"]:
        await thing_go(tid, action, value)


async def scene_room(rid: str, want: dict[str, Any]) -> None:
    room = store.room(rid)
    cmd = {k: v for k, v in ROOM_MODES.get(want["mode"], {}).items() if room.get("ac") or k == "heater"} if room else {}
    await room_control(rid, {**cmd, **({} if want["target"] is None else {"target": want["target"]})})


def scene(sid: str) -> dict[str, Any]:
    s = scenes.get(sid)
    if not s:
        raise HTTPException(404, "Scéna neexistuje")
    return s


def scene_body(body: dict[str, Any]) -> dict[str, Any]:
    name, at = str(body.get("name") or "").strip(), body.get("at") or None
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Název musí mít 1–40 znaků")
    if at is not None and at not in scenes.places():
        raise HTTPException(400, "Dlaždice neexistuje")
    try:
        steps = scenes_mod.steps(body.get("steps"), scene_target)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {"name": name, "at": at, "tile": body.get("tile") is not False, "steps": steps, **tile_look(body)}


@app.post("/api/scenes", dependencies=[Depends(admin)])
async def scene_add(body: dict[str, Any]) -> dict[str, Any]:
    """{name, icon, show, tile, at, steps}, see scenes.py"""
    if len(scenes.all) >= scenes_mod.MAX_SCENES:
        raise HTTPException(400, f"Scén může být nejvýš {scenes_mod.MAX_SCENES}")
    s = {"id": "sc_" + secrets.token_hex(4), "schedule": [], **scene_body(body)}
    scenes.all.append(s)
    store.save()
    return {"ok": True, "id": s["id"]}


@app.put("/api/scenes/{sid}", dependencies=[Depends(admin)])
async def scene_edit(sid: str, body: dict[str, Any]) -> dict[str, Any]:
    s = scene(sid)
    s.update(scene_body(body))
    store.save()
    return {"ok": True, "id": sid}


@app.delete("/api/scenes/{sid}", dependencies=[Depends(admin)])
async def scene_delete(sid: str) -> dict[str, Any]:
    scenes.all.remove(scene(sid))
    buttons.forget("scene:" + sid)
    store.save()
    return {"ok": True}


@app.put("/api/scenes/{sid}/schedule", dependencies=[Depends(auth)])
async def scene_schedule(sid: str, body: dict[str, Any]) -> dict[str, Any]:
    s = scene(sid)
    try:
        scenes.planned(s, scenes_mod.schedule(body.get("schedule"), weather.location is not None))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    store.save()
    return {"ok": True}


async def scene_run(sid: str) -> list[dict[str, str]]:
    return await scenes.run(scene(sid), "tap")


@app.post("/api/scenes/{sid}/run", dependencies=[Depends(auth)])
async def scene_start(sid: str, request: Request) -> dict[str, Any]:
    """{failed: [{name, error}]}: the rest of the scene is set"""
    hidden = access.hidden(request.state.user)
    gone = access.gone(hidden)
    return {"failed": [f for f in await scene_run(sid) if not access.step(f["k"], hidden, gone)]}


# --- alarm, see alarm.py -------------------------------------------------------------------
async def alarm_siren(did: str, on: bool, minutes: int | None) -> None:
    await plugins.set(did, on, minutes)
    sink.lights.setdefault(did, {}).update(on=on, online=True)


async def alarm_light(did: str) -> None:
    d = plugins.device(did)
    if d and is_light(d):
        motion.manual([did])
        light_plan.manual([did])
        await plugins.set_light(d, {"on": True, **({"brightness": 100} if sink.light(d)["can"]["brightness"] else {})})


async def alarm_step(x: dict[str, Any], who: str) -> None:
    alarm.arm(x["mode"], who, True)
    if alarm.st.get("out"):
        alarm.tell("Alarm hlídá bez některých čidel", ", ".join(alarm.st["out"]), False)


def tell_phones(title: str, text: str, urgent: bool) -> None:
    """Everybody who has a phone here, in his language."""
    for user in {d["user"] for d in notify.data["devices"].values()}:
        lang = store.data.get("langs", {}).get(user) or i18n.SOURCE
        notify.send(user, i18n.tr(title, lang), i18n.tr(text, lang), urgent)


def alarm_error(e: alarm_mod.AlarmError) -> HTTPException:
    return HTTPException(409 if e.problems else 400, str(e))


@app.get("/api/alarm", dependencies=[Depends(admin)])
async def alarm_get() -> dict[str, Any]:
    """The settings and what can be chosen"""
    return {"settings": store.data.get("alarm"),
            "sensors": [{"name": s.name, "motion": "contact" not in s.data and "contact" not in s.measures}
                        for s in sorted(registry.sensors.values(), key=lambda s: s.name)
                        if {"contact", "occupancy"} & {*s.measures, *s.data}]}


@app.put("/api/alarm", dependencies=[Depends(admin)])
async def alarm_put(body: dict[str, Any]) -> dict[str, Any]:
    """alarm.py, store["alarm"]"""
    try:
        cfg = alarm_mod.clean(body, registry.sensors, plugins.device)
        for did in cfg["sirens"]:
            if sink.in_gate(did):
                raise HTTPException(400, "Tohle relé ovládá bránu")
            if rooms_with({did}):
                raise HTTPException(400, "Tahle zásuvka ovládá topení v místnosti")
        alarm.setup(cfg)
    except alarm_mod.AlarmError as e:
        raise alarm_error(e) from None
    return {"ok": True}


@app.delete("/api/alarm", dependencies=[Depends(admin)])
async def alarm_delete() -> dict[str, Any]:
    try:
        alarm.setup(None)
    except alarm_mod.AlarmError as e:
        raise alarm_error(e) from None
    return {"ok": True}


@app.post("/api/alarm/arm", dependencies=[Depends(auth)])
async def alarm_arm(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{mode: "home" | "away", force}; without force {problems: [{name, why: "open" | "silent"}]} says what would not be watched"""
    try:
        alarm.arm(str(body.get("mode")), request.state.user, body.get("force") is True)
    except alarm_mod.AlarmError as e:
        if e.problems:
            return {"problems": e.problems}
        raise alarm_error(e) from None
    return {"alarm": alarm.view(request.state.user)}


@app.post("/api/alarm/disarm", dependencies=[Depends(auth)])
async def alarm_disarm(body: dict[str, Any], request: Request) -> dict[str, Any]:
    try:
        await alarm.disarm(request.state.user, body.get("code"))
    except alarm_mod.AlarmError as e:
        raise alarm_error(e) from None
    return {"alarm": alarm.view(request.state.user)}


@app.put("/api/alarm/code", dependencies=[Depends(auth)])
async def alarm_code(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{code, password}: the password of the account, so that a borrowed phone is not enough"""
    user = request.state.user
    if authm.enabled and user not in ("api", "local"):
        if alarm.wait(user):
            raise HTTPException(429, "Moc špatných pokusů, zkus to později")
        alarm.fails[user].append(time.time())
        if not await asyncio.to_thread(authm.check_password, user, str(body.get("password") or "")):
            raise HTTPException(400, "Špatné heslo")
        alarm.fails.pop(user, None)
    try:
        await asyncio.to_thread(alarm.set_code, user, body.get("code"))
    except alarm_mod.AlarmError as e:
        raise alarm_error(e) from None
    return {"alarm": alarm.view(user)}


# --- automations, see rules.py -------------------------------------------------------------
def rule_target(kind: str, i: str) -> dict[str, Any] | None:
    if kind == "notify":
        return {"name": "Notifikace"}
    if kind == "scene":
        return scenes.get(i)
    d = plugins.device(i) if kind in ("vacuum", "gate", "lock") else None
    if d and d["kind"] == kind:
        return sink.vacuum_view(d) if kind == "vacuum" else sink.door_view(d, None, True)
    return scene_target(kind, i) if kind in ("light", "tv", "thing", "room", "alarm") else None


async def rule_scene(sid: str) -> None:
    failed = await scenes.run(scene(sid), "rule")
    if failed:
        raise RuntimeError(", ".join(f"{f['name']} – {f['error']}" for f in failed))


async def rule_notify(x: dict[str, Any]) -> None:
    notify.tell_all("Housecontrol", x["text"], x["urgent"])


def rule(rid: str) -> dict[str, Any]:
    r = rules.get(rid)
    if not r:
        raise HTTPException(404, "Automatizace neexistuje")
    return r


def rule_body(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return rules_mod.validate(body, rule_target, weather.location is not None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/rules", dependencies=[Depends(admin)])
async def rule_list() -> dict[str, Any]:
    """{rules, and for the editor: props and subjects as in /api/notify}"""
    return {"rules": rules.views(), **notify_mod.known(notify_state())}


@app.post("/api/rules", dependencies=[Depends(admin)])
async def rule_add(body: dict[str, Any]) -> dict[str, Any]:
    if len(rules.all) >= rules_mod.MAX_RULES:
        raise HTTPException(400, f"Automatizací může být nejvýš {rules_mod.MAX_RULES}")
    r = rules_mod.new_rule(rule_body(body))
    rules.all.append(r)
    store.save()
    return {"ok": True, "id": r["id"]}


@app.put("/api/rules/{rid}", dependencies=[Depends(admin)])
async def rule_edit(rid: str, body: dict[str, Any]) -> dict[str, Any]:
    """The whole rule, or only {enabled}"""
    r = rule(rid)
    if set(body) == {"enabled"} and isinstance(body["enabled"], bool):
        r["enabled"] = body["enabled"]
    else:
        new = rule_body(body)
        r.clear()
        r.update(id=rid, **new)
    rules.edited(rid)
    store.save()
    return {"ok": True, "id": rid}


@app.delete("/api/rules/{rid}", dependencies=[Depends(admin)])
async def rule_delete(rid: str) -> dict[str, Any]:
    rules.all.remove(rule(rid))
    rules.edited(rid)
    store.save()
    return {"ok": True}


@app.post("/api/rules/{rid}/try", dependencies=[Depends(admin)])
async def rule_try(rid: str, body: dict[str, Any]) -> dict[str, Any]:
    """{part: "do" | "end"}: does it now, whatever the conditions say; {failed: [{name, error}]}"""
    r = rule(rid)
    if body.get("part") not in ("do", "end"):
        raise HTTPException(400, "Neplatný příkaz")
    return {"failed": await scenes_mod.carry_out(r[body["part"]], rules.find, rules.do)}


# --- buttons, see buttons.py ------------------------------------------------------------------
def button_target(kind: str, i: str) -> dict[str, Any] | None:
    """The state a button asks about"""
    if kind == "alarm":
        return {"name": "Alarm", "mode": alarm.st["mode"]} if alarm.cfg and i == "all" else None
    if kind == "ring":
        t = next((t for t in store.data.get("things", []) if t["id"] == i and t["kind"] == "doorbell"), None)
        return {"name": t["name"]} if t else None
    if kind == "room":
        r, v = store.room(i), rule_target(kind, i)
        if not r or not v:
            return None
        st, on = (registry.acs[r["ac"]].state if r.get("ac") in registry.acs else {}), bool((r.get("heater") or {}).get("enabled"))
        mode = "heater" if on else "off" if not st.get("power") else st.get("mode") if st.get("mode") in ("heat", "cool") else None
        return {**v, "target": r.get("target"), "mode": mode}
    return rule_target(kind, i)


async def button_light(did: str, want: dict[str, Any]) -> None:
    if "by" in want:
        what, by = want["by"]
        v = sink.light(light_device(did))
        new = buttons_mod.moved("light", v, what, by)
        if new is None or not v["on"]:
            return
        want = {what: round(new)}
    await light_control(did, want)


async def button_move(did: str, way: int) -> None:
    d = light_device(did)
    lights_by_hand([did])
    await plugins.move_light(d, way)


async def button_tv(did: str, want: dict[str, Any]) -> None:
    await (tv_control(did, {"key": want["key"]}) if "key" in want else scene_tv(did, want))


async def button_thing(tid: str, want: dict[str, Any]) -> None:
    if "by" in want:
        what, by = want["by"]
        new = buttons_mod.moved("thing", thing_view(thing(tid)), what, by)
        if new is not None:
            await thing_go(tid, what, new)
            d = plugins.device(thing(tid)["device"])
            if d["kind"] not in custom.kinds:  # the next one while the button is held counts from here
                sink.thing_state(d["id"], {what: new})
        return
    if "minutes" in want:  # first the end, then the beginning: it must not stay on when the backend stops in between
        buttons.off_at(tid, want["minutes"])
    await scene_thing(tid, want)


async def button_room(rid: str, want: dict[str, Any]) -> None:
    if "by" not in want:
        return await scene_room(rid, want)
    new = buttons_mod.moved("room", button_target("room", rid) or {}, *want["by"])
    if new is not None:
        await room_control(rid, {"target": new})


async def button_ring(tid: str) -> None:
    doorbells.ring(thing(tid))


def remote_device(did: str) -> dict[str, Any]:
    d = plugins.device(did)
    if not d or d["kind"] != "remote":
        raise HTTPException(404, "Ovladač nenalezen")
    return d


def remote_whole(did: str) -> str | None:
    """The tile the whole remote controls"""
    t = next((t for t in store.data.get("light_tiles", []) if did in (t.get("remotes") or [])), None)
    return f"light:{t['id']}" if t else store.data.get("remote_for", {}).get(did)


def button_does(k: str | None, d: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What the presses without a setting of their own do: {"key|gesture": {do, back}}; for lights only which ones"""
    out, v = {}, button_target(*k.split(":", 1)) if k and not k.startswith("light:") else None
    for x in presses.keys(d) if k else []:
        for g in set(x["native"]) - {"release"}:
            if v:
                todo = buttons_mod.whole(k, v, x["id"], g)
                if todo:
                    out[f"{x['id']}|{g}"] = {"do": todo[0], "back": todo[1]}
            elif k.startswith("light:") and presses.old_name(x["id"], g) in presses.FOR_LIGHTS:
                out[f"{x['id']}|{g}"] = {"do": [], "back": []}
    return out


@app.get("/api/buttons", dependencies=[Depends(admin)])
async def button_list() -> dict[str, Any]:
    """{remotes: [{id, name, keys, whole, last: {key, gesture, ago}}], buttons: [{remote, key, gesture, do, back}]}"""
    now, out = time.time(), []
    for d in plugins.devices:
        if d["kind"] == "remote":
            key, gesture, at = buttons.last.get(d["id"], (None, None, 0))
            k = remote_whole(d["id"])
            out.append({"id": d["id"], "name": d["name"], "does": button_does(k, d), "whole": k,
                        "model": (d.get("info") or {}).get("model") or "", "keys": presses.keys(d),
                        "last": {"key": key, "gesture": gesture, "ago": round(now - at, 1)} if at else None})
    return {"remotes": out, "buttons": [buttons.view(b) for b in buttons.all if plugins.device(b["remote"])]}


@app.put("/api/buttons/{did}", dependencies=[Depends(admin)])
async def button_whole(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """{whole: a tile the whole remote controls, or null}: presses with a setting of their own do that instead"""
    remote_device(did)
    k = body.get("whole") or None
    if k is not None:
        kind, _, i = str(k).partition(":")
        t = light_tile(i) if kind == "light" else None
        v = None if t else button_target(kind, i) if kind in ("tv", "room", "thing") else None
        if not t and (not v or not any(buttons_mod.whole(k, v, x, "click") for x in ("power", "up", "on"))):
            raise HTTPException(400, "Tohle ovladač jako celek ovládat neumí")
    for t in store.data.get("light_tiles", []):
        t["remotes"] = [x for x in t.get("remotes") or [] if x != did] + ([did] if k == f"light:{t['id']}" else [])
    rest = {r: x for r, x in store.data.get("remote_for", {}).items() if r != did}
    store.data["remote_for"] = rest | ({did: k} if k and not k.startswith("light:") else {})
    store.save()
    return await button_list()


def button_place(did: str, body: dict[str, Any]) -> tuple[str, str]:
    key, gesture = body.get("key"), body.get("gesture")
    if gesture not in presses.GESTURES or key not in [x["id"] for x in presses.keys(remote_device(did))]:
        raise HTTPException(400, "Neplatné tlačítko")
    return key, gesture


@app.post("/api/buttons/{did}", dependencies=[Depends(admin)])
async def button_save(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """{key, gesture, do, back}: what the press does, without "do" nothing of its own"""
    key, gesture = button_place(did, body)
    try:
        do, back = (buttons_mod.steps(body.get(p) or [], button_target) for p in ("do", "back"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    b = buttons.get(did, key, gesture)
    if not do:
        if back:
            raise HTTPException(400, "Vyber, co má tlačítko udělat")
        if b:
            buttons.all.remove(b)
    elif not b and len(buttons.all) >= buttons_mod.MAX_BUTTONS:
        raise HTTPException(400, f"Tlačítek může být nejvýš {buttons_mod.MAX_BUTTONS}")
    else:
        buttons.put(did, key, gesture, do, back)
    store.save()
    return await button_list()


@app.post("/api/buttons/{did}/try", dependencies=[Depends(admin)])
async def button_try(did: str, body: dict[str, Any]) -> dict[str, Any]:
    """{key, gesture}: the same as a press; {failed: [{name, error}]}"""
    b = buttons.get(did, *button_place(did, body))
    if not b:
        raise HTTPException(404, "Tlačítko nic nedělá")
    return {"failed": await buttons.act(did, b["id"], b["do"], b["back"])}


# --- gates and locks --------------------------------------------------------------------
def door(did: str) -> dict[str, Any]:
    d = plugins.device(did)
    if not d or d["kind"] not in ("gate", "lock"):
        raise HTTPException(404, "Zařízení nenalezeno")
    return d


def door_view(d: dict[str, Any], request: Request) -> dict[str, Any]:
    return next(x for x in doors(request.state.user, request.state.role == "admin", True) if x["id"] == d["id"])


def confirm_tell(name: str, who: str) -> None:
    """Somebody is guessing."""
    who = (panels.all.get(who[6:]) or {}).get("name", "") if who.startswith("panel:") else who
    tell_phones(f"{name} ({who})" if who else name, "Pětkrát po sobě neplatné ověření", True)


confirm = confirm_mod.Confirm(store, confirm_tell)


def confirm_error(e: confirm_mod.ConfirmError) -> HTTPException:
    return HTTPException(403 if e.need else 400, str(e))


def page_origins(request: Request) -> set[str]:
    """Where a passkey of this page may have been used; a proxy in front speaks http to us, browsers allow it on https only."""
    host = request.headers.get("host", "")
    return {f"https://{host}"} | ({f"http://{host}"} if host.split(":")[0] == "localhost" else set())


async def own_password(user: str, password: Any) -> None:
    """Before changes of what opens the house: a borrowed phone is not enough."""
    if not authm.enabled or user in ("api", "local"):
        return
    who = "password:" + user
    try:
        confirm.count(who)
    except confirm_mod.ConfirmError as e:
        raise HTTPException(429, str(e)) from None
    if not await check_password(user, str(password or "")[:200]):
        raise HTTPException(400, "Špatné heslo")
    confirm.good(who)


@app.get("/api/confirm", dependencies=[Depends(auth)])
async def confirm_get(request: Request) -> dict[str, Any]:
    """What the user can confirm an opening with: {pin, pattern, keys: [{id, name, kind, rp, panel, at}], wait}"""
    return confirm.view(request.state.user)


@app.put("/api/confirm", dependencies=[Depends(auth)])
async def confirm_put(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{way: "pin" | "pattern", code or null, password}"""
    if body.get("way") not in confirm_mod.GOOD:
        raise HTTPException(400, "Neplatné nastavení")
    await own_password(request.state.user, body.get("password"))
    try:
        await asyncio.to_thread(confirm.set, request.state.user, body["way"], body.get("code"))
    except confirm_mod.ConfirmError as e:
        raise confirm_error(e) from None
    return confirm.view(request.state.user)


@app.post("/api/confirm/keys", dependencies=[Depends(auth)])
async def confirm_key(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{id, name, kind: "app" | "web", pub, password}: a phone or a browser that recognises a finger or a face"""
    await own_password(request.state.user, body.get("password"))
    try:
        confirm.add_key(request.state.user, body, rp=request.headers.get("host", "").split(":")[0])
    except confirm_mod.ConfirmError as e:
        raise confirm_error(e) from None
    return confirm.view(request.state.user)


@app.delete("/api/confirm/keys/{kid}", dependencies=[Depends(auth)])
async def confirm_key_delete(kid: str, request: Request) -> dict[str, Any]:
    try:
        confirm.drop_key(request.state.user, kid)
    except KeyError:
        raise HTTPException(404, "Zařízení nenalezeno") from None
    return confirm.view(request.state.user)


@app.post("/api/doors/{did}/challenge", dependencies=[Depends(auth)])
async def door_challenge(did: str, request: Request) -> dict[str, Any]:
    """Something to sign by a finger or a face, for one opening"""
    door(did)
    return {"challenge": confirm.challenge(request.state.user, did)}


async def door_sure(d: dict[str, Any], who: str, users: list[str], proof: Any, origins: set[str], panel: str | None = None) -> str:
    try:
        return await confirm.check(who, users, d["id"], d["verify"], proof, d.get("label") or d["name"], origins, panel)
    except confirm_mod.ConfirmError as e:
        raise confirm_error(e) from None


_alarm_warned: dict[tuple[str, str], float] = {}  # who was told what is open, and when


async def alarm_on(who: str, mode: str) -> None:
    """From a widget or a display. What is open is said first, the same tap within 20 s turns it on without that."""
    sure = time.time() - _alarm_warned.pop((who, mode), 0) < 20
    try:
        alarm.arm(mode, who, sure)
    except alarm_mod.AlarmError as e:
        if not e.problems:
            raise ValueError(str(e)) from None
        _alarm_warned[who, mode] = time.time()
        names = ", ".join(x["name"] for x in e.problems)
        raise ValueError(f"{i18n.tr('Otevřené nebo se nehlásí')}: {names}. {i18n.tr('Klepni znovu a zapne se bez nich.')}") from None


async def panel_alarm(pid: str, p: dict[str, Any], what: dict[str, Any]) -> dict[str, Any]:
    """{a: "home" | "away"}, or {a: "open", pin}: a code turns it off and says whose it is"""
    if what.get("a") in ("home", "away"):
        await alarm_on(p["name"], what["a"])
        return {}
    try:
        await alarm.disarm(p["name"], what.get("pin"))
    except alarm_mod.AlarmError as e:
        raise ValueError(str(e)) from None
    return {"opened": True}


async def panel_said(p: dict[str, Any], what: dict[str, Any]) -> dict[str, Any]:
    """{say: [what may have been heard]}, or {cmd: one of the answers to a question}; {text, done: [{name, word, error}]} or {text, ask}
    or {text, no}"""
    if not p.get("voice"):
        raise PermissionError("Hlas tu není zapnutý")
    state = {**widgets.load(p["name"], True), "stations": store.data.get("stations", [])}
    house, name = panel_voice.items(state, p["tiles"], p["doors"]), p["name"]
    lang = p.get("lang") or "cs"
    do = {"room": room_control, "light": light_tile_control, "tv": tv_control, "scene": lambda i, _: scene_run(i), "thing": thing_go,
          "vacuum": lambda i, a: vacuum_control(i, {"action": a}), "gate": lambda i, a: door_go(a, name, True, i),
          "lock": lambda i, a: door_go(a, name, True, i)}
    got = {"do": [what["cmd"]], "text": ""} if "cmd" in what else \
        await asyncio.to_thread(panel_voice.parse, what["say"], lang, house) if lang in panel_voice.LANGS else {"no": "what", "text": ""}

    def words(c: dict[str, Any]) -> dict[str, str]:
        x, act, v = panel_voice.find(state, c["k"]) or {"name": ""}, c["act"], c.get("v")
        kind = next((i["kind"] for i in house if i["k"] == c["k"]), "")
        if act == "set":
            word = f"{v:g}°" if kind in ("room", "floor", "boiler", "heatpump", "pool", "hottub", "fridge") else f"{v:g} %"
        elif act in ("station", "favorite"):
            word = next((o["name"] for i in house for o in i.get("lists", []) if i["k"] == c["k"] and o["v"] == v), "")
        else:
            word = f"{v} min" if act == "start" and isinstance(v, int) else i18n.tr(panel_voice.WORDS.get(act, ""), lang)
        return {"name": x["name"], "word": word}

    async def one(c: Any) -> dict[str, Any]:
        try:
            await panel_voice.run(c, state, house, do)
        except (LookupError, ValueError, HTTPException, PluginError) as e:
            return {**words(c), "error": i18n.tr(str(e.detail if isinstance(e, HTTPException) else e.args[0] if e.args else e), lang)}
        return {**words(c), "error": None}
    if got.get("ask"):
        return {"text": got["text"], "ask": [{**words(c), "cmd": c} for c in got["ask"]]}
    if not got.get("do"):
        return {"text": got["text"], "no": got.get("no", "what")}
    if not all(isinstance(c, dict) and isinstance(c.get("k"), str) and isinstance(c.get("act"), str) for c in got["do"]):
        raise ValueError("Neplatný příkaz")
    return {"text": got["text"], "done": list(await asyncio.gather(*(one(c) for c in got["do"])))}


async def panel_door(pid: str, p: dict[str, Any], what: dict[str, Any], origins: set[str]) -> dict[str, Any]:
    """A gate or a lock with a confirmation, opened from a display: whoever knows a PIN and may open it.
    {k, a: "open", pin | pattern | bio} or {a: "challenge"}; {a: "learn", pin}, then {a: "key", challenge, id, pub}:
    the display remembers a finger"""
    did, a = what["k"].split(":", 1)[1], what.get("a")
    d, who = door(did), f"panel:{pid}"
    users = [u["username"] for u in authm.public_users() if u["role"] == "admin" or u["username"] in d.get("allowed", [])] \
        if authm.enabled else ["local"]
    if a == "challenge":
        ids = [k["id"] for u in users for k in confirm.all.get(u, {}).get("keys", []) if k.get("panel") == pid]
        return {"challenge": confirm.challenge(who, did), "ids": ids}
    if a == "learn":
        if "bio" not in d["verify"]:
            raise ValueError("Neplatný příkaz")
        try:
            user = await confirm.check(who, users, did, ["pin"], what, d.get("label") or d["name"])
        except confirm_mod.ConfirmError as e:
            raise confirm_error(e) from None
        return {"learn": confirm.challenge(who, "key:" + user), "user": user}
    if a == "key":
        asked = confirm.asked.pop(str(what.get("challenge")), None)
        if not asked or asked[0] != who or not asked[1].startswith("key:") or asked[2] < time.time():
            raise ValueError("Ověření se nepovedlo")
        confirm.add_key(asked[1][4:], {**what, "kind": "web", "name": p["name"]}, next(iter(origins)).split("//")[1].split(":")[0], pid)
        return {"learnt": True}
    user = await door_sure(d, who, users, what, origins, pid)
    await door_go("open" if d["kind"] == "gate" else "unlock", f"{user} ({p['name']})", True, did, free=True)
    return {"opened": True}


async def door_go(action: Any, user: str | None, is_admin: bool, did: str, free: bool = False) -> None:
    """`free`: confirmed already, or something that is not confirmed (a button an administrator has set)"""
    d = door(did)
    if not is_admin and (d.get("tile") is not True or user not in d.get("allowed", [])):
        raise HTTPException(403, "Ovládání ti musí povolit administrátor")
    if action not in (("open", "close", "stop") if d["kind"] == "gate" else ("lock", "unlock")):
        raise HTTPException(400, "Neplatný příkaz")
    if action in confirm_mod.OPENS and d.get("verify") and not free:
        raise HTTPException(403, "Otevření je potřeba potvrdit")
    before = sink.gates.get(did, {}).get("state")
    sink.asked[did] = (action, user, time.time())
    try:
        await (gates.go(d, action) if d.get("relays") else plugins.set_door(d, action))
    except PluginError as e:
        sink.asked.pop(did, None)
        raise plugin_errors(e) from None
    log.info("%s: %s (%s)", d.get("label") or d["name"], action, user)
    # until it reports something itself
    if d["kind"] == "gate" and sink.gates.get(did, {}).get("state") == before:
        if action == "open" and before != "open" or action == "close" and before != "closed":
            sink.gate_state(did, "opening" if action == "open" else "closing")
        elif action == "stop" and before in ("opening", "closing"):
            sink.gate_state(did, "stopped")


@app.post("/api/doors/{did}/control", dependencies=[Depends(auth)])
async def door_control(did: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{action: open | close | stop} for a gate, {action: lock | unlock} for a lock; where an opening is confirmed also
    {proof: {pin} | {pattern} | {bio: {id, challenge, sig, client, auth}}}"""
    d, user, boss = door(did), request.state.user, request.state.role == "admin"
    may = boss or d.get("tile") is True and user in d.get("allowed", [])
    sure = may and body.get("action") in confirm_mod.OPENS and bool(d.get("verify"))
    if sure:
        await door_sure(d, user, [user], body.get("proof"), page_origins(request))
    await door_go(body.get("action"), user, boss, did, free=sure)
    return door_view(door(did), request)


@app.get("/api/doors/{did}/log", dependencies=[Depends(auth)])
async def door_log(did: str) -> dict[str, Any]:
    return {"events": [{k: e[k] for k in ("ts", "value", "who")} for e in events.of([f"{door(did)['kind']}:{did}"])]}


@app.get("/api/doors/{did}/allowed", dependencies=[Depends(admin)])
async def door_allowed(did: str) -> dict[str, Any]:
    d = door(did)
    return {"users": [{"name": u["username"], "admin": u["role"] == "admin", "allowed": u["username"] in d.get("allowed", [])}
                      for u in authm.public_users()]}


@app.put("/api/doors/{did}", dependencies=[Depends(admin)])
async def door_edit(did: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
    """{name, icon, show, tile, allowed: [users who may control it; administrators always can], verify: how an opening is confirmed}"""
    d, name, allowed = door(did), str(body.get("name") or "").strip(), body.get("allowed", [])
    verify = body.get("verify", d.get("verify", []))
    if not 1 <= len(name) <= 40:
        raise HTTPException(400, "Název musí mít 1–40 znaků")
    known = isinstance(allowed, list) and all(isinstance(u, str) and u in authm.users for u in allowed)
    known = known and isinstance(verify, list) and all(w in confirm_mod.WAYS for w in verify)
    if not isinstance(body.get("tile"), bool) or not known:
        raise HTTPException(400, "Neplatné nastavení")
    d.update(label=name, tile=body["tile"], allowed=sorted(set(allowed)), verify=[w for w in confirm_mod.WAYS if w in verify],
             **tile_look(body))
    store.save()
    return door_view(d, request)


# --- gates made of relays, see gates.py ---------------------------------------------------
def gate_save(body: dict[str, Any], did: str | None = None) -> dict[str, Any]:
    try:
        return {"ok": True, "id": gates.save(body, did)["id"]}
    except GateError as e:
        raise HTTPException(400, str(e)) from None
    except KeyError:
        raise HTTPException(404, "Zařízení nenalezeno") from None


@app.post("/api/gates", dependencies=[Depends(admin)])
async def gate_add(body: dict[str, Any]) -> dict[str, Any]:
    """{name, garage, open, close, stop: switches (stop can be null), sensor: of the closed gate or null, time: s}"""
    return gate_save(body)


@app.put("/api/gates/{did}", dependencies=[Depends(admin)])
async def gate_edit(did: str, body: dict[str, Any]) -> dict[str, Any]:
    return gate_save(body, did)


@app.delete("/api/gates/{did}", dependencies=[Depends(admin)])
async def gate_delete(did: str) -> dict[str, Any]:
    try:
        gates.delete(did)
    except KeyError:
        raise HTTPException(404, "Zařízení nenalezeno") from None
    return {"ok": True}


# --- UI settings (tile order, outdoor temperature sources) ------------------------------
@app.put("/api/ui", dependencies=[Depends(auth)])
async def ui_put(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """The layout is stored for the user who asks, the units and outdoor sources are common."""
    ui, user = ui_settings(), request.state.user
    layout, common = {}, {}
    if "tile_order" in body:
        layout["tile_order"] = tile_keys(body["tile_order"], "Neplatné pořadí dlaždic")
    if "hidden_tiles" in body:  # Settings must stay reachable
        layout["hidden_tiles"] = [x for x in tile_keys(body["hidden_tiles"], "Neplatný seznam skrytých dlaždic") if x != "settings"]
    if "areas" in body:
        layout["areas"] = layout_areas(body["areas"])
    if "tile_area" in body:
        ta = body["tile_area"]
        if not isinstance(ta, dict) or not all(isinstance(x, str) and AREA_ID_RE.fullmatch(x) for x in ta.values()):
            raise HTTPException(400, "Neplatné rozdělení dlaždic")
        tile_keys(list(ta), "Neplatné rozdělení dlaždic")
        layout["tile_area"] = dict(ta)
    if "tile_looks" in body:  # icons of the tiles Plans and Settings
        v = body["tile_looks"]
        if request.state.role != "admin":
            raise HTTPException(403, "Jen pro administrátora")
        if not isinstance(v, dict) or not all(k in SETUP_TILES and isinstance(x, dict) for k, x in v.items()):
            raise HTTPException(400, "Neplatná ikona")
        common["tile_looks"] = {k: tile_look(x) for k, x in v.items()}
    if "lang" in body:
        if not i18n.known(body["lang"]):
            raise HTTPException(400, "Neznámý jazyk")
        store.data.setdefault("langs", {})[user] = body["lang"]
    if "skin" in body:
        if not isinstance(body["skin"], str) or known_skin(body["skin"]) != body["skin"]:
            raise HTTPException(400, "Neznámý vzhled")
        store.data.setdefault("skins", {})[user] = body["skin"]
    if "hand" in body:  # the side with the icons of voice and search
        if body["hand"] not in ("left", "right"):
            raise HTTPException(400, "Neplatná strana")
        store.data["lefties"] = [x for x in store.data.get("lefties", []) if x != user] + ([user] if body["hand"] == "left" else [])
    if "temp_unit" in body:
        if body["temp_unit"] not in ("C", "F"):
            raise HTTPException(400, "Jednotka musí být C nebo F")
        common["temp_unit"] = body["temp_unit"]
    if "outdoor_sources" in body:
        src = body["outdoor_sources"]
        if src is not None and (not isinstance(src, list) or len(src) > 50
                                or not all(isinstance(x, str) and (x == "weather" or x.split(":", 1)[0] in ("ac", "sensor")) for x in src)):
            raise HTTPException(400, "Neplatné zdroje venkovní teploty")
        common["outdoor_sources"] = src
    ui.update(common)
    if layout:
        old = user_layout(user)
        new = {**old, **access.saved(user, old, layout)}
        ids = {a["id"] for a in new["areas"]}
        new["tile_area"] = {k: v for k, v in new["tile_area"].items() if v in ids}  # tiles of a removed area go to the first one
        store.data.setdefault("layouts", {})[user] = new
    store.save()
    return user_ui(user)


# --- login -------------------------------------------------------------------------
@app.get("/api/auth/status")
async def auth_status(request: Request) -> dict[str, Any]:
    user = None
    if authm.enabled and not authm.setup_required():
        user = authm.session_user(session_token(request))
    if not authm.enabled:
        return {"enabled": False, "setup_required": False, "logged_in": True, "username": None, "role": "admin",
                "langs": i18n.languages()}
    return {"enabled": True, "setup_required": authm.setup_required(), "logged_in": user is not None,
            "username": user, "role": authm.role(user) if user else None, "langs": i18n.languages()}


@app.post("/api/auth/setup")
async def auth_setup(request: Request, body: dict[str, Any]) -> JSONResponse:
    if not authm.setup_required():
        raise HTTPException(409, "Účet už existuje")
    if not from_lan(request) and not cfg.allow_remote_setup:
        raise HTTPException(403, "První účet jde vytvořit jen z domácí sítě (přímo na adrese backendu, ne přes tunel)")
    try:
        user = await asyncio.to_thread(authm.add_user, str(body.get("username", "")), str(body.get("password", "")), "admin")
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    log.info("Účet %s (administrátor) vytvořen", user)
    return login_response(request, user, True)


# --- backup -----------------------------------------------------------------------------
backups: dict[str, tuple[float, str, bytes]] = {}  # ready to be downloaded: id -> (time, file name, content), only the last one
BACKUP_KEEP = 600


async def make_backup(password: str) -> tuple[bytes, list[Any]]:
    registry.flush_sensors()
    extra, missing = await plugins.backups()
    files = stack.for_backup(cfg.data_dir, (selfupdate.host.info() or {}).get("mqtt_mode"), mqtt_accounts.accounts)
    return await asyncio.to_thread(backup_mod.create, cfg.data_dir, cfg.version, password, extra, files), missing


def tell_admins(title: str, text: str) -> None:
    for user in ([u for u in authm.users if authm.role(u) == "admin"] if authm.enabled else ["local"]):
        lang = store.data.get("langs", {}).get(user) or i18n.SOURCE
        notify.send(user, i18n.tr(title, lang), i18n.tr(text, lang))


@app.post("/api/backup", dependencies=[Depends(admin)])
async def backup_create(body: dict[str, Any]) -> dict[str, Any]:
    """Prepares the file; it is downloaded by a plain link, which also the Android app can do."""
    password = str(body.get("password") or "")
    if len(password) < backup_mod.MIN_PASSWORD:
        raise HTTPException(400, f"Heslo zálohy musí mít aspoň {backup_mod.MIN_PASSWORD} znaků")
    blob, missing = await make_backup(password)
    bid, name = secrets.token_urlsafe(16), f"housecontrol-{scheduler.now():%Y-%m-%d}.hcbackup"
    backups.clear()
    backups[bid] = (time.time(), name, blob)
    asyncio.get_running_loop().call_later(BACKUP_KEEP, backups.pop, bid, None)
    return {"id": bid, "name": name, "size": len(blob), "missing": missing}


@app.get("/api/backup/{bid}", dependencies=[Depends(admin)])
async def backup_file(bid: str) -> Response:
    if bid not in backups:
        raise HTTPException(404, "Záloha už není připravená, vytvoř ji znovu")
    _, name, blob = backups[bid]
    return Response(blob, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


# --- looks made by an administrator, see looks.py -----------------------------------------------------
LOOKS = cfg.data_dir / "looks"


def look_body(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return looks.clean(body, LOOKS)
    except looks.LookError as e:
        raise HTTPException(400, str(e)) from None


def looks_saved() -> dict[str, Any]:
    store.save()
    looks.tidy(my_looks(), LOOKS)
    return {"looks": my_looks()}


@app.post("/api/looks", dependencies=[Depends(admin)])
async def look_add(body: dict[str, Any]) -> dict[str, Any]:
    if len(my_looks()) >= looks.MAX_LOOKS:
        raise HTTPException(400, f"Vzhledů může být nejvýš {looks.MAX_LOOKS}")
    new = {"id": "my_" + secrets.token_hex(4), **look_body(body)}
    my_looks().append(new)
    return {**looks_saved(), "id": new["id"]}


@app.put("/api/looks/{lid}", dependencies=[Depends(admin)])
async def look_edit(lid: str, body: dict[str, Any]) -> dict[str, Any]:
    x = looks.find(my_looks(), lid)
    if not x:
        raise HTTPException(404, "Vzhled neexistuje")
    x.update(look_body(body))
    return {**looks_saved(), "id": lid}


@app.delete("/api/looks/{lid}", dependencies=[Depends(admin)])
async def look_delete(lid: str) -> dict[str, Any]:
    x = looks.find(my_looks(), lid)
    if not x:
        raise HTTPException(404, "Vzhled neexistuje")
    my_looks().remove(x)
    chosen = store.data.get("skins", {})
    chosen.update({u: x["base"] for u, k in chosen.items() if k == lid})  # the closest to what they had
    return looks_saved()


@app.post("/api/looks/photo", dependencies=[Depends(admin)])
async def look_photo_add(request: Request) -> dict[str, Any]:
    """The picture as the body; the page makes big ones smaller first."""
    blob = bytearray()
    async for part in request.stream():
        blob += part
        if len(blob) > looks.MAX_PHOTO:
            raise HTTPException(413, "Obrázek je příliš velký")
    try:
        return {"photo": await asyncio.to_thread(looks.save_photo, bytes(blob), LOOKS)}
    except looks.LookError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/looks/photo/{name}", dependencies=[Depends(auth)])
async def look_photo(name: str) -> FileResponse:
    if not looks.PHOTO.fullmatch(name) or not (LOOKS / name).is_file():
        raise HTTPException(404, "Obrázek neexistuje")
    return FileResponse(LOOKS / name, media_type="image/png" if name.endswith("png") else "image/jpeg",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.get("/api/looks/{lid}/file", dependencies=[Depends(admin)])
async def look_file(lid: str) -> Response:
    """To give the look to somebody else, with its picture inside."""
    x = looks.find(my_looks(), lid)
    if not x:
        raise HTTPException(404, "Vzhled neexistuje")
    photo = LOOKS / (x["photo"] or "-")
    data = base64.b64encode(await asyncio.to_thread(photo.read_bytes)).decode() if photo.is_file() else None
    out = {"housecontrol": "look", **{k: v for k, v in x.items() if k not in ("id", "photo")}, "picture": data}
    name = re.sub(r"[^A-Za-z0-9]+", "-", unicodedata.normalize("NFKD", x["name"]).encode("ascii", "ignore").decode()).strip("-").lower()
    return Response(json.dumps(out, ensure_ascii=False), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name or "look"}.hclook"', "Cache-Control": "no-store"})


@app.post("/api/backup/restore")
async def backup_restore(request: Request) -> dict[str, Any]:
    """The file as the body, its password (percent-encoded) in X-Backup-Password. An administrator, or anybody at home while
    there is no account yet – the same as creating the first one."""
    if authm.setup_required():
        if not from_lan(request) and not cfg.allow_remote_setup:
            raise HTTPException(403, "Obnovit zálohu jde jen z domácí sítě (přímo na adrese backendu, ne přes tunel)")
    else:
        auth(request)
        admin(request)
    blob = bytearray()
    async for part in request.stream():
        blob += part
        if len(blob) > backup_mod.MAX_FILE:
            raise HTTPException(413, "Soubor je příliš velký")
    return await restore(unquote(request.headers.get("x-backup-password", "")), bytes(blob))


async def restore(password: str, blob: bytes) -> dict[str, Any]:
    try:
        info = await asyncio.to_thread(backup_mod.prepare, cfg.data_dir, cfg.version, password, blob)
    except backup_mod.BackupError as e:
        raise HTTPException(400, str(e)) from None
    log.info("Obnova ze zálohy připravená, backend se restartuje")
    asyncio.get_running_loop().call_later(1, os.kill, os.getpid(), signal.SIGTERM)  # Docker starts it again
    return {"ok": True, **info}


# --- the NAS, backups by themselves and photos of the screensaver: nas.py, autobackup.py, photos.py ---------
def nas_errors(e: ValueError) -> HTTPException:
    return HTTPException(400, str(e))


@app.get("/api/nas", dependencies=[Depends(admin)])
async def nas_get() -> dict[str, Any]:
    return nas.public()


@app.put("/api/nas", dependencies=[Depends(admin)])
async def nas_put(body: dict[str, Any]) -> dict[str, Any]:
    """{host, user, password: empty = the saved one}; an empty host forgets it. It is saved only when the NAS lets us in."""
    try:
        conf = nas.check(body) if str(body.get("host") or "").strip() else None
        if conf:
            await nas.run(nas.test, conf, None, patience=30)
    except NasError as e:
        raise nas_errors(e) from None
    nas.save(conf)
    photos.forget()
    return nas.public()


@app.post("/api/nas/test", dependencies=[Depends(admin)])
async def nas_test(body: dict[str, Any]) -> dict[str, Any]:
    """{folder, write: also try to save there}"""
    try:
        n = await nas.run(nas.test, dict(nas.conf), nas_folder(body.get("folder")), body.get("write") is True, patience=40)
        return {"ok": True, "items": n}
    except NasError as e:
        raise nas_errors(e) from None


@app.get("/api/autobackup", dependencies=[Depends(admin)])
async def autobackup_get() -> dict[str, Any]:
    return autobackup.public()


@app.put("/api/autobackup", dependencies=[Depends(admin)])
async def autobackup_put(body: dict[str, Any]) -> dict[str, Any]:
    """{enabled, every: day | week, day: 0 = Monday, time, folder: on the NAS or "", daily, weekly, password: empty = the saved one}"""
    try:
        autobackup.save(body)
    except ValueError as e:
        raise nas_errors(e) from None
    return autobackup.public()


@app.post("/api/autobackup/run", dependencies=[Depends(admin)])
async def autobackup_run() -> dict[str, Any]:
    if autobackup.lock.locked():
        raise HTTPException(409, "Záloha právě běží")
    spawn(autobackup.run())
    await asyncio.sleep(0)
    return autobackup.public()


@app.get("/api/autobackup/saved", dependencies=[Depends(admin)])
async def autobackup_saved() -> dict[str, Any]:
    return await autobackup.saved()


@app.post("/api/autobackup/restore", dependencies=[Depends(admin)])
async def autobackup_restore(body: dict[str, Any]) -> dict[str, Any]:
    """{where, name, password: empty = the saved one}"""
    try:
        blob = await autobackup.load(body.get("where"), body.get("name"))
    except ValueError as e:
        raise nas_errors(e) from None
    return await restore(str(body.get("password") or "") or autobackup.conf.get("password", ""), blob)


@app.get("/api/photos", dependencies=[Depends(auth)])
async def photo_list() -> dict[str, Any]:
    return photos.list()


@app.get("/api/photos/file/{pid}", dependencies=[Depends(auth)])
async def photo_file(pid: str) -> Response:
    try:
        data, mime = await photos.get(pid)
    except KeyError:
        raise HTTPException(404, "Fotka neexistuje") from None
    except NasError as e:
        raise HTTPException(502, str(e)) from None
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=86400",
                                                    "Content-Security-Policy": "default-src 'none'; sandbox"})


@app.get("/api/photos/setup", dependencies=[Depends(admin)])
async def photo_setup() -> dict[str, Any]:
    return photos.setup()


@app.put("/api/photos/setup", dependencies=[Depends(admin)])
async def photo_folder(body: dict[str, Any]) -> dict[str, Any]:
    """{folder: on the NAS, "" = none}"""
    try:
        photos.choose(body.get("folder"))
    except NasError as e:
        raise nas_errors(e) from None
    return photos.setup()


@app.post("/api/photos/upload", dependencies=[Depends(admin)])
async def photo_add(request: Request) -> dict[str, Any]:
    """The picture as the body; the page makes big ones smaller first."""
    blob = bytearray()
    async for part in request.stream():
        blob += part
        if len(blob) > MAX_PHOTO:
            raise HTTPException(413, "Obrázek je příliš velký")
    try:
        await asyncio.to_thread(photos.add, bytes(blob))
    except PhotoError as e:
        raise nas_errors(e) from None
    return photos.setup()


@app.delete("/api/photos/file/{pid}", dependencies=[Depends(admin)])
async def photo_delete(pid: str) -> dict[str, Any]:
    try:
        photos.remove(pid)
    except KeyError:
        raise HTTPException(404, "Fotka neexistuje") from None
    return photos.setup()


_hash_slots = asyncio.Semaphore(2)  # scrypt is slow on purpose: at most two at once and off the event loop


async def check_password(username: str, password: str) -> str | None:
    async with _hash_slots:
        return await asyncio.to_thread(authm.check_password, username, password)


_user_gates: dict[str, asyncio.Lock] = {}


def user_gate(username: str) -> asyncio.Lock:
    """One login attempt at a time per user name from outside, so the growing delay also holds for parallel ones."""
    key = username.strip().lower()
    if len(_user_gates) > 1000:
        for k in [k for k, g in _user_gates.items() if not g.locked()]:
            del _user_gates[k]
    return _user_gates.setdefault(key, asyncio.Lock())


@app.post("/api/auth/login")
async def auth_login(request: Request, body: dict[str, Any]) -> JSONResponse:
    client, username = client_addr(request), str(body.get("username", ""))[:80]
    lan = from_lan(request)
    wait = authm.begin_attempt(client, username, count_user=not lan)  # counted before the check (parallel attempts)
    if wait:
        raise HTTPException(429, f"Příliš mnoho pokusů – zkus to za {wait} s")
    await asyncio.sleep(0.5)
    if lan:  # the home network is never slowed down by failures for this name from outside
        user = await check_password(username, str(body.get("password", ""))[:200])
    else:
        async with user_gate(username):
            await asyncio.sleep(authm.user_delay(username))
            user = await check_password(username, str(body.get("password", ""))[:200])
    if not user:
        # never the name itself: people type the password there by mistake
        log.warning("Neúspěšné přihlášení z %s: %s", client, "špatné heslo" if authm.find(username) else "takový uživatel tu není")
        raise HTTPException(401, "Špatné jméno nebo heslo")
    authm.attempt_ok(client, username)
    return login_response(request, user, bool(body.get("remember", True)))


@app.post("/api/auth/logout")
async def auth_logout(request: Request) -> JSONResponse:
    authm.drop_session(bearer(request) or request.cookies.get(SESSION_COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@app.post("/api/auth/password", dependencies=[Depends(auth)])
async def auth_password(request: Request, body: dict[str, Any]) -> JSONResponse:
    user = request.state.user
    if not authm.find(user or "") or not await check_password(user, str(body.get("old", ""))):
        raise HTTPException(400, "Současné heslo nesouhlasí")
    try:
        authm.set_password(user, str(body.get("new", "")))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    authm.drop_user_sessions(user)  # sign out everywhere else
    return login_response(request, user, True)


# --- users (admin) ------------------------------------------------------------------------
@app.get("/api/users", dependencies=[Depends(admin)])
async def users_list() -> list[dict[str, Any]]:
    return authm.public_users()


@app.post("/api/users", dependencies=[Depends(admin)])
async def users_add(body: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        name = authm.add_user(str(body.get("username", "")), str(body.get("password", "")), str(body.get("role", "user")))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    log.info("Uživatel %s vytvořen", name)
    return authm.public_users()


@app.delete("/api/users/{name}", dependencies=[Depends(admin)])
async def users_delete(name: str, request: Request) -> list[dict[str, Any]]:
    user = authm.find(name)
    if user == request.state.user:
        raise HTTPException(400, "Sám sebe smazat nelze")
    try:
        authm.delete_user(name)
    except KeyError:
        raise HTTPException(404, "Uživatel nenalezen") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    presence.remove_user(name)
    alarm.forget(user or name)
    confirm.forget(user or name)
    for d in plugins.devices:  # a new account of the same name must not inherit the right to open
        if d.get("allowed"):
            d["allowed"] = [x for x in d["allowed"] if x != (user or name)]
    store.data["langs"].pop(user or name, None)
    store.data.get("skins", {}).pop(user or name, None)
    store.data["lefties"] = [x for x in store.data.get("lefties", []) if x != (user or name)]
    access.forget(user or name)
    notify.remove_user(user or name)
    screens.remove_user(user or name)
    if store.data.get("layouts", {}).pop(user, None):
        store.save()
    log.info("Uživatel %s smazán", name)
    return authm.public_users()


@app.put("/api/users/{name}", dependencies=[Depends(admin)])
async def users_update(name: str, body: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        if body.get("password"):
            authm.set_password(name, str(body["password"]))
            authm.drop_user_sessions(authm.find(name) or name)
        if body.get("role"):
            authm.set_role(name, str(body["role"]))
    except KeyError:
        raise HTTPException(404, "Uživatel nenalezen") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return authm.public_users()


def user_sees(name: str) -> dict[str, Any]:
    user = authm.find(name)
    if not user:
        raise HTTPException(404, "Uživatel nenalezen")
    lay = user_layout(user)
    return {"hidden": sorted(access.chosen(user)), "areas": lay["areas"], "tile_area": lay["tile_area"], "tile_order": lay["tile_order"]}


@app.get("/api/users/{name}/sees", dependencies=[Depends(admin)])
async def users_sees(name: str) -> dict[str, Any]:
    """What is hidden from him and the areas of his page."""
    return user_sees(name)


@app.put("/api/users/{name}/sees", dependencies=[Depends(admin)])
async def users_hide(name: str, body: dict[str, Any]) -> dict[str, Any]:
    """{hidden: [keys of tiles]}, see access.py"""
    user_sees(name)
    try:
        access.save(authm.find(name) or name, body.get("hidden"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return user_sees(name)


# --- pairing and sensors (done by the plugin the sensor comes from) -----------------------
def pairing_plugin(pid: str) -> None:
    if not (plugins.manifests.get(pid) or {}).get("pairing"):
        raise HTTPException(404, "Plugin párování neumí")


async def by_plugin(pid: str | None, fn: str, *args: Any) -> None:
    try:
        await plugins.call(pid or "", fn, None, *args)
    except PluginError as e:
        raise HTTPException(502, str(e)) from None


@app.get("/api/pairing/{pid}", dependencies=[Depends(admin)])
async def pairing_get(pid: str) -> dict[str, Any]:
    pairing_plugin(pid)
    return sink.pairing_view(pid)


@app.post("/api/pairing/{pid}", dependencies=[Depends(admin)])
async def pairing_start(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    pairing_plugin(pid)
    try:
        t = max(0, min(254, int(body.get("time", 254))))
    except (TypeError, ValueError):
        raise HTTPException(400, "time musí být počet sekund 0–254") from None
    await by_plugin(pid, "pairing.start", t)
    return sink.pairing_view(pid)


@app.post("/api/pairing/{pid}/serial", dependencies=[Depends(admin)])
async def pairing_serial(pid: str, body: dict[str, Any]) -> dict[str, Any]:
    """Adds devices by the serial numbers printed on them, when the plugin offers it."""
    pairing_plugin(pid)
    serials = body.get("serials")
    if not isinstance(serials, list) or not 1 <= len(serials) <= 10 or not all(isinstance(s, str) and 1 <= len(s) <= 40 for s in serials):
        raise HTTPException(400, "Zadej 1–10 sériových čísel")
    if not sink.pairing_view(pid)["serial"]:
        raise HTTPException(400, "Přidání podle sériového čísla teď není k dispozici")
    try:
        await plugins.call(pid, "pairing.serial", None, serials)
    except PluginError as e:
        raise HTTPException(400, str(e)) from None
    return sink.pairing_view(pid)


@app.post("/api/sensors/{name:path}/rename", dependencies=[Depends(admin)])
async def sensor_rename(name: str, body: dict[str, Any]) -> dict[str, Any]:
    new = str(body.get("name", "")).strip().strip("/")
    if not new or len(new) > 60 or "#" in new or "+" in new:
        raise HTTPException(400, "Neplatný název (1–60 znaků, bez # a +)")
    s = registry.sensors.get(name)
    if not s:
        raise HTTPException(404, "Zařízení nenalezeno")
    if new == name:
        return {"ok": True, "name": new}
    if new in registry.sensors:
        raise HTTPException(409, "Zařízení s tímto názvem už existuje")
    await by_plugin(s.plugin, "sensor.rename", name, new)
    if name in registry.sensors:
        registry.rename_sensor(name, new)
        registry.save_sensors()
    await sensor_renamed(name, new)
    return {"ok": True, "name": new}


def check_value(field: dict[str, Any], value: Any) -> Any:
    t = field.get("type")
    if t == "binary":
        if value not in (field.get("value_on", True), field.get("value_off", False)):
            raise HTTPException(400, "Neplatná hodnota")
    elif t == "enum":
        if value not in (field.get("values") or []):
            raise HTTPException(400, "Neplatná hodnota")
    elif t == "numeric":
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise HTTPException(400, "Zadej číslo") from None
        if value.is_integer():
            value = int(value)
        lo, hi = field.get("value_min"), field.get("value_max")
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            raise HTTPException(400, f"Hodnota musí být {field.get('value_min')}–{field.get('value_max')}")
    return value


@app.post("/api/sensors/{name:path}/set", dependencies=[Depends(admin)])
async def sensor_set(name: str, body: dict[str, Any]) -> dict[str, Any]:
    s = registry.sensors.get(name)
    if not s:
        raise HTTPException(404, "Zařízení nenalezeno")
    fields = {f["property"]: f for f in s.features}
    if len(body) != 1 or next(iter(body)) not in fields:
        raise HTTPException(400, "Neznámé nastavení")
    prop, value = next(iter(body.items()))
    value = check_value(fields[prop], value)
    await by_plugin(s.plugin, "sensor.set", name, prop, value)
    return {"ok": True, "sent": {prop: value}}


@app.post("/api/sensors/{name:path}/options", dependencies=[Depends(admin)])
async def sensor_options(name: str, body: dict[str, Any]) -> dict[str, Any]:
    s = registry.sensors.get(name)
    if not s:
        raise HTTPException(404, "Zařízení nenalezeno")
    fields = {f["property"]: f for f in s.options}
    if len(body) != 1 or next(iter(body)) not in fields:
        raise HTTPException(400, "Neznámé nastavení")
    prop, value = next(iter(body.items()))
    value = check_value(fields[prop], value)
    await by_plugin(s.plugin, "sensor.option", name, prop, value)
    s.option_values[prop] = value
    return {"ok": True, "options": {prop: value}}


@app.post("/api/sensors/{name:path}/remove", dependencies=[Depends(admin)])
async def sensor_remove(name: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    s = registry.sensors.get(name)
    if not s:
        raise HTTPException(404, "Zařízení nenalezeno")
    await by_plugin(s.plugin, "sensor.remove", name, bool((body or {}).get("force")))
    registry.sensors.pop(name, None)
    registry.save_sensors()
    changed = False
    for room in store.rooms:
        if room.get("sensor") == name:
            room["sensor"], room["followme"], changed = None, False, True
    changed = motion.removed(name) or changed
    for t in store.data.get("sensor_tiles", []):
        if name in t["sensors"]:
            t["sensors"].remove(name)
            changed = True
    store.data["sensor_tiles"] = [t for t in store.data.get("sensor_tiles", []) if t["sensors"]]
    if changed:
        store.save()
    return {"ok": True}


# --- SLWF modules ---------------------------------------------------------------------------
def known_module_ips() -> set[str]:
    ips = {(a.state.get("wifi") or {}).get("ip") for a in registry.acs.values() if a.plugin == "slwf01pro"}
    ips |= {m["ip"] for m in discovery.results}
    return {i for i in ips if i}


fw_jobs: dict[str, dict[str, Any]] = {}


async def fetch_module_status(ip: str) -> dict[str, Any] | None:
    """Module status or None while it is unreachable (e.g. restarting into its update mode)."""
    try:
        return (await discovery.module_request(ip, "GET", "/api/status", timeout=5)).json()
    except Exception:
        return None


async def run_fw_update(ip: str) -> None:
    """The backend downloads the newest firmware from GitHub and uploads it to the module (signed image, the module
    verifies it). When GitHub cannot be reached the update fails; the module never downloads it itself over HTTPS."""
    job = fw_jobs[ip]
    try:
        st = await fetch_module_status(ip) or {}
        m = await firmware.get_manifest(force=time.time() - firmware.fetched > 30)
        if m and m.get("md5") and fw_tuple(m.get("version")) > fw_tuple(st.get("fw")):
            # The backend downloads the file from GitHub (MD5 from the manifest) and uploads it to the module over
            # the home network – the module needs no HTTPS, whose memory needs made the ESP8266 crash; the module
            # checks the signature itself (firmware 0.1.10+)
            job["state"] = "installing"
            path = await firmware.file(firmware.filename(m["version"]))
            if not path:
                raise RuntimeError("firmware se nepodařilo stáhnout z GitHubu")
            pw = discovery.password_for(ip)
            await push_to_module(path, discovery._url(ip, "/update"), discovery.auth_for(ip, pw))
            log.info("Modul %s: nahrán firmware %s, restartuje se", ip, m["version"])
            return
        # No fallback to the module's own HTTPS download: TLS needs more memory than the ESP8266 has free (N9)
        if not m or not m.get("md5"):
            raise RuntimeError("údaje o nejnovějším firmwaru se nepodařilo načíst z GitHubu – zkus to za chvíli znovu")
        raise RuntimeError(f"modul už má nejnovější firmware {st.get('fw') or m.get('version')}")
    except Exception as e:  # never leave the job hanging in "checking"
        job.update(state="error", error=str(e) or type(e).__name__)
        log.warning("Modul %s: aktualizace firmwaru: %s", ip, job["error"])


@app.post("/api/modules/{ip}/firmware-update", dependencies=[Depends(admin)])
async def module_fw_update(ip: str) -> dict[str, Any]:
    if ip not in known_module_ips():
        raise HTTPException(404, "Neznámý modul")
    if (fw_jobs.get(ip) or {}).get("state") in ("checking", "installing") and time.time() - fw_jobs[ip]["ts"] < 300:
        return {"ok": True, **fw_jobs[ip]}
    fw_jobs[ip] = {"state": "starting", "ts": time.time()}
    spawn(run_fw_update(ip))
    return {"ok": True, **fw_jobs[ip]}


@app.get("/api/modules/{ip}/firmware-update", dependencies=[Depends(admin)])
async def module_fw_job(ip: str) -> dict[str, Any]:
    return fw_jobs.get(ip) or {"state": "idle"}


MODULE_SETTING_KEYS = {"display_name", "hostname", "mqtt_host", "mqtt_port", "mqtt_user", "mqtt_pass", "mqtt_topic",
                       "web_pass", "beeper", "followme_inverted", "followme_timeout", "debug_log", "update_check", "update_url"}


def module_ip(ip: str) -> str:
    if ip not in known_module_ips():
        raise HTTPException(404, "Neznámý modul")
    return ip


async def module_call(ip: str, method: str, path: str, json: Any = None, timeout: float = 8.0) -> Any:
    try:
        r = await discovery.module_request(module_ip(ip), method, path, timeout=timeout, json=json)
        return r.json()
    except (PermissionError, RuntimeError, httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, str(e) or type(e).__name__) from None


@app.get("/api/modules/{ip}/settings", dependencies=[Depends(admin)])
async def module_settings_get(ip: str) -> dict[str, Any]:
    st = await module_call(ip, "GET", "/api/settings")
    # the password the backend logs in with (its own one, or the one entered for module search), shown to administrators
    pw = discovery.password_for(ip)
    if isinstance(st, dict) and pw:
        st["backend_web_pass"] = pw
    return st


@app.put("/api/modules/{ip}/settings", dependencies=[Depends(admin)])
async def module_settings_put(ip: str, body: dict[str, Any]) -> dict[str, Any]:
    data = {k: v for k, v in body.items() if k in MODULE_SETTING_KEYS}
    if not data:
        raise HTTPException(400, "Žádné nastavení")
    if mqtt_accounts.enabled() and ({"hostname", "mqtt_topic"} & data.keys()):
        # a new base topic needs its own Mosquitto account before the module reconnects under it
        try:
            extra = await mqtt_accounts.for_rename(ip, await module_call(ip, "GET", "/api/settings"), data)
        except RuntimeError as e:
            raise HTTPException(503, str(e)) from None
        data.update(extra)
    res = await module_call(ip, "POST", "/api/settings", json=data)
    if "web_pass" in data:  # remember the module's new web password for later calls
        discovery.set_module_password(ip, str(data["web_pass"]))
    return res


@app.get("/api/mqtt-accounts", dependencies=[Depends(admin)])
async def mqtt_accounts_status() -> dict[str, Any]:
    return {**mqtt_accounts.status(), "host": selfupdate.host.status()}


@app.post("/api/modules/{base}/confirm-ip", dependencies=[Depends(admin)])
async def module_confirm_ip(base: str) -> dict[str, Any]:
    """The module moved to another address (DHCP): the administrator confirms it is really that module."""
    ac = registry.acs.get(base)
    ip = (ac.state.get("wifi") or {}).get("ip") if ac else None
    if not ip:
        raise HTTPException(404, "Neznámý modul")
    discovery.confirm_ip(base, ip)
    mqtt_accounts.state.pop(base, None)
    mqtt_accounts.web_state.pop(base, None)
    return {"ok": True, "ip": ip}


@app.post("/api/modules/{ip}/reboot", dependencies=[Depends(admin)])
async def module_reboot(ip: str) -> dict[str, Any]:
    return await module_call(ip, "POST", "/api/reboot")


@app.get("/api/modules/{ip}/logs", dependencies=[Depends(admin)])
async def module_logs(ip: str, since: int = 0) -> dict[str, Any]:
    return await module_call(ip, "GET", f"/api/logs?since={max(0, since)}")


@app.get("/api/modules/{ip}/status", dependencies=[Depends(admin)])
async def module_status(ip: str) -> dict[str, Any]:
    if ip not in known_module_ips():
        raise HTTPException(404, "Neznámý modul")
    try:
        st = (await discovery.module_request(ip, "GET", "/api/status", timeout=5)).json()
    except (PermissionError, RuntimeError, httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, str(e) or type(e).__name__) from None
    return {"fw": st.get("fw"), "update": st.get("update"), "reset_reason": st.get("reset_reason")}


# --- backend self-update -------------------------------------------------------------
_app_manifest: dict[str, Any] = {"m": None, "ts": 0.0, "error": None}
_updates_refreshed = 0.0


async def android_manifest(force: bool) -> dict[str, Any]:
    if force or not _app_manifest["m"] or time.time() - _app_manifest["ts"] > cfg.update_check_interval:
        try:
            m = await fetch_json(cfg.android_manifest_url)
            if not isinstance(m, dict) or "version" not in m:
                raise ValueError("neplatný manifest")
            _app_manifest.update(m=m, ts=time.time(), error=None)
        except Exception as e:
            _app_manifest["error"] = f"{type(e).__name__}: {e}"
    m = _app_manifest["m"] or {}
    return {"latest": m.get("version"), "versionCode": m.get("versionCode"), "error": _app_manifest["error"]}


@app.get("/api/updates", dependencies=[Depends(auth)])
async def updates(refresh: str = "") -> dict[str, Any]:
    """Backend, module firmware and Android app versions in one call. The web UI asks with refresh=1 when the app
    is opened or the home page is shown (GitHub asked at most every 10 min – the API allows 60 requests an hour),
    refresh=force comes from the "check now" button (at most every 30 s)."""
    global _updates_refreshed
    gap = 30 if refresh == "force" else 600
    force = refresh in ("1", "true", "force") and time.time() - _updates_refreshed >= gap
    if force:
        _updates_refreshed = time.time()
    be, fw, am = await asyncio.gather(selfupdate.info(force), firmware.get_manifest(force=force), android_manifest(force))
    return {"backend": be, "firmware": {"latest": fw.get("version") if fw else None}, "app": am}


@app.get("/api/logs", dependencies=[Depends(admin)])
async def backend_logs(n: int = 200) -> dict[str, Any]:
    return {"uptime": round(time.time() - STARTED), "lines": list(ring_log.lines)[-max(1, min(n, 400)):]}


@app.get("/api/backend", dependencies=[Depends(auth)])
async def backend_info(refresh: bool = False) -> dict[str, Any]:
    return await selfupdate.info(refresh)


@app.post("/api/backend/update", dependencies=[Depends(admin)])
async def backend_update() -> dict[str, Any]:
    try:
        selfupdate.start()
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from None
    return await selfupdate.info()


# --- discovery of SLWF modules -------------------------------------------------------
@app.get("/api/discovery", dependencies=[Depends(admin)])
async def discovery_get() -> dict[str, Any]:
    return {
        "settings": discovery.public_settings(),
        "results": [{**m, "needs_broker": discovery.needs_broker(m)} for m in discovery.results],
        "last_scan": discovery.last_scan or None,
        "running": discovery.running,
    }


@app.put("/api/discovery", dependencies=[Depends(admin)])
async def discovery_put(body: dict[str, Any]) -> dict[str, Any]:
    try:
        discovery.update_settings(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return await discovery_get()


@app.post("/api/discovery/scan", dependencies=[Depends(admin)])
async def discovery_scan() -> dict[str, Any]:
    if discovery.running:
        raise HTTPException(409, "Hledání už běží")
    try:
        await discovery.scan()
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return await discovery_get()


@app.delete("/api/discovery/results/{ip}", dependencies=[Depends(admin)])
async def discovery_forget(ip: str) -> dict[str, Any]:
    """Drops a found module from the list, e.g. the old address of a moved one (a search lists it again if it answers)."""
    discovery.results = [m for m in discovery.results if m["ip"] != ip]
    return await discovery_get()


@app.post("/api/discovery/configure", dependencies=[Depends(admin)])
async def discovery_configure(body: dict[str, Any]) -> dict[str, Any]:
    try:
        if body.get("ip"):
            done = [await discovery.configure(str(body["ip"]))]
        else:
            done = await discovery.configure_all()
    except (ValueError, PermissionError, RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(400, str(e)) from None
    return {**(await discovery_get()), "configured": done}


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    text = i18n.tr(exc.detail) if isinstance(exc.detail, str) else exc.detail
    return JSONResponse({"ok": False, "error": text}, status_code=exc.status_code)


@app.middleware("http")
async def no_stale_ui(request: Request, call_next):
    """The web UI changes with every backend version: browsers and the app's WebView must revalidate it
    (a quick 304 thanks to ETag) instead of showing a cached old page after an update."""
    i18n.LANG.set(page_language(request, False))
    resp = await call_next(request)
    if not request.url.path.startswith("/api/") and not request.url.path.startswith("/firmware/"):
        resp.headers["Cache-Control"] = "no-cache"
    for k, v in SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


# N18: no framing, no MIME sniffing, only the origin as referrer to other sites. The UI still has inline scripts and handlers, so the
# CSP allows them; everything else (scripts from other sites, objects, plugins, other connect targets) is blocked.
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # tile.openstreetmap.org requires a Referer (only the origin is sent to other sites, nothing over https -> http)
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self'; media-src 'self' blob:; "
                               "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
}


def page_language(request: Request, page: bool) -> str:
    """A page: what the user has chosen, else (before the login) this browser, else what the browser asks for.
    An answer of the API: the language of the page that asks, it is in the cookie."""
    chosen = None
    if page:
        user = "local" if not authm.enabled else None if authm.setup_required() else authm.session_user(session_token(request))
        chosen = store.data.get("langs", {}).get(user or "")
    return i18n.known(chosen) or i18n.known(request.cookies.get(i18n.COOKIE)) or i18n.accepted(request.headers.get("accept-language"))


def localized(request: Request, file: str) -> Response:
    lang = page_language(request, True)
    raw, etag = i18n.page(file, lang)
    user = authm.session_user(session_token(request)) if authm.enabled and not authm.setup_required() else "local"
    if user and store.data.get("langs_seen", {}).get(user) != lang:  # notifications have to know it as well
        store.data.setdefault("langs_seen", {})[user] = lang
        store.save()
    headers = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Cookie, Accept-Language"}
    resp = Response(status_code=304, headers=headers) if request.headers.get("if-none-match") == etag else \
        Response(raw, media_type="text/html; charset=utf-8", headers=headers)
    if request.cookies.get(i18n.COOKIE) != lang:
        resp.set_cookie(i18n.COOKIE, lang, max_age=365 * 86400, samesite="lax", path="/")
    return resp


@app.get("/")
@app.get("/index.html")
async def ui_page(request: Request) -> Response:
    return localized(request, "index.html")


app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
