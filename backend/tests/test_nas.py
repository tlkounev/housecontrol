"""Backups that make themselves, photos for the screensaver and the NAS they use."""
import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import autobackup, backup, main, photos
from app.autobackup import AutoBackup, keep
from app.nas import Nas, NasError, folder
from app.photos import PhotoError, Photos, kind
from app.store import Store

JPG, PNG, GIF, WEBP = b"\xff\xd8\xff\xe0rest", b"\x89PNG\r\n\x1a\nrest", b"GIF89arest", b"RIFF1234WEBPrest"
TZ = ZoneInfo("Europe/Prague")


class FakeNas(Nas):
    """A NAS in the memory."""

    def __init__(self, store):
        super().__init__(store)
        self.disk, self.broken = {}, None
        store.data["nas"] = {"host": "nas", "user": "u", "password": "p"}

    def _hit(self):
        if self.broken:
            raise NasError(self.broken)

    def write(self, where, name, data):
        self._hit()
        self.disk[f"{where}/{name}"] = data

    def read(self, where, name, limit):
        self._hit()
        return self.disk[f"{where}/{name}"]

    def files(self, where):
        self._hit()
        return [(k.rsplit("/", 1)[1], len(v), 0.0) for k, v in self.disk.items() if k.rsplit("/", 1)[0] == where]

    def remove(self, where, name):
        del self.disk[f"{where}/{name}"]

    def walk(self, where, wanted, limit, depth=6):
        self._hit()
        return sorted(k.removeprefix(where + "/") for k in self.disk if k.startswith(where + "/") and wanted(k))[:limit]


def test_folders_as_people_write_them():
    assert folder("\\\\Data\\Zálohy\\dům\\") == folder("/Data//Zálohy/dům/") == "Data/Zálohy/dům"
    for bad in ("", None, "/", "a/../b", "a/b:c", "a\x00", "a/*"):
        with pytest.raises(NasError):
            folder(bad)


def test_the_password_goes_only_where_it_was_saved_for(tmp_path):
    n = Nas(Store(tmp_path / "c.json"))
    n.save(n.check({"host": "smb://nas.local/", "user": "u", "password": "secret"}))
    assert n.conf["host"] == "nas.local" and "secret" not in json.dumps(n.public()) and n.public()["password_set"]
    assert n.check({"host": "nas.local", "user": "u"})["password"] == "secret"
    for other in ({"host": "evil.example", "user": "u"}, {"host": "nas.local", "user": "other"}, {"host": "a b", "user": "u", "password": "x"}, {"host": "nas.local", "user": ""}):
        with pytest.raises(NasError):
            n.check(other)


def test_which_backups_stay():
    first = datetime(2027, 3, 31)
    names = [f"housecontrol-{first - timedelta(days=i):%Y-%m-%d}-0330.hcbackup" for i in range(60)]
    left = keep([*names, "housecontrol-2027-03-31-1200.hcbackup", "holiday.jpg", "housecontrol-2027-99-99-0330.hcbackup"], 7, 4)
    assert "housecontrol-2027-03-31-1200.hcbackup" in left and names[0] not in left and set(names[1:7]) <= left  # the newest of the day
    weeks = {datetime.fromisoformat(n[13:23]).isocalendar()[:2] for n in left}
    assert len(weeks) == 4 and len(left) == 9 and "holiday.jpg" not in left
    assert keep(names, 3, 0) == set(names[:3])


@pytest.fixture
def auto(tmp_path):
    store = Store(tmp_path / "config.json")
    (tmp_path / "config.json").write_text("{}")
    nas, told, clock = FakeNas(store), [], [datetime(2027, 1, 4, 12, 0, tzinfo=TZ)]

    async def make(password):
        return backup.create(tmp_path, "1.0.0", password, {}), ["Zigbee"]
    a = AutoBackup(store, tmp_path / "backups", nas, lambda: clock[0], make, lambda *x: told.append(x))
    a.save({"enabled": True, "time": "03:30", "folder": "Data/Backup", "daily": 2, "weekly": 1, "password": "long password"})
    return a, nas, told, clock


def test_a_backup_every_night(auto, tmp_path):
    a, nas, told, clock = auto
    assert not a.due()  # switched on at noon: not before the next night
    for day in range(5, 10):
        clock[0] = datetime(2027, 1, day, 3, 29, tzinfo=TZ)
        assert not a.due()
        clock[0] = datetime(2027, 1, day, 3, 31, tzinfo=TZ)
        assert a.due()
        s = asyncio.run(a.run())
        assert s["error"] is None and s["missing"] == ["Zigbee"] and not a.due()
    assert sorted(nas.disk) == ["Data/Backup/housecontrol-2027-01-08-0331.hcbackup", "Data/Backup/housecontrol-2027-01-09-0331.hcbackup"]
    here = sorted(f.name for f in (tmp_path / "backups").iterdir())
    assert len(here) == autobackup.HERE and here[-1] == "housecontrol-2027-01-09-0331.hcbackup" and not told
    got = asyncio.run(a.saved())
    assert [x["where"] for x in got["items"]] == ["nas", "here", "nas", "here", "here"] and got["error"] is None
    for where in ("nas", "here"):
        backup.check("long password", asyncio.run(a.load(where, here[-1])))
    for bad in (("nas", "../config.json"), ("here", "../config.json"), ("x", here[-1]), ("here", None)):
        with pytest.raises(ValueError):
            asyncio.run(a.load(*bad))
    clock[0] = datetime(2027, 1, 20, 9, 0, tzinfo=TZ)  # the server was off for days: one is made right after the start
    assert a.due()


def test_a_failure_is_told_once_and_tried_again(auto):
    a, nas, told, clock = auto
    clock[0] = datetime(2027, 1, 5, 3, 31, tzinfo=TZ)
    nas.broken = "NAS neodpovídá"
    asyncio.run(a.run())
    assert told == [("Záloha se nepovedla", "NAS neodpovídá")] and a.state["error"] and not a.state.get("ok")
    assert not a.due()
    clock[0] += timedelta(minutes=61)
    assert a.due()
    asyncio.run(a.run())
    assert len(told) == 1 and "error" in asyncio.run(a.saved())
    nas.broken = None
    asyncio.run(a.run())
    assert a.state["error"] is None and a.state["ok"]


def test_weekly_and_wrong_settings(auto):
    a, nas, _, clock = auto
    a.save({"every": "week", "day": 2, "time": "04:00"})
    assert a.conf["password"] == "long password" and "password" not in a.public() and a.public()["password_set"]
    clock[0] = datetime(2027, 1, 5, 23, 0, tzinfo=TZ)
    assert not a.due()
    clock[0] = datetime(2027, 1, 6, 4, 0, tzinfo=TZ)  # a Wednesday
    assert a.due()
    for bad in ({"time": "25:00"}, {"every": "hour"}, {"daily": 0}, {"daily": True}, {"weekly": 99}, {"day": 7}, {"password": "short"}, {"folder": "a/.."}):
        with pytest.raises(ValueError):
            a.save(bad)
    nas.save(None)
    with pytest.raises(ValueError):
        a.save({"folder": "Data/Backup"})


def test_pictures_only(tmp_path):
    assert [kind(x) for x in (JPG, PNG, GIF, WEBP, b"<svg onload=alert(1)>", b"#!/bin/sh", b"")] == ["jpg", "png", "gif", "webp", None, None, None]
    store = Store(tmp_path / "c.json")
    nas = FakeNas(store)
    p = Photos(store, tmp_path / "photos", nas)
    name = p.add(JPG)
    assert name.endswith(".jpg") and p.own() == [name]
    for bad in (b"<script>", b"", b"MZ\x90"):
        with pytest.raises(PhotoError):
            p.add(bad)
    nas.disk = {"Data/Fotky/a.jpg": JPG, "Data/Fotky/2026/b.PNG": PNG, "Data/Fotky/fake.jpg": b"<script>alert(1)</script>", "Data/Fotky/doc.pdf": b"%PDF"}

    async def go():
        p.choose("Data/Fotky")
        assert p.list()["scanning"]
        await p.scan
        ids = p.list()["items"]
        assert len(ids) == 4 and ids[0] == name and p.setup()["found"] == 3
        got = {}
        for i in ids:
            try:
                got[i] = (await p.get(i))[1]
            except KeyError:
                got[i] = None
        assert sorted(str(x) for x in got.values()) == ["None", "image/jpeg", "image/jpeg", "image/png"]
        for bad in ("../c.json", "nope", "n" + "0" * 24, "0" * 24 + ".jpg"):
            with pytest.raises(KeyError):
                await p.get(bad)
        nas.broken = "NAS neodpovídá"
        p.at = 0
        p.look()
        await p.scan
        assert p.setup()["error"] == "NAS neodpovídá" and len(p.list()["items"]) == 4  # what was found stays
    asyncio.run(go())
    p.remove(name)
    with pytest.raises(KeyError):
        p.remove("../c.json")


def test_photos_are_in_the_backup(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "photos").mkdir(parents=True)
    b.mkdir()
    (a / "config.json").write_text("{}")
    (a / "photos" / ("a" * 24 + ".gif")).write_bytes(GIF)
    (a / "photos" / "other.txt").write_text("x")
    blob = backup.create(a, "1.0.0", "long password", {})
    with pytest.raises(backup.BackupError):
        backup.check("another password", blob)
    with pytest.raises(backup.BackupError):
        backup.check("long password", blob[:-1])
    backup.prepare(b, "1.0.0", "long password", blob)
    assert backup.apply_pending(b) and [f.name for f in (b / "photos").iterdir()] == ["a" * 24 + ".gif"]


def test_endpoints(tmp_path, monkeypatch):
    store = main.store
    for k in ("nas", "photos", "autobackup", "autobackup_state"):
        monkeypatch.setitem(store.data, k, {})
    monkeypatch.setattr(store, "save", lambda: None)
    monkeypatch.setattr(main, "photos", Photos(store, tmp_path / "photos", main.nas))
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    try:
        c = TestClient(main.app)
        assert c.post("/api/photos/upload", content=b"<svg/>").status_code == 400
        pid = c.post("/api/photos/upload", content=PNG).json()["own"][0]
        r = c.get(f"/api/photos/file/{pid}")
        assert r.content == PNG and r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in r.headers["content-security-policy"] and c.get("/api/photos").json()["items"] == [pid]
        monkeypatch.setattr(main, "MAX_PHOTO", 10)
        assert c.post("/api/photos/upload", content=JPG * 9).status_code == 413
        assert c.delete(f"/api/photos/file/{pid}").json()["own"] == [] and c.get(f"/api/photos/file/{pid}").status_code == 404
        assert c.put("/api/nas", json={"host": "x y"}).status_code == 400 and c.post("/api/nas/test", json={"folder": "a/b"}).status_code == 400
        assert c.put("/api/autobackup", json={"enabled": True}).status_code == 400
        assert c.put("/api/autobackup", json={"enabled": True, "password": "long password"}).json()["enabled"] is True
        assert c.post("/api/autobackup/restore", json={"where": "here", "name": "x"}).status_code == 400
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.skipif(not shutil.which("smbd") or os.geteuid() != 0, reason="needs Samba")
def test_real_samba(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    os.chmod(tmp_path, 0o755)
    for p in Path(tmp_path).parents:
        if p.stat().st_uid == 0 and str(p) != "/" and p != Path("/tmp"):
            p.chmod(p.stat().st_mode | 0o055)
    for d in ("share", "priv", "state"):
        (tmp_path / d).mkdir()
    (tmp_path / "smb.conf").write_text(f"[global]\nserver role=standalone server\nbind interfaces only=yes\ninterfaces=lo\nsmb ports={port}\nlog file={tmp_path}/log\n" + "".join(
        f"{k}={tmp_path}/state\n" for k in ("lock directory", "state directory", "cache directory", "pid directory", "ncalrpc dir"))
        + f"private dir={tmp_path}/priv\n[data]\npath={tmp_path}/share\nread only=no\nforce user=root\n")
    conf = str(tmp_path / "smb.conf")
    subprocess.run(["smbpasswd", "-c", conf, "-a", "-s", "root"], input=b"Secret-123\nSecret-123\n", check=True, capture_output=True)
    subprocess.run(["smbd", "-s", conf, "-D"], check=True, start_new_session=True)
    try:
        n = Nas(Store(tmp_path / "c.json"), port)
        good = n.check({"host": "127.0.0.1", "user": "root", "password": "Secret-123"})
        for left in range(25, -1, -1):
            try:
                assert n.test(good, "data/Zálohy/dům", True) == 0
                break
            except NasError:
                if not left:
                    raise
                time.sleep(0.2)
        for bad, text in (({**good, "password": "no"}, "heslo"), ({**good, "host": "127.0.0.1", "user": "nobody2"}, "heslo")):
            with pytest.raises(NasError, match=text):
                n.test(bad, None)
        with pytest.raises(NasError, match="sdílená složka"):
            n.test(good, "nothing/a")
        n.save(good)
        data = os.urandom(3 << 20)
        n.write("data/Zálohy/dům", "a.jpg", data)
        n.write("data/Zálohy/dům", "a.jpg", data + b"2")
        assert n.read("data", "Zálohy/dům/a.jpg", 1 << 30) == data + b"2" and [x[:2] for x in n.files("data/Zálohy/dům")] == [("a.jpg", len(data) + 1)]
        assert n.walk("data", lambda x: x.endswith("jpg"), 10) == ["Zálohy/dům/a.jpg"] and n.files("data/neni") == []
        n.remove("data/Zálohy/dům", "a.jpg")
        assert n.files("data/Zálohy/dům") == []
    finally:
        os.kill(int((tmp_path / "state" / "smbd.pid").read_text()), signal.SIGTERM)


def test_limits():
    assert photos.MAX_PHOTO < photos.MAX_READ and photos.MAX_TOTAL < backup.MAX_FILE
