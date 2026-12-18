"""housecontrol backend – REST API + web UI."""
import asyncio
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .automation import FollowMe, Scheduler, clean_control
from .config import cfg
from .discovery import Discovery
from .firmware import Firmware
from .mqtt_service import MqttService
from .registry import Registry
from .selfupdate import SelfUpdate
from .store import Store, new_id

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("housecontrol")

STATIC = Path(__file__).parent / "static"
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MODES = {"off", "auto", "cool", "dry", "heat", "fan_only"}
FANS = {"auto", "silent", "low", "medium", "high", "turbo"}

registry = Registry()
store = Store(cfg.data_dir / "config.json")
mqtt = MqttService(cfg, registry)
followme = FollowMe(cfg, registry, store, mqtt)
scheduler = Scheduler(cfg, store, mqtt)
firmware = Firmware(cfg)
discovery = Discovery(store, cfg.module_http_port)
selfupdate = SelfUpdate(cfg)
mqtt.on_sensor = followme.on_sensor


@asynccontextmanager
async def lifespan(_: FastAPI):
    tasks = [asyncio.create_task(t) for t in (mqtt.run(), followme.loop(), scheduler.loop(), discovery.loop(cfg.discovery_interval), selfupdate.loop(cfg.update_check_interval))]
    log.info("housecontrol backend %s, MQTT %s:%s, data %s", cfg.version, cfg.mqtt_host, cfg.mqtt_port, cfg.data_dir)
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="housecontrol", version=cfg.version, lifespan=lifespan)


def auth(request: Request) -> None:
    """Optional shared token (API_TOKEN) – header 'Authorization: Bearer …' or cookie 'hc_token'."""
    if not cfg.api_token:
        return
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get("hc_token")
    if token != cfg.api_token:
        raise HTTPException(401, "Chybí nebo nesouhlasí API token")


# --- helpers ------------------------------------------------------------------
def room_view(room: dict[str, Any]) -> dict[str, Any]:
    ac = registry.acs.get(room.get("ac") or "")
    sensor = registry.sensors.get(room.get("sensor") or "")
    return {
        **room,
        "ac_state": ac.to_dict() if ac else None,
        "sensor_state": sensor.to_dict() if sensor else None,
        "followme_status": followme.status(room["id"]),
    }


def validate_room(body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("name", "")).strip()
    if not name or len(name) > 40:
        raise HTTPException(400, "Název místnosti musí mít 1–40 znaků")
    return {
        "name": name,
        "ac": (body.get("ac") or None),
        "sensor": (body.get("sensor") or None),
        "followme": bool(body.get("followme", False)),
        "temp_source": "ac" if body.get("temp_source") == "ac" else "sensor",
    }


def validate_schedule(entries: Any) -> list[dict[str, Any]]:
    if not isinstance(entries, list) or len(entries) > 50:
        raise HTTPException(400, "Plán musí být seznam (max. 50 položek)")
    out = []
    for e in entries:
        t = str(e.get("time", ""))
        days = sorted({int(d) for d in e.get("days", []) if str(d).isdigit() and 0 <= int(d) <= 6})
        if not TIME_RE.match(t):
            raise HTTPException(400, f"Neplatný čas '{t}' (HH:MM)")
        if not days:
            raise HTTPException(400, "Každá položka plánu musí mít aspoň jeden den")
        action = clean_control(e.get("action", {}))
        if action.get("mode") is not None and action["mode"] not in MODES:
            raise HTTPException(400, "Neplatný režim")
        if action.get("fan") is not None and action["fan"] not in FANS:
            raise HTTPException(400, "Neplatný ventilátor")
        if "target" in action:
            action["target"] = float(action["target"])
        if not action:
            raise HTTPException(400, "Položka plánu nemá žádnou akci")
        out.append({"id": e.get("id") or new_id(), "enabled": bool(e.get("enabled", True)), "days": days, "time": t, "action": action})
    return sorted(out, key=lambda x: x["time"])


# --- API ------------------------------------------------------------------------
@app.get("/api/info", dependencies=[Depends(auth)])
async def info() -> dict[str, Any]:
    return {
        "version": cfg.version,
        "mqtt": {"connected": mqtt.connected, "host": cfg.mqtt_host, "port": cfg.mqtt_port},
        "zigbee2mqtt": mqtt.z2m_seen,
        "time": scheduler.now().isoformat(timespec="seconds"),
        "timezone": cfg.timezone,
    }


@app.get("/api/overview", dependencies=[Depends(auth)])
async def overview() -> dict[str, Any]:
    return {
        "rooms": [room_view(r) for r in store.rooms],
        "acs": [a.to_dict() for a in sorted(registry.acs.values(), key=lambda a: a.id)],
        "sensors": [s.to_dict() for s in sorted(registry.sensors.values(), key=lambda s: s.name)],
        "mqtt": mqtt.connected,
        "zigbee2mqtt": mqtt.z2m_seen,
        "schedule_log": scheduler.last_runs,
    }


@app.get("/api/acs", dependencies=[Depends(auth)])
async def acs() -> list[dict[str, Any]]:
    return [a.to_dict() for a in registry.acs.values()]


@app.post("/api/acs/{ac_id:path}/control", dependencies=[Depends(auth)])
async def ac_control(ac_id: str, body: dict[str, Any]) -> dict[str, Any]:
    if ac_id not in registry.acs:
        raise HTTPException(404, "Klimatizace nenalezena")
    cmd = clean_control(body)
    if not cmd:
        raise HTTPException(400, "Žádný platný příkaz")
    try:
        await mqtt.publish(f"{ac_id}/set", cmd)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    return {"ok": True, "sent": cmd}


@app.get("/api/sensors", dependencies=[Depends(auth)])
async def sensors() -> list[dict[str, Any]]:
    return [s.to_dict() for s in registry.sensors.values()]


@app.get("/api/rooms", dependencies=[Depends(auth)])
async def rooms() -> list[dict[str, Any]]:
    return [room_view(r) for r in store.rooms]


@app.post("/api/rooms", dependencies=[Depends(auth)])
async def room_create(body: dict[str, Any]) -> dict[str, Any]:
    room = store.upsert_room(validate_room(body))
    await followme.send(room)
    return room_view(room)


@app.put("/api/rooms/{room_id}", dependencies=[Depends(auth)])
async def room_update(room_id: str, body: dict[str, Any]) -> dict[str, Any]:
    if not store.room(room_id):
        raise HTTPException(404, "Místnost nenalezena")
    room = store.upsert_room({**validate_room(body), "id": room_id})
    await followme.send(room)
    return room_view(room)


@app.delete("/api/rooms/{room_id}", dependencies=[Depends(auth)])
async def room_delete(room_id: str) -> dict[str, Any]:
    if not store.delete_room(room_id):
        raise HTTPException(404, "Místnost nenalezena")
    return {"ok": True}


@app.put("/api/rooms/{room_id}/schedule", dependencies=[Depends(auth)])
async def room_schedule(room_id: str, body: list[dict[str, Any]]) -> dict[str, Any]:
    room = store.room(room_id)
    if not room:
        raise HTTPException(404, "Místnost nenalezena")
    room["schedule"] = validate_schedule(body)
    store.save()
    return room_view(room)


@app.get("/api/firmware", dependencies=[Depends(auth)])
async def firmware_info(refresh: bool = False) -> dict[str, Any]:
    m = await firmware.get_manifest(force=refresh)
    modules = [
        {"id": a.id, "name": a.state.get("name") or a.id, "fw": a.state.get("fw"), "ip": (a.state.get("wifi") or {}).get("ip")}
        for a in registry.acs.values()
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
        raise HTTPException(502, f"Stažení z GitHubu selhalo: {e}")
    if not path:
        raise HTTPException(404, "Firmware nenalezen")
    return FileResponse(path, media_type="application/octet-stream", filename=name)


# --- backend self-update -------------------------------------------------------------
@app.get("/api/backend", dependencies=[Depends(auth)])
async def backend_info(refresh: bool = False) -> dict[str, Any]:
    return await selfupdate.info(refresh)


@app.post("/api/backend/update", dependencies=[Depends(auth)])
async def backend_update() -> dict[str, Any]:
    try:
        selfupdate.start()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return await selfupdate.info()


# --- discovery of SLWF modules -------------------------------------------------------
@app.get("/api/discovery", dependencies=[Depends(auth)])
async def discovery_get() -> dict[str, Any]:
    return {
        "settings": discovery.public_settings(),
        "results": [{**m, "needs_broker": discovery.needs_broker(m)} for m in discovery.results],
        "last_scan": discovery.last_scan or None,
        "running": discovery.running,
    }


@app.put("/api/discovery", dependencies=[Depends(auth)])
async def discovery_put(body: dict[str, Any]) -> dict[str, Any]:
    try:
        discovery.update_settings(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await discovery_get()


@app.post("/api/discovery/scan", dependencies=[Depends(auth)])
async def discovery_scan() -> dict[str, Any]:
    if discovery.running:
        raise HTTPException(409, "Hledání už běží")
    try:
        await discovery.scan()
    except ValueError as e:
        raise HTTPException(400, str(e))
    return await discovery_get()


@app.post("/api/discovery/configure", dependencies=[Depends(auth)])
async def discovery_configure(body: dict[str, Any]) -> dict[str, Any]:
    try:
        if body.get("ip"):
            done = [await discovery.configure(str(body["ip"]))]
        else:
            done = await discovery.configure_all()
    except (ValueError, PermissionError, RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(400, str(e))
    return {**(await discovery_get()), "configured": done}


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"ok": False, "error": exc.detail}, status_code=exc.status_code)


app.mount("/", StaticFiles(directory=STATIC, html=True), name="ui")
