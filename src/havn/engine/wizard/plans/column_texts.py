"""What a plan's columns are, in words, in the models it writes.

The language model is asked to say it of every column that is calculated or easy to misread. What it leaves out and havn
knows all the same is filled in here: a column that is only passed on is what it was where it came from, and one the
answer shows has a name in words.
"""

from __future__ import annotations

from collections.abc import Iterator

import sqlglot
from sqlglot import exp

from havn.engine.descriptions import Described
from havn.engine.sql_analysis import parse_column_docs, parse_description
from havn.engine.wizard.plans import plan as plans


def filled(plan: dict, before: dict, known: dict[str, Described], locale: str) -> dict:
    """``plan`` with a text on each column one is known for, in the models that are not as they were in ``before``."""
    was = {f.get("path"): f.get("content") for f in before.get("files") or []}
    texts = {name: dict(said.columns) for name, said in known.items()}
    labels = plans.column_labels(plans.localise(plan, locale).get("answer") or {}, locale)
    files = {str(f["path"]): str(f["content"]) for f in plan.get("files") or []}
    # Silver first: gold passes on what is said there.
    for path in sorted(filter(plans.model_name, files), key=lambda p: (not p.startswith("transform/silver/"), p)):
        said = {c.lower(): text for c, text in parse_column_docs(files[path]).items()}
        missing = _known_of(files[path], said, texts, labels if path.startswith("transform/gold/") else {})
        texts[plans.model_name(path)] = {**missing, **said}
        if missing and files[path] != was.get(path):
            files[path] = _with(files[path], missing)
    return {**plan, "files": [{**f, "content": files[str(f["path"])]} for f in plan.get("files") or []]}


def _known_of(content: str, said: dict[str, str], texts: dict[str, dict[str, str]], labels: dict[str, str],
              ) -> dict[str, str]:
    """A text for each column that is not in ``said``, where there is one."""
    reads, out = [texts[t] for t in _reads(content) if t in texts], {}
    for column, source in _columns(content):
        passed_on = next((found[source] for found in reads if source in found), None)
        label = labels.get(column, "")
        if column not in said and (text := passed_on or (label if _more_than(label, column) else "")):
            out[column] = " ".join(text.split())
    return out


def undescribed(content: str) -> list[str]:
    """The columns of a model that nothing is said of."""
    said = {c.lower() for c in parse_column_docs(content)}
    return [c for c, _ in _columns(content) if c not in said]


def _columns(content: str) -> Iterator[tuple[str, str | None]]:
    """Each column of the model, and the name it had where it came from when it is only passed on."""
    try:
        tree = sqlglot.parse_one(plans.sql_body(content), read="duckdb")
    except sqlglot.errors.SqlglotError:
        return
    for column in tree.selects if isinstance(tree, exp.Query) else []:
        inner = column.unalias()
        if name := column.alias_or_name.lower():
            yield name, inner.name.lower() if isinstance(inner, exp.Column) else None


def _reads(content: str) -> list[str]:
    return sorted(plans.table_refs(plans.sql_body(content))[0])


def _more_than(label: str, column: str) -> bool:
    """Whether ``label`` tells more than the column's own name does."""
    return "".join(filter(str.isalnum, label.lower())) != "".join(filter(str.isalnum, column))


def _with(content: str, texts: dict[str, str]) -> str:
    lines = content.splitlines(keepends=True)
    at = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("@description")), None)
    if at is None or not parse_description(content):
        return content  # refused for want of one
    return "".join([*lines[:at + 1], *(f"@col {c}: {text}\n" for c, text in texts.items()), *lines[at + 1:]])
