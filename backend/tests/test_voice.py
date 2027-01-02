"""Commands by voice: sentences from voice.json against an invented house, see static/voice.js."""
import json
from pathlib import Path

import pytest
import quickjs

HERE = Path(__file__).parent
SOURCE = (HERE.parent / "app/static/voice.js").read_text(encoding="utf-8")
SAID = json.loads((HERE / "voice.json").read_text(encoding="utf-8"))


def said(r):
    if r.get("do"):
        return " ".join(f"{x['k']}={x['act']}" + (f":{x['v']:g}" if isinstance(x.get("v"), (int, float)) else f":{x['v']}" if "v" in x else "") for x in r["do"])
    return "?" + ",".join(x["k"] for x in r["ask"]) if r.get("ask") else "!" + r["no"]


@pytest.mark.parametrize("lang", ("cs", "en"))
def test_sentences(lang):
    js = quickjs.Context()
    js.eval(SOURCE + "\nfunction go(a) { const [t, l, h] = JSON.parse(a); return JSON.stringify(hcParse(t, l, h)); }")

    def heard(*texts):
        return json.loads(js.eval(f"go({json.dumps(json.dumps([list(texts), lang, SAID['house'][lang]]))})"))
    wrong = {t: (want, got) for t, want in SAID[lang] if (got := said(heard(t))) != want}
    assert not wrong
    # the phone is not sure what it has heard: the first one that makes sense is taken
    good = next(t for t, want in SAID[lang] if not want.startswith(("!", "?")))
    assert heard("xyz", good)["text"] == good
    assert heard()["no"] == "what" and json.loads(js.eval(f"go({json.dumps(json.dumps([[good], 'de', []]))})"))["no"] == "what"


def test_nobody_opens_the_house_through_a_window():
    for lang in ("cs", "en"):
        never = [(t, w) for t, w in SAID[lang] if any(x in w for x in ("gate:", "lock:", "alarm", "sauna"))]
        assert never and not [t for t, w in never if "=open" in w or "=unlock" in w or "alarm=off" in w or ":sa=on" in w]
