"""Finds the texts of the backend and of the plugins of the catalogue that people can see (not the log). Used by the tests; run by
hand it prints them.

A text with values, f"Místnost {name}", becomes the pattern "Místnost {0}". The backend has no calls of a translating function around
its errors: what is about to be sent is looked up among these patterns (backend/app/i18n.py)."""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CZ = re.compile(r"[ěščřžýáíéúůťďňóĚŠČŘŽÝÁÍÉÚŮŤĎŇÓ]")
WORDS = json.loads((Path(__file__).parent / "words.json").read_text(encoding="utf-8"))


def is_text(k: str) -> bool:
    bare = re.sub(r"\{\d+\}", "", k)
    return bool(re.search(r"[^\W\d_]{2}", bare)) and (bool(CZ.search(bare)) or k in WORDS["backend"])


def pattern(n: ast.JoinedStr) -> str:
    i, out = 0, []
    for v in n.values:
        if isinstance(v, ast.Constant):
            out.append(v.value)
        else:
            out.append(f"{{{i}}}")
            i += 1
    return "".join(out)


class Find(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: dict[str, None] = {}
        self.maybe: dict[str, None] = {}

    def add(self, k: str) -> None:
        k = k.strip()
        if is_text(k):
            self.found[k] = None
        elif re.match(r"[A-Z][a-z]|[a-z]+ [a-z]", k) and k not in WORDS["backend_not"]:
            self.maybe[k] = None

    def visit_Call(self, n: ast.Call) -> None:
        f = n.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "log" or isinstance(f, ast.Name) and f.id == "print":
            return
        self.generic_visit(n)

    def visit_Expr(self, n: ast.Expr) -> None:
        if not isinstance(n.value, ast.Constant):  # not a docstring
            self.generic_visit(n)

    def visit_JoinedStr(self, n: ast.JoinedStr) -> None:
        self.add(pattern(n))
        for v in n.values:
            if isinstance(v, ast.FormattedValue):
                self.visit(v.value)

    def visit_Constant(self, n: ast.Constant) -> None:
        if isinstance(n.value, str):
            self.add(n.value)


def backend() -> Find:
    f = Find()
    for p in sorted((ROOT / "backend" / "app").glob("*.py")):
        if p.name not in ("entrypoint.py", "updater.py", "plugin_worker.py", "i18n.py"):
            f.visit(ast.parse(p.read_text(encoding="utf-8")))
    return f


if __name__ == "__main__":
    b = backend()
    print("\n".join(b.found))
    if b.maybe:
        print("--- maybe:", json.dumps(list(b.maybe), ensure_ascii=False))
