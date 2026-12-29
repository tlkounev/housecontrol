"""Languages: nothing is left untranslated, pages are put together correctly, messages of the API are in the language of the page."""
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

from app import i18n
from app.i18n import accepted, page, said, tr
from app.plugins import parse_manifest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "i18n"))
import extract  # noqa: E402

PAGES = json.loads((i18n.HERE / "pages.json").read_text(encoding="utf-8"))
HOLES = re.compile(r"\{\d+\}")
MANIFESTS = {p.stem: parse_manifest(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "plugins").glob("*.js"))}


@pytest.fixture(autouse=True)
def plugins(monkeypatch):
    monkeypatch.setattr(i18n, "plugins", lambda: list(MANIFESTS.values()))


def test_list_of_texts_is_fresh():
    hint = "run: cd i18n && npm install && node extract.mjs"
    for f in ("index.html", "invite.html"):
        assert hashlib.sha256((i18n.STATIC / f).read_bytes()).hexdigest() == PAGES[f]["sha256"], hint
    for pid, p in PAGES["plugins"].items():
        code = (ROOT / "plugins" / f"{pid}.js").read_text(encoding="utf-8").split("*/", 1)[1]
        assert hashlib.sha256(code.encode()).hexdigest() == p["sha256"], hint
    b = extract.backend()
    assert not b.maybe, "a text or a part of the program? add it to i18n/words.json"


@pytest.mark.parametrize("lang", list(i18n.TABLES))
def test_nothing_is_missing(lang):
    t = i18n.TABLES[lang]
    ui = {x[3] for f in ("index.html", "invite.html") for x in PAGES[f]["texts"]}
    groups = [(ui, t["ui"]), (set(extract.backend().found), t["backend"])]
    groups += [(set(p["texts"]), MANIFESTS[pid]["i18n"].get(lang, {})) for pid, p in PAGES["plugins"].items()]
    for need, have in groups:
        assert not need - set(have)
    assert not set(t["ui"]) - ui
    for _, table in groups:
        for k, v in table.items():
            assert sorted(HOLES.findall(k)) == sorted(HOLES.findall(v)), k
            assert v or k == "slunce", k
            assert all(k.count(c) or c not in v for c in '"<>`\\'), k  # they would break the page
    assert (i18n.STATIC / "flags" / f"{lang}.svg").exists() and lang in i18n.ORDER


def test_pages():
    src = (i18n.STATIC / "index.html").read_text(encoding="utf-8")
    assert re.sub(r"skins\.css\?v=\w+", "skins.css", page("index.html", "cs")[0].decode()) == src
    t = PAGES["index.html"]["texts"]
    assert i18n._build(src, t, {}) == src
    assert i18n._build(src, t, {x[3]: x[3] for x in t if "\\" not in x[3] and "\n" not in x[3] and x[3] != "Zařízení (jedno)"}) == src
    en = page("index.html", "en")[0].decode()
    assert '<html lang="en">' in en and 'LOCALE="en-GB"' in en and 'title="Close"' not in src and ">Sign out<" in en
    s = "a`před ${ago(x?`há ${1}`:\"b\")} dál`"
    i = s.index
    texts = [[i("před"), i("`", i("dál")), "`", "před {0} dál", [[i("${"), i(" dál")]]], [i("há"), i("`:"), "`", "há {0}", [[i("${1}"), i("${1}") + 4]]]]
    assert i18n._build(s, texts, {"před {0} dál": "{0} ago", "há {0}": "ha`{0}"}) == "a`${ago(x?`ha\\`${1}`:\"b\")} ago`"


def test_language_of_a_browser():
    assert accepted("sk-SK,sk;q=0.9,cs;q=0.8") == "sk" and accepted("cs") == "cs" and accepted("en-US,en;q=0.5") == "en"
    assert accepted("xx;q=1,cs;q=0.1") == "cs" and accepted("xx") == "en" and accepted(None) == "en" and accepted(";;q=x,,") == "en"


def test_messages():
    assert tr("Místnost nenalezena", "cs") == "Místnost nenalezena" and tr("Místnost nenalezena", "en") == "Room not found"
    assert tr("Každý jiný text", "en") == "Každý jiný text"
    assert tr("Modul odpověděl HTTP 500: bum: x", "en") == "The module answered HTTP 500: bum: x"
    assert tr("Klíč k datům auta přestane platit za 14 dní", "en") == "The key to the data of the car expires in 14 days"
    assert tr("Klimatizace: zapnutá", "en") == "Air conditioner: on" and tr("zítra 06:30", "sk") == "zajtra 06:30"
    assert tr("Zásuvka vrátila HTTP 403", "en") == "The plug returned HTTP 403"  # from a plugin
    assert tr("chyba v pluginu: Vysavač uvízl", "en") == "error in the plugin: The vacuum cleaner is stuck"
    i18n.LANG.set("en")
    try:
        x = said({"rooms": [{"name": "Klimatizace", "plan": {"next": "zítra 06:00"}}], "error": "Nepřihlášeno",
                  "groups": [{"id": "light", "name": "Světla"}], "props": {"on": {"name": "Stav", "states": ["zapnuto", "vypnuto"]}},
                  "rules": [{"subject": "x", "text": "Klimatizace"}], "vacuums": [{"name": "Stav", "text": "Uklízí", "mops": [{"name": "Málo"}]}],
                  "cars": [{"open": ["okna"], "name": "Auto"}], "devices": [{"name": "Stav"}],
                  "plugins": [{"name": "Klimatizace SLWF-01pro", "manifest": {"name": "Klimatizace SLWF-01pro"}}]})
        assert x == {"rooms": [{"name": "Klimatizace", "plan": {"next": "tomorrow 06:00"}}], "error": "Not signed in",
                     "groups": [{"id": "light", "name": "Lights"}], "props": {"on": {"name": "State", "states": ["on", "off"]}},
                     "rules": [{"subject": "x", "text": "Klimatizace"}], "vacuums": [{"name": "Stav", "text": "Cleaning", "mops": [{"name": "Low"}]}],
                     "cars": [{"open": ["windows"], "name": "Auto"}], "devices": [{"name": "Stav"}],
                     "plugins": [{"name": "Air conditioner SLWF-01pro", "manifest": {"name": "Air conditioner SLWF-01pro"}}]}
    finally:
        i18n.LANG.set("cs")


def test_android_app():
    res = ROOT / "android" / "app" / "src" / "main" / "res"

    def texts(d):
        return dict(re.findall(r'<string name="(\w+)">(.*?)</string>', (res / d / "strings.xml").read_text(encoding="utf-8")))
    base = texts("values")  # English
    for lang in [x for x, _ in i18n.languages() if x != "en"]:
        have = texts(f"values-{'in' if lang == 'id' else lang}")  # Android still uses the old code of Indonesian
        assert have.keys() == base.keys()
        for k, v in have.items():
            assert sorted(re.findall(r"%\d\$[sd]", v)) == sorted(re.findall(r"%\d\$[sd]", base[k])), k
