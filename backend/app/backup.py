"""The whole backend in one encrypted file, and back.

The file: MAGIC, salt (16 B), nonce (12 B), then a zip encrypted by AES-256-GCM with a key derived from the password (scrypt).
In the zip: about.json, data/… (files of the data directory), stack/… (files of the other containers,
see stack.py) and plugins-data/<plugin>.zip with what a plugin asked its own server for
(Zigbee2MQTT: its data directory, so nothing has to be paired again).

A restore only checks the file and prepares everything in PENDING; the files are swapped at the next start, before anything
reads them (apply_pending). The previous ones stay in BEFORE. What belongs to the other containers comes to
RESTORE/<container>; they notice it, restart and take it over (deploy/docker-compose.yml)."""
from __future__ import annotations

import base64
import binascii
import io
import json
import logging
import re
import secrets
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

log = logging.getLogger("backup")
MAGIC = b"HCBACKUP1\n"
MAX_FILE = 400 << 20      # an uploaded backup
MAX_UNPACKED = 800 << 20
MIN_PASSWORD = 8
JSON_FILES = ("config.json", "auth.json", "sensors.json", "notifications.json", "stack.json")
DATABASES = ("history.db", "events.db")
LOOK_RE = re.compile(r"looks/[0-9a-f]{24}\.(jpg|png)")
PHOTO_RE = re.compile(r"photos/[0-9a-f]{24}\.(jpg|png|gif|webp)")
PLUGIN_RE = re.compile(r"plugins/[a-z][a-z0-9-]{1,30}\.js")
PID_RE = re.compile(r"plugins-data/([a-z][a-z0-9-]{1,30})\.zip")
STACK_RE = re.compile(r"stack/(mosquitto/(mosquitto\.conf|passwd|passwd\.base|acl|hc-mode)|zigbee2mqtt/hc\.env)")
PENDING, BEFORE, RESTORE = "restore-pending", "before-restore", "restore"


class BackupError(ValueError):
    """Something the administrator should read."""


def _key(password: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())


def create(data_dir: Path, version: str, password: str, extra: dict[str, bytes], stack: dict[str, bytes] | None = None) -> bytes:
    """extra: plugin -> its zip, stack: see stack.for_backup. Slow, off the event loop."""
    if len(password) < MIN_PASSWORD:
        raise BackupError(f"Heslo zálohy musí mít aspoň {MIN_PASSWORD} znaků")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("about.json", json.dumps({"version": version, "ts": time.time()}))
        for name in JSON_FILES:
            if (data_dir / name).is_file() and f"data/{name}" not in (stack or {}):
                z.write(data_dir / name, "data/" + name)
        for f in sorted((data_dir / "plugins").glob("*.js")):
            if PLUGIN_RE.fullmatch(f"plugins/{f.name}"):
                z.write(f, f"data/plugins/{f.name}")
        for f in sorted((data_dir / "looks").glob("*")):  # pictures of own looks
            if LOOK_RE.fullmatch(f"looks/{f.name}"):
                z.write(f, f"data/looks/{f.name}", zipfile.ZIP_STORED)
        for f in sorted((data_dir / "photos").glob("*")):  # of the screensaver
            if PHOTO_RE.fullmatch(f"photos/{f.name}"):
                z.write(f, f"data/photos/{f.name}", zipfile.ZIP_STORED)
        for name in DATABASES:
            if (data_dir / name).is_file():
                z.writestr("data/" + name, _history(data_dir / name))
        for name, raw in (stack or {}).items():
            z.writestr(name, raw)
        for pid, raw in extra.items():
            z.writestr(f"plugins-data/{pid}.zip", raw)
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return MAGIC + salt + nonce + AESGCM(_key(password, salt)).encrypt(nonce, out.getvalue(), MAGIC)


def _history(path: Path) -> bytes:
    """A consistent copy of a database in use."""
    src, copy = sqlite3.connect(f"file:{path}?mode=ro", uri=True), sqlite3.connect(":memory:")
    try:
        src.backup(copy)
        return copy.serialize()
    finally:
        src.close()
        copy.close()


def plugin_zip(raw: Any) -> bytes:
    """What a plugin returned: a zip in Base64."""
    try:
        data = base64.b64decode(raw, validate=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _members(z)
    except (TypeError, binascii.Error, zipfile.BadZipFile, BackupError):
        raise BackupError("plugin nevrátil platnou zálohu") from None
    return data


def _members(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Files only, none may leave the directory it is unpacked to."""
    files = [i for i in z.infolist() if not i.is_dir()]
    if len(files) > 5000 or sum(i.file_size for i in files) > MAX_UNPACKED:
        raise BackupError("Záloha je příliš velká")
    for i in files:
        p = PurePosixPath(i.filename)
        if p.is_absolute() or ".." in p.parts or "\\" in i.filename or "\0" in i.filename or not p.parts:
            raise BackupError("Záloha obsahuje neplatný název souboru")
    return files


def _version(v: Any) -> tuple[int, ...]:
    return tuple(int(x) for x in str(v).split(".")) if re.fullmatch(r"\d+(\.\d+){1,3}", str(v)) else (0,)


def _open(password: str, blob: bytes) -> bytes:
    """The zip inside."""
    head = len(MAGIC)
    if not blob.startswith(MAGIC) or len(blob) < head + 44:
        raise BackupError("Tohle není záloha Housecontrol")
    salt, nonce = blob[head:head + 16], blob[head + 16:head + 28]
    try:
        return AESGCM(_key(password, salt)).decrypt(nonce, blob[head + 28:], MAGIC)
    except InvalidTag:
        raise BackupError("Špatné heslo, nebo je soubor poškozený") from None


def check(password: str, blob: bytes) -> None:
    """Could it be restored? Slow, off the event loop."""
    try:
        with zipfile.ZipFile(io.BytesIO(_open(password, blob))) as z:
            if z.testzip() is not None or "data/config.json" not in z.namelist():
                raise BackupError("Záloha je poškozená")
    except zipfile.BadZipFile:
        raise BackupError("Záloha je poškozená") from None


def prepare(data_dir: Path, version: str, password: str, blob: bytes) -> dict[str, Any]:
    """Checks the file and gets it ready for the next start. Slow, off the event loop. Returns {ts, version, plugins}."""
    plain = _open(password, blob)
    tmp, pend = data_dir / (PENDING + ".tmp"), data_dir / PENDING
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        with zipfile.ZipFile(io.BytesIO(plain)) as z:
            files = {i.filename: i for i in _members(z)}
            about = json.loads(z.read("about.json"))
            if _version(about.get("version")) > _version(version):
                raise BackupError(f"Záloha je z novější verze backendu ({about['version']}). Nejdřív backend aktualizuj.")
            (tmp / "data" / "plugins").mkdir(parents=True)
            (tmp / "data" / "looks").mkdir()
            (tmp / "data" / "photos").mkdir()
            plugins, late = [], {}
            for name, info in files.items():
                rel, pid = name.removeprefix("data/"), PID_RE.fullmatch(name)
                own = rel in JSON_FILES or rel in DATABASES or PLUGIN_RE.fullmatch(rel) or LOOK_RE.fullmatch(rel) or PHOTO_RE.fullmatch(rel)
                if name.startswith("data/") and own:
                    raw = z.read(info)
                    if rel in JSON_FILES:
                        raw = _json(rel, raw)
                    (tmp / "data" / rel).write_bytes(raw)
                    (tmp / "data" / rel).chmod(0o600)
                elif STACK_RE.fullmatch(name):
                    late[name.removeprefix("stack/")] = z.read(info)
                elif pid:
                    plugins.append(pid[1])
                    with zipfile.ZipFile(io.BytesIO(z.read(info))) as inner:
                        for i in _members(inner):
                            to = tmp / RESTORE / pid[1] / i.filename
                            to.parent.mkdir(parents=True, exist_ok=True)
                            to.write_bytes(inner.read(i))
            for name, raw in late.items():  # after the data of plugins, so that nothing in them can replace these
                to = tmp / RESTORE / name
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(raw)
                to.chmod(0o600)
            if not (tmp / "data" / "config.json").exists():
                raise BackupError("V záloze chybí nastavení")
            for name in DATABASES:
                if (tmp / "data" / name).exists():
                    _check_history(tmp / "data" / name)
        shutil.rmtree(pend, ignore_errors=True)
        tmp.rename(pend)  # complete only from now on
    except (KeyError, AttributeError, UnicodeDecodeError, json.JSONDecodeError, zipfile.BadZipFile, sqlite3.Error):
        raise BackupError("Záloha je poškozená") from None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"ts": about.get("ts"), "version": about.get("version"), "plugins": sorted(plugins)}


def _json(name: str, raw: bytes) -> bytes:
    d = json.loads(raw)
    if not isinstance(d, dict):
        raise BackupError("Záloha je poškozená")
    if name == "config.json":
        if not isinstance(d.get("rooms", []), list):
            raise BackupError("Záloha je poškozená")
        if isinstance(d.get("lan"), dict):
            d["lan"].pop("url", None)  # the address of the machine the backup comes from; the new one is learned again
        return json.dumps(d, ensure_ascii=False, indent=2).encode()
    return raw


def _check_history(path: Path) -> None:
    db = sqlite3.connect(path)
    try:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise BackupError("Záloha je poškozená")
    finally:
        db.close()


def apply_pending(data_dir: Path) -> bool:
    """At the start of the backend, before anything reads the data. Goes on where it stopped when it is interrupted."""
    pend, before = data_dir / PENDING, data_dir / BEFORE
    if not (pend / "data").is_dir():
        shutil.rmtree(pend, ignore_errors=True)
        return False
    if not (pend / "started").exists():
        shutil.rmtree(before, ignore_errors=True)
        before.mkdir()
        (pend / "started").touch()
    if not (pend / "cleared").exists():
        # everything the backup replaces goes away, also what it does not have; everybody signs in again
        for name in (*JSON_FILES, *(d + x for d in DATABASES for x in ("", "-wal", "-shm")), "plugins", "looks", "photos", "sessions.json"):
            if (data_dir / name).exists():
                (data_dir / name).rename(before / name)
        (pend / "cleared").touch()
    for new in (pend / "data").iterdir():
        new.rename(data_dir / new.name)
    if (pend / RESTORE).is_dir():
        # the directory itself is mounted in the other containers, so it has to stay; each part appears there at once
        (data_dir / RESTORE).mkdir(exist_ok=True)
        for part in (pend / RESTORE).iterdir():
            shutil.rmtree(data_dir / RESTORE / part.name, ignore_errors=True)
            part.rename(data_dir / RESTORE / part.name)
    shutil.rmtree(pend)
    log.info("Obnoveno ze zálohy, předchozí data jsou v %s", before)
    return True
