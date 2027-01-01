"""Own looks of the web UI: what is accepted, who may make them, their pictures, backup and widgets."""
import json

import pytest
from fastapi.testclient import TestClient

from app import backup, looks, main
from app.widgets import Paint, Widgets

COLORS = {"bg": "#101A44", "bg2": None, "card": "#5d6899", "fg": "#ffffff", "acc": "#2f6fe0"}
LOOK = {"name": "Sunset", "base": "oneui", "light": COLORS, "dark": {**COLORS, "card": "#102030"}, "radius": 12, "opacity": 40}
JPG = b"\xff\xd8\xff\xe0picture"


def test_only_numbers_and_colours(tmp_path):
    x = looks.clean({**LOOK, "evil": 1, "css": " .tile{opacity:.9} "}, tmp_path)
    assert x["light"]["bg"] == "#101a44" and x["blur"] == 0 and x["title"] is None and "evil" not in x and x["css"] == ".tile{opacity:.9}"
    for bad in ({"name": " "}, {"base": "evil"}, {"scheme": "x"}, {"radius": 99}, {"opacity": True}, {"light": {**COLORS, "bg": "red;}"}}, {"dark": None},
                {"photo": "../auth.json"}, {"photo": "0" * 24 + ".jpg"}, {"font": "Comic"}, {"css": "a{background:url (//evil)}"}, {"css": "@import 'x';"},
                {"css": "</style><script>"}, {"css": "a{b:\\75rl(x)}"}, {"css": "a{"}, {"css": "x" * 30000}):
        with pytest.raises(looks.LookError):
            looks.clean({**LOOK, **bad}, tmp_path)


@pytest.fixture
def house(monkeypatch, tmp_path):
    s = main.store.data
    for k, v in {"looks": [], "skins": {"anna": "mat"}}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    monkeypatch.setattr(main, "LOOKS", tmp_path / "looks")
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    yield s, TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_from_making_to_deleting(house):
    s, c = house
    assert c.post("/api/looks/photo", content=b"GIF89a").status_code == 400
    photo = c.post("/api/looks/photo", content=JPG).json()["photo"]
    assert c.get(f"/api/looks/photo/{photo}").content == JPG and c.get("/api/looks/photo/auth.json").status_code == 404
    lid = c.post("/api/looks", json={**LOOK, "photo": photo}).json()["id"]
    s["skins"]["anna"] = lid
    assert main.user_ui("anna")["skin"] == lid
    f = c.get(f"/api/looks/{lid}/file")
    assert 'filename="sunset.hclook"' in f.headers["content-disposition"] and json.loads(f.content)["picture"] and photo not in f.text
    assert c.put(f"/api/looks/{lid}", json={**LOOK, "name": "Evening", "photo": None}).json()["looks"][0]["name"] == "Evening"
    assert c.put("/api/looks/my_00000000", json=LOOK).status_code == 404
    c.delete(f"/api/looks/{lid}")
    assert s["skins"]["anna"] == "oneui" and main.my_looks() == [] and main.known_skin(lid) == main.SKIN


def test_only_for_administrators():
    for r in main.app.routes:
        if r.path.startswith("/api/looks") and r.path != "/api/looks/photo/{name}":
            assert main.admin in [d.dependency for d in r.dependencies], r.path


def test_unused_pictures_go_away(tmp_path, monkeypatch):
    a, b = looks.save_photo(JPG, tmp_path), looks.save_photo(JPG, tmp_path)
    looks.tidy([{"photo": a}], tmp_path)
    assert (tmp_path / b).exists()  # somebody may be just making a look with it
    monkeypatch.setattr(looks, "UNSAVED", -1)
    looks.tidy([{"photo": a}], tmp_path)
    assert [f.name for f in tmp_path.iterdir()] == [a]


def test_backup_has_the_pictures(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "plugins").mkdir(parents=True)
    b.mkdir()
    (a / "config.json").write_text('{"rooms": []}')
    name = looks.save_photo(JPG, a / "looks")
    (a / "looks" / "notes.txt").write_text("x")
    backup.prepare(b, "1.0.0", "password1", backup.create(a, "1.0.0", "password1", {}))
    backup.apply_pending(b)
    assert [f.name for f in (b / "looks").iterdir()] == [name] and (b / "looks" / name).read_bytes() == JPG


def test_widgets_have_the_look(tmp_path):
    look = {"id": "my_12345678", **looks.clean({**LOOK, "scheme": "dark", "font": "outfit"}, tmp_path)}
    w = Widgets(None, lambda u, a: {"ui": {"skin": look["id"]}, "looks": [look]}, {}, None, lambda u: "admin")
    w.load("me", True)
    assert w.look() == ("oneui", look) and w.font() == "outfit"
    p = Paint(100, 100, "oneui", True, look=look)
    p.box(0, 0, 100, 100)
    assert p.ops[0][5] == 12 and p.ops[0][6] == "#66102030"
    w.s["looks"] = []  # deleted meanwhile
    assert w.look() == (look["id"], None) and w.font() == ""
