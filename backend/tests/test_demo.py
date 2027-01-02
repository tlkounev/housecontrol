"""The demo in the Android app: android/demo/make.py makes it from the real backend, so a change here can break it."""
import json
import re
import subprocess
import sys
from pathlib import Path

from app import i18n, sensing, things

ROOT = Path(__file__).resolve().parents[2]


def test_demo_is_made(tmp_path):
    r = subprocess.run([sys.executable, ROOT / "android/demo/make.py", tmp_path / "demo"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-3000:]
    out = tmp_path / "demo"
    assert {p.stem for p in out.glob("*.html")} == set(i18n.ORDER) and (out / "demo.js").exists() and (out / "vendor").is_dir()
    for lang in ("cs", "de", "ar"):
        html = (out / f"{lang}.html").read_text(encoding="utf-8")
        data = json.loads(re.search(r"<script>hcDemo\((.*?)\)</script>", html)[1].replace("<\\/", "</"))
        over, text = data["answers"]["overview"], data["text"]
        assert [r["name"] for r in over["rooms"]][0] == text["Obývák"] and over["ui"]["skin"] == "glass" and len(over["ui"]["areas"]) == 7
        tiles = {k.split(":")[0] for k in over["ui"]["tile_order"]}
        assert tiles == {"room", "scene", "thing", "light", "tv", "vacuum", "car", "sensors", "gate", "lock", "outdoor", "plans", "scenes", "rules", "alarm", "notify", "settings", "admin"}
        assert {d["state"] for d in over["doors"] if d["kind"] == "gate"} == {"closed"} and {t["kind"] for t in over["sensor_tiles"]} == set(sensing.TILE_KINDS)
        have = {f"{k}:{x['id']}" for k, xs in (("room", over["rooms"]), ("light", over["light_tiles"]), ("tv", over["tvs"]), ("car", over["cars"]),
                                              ("vacuum", over["vacuums"]), ("sensors", over["sensor_tiles"]), ("thing", over["things"]), ("scene", over["scenes"])) for x in xs}
        have |= {f"{d['kind']}:{d['id']}" for d in over["doors"]}
        assert {t["kind"] for t in over["things"]} == set(things.TILES) - {"gate", "lock", "tv", "vacuum", "car"} | {"x.aquarium.aquarium"}  # these have tiles of their own
        assert [t["kind"] for t in over["things"] if not t["online"]] == ["garage"]
        assert {k for k in over["ui"]["tile_order"] if ":" in k} == have  # nothing without a place
        answers = data["answers"]
        assert {d["id"] for d in over["devices"] if d.get("gate")} == {"r1", "r2"} and all("does" in r and r["keys"] for r in answers["buttons"]["remotes"]) and len(answers["buttons"]["buttons"]) == 7
        assert answers["users/Tom/sees"]["hidden"] and answers["users/Anna/sees"]["hidden"] == [] and answers["panels"]["panels"][0]["tiles"]
        assert answers["backend"]["latest"] == answers["backend"]["current"] and answers["plugins"]["plugins"][0]["manifest"]["device"][0]["label"] == "IP"
        own = over["tile_kinds"]["x.aquarium.aquarium"]  # a tile described by a plugin, in the language of the demo
        assert own["name"] == text["Aquarium"] and own["values"]["light"]["on"] == text["On"]
        assert str(tmp_path) not in html and "/tmp/" not in json.dumps(data) and data["answers"]["lan"] == {}


def test_names_are_complete():
    names = json.loads((ROOT / "android/demo/names.json").read_text(encoding="utf-8"))
    assert set(names) == set(i18n.ORDER) and len({frozenset(v) for v in names.values()}) == 1 and all(all(v.values()) for v in names.values())


def test_still_weather_icons():
    """A television shows PNGs in place of the animated pictures, so each of them needs one."""
    static = Path(__file__).parents[1] / "app" / "static"
    for f in (static / "vendor" / "meteocons").glob("*/*.svg"):
        assert (static / "widget" / "wx" / f"{f.parent.name}-{f.stem}.png").exists(), f
