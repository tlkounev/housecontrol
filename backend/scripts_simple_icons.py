"""Build the multi-colour "simple" weather icons from the monochrome Meteocons: each part (sun, cloud, rain …)
gets its own colour, masks and clip paths are left alone. Run once; output goes to static/vendor/meteocons/simple."""
import pathlib
import re
import xml.etree.ElementTree as ET

SRC = pathlib.Path(__file__).parent / "app/static/vendor/meteocons/mono"
DST = pathlib.Path(__file__).parent / "app/static/vendor/meteocons/simple"
NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
COLORS = [("Lightning", "#facc15"), ("Snowflake", "#67e8f9"), ("Raindrop", "#3b82f6"), ("Precipitation", "#3b82f6"),
          ("Sun", "#f59e0b"), ("Rays", "#f59e0b"), ("Core", "#f59e0b"), ("Moon", "#a78bfa"), ("Line", "#94a3b8"),
          ("Cloud", "#93b4d8"), ("thermometer", "#f87171")]


def colour_for(ids: list[str]) -> str | None:
    for i in reversed(ids):  # nearest named ancestor wins
        for key, col in COLORS:
            if i.startswith(key):
                return col
    return None


def walk(el: ET.Element, ids: list[str], skip: bool) -> None:
    tag = el.tag.split("}")[-1]
    if tag in ("mask", "clipPath", "defs"):
        skip = True
    i = el.get("id")
    ids = ids + [i] if i else ids
    if not skip:
        col = colour_for(ids) or "#93b4d8"
        for attr in ("fill", "stroke"):
            if el.get(attr) in ("black", "#000", "#000000"):
                el.set(attr, col)
    for ch in el:
        walk(ch, ids, skip)


for f in sorted(SRC.glob("*.svg")):
    tree = ET.parse(f)
    walk(tree.getroot(), [], False)
    out = ET.tostring(tree.getroot(), encoding="unicode")
    (DST / f.name).write_text(re.sub(r"\s+\n", "\n", out), encoding="utf-8")
    print(f.name)
