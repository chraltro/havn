"""Every name one havn module imports from another exists.

havn imports lazily, inside functions, so a name that is gone is not noticed
when the module loads, only when that line runs.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import havn

ROOT = Path(havn.__file__).resolve().parent

# Not shipped; havn/engine/streaming/cdc_logical.py catches the ImportError.
OPTIONAL = {("havn.vendor", "pypgoutput")}


def _imports(path: Path):
    """(line, module, name) for every ``from havn... import name`` in a file."""
    package = ".".join(("havn", *path.relative_to(ROOT).parent.parts))
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom):
            continue
        module = node.module or ""
        if node.level:
            base = package.split(".")
            base = base[: len(base) - node.level + 1]
            module = ".".join([*base, module] if module else base)
        if module.split(".")[0] == "havn":
            for alias in node.names:
                yield node.lineno, module, alias.name


def _resolves(module: str, name: str) -> bool:
    if hasattr(importlib.import_module(module), name):
        return True
    try:
        importlib.import_module(f"{module}.{name}")
    except ModuleNotFoundError:
        return False
    return True


def test_every_import_between_havn_modules_resolves():
    seen = 0
    missing = []
    for path in sorted(ROOT.rglob("*.py")):
        for line, module, name in _imports(path):
            seen += 1
            if (module, name) not in OPTIONAL and not _resolves(module, name):
                missing.append(f"{path.relative_to(ROOT)}:{line} imports {name} from {module}")
    assert seen > 1000
    assert not missing, "\n".join(missing)
