"""Pictures of cameras and doorbells.

A plugin only says where the picture is ("camera.source": {stream: "rtsp://…", snapshot: "http://…", user, password}); it never gets the
picture itself. The addresses must lead to the host the administrator entered for the camera. Nothing is stored: a picture is kept for
a while in memory, live video goes straight to those who watch it, and recording is up to the camera.

Live video: one process (camera_worker.py) for a camera however many people watch, started by the first of them and ended after the last.
A ring of a doorbell: a picture taken at that moment waits in memory for the phones, see Doorbells."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import struct
import sys
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from .plugin_devices import PluginError
from .plugins import Plugins

log = logging.getLogger("cameras")

MAX_PICTURE = 6 << 20
MAX_BLOCK = 8 << 20
FRESH = 1.0                 # s, a picture from the camera's own address; everybody who asks meanwhile gets the same
FRESH_TAKEN = 8.0           # s, a picture taken from the stream, which costs more
SOURCE = 60.0               # s, for how long the addresses from the plugin are used
FAILED = 5.0                # s before a camera that does not answer is asked again
LINGER = 8.0                # s the stream goes on without anybody, so that opening it again is quick
WATCH = 1800.0              # s, then the page connects again: whoever was signed out meanwhile does not
MAX_STREAMS, MAX_WATCHING = 6, 16
QUEUE = 200                 # blocks waiting for somebody with a slow connection
RING_AGAIN = 10.0           # s, more presses of the button are one ring
RINGING = 30.0              # s, for how long it rings for automations
SHOT = 600.0                # s, for how long the picture of a ring waits
SHOT_WAIT = 8.0
DID = re.compile(r"[A-Za-z0-9_-]{1,40}")
GONE = "Kamera neodpovídá"
WHY = {"login": "Kamera odmítla jméno nebo heslo", "codec": "Kamera posílá obraz ve formátu, který neumím přehrát", "offline": GONE}


class CameraError(Exception):
    """For the one who looks."""


def kind_of(data: bytes) -> str | None:
    return "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else None


class Watcher:
    """One open page; when it cannot keep up, it goes on from the next whole picture."""

    def __init__(self) -> None:
        self.q: asyncio.Queue[bytes | None] = asyncio.Queue(QUEUE + 8)
        self.waits = True

    def give(self, kind: str, block: bytes) -> None:
        if kind in "KFf":
            if self.q.qsize() >= QUEUE:
                self.waits = True
            if self.waits and kind != "K":
                return
            if self.waits and self.q.qsize() >= QUEUE:
                return
            self.waits = False
        self.put(block)

    def put(self, block: bytes | None) -> None:
        try:
            self.q.put_nowait(block)
        except asyncio.QueueFull:
            self.waits = True


class Stream:
    def __init__(self, url: str) -> None:
        self.url, self.watchers, self.head, self.last = url, set[Watcher](), list[bytes](), list[tuple[str, bytes]]()
        self.ended, self.error, self.empty_since = False, "", time.time()
        self.task = asyncio.create_task(self._run())

    def join(self) -> Watcher:
        w = Watcher()
        for b in self.head:
            w.put(b)
        for kind, b in self.last:  # from the last whole picture, so that it starts at once
            w.give(kind, b)
        self.watchers.add(w)
        return w

    def _give(self, kind: str, block: bytes) -> None:
        if kind in "HIi":
            self.head.append(block)
        elif kind == "K":
            self.last = [(kind, block)]
        elif kind in "Ff":
            self.last.append((kind, block))
            if len(self.last) > QUEUE:  # whole pictures are too far apart to keep everything between them
                self.last = []
        for w in self.watchers:
            w.give(kind, block)

    async def _run(self) -> None:
        try:
            async with aclosing(worker(self.url, "live")) as blocks:
                async for kind, block in blocks:
                    if kind == "E":
                        self.error = WHY.get(block[5:].decode("ascii", "replace"), GONE)
                        break
                    self._give(kind, block)
                    if not self.watchers and time.time() - self.empty_since > LINGER:
                        break
        except (OSError, TimeoutError, CameraError):
            pass
        finally:
            self.ended = True
            self.error = self.error or ("" if self.head else GONE)
            for w in self.watchers:
                while w.q.qsize() > QUEUE:
                    w.q.get_nowait()
                w.put(None)

    def leave(self, w: Watcher) -> None:
        self.watchers.discard(w)
        self.empty_since = time.time()


async def worker(url: str, mode: str) -> AsyncGenerator[tuple[str, bytes]]:
    """Blocks of camera_worker.py; the process ends with the one who reads them."""
    p = await asyncio.create_subprocess_exec(
        sys.executable, "-I", str(Path(__file__).parent / "camera_worker.py"),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, cwd="/",
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        p.stdin.write(json.dumps({"url": url, "mode": mode}).encode() + b"\n")
        await p.stdin.drain()
        while True:
            try:
                async with asyncio.timeout(30):
                    head = await p.stdout.readexactly(5)
                    size = struct.unpack(">I", head[:4])[0]
                    if size > MAX_BLOCK:
                        return
                    yield chr(head[4]), head + await p.stdout.readexactly(size)
            except asyncio.IncompleteReadError:
                return
    finally:
        if p.returncode is None:
            p.kill()
        await p.wait()


class Cameras:
    def __init__(self, plugins: Plugins) -> None:
        self.plugins = plugins
        self.sources: dict[str, tuple[float, dict[str, Any], dict[str, Any]]] = {}  # device -> (when, its settings then, addresses)
        self.pictures: dict[str, tuple[float, bytes, bool]] = {}  # device -> (when, picture, taken from the stream)
        self.failed: dict[str, tuple[float, str]] = {}
        self.getting: dict[str, asyncio.Task[bytes]] = {}
        self.streams: dict[str, Stream] = {}

    async def source(self, d: dict[str, Any]) -> dict[str, Any]:
        conf = self.plugins._full(d)
        at, before, src = self.sources.get(d["id"], (0, {}, {}))
        if time.time() - at < SOURCE and before == conf:
            return src
        try:
            raw = await self.plugins.call(d["plugin"], "camera.source", conf)
        except PluginError as e:
            raise CameraError(str(e)) from None
        src = await self.check(d, raw if isinstance(raw, dict) else {})
        self.sources[d["id"]] = time.time(), dict(conf), src
        return src

    async def check(self, d: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
        """Only to the camera itself. Its ports are not limited, unlike for what the plugin reads: it does not get the picture."""
        out: dict[str, Any] = {"auth": (str(raw.get("user") or "")[:200], str(raw.get("password") or "")[:200])}
        for k, schemes in (("stream", {"rtsp": 554, "rtsps": 322}), ("snapshot", {"http": 80, "https": 443})):
            if not raw.get(k):
                continue
            try:
                u = urlsplit(str(raw[k])[:1000])
                host, port = (u.hostname or "").lower(), u.port or schemes[u.scheme]
            except (ValueError, KeyError):
                raise CameraError("Plugin vrátil neplatnou adresu kamery") from None
            if host not in self.plugins.allowed_hosts(d["plugin"]):
                raise CameraError("Plugin vrátil neplatnou adresu kamery")
            try:
                ip = await self.plugins._resolve(host, port, True)
            except PluginError as e:
                raise CameraError(str(e)) from None
            path = quote(u.path or "/", safe="/%:=&+,;@!$*~()'-._") + (f"?{quote(u.query, safe='/%:=&+,;@!$*~()-._?')}" if u.query else "")
            out[k] = (u.scheme, f"[{ip}]" if ":" in ip else ip, port, path, u.netloc.rpartition("@")[2])
        if not out.get("stream") and not out.get("snapshot"):
            raise CameraError("Plugin vrátil neplatnou adresu kamery")
        return out

    @staticmethod
    def stream_url(src: dict[str, Any]) -> str:
        scheme, ip, port, path, _ = src["stream"]
        user, password = src["auth"]
        who = f"{quote(user, safe='')}:{quote(password, safe='')}@" if user else ""
        return f"{scheme}://{who}{ip}:{port}{path}"

    # --- one picture --------------------------------------------------------------------------
    async def picture(self, d: dict[str, Any], now: bool = False) -> tuple[bytes, float]:
        """(picture, when it was taken); now = a fresh one"""
        did, t = d["id"], time.time()
        if (got := self.pictures.get(did)) and not now and t - got[0] < (FRESH_TAKEN if got[2] else FRESH):
            return got[1], got[0]
        if (bad := self.failed.get(did)) and not now and t - bad[0] < FAILED:
            raise CameraError(bad[1])
        task = self.getting.get(did)
        if not task:
            task = self.getting[did] = asyncio.create_task(self._get(d))
            task.add_done_callback(lambda _: self.getting.pop(did, None))
        await asyncio.shield(task)
        return self.pictures[did][1], self.pictures[did][0]

    async def _get(self, d: dict[str, Any]) -> bytes:
        why = GONE
        try:
            src = await self.source(d)
            if src.get("snapshot"):
                try:
                    data = await self._fetch(src)
                    self.pictures[d["id"]] = time.time(), data, False
                    self.failed.pop(d["id"], None)
                    return data
                except (httpx.HTTPError, TimeoutError, CameraError) as e:
                    if not src.get("stream"):
                        raise CameraError(str(e) if isinstance(e, CameraError) else GONE) from None
            try:
                async with asyncio.timeout(20), aclosing(worker(self.stream_url(src), "picture")) as blocks:
                    async for kind, block in blocks:
                        if kind == "J" and kind_of(block[5:]):
                            self.pictures[d["id"]] = time.time(), block[5:], True
                            self.failed.pop(d["id"], None)
                            return block[5:]
                        why = WHY.get(block[5:].decode("ascii", "replace"), GONE) if kind == "E" else why
            except (OSError, TimeoutError):
                pass
            raise CameraError(why)
        except CameraError as e:
            if d["id"] not in self.failed:
                log.warning("%s: %s", d["name"], e)
            self.failed[d["id"]] = time.time(), str(e)
            self.sources.pop(d["id"], None)
            raise

    async def _fetch(self, src: dict[str, Any]) -> bytes:
        scheme, ip, port, path, host = src["snapshot"]
        user, password = src["auth"]
        # the certificate of a camera is its own; no redirects: they could lead elsewhere
        async with asyncio.timeout(10), httpx.AsyncClient(verify=False, timeout=8, trust_env=False) as c:
            auth: Any = None
            for _ in range(2):
                async with c.stream("GET", f"{scheme}://{ip}:{port}{path}", headers={"Host": host}, auth=auth) as r:
                    if r.status_code == 401 and auth is None and user:  # it says itself which way of signing in it wants
                        digest = any(x.strip().lower().startswith("digest") for x in r.headers.get_list("www-authenticate"))
                        auth = (httpx.DigestAuth if digest else httpx.BasicAuth)(user, password)
                        continue
                    if r.status_code in (401, 403):
                        raise CameraError(WHY["login"])
                    data = b""
                    async for chunk in r.aiter_bytes():
                        data += chunk
                        if len(data) > MAX_PICTURE:
                            raise CameraError(GONE)
                    if r.status_code != 200 or not kind_of(data):
                        raise CameraError(GONE)
                    return data
        raise CameraError(GONE)

    # --- live ---------------------------------------------------------------------------------
    async def live(self, d: dict[str, Any]) -> AsyncIterator[bytes]:
        """Blocks for the page; the first one is waited for here, so that an error can still be an answer."""
        src = await self.source(d)
        if not src.get("stream"):
            raise CameraError("Kamera umí jen jednotlivé obrázky")
        s, url = self.streams.get(d["id"]), self.stream_url(src)
        if s and s.url != url:
            s.task.cancel()
        if not s or s.ended or s.url != url:
            self.streams = {k: x for k, x in self.streams.items() if not x.ended}
            if len(self.streams) >= MAX_STREAMS:
                raise CameraError("Najednou se dívá příliš mnoho lidí")
            s = self.streams[d["id"]] = Stream(url)
        if sum(len(x.watchers) for x in self.streams.values()) >= MAX_WATCHING:
            raise CameraError("Najednou se dívá příliš mnoho lidí")
        w = s.join()
        try:
            async with asyncio.timeout(25):
                first = await w.q.get()
        except (TimeoutError, asyncio.CancelledError) as e:
            s.leave(w)
            if isinstance(e, TimeoutError):
                raise CameraError(GONE) from None
            raise
        if first is None:
            s.leave(w)
            self.sources.pop(d["id"], None)
            raise CameraError(s.error or GONE)

        async def blocks() -> AsyncIterator[bytes]:
            end = time.time() + WATCH
            try:
                yield first
                while time.time() < end and (b := await w.q.get()) is not None:
                    yield b
            finally:
                s.leave(w)
        return blocks()

    async def close(self) -> None:
        for s in self.streams.values():
            s.task.cancel()
        await asyncio.gather(*(s.task for s in self.streams.values()), return_exceptions=True)
        self.streams.clear()


class Doorbells:
    """Who rings: a camera that tells it through its plugin, a button of a remote, or anything that opens the address of the tile."""

    def __init__(self, tiles: Callable[[], list[dict[str, Any]]], picture: Callable[[dict[str, Any]], Any],
                 tell: Callable[[dict[str, Any], str | None], None]) -> None:
        """picture: a fresh one of the tile's camera or None, tell: the phones, with the key of the picture"""
        self.tiles, self.picture, self.tell = tiles, picture, tell
        self.rang: dict[str, tuple[float, str | None]] = {}  # tile -> (when, key of the picture); not stored
        self.shots: dict[str, tuple[float, str, asyncio.Task[bytes | None]]] = {}  # key -> (when, tile, picture)

    def ring(self, t: dict[str, Any]) -> bool:
        now = time.time()
        if now - self.rang.get(t["id"], (0, None))[0] < RING_AGAIN:
            return False
        self.shots = {k: x for k, x in self.shots.items() if now - x[0] < SHOT and x[1] != t["id"]}
        key = None
        if t.get("device"):
            key = secrets.token_urlsafe(18)
            self.shots[key] = now, t["id"], asyncio.create_task(self._shot(t))
        self.rang[t["id"]] = now, key
        log.info("%s: zvoní", t["name"])
        self.tell(t, key)
        return True

    async def _shot(self, t: dict[str, Any]) -> bytes | None:
        try:
            return await self.picture(t)
        except (CameraError, PluginError):
            return None

    async def shot(self, key: str) -> tuple[str, bytes] | None:
        """(tile, picture) of a ring; it is waited for when it is just being taken"""
        x = self.shots.get(key)
        if not x or time.time() - x[0] > SHOT:
            return None
        try:
            async with asyncio.timeout(SHOT_WAIT):
                data = await asyncio.shield(x[2])
        except TimeoutError:
            return None
        return (x[1], data) if data else None

    def press(self, did: str, button: str) -> bool:
        """A button of a remote; True = it is a doorbell and does nothing else."""
        hit = [t for t in self.tiles() if t["kind"] == "doorbell" and t.get("button") == {"remote": did, "button": button}]
        for t in hit:
            self.ring(t)
        return bool(hit)

    def camera(self, did: str) -> None:
        for t in self.tiles():
            if t["kind"] == "doorbell" and t.get("device") == did:
                self.ring(t)

    def called(self, token: str) -> bool:
        t = next((t for t in self.tiles() if t["kind"] == "doorbell" and t.get("token")
                  and secrets.compare_digest(t["token"].encode(), token.encode())), None)
        if t:
            self.ring(t)
        return bool(t)

    def view(self, t: dict[str, Any]) -> dict[str, Any]:
        at = self.rang.get(t["id"], (None, None))[0]
        now = time.time()
        return {"rang": at, "ring": at is not None and now - at < RINGING, "ago": None if at is None else round(now - at)}
