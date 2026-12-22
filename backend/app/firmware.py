"""SLWF-01pro firmware: latest version from the GitHub manifest, cached download for the browser."""
import asyncio
import hashlib
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx

from .config import Config
from .ghfetch import fetch_json

log = logging.getLogger("firmware")
NAME_RE = re.compile(r"^slwf01pro-(\d+\.\d+\.\d+)\.bin$")


def fw_tuple(v: Any) -> tuple[int, ...]:
    """'0.1.10' -> (0, 1, 10); anything else (dev builds, None) -> (0, 0, 0)."""
    parts = str(v or "").split(".")
    return tuple(int(p) for p in parts) if len(parts) == 3 and all(p.isdigit() for p in parts) else (0, 0, 0)


class Firmware:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.dir = cfg.data_dir / "firmware"
        self.manifest: dict[str, Any] | None = None
        self.fetched = 0.0
        self.error: str | None = None

    async def get_manifest(self, force: bool = False) -> dict[str, Any] | None:
        if self.manifest and not force and time.time() - self.fetched < 3600:
            return self.manifest
        try:
            m = await fetch_json(self.cfg.firmware_manifest_url)
            if not isinstance(m, dict) or "version" not in m or "url" not in m:
                raise ValueError("neplatný manifest")
            self.manifest, self.fetched, self.error = m, time.time(), None
        except Exception as e:  # network down etc. – keep the last known manifest
            self.error = f"{type(e).__name__}: {e}"
            log.warning("Firmware manifest: %s", self.error)
        return self.manifest

    def filename(self, version: str) -> str:
        return f"slwf01pro-{version}.bin"

    async def file(self, name: str) -> Path | None:
        """Path to a cached firmware file; downloads the latest version on first request."""
        if not NAME_RE.match(name):
            return None
        path = self.dir / name
        if path.exists():
            return path
        m = await self.get_manifest()
        if not m or self.filename(m["version"]) != name:
            return None
        async with httpx.AsyncClient(follow_redirects=True, timeout=60) as c:
            r = await c.get(m["url"])
            r.raise_for_status()
            data = r.content
        if m.get("md5") and hashlib.md5(data).hexdigest() != m["md5"]:
            raise ValueError("MD5 staženého firmwaru nesouhlasí s manifestem")
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        return path


async def push_to_module(path: Path, url: str, auth: httpx.Auth | None) -> None:
    """Uploads a firmware file to a module's /update over the home network (plain HTTP).

    The module then needs no HTTPS of its own (too heavy for the ESP8266 next to everything else); from firmware
    0.1.10 on it accepts only a file signed with the project key, so the transport needs no protection."""
    data = await asyncio.to_thread(path.read_bytes)
    async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10), auth=auth, trust_env=False) as c:
        if auth is not None:  # get the Digest challenge first, so the ~600 kB file goes only once
            if (await c.get(url.rsplit("/", 1)[0] + "/api/status")).status_code == 401:
                raise PermissionError("Modul odmítl heslo webu")
        r = await c.post(url, files={"firmware": (path.name, data, "application/octet-stream")})
    if r.status_code == 401:
        raise PermissionError("Modul vyžaduje heslo webu")
    if r.status_code != 200 or "Success" not in r.text:
        raise RuntimeError(f"modul firmware odmítl: {r.text.strip()[:200] or 'HTTP ' + str(r.status_code)}")

