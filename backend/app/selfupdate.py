"""Self-update of the backend container.

The newest version comes from backend/manifest.json on GitHub (written by CI after the image is pushed).

Preferred: the host service (deploy/hc-host.sh, see hostlink.py) – the backend only writes a request file and
the host runs `docker compose pull backend && docker compose up -d --no-deps backend`; no Docker socket in the
container.

Legacy, still supported (e.g. hosts without systemd): the Docker socket mounted into the container. The backend pulls
the image tag it runs from, then starts a short-lived helper container from the new image
(`python -m app.updater`), which replaces this container with an identical one on the new image
(same name, ports, volumes, networks, environment and compose labels) and rolls back if it fails to start.
"""
import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .config import Config
from .ghfetch import fetch_json
from .hostlink import HostLink

log = logging.getLogger("selfupdate")
CID_RE = re.compile(r"/containers/([0-9a-f]{64})/")
VERSION_LABEL = "org.opencontainers.image.version"
COMMAND = "docker compose pull backend && docker compose up -d backend"


def vtuple(v: str | None) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in str(v).strip().split("."))
    except ValueError:
        return ()


def split_ref(ref: str) -> tuple[str, str | None]:
    """'ghcr.io/a/b:latest' -> ('ghcr.io/a/b', 'latest'); digests are pulled as they are."""
    if "@" in ref:
        return ref, None
    name, sep, tag = ref.rpartition(":")
    if not sep or "/" in tag:
        return ref, "latest"
    return name, tag


def own_container_id() -> str | None:
    """Container ID of this process (from the bind-mounted /etc/hostname path), else $HOSTNAME."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as f:
            for line in f:
                m = CID_RE.search(line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return os.environ.get("HOSTNAME")


def docker_client(sock: str, timeout: float = 30) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=sock), base_url="http://docker", timeout=timeout)


def ref_path(ref: str) -> str:
    return quote(ref, safe="/:@")


class SelfUpdate:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.sock = cfg.docker_socket
        self.manifest: dict[str, Any] | None = None
        self.fetched = 0.0
        self.error: str | None = None
        self.state = "idle"  # idle | pulling | restarting | error
        self.message: str | None = None
        self.result_path = cfg.data_dir / "update.json"
        # config of the image this container runs from; the helper needs it after the image was replaced by a pull
        self.image_path = cfg.data_dir / "update-image.json"
        self._task: asyncio.Task | None = None
        self.host = HostLink(cfg.data_dir, cfg.host_status_dir)
        self.pending_path = cfg.data_dir / "update-pending.json"  # {"from", "to", "ts"} of an update via the host

    # --- versions ------------------------------------------------------------------
    async def get_manifest(self, force: bool = False) -> dict[str, Any] | None:
        if self.manifest and not force and time.time() - self.fetched < 3600:
            return self.manifest
        try:
            m = await fetch_json(self.cfg.backend_manifest_url)
            if not isinstance(m, dict) or "version" not in m:
                raise ValueError("neplatný manifest")
            self.manifest, self.fetched, self.error = m, time.time(), None
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log.warning("Backend manifest: %s", self.error)
        return self.manifest

    def last_result(self) -> dict[str, Any] | None:
        try:
            return json.loads(self.result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _save_result(self, result: dict[str, Any]) -> None:
        try:
            self.result_path.parent.mkdir(parents=True, exist_ok=True)
            self.result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            log.warning("update.json: %s", e)

    # --- docker ----------------------------------------------------------------------
    async def _me(self, c: httpx.AsyncClient) -> dict[str, Any]:
        cid = own_container_id()
        if not cid:
            raise RuntimeError("Nepodařilo se zjistit ID vlastního kontejneru")
        r = await c.get(f"/containers/{cid}/json")
        if r.status_code == 404:
            raise RuntimeError("Backend neběží v Dockeru (vlastní kontejner nenalezen)")
        r.raise_for_status()
        return r.json()

    def method(self) -> str | None:
        if self.host.alive():
            return "host"
        return "docker" if Path(self.sock).exists() else None

    def has_socket(self) -> bool:
        """The Docker socket is mounted (a stat of a local path, cheap enough for the event loop)."""
        return Path(self.sock).exists()

    async def docker_status(self) -> dict[str, Any]:
        if self.host.alive():
            return {"ok": True, "method": "host"}
        if not self.has_socket():
            hs = self.host.status()
            why = ("služba na hostiteli se přes hodinu neozvala (systemctl status housecontrol-host.timer)" if hs["installed"]
                   else "služba na hostiteli není nainstalovaná (deploy/hc-host.sh install)")
            return {"ok": False, "error": why}
        try:
            async with docker_client(self.sock, 5) as c:
                me = await self._me(c)
            return {"ok": True, "method": "docker", "container": me["Name"].lstrip("/"), "image": me["Config"]["Image"]}
        except Exception as e:
            return {"ok": False, "error": f"Docker API: {e}"}

    async def info(self, refresh: bool = False) -> dict[str, Any]:
        m = await self.get_manifest(force=refresh)
        latest = m.get("version") if m else None
        docker = await self.docker_status()
        return {
            "current": self.cfg.version,
            "latest": latest,
            "available": bool(latest and vtuple(latest) > vtuple(self.cfg.version)),
            "error": self.error,
            "docker": docker,
            "state": self.state,
            "message": self.message,
            "last": self.last_result(),
            "command": COMMAND,
            "host": self.host.status(),
        }

    async def cache_image(self, c: httpx.AsyncClient, me: dict[str, Any]) -> None:
        r = await c.get(f"/images/{me['Image']}/json")
        if r.status_code == 200:
            try:
                self.image_path.write_text(json.dumps({"Id": r.json()["Id"], "Config": r.json().get("Config")}), encoding="utf-8")
            except OSError as e:
                log.warning("update-image.json: %s", e)

    def finish_pending(self) -> None:
        """After a restart: an update requested from the host succeeded when this process runs another version."""
        r = self.host.update_result()
        last = self.last_result() or {}
        if r and r.get("rolled_back") and float(r.get("ts", 0)) > float(last.get("ts", 0)):
            # the new version did not come up and the host went back to this one
            self._save_result({"ok": False, "from": self.cfg.version, "ts": float(r["ts"]),
                               "error": f"Nová verze se nespustila, služba na hostiteli vrátila verzi {self.cfg.version} – viz update.log"})
            log.warning("Aktualizace vrácena zpět na %s", self.cfg.version)
            self.pending_path.unlink(missing_ok=True)
            return
        try:
            p = json.loads(self.pending_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if p.get("from") != self.cfg.version:
            self._save_result({"ok": True, "from": p.get("from"), "to": self.cfg.version, "ts": time.time()})
            log.info("Aktualizace přes službu na hostiteli: %s -> %s", p.get("from"), self.cfg.version)
        self.pending_path.unlink(missing_ok=True)

    async def loop(self, interval: int) -> None:
        self.finish_pending()
        if self.has_socket() and not self.host.alive():
            try:
                async with docker_client(self.sock, 10) as c:
                    await self.cache_image(c, await self._me(c))
            except Exception as e:
                log.info("Docker API nedostupné (%s) – aktualizace tlačítkem vypnutá", e)
        while True:
            await self.get_manifest(force=True)
            await asyncio.sleep(max(600, interval))

    # --- update ----------------------------------------------------------------------
    def start(self) -> None:
        if self.state in ("pulling", "restarting"):
            raise RuntimeError("Aktualizace už běží")
        method = self.method()
        if not method:
            why = "služba na hostiteli neběží" if self.host.status()["installed"] else "chybí služba na hostiteli"
            raise RuntimeError(f"Aktualizace tlačítkem není dostupná ({why}) – aktualizuj příkazem: {COMMAND}")
        if method == "host":
            self.state, self.message = "pulling", "Služba na hostiteli stahuje novou image…"
            self._task = asyncio.create_task(self._run_host())
            return
        self.state, self.message = "pulling", "Stahuji novou image…"
        self._task = asyncio.create_task(self._run())

    def _fail(self, msg: str) -> None:
        self.state, self.message = "error", msg
        log.error("Aktualizace selhala: %s", msg)
        self._save_result({"ok": False, "from": self.cfg.version, "error": msg, "ts": time.time()})
        self.pending_path.unlink(missing_ok=True)

    async def _run_host(self) -> None:
        """The host pulls the image and recreates this container; this process simply ends when it works."""
        try:
            t0 = time.time()
            latest = (self.manifest or {}).get("version")
            self.pending_path.write_text(json.dumps({"from": self.cfg.version, "to": latest, "ts": t0}), encoding="utf-8")
            self.host.request_update({"from": self.cfg.version, "to": latest, "ts": t0})
            for _ in range(60):  # the path unit reacts within a second
                await asyncio.sleep(1)
                if not self.host.update_pending():
                    break
            else:
                self.host.cancel_update()
                return self._fail("Služba na hostiteli nereaguje – zkontroluj na hostiteli: systemctl status housecontrol-host.path")
            for _ in range(900):
                await asyncio.sleep(1)
                r = self.host.update_result()
                if r and float(r.get("ts", 0)) >= t0 - 5:
                    if not r.get("ok"):
                        tail = self.host.update_log()
                        return self._fail(f"docker compose na hostiteli skončil chybou {r.get('rc')}" + (f": {tail}" if tail else ""))
                    await asyncio.sleep(20)  # compose replaces this container a moment after pulling
                    return self._fail(f"Image se nezměnila (běží {self.cfg.version}) – nová verze zřejmě ještě není v registru")
            self._fail("Služba na hostiteli nedokončila aktualizaci do 15 minut")
        except Exception as e:
            self._fail(str(e) or type(e).__name__)

    async def _pull(self, c: httpx.AsyncClient, ref: str) -> None:
        frm, tag = split_ref(ref)
        params = {"fromImage": frm, **({"tag": tag} if tag else {})}
        async with c.stream("POST", "/images/create", params=params) as r:
            if r.status_code != 200:
                raise RuntimeError(f"pull {ref}: HTTP {r.status_code} {(await r.aread()).decode(errors='replace')[:300]}")
            async for line in r.aiter_lines():
                if line.strip():
                    j = json.loads(line)
                    if j.get("error"):
                        raise RuntimeError(f"pull {ref}: {j['error']}")

    async def _run(self) -> None:
        try:
            async with docker_client(self.sock, 900) as c:
                me = await self._me(c)
                ref = me["Config"]["Image"]
                await self.cache_image(c, me)
                await self._pull(c, ref)
                ir = await c.get(f"/images/{ref_path(ref)}/json")
                ir.raise_for_status()
                img = ir.json()
                new_ver = ((img.get("Config") or {}).get("Labels") or {}).get(VERSION_LABEL)
                if img["Id"] == me["Image"]:
                    raise RuntimeError(f"Image {ref} se nezměnila (běží {self.cfg.version}) – nová verze zřejmě ještě není v registru")
                self.state, self.message = "restarting", f"Restartuji na verzi {new_ver or '?'}…"
                binds = [f"{self.sock}:{self.sock}"]
                for mnt in me.get("Mounts") or []:
                    if mnt.get("Destination") == str(self.cfg.data_dir):
                        src = mnt.get("Name") if mnt.get("Type") == "volume" else mnt.get("Source")
                        binds.append(f"{src}:/data")
                name = me["Name"].lstrip("/") + "-updater"
                await c.delete(f"/containers/{name}", params={"force": "true"})
                body = {
                    "Image": img["Id"],
                    "Cmd": ["python", "-m", "app.updater", me["Id"], ref],
                    "Env": [f"DOCKER_SOCKET={self.sock}", "DATA_DIR=/data", f"TZ={self.cfg.timezone}"],
                    "Labels": {"housecontrol.role": "updater"},
                    "Healthcheck": {"Test": ["NONE"]},
                    "HostConfig": {"Binds": binds, "AutoRemove": True},
                }
                cr = await c.post("/containers/create", params={"name": name}, json=body)
                if cr.status_code >= 300:
                    raise RuntimeError(f"helper create: {cr.text[:300]}")
                sr = await c.post(f"/containers/{cr.json()['Id']}/start")
                if sr.status_code >= 300:
                    raise RuntimeError(f"helper start: {sr.text[:300]}")
                log.info("Aktualizace: helper %s spuštěn, %s -> %s", name, self.cfg.version, new_ver)
        except Exception as e:
            self.state, self.message = "error", str(e)
            log.error("Aktualizace selhala: %s", e)
            self._save_result({"ok": False, "from": self.cfg.version, "error": str(e), "ts": time.time()})
