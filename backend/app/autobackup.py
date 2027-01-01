"""Backups that make themselves: at a set time, to a folder on the NAS (nas.py), the last ones also here on the server.

Older ones are removed: of the last days one for a day, of the last weeks one for a week. Only files this backend could have made are
ever touched. Every saved file is read back and opened with the password before it counts."""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import backup
from .nas import Nas, NasError, folder
from .store import Store

log = logging.getLogger("backup")
NAME = re.compile(r"housecontrol-(\d{4}-\d{2}-\d{2})-(\d{4})\.hcbackup")
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
HERE = 3             # the last ones on the server
AGAIN = 3600         # s, after a failure
DEFAULT = {"enabled": False, "every": "day", "day": 6, "time": "03:30", "folder": "", "daily": 7, "weekly": 4}


def keep(names: list[str], daily: int, weekly: int) -> set[str]:
    """Which ones stay; the newest of each day and week."""
    days: dict[str, str] = {}
    weeks: dict[tuple[int, int], str] = {}
    for n in sorted((n for n in names if NAME.fullmatch(n)), reverse=True):
        d = NAME.fullmatch(n)[1]  # type: ignore[index]
        try:
            week = datetime.fromisoformat(d).isocalendar()[:2]
        except ValueError:
            continue
        days.setdefault(d, n)
        weeks.setdefault(week, n)
    newest = sorted(days.values(), reverse=True)[:daily] + sorted(weeks.values(), reverse=True)[:weekly]
    return set(newest)


class AutoBackup:
    def __init__(self, store: Store, here: Path, nas: Nas, now: Callable[[], datetime],
                 make: Callable[[str], Awaitable[tuple[bytes, list[Any]]]], tell: Callable[[str, str], None]) -> None:
        """make: a backup with the password -> (file, what is missing in it); tell: a notification for administrators"""
        self.store, self.here, self.nas, self.now, self.make, self.tell = store, here, nas, now, make, tell
        self.lock = asyncio.Lock()

    @property
    def conf(self) -> dict[str, Any]:
        return {**DEFAULT, **(self.store.data.get("autobackup") or {})}

    @property
    def state(self) -> dict[str, Any]:
        return self.store.data.setdefault("autobackup_state", {})

    def public(self) -> dict[str, Any]:
        c = self.conf
        return {**{k: c[k] for k in DEFAULT}, "password_set": bool(c.get("password")), "state": self.state, "running": self.lock.locked(),
                "nas": self.nas.public()}

    def save(self, body: dict[str, Any]) -> None:
        old, new = self.conf, {k: body.get(k, self.conf[k]) for k in DEFAULT}
        whole = lambda v, lo, hi: type(v) is int and lo <= v <= hi  # noqa: E731
        if new["every"] not in ("day", "week") or not whole(new["day"], 0, 6) or not TIME.fullmatch(str(new["time"])):
            raise backup.BackupError("Neplatný čas zálohy")
        if not whole(new["daily"], 1, 60) or not whole(new["weekly"], 0, 52):
            raise backup.BackupError("Nechat jde 1–60 denních a 0–52 týdenních záloh")
        new["enabled"] = bool(new["enabled"])
        new["folder"] = folder(new["folder"]) if str(new["folder"] or "").strip() else ""
        new["password"] = str(body.get("password") or "") or old.get("password", "")
        if new["enabled"] and len(new["password"]) < backup.MIN_PASSWORD:
            raise backup.BackupError(f"Heslo zálohy musí mít aspoň {backup.MIN_PASSWORD} znaků")
        if new["enabled"] and new["folder"] and not self.nas.ready:
            raise backup.BackupError("Nejdřív nastav připojení k NASu")
        # a time that has passed today waits for the next one
        new["since"] = self.now().timestamp() if (new["enabled"], new["every"], new["day"], new["time"]) != tuple(
            old[k] for k in ("enabled", "every", "day", "time")) else old.get("since", 0)
        self.store.data["autobackup"] = new
        self.store.save()

    # --- when -----------------------------------------------------------------------------------
    def last_time(self) -> float:
        """The last moment when a backup should have been made."""
        c, now = self.conf, self.now()
        h, m = map(int, c["time"].split(":"))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        while t > now or c["every"] == "week" and t.weekday() != c["day"]:
            t = (t - timedelta(days=1)).replace(hour=h, minute=m)
        return t.timestamp()

    def due(self) -> bool:
        c, s, now = self.conf, self.state, self.now().timestamp()
        at = self.last_time()
        if not c["enabled"] or at <= c.get("since", 0) or s.get("ok", 0) >= at:
            return False
        return now - s.get("tried", 0) >= AGAIN or s.get("tried", 0) < at

    # --- work -----------------------------------------------------------------------------------
    async def run(self) -> dict[str, Any]:
        if self.lock.locked():
            raise backup.BackupError("Záloha právě běží")
        async with self.lock:
            c, now = self.conf, self.now()
            s = self.state
            s["tried"] = now.timestamp()
            try:
                if len(c.get("password", "")) < backup.MIN_PASSWORD:
                    raise backup.BackupError("Nejdřív nastav heslo zálohy")
                blob, missing = await self.make(c["password"])
                name = f"housecontrol-{now:%Y-%m-%d-%H%M}.hcbackup"
                await asyncio.to_thread(self._here, name, blob)
                saved = await asyncio.to_thread((self.here / name).read_bytes)
                if c["folder"]:
                    await self.nas.run(self.nas.write, c["folder"], name, blob, patience=900)
                    saved = await self.nas.run(self.nas.read, c["folder"], name, len(blob) + 1, patience=900)
                if saved != blob:
                    raise backup.BackupError("Uložená záloha se liší od vytvořené")
                await asyncio.to_thread(backup.check, c["password"], saved)
                s.update(ok=now.timestamp(), name=name, size=len(blob), nas=bool(c["folder"]), missing=missing, error=None)
                log.info("Pravidelná záloha %s (%.1f MB)%s", name, len(blob) / 1e6, " na NASu" if c["folder"] else "")
                await self._tidy(c)
            except Exception as e:
                text = str(e) if isinstance(e, ValueError) else type(e).__name__
                if not isinstance(e, ValueError):
                    log.exception("Pravidelná záloha")
                if s.get("error") != text:  # not every hour the same
                    self.tell("Záloha se nepovedla", text)
                s["error"] = text
                log.warning("Pravidelná záloha se nepovedla: %s", text)
            self.store.save()
            return s

    def _here(self, name: str, blob: bytes) -> None:
        self.here.mkdir(parents=True, exist_ok=True)
        part = self.here / (name + ".part")
        part.write_bytes(blob)
        part.chmod(0o600)
        part.replace(self.here / name)
        for old in sorted((f.name for f in self.here.iterdir() if NAME.fullmatch(f.name)), reverse=True)[HERE:]:
            (self.here / old).unlink(missing_ok=True)

    async def _tidy(self, c: dict[str, Any]) -> None:
        if not c["folder"]:
            return
        try:
            names = [n for n, _, _ in await self.nas.run(self.nas.files, c["folder"]) if NAME.fullmatch(n)]
            for n in sorted(set(names) - keep(names, c["daily"], c["weekly"])):
                await self.nas.run(self.nas.remove, c["folder"], n)
        except NasError as e:
            log.warning("Staré zálohy na NASu: %s", e)

    # --- saved ones -------------------------------------------------------------------------------
    async def saved(self) -> dict[str, Any]:
        """{items: [{where: nas | here, name, size}], error}, the newest first"""
        out, error = [], None
        if self.here.is_dir():
            out = [{"where": "here", "name": f.name, "size": f.stat().st_size} for f in self.here.iterdir() if NAME.fullmatch(f.name)]
        if self.conf["folder"] and self.nas.ready:
            try:
                files = await self.nas.run(self.nas.files, self.conf["folder"])
                out += [{"where": "nas", "name": n, "size": s} for n, s, _ in files if NAME.fullmatch(n)]
            except NasError as e:
                error = str(e)
        return {"items": sorted(out, key=lambda x: (x["name"], x["where"]), reverse=True), "error": error}

    async def load(self, where: Any, name: Any) -> bytes:
        if where not in ("here", "nas") or not isinstance(name, str) or not NAME.fullmatch(name):
            raise backup.BackupError("Záloha neexistuje")
        if where == "nas":
            return await self.nas.run(self.nas.read, self.conf["folder"], name, backup.MAX_FILE, patience=900)
        if not (self.here / name).is_file():
            raise backup.BackupError("Záloha neexistuje")
        return await asyncio.to_thread((self.here / name).read_bytes)

    async def loop(self) -> None:
        await asyncio.sleep(90)  # after a start everything connects first
        while True:
            try:
                if self.due():
                    await self.run()
            except Exception:
                log.exception("Pravidelná záloha")
            await asyncio.sleep(30)
