"""Files on a NAS or another computer in the home network, over SMB (Windows sharing): backups go there, photos come from there.

The administrator gives the address, the user and the password once; a folder is written as "share/folder/folder". Nothing has to be
mounted into the container. Everything here blocks, so it runs in a thread (see run())."""
from __future__ import annotations

import asyncio
import logging
import re
import stat
import threading
from collections.abc import Callable
from typing import Any, TypeVar

import smbclient
from smbprotocol import exceptions as smb
from spnego.exceptions import SpnegoError

from .store import Store

log = logging.getLogger("nas")
logging.getLogger("smbprotocol").setLevel(logging.WARNING)
T = TypeVar("T")
HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|[0-9a-fA-F:]{2,39}")
BAD = re.compile(r'[\x00-\x1f<>:"|?*]')
CONNECT, PATIENCE = 8, 90  # s
smbclient.ClientConfig(skip_dfs=True)


class NasError(ValueError):
    """Something the administrator should read."""


def folder(raw: Any) -> str:
    """ "share/folder" as the user wrote it, also with backslashes or as a whole address"""
    parts = [p.strip() for p in str(raw or "").replace("\\", "/").split("/") if p.strip()]
    if not parts or len(parts) > 20 or any(p in (".", "..") or len(p) > 200 or BAD.search(p) for p in parts):
        raise NasError("Složku napiš jako sdílená složka/podsložka")
    return "/".join(parts)


def explain(e: Exception) -> str:
    if isinstance(e, NasError):
        return str(e)
    code = getattr(e, "ntstatus", None)
    if isinstance(e, SpnegoError | smb.LogonFailure) or code in (0xC000006D, 0xC000006E, 0xC0000064, 0xC000006A, 0xC0000072):
        return "NAS odmítl jméno nebo heslo"
    if isinstance(e, smb.BadNetworkName) or code == 0xC00000CC:
        return "Taková sdílená složka na NASu není"
    if isinstance(e, smb.AccessDenied) or code == 0xC0000022 or isinstance(e, PermissionError):
        return "Uživatel nemá do složky přístup"
    if isinstance(e, FileNotFoundError) or code in (0xC0000034, 0xC000003A):
        return "Složka na NASu není"
    if code == 0xC000007F:
        return "Na NASu došlo místo"
    if isinstance(e, TimeoutError):
        return "NAS neodpovídá"
    if isinstance(e, ValueError) and "connect" in str(e).lower() or isinstance(e, OSError) and code is None:
        return "K NASu se nejde připojit, zkontroluj adresu"
    return f"Chyba NASu: {type(e).__name__}"


class Nas:
    def __init__(self, store: Store, port: int = 445) -> None:
        self.store, self.port = store, port
        self._fresh()

    def _fresh(self) -> None:
        self.lock, self.cache = threading.Lock(), {}

    # --- settings -----------------------------------------------------------------------------
    @property
    def conf(self) -> dict[str, str]:
        return self.store.data.get("nas") or {}

    @property
    def ready(self) -> bool:
        return bool(self.conf.get("host"))

    def public(self) -> dict[str, Any]:
        return {"host": self.conf.get("host", ""), "user": self.conf.get("user", ""), "password_set": bool(self.conf.get("password"))}

    def check(self, body: dict[str, Any]) -> dict[str, str]:
        """An empty password = the saved one, but only for the same address and user: it must not be sent anywhere else."""
        host = re.sub(r"^(smb:)?[\\/]+", "", str(body.get("host") or "").strip()).strip("/\\ ")
        user, password = str(body.get("user") or "").strip(), str(body.get("password") or "")
        if not HOST.fullmatch(host):
            raise NasError("Zadej adresu NASu, např. 192.168.1.10")
        if not 1 <= len(user) <= 100:
            raise NasError("Zadej jméno uživatele NASu")
        if not password and (host, user) == (self.conf.get("host"), self.conf.get("user")):
            password = self.conf.get("password", "")
        if not 1 <= len(password) <= 200:
            raise NasError("Zadej heslo uživatele NASu")
        return {"host": host, "user": user, "password": password}

    def save(self, conf: dict[str, str] | None) -> None:
        if conf:
            self.store.data["nas"] = conf
        else:
            self.store.data.pop("nas", None)
        self.store.save()
        self._fresh()

    # --- work ---------------------------------------------------------------------------------
    async def run(self, f: Callable[..., T], *args: Any, patience: float = PATIENCE) -> T:
        """In a thread; raises only NasError. A server that stopped answering does not hold the next tries."""
        try:
            return await asyncio.wait_for(asyncio.to_thread(f, *args), patience)
        except TimeoutError as e:
            self._fresh()
            raise NasError(explain(e)) from None

    def _do(self, f: Callable[[dict[str, Any]], T], conf: dict[str, str] | None = None) -> T:
        c = conf or self.conf
        if not c.get("host"):
            raise NasError("NAS není nastavený")
        lock, cache = (threading.Lock(), {}) if conf else (self.lock, self.cache)
        kw = {"username": c["user"], "password": c["password"], "port": self.port, "connection_timeout": CONNECT, "connection_cache": cache}
        with lock:
            for last in ((False, True) if cache else (True,)):
                try:
                    smbclient.register_session(c["host"], auth_protocol="ntlm", **kw)
                    return f(kw)
                except NasError:
                    raise
                except Exception as e:
                    # a connection that stood for hours is often dead: once more with a new one
                    if not conf:
                        drop(cache)
                    code = getattr(e, "ntstatus", None)  # the session or the share is gone
                    if last or code not in (None, 0xC0000203, 0xC00000C9):
                        raise NasError(explain(e)) from None
                finally:
                    if conf:
                        drop(cache)
        raise AssertionError

    def path(self, where: str, *names: str, conf: dict[str, str] | None = None) -> str:
        return "\\\\" + "\\".join([(conf or self.conf)["host"], *where.split("/"), *names])

    def test(self, conf: dict[str, str], where: str | None, write: bool = False) -> int | None:
        """Signs in and looks into the folder; write: also creates it and a file in it. Returns how many things are there."""
        def f(kw: dict[str, Any]) -> int | None:
            if not where:
                return None
            if write:
                smbclient.makedirs(self.path(where, conf=conf), exist_ok=True, **kw)
                probe = self.path(where, ".housecontrol-test", conf=conf)
                with smbclient.open_file(probe, mode="wb", **kw) as x:
                    x.write(b"ok")
                smbclient.remove(probe, **kw)
            return sum(1 for _ in smbclient.scandir(self.path(where, conf=conf), **kw))
        return self._do(f, conf)

    def write(self, where: str, name: str, data: bytes) -> None:
        """Under its name only when it is complete."""
        def f(kw: dict[str, Any]) -> None:
            smbclient.makedirs(self.path(where), exist_ok=True, **kw)
            part = self.path(where, name + ".part")
            with smbclient.open_file(part, mode="wb", **kw) as x:
                for i in range(0, len(data), 1 << 20):
                    x.write(data[i:i + (1 << 20)])
            smbclient.replace(part, self.path(where, name), **kw)
        self._do(f)

    def read(self, where: str, name: str, limit: int) -> bytes:
        """name: also with folders, "a/b.jpg"."""
        def f(kw: dict[str, Any]) -> bytes:
            p = self.path(where, *name.split("/"))
            if smbclient.stat(p, **kw).st_size > limit:
                raise NasError("Soubor je příliš velký")
            with smbclient.open_file(p, mode="rb", share_access="r", **kw) as x:
                return x.read()
        return self._do(f)

    def files(self, where: str) -> list[tuple[str, int, float]]:
        """(name, size, time) of files right in the folder; a folder that is not there yet is empty."""
        def f(kw: dict[str, Any]) -> list[tuple[str, int, float]]:
            out = []
            try:
                for x in smbclient.scandir(self.path(where), **kw):
                    s = x.stat(follow_symlinks=False)
                    if stat.S_ISREG(s.st_mode):
                        out.append((x.name, s.st_size, s.st_mtime))
            except OSError as e:
                if getattr(e, "ntstatus", None) not in (0xC0000034, 0xC000003A) and not isinstance(e, FileNotFoundError):
                    raise
            return out
        return self._do(f)

    def remove(self, where: str, name: str) -> None:
        self._do(lambda kw: smbclient.remove(self.path(where, name), **kw))

    def walk(self, where: str, wanted: Callable[[str], bool], limit: int, depth: int = 6) -> list[str]:
        """Files of the folder and folders in it, as "a/b.jpg". System folders of a NAS (@eaDir, @Recycle, #recycle) are left out."""
        def f(kw: dict[str, Any]) -> list[str]:
            out: list[str] = []
            todo = [("", 0)]
            while todo and len(out) < limit:
                rel, level = todo.pop()
                try:
                    found = list(smbclient.scandir(self.path(where, *[p for p in rel.split("/") if p]), **kw))
                except OSError:
                    if not rel:
                        raise
                    continue  # a folder this user may not open
                for x in found:
                    if x.name[:1] in ".@#$":
                        continue
                    name = f"{rel}/{x.name}".lstrip("/")
                    if x.is_dir(follow_symlinks=False):
                        if level < depth:
                            todo.append((name, level + 1))
                    elif wanted(x.name):
                        out.append(name)
            return sorted(out[:limit])
        return self._do(f)


def drop(cache: dict[str, Any]) -> None:
    for c in list(cache.values()):
        try:
            c.disconnect(close=False, timeout=2)
        except Exception:
            pass
    cache.clear()
