"""Self-update of the backend container.

The newest version comes from backend/manifest.json on GitHub (written by CI after the image is pushed).
Updating needs the Docker socket mounted into the container (/var/run/docker.sock). The backend pulls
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

    # --- versions ------------------------------------------------------------------
    async def get_manifest(self, force: bool = False) -> dict[str, Any] | None:
        if self.manifest and not force and time.time() - self.fetched < 3600:
            return self.manifest
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=15) as c:
                r = await c.get(self.cfg.backend_manifest_url, headers={"Cache-Control": "no-cache"})
                r.raise_for_status()
                m = r.json()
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

    async def docker_status(self) -> dict[str, Any]:
        if not Path(self.sock).exists():
            return {"ok": False, "error": f"Docker socket {self.sock} není do kontejneru připojený"}
        try:
            async with docker_client(self.sock, 5) as c:
                me = await self._me(c)
            return {"ok": True, "container": me["Name"].lstrip("/"), "image": me["Config"]["Image"]}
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
        }

    async def cache_image(self, c: httpx.AsyncClient, me: dict[str, Any]) -> None:
        r = await c.get(f"/images/{me['Image']}/json")
        if r.status_code == 200:
            try:
                self.image_path.write_text(json.dumps({"Id": r.json()["Id"], "Config": r.json().get("Config")}), encoding="utf-8")
            except OSError as e:
                log.warning("update-image.json: %s", e)

    async def loop(self, interval: int) -> None:
        if Path(self.sock).exists():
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
        if not Path(self.sock).exists():
            raise RuntimeError(f"Docker socket {self.sock} není do kontejneru připojený – aktualizuj příkazem: {COMMAND}")
        self.state, self.message = "pulling", "Stahuji novou image…"
        self._task = asyncio.create_task(self._run())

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
