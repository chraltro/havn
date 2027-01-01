"""Which test files GitHub's machine number N of M runs, so that all of them finish at about the same time.

    python tests/machines.py 0 4                 the files of the first of four
    python tests/machines.py --record *.xml      note how long each file took, from the took.xml of all the machines

A file that is not in the notes counts as an ordinary one, so new tests need nothing done.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent
NOTES = HERE / "machines.json"


def split(seconds: dict[str, float], parts: int) -> list[list[str]]:
    """The slowest file first, each to the part that has least to do so far."""
    out: list[list[str]] = [[] for _ in range(parts)]
    load = [0.0] * parts
    for name in sorted(seconds, key=lambda n: (-seconds[n], n)):
        least = load.index(min(load))
        out[least].append(name)
        load[least] += seconds[name]
    return out


def files() -> dict[str, float]:
    noted = json.loads(NOTES.read_text(encoding="utf-8"))
    ordinary = median(noted.values())
    names = (p.relative_to(HERE).as_posix() for p in HERE.rglob("test_*.py"))
    return {name: noted.get(name, ordinary) for name in names}


def record(reports: list[str]) -> None:
    took: Counter[str] = Counter()
    for case in (case for report in reports for case in ET.parse(report).iter("testcase")):
        steps = case.get("classname", "").split(".")
        while steps and not (HERE.parent / ("/".join(steps) + ".py")).is_file():
            steps.pop()  # a class the test is in
        if steps:
            took["/".join(steps[1:]) + ".py"] += float(case.get("time", 0))
    noted = {name: round(s, 1) for name, s in sorted(took.items())}
    NOTES.write_text(json.dumps(noted, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "--record":
        record(sys.argv[2:])
    else:
        part, parts = int(sys.argv[1]), int(sys.argv[2])
        print("\n".join(f"tests/{name}" for name in split(files(), parts)[part]))
