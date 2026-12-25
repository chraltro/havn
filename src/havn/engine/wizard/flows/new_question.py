"""Flow ``new_question``: from what someone wants to know to a checked number.

goal → planning (→ clarify) → plan_review → building → result → schedule →
question_done, with problem. A ready question (a playbook) never calls a
model. A question in the user's own words is routed, and when no playbook
fits, the model writes a plan; the static checks, verification, the build
and reconciliation decide whether it stands. A plan that fails is repaired
at most ``max_repair_rounds`` times, then everything it wrote is undone.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from havn.engine.wizard import jobs, library
from havn.engine.wizard import plan as plans
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import (
    Answer,
    Ctx,
    Flow,
    Go,
    State,
    WizardProblem,
    problem,
    register_flow,
)
from havn.engine.wizard.steps import action, make_step

if TYPE_CHECKING:
    from havn.engine.wizard.parts import SourceMap

logger = logging.getLogger("havn.wizard")

#: Held while a session decides which files it may write, reuse or remove, and
#: does it: two sessions can build the same question at the same moment.
_files_lock = threading.RLock()

MAX_PLAYBOOK_OPTIONS = 12
MAX_CLARIFY_ROUNDS = 2
MAX_CHANGE_ROUNDS = 3
#: ``(id, copy key, cron)``; ``None`` means the job only runs when asked.
SCHEDULES = (
    ("daily", "schedule.daily", "0 6 * * *"),
    ("weekly", "schedule.weekly", "0 6 * * 1"),
    ("hourly", "schedule.hourly", "0 * * * *"),
    ("manual", "schedule.manual", None),
)
BUILD_TASKS = (("write", "task.write"), ("check", "task.check"), ("build", "task.build"),
               ("reconcile", "task.reconcile"))


class CannotAnswer(Exception):
    """The builder says that the data lacks something the question needs, and what can be asked instead."""

    def __init__(self, reason: str, alternatives: list[str]):
        super().__init__(reason)
        self.reason = reason
        self.alternatives = alternatives


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _username(ctx: Ctx) -> str:
    return str(ctx.user.get("username") or "local")


def _workspace(ctx: Ctx) -> dict[str, set[str]]:
    """``schema.table`` → column names, for every bronze and landing relation."""
    from havn.engine.wizard import warehouse

    with ctx.rt.read_cursor() as cur:
        return warehouse.source_columns(cur) if cur is not None else {}


def _sources(ctx: Ctx, columns: dict[str, set[str]]) -> SourceMap:
    from havn.engine.wizard.parts import source_map

    return source_map(ctx.rt.project_dir, _models(ctx), columns)


def _all_playbooks(ctx: Ctx) -> dict:
    from havn.engine.wizard import registry

    return registry.all_playbooks(ctx.rt.project_dir)


def _eligible(ctx: Ctx, columns: dict[str, set[str]]) -> list:
    return [pb for pb in _all_playbooks(ctx).values() if library.is_eligible(pb, columns)]


def _models(ctx: Ctx) -> list:
    from havn.engine.transform.discovery import discover_all_models

    return discover_all_models(ctx.rt.project_dir, ctx.rt.config())


def _plan_context(ctx: Ctx, columns: dict[str, set[str]], *, playbook: bool) -> plans.PlanContext:
    from havn.engine.semantic import load_metrics

    metrics, _ = load_metrics(ctx.rt.project_dir)
    # What the session built last is removed before the next build, so a new
    # plan may use its names again and may not read its models.
    build = ctx.data.get("build") or {}
    own = _owned(build) - _used_elsewhere(ctx, build)
    own_models = {plans.model_name(p) for p in own}
    return plans.PlanContext(
        project_dir=ctx.rt.project_dir,
        source_tables=set(columns),
        existing_models={m.full_name.lower() for m in _models(ctx)} - own_models,
        existing_metrics={n for n, m in metrics.items() if f"metrics/{m.source_path}" not in own},
        existing_relations=_built_relations(ctx) - own_models,
        session_files=own,
        playbook=playbook,
        sources=_sources(ctx, columns),
    )


def _built_relations(ctx: Ctx) -> set[str]:
    """``schema.name`` of every silver and gold table and view in the warehouse."""
    from havn.engine.wizard import warehouse

    with ctx.rt.read_cursor() as cur:
        return {f"{schema}.{t.lower()}" for schema in ("silver", "gold")
                for t in warehouse.tables_in(cur, schema)} if cur is not None else set()


def _identifiers(ctx: Ctx) -> list[str]:
    return list(ctx.data.get("idents") or [])


def _remember_names(ctx: Ctx, columns: dict[str, set[str]], plan: dict | None) -> None:
    """Names ``scrub_text`` may leave in a message: tables, columns, models and metrics."""
    names: set[str] = set()
    for key, cols in columns.items():
        names.add(key)
        names |= cols
    if plan:
        names |= set(plans.plan_models(plan))
        names |= set((plan.get("answer") or {}).get("spec", {}).get("metrics") or [])
        names |= set((plan.get("answer") or {}).get("spec", {}).get("dimensions") or [])
    ctx.data["idents"] = sorted(names)


def _scrub(ctx: Ctx, text: Any) -> str:
    from havn.engine.ai.gate import scrub_text

    return scrub_text(str(text or ""), _identifiers(ctx))


def _call(ctx: Ctx, purpose: str, system: str, payload: dict, schema: dict, tier: str) -> dict:
    from havn.engine.wizard import llm
    from havn.engine.wizard.config import load_wizard_config

    wizard = load_wizard_config(ctx.rt.config())
    with ctx.rt.write_cursor() as cur:
        return llm.call(purpose, system=system, payload=payload, schema=schema, session=ctx.session,
                        conn=cur, tier=tier, provider=ctx.rt.provider, cap=wizard.monthly_token_cap)


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return None
    return value


def _same_on_disk(project_dir: Path, f: dict) -> bool:
    path = Path(project_dir) / str(f.get("path") or "")
    return path.is_file() and library.same_content(path.read_text(encoding="utf-8"), str(f.get("content") or ""))


def _fail_message(ctx: Ctx, key: str, failures: list[dict]) -> str:
    """The problem text: what failed, in words that have passed through ``scrub_text``."""
    shown = "; ".join(str(f.get("detail") or f.get("summary") or f.get("check")) for f in failures[:3])
    return ctx.t(key) + (f" {shown}" if shown else "")


# ---------------------------------------------------------------------------
# Undo
# ---------------------------------------------------------------------------


def _digest(content: str) -> str:
    import hashlib

    return hashlib.sha256(content.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _owned(build: dict) -> set[str]:
    """The files ``build`` answers for: those it wrote, and those it took over from another session's build."""
    return set(build.get("created_files") or []) | set(build.get("adopted") or [])


def _used_elsewhere(ctx: Ctx, build: dict) -> set[str]:
    """Which files of ``build`` something else needs by now: a saved answer, another
    session's build, or a model or metric that is not part of the build. A file needed by
    one of those is needed too."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers

    owned = _owned(build)
    if not owned:
        return set()
    project_dir = ctx.rt.project_dir
    models = {plans.model_name(p): p for p in owned if plans.model_name(p)}
    metrics, _ = load_metrics(project_dir)
    metric_file = {n: f"metrics/{m.source_path}" for n, m in metrics.items()}
    used: set[str] = set()
    for a in answers.list_answers(project_dir):
        used |= {models[m] for m in answers.relations_behind(a) if m in models}
        used |= {metric_file.get(m, "") for m in (a.get("spec") or {}).get("metrics") or []}
    for other, plan in _other_builds(ctx):
        used |= _owned(other) | set(other.get("reused") or [])
        used |= {models[m] for m in answers.relations_behind(plan) if m in models}
    reads = {m.full_name.lower(): {d.lower() for d in m.depends_on} for m in _models(ctx)}
    for name, deps in reads.items():
        if name not in models:
            used |= {models[d] for d in deps if d in models}
    for n, m in metrics.items():
        if metric_file[n] not in owned and m.model.lower() in models:
            used.add(models[m.model.lower()])
    used &= owned
    queue = list(used)
    while queue:
        path = queue.pop()
        needs = set(reads.get(plans.model_name(path) or "", ()))
        needs |= {m.model.lower() for n, m in metrics.items() if metric_file[n] == path}
        for p in {models[d] for d in needs if d in models} - used:
            used.add(p)
            queue.append(p)
    return used


def _other_builds(ctx: Ctx) -> list[tuple[dict, dict]]:
    """The build and the plan of every other session that has one."""
    from havn.engine.wizard import sessions

    return [(s.data["build"], s.data.get("plan") or {}) for s in sessions.all_sessions(ctx.rt.project_dir)
            if s.id != ctx.session.id and s.data.get("build")]


def undo_build(ctx: Ctx) -> None:
    """Remove what this session's last build created: files, then relations.

    The files go through a change set applied with force; the tables and views
    of the models whose files it removes are dropped through the server's
    write path. A model that existed before the session is never touched,
    because only ``create`` entries of the session's change set are recorded.
    A file something else uses by now, or that someone has edited since,
    stays, and so does its table.
    """
    if not ctx.data.get("build"):
        return
    with _files_lock:
        _undo(ctx, ctx.data["build"])
    ctx.data["build"] = None


def _undo(ctx: Ctx, build: dict) -> None:
    from havn.engine.changesets import (
        ChangeSetError,
        apply_change_set,
        create_change_set,
        discard_change_set,
    )
    from havn.engine.wizard import warehouse

    rt = ctx.rt
    if build.get("applied"):
        kept = _used_elsewhere(ctx, build)
        written = build.get("digests") or {}
        # A model of the same name in another file is somebody else's, and so is its table.
        elsewhere = {m.full_name.lower() for m in _models(ctx)}
        present, gone = [], []
        for p in sorted(_owned(build) - kept):
            path, name = rt.project_dir / p, plans.model_name(p)
            if path.is_file():
                if _digest(path.read_text(encoding="utf-8")) != written.get(p):
                    continue
                present.append(p)
            elif name in elsewhere:
                continue
            if name:
                gone.append(name)
        if present:
            cs = create_change_set(rt.project_dir, [{"path": p, "content": None} for p in present],
                                   source="wizard", title="Undo", session=ctx.session.id)
            apply_change_set(rt.project_dir, cs.id, force=True, user=_username(ctx))
        # Gold before silver, so a relation goes before the ones it reads.
        order = sorted(gone, key=lambda m: (not m.startswith("gold."), m))
        with rt.write_cursor() as cur:
            for model in order:
                schema, name = model.split(".", 1)
                warehouse.drop_relation(cur, schema, name)
        rt.invalidate()
    if build.get("cs"):
        # Refused for one that was applied, which is what it should be.
        try:
            discard_change_set(rt.project_dir, build["cs"])
        except ChangeSetError:
            pass


# ---------------------------------------------------------------------------
# goal
# ---------------------------------------------------------------------------


def _goal_step(ctx: Ctx) -> dict:
    columns = _workspace(ctx)
    if not any(k.startswith("landing.") for k in columns) and not any(k.startswith("bronze.") for k in columns):
        return make_step(
            "goal", "message", ctx.t("goal.title"),
            props={"tone": "info", "text": ctx.t("goal.no_source")},
            actions=[action("connect", ctx.t("goal.connect"), "primary"),
                     action("home", ctx.t("action.home"), "quiet", href="/simple")],
        )
    options = []
    for pb in _eligible(ctx, columns)[:MAX_PLAYBOOK_OPTIONS]:
        examples = pb.examples.get(ctx.locale) or pb.examples.get("en") or []
        options.append({"id": pb.id, "label": pick(pb.plan.get("title"), ctx.locale),
                        "description": pick(pb.plan.get("summary"), ctx.locale) or (examples[0] if examples else None)})
    return make_step(
        "goal", "choice", ctx.t("goal.title"),
        props={"options": options, "multiple": False, "selected": [],
               "text": ctx.data.get("typed")},
        actions=[action("continue", ctx.t("action.continue"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("goal.placeholder")},
    )


def _goal_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "connect":
        return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale))
    build = ctx.data.get("build")
    ctx.data.clear()
    ctx.data.update({"build": build, "clarifications": [], "feedback": [], "clarify_rounds": 0, "change_rounds": 0})
    selected = answer.values.get("selected") or []
    if selected:
        pb = _all_playbooks(ctx).get(selected[0])
        ctx.data.update({"mode": "ready", "playbook_id": selected[0],
                         "goal": pick(pb.plan.get("title"), ctx.locale) if pb else selected[0]})
    else:
        ctx.data.update({"mode": "route", "goal": answer.text or "", "typed": answer.text})
    return Go("planning")


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------


def _planning_step(ctx: Ctx) -> dict:
    return make_step("planning", "progress", ctx.t("planning.title"), props={"tasks": []})


def _planning_tasks(ctx: Ctx) -> list[tuple[str, str]]:
    mode = ctx.data.get("mode")
    if mode == "ready":
        return [("plan_check", "task.plan_check")]
    tasks = [("plan", "task.plan"), ("plan_check", "task.plan_check")]
    return [("route", "task.route")] + tasks if mode == "route" else tasks


def _planning_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    columns = _workspace(ctx)
    _remember_names(ctx, columns, None)
    if ctx.data.get("mode") == "route":
        handle.task("route", "running")
        nxt = _route(ctx, columns)
        handle.task("route", "done")
        if nxt == "clarify":
            return "clarify"
    if ctx.data.get("mode") == "ready":
        handle.task("plan", "done")
        handle.task("plan_check", "running")
        plan = _playbook_plan(ctx, columns)
        handle.task("plan_check", "done")
        ctx.data.update({"plan": plan, "plan_source": "playbook"})
    else:
        try:
            ctx.data["plan"] = _model_plan(ctx, handle, columns)
        except CannotAnswer as e:
            _ask_instead(ctx, e.reason, e.alternatives)
            return "clarify"
        ctx.data["plan_source"] = "model"
        if _ask_about_overlap(ctx, ctx.data["plan"], columns):
            return "clarify"
    _remember_names(ctx, columns, ctx.data["plan"])
    return "plan_review"


def _route(ctx: Ctx, columns: dict[str, set[str]]) -> str:
    """The routing call; sets ``mode`` to ``ready`` or ``build``, or returns ``clarify``."""
    from havn.engine.wizard import prompts
    from havn.engine.wizard.llm import InvalidModelOutput

    offered = _eligible(ctx, columns)
    known = _sources(ctx, columns)
    payload = {
        "text": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "playbooks": library.describe_for_router(offered, ctx.locale),
        "tables": [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
                   for t in sorted(columns)],
    }
    try:
        out = _call(ctx, "route_question", prompts.ROUTE_QUESTION, payload, prompts.ROUTE_QUESTION_SCHEMA, "router")
    except InvalidModelOutput:
        out = {"decision": "build"}
    ids = {pb.id for pb in offered}
    decision = out.get("decision")
    if decision == "playbook" and out.get("playbook_id") in ids:
        ctx.data.update({"mode": "ready", "playbook_id": out["playbook_id"]})
        return "ready"
    if (decision == "clarify" and out.get("question")
            and int(ctx.data.get("clarify_rounds") or 0) < MAX_CLARIFY_ROUNDS):
        ctx.data["pending_question"] = {"question": str(out["question"])[:300],
                                        "options": [str(o)[:120] for o in (out.get("options") or [])][:4],
                                        "about": out.get("about")}
        return "clarify"
    ctx.data["mode"] = "build"
    return "build"


def _ask_instead(ctx: Ctx, reason: str, alternatives: list[str], *, show_anyway: dict | None = None) -> None:
    """Sets the question "what do you want to see instead?".

    It is asked once per wording of the question: a second time there is
    nothing more to offer, and the reason is told as a problem. ``show_anyway``
    is a plan that is built as it is when the user says its zero is right.
    """
    from havn.engine.wizard import registry

    registry.append_request(ctx.rt.project_dir, "question", ctx.data.get("goal"))
    if ctx.data.get("asked_instead"):
        raise WizardProblem(reason, final=True)
    options = list(dict.fromkeys(alternatives))
    if show_anyway:
        options.append(ctx.t("instead.show_anyway"))
    ctx.data["asked_instead"] = True
    ctx.data["pending_question"] = {"question": f"{reason} {ctx.t('instead.question')}", "options": options,
                                    "about": "instead", "then": "build", "zero_plan": show_anyway}


def _ask_about_overlap(ctx: Ctx, plan: dict, columns: dict[str, set[str]]) -> bool:
    """Whether the user must first say if two sources hold the same amounts; sets the question.

    Only the user knows whether the webshop's orders are invoiced in the books
    too. The model cannot see it, and guessing wrong gives a number that
    passes every check, so this is decided from the plan's SQL and not left
    to the model. Asked once per question.
    """
    from havn.engine.wizard.parts import combined

    if ctx.data.get("overlap_settled"):
        return False
    known = _sources(ctx, columns)
    names = [known.name(s, ctx.locale) for s in combined(plan, known)]
    if not names:
        return False
    a, b = ", ".join(names[:-1]), names[-1]
    options = [ctx.t("overlap.apart"), ctx.t("overlap.unknown")]
    if len(names) == 2:
        options = [ctx.t("overlap.inside", a=a, b=b), ctx.t("overlap.inside", a=b, b=a), *options]
    ctx.data["pending_question"] = {"question": ctx.t("overlap.question", a=a, b=b), "options": options,
                                    "about": "overlap", "then": "build"}
    return True


def _playbook_plan(ctx: Ctx, columns: dict[str, set[str]]) -> dict:
    pb = _all_playbooks(ctx).get(ctx.data.get("playbook_id") or "")
    if pb is None or not library.is_eligible(pb, columns):
        raise WizardProblem(ctx.t("problem.unexpected"))
    plan = library.plan_of(pb)
    found = plans.check_plan(plan, _plan_context(ctx, columns, playbook=True))
    if found:
        # A playbook that fails its own checks is a bug in the playbook, not
        # something a model may repair.
        logger.error("Playbook %s fails its static checks: %s", pb.id, found)
        raise WizardProblem(_fail_message(ctx, "problem.plan_invalid", found))
    return plan


def _build_payload(ctx: Ctx, columns: dict[str, set[str]], pctx: plans.PlanContext) -> dict:
    """``build_plan``'s input. Table contents only through ``table_context``."""
    from havn.engine.ai.gate import table_context
    from havn.engine.wizard import prompts
    from havn.engine.wizard.config import load_wizard_config

    wizard = load_wizard_config(ctx.rt.config())
    tables = []
    with ctx.rt.read_cursor() as cur:
        for key in sorted(columns):
            schema, table = key.split(".", 1)
            shown = table_context(cur, schema, table, wizard.sample_rows, project_dir=ctx.rt.project_dir)
            if pctx.sources:
                shown["source"] = pctx.sources.name(pctx.sources.source_of[key], ctx.locale)
            tables.append(shown)
    return {
        "goal": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "feedback": list(ctx.data.get("feedback") or []),
        "locale": ctx.locale,
        "tables": tables,
        "existing_models": sorted(pctx.existing_models),
        "existing_metrics": sorted(pctx.existing_metrics),
        "conventions": prompts.CONVENTIONS,
    }


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _ask_for_plan(ctx: Ctx, purpose: str, payload: dict, pctx: plans.PlanContext) -> tuple[dict, list[dict]]:
    """One builder call and the static checks of what it returned. CannotAnswer when it gives alternatives instead."""
    from havn.engine.wizard import prompts
    from havn.engine.wizard.llm import InvalidModelOutput, validate_json

    system = prompts.BUILD_PLAN if purpose == "build_plan" else prompts.REPAIR_PLAN
    try:
        raw = _call(ctx, purpose, system, payload, prompts.BUILD_SCHEMA, "builder")
        if cannot := raw.pop("cannot", None):
            raise CannotAnswer(_sentence(cannot["reason"]), [a.strip() for a in cannot["alternatives"] if a.strip()])
        if errors := validate_json(raw, prompts.PLAN_SCHEMA):
            raise InvalidModelOutput("", errors)
        raw = plans.keep_range(raw, payload.get("previous_plan") or {})
    except InvalidModelOutput as e:
        return {}, [plans.failure("plan_schema", "; ".join(e.errors[:10]))]
    return raw, plans.check_plan(raw, pctx)


def _model_plan(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> dict:
    from havn.engine.wizard import registry

    pctx = _plan_context(ctx, columns, playbook=False)
    payload = _build_payload(ctx, columns, pctx)
    handle.task("plan", "running")
    raw, found = _ask_for_plan(ctx, "build_plan", payload, pctx)
    handle.task("plan", "done")
    handle.task("plan_check", "running")
    if found:
        handle.task("repair", "running", label=ctx.t("task.repair"))
        repair = dict(payload, previous_plan=raw, failures=[{"check": f["check"], "summary": f["summary"]} for f in found])
        raw, found = _ask_for_plan(ctx, "repair_plan", repair, pctx)
        handle.task("repair", "failed" if found else "done")
    if found:
        handle.task("plan_check", "failed")
        registry.append_request(ctx.rt.project_dir, "question", ctx.data.get("goal"))
        raise WizardProblem(_fail_message(ctx, "problem.plan_invalid", found))
    handle.task("plan_check", "done")
    return plans.localise(raw, ctx.locale)


# ---------------------------------------------------------------------------
# clarify
# ---------------------------------------------------------------------------


def _clarify_step(ctx: Ctx) -> dict:
    q = ctx.data.get("pending_question") or {}
    title = ctx.t("instead.title" if q.get("about") == "instead" else "clarify.title")
    free = {"enabled": True, "placeholder": ctx.t("clarify.placeholder")}
    actions = [action("continue", ctx.t("action.continue"), "primary")]
    if q.get("options"):
        options = [{"id": f"o{i + 1}", "label": text} for i, text in enumerate(q["options"])]
        return make_step("clarify", "choice", title, body=q.get("question"),
                         props={"options": options, "multiple": False, "selected": []},
                         actions=actions, free_text=free)
    return make_step("clarify", "compose", title,
                     props={"children": [{"kind": "text", "value": q.get("question") or ""}]},
                     actions=actions, free_text=free)


def _clarify_handle(ctx: Ctx, answer: Answer) -> Go:
    q = ctx.data.get("pending_question") or {}
    reply = answer.text
    selected = answer.values.get("selected") or []
    if selected:
        reply = q["options"][int(selected[0][1:]) - 1]
    if not reply:
        return Go("clarify", error=ctx.t("clarify.needs_text"))
    choice = {"question": q.get("question"), "answer": reply}
    given = ctx.data.setdefault("clarifications", [])
    if q.get("answered") and given:
        # "Go back" from a plan that failed shows the last question again; the new answer replaces the old one.
        given[-1] = choice
    else:
        given.append(choice)
        if q.get("about") != "instead":
            ctx.data["clarify_rounds"] = int(ctx.data.get("clarify_rounds") or 0) + 1
    ctx.data["pending_question"] = {**q, "answered": True}
    if q.get("about") == "overlap":
        ctx.data["overlap_settled"] = True
    if q.get("zero_plan") and reply == ctx.t("instead.show_anyway"):
        ctx.data["plan"] = {**q["zero_plan"], "accepts_zero": True}
        return Go("building")
    if reply in (q.get("playbooks") or {}):
        ctx.data.update({"mode": "ready", "playbook_id": q["playbooks"][reply]})
        return Go("planning")
    ctx.data["mode"] = q.get("then") or "route"
    return Go("planning")


# ---------------------------------------------------------------------------
# plan_review
# ---------------------------------------------------------------------------


def _result_columns(plan: dict) -> list[str]:
    spec = (plan.get("answer") or {}).get("spec") or {}
    cols = [str(spec["grain"])] if spec.get("grain") else []
    return cols + list(spec.get("dimensions") or []) + list(spec.get("metrics") or [])


def _plan_review_step(ctx: Ctx) -> dict:
    plan = ctx.data["plan"]
    return make_step(
        "plan_review", "plan_review", ctx.t("plan_review.title"),
        body=pick(plan.get("title"), ctx.locale),
        props={
            "summary": pick(plan.get("summary"), ctx.locale),
            "caveat": plans.caveat(plan["answer"], ctx.locale),
            "sources": plans.source_tables_read(plan),
            "steps": list(pick(plan.get("steps"), ctx.locale) or []),
            "assumptions": list(pick(plan.get("assumptions"), ctx.locale) or []),
            "choices": [str(c.get("answer")) for c in ctx.data.get("clarifications") or [] if c.get("answer")],
            "result_columns": _result_columns(plan),
            "labels": plans.column_labels(plan["answer"], ctx.locale),
            "origin": "ready" if ctx.data.get("plan_source") == "playbook" else "built",
        },
        actions=[action("build", ctx.t("plan_review.build"), "primary"),
                 action("change", ctx.t("plan_review.change"), "secondary")],
        free_text={"enabled": True, "placeholder": ctx.t("plan_review.placeholder")},
    )


def _change_round(ctx: Ctx, text: str) -> Go | None:
    """Count a change round; a ``problem`` Go when the limit is passed."""
    if int(ctx.data.get("change_rounds") or 0) >= MAX_CHANGE_ROUNDS:
        return problem(ctx, ctx.t("problem.too_many_changes"))
    ctx.data["change_rounds"] = int(ctx.data.get("change_rounds") or 0) + 1
    ctx.data.setdefault("feedback", []).append(text)
    ctx.data["asked_instead"] = False
    ctx.data["mode"] = "build"
    return None


def _plan_review_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "build":
        return Go("building")
    if not answer.text:
        return Go("plan_review", error=ctx.t("plan_review.needs_text"))
    return _change_round(ctx, answer.text) or Go("planning")


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------


def _building_step(ctx: Ctx) -> dict:
    return make_step("building", "progress", ctx.t("building.title"), props={"tasks": []})


def _building_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.wizard import registry
    from havn.engine.wizard.config import load_wizard_config
    from havn.engine.wizard.reconcile import BOUNDS_CHECK, EMPTY_CHECK

    # A build the user rejected, or one that a restart or a busy gate cut off.
    # It is removed here and not when a new plan is asked for: until there is
    # one, the user can still go back to the result it shows.
    undo_build(ctx)
    wizard = load_wizard_config(ctx.rt.config())
    columns = _workspace(ctx)
    plan = ctx.data["plan"]
    rounds = 0
    pending: list[dict] | None = None
    #: The last plan that built with a part of its number missing from the data: the sentence that says so, and
    #: the plan itself when that was all that was wrong with it.
    hollow: tuple[str, dict | None] | None = None
    while True:
        if pending is None:
            outcome = _attempt(ctx, handle, plan)
            if outcome["ok"]:
                ctx.data["checks"] = outcome["checks"]
                return "result"
            pending = outcome["failures"]
            missing = next((f for f in pending if f["check"] == EMPTY_CHECK), None)
            hollow = (str(missing["detail"]), plan if len(pending) == 1 else None) if missing else None
        if all(f["check"] == BOUNDS_CHECK for f in pending):
            # Everything else agrees, so the calculation does what it says and the data gives an
            # impossible number. A model could only hide that.
            undo_build(ctx)
            registry.append_request(ctx.rt.project_dir, "question", ctx.data.get("goal"))
            raise WizardProblem(_fail_message(ctx, "problem.impossible", pending), final=True)
        if ctx.data.get("plan_source") != "model" or rounds >= wizard.max_repair_rounds:
            undo_build(ctx)
            if hollow:
                return _instead_of_hollow(ctx, hollow, [])
            registry.append_request(ctx.rt.project_dir, "question", ctx.data.get("goal"))
            raise WizardProblem(_fail_message(ctx, "problem.build_failed", pending))
        rounds += 1
        undo_build(ctx)
        handle.task("repair", "running", label=ctx.t("task.repair"))
        try:
            plan, found = _repair(ctx, columns, plan, pending)
        except CannotAnswer as e:
            handle.task("repair", "done")
            if hollow:
                return _instead_of_hollow(ctx, (e.reason, hollow[1]), e.alternatives)
            _ask_instead(ctx, e.reason, e.alternatives)
            return "clarify"
        handle.task("repair", "failed" if found else "done")
        ctx.data["plan"] = plan
        _remember_names(ctx, columns, plan)
        if not found and _ask_about_overlap(ctx, plan, columns):
            return "clarify"
        pending = found or None


def _instead_of_hollow(ctx: Ctx, hollow: tuple[str, dict | None], alternatives: list[str]) -> str:
    """The way out for a number one part of which is zero in all the data.

    The ready questions stand in when the model has offered nothing. The user
    may also say that the zero is right, and gets the number with a warning;
    not when something else was wrong with it too.
    """
    sentence, plan = hollow
    ready = {}
    if not alternatives:
        ready = {pick(pb.plan.get("title"), ctx.locale): pb.id for pb in _eligible(ctx, _workspace(ctx))
                 if pb.id != ctx.data.get("playbook_id")}
        ready = dict(list(ready.items())[:3])
    _ask_instead(ctx, sentence, alternatives or list(ready), show_anyway=plan)
    ctx.data["pending_question"]["playbooks"] = ready
    return "clarify"


def _repair(ctx: Ctx, columns: dict[str, set[str]], plan: dict, failures: list[dict]) -> tuple[dict, list[dict]]:
    """``repair_plan`` with the failures as check ids and scrubbed summaries only."""
    pctx = _plan_context(ctx, columns, playbook=False)
    payload = _build_payload(ctx, columns, pctx)
    payload["previous_plan"] = plans.plain(plan)
    payload["failures"] = [{"check": str(f["check"]), "summary": str(f["summary"])} for f in failures]
    raw, found = _ask_for_plan(ctx, "repair_plan", payload, pctx)
    if found:
        return plan, found
    return plans.localise(raw, ctx.locale), []


def _failed(ctx: Ctx, handle: jobs.JobHandle, task: str, check: str, message: Any) -> dict:
    summary = _scrub(ctx, message) or check
    handle.task(task, "failed")
    return {"ok": False, "checks": [], "failures": [{"check": check, "summary": summary, "detail": summary}]}


def _recheck(ctx: Ctx, plan: dict, playbook: bool) -> list[dict]:
    """The static checks against the project as it is now: another session can have taken a name since."""
    found = plans.check_plan(plan, _plan_context(ctx, _workspace(ctx), playbook=playbook))
    return [dict(f, detail=f["summary"]) for f in found]


def _build_problem(run: dict) -> str:
    """Which models did not build and the kind of error.

    The text itself may hold rows: a failed ``accepted_values`` lists the
    values it found, and a cast quotes the one it could not read.
    """
    from havn.engine.ai.gate import error_class

    kind = error_class(run.get("error")) or "an assertion that did not hold, or an error while it ran"
    return f"{', '.join(run.get('failed') or []) or 'a model'} did not build: {kind}"


def _attempt(ctx: Ctx, handle: jobs.JobHandle, plan: dict) -> dict:
    """Write, check, build and reconcile ``plan`` once."""
    from havn.engine.changesets import (
        ChangeSetError,
        apply_change_set,
        create_change_set,
    )
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.reconcile import reconcile

    rt = ctx.rt
    for tid, _ in BUILD_TASKS:
        handle.task(tid, "waiting")
    handle.task("write", "running")
    playbook = ctx.data.get("plan_source") != "model"
    with _files_lock:
        # The plan was checked against the project as it was then.
        if found := _recheck(ctx, plan, playbook):
            handle.task("write", "failed")
            return {"ok": False, "checks": [], "failures": found}
        files = [{"path": f["path"], "content": f["content"]} for f in plan.get("files") or []]
        proposals = [f for f in files if not _same_on_disk(rt.project_dir, f)]
        reused = [f["path"] for f in files if f not in proposals]
        theirs = {p for other, _ in _other_builds(ctx) for p in _owned(other)}
        build: dict = {"cs": None, "applied": bool(reused), "created_files": [], "reused": reused,
                       "adopted": [p for p in reused if p in theirs],
                       "digests": {f["path"]: _digest(f["content"]) for f in files}}
        ctx.data["build"] = build
        # Saved now, so that a session that is undone meanwhile leaves what this one reuses.
        handle.checkpoint(build=build, plan=plan)
    cs = None
    if proposals:
        try:
            cs = create_change_set(rt.project_dir, proposals, source="wizard",
                                   title=pick(plan.get("title"), ctx.locale), session=ctx.session.id)
        except ChangeSetError as e:
            return _failed(ctx, handle, "write", "write", e)
        build["cs"] = cs.id
    handle.task("write", "done")

    handle.check()
    handle.task("check", "running")
    affected: list[str] = []
    if cs is not None:
        cs = rt.verify(cs.id, str(ctx.user.get("role") or "admin"))
        report = cs.report or {}
        if not report.get("ok"):
            handle.task("check", "failed")
            failed = [c for c in report.get("checks") or [] if c.get("status") == "fail"]
            out = [{"check": str(c.get("name") or "verify"),
                    "summary": _scrub(ctx, c.get("summary") or c.get("name")) or "failed"} for c in failed]
            out = out or [{"check": "verify", "summary": "verification did not pass"}]
            return {"ok": False, "checks": [], "failures": [dict(f, detail=f["summary"]) for f in out]}
        affected = list(report.get("affected_models") or [])
    handle.task("check", "done")

    handle.check()
    handle.task("build", "running")
    if cs is not None:
        with _files_lock:
            # Verification takes a while, and another session may have built meanwhile.
            if found := _recheck(ctx, plan, playbook):
                handle.task("build", "failed")
                return {"ok": False, "checks": [], "failures": found}
            # Saved before the files are written: after a restart the session must
            # still know what to remove.
            build.update(applied=True, created_files=[f.path for f in cs.files if f.action == "create"])
            handle.checkpoint(build=build, plan=plan)
            try:
                apply_change_set(rt.project_dir, cs.id, user=_username(ctx))
            except ChangeSetError as e:
                build.update(applied=bool(reused), created_files=[])
                return _failed(ctx, handle, "build", "build", e)
        rt.invalidate()
    targets = affected or plans.plan_models(plan)
    run = handle.wait_for_gate(lambda: rt.run_transform(targets), ctx.t("progress.waiting_gate"), "build")
    if run.get("status") != "success":
        return _failed(ctx, handle, "build", "build", _build_problem(run))
    handle.task("build", "done")

    handle.check()
    handle.task("reconcile", "running")
    metrics, _ = load_metrics(rt.project_dir)
    try:
        with rt.read_cursor() as cur:
            checks = reconcile(cur, plan, metrics, seed=ctx.session.id, sources=_sources(ctx, _workspace(ctx)))
    except Exception as e:  # noqa: BLE001 - a plan whose metric does not load
        return _failed(ctx, handle, "reconcile", "reconcile", f"{type(e).__name__}: {e}")
    shown = {c["id"]: c.get("detail") or c["label"] for c in _shown_checks(ctx, plan, checks)}
    failures = [{"check": c["id"], "summary": c["summary"], "detail": shown[c["id"]]}
                for c in checks if c["status"] == "fail"]
    handle.task("reconcile", "failed" if failures else "done")
    return {"ok": not failures, "checks": checks, "failures": failures}


# ---------------------------------------------------------------------------
# result
# ---------------------------------------------------------------------------


def table_payload(got: dict, labels: dict[str, str] | None = None) -> dict:
    """What :func:`answers.read_rows` returned, as the client gets it; ``labels`` from :func:`plan.column_labels`."""
    masked, labels = set(got.get("masked") or []), labels or {}
    return {
        "columns": [{"name": n, "type": t, **({"hidden": True} if n in masked else {}),
                     **({"label": labels[n.lower()]} if n.lower() in labels else {})}
                    for n, t in zip(got["columns"], got["column_types"])],
        "rows": [[_json_value(v) for v in row] for row in got["rows"]],
        "row_count": got["row_count"],
        "truncated": got["truncated"],
    }


def _comparison_payload(found: dict, locale: str) -> dict:
    out = {k: _json_value(v) for k, v in found.items() if k not in ("parts", "groups", "rest")}
    out.update({k: pick(found[k], locale) if found.get(k) else None for k in ("name", "by", "relative_to")})
    # A group's label is a value from the data, and the part that moved it is a text of the plan.
    out["groups"] = [{**{k: _json_value(v) for k, v in g.items()}, "part": pick(g["part"], locale) if g["part"] else None}
                     for g in found.get("groups") or []]
    out["rest"] = {k: _json_value(v) for k, v in found["rest"].items()} if found.get("rest") else None
    out["parts"] = [{**{k: _json_value(v) for k, v in p.items()}, "label": pick(p["label"], locale)}
                    for p in found["parts"]]
    return out


def headline_payload(head: dict, unit: str | None, locale: str, labels: dict[str, str]) -> dict:
    """``labels`` are the answer's words for its columns: a second metric is only told of by name."""
    out = {k: _json_value(v) for k, v in head.items() if k not in ("top", "periods", "comparison", "also")}
    out["also"] = [{"label": labels[a["metric"].lower()], "value": _json_value(a["value"]), "previous": _json_value(a["previous"])}
                   for a in head.get("also") or [] if a["metric"].lower() in labels]
    out["comparison"] = _comparison_payload(head["comparison"], locale) if head.get("comparison") else None
    top = head.get("top")
    out["top"] = {k: _json_value(v) for k, v in top.items()} if top else None
    out["periods"] = [[_json_value(v) for v in p] for p in head.get("periods") or []]
    out["unit"] = unit
    return out


def _answer_table(ctx: Ctx, plan: dict) -> tuple[dict, dict]:
    """The answer's rows and its headline figure, read as the person asking."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers

    metrics, _ = load_metrics(ctx.rt.project_dir)
    answer = answers.from_plan(plan)
    with ctx.rt.read_cursor() as cur:
        got = answers.read_rows(cur, answers.answer_sql(answer, metrics), ctx.user)
        head = answers.headline(cur, answer, metrics, ctx.user, got)
    labels = plans.column_labels(plan["answer"], ctx.locale)
    return table_payload(got, labels), headline_payload(head, plans.unit(plan["answer"], ctx.locale), ctx.locale, labels)


def result_answer(session) -> dict:
    """The answer a session is showing, before it is confirmed, in the answer file's shape."""
    from havn.engine.wizard import answers, flows

    if session.state != "result":
        raise flows.Conflict(session)
    plan = session.data["plan"]
    return {**answers.from_plan(plan), "models": plans.plan_models(plan)}


def _shown_checks(ctx: Ctx, plan: dict, checks: list[dict]) -> list[dict]:
    from havn.engine.wizard import answers

    answer = {**answers.from_plan(plan), "models": plans.plan_models(plan),
              "sources": plans.source_tables_read(plan)}
    with ctx.rt.read_cursor() as cur:
        return answers.shown_checks(cur, ctx.rt.project_dir, checks, answer, ctx.user, ctx.locale)


def _result_step(ctx: Ctx) -> dict:
    from havn.engine.wizard import answers
    from havn.engine.wizard.answers import CHECK_FIELDS

    plan = ctx.data["plan"]
    table, head = _answer_table(ctx, plan)
    checks = [{k: c[k] for k in CHECK_FIELDS if k in c} for c in _shown_checks(ctx, plan, ctx.data.get("checks") or [])]
    return make_step(
        "result", "result", ctx.t("result.title"),
        props={
            "answer": {"title": pick(plan.get("title"), ctx.locale), "summary": pick(plan.get("summary"), ctx.locale),
                       "caveat": plans.caveat(plan["answer"], ctx.locale),
                       "steps": list(pick(plan.get("steps"), ctx.locale) or []),
                       "sources": plans.source_tables_read(plan),
                       "assumptions": list(pick(plan.get("assumptions"), ctx.locale) or [])},
            "headline": head,
            "table": table,
            "chart": (plan.get("answer") or {}).get("chart"),
            "checks": checks,
            "against": answers.checked_against(ctx.rt.project_dir, answers.from_plan(plan), checks,
                                               _sources(ctx, _workspace(ctx)), ctx.locale),
            "drill": bool((plan.get("drill") or {}).get("sql")),
            "drill_params": list((plan.get("drill") or {}).get("params") or []),
        },
        actions=[action("confirm", ctx.t("result.confirm"), "primary"),
                 action("wrong", ctx.t("result.wrong"), "secondary")],
        free_text={"enabled": True, "placeholder": ctx.t("result.placeholder")},
    )


def _result_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "confirm":
        _confirm(ctx)
        return Go("schedule")
    if not answer.text:
        return Go("result", error=ctx.t("result.needs_text"))
    return _change_round(ctx, answer.text) or Go("planning")


def _confirm(ctx: Ctx) -> None:
    from havn.engine.ai.catalog import lineage_for
    from havn.engine.wizard import answers, registry

    plan = ctx.data["plan"]
    models = _models(ctx)
    sources: set[str] = set()
    for gold in plans.gold_models(plan):
        sources |= set(lineage_for(gold, models)["sources"])
    from_playbook = ctx.data.get("plan_source") == "playbook"
    slug = answers.write_answer(
        ctx.rt.project_dir, plan,
        origin=f"playbook:{ctx.data.get('playbook_id')}" if from_playbook else "model",
        user=_username(ctx), session_id=ctx.session.id,
        change_set_id=(ctx.data.get("build") or {}).get("cs"),
        models=plans.plan_models(plan), sources=sorted(sources),
    )
    with ctx.rt.read_cursor() as cur:
        built = answers.built_at(cur, plans.plan_models(plan))
    answers.save_checks(ctx.rt.project_dir, slug, ctx.data.get("checks") or [], built=built)
    if not from_playbook:
        # The answer is saved by now. A registry that cannot be written must not
        # stop the user, and a retry would save the answer twice.
        try:
            portable = registry.with_models_it_reads(plan, models, ctx.rt.project_dir)
            registry.write_candidate(ctx.rt.project_dir, portable, goal=ctx.data.get("goal") or "", locale=ctx.locale,
                                     session_id=ctx.session.id, columns=_workspace(ctx))
        except Exception:  # noqa: BLE001
            logger.warning("No registry candidate for answer %s", slug, exc_info=True)
    ctx.data.update({"answer_slug": slug, "sources": sorted(sources), "build": None, "confirmed": True})


# ---------------------------------------------------------------------------
# schedule
# ---------------------------------------------------------------------------


#: The zone the simple view schedules in when the workspace names none. The
#: scheduler's own default is server local time, which on a hosted server is
#: usually UTC: a "06:00" refresh would run at 07:00 or 08:00 in Norway.
DEFAULT_TIMEZONE = "Europe/Oslo"


def workspace_timezone(config) -> str | None:
    """``scheduler.timezone`` from project.yml as written, or None when unset."""
    zone = getattr(getattr(config, "scheduler", None), "timezone", None)
    if zone is None:
        return None
    return str(zone).strip() or None


def schedule_timezone(config) -> str:
    """The zone wizard schedules run in, as shown to the user.

    ``local`` shows the server's zone abbreviation. A name the scheduler cannot
    load is shown as written: ``havn validate`` reports it, and the scheduler
    refuses to start until it is fixed.
    """
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone, zone_label

    zone = workspace_timezone(config) or DEFAULT_TIMEZONE
    try:
        tz = load_zone(zone)
    except ScheduleTimezoneError:
        return zone
    if tz is None:
        return datetime.now().astimezone().tzname() or "local"
    return zone_label(tz)


def _schedule_step(ctx: Ctx) -> dict:
    zone = schedule_timezone(ctx.rt.config())
    return make_step(
        "schedule", "schedule", ctx.t("schedule.title"),
        props={"options": [{"id": sid, "label": ctx.t(key)} for sid, key, _ in SCHEDULES],
               "selected": "daily", "timezone": zone},
        actions=[action("save", ctx.t("schedule.save"), "primary")],
    )


def _schedule_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import answers

    cron = next(c for sid, _, c in SCHEDULES if sid == answer.values["selected"])
    names = save_jobs(ctx, cron)
    answers.update_answer(ctx.rt.project_dir, ctx.data["answer_slug"], job=names[0] if len(names) == 1 else names)
    ctx.data["jobs"] = names
    return Go("question_done")


def _job_slug(name: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "job"


def save_jobs(ctx: Ctx, cron: str | None, *, keep: bool = False) -> list[str]:
    """One job per source connection: its ingest script, then the answer's gold models.

    An existing job for the connection keeps its targets and gains the new
    models; the schedule picked last wins, or with ``keep`` the one it has. ``preview_plan`` must put the
    ingest script before the models, or nothing is saved.
    """
    import yaml

    from havn.engine.orchestration import preview_plan, save_job
    from havn.engine.transform.discovery import build_dag
    from havn.engine.wizard.flows.new_source import connections

    rt = ctx.rt
    plan = ctx.data["plan"]
    gold = plans.gold_models(plan)
    sources = {s.lower() for s in ctx.data.get("sources") or []}
    feeding = {name: entry for name, entry in connections(rt.project_dir).items()
               if any(f"landing.{t}".lower() in sources for t in entry.get("tables") or [])}
    targets_for: dict[str, list[str]] = {}
    for name, entry in sorted(feeding.items()):
        targets_for[f"simple-{name}"] = [str(entry["script"])]
    if not targets_for:
        targets_for[f"simple-{ctx.data['answer_slug']}"] = []

    dag = build_dag(_models(ctx))
    workspace = workspace_timezone(rt.config())
    written: list[str] = []
    for job_name, targets in targets_for.items():
        path = rt.project_dir / "orchestration" / f"{_job_slug(job_name)}.yml"
        existing: dict = {}
        if path.is_file():
            existing = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for t in list(existing.get("targets") or []) + gold:
            if t not in targets:
                targets.append(t)
        preview = preview_plan(targets, dag, rt.project_dir, resolve="upstream")
        kinds = [s["type"] for s in preview["steps"]]
        if "ingest" in targets[0] and ("ingest" not in kinds or "transform" not in kinds
                                       or kinds.index("ingest") > kinds.index("transform")):
            raise WizardProblem(ctx.t("problem.run_failed", message="the job would not load the data first"))
        job = {k: v for k, v in existing.items() if k not in ("target", "cron", "schedules")}
        job.update({"name": job_name, "targets": targets, "resolve": "upstream",
                    "schedules": list(existing.get("schedules") or []) if keep and existing else [cron] if cron else []})
        # A job inherits scheduler.timezone when the workspace sets one; a zone
        # already on the job (an engineer's choice) is kept.
        if workspace is None and not job.get("timezone"):
            job["timezone"] = DEFAULT_TIMEZONE
        save_job(rt.project_dir, job)
        written.append(job_name)
    return written


# ---------------------------------------------------------------------------
# question_done
# ---------------------------------------------------------------------------


def _question_done_step(ctx: Ctx) -> dict:
    slug = ctx.data.get("answer_slug")
    return make_step(
        "question_done", "message", ctx.t("question_done.title"),
        props={"tone": "success", "text": ctx.t("question_done.text")},
        actions=[
            action("open", ctx.t("question_done.open"), "primary", href=f"/simple/a/{slug}"),
            action("another", ctx.t("question_done.another"), "secondary"),
            action("home", ctx.t("action.home"), "quiet", href="/simple"),
        ],
    )


def _question_done_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    return Go("@session", session=flows.create(ctx.rt, "new_question", ctx.user, ctx.locale))


FLOW = register_flow(Flow(
    kind="new_question",
    start="goal",
    total=6,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=_identifiers,
    abandon=undo_build,
    states={
        "goal": State("goal", _goal_step, _goal_handle, index=1),
        "planning": State("planning", _planning_step, job=_planning_job, tasks=_planning_tasks, index=2),
        "clarify": State("clarify", _clarify_step, _clarify_handle, index=2),
        "plan_review": State("plan_review", _plan_review_step, _plan_review_handle, index=3),
        "building": State("building", _building_step, job=_building_job,
                          tasks=lambda ctx: list(BUILD_TASKS), index=4),
        "result": State("result", _result_step, _result_handle, index=5),
        "schedule": State("schedule", _schedule_step, _schedule_handle, index=6),
        "question_done": State("question_done", _question_done_step, _question_done_handle, terminal=True),
    },
))
