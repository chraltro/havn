"""Building a plan, repairing one that fails, and saying why when none stands."""

from __future__ import annotations

import re
import secrets
from typing import Any

from havn.engine.ai.gate import error_class
from havn.engine.semantic import load_metrics
from havn.engine.wizard import jobs
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.copy import COPY, pick
from havn.engine.wizard.flows import Ctx
from havn.engine.wizard.flows.question.afterwards import write_later
from havn.engine.wizard.flows.question.asking import (
    ask_about_overlap,
    ask_about_twice,
    ask_after_failure,
    ask_instead,
    close_by,
    table_there_before,
)
from havn.engine.wizard.flows.question.files import (
    back_to_what_stands,
    digest_of_file,
    files_of_build,
    other_builds,
    same_on_disk,
    undo_current,
)
from havn.engine.wizard.flows.question.planning import (
    ask_for_plan,
    build_payload,
    failures_for_model,
    note_failures,
    free_names,
    last_of_several,
    plan_context,
    second_look,
    that_stop_it,
)
from havn.engine.wizard.flows.question.result import checks_to_show, moves
from havn.engine.wizard.flows.question.shared import (
    BUILD_TASKS,
    CannotAnswer,
    PlanFailed,
    as_sentence,
    columns_by_relation,
    fail_message,
    files_lock,
    how_to_plan_again,
    remember_names,
    scrub_for,
    sources_behind,
    user_of,
)
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans import plan_check, two_names
from havn.engine.wizard.plans.reconcile import BOUNDS_CHECK, EMPTY_CHECK, NO_ROWS
from havn.engine.wizard.steps import make_step


def building_step(ctx: Ctx) -> dict:
    return make_step("building", "progress", ctx.t("building.title"), props={"tasks": []})


def build_the_plan(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Build the plan. When it does not hold, the answer that stood is the current one again, and the user is asked."""
    columns = columns_by_relation(ctx)
    failed: PlanFailed | None = None
    try:
        if building_job(ctx, handle) == "result":
            return "proposal" if moves(ctx) else "result"
    except PlanFailed as e:
        failed = e
    asked = ctx.data.get("pending_question") or {}
    if ctx.data.get("before"):
        back_to_what_stands(ctx)
    elif ctx.data.get("mode") == "change":
        # Nothing stands, so there is nothing to change: the question is planned again, with every change in it.
        ctx.data["mode"] = "build"
    if failed:
        return ask_after_failure(ctx, columns, failed)
    asked["then"] = how_to_plan_again(ctx)
    if asked.get("about") == "instead" and asked.get("failures") and ctx.data.get("mode") != "ready":
        asked["options"] = [*close_by(ctx, columns, asked["failures"]), *asked["options"]]
    return "clarify"


def building_job(ctx: Ctx, handle: jobs.JobHandle, *, confirmed: bool = True) -> str:
    """Write, build and check the plan, with repairs: ``result``, ``clarify``, or PlanFailed with nothing left behind.

    ``confirmed`` says that the user sees the number before it is saved. Where nobody does, whether to store one that
    is there already is asked first.
    """
    # One that a restart or a busy gate cut off. The answer the user has stands beside it and is not touched.
    undo_current(ctx)
    ctx.data["writing"] = None
    wizard = load_wizard_config(ctx.rt.config())
    columns = columns_by_relation(ctx)
    plan = ctx.data["plan"]
    ctx.data.pop("put_right", None)
    rounds = 0
    pending: list[dict] | None = None
    earlier: list[dict] = []
    #: The last plan that built with a part of its number missing from the data: the sentence that says so, and
    #: the plan itself when that was all that was wrong with it.
    hollow: tuple[str, dict | None] | None = None
    #: What the plan says of the data is read again while it is built.
    last = wizard.max_repair_rounds if ctx.data.get("plan_source") == "model" else 0
    look = second_look(ctx, plan, columns) if last else None
    stands: dict | None = None
    doubted: set[str] = set()
    while True:
        if pending is None:
            outcome = attempt_plan(ctx, handle, plan)
            plan = ctx.data["plan"]
            if outcome["ok"] and (pending := [*(look() if look else []), *_doubts(outcome, doubted, rounds < last)]):
                # Its number is right. One try at what it says, and the plan is not lost if that fails.
                stands = plan
            elif outcome["ok"]:
                there = table_there_before(ctx, plan)
                if there and not confirmed and not there.get("another"):
                    ask_about_twice(ctx, plan, there)
                    undo_current(ctx)
                    return "clarify"
                ctx.data.update(read_from=None, twice=there, checks=outcome["checks"], built=True)
                write_later(ctx, plan)
                return "result"
            look = None
            pending = pending or outcome["failures"]
            note_failures("what was built did not hold", pending)
            missing = next((f for f in pending if f["check"] == EMPTY_CHECK), None)
            hollow = (str(missing["detail"]), plan if len(pending) == 1 else None) if missing else None
        if all(f["check"] == BOUNDS_CHECK for f in pending):
            # Everything else agrees, so the calculation does what it says and the data gives an
            # impossible number. A model could only hide that.
            undo_current(ctx)
            raise PlanFailed(fail_message(ctx, "problem.impossible", pending), pending, final=True)
        if rounds >= last:
            undo_current(ctx)
            if hollow:
                return _instead_of_hollow(ctx, hollow, [], pending)
            raise PlanFailed(fail_message(ctx, "problem.build_failed", pending), pending)
        rounds += 1
        undo_current(ctx)
        handle.task("repair", "running", label=ctx.t("task.repair"))
        ctx.data.pop("repaired", None)
        try:
            plan, found = _repair(ctx, columns, plan, pending, earlier, last_of_several(rounds - 1, last))
        except CannotAnswer as e:
            handle.task("repair", "done")
            if hollow:
                return _instead_of_hollow(ctx, (e.reason, hollow[1]), e.alternatives)
            ask_instead(ctx, e.reason, e.alternatives, by_model=True)
            return "clarify"
        handle.task("repair", "failed" if found else "done")
        earlier += pending
        if stands is not None:
            plan, found, stands = stands if found else plan, [], None
        else:
            _tell_what_was_put_right(ctx, pending)
            # Read as the first one was, as long as there is a round left to put right what is found.
            look = second_look(ctx, plan, columns) if not found and rounds < last else None
        ctx.data["plan"] = plan
        remember_names(ctx, columns, plan)
        if not found and ask_about_overlap(ctx, plan, columns):
            return "clarify"
        pending = found or None


def _doubts(outcome: dict, told: set[str], may_repair: bool) -> list[dict]:
    """What is most likely wrong line by line though the total is right. Each is sent back once."""
    if not may_repair:
        return []
    found = [c for c in outcome["checks"] if c["id"] == two_names.CHECK and c["id"] not in told]
    told.update(c["id"] for c in found)
    return [{"check": c["id"], "summary": c["summary"], "label": c["label"], "said": c["detail"]} for c in found]


def _tell_what_was_put_right(ctx: Ctx, failures: list[dict]) -> None:
    """What the page says about a repair afterwards, to somebody who saw the red line."""
    done = ctx.data.pop("repaired", None)
    ctx.data.setdefault("put_right", []).append(
        {"label": next((f["label"] for f in failures if f.get("label")), COPY["repair.not_run"]),
         "detail": next((f["said"] for f in failures if f.get("said")), None),
         **({"changed": {ctx.locale: as_sentence(done)}} if done else {})})


def _instead_of_hollow(ctx: Ctx, hollow: tuple[str, dict | None], alternatives: list[str], failures: list[dict] = ()) -> str:
    """The way out for a number one part of which is zero in all the data.

    The user may also say that the zero is right, and gets the number with a
    warning; not when something else was wrong with it too. ``failures`` are
    there when the model has offered nothing yet.
    """
    sentence, plan = hollow
    ask_instead(ctx, sentence, alternatives, show_anyway=plan)
    ctx.data["pending_question"].update(plan_source=ctx.data.get("plan_source"), failures=failures_for_model(failures))
    return "clarify"


def _repair(ctx: Ctx, columns: dict[str, set[str]], plan: dict, failures: list[dict],
            earlier: list[dict], harder: bool) -> tuple[dict, list[dict]]:
    """``repair_plan`` with the failures as check ids and scrubbed summaries only."""
    pctx = plan_context(ctx, columns, playbook=False)
    payload = build_payload(ctx, columns, pctx)
    payload.update(previous_plan=plans.plain(plan, ctx.locale), failures=failures_for_model(failures), earlier_failures=failures_for_model(earlier))
    raw, found = ask_for_plan(ctx, "repair_plan", payload, pctx, harder=harder)
    if found := that_stop_it(found):
        return plan, found
    return plans.localise(raw, ctx.locale), []


def _failed(ctx: Ctx, handle: jobs.JobHandle, task: str, check: str, message: Any) -> dict:
    handle.task(task, "failed")
    return {"ok": False, "checks": [], "failures": [{"check": check, "summary": scrub_for(ctx, message) or check}]}


def _recheck(ctx: Ctx, plan: dict, playbook: bool) -> list[dict]:
    """The static checks against the project as it is now: another session can have taken a name since."""
    return plan_check.check_plan(plan, plan_context(ctx, columns_by_relation(ctx), playbook=playbook))


def _build_problem(run: dict) -> str:
    """Which models did not build and the kind of error.

    The text itself may hold rows: a failed ``accepted_values`` lists the
    values it found, and a cast quotes the one it could not read.
    """
    kind = error_class(run.get("error")) or "an assertion that did not hold, or an error while it ran"
    return f"{', '.join(run.get('failed') or []) or 'a model'} did not build: {kind}"


def _summary(ctx: Ctx, check: dict) -> str:
    """What was wrong, for the model: of assertions which ones, since how many tells it nothing."""
    said = scrub_for(ctx, check.get("summary") or check.get("name")) or "failed"
    failed = [d for d in check.get("details") or [] if check.get("name") == "assertions" and not d.get("passed")]
    if failed and all(re.match(r"row_count\s*>", str(d["expression"])) for d in failed):
        said = NO_ROWS
    return ". ".join([said, *(f"{d['model']} does not hold {d['expression']}" for d in failed)])


def attempt_plan(ctx: Ctx, handle: jobs.JobHandle, plan: dict) -> dict:
    """Write, check, build and reconcile ``plan`` once. ``ctx.data["plan"]`` is then the plan under the names it got."""
    from havn.engine.changesets import ChangeSetError, apply_change_set, create_change_set
    from havn.engine.wizard.plans.reconcile import reconcile

    rt = ctx.rt
    for tid, _ in BUILD_TASKS:
        handle.task(tid, "waiting")
    handle.task("write", "running")
    playbook = ctx.data.get("plan_source") != "model"
    with files_lock:
        # The plan was checked against the project as it was then, and another session can have taken a name since.
        plan = ctx.data["plan"] = free_names(ctx, plan,
                                              plan_context(ctx, columns_by_relation(ctx), playbook=playbook))
        if found := _recheck(ctx, plan, playbook):
            handle.task("write", "failed")
            return {"ok": False, "checks": [], "failures": found}
        files = [{"path": f["path"], "content": f["content"]} for f in plan.get("files") or []]
        proposals = [f for f in files if not same_on_disk(rt.project_dir, f)]
        reused = [f["path"] for f in files if f not in proposals]
        theirs = {p for other, _ in other_builds(ctx) for p in files_of_build(other)}
        build: dict = {"id": secrets.token_hex(4), "cs": None, "applied": bool(reused), "created_files": [], "reused": reused,
                       "adopted": [p for p in reused if p in theirs],
                       "digests": {f["path"]: digest_of_file(f["content"]) for f in files}}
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
            out = [{"check": str(c.get("name") or "verify"), "summary": _summary(ctx, c)} for c in failed]
            out = out or [{"check": "verify", "summary": "verification did not pass"}]
            return {"ok": False, "checks": [], "failures": out}
        affected = list(report.get("affected_models") or [])
    handle.task("check", "done")

    handle.check()
    handle.task("build", "running")
    if cs is not None:
        with files_lock:
            # Verification takes a while, and another session may have built meanwhile.
            taken = free_names(ctx, plan, plan_context(ctx, columns_by_relation(ctx), playbook=playbook)) is not plan
            if taken:
                undo_current(ctx)
            elif found := _recheck(ctx, plan, playbook):
                handle.task("build", "failed")
                return {"ok": False, "checks": [], "failures": found}
            else:
                # Saved before the files are written: after a restart the session must
                # still know what to remove.
                build.update(applied=True, created_files=[f.path for f in cs.files if f.action == "create"])
                handle.checkpoint(build=build, plan=plan)
                try:
                    apply_change_set(rt.project_dir, cs.id, user=user_of(ctx))
                except ChangeSetError as e:
                    build.update(applied=bool(reused), created_files=[])
                    return _failed(ctx, handle, "build", "build", e)
        if taken:
            return attempt_plan(ctx, handle, plan)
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
            checks = reconcile(cur, plan, metrics, seed=ctx.session.id,
                               sources=sources_behind(ctx, columns_by_relation(ctx)))
    except Exception as e:  # noqa: BLE001 - a plan whose metric does not load
        return _failed(ctx, handle, "reconcile", "reconcile", f"{type(e).__name__}: {e}")
    shown = {c["id"]: c.get("detail") or c["label"] for c in checks_to_show(ctx, plan, checks)}
    failures = [{"check": c["id"], "summary": c["summary"], "detail": shown[c["id"]], "label": c["label"], "said": c.get("detail")}
                # The same part checked for two numbers is shown once, and put right once.
                for c in checks if c["status"] == "fail" and c["id"] in shown]
    handle.task("reconcile", "failed" if failures else "done", str(failures[0]["detail"]) if failures else None)
    return {"ok": not failures, "checks": checks, "failures": failures}
