"""What the workspace's other answers say of the name somebody pressed.

What a customer owes is one answer, how late the customer pays is another, and whoever asks about the customer wants
both. Any answer that is split by the same thing and nothing else has a line about it, whatever that thing is.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from havn.engine.wizard import alike

#: As many other answers as one panel tells of.
MOST = 6


def _split(answer: dict) -> list[str]:
    spec = answer.get("spec") or {}
    return [] if spec.get("grain") else [str(d) for d in spec.get("dimensions") or []]


def _called(answer: dict, column: str, locale: str) -> set[str]:
    from havn.engine.wizard.plan import column_labels

    return {column.lower(), str(column_labels(answer, locale).get(column.lower()) or column).strip().lower()}


def pressed(answer: dict, params: dict) -> tuple[str, str] | None:
    """``(column, name)`` of the one name the rows are about."""
    named = [(c, v) for c, v in params.items() if c != "period" and isinstance(v, str) and v.strip() and "***" not in v]
    split = {d.lower() for d in (answer.get("spec") or {}).get("dimensions") or []}
    return named[0] if len(named) == 1 and named[0][0].lower() in split else None


def told(project_dir: Path, answer: dict, params: dict, metric: str, locale: str, page: Callable[[dict], dict]) -> dict | None:
    """``{"name", "like", "column", "numbers"}`` for the name in ``params``. ``page`` reads the page of an answer as the reader sees it.

    ``like`` is ``[{"name", "value"}]`` of the names in the same answer that look like this one, with what each has of
    ``metric``, which ``column`` is about, and ``numbers`` a list of
    ``{"slug", "title", "as_of", "columns", "row"}``, one for each other answer with a line of its own for the name.
    """
    from havn.engine.wizard.answers import list_answers
    from havn.engine.wizard.copy import pick

    if not (found := pressed(answer, params)):
        return None
    column, name = found
    numbers: list[dict] = []
    known = _called(answer, column, locale)
    for other in list_answers(project_dir):
        split = _split(other)
        if len(numbers) == MOST or other["slug"] == answer.get("slug") or len(split) != 1 or not known & _called(other, split[0], locale):
            continue
        try:
            read = page(other)
        except Exception:  # noqa: BLE001 - an answer that cannot be read has nothing to tell here
            continue
        table = read["table"]
        at = next((i for i, c in enumerate(table["columns"]) if c["name"].lower() == split[0].lower()), None)
        row = next((r for r in table["rows"] if at is not None and r[at] == name), None)
        if row is None:
            continue
        numbers.append({"slug": other["slug"], "title": pick(other.get("title"), locale), "as_of": (read.get("headline") or {}).get("as_of"),
                        "columns": [c for i, c in enumerate(table["columns"]) if i != at], "row": [v for i, v in enumerate(row) if i != at]})
    like: list[dict] = []
    about = None
    if answer.get("slug") and (answer.get("spec") or {}).get("dimensions"):
        try:
            own = page(answer)["table"]
            at = next(i for i, c in enumerate(own["columns"]) if c["name"].lower() == column.lower())
            of = next(i for i, c in enumerate(own["columns"]) if c["name"].lower() == metric.lower())
            same = alike.like(name, (r[at] for r in own["rows"]))
            # With a line for each month there is no one number to put beside the name.
            values = {n: [r[of] for r in own["rows"] if r[at] == n] for n in same}
            like, about = [{"name": n, "value": v[0] if len(v) == 1 else None} for n, v in values.items()], own["columns"][of]
        except Exception:  # noqa: BLE001 - the rows are what the panel is for
            like = []
    return {"name": name, "like": like, "column": about if like else None, "numbers": numbers} if like or numbers else None
