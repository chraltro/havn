"""Changing an answer that exists: what the model sent back, put together with the plan it was asked to change.

The model answers with the parts that change. The rest is taken over here and
not written again, so what nobody asked about stays as it was to the letter.
The answer that stands keeps its files until the new one is confirmed, so a
file that changed gets a free name, and what reads it follows.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import yaml

from havn.engine.ai.spec import spec_of
from havn.engine.semantic import load_metrics
from havn.engine.sql_rewrite import rewrite_table_refs
from havn.engine.wizard import library
from havn.engine.wizard.plans import plan as plans

#: Parts of a plan that only decide how the answer reads. They need no new calculation.
_WORDS = ("title", "summary", "steps", "assumptions")
_ANSWER_LOOKS = ("slug", "chart", "opens", "unit", "labels", "caveat", "scope", "period")
_SPEC_LOOKS = ("order_by", "limit")


def metric_entries(f: dict) -> list[dict]:
    raw = plans.plain_yaml(str(f.get("content") or "")) if str(f.get("path") or "").startswith("metrics/") else None
    entries = raw.get("metrics") if isinstance(raw, dict) else None
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def _refs(sql: Any) -> set[str]:
    return plans.table_refs(str(sql or ""))[0]


def without_unused_files(plan: dict) -> dict:
    """``plan`` without the files its answer no longer needs."""
    files = [f for f in plan.get("files") or [] if isinstance(f, dict)]
    by_model = {plans.model_name(str(f.get("path") or "")): f for f in files}
    by_model.pop(None, None)
    asked = set(spec_of(plan.get("answer")).metrics)
    metrics = [f for f in files if any(e.get("name") in asked for e in metric_entries(f))]
    queue = [str(e.get("model") or "").lower() for f in metrics for e in metric_entries(f)]
    queue += _refs((plan.get("drill") or {}).get("sql"))
    needed: set[str] = set()
    while queue:
        name = queue.pop()
        if name in needed or name not in by_model:
            continue
        needed.add(name)
        queue += _refs(plans.sql_body(str(by_model[name].get("content") or "")))

    def kept(f: dict) -> bool:
        path = str(f.get("path") or "")
        if path.startswith("tests/unit/"):
            return any(name in str(f.get("content") or "").lower() for name in needed)
        name = plans.model_name(path)
        return name in needed if name else f in metrics or not path.startswith("metrics/")

    # Nothing to go by when the metrics cannot be read: the static checks say what is wrong.
    return {**plan, "files": [f for f in files if kept(f)]} if metrics else plan


def merge(before: dict, change: dict) -> dict:
    """``before`` with what ``change`` gives put in its place; both as the model writes plans."""
    out = {**before, **{k: v for k, v in change.items() if k not in ("files", "answer")}}
    files = {str(f.get("path")): f for f in before.get("files") or []}
    files.update({str(f.get("path")): f for f in change.get("files") or []})
    out["files"] = list(files.values())
    answer = {**(before.get("answer") or {}), **(change.get("answer") or {})}
    out["answer"] = {k: v for k, v in answer.items() if v is not None}
    metrics = [str(m).lower() for m in spec_of(out["answer"]).metrics]
    drill = dict(out.get("drill") or {})
    if drill.get("also"):
        drill["also"] = [a for a in drill["also"] if str(a.get("metric")).lower() in metrics[1:]]
        out["drill"] = drill
    out["controls"] = [c for c in out.get("controls") or [] if not c.get("metric") or str(c["metric"]).lower() in metrics]
    if not out.get("links"):
        out.pop("links", None)
    return without_unused_files(out)


def _calculation(plan: dict) -> dict:
    answer = plan.get("answer") or {}
    return {
        "files": {f["path"]: str(f.get("content") or "").replace("\r\n", "\n").strip() for f in plan.get("files") or []},
        "answer": {k: v for k, v in answer.items() if k not in (*_ANSWER_LOOKS, "spec") and v is not None},
        "spec": {k: v for k, v in (answer.get("spec") or {}).items() if k not in _SPEC_LOOKS and v},
        **{k: plan.get(k) or None for k in ("drill", "controls", "links")},
    }


def only_looks(before: dict, after: dict) -> bool:
    """Whether the numbers of ``after`` are those of ``before``: only words, chart, order or unit differ."""
    return _calculation(before) == _calculation(after)


def take_looks(plan: dict, after: dict) -> dict:
    """``plan`` with the words, chart and order of ``after``, and its own calculation."""
    answer, new = dict(plan["answer"]), after["answer"]
    for key in _ANSWER_LOOKS[1:]:
        answer.pop(key, None)
        if new.get(key) is not None:
            answer[key] = new[key]
    answer["spec"] = {**answer["spec"], **{k: new["spec"][k] for k in _SPEC_LOOKS if k in new["spec"]}}
    return {**plan, **{k: after[k] for k in _WORDS if k in after}, "answer": answer}


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


def same(a: str, b: str) -> bool:
    return library.same_content(a.strip(), b.strip())


def metric_names(project_dir: Path, but: set[str]) -> set[str]:
    """Every metric of the project, apart from those in the files ``but``."""
    return {n for n, m in load_metrics(project_dir)[0].items() if f"metrics/{m.source_path}" not in but}


def with_names(plan: dict, files: dict[str, str], metrics: dict[str, str]) -> dict:
    """``plan`` with its files and metrics under other names, in everything that reads them."""
    for path, new in files.items():
        plan = (_rename_model(plan, path, new) if plans.model_name(path) else
                {**plan, "files": [{**f, "path": new} if f["path"] == path else f for f in plan["files"]]})
    for old, new in metrics.items():
        plan = _rename_metric(plan, old, new)
    return plan


def moved_to(before: dict, after: dict) -> tuple[dict[str, str], dict[str, str]]:
    """``{new: old}`` of the files and of the metrics :func:`with_free_names` gave another name."""
    pairs = list(zip(before.get("files") or [], after.get("files") or []))
    files = {b["path"]: a["path"] for a, b in pairs if a["path"] != b["path"]}
    both = [names for a, b in pairs for names in zip(metric_entries(a), metric_entries(b))]
    metrics = {y["name"]: x["name"] for x, y in both if x.get("name") != y.get("name")}
    return files, metrics


def _next(name: str, free: Callable[[str], bool]) -> str:
    """``revenue`` → ``revenue_2``, ``revenue_2`` → ``revenue_3``: the first that is free."""
    m = re.fullmatch(r"(.+?)_(\d{1,3})", name)
    base, n = (m.group(1), int(m.group(2))) if m and int(m.group(2)) > 1 else (name, 1)
    while True:
        n += 1
        if free(f"{base}_{n}"):
            return f"{base}_{n}"


def _with_table(sql: str, old: str, new: str) -> str:
    return rewrite_table_refs(sql, {old: new}) if old in _refs(sql) else sql


def _with_directives(content: str, sql: str) -> str:
    """The model file ``content`` with ``sql`` as its query."""
    lines = [ln for ln in content.split("\n") if plans.DIRECTIVE_RE.match(ln)]
    return "\n".join(lines) + f"\n\n{sql}\n"


def _rename_model(plan: dict, path: str, new_path: str) -> dict:
    old, new = str(plans.model_name(path)), str(plans.model_name(new_path))
    files = []
    for f in plan["files"]:
        content = str(f.get("content") or "")
        if f["path"].endswith(".sql"):
            body = plans.sql_body(content)
            if old in _refs(body):
                content = _with_directives(content, _with_table(body, old, new))
        elif old in content.lower():
            content = re.sub(rf"\b{re.escape(old)}\b", new, content, flags=re.IGNORECASE)
        files.append({"path": new_path if f["path"] == path else f["path"], "content": content})
    drill = dict(plan.get("drill") or {})
    if drill.get("sql"):
        drill["sql"] = _with_table(str(drill["sql"]), old, new)
    if drill.get("also"):
        drill["also"] = [{**a, "sql": _with_table(str(a["sql"]), old, new)} if a.get("sql") else a for a in drill["also"]]
    answer = plan.get("answer") or {}
    if (held := answer.get("statement")) and str(held.get("list")).lower() == old:
        plan = {**plan, "answer": {**answer, "statement": {**held, "list": new}}}
    return {**plan, "files": files, "drill": drill}


def _rename_metric(plan: dict, old: str, new: str) -> dict:
    def swap(value: Any) -> Any:
        if isinstance(value, list):
            return [swap(v) for v in value]
        if isinstance(value, dict):
            return {**value, **({"field": swap(value["field"])} if "field" in value else {})}
        if isinstance(value, str) and re.fullmatch(rf"{re.escape(old)}(\s.*)?", value):
            return new + value[len(old):]
        return value

    answer = dict(plan["answer"])
    answer["spec"] = {**answer["spec"], **{k: swap(answer["spec"][k]) for k in ("metrics", "order_by") if k in answer["spec"]}}
    if isinstance(answer.get("chart"), dict):
        answer["chart"] = {k: swap(v) if k != "type" else v for k, v in answer["chart"].items()}
    def keys(value: Any) -> Any:
        # The words of a saved or a ready plan are one level down, under their language.
        return ({new if str(k).lower() == old.lower() else k: keys(v) if isinstance(v, dict) else v for k, v in value.items()}
                if isinstance(value, dict) else value)

    answer.update({k: keys(answer[k]) for k in ("labels", "units") if answer.get(k)})
    controls = [{**c, "metric": swap(c["metric"])} if c.get("metric") else c for c in plan.get("controls") or []]
    files = []
    for f in plan["files"]:
        entries = metric_entries(f)
        if any(e.get("name") == old for e in entries):
            named = [{**e, "name": new} if e.get("name") == old else e for e in entries]
            f = {**f, "content": yaml.safe_dump({"metrics": named}, sort_keys=False, allow_unicode=True)}
        files.append(f)
    drill = dict(plan.get("drill") or {})
    if drill.get("also"):
        drill["also"] = [{**a, "metric": swap(a.get("metric"))} for a in drill["also"]]
    return {**plan, "answer": answer, "controls": controls, "files": files, "drill": drill}


def with_free_names(plan: dict, ctx: plans.PlanContext, reserved: dict[str, str]) -> dict:
    """``plan`` with another name for each file and metric whose name is somebody else's, or the standing answer's.

    The same object when every name is free, also for a file that is there already to the letter.

    ``reserved`` maps the paths the ready questions write to what they write
    there: a changed copy under one of those names would stand in their way.
    """
    def on_disk(path: str) -> str | None:
        p = ctx.project_dir / path
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def free(path: str) -> bool:
        name = plans.model_name(path)
        return (on_disk(path) is None and path not in reserved and path not in here
                and name not in ctx.existing_models and name not in ctx.existing_relations)

    def taken(f: dict) -> bool:
        path, content, name = f["path"], str(f.get("content") or ""), plans.model_name(f["path"])
        if path in reserved and not library.same_content(reserved[path], content):
            return True
        if path in ctx.session_files:
            return False
        if (there := on_disk(path)) is not None:
            return not library.same_content(there, content)
        return bool(name) and (name in ctx.existing_models or name in ctx.existing_relations)

    def move(plan: dict) -> dict:
        while moved := next((f for f in plan["files"] if plans.PATH_RE.fullmatch(str(f.get("path") or "")) and taken(f)), None):
            path = moved["path"]
            here.update(f["path"] for f in plan["files"])
            folder, _, file = path.rpartition("/")
            stem, dot, ext = file.partition(".")
            new = f"{folder}/{_next(stem, lambda s: free(f'{folder}/{s}{dot}{ext}'))}{dot}{ext}"
            plan = (_rename_model(plan, path, new) if plans.model_name(path) else
                    {**plan, "files": [{**f, "path": new} if f is moved else f for f in plan["files"]]})
        return plan

    here: set[str] = set()
    theirs = {str(e.get("name")) for path,
              content in reserved.items() for e in metric_entries({"path": path, "content": content})}
    plan = move(plan)
    names = {str(e.get("name")) for f in plan["files"] for e in metric_entries(f)}
    for f in list(plan["files"]):
        there = on_disk(f["path"])
        if there is not None and library.same_content(there, str(f.get("content") or "")):
            continue
        for e in metric_entries(f):
            old = str(e.get("name"))
            # A ready question's own file holds a name that is reserved for it.
            if old in ctx.existing_metrics or (old in theirs and f["path"] not in reserved):
                new = _next(old, lambda n: n not in ctx.existing_metrics and n not in names and n not in theirs)
                names.add(new)
                plan = _rename_metric(plan, old, new)
    # A ready question's file with another metric in it is no longer that file.
    return move(plan)


# ---------------------------------------------------------------------------
# A saved answer
# ---------------------------------------------------------------------------


def saved_plan(project_dir: Path, answer: dict) -> dict | None:
    """The plan of a saved answer, with its models and metrics as they are on disk now.

    None when a file is gone or was made some other way: there is then no
    whole plan to change, and the question is planned again from its words.
    """
    files = []
    for name in answer.get("models") or []:
        path = f"transform/{str(name).replace('.', '/', 1)}.sql"
        if not plans.PATH_RE.fullmatch(path) or not (project_dir / path).is_file():
            return None
        files.append({"path": path, "content": (project_dir / path).read_text(encoding="utf-8")})
    metrics, _ = load_metrics(project_dir)
    asked = spec_of(answer).metrics
    if not files or not asked or any(m not in metrics for m in asked):
        return None
    for path in dict.fromkeys(f"metrics/{metrics[m].source_path}" for m in asked):
        content = (project_dir / path).read_text(encoding="utf-8")
        entries = metric_entries({"path": path, "content": content})
        mine = [e for e in entries if e.get("name") in asked]
        if len(mine) < len(entries) or not plans.PATH_RE.fullmatch(path):
            # The file holds somebody's other metrics too. Only this answer's belong to the plan.
            path = path if plans.PATH_RE.fullmatch(path) else f"metrics/{asked[0]}.yml"
            content = yaml.safe_dump({"metrics": mine}, sort_keys=False, allow_unicode=True)
        files.append({"path": path, "content": content})
    kept = {k: answer[k] for k in ("spec", "chart", *plans.ANSWER_EXTRAS) if answer.get(k) is not None}
    return {
        **{k: answer.get(k) or ([] if k in ("steps", "assumptions") else "") for k in _WORDS},
        "files": files,
        "answer": {"slug": answer["slug"], **kept},
        "drill": answer.get("drill") or {},
        "controls": answer.get("controls") or [],
        **{k: answer[k] for k in ("links", "accepts_zero") if answer.get(k)},
    }
