"""A figure put together by hand: one of the numbers there are, split and per length of time as someone chose.

Nothing is worked out here that the engineer view does not have: the number is
a metric, the split one of its dimensions, and what is saved is an ordinary
answer. Dashboards, reports and the widget editor have it like any other.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Any

from havn.engine.dashboards.forms import STEPS

#: The shortest length of time offered for a number nobody has asked about over time yet.
SHORTEST = "month"
MAX_NAMES = 200


def _known(project_dir: Path) -> dict[str, dict]:
    """What the answers there are say of each metric: the words, the unit and the numbering people know it by.

    Newest first, so that the words of the answer made last are the ones kept.
    """
    from havn.engine.wizard import answers

    out: dict[str, dict] = {}
    for a in answers.list_answers(project_dir):
        metrics = [str(m) for m in (a.get("spec") or {}).get("metrics") or []]
        for name in metrics:
            got = out.setdefault(name, {"labels": {}, "units": {}, "unit": None, "numbered": [], "sources": [], "models": [],
                                        "title": a.get("title"), "number_of": None})
            if a.get("origin") != "by_hand":
                got["number_of"] = got["number_of"] or a.get("slug")
            for locale, words in (a.get("labels") or {}).items():
                got["labels"][locale] = {**(words or {}), **got["labels"].get(locale, {})}
            got["units"] = {**(a.get("units") or {}), **got["units"]}
            if name == metrics[0]:
                got["unit"] = got["unit"] or a.get("unit")
            got["numbered"] = sorted({*got["numbered"], *(a.get("numbered") or [])})
            if not got["sources"]:
                got["sources"], got["models"] = list(a.get("sources") or []), list(a.get("models") or [])
    return out


def _steps(conn, metric, user: dict) -> list[str]:
    """What the number can be shown per: nothing shorter than one row of its model covers, and nothing without a date."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.periods import stands_for

    column = metric.time_dimension
    if not column:
        return []
    sql = (f'SELECT bool_and(month("{column}") = 1 AND day("{column}") = 1), '
           f'bool_and(month("{column}") IN (1, 4, 7, 10) AND day("{column}") = 1), bool_and(day("{column}") = 1), '
           f'CASE WHEN MIN("{column}") = MAX("{column}") THEN CAST(MIN("{column}") AS DATE) END '
           f"FROM {f'({metric.from_sql}) AS x' if metric.from_sql else metric.model}")
    try:
        *whole, alone = answers.read_rows(conn, sql, user, limit=1)["rows"][0]
    except Exception:  # noqa: BLE001 - a model that cannot be read has no steps to offer; the preview says why
        return []
    covers = stands_for([_dt.date.fromisoformat(str(alone)[:10])], column) if alone else next((step for step, every in zip(("year", "quarter", "month"), whole) if every), "day")
    return list(STEPS[STEPS.index(covers):])


def _said(description: str | None, locale: str) -> str | None:
    """A short description in the user's language, which is a better name than ``bergli_overdue_amount``."""
    from havn.engine.wizard.tables import _norwegian

    said = (description or "").strip().rstrip(".")
    return said if said and len(said) <= 60 and _norwegian(said) == (locale == "nb") else None


def numbers(conn, project_dir: Path, metrics: dict, user: dict, locale: str) -> list[dict]:
    """Every number that can be chosen, with what it can be split by and shown per."""
    from havn.engine.wizard.copy import pick

    known, out = _known(project_dir), []
    for name, m in metrics.items():
        labels = {str(k).lower(): str(v) for k, v in (pick((known.get(name) or {}).get("labels"), locale) or {}).items() if v}
        out.append({
            "metric": name,
            # Without a word from an answer the page has its own for the columns it knows.
            "label": labels.get(name.lower()) or _said(m.description, locale),
            "description": m.description or None,
            # The answer it was last used in tells two numbers with the same word apart.
            "used_in": pick((known.get(name) or {}).get("title"), locale) or None,
            "splits": [{"name": d, "label": labels.get(d.lower())} for d in m.dimensions],
            "steps": _steps(conn, m, user),
        })
    return out


def draft(conn, project_dir: Path, metrics: dict, user: dict, *, metric: str, split: str | None = None,
          step: str | None = None, only: list | None = None, title: str = "", locale: str = "en") -> dict:
    """The answer the choices make, not yet saved. Raises ValueError naming what does not fit."""
    from havn.engine.ai.spec import QuerySpec, SpecError, validate_spec

    m = metrics.get(metric)
    if m is None:
        raise ValueError(f"There is no number called {metric}")
    if step and step not in _steps(conn, m, user):
        raise ValueError(f"{metric} cannot be shown per {step}")
    if only and not split:
        raise ValueError("Names to keep need something to be split by")
    spec: dict[str, Any] = {"metrics": [metric], "dimensions": [split] if split else [], "grain": step or None}
    if only:
        spec["filters"] = [{"dimension": split, "op": "in", "value": list(only)[:MAX_NAMES]}]
    try:
        errors = validate_spec(QuerySpec.from_dict(spec), metrics)
    except SpecError as e:
        errors = e.errors
    if errors:
        raise ValueError("; ".join(errors))
    known = _known(project_dir).get(metric) or {}
    kept = {k: known[k] for k in ("labels", "units", "unit", "number_of") if known.get(k)}
    if split and split in (known.get("numbered") or []):
        kept["numbered"] = [split]
    return {"title": {locale: title} if title else None, "spec": spec, **kept, "models": [m.model],
            "sources": list(known.get("sources") or []) if m.model in (known.get("models") or []) else []}


def names(conn, answer: dict, metrics: dict, user: dict) -> list:
    """The names the number is split into, for choosing which to keep; read as ``user``, so masks hold."""
    from havn.engine.ai.spec import QuerySpec, compile_spec
    from havn.engine.wizard import answers

    spec = answer["spec"]
    if not spec.get("dimensions"):
        return []
    all_of = QuerySpec.from_dict({"metrics": spec["metrics"], "dimensions": spec["dimensions"]})
    got = answers.read_rows(conn, compile_spec(all_of, metrics), user, limit=MAX_NAMES)
    return [row[0] for row in got["rows"]]


def save(project_dir: Path, answer: dict, user: str) -> str:
    """Write ``answer`` (:func:`draft`) as an answer file; returns its slug."""
    from datetime import datetime, timezone

    from havn.engine.wizard import answers

    title = next(iter((answer.get("title") or {}).values()), "")
    wanted = re.sub(r"[^a-z0-9]+", "-", title.lower().replace("æ", "ae").replace("ø", "o").replace("å", "a")).strip("-")[:60]
    slug = answers.free_slug(project_dir, wanted or "figure")
    data = {"slug": slug, **answer, "origin": "by_hand", "created_by": user,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    answers.write_file(project_dir, slug, data)
    return slug
