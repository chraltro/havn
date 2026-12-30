"""The code may get simpler, and not harder to read.

``code_shape.json`` has, for each file, how much of each of these it had the last time somebody wrote it down. A file with
more than that fails here, and a new file starts at nothing. After a cleanup, write the lower numbers down:

    HAVN_RECORD=1 pytest tests/test_code_shape.py

That never writes a higher one.
"""

from __future__ import annotations

import ast
import json
import os
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEPT = Path(__file__).with_name("code_shape.json")

LONGEST_LINE = 120
LONGEST_FUNCTION = 80
LONGEST_FILE = 800
MOST_BRANCHES = 15

WHAT = {
    "long lines": f"lines longer than {LONGEST_LINE} characters",
    "long functions": f"functions longer than {LONGEST_FUNCTION} lines",
    "branchy functions": f"functions with more than {MOST_BRANCHES} branches",
    "lines too many": f"lines beyond {LONGEST_FILE} in one file",
    "imports inside": "imports inside functions",
    "catches all": "except Exception",
    "inline styles": "styles written in the markup",
}

_FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
_BRANCH = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension, ast.BoolOp, ast.match_case)


def _own(function: ast.AST) -> list[ast.AST]:
    """What is in a function, without the functions inside it."""
    out, left = [], list(ast.iter_child_nodes(function))
    while left:
        node = left.pop()
        if not isinstance(node, _FUNCTION):
            out.append(node)
            left.extend(ast.iter_child_nodes(node))
    return out


def shape_of_python(text: str) -> Counter:
    found = Counter()
    for function in (n for n in ast.walk(ast.parse(text)) if isinstance(n, _FUNCTION)):
        own = _own(function)
        found["long functions"] += function.end_lineno - function.lineno >= LONGEST_FUNCTION
        found["branchy functions"] += sum(isinstance(n, _BRANCH) for n in own) > MOST_BRANCHES
        found["imports inside"] += sum(isinstance(n, (ast.Import, ast.ImportFrom)) for n in own)
    found["catches all"] = len(re.findall(r"^\s*except Exception\b", text, re.M))
    return found


def shape_of(path: Path) -> dict[str, int]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    found = shape_of_python(text) if path.suffix == ".py" else Counter({"inline styles": text.count("style={")})
    if path.suffix == ".py":
        found["long lines"] = sum(len(line) > LONGEST_LINE for line in lines)
    found["lines too many"] = max(0, len(lines) - LONGEST_FILE)
    return {what: found[what] for what in WHAT if found[what]}


def shapes() -> dict[str, dict[str, int]]:
    python = (ROOT / "src" / "havn").rglob("*.py")
    client = (p for p in (ROOT / "frontend" / "src").rglob("*") if p.suffix in (".ts", ".tsx", ".js", ".jsx") and ".test." not in p.name)
    return {p.relative_to(ROOT).as_posix(): shape_of(p) for p in sorted([*python, *client])}


def test_no_file_is_harder_to_read_than_before():
    now, kept = shapes(), json.loads(KEPT.read_text(encoding="utf-8")) if KEPT.exists() else None
    if os.environ.get("HAVN_RECORD"):
        kept = {file: {what: min(n, kept.get(file, {}).get(what, 0)) if kept is not None else n for what, n in found.items()}
                for file, found in now.items()}
        kept = {file: {what: n for what, n in found.items() if n} for file, found in kept.items()}
        KEPT.write_text(json.dumps({f: found for f, found in kept.items() if found}, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    worse = [f"{file} has {n} {WHAT[what]}, and had {kept.get(file, {}).get(what, 0)}"
             for file, found in now.items() for what, n in found.items() if n > kept.get(file, {}).get(what, 0)]
    assert not worse, "\n".join(worse)


def test_it_counts_what_it_says():
    branches = "".join(f"    if a == {n}:\n        b = {n}\n" for n in range(MOST_BRANCHES + 1))
    text = f"def f(a):\n    import os\n{branches}    try:\n        pass\n    except Exception:\n        pass\n"
    assert shape_of_python(text) == Counter({"branchy functions": 1, "imports inside": 1, "catches all": 1, "long functions": 0})
    assert shape_of_python("def f():\n    def g():\n        import os\n")["imports inside"] == 1
