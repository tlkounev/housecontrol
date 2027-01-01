"""Displays on a wall: pairing by a code, what they show and what they may do."""
import re
import time
from datetime import datetime
from pathlib import Path

import pytest
from test_widgets import House, run

from app.i18n import LANG
from app.panels import MAX_CODES_PER_ADDRESS, Panels, digest
from app.widgets import ICONS

STATIC = Path(__file__).parents[1] / "app" / "static"


class Wall(House):
    def __init__(self):
        super().__init__()
        LANG.set("cs")
        self.p = Panels(self.store, self.w, lambda: datetime(2027, 1, 1, 10, 24))

    def pair(self, tiles, doors=False, name="Kindle"):
        code, token = self.p.code(None, "10.0.0.5")
        self.p.add({"code": f"{code[:3]} {code[3:]}", "name": name, "tiles": tiles, "doors": doors})
        return self.p.find(token)


def test_pairing():
    h = Wall()
    code, token = h.p.code(None, "10.0.0.5")
    assert re.fullmatch(r"\d{6}", code) and h.p.code(token, "10.0.0.5") == (code, token)  # the page loaded again shows the same one
    assert h.p.find(token) is None and h.p.waits(token) and not h.p.waits("x") and not h.p.waits(None)
    for body, error in (({"code": "000000" if code != "000000" else "1", "name": "A", "tiles": []}, LookupError), ({"code": code, "name": "", "tiles": []}, ValueError),
                        ({"code": code, "name": "A", "tiles": "x"}, ValueError), ({"code": code, "name": "A", "tiles": [], "doors": 1}, ValueError), (None, ValueError)):
        with pytest.raises(error):
            h.p.add(body)
    pid = h.p.add({"code": code, "name": "Kindle", "tiles": ["room:r0", "room:r0", "plans", "outdoor"]})
    assert h.p.find(token)[0] == pid and h.store.data["panels"][pid]["tiles"] == ["room:r0", "outdoor"] and not h.p.waits(token)
    assert token not in str(h.store.data) and digest(token) == h.store.data["panels"][pid]["key"]
    assert "key" not in h.p.public()[0]
    with pytest.raises(LookupError):  # a code works once
        h.p.add({"code": code, "name": "Druhý", "tiles": []})
    code2, _ = h.p.code(None, "10.0.0.5")
    with pytest.raises(ValueError):
        h.p.add({"code": code2, "name": "kindle", "tiles": []})
    h.p.codes[code2]["until"] = time.time() - 1
    with pytest.raises(LookupError):
        h.p.add({"code": code2, "name": "B", "tiles": []})
    h.p.remove(pid)
    assert h.p.find(token) is None
    for _ in range(20):
        h.p.code(None, "10.0.0.9")
    assert sum(x["address"] == "10.0.0.9" for x in h.p.codes.values()) == MAX_CODES_PER_ADDRESS


def test_what_it_shows():
    h = Wall()
    got = h.pair(["room:r0", "room:r1", "light:lt_1", "vacuum:v", "car:o", "sensors:s2", "sensors:s3", "gate:g", "room:gone", "outdoor"])
    v = h.p.view(*got)
    assert v["time"] == "10:24" and v["html"].count('class="n"') == 9 and "20,7°" in v["html"] and "Topí · 21°" in v["html"]
    assert "1&nbsp;240" in v["html"] and "Zamčené · 540 km" in v["html"] and "mono-rain.png" in v["html"]
    assert h.p.view(*got)["v"] == v["v"]  # nothing changed: an e-paper is left alone
    for src in re.findall(r'src="(.*?)"', v["html"]):
        assert (STATIC / src[1:]).exists(), src
    assert "gate:g" not in v["html"]  # nothing to tap
    r = h.p.view(*got, "room:r0")
    assert r["room"] == "room:r0" and "21,0°" in r["html"] and 'data-v="cool"' in r["html"] and 'data-v="heater"' not in r["html"]
    assert 'data-v="heater"' in h.p.view(*got, "room:r1")["html"] and h.p.view(*got, "light:lt_1")["room"] == ""
    h.s["rooms"][0]["name"] = '<b onclick="x">'
    assert "<b onclick" not in h.p.view(*got)["html"]
    assert "Vyber dlaždice" in h.p.view(*h.pair([], name="Prázdný"))["html"]


@run
async def test_what_it_may_do():
    h = Wall()
    _, p = h.pair(["room:r0", "room:r1", "light:lt_1", "gate:g"])
    await h.p.act(p, {"k": "light:lt_1", "a": "toggle"})
    await h.p.act(p, {"k": "room:r0", "a": "up"})
    await h.p.act(p, {"k": "room:r0", "a": "mode", "v": "cool"})
    await h.p.act(p, {"k": "room:r1", "a": "mode", "v": "heater"})
    assert h.sent == [("light", "lt_1", {"on": False}), ("room", "r0", {"target": 21.5}), ("room", "r0", {"power": True, "mode": "cool", "heater": False}),
                      ("room", "r1", {"heater": True})]
    for what, error in (({"k": "light:lt_2", "a": "toggle"}, LookupError), ({"k": "gate:g", "a": "ask"}, PermissionError), (None, LookupError),
                        ({"k": "room:r0", "a": "mode", "v": "x"}, ValueError), ({"k": ["room:r0"], "a": "up"}, LookupError)):
        with pytest.raises(error):
            await h.p.act(p, what)


@run
async def test_gate():
    h = Wall()
    pid, p = h.pair(["gate:g", "lock:z"], True)
    assert 'data-k="gate:g" data-a="ask"' in h.p.view(pid, p)["html"]
    await h.p.act(p, {"k": "gate:g", "a": "ask"})
    other = h.pair(["gate:g"], True, "Tablet")
    assert 'data-a="yes"' in h.p.view(pid, p)["html"] and 'data-a="yes"' not in h.p.view(*other)["html"]  # asked only there
    assert not h.sent
    await h.p.act(p, {"k": "gate:g", "a": "yes"})
    assert h.sent == [("gate", "g", ("open", "Kindle", True))]


def test_files():
    for name in ICONS:
        for end in ("", "-w"):
            assert (STATIC / "panel" / f"{name.replace(':', '-')}{end}.png").exists(), name
    js = (STATIC / "panel" / "panel.js").read_text(encoding="utf-8")
    assert not re.search(r"=>|`|\b(let|const|async|fetch|classList|closest)\b", js)  # the browser of an old e-reader
