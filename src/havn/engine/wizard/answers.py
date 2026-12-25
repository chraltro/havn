"""Answers: what the simple view's first page shows, one YAML file each.

``simple/answers/<slug>.yml`` in the project, plain data written by server
code. Rows are always read as the person looking, through the governed
read path, so masking and row policies apply to the simple view exactly as
they do to ``/api/query``.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

import yaml

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
DRILL_ROW_CAP = 500
RESULT_ROW_CAP = 5000


def answers_dir(project_dir: Path) -> Path:
    return Path(project_dir) / "simple" / "answers"


def valid_slug(slug: str) -> bool:
    return bool(_SLUG_RE.match(slug or ""))


def _path(project_dir: Path, slug: str) -> Path:
    if not valid_slug(slug):
        raise KeyError(slug)
    return answers_dir(project_dir) / f"{slug}.yml"


def free_slug(project_dir: Path, slug: str) -> str:
    base = slug if valid_slug(slug) else "answer"
    candidate, n = base, 1
    while _path(project_dir, candidate).exists():
        n += 1
        candidate = f"{base[:74]}-{n}"
    return candidate


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, path)


def from_plan(plan: dict) -> dict:
    """What an answer file keeps of its plan's calculation: the inverse of :func:`as_plan`."""
    from havn.engine.wizard.plan import ANSWER_EXTRAS

    answer = plan["answer"]
    return {
        "spec": answer["spec"],
        "chart": answer.get("chart"),
        **{k: answer[k] for k in ANSWER_EXTRAS if answer.get(k)},
        "drill": plan.get("drill"),
        "controls": plan.get("controls"),
        **{k: plan[k] for k in ("links", "accepts_zero") if plan.get(k)},
    }


def write_answer(project_dir: Path, plan: dict, *, origin: str, user: str, session_id: str,
                 change_set_id: str | None, models: list[str], sources: list[str]) -> str:
    """Write the answer file for a confirmed plan; returns the slug it got."""
    slug = free_slug(project_dir, str((plan.get("answer") or {}).get("slug") or "answer"))
    data = {
        "slug": slug,
        "title": plan.get("title"),
        "summary": plan.get("summary"),
        "steps": plan.get("steps"),
        "assumptions": plan.get("assumptions"),
        **from_plan(plan),
        "models": models,
        "sources": sources,
        "origin": origin,
        "created_by": user,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "session_id": session_id,
        "change_set_id": change_set_id,
        "job": None,
    }
    _write(_path(project_dir, slug), data)
    return slug


def load_answer(project_dir: Path, slug: str) -> dict:
    path = _path(project_dir, slug)
    if not path.is_file():
        raise KeyError(slug)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data["slug"] = slug
    return data


def update_answer(project_dir: Path, slug: str, **changes: Any) -> dict:
    data = load_answer(project_dir, slug)
    data.update(changes)
    _write(_path(project_dir, slug), data)
    return data


def delete_answer(project_dir: Path, slug: str) -> bool:
    path = _path(project_dir, slug)
    if not path.is_file():
        return False
    path.unlink()
    return True


def list_answers(project_dir: Path) -> list[dict]:
    d = answers_dir(project_dir)
    if not d.is_dir():
        return []
    out = []
    for path in sorted(d.glob("*.yml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            continue
        data["slug"] = path.stem
        out.append(data)
    out.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    return out


def answer_sql(answer: dict, metrics: dict) -> str:
    """The answer's query. A spec over time that names no order reads newest first."""
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec

    spec = QuerySpec.from_dict(answer["spec"])
    if spec.grain and not spec.order_by:
        spec.order_by = [OrderTerm(spec.grain), OrderTerm(spec.metrics[0])]
    if spec.limit and spec.limit >= RESULT_ROW_CAP:
        # The read stops at the cap by itself, and then says that rows are missing.
        spec.limit = None
    return compile_spec(spec, metrics)


#: Periods a headline carries, newest first: enough for a two-year chart.
HEADLINE_PERIODS = 24


def _beside(head: dict, metrics: list[str], names: list[str], table: dict) -> list[dict]:
    """The answer's other metrics in the figure's period and the one before, from the rows already read."""
    at = names.index(str(head["grain"]).lower())
    rows = {str(r[at])[:10]: r for r in table["rows"]}
    now, before = (rows.get(str(head[k])[:10]) for k in ("period", "previous_period"))
    masked = {m.lower() for m in table.get("masked") or []}
    out = []
    for m in metrics:
        if m.lower() in names and m.lower() not in masked and now and now[names.index(m.lower())] is not None:
            i = names.index(m.lower())
            out.append({"metric": m, "value": now[i], "previous": before[i] if before else None})
    return out


def headline(conn, answer: dict, metrics: dict, user: dict, table: dict) -> dict:
    """The one figure that stands for the answer, and the facts a sentence about it may use.

    The figure is the metric itself with the dimensions taken away (per period
    when the answer has one), so it is right for an average as well as a sum.
    It is the newest period, or the one the question named.
    ``table`` is what :func:`read_rows` returned for :func:`answer_sql`; the
    number of rows behind the figure and the largest of them come from it.
    """
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec
    from havn.engine.wizard import compare
    from havn.engine.wizard.reconcile import mostly_outside, out_of_bounds

    spec = QuerySpec.from_dict(answer["spec"])
    spec_metrics = list(spec.metrics)
    metric, grain, dims = spec.metrics[0], spec.grain, spec.dimensions
    spec.metrics, spec.dimensions = [metric], []
    spec.order_by = [OrderTerm(grain)] if grain else []
    spec.limit = HEADLINE_PERIODS if grain else None
    totals = read_rows(conn, compile_spec(spec, metrics), user)["rows"]
    out: dict[str, Any] = {"value": None, "metric": metric, "grain": grain, "period": None, "previous": None,
                           "previous_period": None, "count": None, "top": None, "periods": [], "impossible": False, "comparison": None, "also": []}
    names = [c.lower() for c in table["columns"]]
    if metric.lower() in names and mostly_outside([r[names.index(metric.lower())] for r in table["rows"]], answer):
        # New data can make a number that was right impossible. It is then no answer to show.
        return {**out, "impossible": True}
    if not totals:
        return out
    at = 0
    if grain and answer.get("period"):
        day = compare._day(answer["period"])
        asked = str(compare.bucket(day, grain)) if day else None
        at = next((i for i, r in enumerate(totals) if str(r[0])[:10] == asked), 0)
    out["value"] = totals[at][-1]
    if grain:
        out["period"] = totals[at][0]
        out["periods"] = [[r[0], r[-1]] for r in totals]
        if len(totals) > at + 1:
            out["previous_period"], out["previous"] = totals[at + 1][0], totals[at + 1][-1]

    if answer.get("comparison"):
        # The question is about one period, which need not be the newest.
        by_group = (read_rows(conn, compare.sql(answer, metrics, by=True), user)["rows"]
                    if answer["comparison"].get("by") else None)
        found = compare.result(answer, read_rows(conn, compare.sql(answer, metrics), user)["rows"], by_group)
        out["comparison"] = found
        out.update({k: found[k] for k in ("value", "period", "previous", "previous_period")})
        out["period"] = next((p for p, _ in out["periods"] if str(p)[:10] == str(found["period"])), found["period"])

    if out_of_bounds(out["value"], answer):
        return {**out, "value": None, "previous": None, "periods": [], "comparison": None, "impossible": True}
    if grain and not dims and grain.lower() in names and not table["truncated"]:
        out["also"] = _beside(out, spec_metrics[1:], names, table)
    if not dims or metric.lower() not in names or table["truncated"]:
        return out
    at = names.index(metric.lower())
    rows = [r for r in table["rows"] if r[at] is not None and (not grain or r[0] == out["period"])]
    out["count"] = len(rows)
    label_at = names.index(dims[0].lower()) if len(dims) == 1 and dims[0].lower() in names else None
    if rows and label_at is not None and dims[0].lower() not in {m.lower() for m in table.get("masked") or []}:
        best = max(rows, key=lambda r: r[at])
        out["top"] = {"label": best[label_at], "value": best[at]}
    return out


def _policies(conn, project_dir: Path, user: dict):
    """The masks and row policies that apply to ``user``."""
    from havn.engine.governance.catalog import get_snapshot
    from havn.engine.governance.viewer import Viewer

    return get_snapshot(conn, project_dir).for_viewer(
        Viewer(username=str(user.get("username") or ""), role=str(user.get("role") or "viewer")))


def masked_columns(conn, project_dir: Path, sql: str, columns: list[str], user: dict) -> list[str]:
    """Which of ``columns`` hold masked values for ``user``: a mask, explicit or
    inherited, on a column of that name in a table ``sql`` reads."""
    import sqlglot
    from sqlglot import exp

    policies = _policies(conn, project_dir, user)
    if not policies.masks:
        return []
    read = {(t.db.lower(), t.name.lower()) for t in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Table)}
    hit = {str(m["column_name"]).lower() for m in policies.masks
           if (m["schema_name"].lower(), m["table_name"].lower()) in read}
    return [c for c in columns if c.lower() in hit]


def relations_behind(answer: dict) -> set[str]:
    """Every relation an answer's checks read: its models, their sources and its controls' tables."""
    from havn.engine.wizard.plan import table_refs

    out = {str(m).lower() for m in [*(answer.get("models") or []), *(answer.get("sources") or [])]}
    drill = answer.get("drill") or {}
    for sql in [drill.get("sql"), *(a.get("sql") for a in drill.get("also") or []), *(c.get("sql") for c in answer.get("controls") or [])]:
        if sql:
            out |= table_refs(str(sql))[0]
    out |= {str(ln[s]).lower() for ln in answer.get("links") or [] for s in ("left", "right")}
    return out


def is_limited(conn, project_dir: Path, relations: Iterable[str], user: dict) -> bool:
    """Whether a masking or row policy limits ``user`` on one of ``relations`` or a table under it."""
    policies = _policies(conn, project_dir, user)
    if not policies.subject_to_policies:
        return False
    limited = policies.masked | set(policies.rows) | set(policies.opaque)
    for name in relations:
        schema, _, table = name.partition(".")
        key = (schema, table)
        if key in limited or limited & set(policies.snapshot.catalog.closure(key)):
            return True
    return False


def shown_checks(conn, project_dir: Path, checks: list[dict], answer: dict, user: dict, locale: str) -> list[dict]:
    """``checks`` in ``locale``, as ``user`` may see them.

    The checks compare totals over every row, read as the system. Someone a
    masking or row policy limits on any table behind the answer gets which
    checks there are and how they went, without the figures or names in them.
    """
    from havn.engine.wizard.reconcile import in_locale

    checks = in_locale(checks, locale)
    if is_limited(conn, project_dir, relations_behind(answer), user):
        return [{k: c[k] for k in ("id", "label", "status") if k in c} for c in checks]
    return checks


def checked_against(project_dir: Path, answer: dict, checks: list[dict], sources: Any, locale: str) -> list[str]:
    """What the controls that agree were read from, as a person says it: "regnskapet", or a spreadsheet's own name."""
    from havn.engine.wizard import library
    from havn.engine.wizard.copy import COPY, t
    from havn.engine.wizard.flows.new_source import connections, source_label
    from havn.engine.wizard.plan import table_refs

    agreed = {str(c.get("id")) for c in checks if c.get("status") == "pass"}
    known, out = connections(project_dir), []
    for control in answer.get("controls") or []:
        if f"control_{control.get('id')}" not in agreed:
            continue
        for table in sorted(table_refs(str(control.get("sql") or ""))[0]):
            key = sources.source_of.get(table)
            if key is None:
                continue
            entry = known.get(key)
            src = library.source(entry.get("connector") or "") if entry else None
            shape = f"against.{src.provides}" if src and src.provides else ""
            name = t(shape, locale) if shape in COPY else (
                source_label(key, entry, locale) if entry else sources.name(key, locale))
            if name not in out:
                out.append(name)
    return out


def read_rows(conn, sql: str, user: dict, *, params: dict | None = None, limit: int = RESULT_ROW_CAP) -> dict:
    """Run ``sql`` as ``user`` through the governed read path."""
    from havn.engine.read_path import run_read_query

    result = run_read_query(conn, sql, user=user, params=params, limit=limit, task_label="simple view")
    # The read path keeps DECIMAL as text for /api/query. The simple view sums
    # and compares these, so they become Decimal here and turn into floats only
    # when a response is serialised: a float carries 15 to 17 digits, and a
    # DECIMAL(38,2) total can need more.
    decimal_at = [i for i, t in enumerate(result.column_types) if str(t).upper().startswith("DECIMAL")]
    rows = [list(r) for r in result.rows]
    for r in rows:
        for i in decimal_at:
            if isinstance(r[i], str):
                try:
                    r[i] = Decimal(r[i])
                except InvalidOperation:
                    pass
    return {"columns": result.columns, "column_types": result.column_types, "rows": rows,
            "row_count": result.row_count, "truncated": result.truncated}


def drill_params(answer: dict, row: dict) -> dict:
    """The drill query's parameters from one answer row (``period`` is the grain column)."""
    grain = (answer.get("spec") or {}).get("grain")
    out = {}
    for p in (answer.get("drill") or {}).get("params") or []:
        key = grain if p == "period" else p
        if key not in row:
            raise KeyError(p)
        out[p] = row[key]
    return out


# ---------------------------------------------------------------------------
# Stored reconciliation results
# ---------------------------------------------------------------------------

#: What of a check the person sees; ``summary`` is for repair calls and stays out.
CHECK_FIELDS = ("id", "label", "status", "detail", "left", "right", "difference")


def checks_path(project_dir: Path, slug: str) -> Path:
    if not valid_slug(slug):
        raise KeyError(slug)
    return Path(project_dir) / ".havn" / "wizard" / "checks" / f"{slug}.json"


def built_at(conn, models: list[str]) -> dict[str, str | None]:
    """When each model was last built, as text: the snapshot staleness compares against."""
    from havn.engine.wizard import warehouse

    return {m: (str(v) if (v := warehouse.last_built(conn, m)) is not None else None) for m in models}


def save_checks(project_dir: Path, slug: str, checks: list[dict], *, built: dict | None = None) -> dict:
    """Store checks with the build times they were made against; a later build makes them stale."""
    import json

    data = {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "built_at": built or {},
        "checks": [{k: c[k] for k in CHECK_FIELDS if k in c} for c in checks],
    }
    path = checks_path(project_dir, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return data


def load_checks(project_dir: Path, slug: str) -> dict:
    import json

    path = checks_path(project_dir, slug)
    if not path.is_file():
        return {"checked_at": None, "checks": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked_at": None, "checks": []}


def delete_checks(project_dir: Path, slug: str) -> None:
    path = checks_path(project_dir, slug)
    if path.is_file():
        path.unlink()


def as_plan(answer: dict) -> dict:
    """The answer file in the shape :func:`havn.engine.wizard.reconcile.reconcile` reads."""
    from havn.engine.wizard.plan import ANSWER_EXTRAS

    return {"answer": {k: answer.get(k) for k in ("spec", "chart", *ANSWER_EXTRAS)},
            "drill": answer.get("drill") or {}, "controls": answer.get("controls") or [],
            "links": answer.get("links") or [], "accepts_zero": bool(answer.get("accepts_zero"))}
