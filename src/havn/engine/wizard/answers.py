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
from typing import Any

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
        "spec": plan["answer"]["spec"],
        "chart": plan["answer"].get("chart"),
        "drill": plan.get("drill"),
        "controls": plan.get("controls"),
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
    from havn.engine.ai.spec import QuerySpec, compile_spec

    return compile_spec(QuerySpec.from_dict(answer["spec"]), metrics)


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
    return {"answer": {"spec": answer["spec"], "chart": answer.get("chart")},
            "drill": answer.get("drill") or {}, "controls": answer.get("controls") or []}
