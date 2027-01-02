"""The registry: what the wizard has learned, shared between workspaces.

``HAVN_REGISTRY_DIR`` points at it, by default ``<project>/.havn/registry``.
On a host with many workspaces the variable points every workspace at one
shared directory, so nothing here may carry a workspace's data or names.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
from pathlib import Path

import sqlglot
import yaml
from sqlglot import exp

from havn.clock import now_utc
from havn.engine.ai.gate import scrub_text
from havn.engine.wizard.library import LibraryError, parse_playbook, playbooks
from havn.engine.wizard.plans.plan import sql_body
from havn.engine.wizard.sessions import private_dir

_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}")
_append_lock = threading.Lock()
MAX_REQUEST_TEXT = 500


def registry_dir(project_dir: Path) -> Path:
    raw = os.environ.get("HAVN_REGISTRY_DIR", "").strip()
    return Path(raw) if raw else Path(project_dir) / ".havn" / "registry"


def inbox_dir(project_dir: Path) -> Path:
    return registry_dir(project_dir) / "inbox"


def ignore_inbox(project_dir: Path) -> None:
    """Keep an inbox that is there out of git: havn writes in it by itself, and it is nobody's change."""
    if inbox_dir(project_dir).is_dir():
        try:
            private_dir(inbox_dir(project_dir))
        except OSError:
            logging.getLogger("havn.wizard").warning("Could not keep the registry's inbox out of git", exc_info=True)


def requests_path(project_dir: Path) -> Path:
    return inbox_dir(project_dir) / "requests.jsonl"


def append_request(project_dir: Path, kind: str, text: str | None) -> None:
    """One line in ``inbox/requests.jsonl``: what someone asked for that we could not do."""
    line = {
        "at": now_utc(),
        "kind": kind,
        "text": scrub_text(text or "", [])[:MAX_REQUEST_TEXT],
    }
    path = requests_path(project_dir)
    try:
        private_dir(path.parent)
        with _append_lock, path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        # The registry may be a shared folder that is gone; the user's own work goes on.
        logging.getLogger("havn.wizard").warning("Could not write to %s", path, exc_info=True)


def playbooks_dir(project_dir: Path) -> Path:
    return registry_dir(project_dir) / "playbooks"


def candidates_dir(project_dir: Path) -> Path:
    return inbox_dir(project_dir) / "playbooks"


def _load_dir(folder: Path) -> dict:
    """Every readable playbook in ``folder``; a broken file is skipped, never fatal."""
    out = {}
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("*.yml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise LibraryError("not a mapping")
            pb = parse_playbook(raw, path.name, str(path))
        except (OSError, yaml.YAMLError, LibraryError, ValueError, TypeError) as e:
            logging.getLogger("havn.wizard").warning("Skipping registry playbook %s: %s", path.name, e)
            continue
        out[pb.id] = pb
    return out


def _find(folder: Path, playbook_id: str) -> Path | None:
    path = folder / f"{playbook_id}.yml"
    return path if _ID_RE.fullmatch(playbook_id or "") and path.is_file() else None


def candidates(project_dir: Path) -> dict:
    """``inbox/playbooks/``: offered to nobody until a person approves them."""
    return _load_dir(candidates_dir(project_dir))


def entry(project_dir: Path, playbook_id: str) -> tuple[str, dict]:
    """A registry file as ``("candidate" | "approved", its contents)``; KeyError when there is none."""
    for state, folder in (("candidate", candidates_dir(project_dir)), ("approved", playbooks_dir(project_dir))):
        path = _find(folder, playbook_id)
        if path:
            return state, yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raise KeyError(playbook_id)


def requests(project_dir: Path) -> list[dict]:
    """What people asked for that could not be done, oldest first."""
    path = requests_path(project_dir)
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def problems_elsewhere(raw: dict) -> list[str]:
    """Why a candidate would not build in a workspace that has only the data it requires."""

    from havn.engine.wizard.plans.plan import PlanContext
    from havn.engine.wizard.plans.plan_check import check_plan

    try:
        pb = parse_playbook(raw, f"{raw.get('id')}.yml", "the candidate")
    except (LibraryError, ValueError, TypeError) as e:
        return [str(e)]
    with tempfile.TemporaryDirectory() as empty:
        ctx = PlanContext(project_dir=Path(empty), source_tables={str(r["table"]).lower() for r in pb.requires},
                          existing_models=set(), existing_metrics=set(), playbook=True)
        return [f["summary"] for f in check_plan(pb.plan, ctx)]


class NotApproved(Exception):
    """The candidate stays in the inbox; the message says why."""


def approve(project_dir: Path, playbook_id: str, *, reviewed: bool = False) -> Path:
    """Move a candidate into ``playbooks/``, where every workspace that has its data is offered it."""
    path = _find(candidates_dir(project_dir), playbook_id)
    if path is None:
        raise KeyError(playbook_id)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    # Recomputed, not read: someone may have edited the plan since it was written.
    review = review_items(raw.get("plan") or {})
    if review and not reviewed:
        raise NotApproved(f"These values in the plan may be one customer's data: {', '.join(review)}.")
    problems = problems_elsewhere(raw)
    if problems:
        raise NotApproved("It would not build in another workspace. " + " ".join(problems))
    target = playbooks_dir(project_dir) / path.name
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(path, target)
    return target


def reject(project_dir: Path, playbook_id: str) -> None:
    """Delete a candidate. An approved playbook is not touched."""
    path = _find(candidates_dir(project_dir), playbook_id)
    if path is None:
        raise KeyError(playbook_id)
    path.unlink()


def approved_playbooks(project_dir: Path) -> dict:
    """``registry/playbooks/``: offered to every workspace that meets their requirements."""
    return _load_dir(playbooks_dir(project_dir))


def all_playbooks(project_dir: Path) -> dict:
    """The built-in playbooks and the approved ones; on an id clash the registry wins."""
    out = dict(playbooks())
    out.update(approved_playbooks(project_dir))
    return out


# ---------------------------------------------------------------------------
# Candidates
# ---------------------------------------------------------------------------

# An apostrophe inside a word ("the customer's name") opens nothing, and no string runs over a line's end.
_YAML_STRING_RE = re.compile(r"(?<!\w)'((?:[^'\n]|'')*)'(?!\w)|\"((?:[^\"\\]|\\.)*)\"")
_LONG_NUMBER_RE = re.compile(r"\d{5,}")


def _plan_sql(plan: dict) -> list[str]:
    out = [sql_body(str(f.get("content") or "")) for f in plan.get("files") or []
           if str(f.get("path") or "").endswith(".sql")]
    if (plan.get("drill") or {}).get("sql"):
        out.append(str(plan["drill"]["sql"]))
    out += [str(c.get("sql") or "") for c in plan.get("controls") or []]
    out += [f"SELECT {ln[a]} FROM {ln[a.split('_')[0]]}" for ln in plan.get("links") or []
            for a in ("left_amount", "right_amount", "left_where") if ln.get(a)]
    return [s for s in out if s.strip()]


def derive_requires(plan: dict, columns: dict[str, set[str]]) -> list[dict]:
    """The bronze and landing tables, and their columns, the plan's SQL reads.

    ``columns`` maps ``schema.table`` to the columns the warehouse has; a
    column counts when the SQL names it and the table it reads has it.
    """
    found: dict[str, set[str]] = {}
    for sql in _plan_sql(plan):
        try:
            tree = sqlglot.parse_one(re.sub(r"\$([A-Za-z_]\w*)", "NULL", sql), read="duckdb")
        except sqlglot.errors.SqlglotError:
            continue
        named = {c.name.lower() for c in tree.find_all(exp.Column) if c.name}
        for t in tree.find_all(exp.Table):
            key = f"{(t.db or '').lower()}.{(t.name or '').lower()}"
            if key.split(".")[0] not in ("bronze", "landing") or key not in columns:
                continue
            found.setdefault(key, set()).update(named & {c.lower() for c in columns[key]})
    for ln in plan.get("links") or []:
        for side in ("left", "right"):
            if (key := str(ln[side]).lower()) in columns:
                found.setdefault(key, set()).add(str(ln[f"{side}_column"]).lower())
    return [{"table": k, "columns": sorted(v)} for k, v in sorted(found.items())]


def review_items(plan: dict) -> list[str]:
    """Every string literal and every number of five or more digits in the plan's SQL, assertions and
    metrics, and the same in its texts: quoted words, long numbers and column docs.

    A literal may be one customer's data; a person reads each before the
    candidate is offered to anyone else.
    """
    items: list[str] = []
    for sql in _plan_sql(plan):
        try:
            tree = sqlglot.parse_one(re.sub(r"\$([A-Za-z_]\w*)", "NULL", sql), read="duckdb")
        except sqlglot.errors.SqlglotError:
            items += [m.group(1) if m.group(1) is not None else m.group(2) for m in _YAML_STRING_RE.finditer(sql)]
            items += _LONG_NUMBER_RE.findall(sql)
            continue
        for lit in tree.find_all(exp.Literal):
            if lit.is_string:
                items.append(str(lit.this))
            elif _LONG_NUMBER_RE.search(str(lit.this)):
                items.append(str(lit.this))
    for f in plan.get("files") or []:
        text = str(f.get("content") or "")
        if not str(f.get("path") or "").endswith(".yml"):
            directives = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("@")]
            items += [ln.partition(":")[2].strip() for ln in directives if ln.startswith("@col")]
            text = "\n".join(ln for ln in directives if not ln.startswith(("@col", "@config")))
        items += _quoted_and_long(text)
    items += _quoted_and_long("\n".join(_texts(plan)))
    comparison = (plan.get("answer") or {}).get("comparison") or {}
    items += [str(comparison[k]) for k in ("period", "compared_with") if comparison.get(k)]
    return [i for i in dict.fromkeys(items) if i.strip()]


def _quoted_and_long(text: str) -> list[str]:
    return ([m.group(1) if m.group(1) is not None else m.group(2) for m in _YAML_STRING_RE.finditer(text)]
            + _LONG_NUMBER_RE.findall(text))


def _texts(plan: dict) -> list[str]:
    """The plan's own words in every language: what a person in another workspace would read."""
    def strings(value) -> list[str]:
        if isinstance(value, dict):
            return [s for v in value.values() for s in strings(v)]
        if isinstance(value, list):
            return [s for v in value for s in strings(v)]
        return [value] if isinstance(value, str) else []

    comparison = (plan.get("answer") or {}).get("comparison") or {}
    labels = [c.get("label") for c in plan.get("controls") or []]
    labels += [ln.get(k) for ln in plan.get("links") or [] for k in ("rows", "finds")]
    return strings([plan.get(k) for k in ("title", "summary", "steps", "assumptions")] + labels
                   + [(plan.get("answer") or {}).get(k) for k in ("labels", "caveat", "scope")]
                   + [comparison.get("name")] + [p.get("label") for p in comparison.get("parts") or []]
                   + [(comparison.get("by") or {}).get("label")])


def with_models_it_reads(plan: dict, models: list, project_dir: Path) -> dict:
    """``plan`` with the project's own models it builds on, and theirs, added to its files.

    A plan may read a model an earlier answer left behind. Another workspace
    does not have that model, so the candidate brings it along. A bronze table
    is not copied: it is in ``requires``.
    """
    from havn.engine.wizard.plans.plan import model_name, sql_body, table_refs

    by_name = {m.full_name.lower(): m for m in models if not getattr(m, "is_python", False)}
    files = list(plan.get("files") or [])
    have = {model_name(str(f.get("path") or "")) for f in files}
    queue = _plan_sql(plan)
    added = []
    while queue:
        refs, _ = table_refs(re.sub(r"\$([A-Za-z_]\w*)", "NULL", queue.pop()))
        for ref in sorted(refs - have):
            m = by_name.get(ref)
            if m is None or ref.split(".")[0] in ("bronze", "landing"):
                continue
            have.add(ref)
            content = m.path.read_text(encoding="utf-8")
            added.append({"path": m.path.relative_to(project_dir).as_posix(), "content": content})
            queue.append(sql_body(content))
    return {**plan, "files": added + files} if added else plan


def _without_look(plan: dict) -> dict:
    """``plan`` without how its chart is to look: a colour can be for a customer, by name."""
    answer = plan.get("answer") or {}
    chart = answer.get("chart")
    if not isinstance(chart, dict) or "look" not in chart:
        return plan
    return {**plan, "answer": {**answer, "chart": {k: v for k, v in chart.items() if k != "look"}}}


def write_candidate(project_dir: Path, plan: dict, *, goal: str, locale: str, session_id: str,
                    columns: dict[str, set[str]]) -> Path:
    """A playbook candidate from a plan the model built and the user confirmed.

    Offered to nobody until a person approves it. It holds the plan, what it
    requires, the goal as its example and the review list: no rows, samples,
    secrets, workspace or user name.
    """
    slug = str((plan.get("answer") or {}).get("slug") or "answer")
    slug = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")[:60] or "answer"
    cid = f"{slug}-{session_id}".replace("_", "-")
    data = {
        "id": cid,
        "version": 1,
        "provider": None,
        "requires": derive_requires(plan, columns),
        "examples": {locale: [scrub_text(goal or "", [])[:MAX_REQUEST_TEXT]]},
        "review": review_items(plan),
        # That a zero is right was said about this workspace's data.
        "plan": _without_look({k: v for k, v in plan.items() if k != "accepts_zero"}),
    }
    private_dir(inbox_dir(project_dir))
    folder = candidates_dir(project_dir)
    folder.mkdir(exist_ok=True)
    path = folder / f"{cid}.yml"
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, path)
    return path
