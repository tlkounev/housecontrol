"""Plugins: support for devices of any vendor, added by an administrator (web UI: administration → devices).

A plugin is one JavaScript file that starts with its description (manifest) in a comment, so what it wants is known
without running it. It runs in a closed engine in its own process (plugin_worker.py); every connection goes through
Plugins.request here, which lets it only to the addresses of devices the administrator added and to internet hosts named
in the approved manifest. How to write one: plugins/README.md in the repository.

config.json: "plugins" {id: {version, sha256, settings, source}}, "devices" [{id, plugin, kind, name, config, info, auto}]
(auto = found by the plugin itself; "can" of a light = the administrator's choice of what it can do; "secret" = what the plugin
got for the device from the vendor's account when the administrator signed in);
the files are in <data>/plugins/<id>.js. The plugins of the catalogue come with the backend, too."""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import socket
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiomqtt
import httpx

from .backup import BackupError, plugin_zip
from . import custom, notify, things
from .ghfetch import fetch_json, fetch_text
from .plugin_devices import PluginDevices, PluginError, device_id
from .store import Store, new_id

log = logging.getLogger("plugins")

API = 1
KINDS = {"plug", "light", "sensor", "ac", "vacuum", "remote", "tv", "car", "gate", "lock", *things.DEVICE_KINDS}
TV_KEYS = {"power", "guide", "settings", "up", "down", "left", "right", "ok", "back", "home", "vol_up", "vol_down", "mute", "ch_up",
           "ch_down", "enter"}
MAX_SOURCE = 256 * 1024
MAX_BODY = 1 << 20          # one HTTP answer for a plugin
MAX_LINE = 4 << 20          # one message from the worker
BUSY_LIMIT = 5.0            # s of computing without a break, then the plugin is killed
CALL_TIMEOUT = 40.0
MAX_REQUESTS = 24           # at a time, per plugin
MAX_SOCKETS = 8             # open TCP connections, per plugin
MAX_JOBS = 100              # everything a plugin waits for, sleeping included
MAX_WAITING = 1000          # messages a plugin has not handled yet; more are dropped
POLL_BUSY, POLL_IDLE = 10.0, 30.0  # s between two questions about the state of a vacuum cleaner
POLL_TV = 10.0
NO_EVENTS = 6 * 3600       # s before a camera without events is asked about them again
POLL_CAR = 300.0            # makers allow only a few questions an hour
FIND_NETWORK = 24           # the part of the home network searched for a device
RESTART_AFTER = 30.0        # s before a plugin that ended is started again
BUNDLED = next((d for d in (Path(__file__).parents[1] / "plugins", Path(__file__).parents[2] / "plugins") if (d / "catalog.json").exists()),
               Path("/nonexistent"))
ID_RE = re.compile(r"[a-z][a-z0-9-]{1,30}")
KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,30}")
HOST_RE = re.compile(r"(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")
MANIFEST_RE = re.compile(r"\s*/\*\s*housecontrol-plugin\s*(\{.*?\})\s*\*/", re.S)
TOPIC_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}(/[A-Za-z0-9_.-]{1,64}){0,5}")
FILTER_RE = re.compile(r"(\{[a-z][a-z0-9_]*\}|[A-Za-z0-9_.-]+|\+)(/([A-Za-z0-9_.-]+|\+))*(/#)?")
FIELD_TYPES = {"text", "secret", "host", "number", "topic", "choice", "bool"}
DROP_HEADERS = {"host", "content-length", "connection", "transfer-encoding", "upgrade", "proxy-authorization", "te", "trailer"}


# --- manifest --------------------------------------------------------------------------------
def _text(m: dict[str, Any], key: str, limit: int, required: bool = True) -> str:
    v = m.get(key, "")
    if not isinstance(v, str) or len(v) > limit or (required and not v.strip()):
        raise PluginError(f"Popis pluginu: chybí nebo je neplatné „{key}“")
    return v.strip()


def _fields(raw: Any, where: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > 20:
        raise PluginError(f"Popis pluginu: „{where}“ musí být seznam")
    out: list[dict[str, Any]] = []
    for f in raw:
        if not isinstance(f, dict) or not KEY_RE.fullmatch(str(f.get("key", ""))) or f.get("type", "text") not in FIELD_TYPES:
            raise PluginError(f"Popis pluginu: neplatné políčko v „{where}“")
        out.append({"key": f["key"], "label": _text(f, "label", 80), "type": f.get("type", "text"), "hint": _text(f, "hint", 300, False),
                    "default": _text(f, "default", 100, False),
                    "required": bool(f.get("required", True)) and f.get("type") != "bool"})
        if f.get("type") == "choice":
            try:
                out[-1]["options"] = custom.options(f.get("options"), f["key"])
            except custom.Bad:
                raise PluginError(f"Popis pluginu: neplatné políčko v „{where}“") from None
    if len({f["key"] for f in out}) != len(out):
        raise PluginError(f"Popis pluginu: políčko v „{where}“ je dvakrát")
    return out


def _i18n(raw: Any) -> dict[str, dict[str, str]]:
    ok = isinstance(raw, dict) and len(raw) <= 50 and all(
        isinstance(t, dict) and len(t) <= 500 and all(isinstance(v, str) and len(v) <= 1000 for v in t.values()) for t in raw.values())
    if raw is not None and not ok:
        raise PluginError("Popis pluginu: neplatné „i18n“")
    return raw or {}


def parse_manifest(source: str) -> dict[str, Any]:
    if len(source.encode("utf-8", "replace")) > MAX_SOURCE:
        raise PluginError(f"Plugin je větší než {MAX_SOURCE // 1024} kB")
    found = MANIFEST_RE.match(source.lstrip("\ufeff"))
    if not found:
        raise PluginError("Tohle není plugin pro Housecontrol: na začátku souboru chybí jeho popis")
    try:
        m = json.loads(found[1])
    except ValueError as e:
        raise PluginError(f"Popis pluginu není platný JSON: {e}") from None
    if m.get("api") != API:
        raise PluginError(f"Plugin je pro jinou verzi rozhraní ({m.get('api')}), tenhle backend umí {API}. Zkus aktualizovat backend.")
    if not ID_RE.fullmatch(str(m.get("id", ""))):
        raise PluginError("Popis pluginu: neplatné „id“")
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(m.get("version", ""))):
        raise PluginError("Popis pluginu: „version“ musí být ve tvaru 1.2.3")
    kinds = m.get("kinds")
    try:
        tiles = custom.parse(m["id"], m.get("tiles", []), KINDS)
    except custom.Bad as e:
        raise PluginError(f"Popis pluginu: chyba v „{e}“") from None
    kinds = [] if kinds is None and tiles else kinds
    if not isinstance(kinds, list) or not kinds and not tiles or not set(map(str, kinds)) <= KINDS:
        raise PluginError("Popis pluginu: neznámý druh zařízení v „kinds“")
    ports, hosts = m.get("device_ports", []), m.get("internet_hosts", [])
    if not isinstance(ports, list) or len(ports) > 10 or not all(type(p) is int and 0 < p < 65536 for p in ports):
        raise PluginError("Popis pluginu: neplatné „device_ports“")
    if not isinstance(hosts, list) or len(hosts) > 10 or not all(isinstance(h, str) and "." in h and HOST_RE.fullmatch(h) for h in hosts):
        raise PluginError("Popis pluginu: neplatné „internet_hosts“")
    settings = _fields(m.get("settings", []), "settings")
    topics, skip = m.get("mqtt_topics", []), m.get("mqtt_skip", [])
    pub = m.get("mqtt_publish", topics)
    keys = {f["key"] for f in settings if f["type"] == "topic"}
    if not all(isinstance(x, list) and len(x) <= 20 for x in (topics, skip, pub)):
        raise PluginError("Popis pluginu: „mqtt_topics“ musí být seznam")
    for t in [*topics, *skip, *pub]:
        known = isinstance(t, str) and FILTER_RE.fullmatch(t) and set(re.findall(r"\{(.*?)\}", t)) <= keys
        if not known or t.split("/")[0] == "housecontrol":
            raise PluginError("Popis pluginu: neplatné „mqtt_topics“")
    return {"id": m["id"], "name": _text(m, "name", 40), "version": m["version"], "description": _text(m, "description", 500, False),
            "author": _text(m, "author", 80, False), "kinds": sorted({*kinds, *(t["kind"] for t in tiles)}), "tiles": tiles,
            "device_ports": sorted(set(ports)),
            "internet_hosts": sorted({h.lower() for h in hosts}), "settings": settings, "mqtt_topics": topics,
            "mqtt_skip": skip, "mqtt_publish": pub, "setup": _text(m, "setup", 500, False),
            "pairing": m.get("pairing") is True, "backup": m.get("backup") is True,
            "events": m.get("events") is True, "i18n": _i18n(m.get("i18n")),
            "login": _text(m, "login", 80, False),
            "device": _fields(m.get("device", []), "device"), "signin": _fields(m.get("signin", []), "signin")}


def version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".")) if re.fullmatch(r"\d+\.\d+\.\d+", v) else (0, 0, 0)


def rights(m: dict[str, Any] | None) -> set[str]:
    """What the administrator approves; more than before must be visible on an update."""
    if not m:
        return set()
    return ({f"port:{p}" for p in m["device_ports"]} | {f"internet:{h}" for h in m["internet_hosts"]}
            | {f"mqtt:{t}" for t in m["mqtt_topics"]} | {f"mqttpub:{t}" for t in m["mqtt_publish"]}
            | {f"kind:{k}" for k in m["kinds"]} | {f"setting:{f['key']}" for f in m["settings"]}
            | {f"signin:{f['key']}" for f in m["signin"]}
            | ({"login"} if m["login"] else set()))


def clean_fields(fields: list[dict[str, Any]], body: dict[str, Any], old: dict[str, Any] | None = None) -> dict[str, Any]:
    """Values of the plugin's form fields; an empty secret keeps the stored one."""
    old, out = old or {}, {}
    for f in fields:
        k, v = f["key"], body.get(f["key"])
        if f["type"] == "secret" and v in (None, ""):
            v = old.get(k)
        v = "" if v is None else str(v) if f["type"] == "secret" else str(v).strip()
        if len(v) > 300:
            raise PluginError(f"{f['label']}: příliš dlouhé")
        v = v or f["default"]
        if not v:
            if f["required"]:
                raise PluginError(f"Vyplň: {f['label']}")
            continue
        if f["type"] == "host":
            v = v.lower()
            if not HOST_RE.fullmatch(v):
                raise PluginError(f"{f['label']}: neplatná adresa")
        elif f["type"] == "topic":
            v = v.strip("/")
            if not TOPIC_RE.fullmatch(v) or v.split("/")[0] == "housecontrol":
                raise PluginError(f"{f['label']}: neplatné téma")
        elif f["type"] == "choice" and v not in f["options"] or f["type"] == "bool" and v not in ("yes", "no"):
            raise PluginError(f"{f['label']}: vyber z nabídky")
        elif f["type"] == "number":
            try:
                float(v.replace(",", "."))
            except ValueError:
                raise PluginError(f"{f['label']}: zadej číslo") from None
            v = v.replace(",", ".")
        out[k] = v
    return out


# --- one running plugin ------------------------------------------------------------------------
class Worker:
    def __init__(self, pid: str, source: str, host: Plugins) -> None:
        self.pid, self.source, self.host = pid, source, host
        self.http_jobs = 0
        self.sockets: dict[int, tuple[asyncio.StreamReader, asyncio.StreamWriter]] = {}
        self.started = 0.0
        self.dropped = False
        self.proc: asyncio.subprocess.Process | None = None
        self.calls: dict[int, asyncio.Future] = {}
        self.seq = 0
        self.outstanding = 0
        self.timer: asyncio.TimerHandle | None = None
        self.jobs: set[asyncio.Task] = set()
        self.start_lock = asyncio.Lock()
        self.loaded: asyncio.Future | None = None
        self.why = ""

    async def start(self) -> None:
        async with self.start_lock:
            if self.proc and self.proc.returncode is None:
                return
            self.why, self.outstanding, self.started, self.dropped = "", 0, time.time(), False
            self.proc = await asyncio.create_subprocess_exec(
                sys.executable, "-I", str(Path(__file__).parent / "plugin_worker.py"), stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=MAX_LINE, cwd="/",
                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"})
            self.loaded = asyncio.get_running_loop().create_future()
            self._spawn(self._read(self.proc))
            # starting Python takes a while on a small computer, so the time limit for the first message is longer
            self._send({"t": "load", "source": self.source}, 30)
            await self.loaded
        self._spawn(self.host.on_started(self.pid))

    @property
    def running(self) -> bool:
        return bool(self.proc and self.proc.returncode is None and self.loaded and self.loaded.done() and not self.loaded.exception())

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.jobs.add(t)
        t.add_done_callback(self.jobs.discard)

    def _send(self, m: dict[str, Any], limit: float = BUSY_LIMIT) -> None:
        if not self.proc or self.proc.returncode is not None:
            return
        self.proc.stdin.write(json.dumps(m).encode() + b"\n")
        self.outstanding += 1
        if not self.timer:
            self.timer = asyncio.get_running_loop().call_later(limit, self.kill, "plugin se zacyklil")

    def _idle(self) -> None:
        self.outstanding -= 1
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.outstanding > 0:
            self.timer = asyncio.get_running_loop().call_later(BUSY_LIMIT, self.kill, "plugin se zacyklil")

    def kill(self, why: str = "zastaven") -> None:
        if self.proc and self.proc.returncode is None:
            self.why = why
            self.proc.kill()

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        try:
            while line := await proc.stdout.readline():
                m = json.loads(line)
                t = m.get("t")
                if t == "idle":
                    self._idle()
                elif t == "loaded":
                    if not self.loaded.done():
                        self.loaded.set_result(None)
                elif t == "fault":
                    self.why = f"chyba v pluginu: {str(m.get('error'))[:300]}"
                    break
                elif t == "log":
                    log.info("%s: %s", self.pid, str(m.get("msg"))[:500])
                elif t == "done":
                    f = self.calls.pop(m.get("id"), None)
                    if f and not f.done():
                        if m.get("ok"):
                            f.set_result(m.get("value"))
                        else:
                            f.set_exception(PluginError(str(m.get("error"))[:500]))
                elif t == "req":
                    self._spawn(self._request(m))
                elif t == "tell":  # in order, so not as a task
                    try:
                        await self.host.sink.tell(self.pid, str(m.get("op")), m.get("arg"))
                    except Exception:  # our mistake, not a reason to stop the plugin
                        log.exception("Plugin %s: %s", self.pid, m.get("op"))
        except (ValueError, AttributeError, TypeError) as e:  # not the agreed messages, or an over-long line
            self.why = f"nesrozumitelná odpověď pluginu ({type(e).__name__})"
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            for _, writer in self.sockets.values():
                writer.close()
            self.sockets.clear()
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.host.workers.get(self.pid) in (self, None):
                self.host.sink.status[self.pid] = {"ok": False, "text": self.why or "plugin skončil"}
            err = PluginError(f"Plugin {self.pid} skončil: {self.why or 'neočekávaně'}")
            if self.loaded and not self.loaded.done():
                self.loaded.set_exception(err)
            for f in self.calls.values():
                if not f.done():
                    f.set_exception(err)
            self.calls.clear()
            if self.why != "zastaven":
                log.warning("%s", err)

    async def _request(self, m: dict[str, Any]) -> None:
        rid, arg = m.get("id"), m.get("arg") or {}
        try:
            if len(self.jobs) > MAX_JOBS:
                raise PluginError("příliš mnoho požadavků najednou")
            if m.get("op") == "sleep":
                await asyncio.sleep(max(0.0, min(float(arg.get("ms", 0)) / 1000, 30)))
                value: Any = None
            elif m.get("op") == "http":
                if self.http_jobs >= MAX_REQUESTS:
                    raise PluginError("příliš mnoho požadavků najednou")
                self.http_jobs += 1
                try:
                    value = await self.host.request(self.pid, arg)
                finally:
                    self.http_jobs -= 1
            elif str(m.get("op")).startswith("tcp."):
                value = await self._tcp(m["op"][4:], arg)
            elif m.get("op") == "mqtt":
                value = await self.host.publish(self.pid, arg)
            else:
                raise PluginError("neznámý požadavek")
            self._send({"t": "reply", "id": rid, "ok": True, "value": value})
        except Exception as e:
            self._send({"t": "reply", "id": rid, "ok": False, "error": str(e) or type(e).__name__})

    async def _tcp(self, op: str, arg: dict[str, Any]) -> Any:
        limit = max(0.1, min(float(arg.get("timeout", 5000)) / 1000, 20))
        if op == "open":
            if len(self.sockets) >= MAX_SOCKETS:
                raise PluginError("příliš mnoho spojení najednou")
            proc = self.proc
            pair = await self.host.connect(self.pid, arg, limit)
            if self.proc is not proc or proc.returncode is not None or len(self.sockets) >= MAX_SOCKETS:
                pair[1].close()
                raise PluginError("spojení už nikdo nechce")
            self.seq += 1
            self.sockets[self.seq] = pair
            return self.seq
        pair = self.sockets.get(arg.get("id"))
        if op == "close":
            if self.sockets.pop(arg.get("id"), None):
                pair[1].close()
            return None
        if not pair:
            raise PluginError("spojení je zavřené")
        try:
            async with asyncio.timeout(limit):
                if op == "read":
                    return (await pair[0].read(65536)).hex()  # empty = the other side closed it
                if op == "write":
                    pair[1].write(bytes.fromhex(str(arg.get("data") or "")))
                    return await pair[1].drain()
        except TimeoutError:
            raise PluginError("zařízení neodpovědělo včas") from None
        except OSError as e:
            raise PluginError(f"spojení se přerušilo ({type(e).__name__})") from None
        raise PluginError("neznámý požadavek")

    def event(self, fn: str, *args: Any) -> None:
        """A message for the plugin without an answer. Lost while it is not running: it gets the retained ones on start."""
        if not self.running:
            return
        if self.outstanding > MAX_WAITING:
            if not self.dropped:
                self.dropped = True
                log.warning("Plugin %s nestíhá, zprávy se zahazují", self.pid)
            return
        self._send({"t": "event", "fn": fn, "args": list(args)})

    async def call(self, fn: str, *args: Any, timeout: float = CALL_TIMEOUT) -> Any:
        async def run() -> Any:
            await self.start()
            self.seq += 1
            n = self.seq
            f = self.calls[n] = asyncio.get_running_loop().create_future()
            try:
                self._send({"t": "call", "id": n, "fn": fn, "args": list(args)})
                return await f
            finally:
                self.calls.pop(n, None)
        try:
            return await asyncio.wait_for(run(), timeout)
        except (asyncio.TimeoutError, TimeoutError):
            raise PluginError("zařízení neodpovědělo včas") from None

    async def close(self) -> None:
        self.kill()
        if self.jobs:
            await asyncio.gather(*self.jobs, return_exceptions=True)


# --- all plugins ---------------------------------------------------------------------------------
class Plugins:
    def __init__(self, store: Store, data_dir: Path, catalog_url: str, sink: PluginDevices, mqtt=None) -> None:
        self.store, self.sink, self.mqtt = store, sink, mqtt
        self.dir = data_dir / "plugins"
        self.catalog_url = catalog_url
        self.workers: dict[str, Worker] = {}
        self.on_command: Callable[[str, dict[str, Any]], None] | None = None  # our command for an air conditioner
        self.manifests: dict[str, dict[str, Any]] = {}
        self.broken: dict[str, str] = {}
        self.asked: dict[str, float] = {}      # vacuum cleaner -> when it was last asked for its state
        self.trying: dict[str, set[str]] = {}  # addresses of a device just being added (before it is saved)
        self.http = httpx.AsyncHTTPTransport(verify=False, retries=0, limits=httpx.Limits(keepalive_expiry=5))
        self.https = httpx.AsyncHTTPTransport(retries=0)
        self.bundled = self._catalog_items(json.loads((BUNDLED / "catalog.json").read_text(encoding="utf-8"))) if BUNDLED.exists() else []
        self.catalog_cache: tuple[float, list[dict[str, Any]]] = (0.0, self.bundled)
        self.shipped: dict[str, dict[str, Any]] = {}
        for x in self.bundled:
            try:
                self.shipped[x["id"]] = parse_manifest((BUNDLED / f"{x['id']}.js").read_text(encoding="utf-8"))
            except (OSError, PluginError) as e:
                log.warning("Přibalený plugin %s: %s", x["id"], e)
        for pid, p in self.installed.items():
            try:
                self.manifests[pid] = parse_manifest(self._source(pid, p))
            except (OSError, PluginError) as e:
                self.broken[pid] = str(e)
                log.warning("Plugin %s nejde načíst: %s", pid, e)
        self.tiles_changed()

    @property
    def installed(self) -> dict[str, dict[str, Any]]:
        return self.store.data.setdefault("plugins", {})

    @property
    def devices(self) -> list[dict[str, Any]]:
        return self.store.data.setdefault("devices", [])

    def device(self, did: str) -> dict[str, Any] | None:
        return next((d for d in self.devices if d["id"] == did), None)

    def _source(self, pid: str, p: dict[str, Any]) -> str:
        src = (self.dir / f"{pid}.js").read_text(encoding="utf-8")
        if hashlib.sha256(src.encode()).hexdigest() != p.get("sha256"):
            raise PluginError("soubor pluginu se liší od schváleného – nainstaluj ho znovu")
        return src

    def tiles_changed(self) -> None:
        """Tiles described by the installed plugins, for everybody who works with them."""
        custom.installed(list(self.manifests.values()))
        for d in self.devices:  # a device filled in by hand can do everything its plugin describes
            if not d.get("auto") and (d["kind"] in custom.kinds or d["kind"] in things.DEVICE_KINDS):
                d.setdefault("info", {})["can"] = list(things.actions(d["kind"]))
        notify.plugin_props()

    def descriptions(self) -> list[dict[str, Any]]:
        """For translations: the installed plugins and the ones that come with the backend."""
        return [*self.manifests.values(), *(m for k, m in self.shipped.items() if k not in self.manifests)]

    # --- what the web UI sees (secrets never leave the backend) -------------------------------
    @staticmethod
    def _shown(m: dict[str, Any] | None) -> dict[str, Any] | None:
        return {k: v for k, v in m.items() if k != "i18n"} if m else None

    @staticmethod
    def _public(fields: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
        out = {f["key"]: values.get(f["key"], "") for f in fields if f["type"] != "secret"}
        return {**out, "_set": [f["key"] for f in fields if f["type"] == "secret" and values.get(f["key"])]}

    def public(self) -> dict[str, Any]:
        plugins = []
        for pid, p in self.installed.items():
            m = self.manifests.get(pid)
            plugins.append({"id": pid, "version": p.get("version"), "source": p.get("source"), "manifest": self._shown(m),
                            "error": self.broken.get(pid),
                            "settings": self._public(m["settings"], p.get("settings", {})) if m else {}})
        devs = []
        for d in self.devices:
            m = self.manifests.get(d["plugin"])
            devs.append({**{k: d.get(k) for k in ("id", "plugin", "kind", "name", "info", "auto")},
                         "config": self._public(m["device"], d["config"]) if m else {}})
        return {"plugins": plugins, "devices": devs}

    # --- installing -----------------------------------------------------------------------------
    def inspect(self, source: str) -> dict[str, Any]:
        m = parse_manifest(source)
        old = self.installed.get(m["id"])
        known = rights(self.manifests.get(m["id"]))
        return {"manifest": self._shown(m), "sha256": hashlib.sha256(source.encode()).hexdigest(),
                "installed": old.get("version") if old else None,
                "new_rights": sorted(rights(m) - known) if old else []}

    async def install(self, source: str, origin: str) -> dict[str, Any]:
        """Starts the plugin first; one that does not even load does not replace the working version."""
        info = self.inspect(source)
        m, pid = parse_manifest(source), info["manifest"]["id"]  # also with the translations
        settings = (self.installed.get(pid) or {}).get("settings") or {}
        for f in m["settings"]:
            if f["default"]:
                settings.setdefault(f["key"], f["default"])
        w = Worker(pid, source, self)
        try:
            await asyncio.wait_for(w.start(), 30)
        except (asyncio.TimeoutError, TimeoutError):
            await w.close()
            raise PluginError("Plugin se nespustil včas") from None
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f"{pid}.tmp"
        await asyncio.to_thread(tmp.write_text, source, encoding="utf-8")
        tmp.replace(self.dir / f"{pid}.js")
        old = self.workers.pop(pid, None)
        self.workers[pid], self.manifests[pid] = w, m
        self.broken.pop(pid, None)
        self.tiles_changed()
        self.installed[pid] = {"version": m["version"], "sha256": info["sha256"], "source": origin, "ts": int(time.time()),
                               "settings": settings}
        self.store.save()
        if old:
            await old.close()
        self.route(pid)
        await self.on_started(pid)  # it was started before it was known here
        log.info("Plugin %s %s nainstalován (%s)", m["name"], m["version"], "katalog" if origin == "catalog" else "soubor")
        return info

    async def remove(self, pid: str) -> None:
        if pid not in self.installed:
            raise KeyError(pid)
        w = self.workers.pop(pid, None)
        if w:
            await w.close()
        self.store.data["devices"] = [d for d in self.devices if d["plugin"] != pid]
        del self.installed[pid]
        self.manifests.pop(pid, None)
        self.broken.pop(pid, None)
        self.tiles_changed()
        if self.mqtt:
            self.mqtt.routes.pop(pid, None)
        self.sink.forget(pid)
        self.store.save()
        (self.dir / f"{pid}.js").unlink(missing_ok=True)
        log.info("Plugin %s odebrán", pid)

    @staticmethod
    def _catalog_items(raw: Any) -> list[dict[str, Any]]:
        keys = ("id", "name", "version", "description", "file", "sha256")
        return [{k: str(x.get(k, ""))[:500] for k in keys} for x in raw.get("plugins", [])
                if ID_RE.fullmatch(str(x.get("id", ""))) and x.get("api") == API and re.fullmatch(r"[a-z0-9-]+\.js", str(x.get("file", "")))
                and re.fullmatch(r"\d+\.\d+\.\d+", str(x.get("version", "")))]

    async def catalog(self, force: bool = False) -> list[dict[str, Any]]:
        """Plugins that came with the backend, newer ones from GitHub; without the internet just the former."""
        if not force and time.time() - self.catalog_cache[0] < 3600:
            return self.catalog_cache[1]
        try:
            items = {x["id"]: x for x in self.bundled}
            for x in self._catalog_items(await fetch_json(self.catalog_url)):
                if x["id"] not in items or version(x["version"]) > version(items[x["id"]]["version"]):
                    items[x["id"]] = x
            self.catalog_cache = (time.time(), sorted(items.values(), key=lambda x: x["name"].lower()))
        except Exception as e:
            log.info("Katalog pluginů na GitHubu není dostupný (%s), nabízím přibalené", type(e).__name__)
            self.catalog_cache = (time.time() - 3600 + 300, self.catalog_cache[1] or self.bundled)  # again in 5 minutes
        return self.catalog_cache[1]

    async def from_catalog(self, pid: str) -> str:
        item = next((x for x in await self.catalog(force=True) if x["id"] == pid), None)
        if not item:
            raise PluginError("Plugin v katalogu není")
        if item in self.bundled:
            src = await asyncio.to_thread((BUNDLED / item["file"]).read_text, encoding="utf-8")
        else:
            src = await fetch_text(self.catalog_url.rsplit("/", 1)[0] + "/" + item["file"], MAX_SOURCE)
        if hashlib.sha256(src.encode()).hexdigest() != item["sha256"]:
            raise PluginError("Stažený plugin neodpovídá katalogu, zkus to za pár minut znovu")
        return src

    # --- start of the backend ---------------------------------------------------------------------
    async def _bundled(self, pid: str) -> None:
        item = next(x for x in self.bundled if x["id"] == pid)
        await self.install(await asyncio.to_thread((BUNDLED / item["file"]).read_text, encoding="utf-8"), "catalog")

    async def prepare(self, z2m_topic: str) -> None:
        """Installations from before plugins get the plugins for what they use, without any action; a plugin from the
        catalogue follows the backend to a newer version unless it wants more than was approved."""
        for x in self.bundled:
            p = self.installed.get(x["id"])
            if p and p.get("source") == "catalog" and version(x["version"]) > version(str(p.get("version"))):
                new = parse_manifest(await asyncio.to_thread((BUNDLED / x["file"]).read_text, encoding="utf-8"))
                # a new kind of device alone is no new access: it comes with this backend and reaches the same addresses
                if {r for r in rights(new) if not r.startswith("kind:")} <= rights(self.manifests.get(x["id"])):
                    await self._bundled(x["id"])
            elif p and p.get("source") == "catalog" and x["id"] in self.broken:  # e.g. only config.json restored from a backup
                await self._bundled(x["id"])
        if not self.store.data.get("slwf_moved"):  # once: later the administrator may remove the plugin
            traces = any(self.store.data.get(k) for k in ("module_ips", "module_web", "mqtt_accounts"))
            if "slwf01pro" not in self.installed and (traces or any(r.get("ac") for r in self.store.rooms)):
                await self._bundled("slwf01pro")
            self.store.data["slwf_moved"] = True
            self.store.save()
        old = [s for s in self.sink.reg.sensors.values() if s.plugin is None]
        if old:
            if "zigbee2mqtt" not in self.installed:
                await self._bundled("zigbee2mqtt")
                self.set_settings("zigbee2mqtt", {"topic": z2m_topic})
            for s in old:
                s.plugin = "zigbee2mqtt"
            self.sink.reg.save_sensors()
        tapo = self.store.data.get("tapo") or {}
        rooms = [r for r in self.store.rooms if (r.get("heater") or {}).get("host")]
        if rooms or tapo.get("username"):
            if "tapo" not in self.installed:
                await self._bundled("tapo")
            if not self.installed["tapo"].get("settings") and tapo.get("username") and tapo.get("password"):
                self.set_settings("tapo", {"username": tapo["username"], "password": tapo["password"]})
            for r in rooms:
                host = r["heater"]["host"].lower()
                d = next((d for d in self.devices if d["plugin"] == "tapo" and d["config"].get("host") == host), None)
                d = d or self.save_device("tapo", "plug", f"Zásuvka {r['name']}"[:40], {"host": host})
                r["heater"] = {"device": d["id"], "enabled": r["heater"].get("enabled", True)}
                log.info("%s: zásuvka %s převedena na plugin Tapo", r["name"], host)
        if self.store.data.pop("tapo", None) is not None:
            self.store.save()

    async def loop(self) -> None:
        """Plugins that listen to MQTT run all the time; one that ended is started again after a while."""
        while True:
            for pid in list(self.installed):
                m, w = self.manifests.get(pid), self.workers.get(pid)
                if not m or not m["mqtt_topics"] or w and (w.running or time.time() - w.started < RESTART_AFTER):
                    continue
                try:
                    self.route(pid)
                    await asyncio.wait_for(self.worker(pid).start(), 60)
                except Exception as e:
                    log.warning("Plugin %s se nespustil: %s", pid, str(e) or type(e).__name__)
            await asyncio.sleep(5)

    async def is_official(self, source: str) -> bool:
        sha = hashlib.sha256(source.encode()).hexdigest()
        try:
            return any(x["sha256"] == sha for x in await self.catalog())
        except Exception:
            return False

    # --- MQTT ---------------------------------------------------------------------------------------
    def topics(self, pid: str, which: str = "mqtt_topics") -> list[str]:
        settings = self.installed[pid].get("settings", {})
        return [re.sub(r"\{(.*?)\}", lambda x: settings[x[1]], t) for t in self.manifests[pid][which]
                if all(settings.get(k) for k in re.findall(r"\{(.*?)\}", t))]

    def route(self, pid: str) -> None:
        if self.mqtt:
            t = self.topics(pid)
            if t:
                self.mqtt.routes[pid] = t
            else:
                self.mqtt.routes.pop(pid, None)

    async def on_started(self, pid: str) -> None:
        if self.mqtt and pid in self.installed and pid in self.manifests:
            try:
                await self.mqtt.subscribe(self.topics(pid))
            except aiomqtt.MqttError as e:
                log.warning("Plugin %s: %s", pid, e)

    def on_message(self, pid: str, topic: str, text: str, retained: bool = False) -> None:
        w = self.workers.get(pid)
        if w and not any(aiomqtt.Topic(topic).matches(f) for f in self.topics(pid, "mqtt_skip")):
            w.event("mqtt.message", {"settings": self.installed[pid].get("settings", {})}, topic, text, {"retained": retained})

    async def publish(self, pid: str, arg: dict[str, Any]) -> None:
        topic, payload = str(arg.get("topic", "")), str(arg.get("payload", ""))
        try:
            t, own = aiomqtt.Topic(topic), topic.split("/")[0] == "housecontrol"
            ok = not own and not set("+#") & set(topic) and any(t.matches(f) for f in self.topics(pid, "mqtt_publish"))
        except (ValueError, KeyError):
            ok = False
        if not ok or not self.mqtt:
            raise PluginError(f"do tématu {topic[:80]} plugin posílat nesmí")
        await self.mqtt.publish(topic, payload, retain=arg.get("retain") is True)

    # --- settings and devices --------------------------------------------------------------------
    def manifest(self, pid: str) -> dict[str, Any]:
        if pid not in self.manifests:
            raise PluginError(f"Plugin {pid} není nainstalovaný" if pid not in self.installed else f"Plugin {pid}: {self.broken.get(pid)}")
        return self.manifests[pid]

    def set_settings(self, pid: str, body: dict[str, Any]) -> None:
        m, p = self.manifest(pid), self.installed[pid]
        p["settings"] = clean_fields(m["settings"], body, p.get("settings"))
        self.store.save()
        w = self.workers.pop(pid, None)  # it may keep a session signed in with the old password
        if w:
            w.kill()
        self.route(pid)

    def _config(self, pid: str, body: dict[str, Any], did: str | None) -> dict[str, Any]:
        d = self.device(did) if did else None
        return clean_fields(self.manifest(pid)["device"], body, d["config"] if d else None)

    @staticmethod
    def _full(d: dict[str, Any]) -> dict[str, Any]:
        """ctx.device: the fields of the form and what the plugin got for the device when signing in."""
        return {**d["config"], **d.get("secret", {})}

    async def test(self, pid: str, body: dict[str, Any], did: str | None = None, kind: str | None = None) -> dict[str, Any]:
        """State of a device that is not saved yet."""
        config, d = self._config(pid, body, did), self.device(did) if did else None
        if d and d["kind"] == "tv":
            before = self.trying.get(pid, set())
            self.trying[pid] = before | {config["host"]}
            try:
                return self.sink.tv_state(await self.call(pid, "tv.state", {**self._full(d), **config}))
            finally:
                self.trying[pid] = self.trying[pid] - ({config["host"]} - before)
        if d and d["kind"] == "vacuum":
            return await self._try_vacuum(d, config["host"])
        kind = d["kind"] if d else kind if kind in self.manifest(pid)["kinds"] else "plug"
        hosts = {config[f["key"]] for f in self.manifest(pid)["device"] if f["type"] == "host" and f["key"] in config}
        self.trying[pid] = self.trying.get(pid, set()) | hosts
        try:
            if kind != "plug":
                got = await self.call(pid, f"{kind.split('.')[-1]}.state", config)
                known = things.clean(kind, got)
                if not (known.get("values") if kind in custom.kinds else known):
                    raise PluginError("plugin nevrátil žádnou známou hodnotu")
                return {"values": known.get("values", known),
                        "model": str(got.get("model") or "")[:60], "name": str(got.get("name") or "")[:60]}
            return self._plug_state(await self.call(pid, "plug.state", config))
        finally:
            self.trying[pid] -= hosts

    def save_device(self, pid: str, kind: str, name: str, body: dict[str, Any], did: str | None = None,
                    info: dict[str, Any] | None = None) -> dict[str, Any]:
        if kind not in self.manifest(pid)["kinds"]:
            raise PluginError("Tenhle druh zařízení plugin neumí")
        name = name.strip()
        if not 1 <= len(name) <= 40:
            raise PluginError("Název musí mít 1–40 znaků")
        config = self._config(pid, body, did)
        d = self.device(did) if did else None
        if d and d.get("auto") or not self.manifests[pid]["device"]:
            raise PluginError("Tohle zařízení spravuje plugin sám")
        if d is None:
            d = {"id": "dev_" + new_id(), "plugin": pid, "kind": kind}
            self.devices.append(d)
        d.update(name=name, config=config)
        if info:
            d["info"] = {k: info.get(k) for k in ("model", "auto_off")}
        if kind in custom.kinds or kind in things.DEVICE_KINDS:
            d["info"] = {"model": str((info or d.get("info") or {}).get("model") or "")[:60], "can": list(things.actions(kind))}
        self.store.save()
        if d["kind"] != "car":
            self.asked.pop(d["id"], None)  # a vacuum cleaner is asked at the new address at once
        return d

    def delete_device(self, did: str) -> None:
        d = self.device(did)
        if not d:
            raise KeyError(did)
        if d.get("auto"):
            raise PluginError("Tohle zařízení spravuje plugin sám")
        self.store.data["devices"] = [d for d in self.devices if d["id"] != did]
        self.store.save()

    async def backups(self) -> tuple[dict[str, bytes], list[str]]:
        """Data of the servers behind plugins for a backup, and what is missing in it."""
        out, missing = {}, []
        for pid, m in self.manifests.items():
            if m["backup"]:
                try:
                    out[pid] = plugin_zip(await self.call(pid, "backup.create", None))
                except (PluginError, BackupError) as e:
                    log.warning("Záloha pluginu %s: %s", pid, e)
                    missing.append(f"{m['name']}: {e}")
        return out, missing

    # --- calling a plugin --------------------------------------------------------------------------
    def worker(self, pid: str) -> Worker:
        w = self.workers.get(pid)
        if w is None:
            w = self.workers[pid] = Worker(pid, self._source(pid, self.installed[pid]), self)
        return w

    async def call(self, pid: str, fn: str, device: dict[str, Any] | None, *args: Any) -> Any:
        self.manifest(pid)
        return await self.worker(pid).call(fn, {"settings": self.installed[pid].get("settings", {}), "device": device}, *args)

    @staticmethod
    def _plug_state(r: Any) -> dict[str, Any]:
        """Only the agreed answer goes on; anything else is the plugin's mistake."""
        if not isinstance(r, dict) or not isinstance(r.get("on"), bool):
            raise PluginError("plugin nevrátil stav zásuvky")
        left = r.get("remain")
        valid = isinstance(left, (int, float)) and not isinstance(left, bool) and 0 < left < 86400 * 2
        return {"on": r["on"], "auto_off": r.get("auto_off") is True,
                "remain": int(left) if valid else None,
                "model": str(r.get("model") or "")[:60], "name": str(r.get("name") or "")[:60]}

    async def _ac_call(self, ac_id: str, fn: str, arg: Any) -> None:
        ac = self.sink.reg.acs.get(ac_id)
        if not ac or not ac.plugin:
            raise RuntimeError("Klimatizace se ještě neozvala")
        try:
            await self.call(ac.plugin, fn, None, ac_id, arg)
        except PluginError as e:
            raise RuntimeError(str(e)) from None

    async def send(self, ac_id: str, cmd: dict[str, Any]) -> None:
        """Command for an air conditioner; RuntimeError when it cannot be sent."""
        if self.on_command:
            self.on_command(ac_id, cmd)
        await self._ac_call(ac_id, "ac.set", cmd)

    async def followme(self, ac_id: str, temperature: float) -> None:
        await self._ac_call(ac_id, "ac.followme", temperature)

    async def set(self, did: str, on: bool, auto_off: int | None) -> dict[str, Any]:
        d = self.device(did)
        if not d:
            raise PluginError("zařízení už neexistuje")
        r = self._plug_state(await self.call(d["plugin"], "plug.set", self._full(d), on, {"auto_off": auto_off}))
        if r["on"] != on:
            raise PluginError("zásuvka příkaz nepřijala")
        return r

    async def set_light(self, d: dict[str, Any], cmd: dict[str, Any]) -> None:
        """cmd: on, brightness (1–100 %), temp (K) – only what is to change; the new state comes from the plugin."""
        if d["kind"] == "plug":  # a switch that controls a light can only be on or off
            if "on" in cmd:
                await self.set(d["id"], cmd["on"], None)
                self.sink.lights.setdefault(d["id"], {}).update(on=cmd["on"], online=True)
            return
        await self.call(d["plugin"], "light.set", self._full(d), cmd)

    async def set_door(self, d: dict[str, Any], action: str) -> None:
        """action: open | close | stop of a gate, lock | unlock of a lock; the new state comes from the plugin."""
        await self.call(d["plugin"], f"{d['kind']}.set", self._full(d), action)

    async def ask_plug(self, d: dict[str, Any]) -> None:
        """Somebody could have switched it by hand."""
        st = self.sink.lights.setdefault(d["id"], {})
        try:
            r = self._plug_state(await self.call(d["plugin"], "plug.state", self._full(d)))
            st.update(on=r["on"], online=True)
        except PluginError:
            st["online"] = False

    async def set_thing(self, d: dict[str, Any], action: str, value: Any) -> None:
        """What can be told to which kind: things.ACTIONS; the new state comes from the plugin."""
        got = await self.call(d["plugin"], f"{d['kind'].split('.')[-1]}.set", self._full(d), action, value)
        if not d.get("auto"):
            if isinstance(got, dict):  # the state after the command
                self.sink.thing_state(d["id"], {"online": True, **things.clean(d["kind"], got)})
            self.asked[d["id"]] = time.time() - self._gap(d) + 2

    @staticmethod
    def _gap(d: dict[str, Any]) -> float:
        """s between two questions to a device that does not report by itself"""
        return custom.kinds[d["kind"]]["poll"] if d["kind"] in custom.kinds else POLL_IDLE

    async def _ask_thing(self, d: dict[str, Any]) -> None:
        self.asked[d["id"]] = time.time()
        was = self.sink.things.get(d["id"], {}).get("online")
        try:
            got = await self.call(d["plugin"], f"{d['kind'].split('.')[-1]}.state", self._full(d))
            self.sink.thing_state(d["id"], {"online": True, "error": None, **things.clean(d["kind"], got)})
        except PluginError as e:
            self.sink.thing_state(d["id"], {"online": False})
            if was is not False:
                log.warning("%s neodpovídá: %s", d["name"], e)
        except Exception:
            log.exception("%s", d["name"])

    async def listen(self, d: dict[str, Any]) -> None:
        """What a camera says by itself: motion and a ring. The question waits at the camera, so a ring comes at once."""
        fails = 0
        while self.device(d["id"]) is not None and d["plugin"] in self.manifests:
            try:
                got = await self.call(d["plugin"], "camera.events", self._full(d))
                fails = 0
                if got is None:  # it has nothing like that; maybe after its update
                    await asyncio.sleep(NO_EVENTS)
                elif got:
                    self.sink.things.get(d["id"], {}).pop("ring", None)  # every time it is a new ring
                    self.sink.thing_state(d["id"], {"online": True, **things.clean("camera", got)})
            except PluginError as e:
                fails += 1
                if fails == 3:
                    log.info("%s: události kamery: %s", d["name"], e)
                await asyncio.sleep(min(600, 5 * 2 ** min(fails, 7)))

    async def move_light(self, d: dict[str, Any], direction: int) -> None:
        """Brightness changes smoothly up (1) or down (-1) until it is stopped (0)."""
        await self.call(d["plugin"], "light.move", self._full(d), direction)

    # --- signing in to the vendor's account, vacuum cleaners -------------------------------------------
    async def login(self, pid: str, user: str, code: str) -> list[dict[str, Any]] | None:
        """Without a code the plugin lets the vendor send one; with it, it returns the devices of the account. The backend
        keeps only what belongs to the devices, not the sign-in."""
        if not self.manifest(pid)["login"]:
            raise PluginError("Tenhle plugin přihlášení nemá")
        if not code:
            await self.call(pid, "login.start", None, user)
            return None
        out = self._signed_in(pid, await self.call(pid, "login.finish", None, user, code), {})
        await self.find(pid, [d for d in out if not d["config"].get("host")])
        return [{"id": d["id"], "name": d["name"], "host": d["config"].get("host")} for d in out]

    async def signin(self, pid: str, body: dict[str, Any]) -> list[dict[str, Any]]:
        """Devices behind a server in the home network. The fields "device" are stored with each of them, "signin" (a password)
        only goes to the plugin."""
        m = self.manifest(pid)
        if not m["signin"]:
            raise PluginError("Tenhle plugin přihlášení nemá")
        config = clean_fields(m["device"], body)
        hosts = {config[f["key"]] for f in m["device"] if f["type"] == "host" and f["key"] in config}
        before = self.trying.get(pid, set())
        self.trying[pid] = before | hosts
        try:
            found = await self.call(pid, "server.signin", None, {**config, **clean_fields(m["signin"], body)})
        finally:
            self.trying[pid] = self.trying[pid] - (hosts - before)
        return [{"id": d["id"], "name": d["name"]} for d in self._signed_in(pid, found, config)]

    def _signed_in(self, pid: str, found: Any, config: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for x in (found or [])[:50]:
            uid, kind, secret = str(x.get("uid") or ""), x.get("kind"), x.get("secret") or {}
            if not uid or kind not in self.manifests[pid]["kinds"] or len(json.dumps(secret)) > 4096:
                raise PluginError("plugin vrátil neplatné zařízení")
            did = device_id(pid, f"{kind}:{uid}")
            d = self.device(did)
            if not d:
                d = {"id": did, "plugin": pid, "kind": kind, "name": str(x.get("name") or uid)[:40], "config": {}}
                self.devices.append(d)
            d.update(secret=secret, info={"model": str(x.get("model") or "")[:60]})
            d["config"].update(config)
            self.asked.pop(did, None)
            out.append(d)
        self.store.save()
        return out

    async def find(self, pid: str, devices: list[dict[str, Any]]) -> None:
        """Looks for devices without an address in the home network: a port of the plugin is open and the device answers."""
        net, ports = self.home_network(), self.manifests[pid]["device_ports"]
        if not net or not ports or not devices:
            return
        slots = asyncio.Semaphore(64)

        async def probe(ip: str) -> str | None:
            async with slots:
                try:
                    async with asyncio.timeout(2):
                        _, w = await asyncio.open_connection(ip, ports[0])
                    w.close()
                    return ip
                except (OSError, TimeoutError):
                    return None
        found = [ip for ip in await asyncio.gather(*(probe(str(ip)) for ip in net.hosts())) if ip]
        for ip in found:
            for d in devices:
                if d["config"].get("host"):
                    continue
                try:
                    await self._try_vacuum(d, ip)
                except PluginError as e:
                    log.info("%s není na adrese %s: %s", d["name"], ip, e)
                    continue
                d["config"]["host"] = ip
                self.store.save()
                log.info("%s nalezen na adrese %s", d["name"], ip)
                break

    def home_network(self) -> ipaddress.IPv4Network | None:
        """Known from the address people at home open the backend at (lanaddr.py)."""
        try:
            return ipaddress.IPv4Network(f"{urlsplit(self.store.data['lan']['url']).hostname}/{FIND_NETWORK}", strict=False)
        except (KeyError, TypeError, ValueError):
            return None

    async def _try_vacuum(self, d: dict[str, Any], host: str) -> dict[str, Any]:
        pid = d["plugin"]
        before = self.trying.get(pid, set())
        self.trying[pid] = before | {host}
        try:
            return self.sink.vacuum_state(await self.call(pid, "vacuum.state", {**self._full(d), "host": host}))
        finally:
            self.trying[pid] = self.trying[pid] - ({host} - before)

    async def poll(self) -> None:
        """Vacuum cleaners, televisions and cars do not report by themselves; a vacuum cleaner is asked more often while it is moving."""
        running: dict[str, asyncio.Task] = {}
        ears: dict[str, tuple[asyncio.Task, str]] = {}  # cameras that are listened to; again when the settings change
        try:
            await self._poll(running, ears)
        finally:
            for t, _ in ears.values():
                t.cancel()

    def _listen(self, ears: dict[str, tuple[asyncio.Task, str]]) -> None:
        used = {t.get("device") for t in self.store.data.get("things", [])}
        want = {d["id"]: d for d in self.devices if d["kind"] == "camera" and d["id"] in used and not d.get("auto")
                and self.manifests.get(d["plugin"], {}).get("events")}
        for did, (t, was) in list(ears.items()):
            if did not in want or was != json.dumps(want[did]["config"], sort_keys=True) or t.done():
                t.cancel()
                del ears[did]
        for did, d in want.items():
            if did not in ears:
                ears[did] = asyncio.create_task(self.listen(d)), json.dumps(d["config"], sort_keys=True)

    async def _poll(self, running: dict[str, asyncio.Task], ears: dict[str, tuple[asyncio.Task, str]]) -> None:
        while True:
            self._listen(ears)
            for d in self.devices:
                kind = d["kind"]
                if (kind in custom.kinds or kind in things.DEVICE_KINDS) and not d.get("auto"):
                    due = time.time() - self.asked.get(d["id"], 0) >= self._gap(d)
                    if due and d["plugin"] in self.manifests and d["id"] not in running:
                        t = running[d["id"]] = asyncio.create_task(self._ask_thing(d))
                        t.add_done_callback(lambda _, i=d["id"]: running.pop(i, None))
                    continue
                if kind != "car" and (kind not in ("tv", "vacuum") or not d["config"].get("host")):
                    continue
                if d["plugin"] not in self.manifests or d["id"] in running:
                    continue
                moving = self.sink.vacuums.get(d["id"], {}).get("state") in ("cleaning", "returning")
                gap = {"tv": POLL_TV, "car": POLL_CAR}.get(kind, POLL_BUSY if moving else POLL_IDLE)
                if time.time() - self.asked.get(d["id"], 0) >= gap:
                    t = running[d["id"]] = asyncio.create_task(
                        {"tv": self._ask_tv, "car": self._ask_car}.get(kind, self._ask_vacuum)(d))
                    t.add_done_callback(lambda _, i=d["id"]: running.pop(i, None))
            await asyncio.sleep(1)

    async def _ask_vacuum(self, d: dict[str, Any]) -> None:
        self.asked[d["id"]] = time.time()
        try:
            self.sink.vacuum(d["id"], await self.call(d["plugin"], "vacuum.state", self._full(d)))
        except PluginError as e:
            if self.sink.vacuum_lost(d["id"]):
                log.warning("%s neodpovídá: %s", d["name"], e)
        except Exception:
            log.exception("%s", d["name"])

    # --- televisions -------------------------------------------------------------------------------
    async def _ask_tv(self, d: dict[str, Any]) -> None:
        self.asked[d["id"]] = time.time()
        try:
            self.sink.tv(d["id"], await self.call(d["plugin"], "tv.state", self._full(d)))
        except PluginError as e:
            if self.sink.tv_lost(d["id"], str(e)):
                log.warning("%s: %s", d["name"], e)
        except Exception:
            log.exception("%s", d["name"])

    async def _ask_car(self, d: dict[str, Any]) -> None:
        self.asked[d["id"]] = time.time()
        try:
            self.sink.car(d["id"], await self.call(d["plugin"], "car.state", self._full(d)))
        except PluginError as e:
            if self.sink.car_lost(d["id"], str(e)):
                log.warning("%s: %s", d["name"], e)
        except Exception:
            log.exception("%s", d["name"])

    async def car_vent(self, d: dict[str, Any], on: bool) -> None:
        """Ventilation of a parked car. It takes a while until its maker knows about it, so the car is not asked at once."""
        await self.call(d["plugin"], "car.vent", self._full(d), on)
        self.sink.cars.setdefault(d["id"], {})["vent"] = on
        self.asked[d["id"]] = time.time() - POLL_CAR + 90

    async def tv_key(self, d: dict[str, Any], key: str, how: str) -> None:
        """how: press, or down and up for a button that is held"""
        await self.call(d["plugin"], "tv.key", self._full(d), key, how)
        if key == "power":
            self.asked[d["id"]] = time.time() - POLL_TV + 3  # it takes a while

    async def tv_text(self, d: dict[str, Any], text: str) -> None:
        """The whole content of the text field selected on the television."""
        await self.call(d["plugin"], "tv.text", self._full(d), text)

    async def tv_inputs(self, d: dict[str, Any]) -> list[dict[str, str]]:
        r = await self.call(d["plugin"], "tv.inputs", self._full(d))
        return [{"value": str(x["value"])[:300], "name": str(x.get("name") or x["value"])[:60]}
                for x in (r if isinstance(r, list) else [])[:30] if isinstance(x, dict) and x.get("value")]

    async def tv_input(self, d: dict[str, Any], value: str) -> None:
        await self.call(d["plugin"], "tv.input", self._full(d), value)

    async def set_vacuum(self, d: dict[str, Any], cmd: dict[str, Any]) -> None:
        """cmd: action: start | pause | dock, suction and mop: values the plugin offers; levels are set before the start."""
        if not d["config"].get("host"):
            raise PluginError("Chybí adresa vysavače: Administrace → Ostatní zařízení → Upravit")
        self.sink.vacuum(d["id"], await self.call(d["plugin"], "vacuum.set", self._full(d), cmd))
        self.asked[d["id"]] = time.time() - POLL_IDLE + 3  # it takes a few seconds until it moves

    async def close(self) -> None:
        await asyncio.gather(*(w.close() for w in self.workers.values()))
        self.workers.clear()

    # --- connections of plugins ----------------------------------------------------------------------
    def allowed_hosts(self, pid: str) -> set[str]:
        fields = [f["key"] for f in self.manifests[pid]["device"] if f["type"] == "host"]
        saved = {d["config"][k] for d in self.devices if d["plugin"] == pid for k in fields if k in d["config"]}
        return saved | self.trying.get(pid, set())

    async def connect(self, pid: str, arg: dict[str, Any], limit: float) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """TCP connection to a device in the home network, by the same rules as HTTP; never to the internet."""
        host, port = str(arg.get("host", "")).lower(), arg.get("port")
        if pid not in self.manifests or host not in self.allowed_hosts(pid):
            raise PluginError(f"adresu {host[:80]} nemá plugin povolenou")
        if port not in self.manifests[pid]["device_ports"]:
            raise PluginError(f"port {port} nemá plugin povolený")
        try:
            async with asyncio.timeout(limit):
                return await asyncio.open_connection(await self._resolve(host, port, True), port)
        except (OSError, TimeoutError):
            raise PluginError(f"zařízení na adrese {host} neodpovídá") from None

    async def request(self, pid: str, arg: dict[str, Any]) -> dict[str, Any]:
        m = self.manifests.get(pid)
        if not m:
            raise PluginError("plugin není nainstalovaný")
        method = str(arg.get("method", "GET")).upper()
        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
            raise PluginError(f"metoda {method[:20]} není povolená")
        try:
            u = urlsplit(str(arg.get("url", "")))
            host, port = (u.hostname or "").lower(), u.port or {"http": 80, "https": 443}[u.scheme]
        except (ValueError, KeyError):
            raise PluginError("neplatná adresa") from None
        local = host in self.allowed_hosts(pid)
        if local:
            if port not in m["device_ports"]:
                raise PluginError(f"port {port} nemá plugin povolený")
        elif not (host in m["internet_hosts"] and u.scheme == "https" and port == 443):
            raise PluginError(f"adresu {host[:80]} nemá plugin povolenou")
        async with asyncio.timeout(max(1.0, min(float(arg.get("timeout", 10000)) / 1000, 20))):
            ip = await self._resolve(host, port, local)
            headers = [(str(k), str(v)) for k, v in dict(arg.get("headers") or {}).items() if str(k).lower() not in DROP_HEADERS]
            target = f"[{ip}]" if ":" in ip else ip
            content = bytes.fromhex(str(arg.get("body") or ""))
            req = httpx.Request(method, f"{u.scheme}://{target}:{port}{u.path or '/'}{'?' + u.query if u.query else ''}",
                                headers=[("Host", u.netloc.rpartition("@")[2]), *headers], content=content,
                                extensions={"sni_hostname": host, "timeout": {"connect": 10, "read": 20, "write": 10, "pool": 10}})
            # a device in the home network has its own certificate; an internet host must have a valid one. No client: it would
            # keep cookies and follow redirects to addresses nobody approved
            resp = await (self.http if local else self.https).handle_async_request(req)
            try:
                body = b""
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BODY:
                        raise PluginError("odpověď je příliš velká")
            finally:
                await resp.aclose()
        got = {k.lower(): ", ".join(resp.headers.get_list(k)) for k in resp.headers}
        return {"status": resp.status_code, "headers": got, "body": body.hex()}

    @staticmethod
    async def _resolve(host: str, port: int, local: bool) -> str:
        """The checked address is the one used for the connection (a name cannot point elsewhere a moment later)."""
        try:
            found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise PluginError(f"adresa {host} nejde najít") from None
        for *_, addr in found:
            ip = ipaddress.ip_address(str(addr[0]).split("%")[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or (not local and not ip.is_global):
                continue
            return str(ip)
        raise PluginError(f"na adresu {host} se plugin připojit nesmí")
