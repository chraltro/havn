"""What a tile on a new dashboard is called."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from havn.engine.wizard.copy import pick
from havn.engine.wizard.saved import answers

_NUMBERED = re.compile(r"(.*\S) \d+")


def on_board(project_dir: Path, tiles: list[dict], locale: str) -> list[str]:
    """A title for each tile that is to have another than its answer, "" for the rest.

    "Earned per customer 2" got its number because another answer has the name, and on a dashboard without that other
    one it says nothing.
    """
    def name(answer: dict[str, Any]) -> str:
        return str(pick(answer.get("title"), locale) or "").strip()

    saved = {name(a).casefold() for a in answers.list_answers(project_dir)}
    names = [name(t["answer"]) for t in tiles]
    plain = [m[1] if (m := _NUMBERED.fullmatch(n)) and m[1].casefold() in saved else n for n in names]
    times = Counter(n.casefold() for n in plain)
    return [p if p != n and times[p.casefold()] == 1 else "" for n, p in zip(names, plain)]
