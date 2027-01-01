"""Photos for the screensaver: uploaded by an administrator, or from a folder on the NAS (see nas.py).

A picture is never opened or decoded here, only its first bytes are looked at; the browser draws it. It is sent as a picture of that
type whatever its name says, so a file with something else inside is at most a broken picture."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import secrets
import time
from pathlib import Path
from typing import Any

from .nas import Nas, NasError, folder
from .store import Store

log = logging.getLogger("photos")
TYPES = {"jpg": "image/jpeg", "png": "image/png", "gif": "image/gif", "webp": "image/webp"}
OWN = re.compile(r"[0-9a-f]{24}\.(jpg|png|gif|webp)")
NAMES = re.compile(r".+\.(jpe?g|png|gif|webp)", re.I)
MAX_PHOTO, MAX_OWN, MAX_TOTAL, MAX_NAS = 20 << 20, 300, 150 << 20, 5000
MAX_READ = 40 << 20
AGAIN = 1800  # s, the folder on the NAS is looked through at most this often


class PhotoError(ValueError):
    pass


def kind(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


class Photos:
    def __init__(self, store: Store, here: Path, nas: Nas) -> None:
        self.store, self.here, self.nas = store, here, nas
        self.found: dict[str, str] = {}  # id -> path in the folder on the NAS
        self.at, self.error = 0.0, ""
        self.scan: asyncio.Task | None = None
        self.slots = asyncio.Semaphore(3)

    @property
    def folder(self) -> str:
        return (self.store.data.get("photos") or {}).get("folder", "") if self.nas.ready else ""

    # --- own photos ---------------------------------------------------------------------------
    def own(self) -> list[str]:
        if not self.here.is_dir():
            return []
        return [f.name for f in sorted(self.here.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True) if OWN.fullmatch(f.name)]

    def add(self, data: bytes) -> str:
        k = kind(data[:16])
        if not k:
            raise PhotoError("Fotka musí být JPG, PNG, GIF nebo WebP")
        names = self.own()
        if len(names) >= MAX_OWN:
            raise PhotoError(f"Nahraných fotek může být nejvýš {MAX_OWN}")
        if sum((self.here / n).stat().st_size for n in names) + len(data) > MAX_TOTAL:
            raise PhotoError(f"Nahrané fotky můžou mít dohromady nejvýš {MAX_TOTAL >> 20} MB")
        self.here.mkdir(parents=True, exist_ok=True)
        name = f"{secrets.token_hex(12)}.{k}"
        (self.here / name).write_bytes(data)
        return name

    def remove(self, name: str) -> None:
        if not OWN.fullmatch(name) or not (self.here / name).is_file():
            raise KeyError(name)
        (self.here / name).unlink()

    # --- the folder on the NAS ----------------------------------------------------------------
    def choose(self, raw: Any) -> None:
        self.store.data["photos"] = {"folder": folder(raw) if str(raw or "").strip() else ""}
        self.store.save()
        self.forget()

    def forget(self) -> None:
        self.found, self.at, self.error = {}, 0.0, ""

    def look(self) -> None:
        """Goes through the folder in the background when it is time."""
        if self.folder and time.time() - self.at > (60 if self.error else AGAIN) and (not self.scan or self.scan.done()):
            self.scan = asyncio.get_running_loop().create_task(self._look())

    async def _look(self) -> None:
        where = self.folder
        try:
            names = await self.nas.run(self.nas.walk, where, lambda n: bool(NAMES.fullmatch(n)), MAX_NAS, patience=300)
            if where == self.folder:
                self.found = {"n" + hashlib.sha256(f"{where}/{n}".encode()).hexdigest()[:24]: n for n in names}
                self.error = "" if names else "Ve složce nejsou žádné fotky"
        except NasError as e:
            self.error = str(e)
            log.warning("Fotky z NASu: %s", e)
        self.at = time.time()

    # --- for the screensaver --------------------------------------------------------------------
    def list(self) -> dict[str, Any]:
        self.look()
        return {"items": [*self.own(), *(self.found if self.folder else ())], "scanning": bool(self.scan and not self.scan.done())}

    async def get(self, pid: str) -> tuple[bytes, str]:
        """(content, its type)"""
        if OWN.fullmatch(pid):
            f = self.here / pid
            if not f.is_file():
                raise KeyError(pid)
            data = await asyncio.to_thread(f.read_bytes)
        elif pid in self.found and self.folder:
            async with self.slots:
                data = await self.nas.run(self.nas.read, self.folder, self.found[pid], MAX_READ, patience=40)
        else:
            raise KeyError(pid)
        k = kind(data[:16])
        if not k:
            raise KeyError(pid)
        return data, TYPES[k]

    def setup(self) -> dict[str, Any]:
        self.look()
        return {"folder": (self.store.data.get("photos") or {}).get("folder", ""), "own": self.own(),
                "found": len(self.found) if self.folder else 0, "error": self.error if self.folder else "",
                "scanning": bool(self.scan and not self.scan.done()), "nas": self.nas.public()}
