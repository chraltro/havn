"""Flow ``new_question``: from what someone wants to know to a checked number.

goal → planning (→ clarify) → plan_review → building → result → schedule →
question_done, with problem. A ready question (a playbook) never calls a
model. A question in the user's own words is routed, and when no playbook
fits, the model writes a plan; the static checks, verification, the build
and reconciliation decide whether it stands. A plan that fails is repaired
at most ``max_repair_rounds`` times, then everything it wrote is undone.

The user may change the plan or the result in words as often as they like,
and so for an answer that is saved (follow_up → planning …). The model then
gets the plan it is to change. The answer that stands (``before`` in the
session's data) keeps its files and tables until the new one is confirmed.
"""

from __future__ import annotations

import logging
import secrets
import threading
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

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
#: Existing silver and gold models described to the builder with their columns; any more are named only.
MAX_MODELS_DESCRIBED = 30
#: What makes up one version of the answer: its plan, and what was built and checked from it.
VERSION = ("plan", "plan_source", "playbook_id", "checks", "build", "feedback", "saved")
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


class PlanFailed(WizardProblem):
    """No plan passed its checks. ``failures`` are the last ones, for a model to read."""

    def __init__(self, message: str, failures: list[dict], *, final: bool = False):
        super().__init__(message, final=final)
        self.failures = failures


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
    # What was built and did not hold is removed before the next build, so a new
    # plan may use its names again and may not read its models. An answer that
    # stands is not: it stays until the new one is confirmed.
    build = {} if ctx.data.get("built") else ctx.data.get("build") or {}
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


def _call(ctx: Ctx, purpose: str, system: str, payload: dict, schema: dict, tier: str, columns: Iterable[str] = ()) -> dict:
    from havn.engine.wizard import llm
    from havn.engine.wizard.config import load_wizard_config

    wizard = load_wizard_config(ctx.rt.config())
    with ctx.rt.write_cursor() as cur:
        return llm.call(purpose, system=system, payload=payload, schema=schema, session=ctx.session,
                        conn=cur, tier=tier, provider=ctx.rt.provider, cap=wizard.monthly_token_cap, columns=columns)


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
    """The problem text: what failed, in the user's own words where there are any. The rest is for the log."""
    logger.warning("Wizard session %s: %s", ctx.session.id, "; ".join(f"{f.get('check')}: {f.get('summary')}" for f in failures))
    shown = " ".join(_sentence(str(f["detail"])) for f in failures[:3] if f.get("detail"))
    return " ".join(x for x in (ctx.t(key), shown) if x)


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
    for other, plan in _other_builds(ctx, build):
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


def _other_builds(ctx: Ctx, but: dict | None = None) -> list[tuple[dict, dict]]:
    """The builds that stand besides ``but``, each with its plan: those of every other session, and this one's own."""
    from havn.engine.wizard import sessions

    out = []
    for s in sessions.all_sessions(ctx.rt.project_dir):
        own = s.id == ctx.session.id
        data = ctx.data if own else s.data
        for version in (data, data.get("before") or {}):
            build = version.get("build")
            if build and not (own and but is not None and build.get("id") == but.get("id")):
                out.append((build, version.get("plan") or {}))
    return out


def undo_build(ctx: Ctx) -> None:
    """Remove everything this session built and nobody confirmed: files, then relations.

    The files go through a change set applied with force; the tables and views
    of the models whose files it removes are dropped through the server's
    write path. A model that existed before the session is never touched,
    because only ``create`` entries of the session's change set are recorded.
    A file something else uses by now, or that someone has edited since,
    stays, and so does its table.
    """
    _undo_current(ctx)
    before = ctx.data.get("before") or {}
    if before.get("build"):
        with _files_lock:
            _undo(ctx, before["build"])
    ctx.data["before"] = None


def _undo_current(ctx: Ctx) -> None:
    """The same for the version being worked on. An answer that stands is left alone."""
    if ctx.data.get("build"):
        with _files_lock:
            _undo(ctx, ctx.data["build"])
        ctx.data["build"] = None
    ctx.data["built"] = False


def _unconfirmed(ctx: Ctx) -> set[str]:
    """The files of builds nobody has said are right, but for those a saved answer uses too.

    Their names are taken. What they calculate is nothing the company has decided on, and it goes
    when its session does, so no other plan is told of it.
    """
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers

    files = {p for build, _ in _other_builds(ctx) for p in _owned(build)}
    if files:
        file_of = {n: f"metrics/{m.source_path}" for n, m in load_metrics(ctx.rt.project_dir)[0].items()}
        for a in answers.list_answers(ctx.rt.project_dir):
            files -= {f"transform/{m.replace('.', '/', 1)}.sql" for m in answers.relations_behind(a)}
            files -= {file_of.get(m) for m in (a.get("spec") or {}).get("metrics") or []}
    return files


def _undo_later(ctx: Ctx, build: dict | None) -> None:
    """Remove ``build`` in the background: a handler must not wait for the warehouse."""
    from havn.engine.wizard import sessions

    if not build:
        return
    rt, user, session_id = ctx.rt, ctx.user, ctx.session.id

    def work() -> None:
        # The handler saves what it did before it lets go of the lock.
        with sessions.lock_for(session_id):
            session = sessions.load(rt.project_dir, session_id)
        try:
            with _files_lock:
                _undo(Ctx(rt, session, user), build)
        except Exception:  # noqa: BLE001 - what is left does no harm, and the user is done with it
            logger.exception("Could not remove what wizard session %s replaced", session_id)

    jobs.start(session_id, work, after=True)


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
# Versions
# ---------------------------------------------------------------------------


def _version(ctx: Ctx) -> dict:
    return {k: ctx.data.get(k) for k in VERSION}


def _new_version(ctx: Ctx, plan: dict, source: str) -> None:
    """Make ``plan`` the one being worked on. An answer that was built stands behind it until this one is confirmed."""
    if ctx.data.get("built"):
        older = (ctx.data.get("before") or {}).get("build")
        ctx.data["before"] = _version(ctx)
        if older:
            with _files_lock:
                _undo(ctx, older)
        ctx.data["build"] = None
    feedback = list(ctx.data.get("feedback") or [])
    if ctx.data.get("mode") == "change" and ctx.data.get("change"):
        feedback.append(ctx.data["change"])
    ctx.data.update(plan=plan, plan_source=source, checks=None, built=False, saved=False, feedback=feedback, change=None)


def _restore(ctx: Ctx) -> None:
    """Back to the answer that stands. What was asked of it waits as ``change``, to be asked again or put differently."""
    before = ctx.data.get("before")
    if not before:
        return
    asked = ctx.data.get("feedback") or []
    if len(asked) > len(before.get("feedback") or []):
        ctx.data["change"] = asked[-1]
    ctx.data.update(before, built=True, before=None)


def _stands(ctx: Ctx) -> bool:
    """Whether there is an answer to go back to."""
    return bool(ctx.data.get("built") or ctx.data.get("before"))


def _keep_action(ctx: Ctx) -> dict | None:
    """The button that drops the change and keeps the answer, or the plan nobody has built yet, as it was."""
    if not _stands(ctx):
        planned = ctx.data.get("plan") and ctx.data.get("mode") == "change" and ctx.data.get("change")
        return {**action("keep", ctx.t("change.keep_plan"), "quiet"), "skip_values": True} if planned else None
    standing = ctx.data if ctx.data.get("built") else ctx.data["before"]
    if standing.get("saved"):
        return action("keep", ctx.t("change.keep"), "quiet", href=f"/simple/a/{ctx.data['replaces']}")
    return {**action("keep", ctx.t("change.keep"), "quiet"), "skip_values": True}


def _keep(ctx: Ctx) -> Go:
    if not _stands(ctx):
        ctx.data["change"] = None
        return Go("plan_review")
    if not ctx.data.get("built"):
        _undo_later(ctx, ctx.data.get("build"))
        _restore(ctx)
    ctx.data["change"] = None
    return Go("result")


def _change(ctx: Ctx, text: str) -> Go:
    ctx.data.update(change=text, mode="change")
    return Go("planning")


def _in_full(ctx: Ctx) -> str:
    """The question with the changes made to it since: what the answer is an answer to."""
    changes = "; ".join(ctx.data.get("feedback") or [])
    goal = str(ctx.data.get("goal") or "")
    return f"{goal} ({changes})" if changes and goal else goal or changes


# ---------------------------------------------------------------------------
# goal
# ---------------------------------------------------------------------------


def _goal_step(ctx: Ctx) -> dict:
    columns = _workspace(ctx)
    if not columns and not _built_relations(ctx):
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
    left = {k: ctx.data.get(k) for k in ("build", "before")}
    ctx.data.clear()
    ctx.data.update({**left, "clarifications": [], "feedback": [], "clarify_rounds": 0})
    selected = answer.values.get("selected") or []
    if selected:
        pb = _all_playbooks(ctx).get(selected[0])
        ctx.data.update({"mode": "ready", "playbook_id": selected[0],
                         "goal": pick(pb.plan.get("title"), ctx.locale) if pb else selected[0]})
    else:
        ctx.data.update({"mode": "route", "goal": answer.text or "", "typed": answer.text})
    return Go("planning")


# ---------------------------------------------------------------------------
# follow_up: a session about an answer that is saved
# ---------------------------------------------------------------------------


def _begin(ctx: Ctx, slug: str) -> str:
    """Start from the saved answer ``slug``, as if it had just been built."""
    from havn.engine.wizard import answers, changes

    saved = answers.load_answer(ctx.rt.project_dir, slug)
    origin = str(saved.get("origin") or "")
    plan = changes.saved_plan(ctx.rt.project_dir, saved)
    title = pick(saved.get("title"), ctx.locale) or slug
    ctx.data.update({
        "replaces": slug, "of": title, "feedback": [], "clarify_rounds": 0,
        "goal": saved.get("goal") or ". ".join(x for x in (title, pick(saved.get("summary"), ctx.locale)) if x),
        "clarifications": list(saved.get("clarifications") or []),
        "plan": plan, "plan_source": "playbook" if origin.startswith("playbook:") else "model",
        "playbook_id": origin.removeprefix("playbook:") if origin.startswith("playbook:") else None,
        "checks": answers.load_checks(ctx.rt.project_dir, slug).get("checks") or [],
        "build": None, "built": bool(plan), "saved": bool(plan),
    })
    return "follow_up"


def _follow_up_step(ctx: Ctx) -> dict:
    return make_step(
        "follow_up", "choice", ctx.t("follow_up.title"), body=ctx.data.get("of"),
        props={"options": [], "multiple": False, "selected": [], "text": ctx.data.get("change")},
        actions=[action("continue", ctx.t("action.continue"), "primary"),
                 action("home", ctx.t("follow_up.back"), "quiet", href=f"/simple/a/{ctx.data['replaces']}")],
        free_text={"enabled": True, "placeholder": ctx.t("follow_up.placeholder")},
    )


def _follow_up_handle(ctx: Ctx, answer: Answer) -> Go:
    text = str(answer.text or "")
    if ctx.data.get("plan"):
        return _change(ctx, text)
    # Its files are gone or were made some other way: plan it again from its words, with the change.
    ctx.data.update(mode="build", feedback=[text], change=text)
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
        if nxt == "clarify" or "/" in nxt:
            return nxt
    if ctx.data.get("mode") == "ready":
        handle.task("plan", "done")
        handle.task("plan_check", "running")
        plan, source = ready_plan(ctx, handle, columns)
        handle.task("plan_check", "done")
        if source == "model" and _ask_about_overlap(ctx, plan, columns):
            return "clarify"
        _new_version(ctx, plan, source)
    else:
        try:
            plan, same_numbers = _changed_plan(ctx, handle, columns) if ctx.data.get("mode") == "change" else (
                _model_plan(ctx, handle, columns), False)
        except CannotAnswer as e:
            _ask_instead(ctx, e.reason, e.alternatives, by_model=True)
            return "clarify"
        except PlanFailed as e:
            return _ask_after_failure(ctx, columns, e)
        if same_numbers and plan == ctx.data["plan"]:
            ctx.data.update(change=None, notice=ctx.t("change.nothing"))
            return "result" if ctx.data.get("built") else "plan_review"
        if same_numbers and ctx.data.get("built"):
            return _show_differently(ctx, plan)
        if not same_numbers and _ask_about_overlap(ctx, plan, columns):
            return "clarify"
        _new_version(ctx, plan, ctx.data.get("plan_source") if same_numbers else "model")
    _remember_names(ctx, columns, ctx.data["plan"])
    return "plan_review"


def _show_differently(ctx: Ctx, plan: dict) -> str:
    """The same numbers with other words, chart or order: nothing to build or check again."""
    build, checks, source = ctx.data.get("build"), ctx.data.get("checks"), ctx.data["plan_source"]
    if ctx.data.get("saved"):
        _new_version(ctx, plan, source)
    else:
        ctx.data["built"] = False
        _new_version(ctx, plan, source)
        ctx.data["build"] = build
    ctx.data.update(checks=checks, built=True)
    _remember_names(ctx, _workspace(ctx), plan)
    return "result"


def _route(ctx: Ctx, columns: dict[str, set[str]]) -> str:
    """The routing call; sets ``mode`` to ``ready`` or ``build``, or returns the state to go to."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import prompts
    from havn.engine.wizard.llm import InvalidModelOutput

    offered = _eligible(ctx, columns)
    known, unconfirmed = _sources(ctx, columns), _unconfirmed(ctx)
    payload = {
        "text": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "playbooks": library.describe_for_router(offered, ctx.locale),
        "tables": [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
                   for t in sorted(columns)] + _model_columns(ctx),
        "existing_metrics": [{"name": m.name, "description": m.description}
                             for m in load_metrics(ctx.rt.project_dir)[0].values()
                             if f"metrics/{m.source_path}" not in unconfirmed],
    }
    try:
        out = _call(ctx, "route_question", prompts.ROUTE_QUESTION, payload, prompts.ROUTE_QUESTION_SCHEMA, "router")
    except InvalidModelOutput:
        out = {"decision": "build"}
    ids = {pb.id for pb in offered}
    decision = out.get("decision")
    if decision == "dashboard":
        # The other flow starts from what is typed, with what the user has chosen along the way.
        typed = ". ".join([str(ctx.data.get("goal") or ""), *(str(c["answer"]) for c in payload["clarifications"])])
        undo_build(ctx)
        ctx.data.clear()
        ctx.data["typed"] = typed
        return "new_dashboard/proposing"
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


def _then(ctx: Ctx) -> str:
    """How to plan again once a question is answered: a change stays a change."""
    return "change" if ctx.data.get("mode") == "change" else "build"


def _ask_instead(ctx: Ctx, reason: str, alternatives: list[str], *, show_anyway: dict | None = None,
                 title: str = "instead.title", retry: bool = False, by_model: bool = False) -> None:
    """Sets the question "what do you want to see instead?".

    ``by_model`` says that ``reason`` is the model's own. Any other may hold the
    figures of a check, which the user sees and a model never does.

    ``show_anyway`` is a plan that is built as it is when the user says its
    zero is right. ``retry`` offers the same once more, for a failure that
    another attempt may avoid.
    """
    from havn.engine.wizard import registry

    registry.append_request(ctx.rt.project_dir, "question", ctx.data.get("change") or ctx.data.get("goal"))
    options = list(dict.fromkeys(alternatives))
    if show_anyway:
        options.append(ctx.t("instead.show_anyway"))
    if retry:
        options.append(ctx.t("instead.retry"))
    unchanged = ctx.t("change.unchanged") if _stands(ctx) else ""
    ctx.data["pending_question"] = {"question": " ".join(x for x in (reason, unchanged, ctx.t("instead.question")) if x),
                                    "told": " ".join([reason, ctx.t("instead.question")] if by_model else [ctx.t("instead.question")]),
                                    "options": options, "about": "instead", "title": title, "then": _then(ctx),
                                    "zero_plan": show_anyway, "reason": reason}


def _ask_after_failure(ctx: Ctx, columns: dict[str, set[str]], e: PlanFailed) -> str:
    """No plan held. Say so, and offer what lies closest to the question."""
    by_model = ctx.data.get("plan_source") == "model" or ctx.data.get("mode") != "ready"
    # Trying a ready question again has a plan written for it: its own would fail the same way.
    _ask_instead(ctx, e.message, _close_by(ctx, columns, e.failures) if by_model else [],
                 title="instead.title" if e.final else "instead.failed", retry=not e.final)
    return "clarify"


def _close_by(ctx: Ctx, columns: dict[str, set[str]], failures: list[dict]) -> list[str]:
    """Questions near the one that failed, from the model. None when it cannot say: the user can still write one."""
    from havn.engine.wizard import prompts

    known = _sources(ctx, columns)
    payload = {
        "goal": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "feedback": list(ctx.data.get("feedback") or []),
        "change": ctx.data.get("change"),
        "locale": ctx.locale,
        "title": pick((ctx.data.get("plan") or {}).get("title"), ctx.locale),
        "tables": [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
                   for t in sorted(columns)] + _model_columns(ctx),
        "failures": [{"check": str(f["check"]), "summary": str(f["summary"])} for f in failures],
    }
    try:
        out = _call(ctx, "repair_plan", prompts.CLOSE_BY, payload, prompts.CLOSE_BY_SCHEMA, "builder")
    except WizardProblem:
        return []
    return [a.strip() for a in out["alternatives"] if a.strip()]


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
                                    "about": "overlap", "then": _then(ctx)}
    return True


def ready_plan(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> tuple[dict, str]:
    """``(plan, where it is from)`` for the ready question chosen: its own plan, or one written for the
    same question when its own does not pass the static checks here. That would fail the same way every time."""
    pb = _all_playbooks(ctx).get(ctx.data.get("playbook_id") or "")
    if pb is None or not library.is_eligible(pb, columns):
        raise WizardProblem(ctx.t("problem.unexpected"))
    pctx = _plan_context(ctx, columns, playbook=True)
    plan = _free_names(ctx, library.plan_of(pb), pctx)
    if not (found := plans.check_plan(plan, pctx)):
        return plan, "playbook"
    logger.error("Playbook %s fails its static checks: %s", pb.id, found)
    ctx.data.update(mode="build", playbook_id=None, plan=None, goal=". ".join(
        x.rstrip(".") for x in (pick(pb.plan.get(k), ctx.locale) for k in ("title", "summary")) if x))
    handle.task("plan", "running", label=ctx.t("task.plan"))
    return _model_plan(ctx, handle, columns), "model"


def _build_payload(ctx: Ctx, columns: dict[str, set[str]], pctx: plans.PlanContext) -> dict:
    """``build_plan``'s input. Table contents only through ``table_context``."""
    from havn.engine.ai.gate import table_context
    from havn.engine.wizard import prompts
    from havn.engine.wizard.config import load_wizard_config

    wizard = load_wizard_config(ctx.rt.config())
    tables = []
    # What a bronze model passes on is listed there, once.
    again = {d.lower() for m in _models(ctx) if m.schema.lower() == "bronze" for d in m.depends_on}
    with ctx.rt.read_cursor() as cur:
        for key in sorted(columns):
            schema, table = key.split(".", 1)
            shown = table_context(cur, schema, table, wizard.sample_rows, project_dir=ctx.rt.project_dir,
                                  values=wizard.share_results and key not in again)
            if pctx.sources:
                shown["source"] = pctx.sources.name(pctx.sources.source_of[key], ctx.locale)
            tables.append(shown)
    conventions = prompts.CONVENTIONS
    if name := ctx.data.get("own_name"):
        conventions += "\n" + prompts.OWN_NAMES.format(name=name)
    if form := ctx.data.get("shown_as"):
        conventions += "\n" + prompts.SHOWN_AS.format(form=form)
    if called := ctx.data.get("called"):
        conventions += "\n" + prompts.CALLED.format(names=", ".join(f"“{n}”" for n in called))
    return {
        "goal": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "feedback": list(ctx.data.get("feedback") or []),
        "locale": ctx.locale,
        "tables": tables,
        "existing_models": _existing_models(ctx, pctx),
        "existing_metrics": _existing_metrics(ctx, pctx),
        "conventions": conventions,
    }


def _model_columns(ctx: Ctx, text: str | None = None) -> list[dict]:
    """The silver and gold tables that are built, by the names of their columns, nearest to ``text`` or the question first."""
    from havn.engine.wizard import warehouse

    with ctx.rt.read_cursor() as cur:
        found = warehouse.columns_in(cur, ("silver", "gold")) if cur is not None else {}
    unconfirmed = {plans.model_name(p) for p in _unconfirmed(ctx)}
    out = [{"table": f"{schema}.{table}".lower(), "source": "calculated", "columns": sorted(c.lower() for c in cols)}
           for (schema, table), cols in found.items() if f"{schema}.{table}".lower() not in unconfirmed]
    asked = _words_of(" ".join([_in_full(ctx), str(ctx.data.get("change") or "")]) if text is None else text)
    out.sort(key=lambda m: (-len(asked & _words_of(" ".join([m["table"], *m["columns"]]))), m["table"]))
    return out[:2 * MAX_MODELS_DESCRIBED]


def _words_of(text: str) -> set[str]:
    import re

    return {w for w in re.split(r"[^a-zæøå0-9]+", text.lower()) if len(w) > 2}


def _existing_models(ctx: Ctx, pctx: plans.PlanContext) -> list:
    """What the builder may read besides the sources: the nearest models with their columns, the others by name.

    The models of the plan being changed are left out: it holds them whole.
    """
    from havn.engine.ai.gate import table_context

    own = set(plans.plan_models(ctx.data.get("plan") or {}))
    known = {m.full_name.lower(): m for m in _models(ctx)}
    names = [m["table"] for m in _model_columns(ctx) if m["table"] not in own
             and m["table"] in pctx.existing_models | pctx.existing_relations]
    out: list = []
    with ctx.rt.read_cursor() as cur:
        for name in names[:MAX_MODELS_DESCRIBED]:
            shown = table_context(cur, *name.split(".", 1), 2, project_dir=ctx.rt.project_dir)
            if name in known and known[name].description:
                shown["description"] = known[name].description
            out.append(shown)
    described = {m["table"] for m in out} | own | {plans.model_name(p) for p in _unconfirmed(ctx)}
    return out + sorted(n for n in pctx.existing_models | pctx.existing_relations
                        if n not in described and n.startswith(("silver.", "gold.")))


def _existing_metrics(ctx: Ctx, pctx: plans.PlanContext) -> list[dict]:
    """The numbers the company has defined, so that a new answer means the same by them."""
    from havn.engine.semantic import load_metrics

    metrics, _ = load_metrics(ctx.rt.project_dir)
    own = set(((ctx.data.get("plan") or {}).get("answer") or {}).get("spec", {}).get("metrics") or [])
    unconfirmed = _unconfirmed(ctx)
    return [{"name": n, "description": m.description, "model": m.model, "measure": m.measure,
             "dimensions": list(m.dimensions), "time_dimension": m.time_dimension, "filters": list(m.filters)}
            for n, m in sorted(metrics.items()) if n in pctx.existing_metrics and n not in own
            and f"metrics/{m.source_path}" not in unconfirmed]


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _ask_for_plan(ctx: Ctx, purpose: str, payload: dict, pctx: plans.PlanContext) -> tuple[dict, list[dict]]:
    """One builder call and the static checks of what it returned. CannotAnswer when it gives alternatives instead.

    With ``change`` in the payload the model gives the parts that change, and
    they are put together with ``previous_plan`` here.
    """
    from havn.engine.wizard import changes, lookup, prompts
    from havn.engine.wizard.llm import InvalidModelOutput, validate_json

    change = "change" in payload
    system = prompts.CHANGE_PLAN if change else prompts.BUILD_PLAN if purpose == "build_plan" else prompts.REPAIR_PLAN
    before = payload.get("previous_plan") or {}
    try:
        raw = lookup.ask(ctx, _call, purpose, system, payload, prompts.CHANGE_SCHEMA if change else prompts.BUILD_SCHEMA)
        if cannot := raw.pop("cannot", None):
            raise CannotAnswer(_sentence(cannot["reason"]), [a.strip() for a in cannot["alternatives"] if a.strip()])
        if change:
            # Once it is another question, what is changed in it later does not make it the saved one again.
            ctx.data["apart"] = bool(raw.pop("new_question", False) or (ctx.data.get("apart") and not ctx.data.get("saved")))
            raw = changes.merge(before, raw)
        if errors := validate_json(raw, prompts.PLAN_SCHEMA):
            raise InvalidModelOutput("", errors)
        if change and changes.only_looks(before, raw):
            # Its calculation has been checked, by the rules of where it came from.
            looks = changes.take_looks(ctx.data["plan"], plans.localise(raw, ctx.locale))
            return raw, plans.check_plan(looks, _plan_context(ctx, _workspace(ctx), playbook=ctx.data.get("plan_source") == "playbook"))
        if not change:
            raw = plans.keep_range(raw, before)
        raw = _free_names(ctx, raw, pctx)
    except InvalidModelOutput as e:
        return {}, [plans.failure("plan_schema", "; ".join(e.errors[:10]))]
    return raw, plans.check_plan(raw, pctx)


def _free_names(ctx: Ctx, plan: dict, pctx: plans.PlanContext) -> dict:
    """``plan`` under names nobody else has. A name says nothing about whether the calculation is right, so one
    that is taken is no reason to refuse it. What the ready questions write is kept free for them."""
    from havn.engine.wizard import changes

    playbooks = _all_playbooks(ctx)
    mine = playbooks.get(ctx.data.get("playbook_id") or "") if pctx.playbook else None
    reserved = {str(f["path"]): str(f.get("content") or "") for pb in [*playbooks.values(), *([mine] if mine else [])]
                for f in pb.plan.get("files") or []}
    return changes.with_free_names(plan, pctx, reserved)


def _until_it_holds(ctx: Ctx, handle: jobs.JobHandle, purpose: str, payload: dict, pctx: plans.PlanContext) -> dict:
    """A plan that passes the static checks, as the model wrote it. PlanFailed after the last repair."""
    from havn.engine.wizard.config import load_wizard_config

    handle.task("plan", "running")
    raw, found = _ask_for_plan(ctx, purpose, payload, pctx)
    handle.task("plan", "done")
    handle.task("plan_check", "running")
    rounds, earlier = load_wizard_config(ctx.rt.config()).max_repair_rounds, []
    base = {k: v for k, v in payload.items() if k != "change"}
    if payload.get("change"):
        base["feedback"] = [*payload["feedback"], payload["change"]]
    for _ in range(rounds if found else 0):
        handle.task("repair", "running", label=ctx.t("task.repair"))
        repair = dict(base, previous_plan=raw or payload.get("previous_plan") or {}, earlier_failures=_told(earlier), failures=_told(found))
        earlier += found
        raw, found = _ask_for_plan(ctx, "repair_plan", repair, pctx)
        handle.task("repair", "failed" if found else "done")
        if not found:
            break
    if found:
        handle.task("plan_check", "failed")
        raise PlanFailed(_fail_message(ctx, "problem.plan_invalid", found), found)
    handle.task("plan_check", "done")
    return raw


def _told(failures: list[dict]) -> list[dict]:
    """Failures as a model gets them: check ids and scrubbed summaries only."""
    return [{"check": str(f["check"]), "summary": str(f["summary"])} for f in failures]


def _model_plan(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> dict:
    """A whole plan for the question, checked and in the session's language."""
    pctx = _plan_context(ctx, columns, playbook=False)
    return plans.localise(_until_it_holds(ctx, handle, "build_plan", _build_payload(ctx, columns, pctx), pctx), ctx.locale)


def _changed_plan(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> tuple[dict, bool]:
    """The current plan with the user's change in it, and whether its numbers are the same as before."""
    from havn.engine.wizard import changes

    now = ctx.data["plan"]
    before = plans.plain(now, ctx.locale)
    pctx = _plan_context(ctx, columns, playbook=False)
    payload = {**_build_payload(ctx, columns, pctx), "previous_plan": before, "change": ctx.data.get("change") or ""}
    raw = _until_it_holds(ctx, handle, "build_plan", payload, pctx)
    after = plans.localise(raw, ctx.locale)
    if changes.only_looks(before, raw):
        return changes.take_looks(now, after), True
    return after, False


# ---------------------------------------------------------------------------
# clarify
# ---------------------------------------------------------------------------


def _clarify_step(ctx: Ctx) -> dict:
    q = ctx.data.get("pending_question") or {}
    title = ctx.t(q.get("title") or ("instead.title" if q.get("about") == "instead" else "clarify.title"))
    free = {"enabled": True, "placeholder": ctx.t("clarify.placeholder")}
    actions = [a for a in (action("continue", ctx.t("action.continue"), "primary"), _keep_action(ctx)) if a]
    if q.get("options"):
        options = [{"id": f"o{i + 1}", "label": text} for i, text in enumerate(q["options"])]
        return make_step("clarify", "choice", title, body=q.get("question"),
                         props={"options": options, "multiple": False, "selected": []},
                         actions=actions, free_text=free)
    return make_step("clarify", "compose", title,
                     props={"children": [{"kind": "text", "value": q.get("question") or ""}]},
                     actions=actions, free_text=free)


def _clarify_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "keep":
        return _keep(ctx)
    q = ctx.data.get("pending_question") or {}
    reply = answer.text
    selected = answer.values.get("selected") or []
    if selected:
        reply = q["options"][int(selected[0][1:]) - 1]
    if not reply:
        return Go("clarify", error=ctx.t("clarify.needs_text"))
    if selected and reply == ctx.t("instead.retry"):
        ctx.data["mode"] = q.get("then") or "build"
        return Go("planning")
    choice = {"question": q.get("told") or q.get("question"), "answer": reply}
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
        _new_version(ctx, {**q["zero_plan"], "accepts_zero": True}, q.get("plan_source") or "model")
        return Go("building")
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
            "choices": [str(c.get("answer")) for c in ctx.data.get("clarifications") or [] if c.get("answer")]
                       + list(ctx.data.get("feedback") or []),
            "result_columns": _result_columns(plan),
            "labels": plans.column_labels(plan["answer"], ctx.locale),
            "origin": "ready" if ctx.data.get("plan_source") == "playbook" else "built",
        },
        actions=[a for a in (action("build", ctx.t("plan_review.build"), "primary"),
                             action("change", ctx.t("plan_review.change"), "secondary"), _keep_action(ctx)) if a],
        free_text={"enabled": True, "placeholder": ctx.t("plan_review.placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _plan_review_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "keep":
        return _keep(ctx)
    if answer.action == "build":
        return Go("building")
    if not answer.text:
        return Go("plan_review", error=ctx.t("plan_review.needs_text"))
    return _change(ctx, answer.text)


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------


def _building_step(ctx: Ctx) -> dict:
    return make_step("building", "progress", ctx.t("building.title"), props={"tasks": []})


def _building(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Build the plan. When it does not hold, the answer that stood is the current one again, and the user is asked."""
    columns = _workspace(ctx)
    failed: PlanFailed | None = None
    try:
        if _building_job(ctx, handle) == "result":
            return "result"
    except PlanFailed as e:
        failed = e
    asked = ctx.data.get("pending_question") or {}
    if ctx.data.get("before"):
        _restore(ctx)
    elif ctx.data.get("mode") == "change":
        # Nothing stands, so there is nothing to change: the question is planned again, with every change in it.
        ctx.data["mode"] = "build"
    if failed:
        return _ask_after_failure(ctx, columns, failed)
    asked["then"] = _then(ctx)
    if asked.get("about") == "instead" and asked.get("failures") and ctx.data.get("mode") != "ready":
        asked["options"] = [*_close_by(ctx, columns, asked["failures"]), *asked["options"]]
    return "clarify"


def _building_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Write, build and check the plan, with repairs: ``result``, ``clarify``, or PlanFailed with nothing left behind."""
    from havn.engine.wizard.config import load_wizard_config
    from havn.engine.wizard.reconcile import BOUNDS_CHECK, EMPTY_CHECK

    # One that a restart or a busy gate cut off. The answer the user has stands beside it and is not touched.
    _undo_current(ctx)
    wizard = load_wizard_config(ctx.rt.config())
    columns = _workspace(ctx)
    plan = ctx.data["plan"]
    rounds = 0
    pending: list[dict] | None = None
    earlier: list[dict] = []
    #: The last plan that built with a part of its number missing from the data: the sentence that says so, and
    #: the plan itself when that was all that was wrong with it.
    hollow: tuple[str, dict | None] | None = None
    while True:
        if pending is None:
            outcome = _attempt(ctx, handle, plan)
            plan = ctx.data["plan"]
            if outcome["ok"]:
                ctx.data.update(checks=outcome["checks"], built=True)
                _explain(ctx, handle, plan)
                return "result"
            pending = outcome["failures"]
            missing = next((f for f in pending if f["check"] == EMPTY_CHECK), None)
            hollow = (str(missing["detail"]), plan if len(pending) == 1 else None) if missing else None
        if all(f["check"] == BOUNDS_CHECK for f in pending):
            # Everything else agrees, so the calculation does what it says and the data gives an
            # impossible number. A model could only hide that.
            _undo_current(ctx)
            raise PlanFailed(_fail_message(ctx, "problem.impossible", pending), pending, final=True)
        if ctx.data.get("plan_source") != "model" or rounds >= wizard.max_repair_rounds:
            _undo_current(ctx)
            if hollow:
                return _instead_of_hollow(ctx, hollow, [], pending)
            raise PlanFailed(_fail_message(ctx, "problem.build_failed", pending), pending)
        rounds += 1
        _undo_current(ctx)
        handle.task("repair", "running", label=ctx.t("task.repair"))
        try:
            plan, found = _repair(ctx, columns, plan, pending, earlier)
        except CannotAnswer as e:
            handle.task("repair", "done")
            if hollow:
                return _instead_of_hollow(ctx, (e.reason, hollow[1]), e.alternatives)
            _ask_instead(ctx, e.reason, e.alternatives, by_model=True)
            return "clarify"
        handle.task("repair", "failed" if found else "done")
        earlier += pending
        ctx.data["plan"] = plan
        _remember_names(ctx, columns, plan)
        if not found and _ask_about_overlap(ctx, plan, columns):
            return "clarify"
        pending = found or None


def _explain(ctx: Ctx, handle: jobs.JobHandle, plan: dict) -> None:
    """Have the language model write what the numbers say, for the result step. The step has a sentence without it."""
    from havn.engine.wizard.flows import explain_answer

    if ctx.session.kind != "new_question":
        return  # a dashboard is five numbers side by side; each answer's own page offers to have it written
    handle.task("explain", "running", label=ctx.t("task.explain"))
    ctx.data["explanation"] = explain_answer.text(ctx, handle, _as_answer(plan), _in_full(ctx))
    handle.task("explain", "done")


def _as_answer(plan: dict) -> dict:
    """A plan that is built, in the answer file's shape."""
    from havn.engine.wizard import answers

    return {**{k: plan.get(k) for k in ("title", "summary", "assumptions")}, **answers.from_plan(plan),
            "models": plans.plan_models(plan), "sources": plans.source_tables_read(plan)}


def _instead_of_hollow(ctx: Ctx, hollow: tuple[str, dict | None], alternatives: list[str], failures: list[dict] = ()) -> str:
    """The way out for a number one part of which is zero in all the data.

    The user may also say that the zero is right, and gets the number with a
    warning; not when something else was wrong with it too. ``failures`` are
    there when the model has offered nothing yet.
    """
    sentence, plan = hollow
    _ask_instead(ctx, sentence, alternatives, show_anyway=plan)
    ctx.data["pending_question"].update(plan_source=ctx.data.get("plan_source"), failures=_told(failures))
    return "clarify"


def _repair(ctx: Ctx, columns: dict[str, set[str]], plan: dict, failures: list[dict],
            earlier: list[dict]) -> tuple[dict, list[dict]]:
    """``repair_plan`` with the failures as check ids and scrubbed summaries only."""
    pctx = _plan_context(ctx, columns, playbook=False)
    payload = _build_payload(ctx, columns, pctx)
    payload.update(previous_plan=plans.plain(plan, ctx.locale), failures=_told(failures), earlier_failures=_told(earlier))
    raw, found = _ask_for_plan(ctx, "repair_plan", payload, pctx)
    if found:
        return plan, found
    return plans.localise(raw, ctx.locale), []


def _failed(ctx: Ctx, handle: jobs.JobHandle, task: str, check: str, message: Any) -> dict:
    handle.task(task, "failed")
    return {"ok": False, "checks": [], "failures": [{"check": check, "summary": _scrub(ctx, message) or check}]}


def _recheck(ctx: Ctx, plan: dict, playbook: bool) -> list[dict]:
    """The static checks against the project as it is now: another session can have taken a name since."""
    return plans.check_plan(plan, _plan_context(ctx, _workspace(ctx), playbook=playbook))


def _build_problem(run: dict) -> str:
    """Which models did not build and the kind of error.

    The text itself may hold rows: a failed ``accepted_values`` lists the
    values it found, and a cast quotes the one it could not read.
    """
    from havn.engine.ai.gate import error_class

    kind = error_class(run.get("error")) or "an assertion that did not hold, or an error while it ran"
    return f"{', '.join(run.get('failed') or []) or 'a model'} did not build: {kind}"


def _attempt(ctx: Ctx, handle: jobs.JobHandle, plan: dict) -> dict:
    """Write, check, build and reconcile ``plan`` once. ``ctx.data["plan"]`` is then the plan under the names it got."""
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
        # The plan was checked against the project as it was then, and another session can have taken a name since.
        plan = ctx.data["plan"] = _free_names(ctx, plan, _plan_context(ctx, _workspace(ctx), playbook=playbook))
        if found := _recheck(ctx, plan, playbook):
            handle.task("write", "failed")
            return {"ok": False, "checks": [], "failures": found}
        files = [{"path": f["path"], "content": f["content"]} for f in plan.get("files") or []]
        proposals = [f for f in files if not _same_on_disk(rt.project_dir, f)]
        reused = [f["path"] for f in files if f not in proposals]
        theirs = {p for other, _ in _other_builds(ctx) for p in _owned(other)}
        build: dict = {"id": secrets.token_hex(4), "cs": None, "applied": bool(reused), "created_files": [], "reused": reused,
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
            return {"ok": False, "checks": [], "failures": out}
        affected = list(report.get("affected_models") or [])
    handle.task("check", "done")

    handle.check()
    handle.task("build", "running")
    if cs is not None:
        with _files_lock:
            # Verification takes a while, and another session may have built meanwhile.
            taken = _free_names(ctx, plan, _plan_context(ctx, _workspace(ctx), playbook=playbook)) is not plan
            if taken:
                _undo_current(ctx)
            elif found := _recheck(ctx, plan, playbook):
                handle.task("build", "failed")
                return {"ok": False, "checks": [], "failures": found}
            else:
                # Saved before the files are written: after a restart the session must
                # still know what to remove.
                build.update(applied=True, created_files=[f.path for f in cs.files if f.action == "create"])
                handle.checkpoint(build=build, plan=plan)
                try:
                    apply_change_set(rt.project_dir, cs.id, user=_username(ctx))
                except ChangeSetError as e:
                    build.update(applied=bool(reused), created_files=[])
                    return _failed(ctx, handle, "build", "build", e)
        if taken:
            return _attempt(ctx, handle, plan)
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


def table_payload(got: dict, labels: dict[str, str] | None = None, numbered: list[str] | None = None) -> dict:
    """What :func:`answers.read_rows` returned, as the client gets it; ``labels`` from :func:`plan.column_labels`.

    A column whose names start with a number for the sorting (``numbered`` are those the plan wrote so) says so. The
    values stay as they are: the rows behind one are found by it.
    """
    from havn.engine.dashboards.numbered import is_numbered

    masked, labels = set(got.get("masked") or []), labels or {}
    known = {n.lower() for n in numbered or []}
    sorting = {n for i, n in enumerate(got["columns"])
               if str(got["column_types"][i]).upper().startswith(("VARCHAR", "ENUM")) and is_numbered([row[i] for row in got["rows"]], n.lower() in known)}
    return {
        "columns": [{"name": n, "type": t, **({"hidden": True} if n in masked else {}),
                     **({"label": labels[n.lower()]} if n.lower() in labels else {}),
                     **({"numbered": True} if n in sorting else {})}
                    for n, t in zip(got["columns"], got["column_types"])],
        "rows": [[_json_value(v) for v in row] for row in got["rows"]],
        "row_count": got["row_count"],
        "truncated": got["truncated"],
    }


def _comparison_payload(found: dict, locale: str) -> dict:
    out = {k: _json_value(v) for k, v in found.items() if k not in ("parts", "groups", "rest", "spans")}
    out["spans"] = _plain(found.get("spans"))
    out.update({k: pick(found[k], locale) if found.get(k) else None for k in ("name", "by", "relative_to")})
    # A group's label is a value from the data, and the part that moved it is a text of the plan.
    out["groups"] = [{**{k: _json_value(v) for k, v in g.items()}, "part": pick(g["part"], locale) if g["part"] else None}
                     for g in found.get("groups") or []]
    out["rest"] = {k: _json_value(v) for k, v in found["rest"].items()} if found.get("rest") else None
    out["parts"] = [{**{k: _json_value(v) for k, v in p.items()}, "label": pick(p["label"], locale)}
                    for p in found["parts"]]
    return out


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return [_plain(v) for v in value] if isinstance(value, (list, tuple)) else _json_value(value)


def headline_payload(head: dict, unit: str | None, locale: str, labels: dict[str, str]) -> dict:
    """``labels`` are the answer's words for its columns: a second metric is only told of by name."""
    left_out = ("top", "periods", "comparison", "also", "picture", "span", "previous_span", "of", "unfinished")
    out = {k: _json_value(v) for k, v in head.items() if k not in left_out}
    out.update({k: _plain(head.get(k)) for k in ("span", "previous_span")})
    out["also"] = [{"label": labels[a["metric"].lower()], "value": _json_value(a["value"]), "previous": _json_value(a["previous"]),
                    "unit": a.get("unit")}
                   for a in head.get("also") or [] if a["metric"].lower() in labels]
    out["comparison"] = _comparison_payload(head["comparison"], locale) if head.get("comparison") else None
    top = head.get("top")
    out["top"] = {k: _json_value(v) for k, v in top.items()} if top else None
    out["periods"] = [[_json_value(v) for v in p] for p in head.get("periods") or []]
    out["unit"] = unit
    out.update({k: _plain(head.get(k)) for k in ("picture", "of", "unfinished")})
    return out


def explanation(conn, project_dir, answer: dict, metrics: dict, kept: dict | None, user: dict, locale: str, table: dict,
                head: dict | None) -> dict | None:
    """The kept text about an answer for this reader (:func:`explain.shown`), next to the rows and figure of the same page."""
    from havn.engine.wizard import explain

    names = [v for row in table["rows"] for v in row if isinstance(v, str)]
    names += [g.get("label") for g in ((head or {}).get("comparison") or {}).get("groups") or []]
    try:
        return explain.shown(conn, answer, metrics, kept, user, project_dir=project_dir, locale=locale, candidates=names)
    except Exception as e:  # noqa: BLE001 - the page has a sentence of its own
        logger.warning("No text about the answer: %s", type(e).__name__)  # a message can quote a value
        return None


def _answer_table(ctx: Ctx, plan: dict) -> tuple[dict, dict, dict | None]:
    """The answer's rows, its headline figure and the text about them, read as the person asking."""
    from havn.engine.dashboards import forms, look
    from havn.engine.dashboards.tiles import Reader
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers

    metrics, _ = load_metrics(ctx.rt.project_dir)
    answer = answers.from_plan(plan)
    with ctx.rt.read_cursor() as cur:
        got = answers.read_rows(cur, answers.answer_sql(answer, metrics), ctx.user)
        head = answers.headline(cur, answer, metrics, ctx.user, got, ctx.locale, project_dir=ctx.rt.project_dir)
        # What was said of the chart is known to be possible only now that it is there.
        settings, notes = look.settle(
            (answer.get("chart") or {}).get("look"), answer, forms.default_form(answer, metrics),
            pick(plan.get("title"), ctx.locale) or "", ctx.locale, Reader(cur, answer, metrics, ctx.user, locale=ctx.locale))
        head.update(look=settings or None, look_notes=[*notes, *(f"{n}." for n in look.unseen(settings, ctx.locale))])
        labels = plans.column_labels(plan["answer"], ctx.locale)
        table, head = table_payload(got, labels, answer.get("numbered")), headline_payload(head, plans.unit(plan["answer"], ctx.locale), ctx.locale, labels)
        return table, head, explanation(cur, ctx.rt.project_dir, _as_answer(plan), metrics, ctx.data.get("explanation"),
                                        ctx.user, ctx.locale, table, head)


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


def _replaced(ctx: Ctx) -> dict | None:
    """The saved answer this session changes, as long as it is there."""
    from havn.engine.wizard import answers

    try:
        return answers.load_answer(ctx.rt.project_dir, ctx.data.get("replaces") or "")
    except KeyError:
        return None


def _result_actions(ctx: Ctx) -> list[dict]:
    before = ctx.data.get("before") or {}
    change = action("wrong", ctx.t("result.wrong"), "secondary")
    out = [action("confirm", ctx.t("result.confirm"), "primary"), change]
    if _replaced(ctx):
        # What was asked was a change, or a question that followed: the first button does what fits.
        first, second = ("secondary", "primary") if ctx.data.get("apart") else ("primary", "secondary")
        out = [action("replace", ctx.t("result.replace"), first), action("confirm", ctx.t("result.keep_both"), second), change]
    if before and not before.get("saved"):
        out.append({**action("previous", ctx.t("result.previous"), "quiet"), "skip_values": True})
    return out


def _result_step(ctx: Ctx) -> dict:
    from havn.engine.wizard import answers
    from havn.engine.wizard.answers import CHECK_FIELDS

    plan = ctx.data["plan"]
    table, head, text = _answer_table(ctx, plan)
    checks = [{k: c[k] for k in CHECK_FIELDS if k in c} for c in _shown_checks(ctx, plan, ctx.data.get("checks") or [])]
    saved = _replaced(ctx)
    return make_step(
        "result", "result", ctx.t("result.title"),
        body=ctx.t("result.follows", title=pick(saved.get("title"), ctx.locale)) if saved else None,
        props={
            "answer": {"title": pick(plan.get("title"), ctx.locale), "summary": pick(plan.get("summary"), ctx.locale),
                       "caveat": " ".join(filter(None, [plans.caveat(plan["answer"], ctx.locale), *head.pop("look_notes")])) or None,
                       "steps": list(pick(plan.get("steps"), ctx.locale) or []),
                       "sources": plans.source_tables_read(plan),
                       "assumptions": list(pick(plan.get("assumptions"), ctx.locale) or [])},
            "headline": head,
            "explanation": text,
            "table": table,
            "chart": (plan.get("answer") or {}).get("chart"),
            "checks": checks,
            "against": answers.checked_against(ctx.rt.project_dir, answers.from_plan(plan), checks,
                                               _sources(ctx, _workspace(ctx)), ctx.locale),
            "drill": bool((plan.get("drill") or {}).get("sql")),
            "drill_params": list((plan.get("drill") or {}).get("params") or []),
        },
        actions=_result_actions(ctx),
        free_text={"enabled": True, "placeholder": ctx.t("result.placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _result_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "previous" and ctx.data.get("before"):
        now, before = _version(ctx), ctx.data["before"]
        ctx.data.update(before, before=now)
        return Go("result")
    if answer.action in ("confirm", "replace"):
        _confirm(ctx, replace=answer.action == "replace")
        return Go(_after_confirm(ctx))
    if not answer.text:
        return Go("result", error=ctx.t("result.needs_text"))
    return _change(ctx, answer.text)


def _confirm(ctx: Ctx, *, replace: bool = False) -> None:
    """Save the answer: as a new one, or in the place of the one it changes, which dashboards and reports then follow."""
    from havn.engine.ai.catalog import lineage_for
    from havn.engine.wizard import answers, registry

    plan = ctx.data["plan"]
    models = _models(ctx)
    sources: set[str] = set()
    for gold in plans.gold_models(plan):
        sources |= set(lineage_for(gold, models)["sources"])
    from_playbook = ctx.data.get("plan_source") == "playbook"
    replaced = _replaced(ctx) if replace else None
    slug = answers.write_answer(
        ctx.rt.project_dir, plan,
        origin=f"playbook:{ctx.data.get('playbook_id')}" if from_playbook else "model",
        user=_username(ctx), session_id=ctx.session.id,
        change_set_id=(ctx.data.get("build") or {}).get("cs"),
        models=plans.plan_models(plan), sources=sorted(sources),
        goal=_in_full(ctx), clarifications=list(ctx.data.get("clarifications") or []), replaces=replaced,
    )
    with ctx.rt.read_cursor() as cur:
        built = answers.built_at(cur, plans.plan_models(plan))
    answers.save_checks(ctx.rt.project_dir, slug, ctx.data.get("checks") or [], built=built)
    answers.update_answer(ctx.rt.project_dir, slug, question=_in_full(ctx) or None)
    if ctx.data.get("explanation"):
        answers.save_explanation(ctx.rt.project_dir, slug, ctx.data["explanation"])
    if not from_playbook:
        # The answer is saved by now. A registry that cannot be written must not
        # stop the user, and a retry would save the answer twice.
        try:
            portable = registry.with_models_it_reads(plan, models, ctx.rt.project_dir)
            registry.write_candidate(ctx.rt.project_dir, portable, goal=_in_full(ctx), locale=ctx.locale,
                                     session_id=ctx.session.id, columns=_workspace(ctx))
        except Exception:  # noqa: BLE001
            logger.warning("No registry candidate for answer %s", slug, exc_info=True)
    _undo_later(ctx, (ctx.data.get("before") or {}).get("build"))
    ctx.data.update({"answer_slug": slug, "sources": sorted(sources), "build": None, "before": None, "built": False,
                     "confirmed": True, "job": (replaced or {}).get("job")})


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


def _after_confirm(ctx: Ctx) -> str:
    """Join the schedule the sources have. Ask for one only when a source has none."""
    if any(not job for job in _jobs_there(ctx).values()):
        return "schedule"
    try:
        _put_on_schedule(ctx, None, keep=True)
    except WizardProblem:
        logger.warning("No job for answer %s", ctx.data["answer_slug"], exc_info=True)
        return "schedule"
    return "question_done"


def _put_on_schedule(ctx: Ctx, cron: str | None, *, keep: bool) -> None:
    from havn.engine.wizard import answers

    names = save_jobs(ctx, cron, keep=keep)
    answers.update_answer(ctx.rt.project_dir, ctx.data["answer_slug"], job=names[0] if len(names) == 1 else names)
    ctx.data["jobs"] = names


def _jobs_there(ctx: Ctx) -> dict[str, dict]:
    """The answer's jobs by name, as they are saved; empty for one that is not there yet."""
    import yaml

    out = {}
    for name in _job_targets(ctx):
        path = ctx.rt.project_dir / "orchestration" / f"{_job_slug(name)}.yml"
        out[name] = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}
    return out


def _cron_now(ctx: Ctx) -> tuple[str | None, str | None]:
    """``(id, cron)`` of the schedule the answer's jobs have in common. No id for one set some other way."""
    crons = {tuple(j.get("schedules") or ([j["cron"]] if j.get("cron") else [])) for j in _jobs_there(ctx).values() if j}
    if len(crons) != 1:
        return None, None
    cron = next(iter(crons))
    known = next((sid for sid, _, c in SCHEDULES if (c,) == cron or (c is None and not cron)), None)
    return known, cron[0] if cron else None


def _fed_by(ctx: Ctx) -> str:
    """The names of the sources the answer's jobs load."""
    from havn.engine.wizard.flows.new_source import connections, source_label

    known = connections(ctx.rt.project_dir)
    return ", ".join(source_label(n, known[n], ctx.locale) for n in _feeding(ctx))


def _schedule_step(ctx: Ctx) -> dict:
    from havn.engine.wizard.meeting_schedule import scheduler_runs

    zone = schedule_timezone(ctx.rt.config())
    options = [{"id": sid, "label": ctx.t(key)} for sid, key, _ in SCHEDULES]
    selected, fed_by = "daily", _fed_by(ctx)
    if ctx.data.get("reschedule"):
        selected = _cron_now(ctx)[0] or "as_is"
        if selected == "as_is":
            options.append({"id": "as_is", "label": ctx.t("schedule.as_is")})
    with ctx.rt.read_cursor() as cur:
        runs = scheduler_runs(cur)
    return make_step(
        "schedule", "schedule", ctx.t("schedule.title"),
        body=ctx.t("schedule.concerns", sources=fed_by) if fed_by else None,
        props={"options": options, "selected": selected, "timezone": zone, "scheduler_runs": runs},
        actions=[action("save", ctx.t("schedule.save"), "primary")],
    )


def _schedule_handle(ctx: Ctx, answer: Answer) -> Go:
    cron = next((c for sid, _, c in SCHEDULES if sid == answer.values["selected"]), None)
    # One of two sources may have a schedule already. Only the user changes that, by asking to.
    _put_on_schedule(ctx, cron, keep=not ctx.data.get("reschedule") or answer.values["selected"] == "as_is")
    return Go("question_done")


def _job_slug(name: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "job"


def _feeding(ctx: Ctx) -> dict[str, dict]:
    """The connections whose tables the answer is calculated from."""
    from havn.engine.wizard.flows.new_source import connections

    sources = {s.lower() for s in ctx.data.get("sources") or []}
    return {name: entry for name, entry in sorted(connections(ctx.rt.project_dir).items())
            if any(f"landing.{t}".lower() in sources for t in entry.get("tables") or [])}


def _job_targets(ctx: Ctx) -> dict[str, list[str]]:
    """The jobs that keep the answer up to date, each with what it loads first: one per source, else its own."""
    out = {f"simple-{name}": [str(entry["script"])] for name, entry in _feeding(ctx).items()}
    if out:
        return out
    given = ctx.data.get("job")
    return {given if isinstance(given, str) and given else f"simple-{ctx.data['answer_slug']}": []}


def save_jobs(ctx: Ctx, cron: str | None, *, keep: bool = False) -> list[str]:
    """One job per source connection: its ingest script, then the answer's gold models.

    An existing job for the connection keeps its targets and gains the new
    models; the schedule picked last wins, or with ``keep`` the one it has. ``preview_plan`` must put the
    ingest script before the models, or nothing is saved.
    """
    from havn.engine.orchestration import preview_plan, save_job
    from havn.engine.transform.discovery import build_dag

    rt = ctx.rt
    gold = plans.gold_models(ctx.data["plan"])
    dag = build_dag(_models(ctx))
    workspace = workspace_timezone(rt.config())
    there = _jobs_there(ctx)
    written: list[str] = []
    for job_name, targets in _job_targets(ctx).items():
        existing = there[job_name]
        for t in list(existing.get("targets") or []) + gold:
            if t not in targets:
                targets.append(t)
        preview = preview_plan(targets, dag, rt.project_dir, resolve="upstream")
        kinds = [s["type"] for s in preview["steps"]]
        if "ingest" in targets[0] and ("ingest" not in kinds or "transform" not in kinds
                                       or kinds.index("ingest") > kinds.index("transform")):
            raise WizardProblem(ctx.t("problem.run_failed", message="the job would not load the data first"))
        job = {k: v for k, v in existing.items() if k not in ("target", "cron", "schedules")}
        has = list(existing.get("schedules") or ([existing["cron"]] if existing.get("cron") else []))
        job.update({"name": job_name, "targets": targets, "resolve": "upstream",
                    "schedules": has if keep and existing else [cron] if cron else []})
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
    known, cron = _cron_now(ctx)
    often = ctx.t(next((key for sid, key, _ in SCHEDULES if sid == known), "schedule.as_is"))
    fed_by = _fed_by(ctx)
    text = (ctx.t("question_done.often", sources=fed_by, often=often[:1].lower() + often[1:]) if fed_by
            else ctx.t("question_done.often_own", often=often[:1].lower() + often[1:]))
    return make_step(
        "question_done", "message", ctx.t("question_done.title"),
        props={"tone": "success", "text": f"{ctx.t('question_done.text')} {text}"},
        actions=[
            action("open", ctx.t("question_done.open"), "primary", href=f"/simple/a/{slug}"),
            action("another", ctx.t("question_done.another"), "secondary"),
            action("often", ctx.t("question_done.change_often"), "quiet"),
            action("home", ctx.t("action.home"), "quiet", href="/simple"),
        ],
    )


def _question_done_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "often":
        ctx.data["reschedule"] = True
        return Go("schedule")
    return Go("@session", session=flows.create(ctx.rt, "new_question", ctx.user, ctx.locale))


FLOW = register_flow(Flow(
    kind="new_question",
    start="goal",
    total=5,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=_identifiers,
    abandon=undo_build,
    begin=_begin,
    states={
        "goal": State("goal", _goal_step, _goal_handle, index=1),
        "follow_up": State("follow_up", _follow_up_step, _follow_up_handle, index=1, unused=True),
        "planning": State("planning", _planning_step, job=_planning_job, tasks=_planning_tasks, index=2),
        "clarify": State("clarify", _clarify_step, _clarify_handle, index=2),
        "plan_review": State("plan_review", _plan_review_step, _plan_review_handle, index=3),
        "building": State("building", _building_step, job=_building,
                          tasks=lambda ctx: list(BUILD_TASKS), index=4),
        "result": State("result", _result_step, _result_handle, index=5),
        "schedule": State("schedule", _schedule_step, _schedule_handle),
        "question_done": State("question_done", _question_done_step, _question_done_handle, terminal=True),
    },
))
