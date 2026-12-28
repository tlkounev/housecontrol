"""Backup of the whole backend into one encrypted file and its restore."""
import base64
import io
import json
import sqlite3
import zipfile

import pytest

from app import backup
from app.backup import BackupError, apply_pending, create, plugin_zip, prepare

PW = "tajné heslo"


def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return b.getvalue()


def fill(d, name, rows):
    (d / "plugins").mkdir(parents=True)
    (d / "config.json").write_text(json.dumps({"rooms": [{"id": "r", "name": name}], "lan": {"url": "http://10.0.0.5:8000", "key": "k"}}))
    (d / "auth.json").write_text(json.dumps({"users": {name: {}}}))
    (d / "sessions.json").write_text("{}")
    (d / "plugins" / "tapo.js").write_text("// " + name)
    db = sqlite3.connect(d / "history.db")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE samples (x)")
    db.executemany("INSERT INTO samples VALUES (?)", [(i,) for i in range(rows)])
    db.commit()
    return db  # stays open, as in the running backend


def test_there_and_back(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    open_db = fill(a, "stary", 5)
    blob = create(a, "0.1.120", PW, {"zigbee2mqtt": zipped({"configuration.yaml": "x", "sub/database.db": "y"})})
    assert b"stary" not in blob
    fill(b, "novy", 2).close()
    with pytest.raises(BackupError, match="Špatné heslo"):
        prepare(b, "0.1.120", "jiné heslo", blob)
    with pytest.raises(BackupError, match="poškozený"):
        prepare(b, "0.1.120", PW, blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(BackupError, match="novější"):
        prepare(b, "0.1.99", PW, blob)
    assert not apply_pending(b)
    info = prepare(b, "0.1.121", PW, blob)
    assert info["plugins"] == ["zigbee2mqtt"] and "novy" in (b / "config.json").read_text()  # nothing changes before the start
    assert apply_pending(b) and not apply_pending(b)
    c = json.loads((b / "config.json").read_text())
    assert c["rooms"][0]["name"] == "stary" and c["lan"] == {"key": "k"}
    assert "stary" in (b / "auth.json").read_text() and (b / "plugins" / "tapo.js").read_text() == "// stary"
    assert not (b / "sessions.json").exists() and (b / "before-restore" / "sessions.json").exists()
    assert "novy" in (b / "before-restore" / "config.json").read_text()
    assert sqlite3.connect(b / "history.db").execute("SELECT count(*) FROM samples").fetchone() == (5,)
    assert (b / "restore" / "zigbee2mqtt" / "sub" / "database.db").read_text() == "y"
    open_db.close()


def test_interrupted_restore_goes_on(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    fill(a, "stary", 1).close()
    b.mkdir()
    prepare(b, "1.0.0", PW, create(a, "0.1.120", PW, {}))
    (b / "before-restore").mkdir()
    pend = b / "restore-pending"
    for m in ("started", "cleared"):
        (pend / m).touch()
    (pend / "data" / "config.json").rename(b / "config.json")  # power cut here
    assert apply_pending(b)
    assert "stary" in (b / "config.json").read_text() and "stary" in (b / "auth.json").read_text()
    (b / "restore-pending.tmp").mkdir()  # an unfinished preparation is not applied
    assert not apply_pending(b)


def test_nonsense(tmp_path):
    with pytest.raises(BackupError, match="8 znaků"):
        create(tmp_path, "1", "krátké", {})
    for x in (b"", b"PK", backup.MAGIC, b"x" * 500):
        with pytest.raises(BackupError, match="není záloha"):
            prepare(tmp_path, "1", PW, x)
    with pytest.raises(BackupError, match="chybí nastavení"):
        prepare(tmp_path, "1", PW, create(tmp_path, "1", PW, {}))
    evil = zipped({"../../x": "y"})
    with pytest.raises(BackupError):
        plugin_zip(base64.b64encode(evil).decode())
    for x in (None, "%%%", base64.b64encode(b"nic").decode()):
        with pytest.raises(BackupError):
            plugin_zip(x)
    (tmp_path / "config.json").write_text("{}")
    with pytest.raises(BackupError, match="neplatný název"):
        prepare(tmp_path, "1", PW, create(tmp_path, "1", PW, {"zigbee2mqtt": evil}))
    assert not (tmp_path / "restore-pending").exists() and not (tmp_path / "restore-pending.tmp").exists()
