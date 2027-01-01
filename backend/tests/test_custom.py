"""Tiles described by plugins: what an author may write, and the example plugin against a simulated controller."""
import asyncio
import http.server
import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from fastapi.testclient import TestClient

from app import custom, i18n, main, notify, rules, scenes, things
from app.plugin_devices import PluginDevices
from app.plugins import PluginError, Plugins, parse_manifest
from app.registry import Registry
from app.store import Store
from app.widgets import Widgets

SOURCE = (Path(__file__).parents[2] / "plugins/examples/aquarium.js").read_text(encoding="utf-8")
KIND = "x.aquarium.aquarium"
LIGHT = {"id": "a", "name": "A", "values": {"on": {"name": "On", "type": "bool"}, "t": {"name": "T", "type": "number", "unit": "°C", "digits": 1}},
         "actions": {"on": {"name": "On", "type": "switch", "value": "on"}}}


@pytest.fixture(autouse=True)
def clean():
    yield
    custom.installed([])
    notify.plugin_props()


def tile(**x):
    return {**json.loads(json.dumps(LIGHT)), **x}


def test_little_is_enough():
    t = custom.parse("p", [tile()])[0]
    assert t["kind"] == "x.p.a" and t["icon"] == "shapes" and t["tile"] == {"main": "t", "small": None, "tap": "on", "chip": "on"}
    assert t["color"] == [{"when": "on", "is": True, "color": "light"}]
    assert t["window"] == [{"show": "big", "value": "t"}, {"show": "switch", "action": "on"}]


@pytest.mark.parametrize("bad, where", [
    ({"id": "A b"}, "tiles[0].id"), ({"id": "mqtt"}, "tiles[0].id"), ({"name": ""}, "tiles[0].name"), ({"icon": "nothing"}, "tiles[0].icon"),
    ({"icon": ["M0 0<script>"]}, "tiles[0].icon"), ({"icon": ["L1 1"]}, "tiles[0].icon"), ({"icon": ["M1 1L2"]}, "tiles[0].icon"),
    ({"values": {}}, "tiles[0].values"), ({"values": {"a": {"name": "A", "type": "html"}}}, "tiles[0].values.a"),
    ({"values": {"a": {"name": "A", "type": "number", "min": 5, "max": 1}}, "actions": {}}, "tiles[0].values.a"),
    ({"values": {"a": {"name": "A", "type": "choice", "options": {"a,b": "A"}}}, "actions": {}}, "tiles[0].values.a.options"),
    ({"actions": {"x": {"name": "X", "type": "switch", "value": "t"}}}, "tiles[0].actions.x.value"),
    ({"actions": {"x": {"name": "X", "type": "number", "value": "t", "min": 0}}}, "tiles[0].actions.x"),
    ({"tile": {"main": "on"}}, "tiles[0].tile.main"), ({"tile": {"chip": "none"}}, "tiles[0].tile.chip"), ({"tile": {"tap": "t"}}, "tiles[0].tile.tap"),
    ({"color": [{"when": "t", "color": "red"}]}, "tiles[0].color"), ({"color": [{"when": "on", "is": True, "color": "#fff"}]}, "tiles[0].color"),
    ({"window": [{"show": "slider", "action": "on"}]}, "tiles[0].window[0]"), ({"window": [{"show": "chart", "value": "t"}]}, "tiles[0].window[0]"),
    ({"window": [{"show": "values", "of": [["on"]]}]}, "tiles"), ({"poll": 1}, "tiles[0].poll")])
def test_mistakes_are_named(bad, where):
    with pytest.raises(custom.Bad) as e:
        custom.parse("p", [tile(**bad)])
    assert str(e.value) == where


def test_names_of_other_functions_are_taken():
    with pytest.raises(PluginError, match="tiles"):
        parse_manifest(SOURCE.replace('"id": "aquarium",\n      "name"', '"id": "plug",\n      "name"'))


def test_icons_for_widgets():
    assert custom.absolute("m1 1h2v2l-1 1z") == "M1 1L3 1L3 3L2 4Z"
    assert custom.absolute("M0 0c1 0 2 1 2 2s1 2 2 2") == "M0 0C1 0 2 1 2 2C2 3 3 4 4 4"
    half = custom.absolute("M10 10a5 5 0 0 1 10 0")
    assert half.startswith("M10 10C10 7.239 12.239 5 15 5C17.761 5 20 7.239 20 10")


class Aquarium:
    def __init__(self):
        self.s = {"water": 25.3, "ph": 7.1, "goal": 25, "light": 1, "pump": 60, "program": "day", "filter": 1, "fed": int(time.time())}
        self.asked, fake = [], self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                u = urlsplit(self.path)
                fake.asked.append(self.path)
                for k, v in parse_qsl(u.query):
                    if k in fake.s:
                        fake.s[k] = v if k == "program" else float(v)
                data = json.dumps(fake.s).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def aquarium(monkeypatch):
    a, real = Aquarium(), Plugins.request

    async def request(self, pid, arg):
        port = a.srv.server_address[1]
        self.manifests[pid]["device_ports"] = [port]
        return await real(self, pid, {**arg, "url": arg["url"].replace("10.0.0.50", f"10.0.0.50:{port}")})

    async def resolve(host, port, local):
        return "127.0.0.1"
    monkeypatch.setattr(Plugins, "request", request)
    monkeypatch.setattr(Plugins, "_resolve", staticmethod(resolve))
    yield a
    a.srv.shutdown()


def test_from_the_plugin_to_the_tile(tmp_path, aquarium):
    async def go():
        store = Store(tmp_path / "c.json")
        sink = PluginDevices(store, Registry())
        p = Plugins(store, tmp_path, "http://127.0.0.1:1/c.json", sink, None)
        try:
            await p.install(SOURCE, "upload")
            tried = await p.test("aquarium", {"host": "10.0.0.50"}, None, KIND)
            assert tried["values"]["water"] == 25.3 and tried["values"]["light"] is True
            d = p.save_device("aquarium", KIND, "Fish", {"host": "10.0.0.50", "salt": "yes"})
            assert d["config"]["salt"] == "yes" and "drain" in d["info"]["can"]
            await p._ask_thing(d)
            t = {"id": "t", "kind": KIND, "name": "Fish", "device": d["id"]}
            x = things.view(t, d, sink.things[d["id"]], 0)
            assert x["online"] and x["values"]["program"] == "day" and x["values"]["filter"] is True
            assert x["values"]["fed"] == aquarium.s["fed"]
            await p.set_thing(d, "pump", things.command(KIND, d["info"]["can"], "pump", 80))
            await p.set_thing(d, "light", things.command(KIND, d["info"]["can"], "light", False))
            assert aquarium.asked[-2:] == ["/set?pump=80", "/set?light=0"]
            v = sink.things[d["id"]]["values"]
            assert v["pump"] == 80 and v["light"] is False
            aquarium.srv.shutdown()
            aquarium.srv.server_close()
            await p._ask_thing(d)
            assert sink.things[d["id"]]["online"] is False
            await p.remove("aquarium")
            assert KIND not in custom.kinds and not any(k.startswith("x.") for k in notify.PROPS)
        finally:
            await p.close()
    asyncio.run(go())


@pytest.fixture
def house(monkeypatch):
    m = parse_manifest(SOURCE)
    monkeypatch.setitem(main.plugins.manifests, "aquarium", m)
    main.plugins.tiles_changed()
    s = main.store.data
    for k, v in {"things": [{"id": "t", "kind": KIND, "name": "Fish", "device": "d"}], "rooms": [], "sensor_tiles": [], "layouts": {}, "panels": {},
                 "devices": [{"id": "d", "plugin": "aquarium", "kind": KIND, "name": "Fish", "config": {"host": "h"},
                              "info": {"can": list(things.actions(KIND))}}]}.items():
        monkeypatch.setitem(s, k, v)
    monkeypatch.setattr(main.store, "save", lambda: None)
    monkeypatch.setattr(main.sink, "things", {})
    main.sink.thing_state("d", {"online": True, **things.clean(KIND, {"water": 31, "ph": 7.1, "light": True, "program": "day", "filter": True, "goal": 25, "evil": 1})})
    main.app.dependency_overrides |= {main.admin: lambda: "me", main.auth: lambda: "me"}
    yield s, TestClient(main.app)
    main.app.dependency_overrides.clear()
    main.plugins.manifests.pop("aquarium", None)


def test_api_and_languages(house, monkeypatch):
    s, c = house
    x = main.thing_views()[0]
    assert x["values"]["water"] == 31 and "evil" not in x["values"]
    assert main.thing_charts() == {"d": {"water": 31.0}}
    assert set(c.get("/api/things/t/log").json()) == {"water"}
    sent = []

    async def told(self, d, action, value):
        sent.append((action, value))
    monkeypatch.setattr(Plugins, "set_thing", told)
    for action, value, code in (("goal", 99, 400), ("light", 1, 400), ("program", "party", 400), ("program", ["day"], 400), ("explode", None, 400),
                                ("program", "night", 200), ("feed", None, 200), ("light", False, 200)):
        assert c.post("/api/things/t/control", json={"action": action, "value": value}).status_code == code, action
    assert sent == [("program", "night"), ("feed", None), ("light", False)]
    for lang, water, yes in (("cs", "Voda", "Zapnuto"), ("en", "Water", "On")):
        token = i18n.LANG.set(lang)
        k = main.tile_kinds()[KIND]
        assert k["values"]["water"]["name"] == water and k["values"]["light"]["on"] == yes and k["window"][0] == {"show": "big", "value": "water"}
        i18n.LANG.reset(token)
    # the plugin is gone: the tile stays as a prepared one and can still be renamed or deleted
    main.plugins.manifests.pop("aquarium")
    main.plugins.tiles_changed()
    s["devices"].clear()
    s["things"][0]["device"] = None
    assert c.put("/api/things/t", json={"name": "Fish 2", "device": None}).status_code == 200 and main.thing_views()[0]["name"] == "Fish 2"
    assert c.post("/api/things", json={"kind": KIND, "name": "Another"}).status_code == 400


def test_scenes_automations_notifications(house):
    find = lambda kind, i: main.thing_views()[0]  # noqa: E731
    do = lambda *a: [{"k": "thing:t", "set": {"do": [list(x) for x in a]}}]  # noqa: E731
    assert scenes.steps(do(("light", False), ("pump", 20), ("feed", None)), find)[0]["set"]["do"] == [["light", False], ["pump", 20], ["feed", None]]
    for bad in (("drain", None), ("light", 1), ("pump", 500)):  # changing the water asks first, so nothing does it by itself
        with pytest.raises(ValueError):
            scenes.steps(do(bad), find)
        with pytest.raises(ValueError):
            rules._steps(do(bad), find)
    p = notify.thing_facts(main.thing_views()[0])
    assert p[f"{KIND}.water"] == 31 and p[f"{KIND}.program=day"] is True and p[f"{KIND}.program=night"] is False and p["error"] is False
    assert notify.show(f"{KIND}.light", True) == "On" and notify.show(f"{KIND}.water", 31) == "31 °C"
    rule = {"subject": "thing:t", "prop": f"{KIND}.water", "op": "above", "value": 30}
    assert notify.validate({"rules": [rule]})["rules"][0]["prop"] == rule["prop"]


def test_widget(house):
    sent = []

    async def go(i, cmd):
        sent.append((i, cmd))
    s = {"things": main.thing_views(), "ui": {}}
    w = Widgets(main.store, lambda u, a: s, {"thing": go}, None, lambda u: "admin")
    w.load("me", True)
    token = i18n.LANG.set("cs")
    x = w.item("thing:t")
    i18n.LANG.reset(token)
    assert x["air"] == ("31,0", "°C", "Den") and x["on"] == "bad" and x["icon"] == KIND and x["can"]
    asyncio.run(w.act("me", True, {"k": "thing:t", "a": "toggle"}))
    assert sent == [("t", ("light", False))]
