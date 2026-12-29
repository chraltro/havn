"""The files the masked tables were loaded from, which hold the same values as they came.

Known from the scripts in ``ingest/``: a script that names a masked table, or
one it was made from, and a file. A file a script finds in another way (a
name out of a table, say) is not seen.
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
from pathlib import Path
from typing import Any

#: What a project's code and configuration are written in. Any other file may hold rows.
SOURCE_SUFFIXES = (".sql", ".py", ".yml", ".yaml", ".dpnb", ".sqlfluff", ".md", ".toml", ".cfg", ".ini", ".txt")
#: The same without what may be either: a bank's file is often a .txt.
CODE_SUFFIXES = tuple(s for s in SOURCE_SUFFIXES if s != ".txt")
_NOT_LOOKED_IN = {"node_modules", "__pycache__", "havn_packages", "_backups", "_snapshots"}
_MOST_FILES = 20_000


def raw_files(vp: Any, project_dir: Path | None) -> list[Path]:
    """The files behind the tables with a column masked for this viewer (``ViewerPolicies``)."""
    if project_dir is None or not vp.masks:
        return []
    root = Path(project_dir).resolve()
    relations = {key for masked in vp.masked for key in vp.snapshot.behind(masked)}
    found = {root / "seeds" / f"{name}.csv" for schema, name in relations if schema == "seeds"}
    named: list[list[str]] = []
    for script in [*(root / "ingest").rglob("*.py"), *(root / "ingest").rglob("*.dpnb")]:
        try:
            text = script.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        words = {w.lower() for w in re.findall(r"\w+", text)}
        # A script names its table, or writes the one it is called after.
        if any((schema in words and name in words) or name == script.stem.lower() for schema, name in relations):
            named.append(_texts(script, text))
    files = _data_files(root) if named else []
    for texts in named:
        folders = [root / t for t in texts if t.strip("./\\") and not os.path.isabs(t) and _is_folder(root / t)]
        for text in texts:
            name = re.split(r"[\\/]", text)[-1].lower()
            if not name:
                continue
            if os.path.isabs(text) and Path(text).is_file() and Path(text).suffix.lower() not in CODE_SUFFIXES:
                found.add(Path(text).resolve())
            pattern = any(c in name for c in "*?[")
            for file in files:
                if pattern and fnmatch.fnmatch(file.name.lower(), name):
                    if not folders or any(file.is_relative_to(f.resolve()) for f in folders):
                        found.add(file)
                elif file.name.lower() == name:
                    found.add(file)
    return sorted(f for f in found if f.is_file())


def _is_folder(path: Path) -> bool:
    try:
        return path.is_dir()
    except (OSError, ValueError):
        return False


def _data_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for folder, folders, files in os.walk(root):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in _NOT_LOOKED_IN]
        out += [Path(folder) / f for f in files if Path(f).suffix.lower() not in CODE_SUFFIXES]
        if len(out) > _MOST_FILES:
            break
    return out


def _texts(script: Path, text: str) -> list[str]:
    """Every short text constant of a script, or of the code in a notebook."""
    codes = [text]
    if script.suffix == ".dpnb":
        try:
            cells = json.loads(text).get("cells") or []
            codes = ["".join(c.get("source") or "") if isinstance(c.get("source"), (str, list)) else "" for c in cells]
            found = [str(v) for c in cells for v in (c.get("config") or {}).values() if isinstance(v, str)]
        except (ValueError, AttributeError, TypeError):
            return []
    else:
        found = []
    for code in codes:
        try:
            tree = ast.parse(code)
        except (SyntaxError, ValueError):
            found += re.findall(r"""["']([^"'\n]{1,300})["']""", code)
            continue
        found += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    # SQL in a text names its files in quotes of its own.
    found += [inner for t in list(found) for inner in re.findall(r"'([^'\n]{1,300})'", t)]
    return [t.strip() for t in found if 0 < len(t.strip()) <= 300 and "\n" not in t and "\0" not in t]
