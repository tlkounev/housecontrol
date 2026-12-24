#!/usr/bin/env python3
"""Writes catalog.json from the plugins in this folder. Run after every change of a plugin (a test checks it)."""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).parent


def build() -> dict:
    out = []
    for f in sorted(HERE.glob("*.js")):
        src = f.read_text(encoding="utf-8")
        m = json.loads(re.match(r"\s*/\*\s*housecontrol-plugin\s*(\{.*?\})\s*\*/", src, re.S)[1])
        out.append({**{k: m[k] for k in ("id", "name", "version", "api", "description")}, "file": f.name,
                    "sha256": hashlib.sha256(src.encode()).hexdigest()})
    return {"plugins": out}


if __name__ == "__main__":
    (HERE / "catalog.json").write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
