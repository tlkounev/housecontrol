"""Commands by voice on external displays: what the page's voice.js understood is carried out, within the tiles of the display."""
import pytest
from fastapi.testclient import TestClient

from app import main, panel_voice

pytestmark = pytest.mark.anyio
CAN = {"d_hood": ["on", "off", "speed"], "d_sp": ["play", "pause", "volume", "station"], "d_sauna": ["on", "off"], "d_aw": ["open", "close", "position"]}
STATE = {
    "rooms": [{"id": "r", "name": "Obývák", "ac": "a", "heater": None, "target": 21}, {"id": "n", "name": "Chodba", "ac": None, "heater": None}],
    "light_tiles": [{"id": "l", "name": "Lustr", "brightness": 50}, {"id": "k", "name": "Kuchyň", "brightness": None}],
    "tvs": [{"id": "t", "name": "Televize", "on": True}], "vacuums": [{"id": "v", "name": "Robot"}],
    "doors": [{"id": "g", "kind": "gate", "name": "Brána"}, {"id": "z", "kind": "lock", "name": "Zámek"}], "scenes": [{"id": "s", "name": "Dobrou noc"}],
    "things": [{"id": i, "kind": k, "name": n, "device": "d_" + i, "can": CAN["d_" + i], **x} for i, k, n, x in (
        ("hood", "hood", "Digestoř", {}), ("sp", "speaker", "Rádio", {"volume": 20}), ("sauna", "sauna", "Sauna", {}), ("aw", "awning", "Markýza", {}))],
    "stations": [{"id": "jazz", "name": "Jazz"}],
}
ALL = ["room:r", "room:n", "light:l", "light:k", "tv:t", "vacuum:v", "gate:g", "lock:z", "scene:s", "thing:hood", "thing:sp", "thing:sauna", "thing:aw",
       "outdoor", "light:gone"]


async def said(text, tiles=ALL, doors=True):
    sent = []

    def to(kind):
        async def go(*a):
            sent.append((kind, *a))
        return go
    house = panel_voice.items(STATE, tiles, doors)
    got = panel_voice.parse([text], "cs", house)
    for c in got.get("do", []):
        await panel_voice.run(c, STATE, house, {k: to(k) for k in ("room", "light", "tv", "scene", "thing", "vacuum", "gate", "lock")})
    return sent or got.get("no") or [x["k"] for x in got["ask"]]


@pytest.mark.parametrize("text, want", [
    ("Zhasni lustr", ("light", "l", {"on": False})), ("Nastav lustr na 30 procent", ("light", "l", {"brightness": 30})),
    ("Přidej světlo lustr", ("light", "l", {"brightness": 70})), ("Nastav obývák na 23 stupňů", ("room", "r", {"target": 23})),
    ("Vypni topení v obýváku", ("room", "r", {"power": False})), ("Vypni televizi", ("tv", "t", {"key": "power"})),
    ("Zavři bránu", ("gate", "g", "close")), ("Zamkni", ("lock", "z", "lock")), ("Zamkni zámek", ("lock", "z", "lock")), ("Dobrou noc", ("scene", "s", None)),
    ("Vysaj", ("vacuum", "v", "start")), ("Zesil rádio", ("thing", "sp", "volume", 30)), ("Pusť jazz", ("thing", "sp", "station", "jazz")),
    ("Vypni rádio", ("thing", "sp", "pause", None)), ("Digestoř na 60 procent", ("thing", "hood", "speed", 60)),
    ("Markýza na 40 procent", ("thing", "aw", "position", 40)), ("Otevři bránu", "locked"), ("Odemkni zámek", "locked"), ("Zapni saunu", "locked"),
    ("Vypni saunu", ("thing", "sauna", "off", None)), ("Blabla", "what")])
async def test_sentences(text, want):
    assert await said(text) == ([want] if isinstance(want, tuple) else want)


async def test_only_what_is_on_the_display():
    assert await said("Zhasni lustr", ["tv:t"]) == "what" and await said("Zavři bránu", doors=False) == "what"
    house = panel_voice.items(STATE, ALL, True)
    for cmd in ({"k": "gate:g", "act": "open"}, {"k": "lock:z", "act": "unlock"}, {"k": "thing:sauna", "act": "on"}, {"k": "light:x", "act": "on"}, None, "x",
                {"k": "room:r", "act": "set", "v": "x"}, {"k": "room:r", "act": "set", "v": {}}):
        with pytest.raises((LookupError, ValueError)):
            await panel_voice.run(cmd, STATE, house, {})


def test_through_the_page(monkeypatch):
    sent = []

    async def light(tid, body):
        sent.append((tid, body))
    monkeypatch.setitem(main.store.data, "panels", {})
    monkeypatch.setattr(main.store, "save", lambda: None)
    monkeypatch.setattr(main, "light_tile_control", light)
    monkeypatch.setattr(main.widgets, "load", lambda user, admin: main.widgets.__dict__.update(s={**STATE, "ui": {}}, user=user) or STATE)
    monkeypatch.setattr(main.panels, "view", lambda pid, p, room="": {"html": "", "v": "", "room": room})
    code, token = main.panels.code(None, "10.0.0.8")
    pid = main.panels.add({"code": code, "name": "Chodba", "tiles": ["light:l", "light:k"], "voice": True})
    main.panels.all[pid]["lang"] = "cs"
    web = TestClient(main.app, cookies={main.panels_mod.COOKIE: token}, headers={"X-Housecontrol": "panel"})

    def do(**x):
        return web.post("/panel/view", json={"do": x}).json()
    assert do(say=["Zhasni lustr"])["heard"] == {"text": "Zhasni lustr", "done": [{"name": "Lustr", "word": "Vypnout", "error": None}]}
    assert sent == [("l", {"on": False})]
    assert do(say=["Otevři bránu"])["heard"]["no"] == "what" and do(say="x")["heard"]["no"] == "what" and do(say=[1, None])["heard"]["no"] == "what"
    assert do(cmd={"k": "light:k", "act": "set", "v": 40})["heard"]["done"][0]["word"] == "40 %" and len(sent) == 2
    assert do(cmd={"k": "light:k"})["failed"] and do(cmd="x")["failed"] and do(cmd={"k": "gate:g", "act": "close"})["heard"]["done"][0]["error"]
    main.panels.edit(pid, {"name": "Chodba", "tiles": ["light:l"]})  # an older page does not turn it off
    assert main.panels.public()[0]["voice"] is True
    main.panels.edit(pid, {"name": "Chodba", "tiles": ["light:l"], "voice": False})
    assert do(say=["Zhasni lustr"])["failed"] and len(sent) == 2
