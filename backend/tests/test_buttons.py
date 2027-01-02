"""Buttons: how a press is counted, what it does, what undoes it, holding, one remote for one thing, buttons of older versions."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import buttons, main, presses, things


def remote(native=("click",), i="r", key="main"):
    return {"id": i, "plugin": "p", "kind": "remote", "name": "Remote", "config": {}, "info": {"keys": [{"id": key, "native": list(native)}]}}


class Store:
    def __init__(self, **data):
        self.data = data

    def save(self):
        pass


def play(presses_, *bound, native=("click",), do=None, back=(), whole=None, views=None, gap=0.05, wait=0.6, key="main"):
    """What happens after the presses: [(kind, id, set)], old names for lights"""
    out, lights = [], []
    s = Store(remote_for={"r": whole} if whole else {})
    d = remote(native, key=key)

    async def done(kind, i, x):
        out.append((kind, x))
        v = (views or {}).get(f"{kind}:{i}")
        if v is not None and "on" in x:
            v["on"] = x["on"]

    async def move(i, way):
        out.append(("move", way))
    kinds = ("light", "tv", "thing", "gate", "scene", "room")
    b = buttons.Buttons(s, lambda i: d, lambda kind, i: (views or {}).get(f"{kind}:{i}", {"name": i, "device": "x", "kind": "x"}),
                        {k: lambda i, x, k=k: done(k, i, x) for k in kinds}, lambda did, name: lights.append(name), move)
    for g in bound:
        b.put("r", key, g, do or [{"k": "scene:" + g, "set": {"g": g}}], list(back))

    async def go():
        for g in presses_:
            if isinstance(g, (int, float)):
                await asyncio.sleep(g)
            else:
                b.press("r", key, g)
                await asyncio.sleep(gap)
        await asyncio.sleep(wait)
        for t in b.jobs:
            t.cancel()
    asyncio.run(go())
    return out, lights


def test_presses_are_counted_only_where_it_is_used(monkeypatch):
    monkeypatch.setattr(buttons, "AGAIN", 0.1)
    said = lambda *a, **k: [x["g"] for _, x in play(*a, wait=0.15, gap=0.01, **k)[0]]  # noqa: E731
    assert said(["click"], "click") == ["click"] and said(["click", "click"], "click") == ["click", "click"]
    assert said(["click", "click"], "click", "double") == ["double"] and said(["click", 0.15, "click"], "click", "double") == ["click", "click"]
    assert said(["click"] * 3, "click", "double", "triple") == ["triple"] and said(["click"] * 2, "click", "triple") == []
    assert said(["click"] * 4, "click", "double") == ["double", "double"]
    # one that knows it itself is never counted
    assert said(["double"], "click", "double", native=("click", "double")) == ["double"]
    assert said(["click", "click"], "click", "double", native=("click", "double")) == ["click", "click"]
    assert said(["click", "hold"], "click", "double", "hold", native=("click", "hold")) == ["click", "hold"]
    # not set: lights of the remote, by the names they know
    assert play(["click", "double", "hold", "release"], native=("click", "double", "hold", "release"))[1] == ["one", "two", "long", "release"]
    assert play(["click", "hold", "release"], native=("click", "hold", "release"), key="up")[1] == ["up", "up_hold", "release"]


def test_the_same_press_undoes_it():
    light = {"name": "l", "on": False}
    do, back = [{"k": "light:l", "set": {"on": True}}], [{"k": "light:l", "set": {"on": False}}]
    got = play(["click"] * 3, "click", do=do, back=back, views={"light:l": light})[0]
    assert [x["on"] for _, x in got] == [True, False, True]
    light["on"] = True  # turned on by somebody else meanwhile
    assert play(["click"], "click", do=do, back=back, views={"light:l": light})[0] == [("light", {"on": False})]
    # nobody knows the state of a scene: they alternate
    got = play(["click"] * 3, "click", do=[{"k": "scene:a", "set": {}}], back=[{"k": "light:l", "set": {"on": False}}], views={"light:l": light})[0]
    assert [k for k, _ in got] == ["scene", "light", "scene"]


def test_held(monkeypatch):
    monkeypatch.setattr(buttons, "REPEAT", 0.05)
    lamp = {"name": "l", "on": True, "can": {"brightness": True, "temp": False}}
    views = {"light:l": lamp, "tv:t": {"name": "t"}}
    louder, brighter = {"k": "tv:t", "set": {"key": "vol_up"}}, {"k": "light:l", "set": {"by": ["brightness", 10]}}
    native = ("click", "hold", "release")
    got = play(["hold", 0.2, "release"], "hold", do=[louder], native=native, views=views, wait=0.2)[0]
    assert 3 <= len(got) <= 7 and set(k for k, _ in got) == {"tv"}
    assert play(["hold", 0.1, "release"], "hold", do=[brighter], native=native, views=views, wait=0.1)[0] == [("move", 1), ("move", 0)]
    assert len(play(["hold"], "hold", do=[louder], native=("click", "hold"), views=views, wait=0.3)[0]) == 1  # no release: only once
    monkeypatch.setattr(buttons, "LONGEST", 0.15)
    assert 2 <= len(play(["hold"], "hold", do=[louder], native=native, views=views, wait=0.5)[0]) <= 4  # the release was lost


def test_what_already_holds():
    h = lambda k, want, **v: buttons.holds({"k": k, "set": want}, {"name": "x", "kind": "x", **v})  # noqa: E731
    assert h("gate:g", {"action": "open"}, state="opening") and h("gate:g", {"action": "open"}, state="closed") is False
    assert h("gate:g", {"action": "open"}, state=None) is None and h("lock:l", {"action": "unlock"}, locked=True) is False
    assert h("thing:t", {"do": [["start", None]]}, state="running") and h("thing:t", {"do": [["start", "x"]]}, state="idle") is False
    assert h("thing:t", {"do": [["open", None]]}, state="open", position=100) and h("thing:t", {"do": [["open", None]]}, position=40) is False
    assert h("thing:t", {"do": [["volume", 20], ["play", None]]}, state="paused") is False and h("vacuum:v", {"action": "start"}, state="cleaning")
    assert h("room:r", {"mode": "heat", "target": 21}, mode="off") is False and h("tv:t", {"key": "mute"}, on=True) is None


def test_a_remote_for_one_thing():
    tv = {"name": "TV", "on": False}
    assert play(["click"], key="up", whole="tv:t", views={"tv:t": tv})[0] == [("tv", {"key": "vol_up"})]
    assert [x for _, x in play(["click", "click"], key="power", whole="tv:t", views={"tv:t": tv})[0]] == [{"on": True}, {"on": False}]
    music = {"name": "S", "device": "d", "kind": "speaker", "can": ["play", "pause", "volume", "next"], "state": "playing", "volume": 30}
    assert play(["click"], key="main", whole="thing:s", views={"thing:s": music})[0] == [("thing", {"do": [["pause", None]]})]
    assert play(["click"], key="turn_left", whole="thing:s", views={"thing:s": music})[0] == [("thing", {"by": ["volume", -5]})]
    blind = {"name": "B", "device": "d", "kind": "shade", "can": ["open", "close", "stop"], "state": "opening", "position": 40}
    assert play(["click"], key="up", whole="thing:b", views={"thing:b": blind})[0] == [("thing", {"do": [["stop", None]]})]
    # its own setting of a key goes first
    assert play(["click"], "click", key="up", whole="tv:t", views={"tv:t": tv})[0][0][0] == "scene"
    oven = {"name": "O", "device": "d", "kind": "oven", "can": ["start", "off"], "state": "off"}
    assert buttons.whole("thing:o", oven, "power", "click") is None


def test_keys():
    assert [k["id"] for k in presses.keys({"info": {"buttons": ["one", "two", "long"]}})] == ["main"]
    assert presses.keys({"info": {"buttons": ["on", "up"]}})[1] == {"id": "up", "native": ["click", "hold", "release"]}
    assert presses.clean_keys([{"id": "1", "gestures": ["click", "evil"]}, {"id": "2", "gestures": ["release"]}, {"id": 3}, "x"]) == [
        {"id": "1", "native": ["click"]}]


@pytest.fixture
def house(monkeypatch):
    s = main.store.data
    dev = lambda i, kind, **x: {"id": i, "plugin": "p", "kind": kind, "name": i, "config": {}, "info": {"can": list(things.ACTIONS.get(kind, ()))}, **x}  # noqa: E731, E501
    tile = lambda i, kind, **x: {"id": i, "kind": kind, "name": i, "device": "d_" + i, **x}  # noqa: E731
    for k, v in {"devices": [remote(("click", "hold", "release")), dev("g", "gate", tile=True), dev("tv", "tv"), *(dev("d_" + k, k) for k in
                                                                                                                  ("washer", "oven", "mower", "speaker"))],
                 "things": [tile(k, k) for k in ("washer", "oven", "mower", "speaker")], "rooms": [], "light_tiles": [], "scenes": [], "buttons": [],
                 "remote_for": {}, "offs": {}}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    monkeypatch.setattr(main.sink, "things", {
        "d_washer": {"online": True, "state": "idle", "programs": [{"value": "40", "name": "Cotton"}]}, "d_oven": {"online": True, "state": "off"},
        "d_mower": {"online": True, "state": "docked", "zones": [{"value": "a", "name": "A"}, {"value": "b", "name": "B"}]},
        "d_speaker": {"online": True, "state": "playing", "volume": 30}})
    sent = []

    async def set_thing(d, action, value):
        sent.append((d["id"], action, value))

    async def set_door(d, action):
        sent.append((d["id"], action))

    async def tv_key(d, key, how):
        sent.append((d["id"], key))
    monkeypatch.setattr(main.plugins, "set_thing", set_thing)
    monkeypatch.setattr(main.plugins, "set_door", set_door)
    monkeypatch.setattr(main.plugins, "tv_key", tv_key)
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    yield s, TestClient(main.app), sent
    main.app.dependency_overrides.clear()


def put(c, do, back=(), gesture="click"):
    return c.post("/api/buttons/r", json={"key": "main", "gesture": gesture, "do": do, "back": list(back)})


def run(c):
    r = c.post("/api/buttons/r/try", json={"key": "main", "gesture": "click"})
    assert r.status_code == 200 and r.json()["failed"] == [], r.text


def test_a_program_zones_a_gate_and_a_television(house):
    s, c, sent = house
    step = lambda k, *do, **x: {"k": "thing:" + k, "set": {"do": [list(a) for a in do], **x}}  # noqa: E731
    assert put(c, [step("washer", ("start", "40")), step("mower", ("start", ["b"])), {"k": "gate:g", "set": {"action": "open"}},
                   {"k": "tv:tv", "set": {"key": "vol_up"}}, {"k": "thing:speaker", "set": {"by": ["volume", 5]}}]).status_code == 200
    run(c)
    assert sorted(sent, key=str) == sorted([("d_washer", "start", "40"), ("d_mower", "start", ["b"]), ("g", "open"), ("tv", "vol_up"),
                                            ("d_speaker", "volume", 35)], key=str)
    assert put(c, [step("washer", ("start", "95"))]).status_code == 200  # the machine does not offer it now
    assert c.post("/api/buttons/r/try", json={"key": "main", "gesture": "click"}).json()["failed"]
    for bad in ([step("oven", ("start", 180))], [step("oven", ("start", 180), minutes=9999)], [{"k": "gate:g", "set": {"action": "explode"}}],
                [{"k": "tv:tv", "set": {"key": "x"}}], [{"k": "thing:washer", "set": {"by": ["start", 1]}}], [{"k": "thing:nobody", "set": {}}],
                [step("washer", ("start", ["40"]))], [step("mower", ("start", "a"))], "x"):
        assert put(c, bad).status_code == 400, bad
    assert c.post("/api/buttons/r", json={"key": "nokey", "gesture": "click", "do": []}).status_code == 400
    assert put(c, []).json()["buttons"] == []


def test_an_oven_turns_off_by_itself(house, monkeypatch):
    s, c, sent = house
    assert put(c, [{"k": "thing:oven", "set": {"do": [["start", 180]], "minutes": 30}}]).status_code == 200
    run(c)
    assert sent == [("d_oven", "start", 180)] and 1790 < s["offs"]["oven"] - time.time() <= 1800
    tick = lambda: asyncio.run(main.buttons.tick())  # noqa: E731
    tick()
    assert "oven" in s["offs"]  # it has not reported that it is on yet
    main.sink.things["d_oven"]["state"] = "heating"
    tick()
    s["offs"]["oven"] = time.time() - 1
    tick()
    assert sent[-1] == ("d_oven", "off", None) and s["offs"] == {}
    main.sink.things["d_oven"]["state"] = "heating"
    run(c)
    tick()
    main.sink.things["d_oven"]["state"] = "off"  # by hand
    tick()
    assert s["offs"] == {} and len(sent) == 3


def test_older_settings_become_buttons(house):
    s, c, sent = house
    s["scenes"].append({"id": "sc", "name": "Film", "steps": [], "button": {"remote": "r", "button": "two"}})
    s["scenes"].append({"id": "sd", "name": "Night", "steps": [], "button": None})
    s["things"].append({"id": "bell", "kind": "doorbell", "name": "Bell", "device": None, "button": {"remote": "r", "button": "long"}})
    s["devices"][1]["buttons"] = [{"remote": "r", "button": "one", "action": "toggle"}]
    assert main.buttons.convert() and not main.buttons.convert()
    got = {(b["key"], b["gesture"]): (b["do"], b["back"]) for b in s["buttons"]}
    assert got == {("main", "double"): ([{"k": "scene:sc", "set": {}}], []), ("main", "hold"): ([{"k": "ring:bell", "set": {}}], []),
                   ("main", "click"): ([{"k": "gate:g", "set": {"action": "open"}}], [{"k": "gate:g", "set": {"action": "close"}}])}
    assert "button" not in s["scenes"][0] and "buttons" not in s["devices"][1]
    assert c.delete("/api/scenes/sc").status_code == 200 and len(s["buttons"]) == 2


def test_the_whole_remote(house):
    s, c, sent = house
    s["light_tiles"].append({"id": "lt", "name": "L", "lights": [], "remotes": []})
    who = lambda: c.get("/api/buttons").json()["remotes"][0]["whole"]  # noqa: E731
    assert who() is None
    assert c.put("/api/buttons/r", json={"whole": "light:lt"}).status_code == 200 and who() == "light:lt" and s["light_tiles"][0]["remotes"] == ["r"]
    assert c.put("/api/buttons/r", json={"whole": "tv:tv"}).status_code == 200 and who() == "tv:tv" and s["light_tiles"][0]["remotes"] == []
    for bad in ("thing:oven", "gate:g", "thing:nobody", "scene:x"):
        assert c.put("/api/buttons/r", json={"whole": bad}).status_code == 400
    assert c.put("/api/buttons/r", json={"whole": None}).status_code == 200 and who() is None
    assert c.put("/api/buttons/tv", json={"whole": None}).status_code == 404
