"""Which part of havn may use which: the engine knows nothing of the server or the commands, and nothing goes in a circle."""

from __future__ import annotations

import ast
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
FILES = {".".join(p.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__"): p for p in (SRC / "havn").rglob("*.py")}

#: What each part may not use, at the top of a file or inside a function.
ABOVE = {
    "havn.engine": ("havn.server", "havn.cli", "havn.mcp"),
    "havn.connectors": ("havn.server", "havn.cli", "havn.mcp"),
    "havn.server": ("havn.cli", "havn.mcp"),
}
#: The server carries out commands for a command line that cannot open the warehouse itself.
MEANT = {("havn.server.routes.command_line", "havn.cli.through_server")}


def _at_import(body: list[ast.stmt]) -> list[ast.stmt]:
    """The statements that run when the file is imported. What stands under TYPE_CHECKING does not."""
    out: list[ast.stmt] = []
    for node in body:
        if isinstance(node, ast.Try):
            out += _at_import(node.body)
        elif not (isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test)):
            out.append(node)
    return out


def _uses(name: str, nodes) -> set[str]:
    found: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            package = name if FILES[name].name == "__init__.py" else name.rpartition(".")[0]
            for _ in range(node.level - 1):
                package = package.rpartition(".")[0]
            base = ".".join(filter(None, [package if node.level else "", node.module]))
            # "from package import module" uses the module; another name is the package's own.
            found |= {f"{base}.{a.name}" if f"{base}.{a.name}" in FILES else base for a in node.names}
    return (found & set(FILES)) - {name}


TREES = {name: ast.parse(path.read_text(encoding="utf-8")) for name, path in FILES.items()}


@pytest.mark.parametrize("part", ABOVE)
def test_no_part_uses_one_above_it(part):
    wrong = {(name, used) for name, tree in TREES.items() if f"{name}.".startswith(f"{part}.")
             for used in _uses(name, ast.walk(tree)) if f"{used}.".startswith(tuple(f"{a}." for a in ABOVE[part]))}
    assert wrong - MEANT == set()


def test_no_files_import_each_other_in_a_circle():
    uses = {name: _uses(name, _at_import(tree.body)) for name, tree in TREES.items()}
    try:
        TopologicalSorter(uses).prepare()
    except CycleError as e:
        pytest.fail(" -> ".join(reversed(e.args[1])))
