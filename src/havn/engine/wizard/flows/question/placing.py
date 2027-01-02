"""Putting a change in the place of what it changes, and saving it: the state ``placing``."""

from __future__ import annotations

import logging

import duckdb

from havn.engine import why
from havn.engine.changesets import ChangeSetError
from havn.engine.wizard import jobs
from havn.engine.wizard.flows import Ctx, WizardProblem
from havn.engine.wizard.flows.question import own_names
from havn.engine.wizard.flows.question.building import attempt_plan
from havn.engine.wizard.flows.question.files import files_of_build
from havn.engine.wizard.flows.question.planning import note_failures
from havn.engine.wizard.flows.question.result import confirm_answer
from havn.engine.wizard.flows.question.schedule import after_confirm
from havn.engine.wizard.plans import changes
from havn.engine.wizard.runtime import GateBusyError
from havn.engine.wizard.steps import make_step

logger = logging.getLogger("havn.wizard")

_KEPT = ("plan", "build", "checks")


def placing_step(ctx: Ctx) -> dict:
    return make_step("placing", "progress", ctx.t("placing.title"), props={"tasks": []})


def placing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Put a change in the place of what it changes, and save it."""
    replace = bool(ctx.data.get("replacing"))
    _take(ctx, handle, replace)
    confirm_answer(ctx, replace=replace)
    own_names.clear(ctx)
    return after_confirm(ctx)


def _take(ctx: Ctx, handle: jobs.JobHandle, replace: bool) -> None:
    """Write the change under the names of what it takes the place of, and build and check it there."""
    if ctx.data.get("taking"):
        ctx.data.update(own_names.put_back(ctx))  # a restart came in the middle of it
    moved = own_names.to_take(ctx, replace)
    if not moved:
        return
    for now, to in moved.items():
        why.note(why.DECIDED, f"{now} is written to {to}", "the change takes the place of what was there")
    root, beside = ctx.rt.project_dir, {k: ctx.data.get(k) for k in _KEPT}
    # What is built beside is written over as well: a file that keeps its name may read one that does not.
    files = {*moved.values(), *files_of_build(beside["build"])}
    texts = {p: (root / p).read_text(encoding="utf-8") if (root / p).is_file() else None for p in files}
    ctx.data["taking"] = {"were": texts, "beside": beside}
    handle.checkpoint(taking=ctx.data["taking"])
    plan = changes.with_names(beside["plan"], moved, own_names.metrics_back(ctx, beside["plan"], moved))
    try:
        outcome = attempt_plan(ctx, handle, plan)
    except jobs.JobCancelled:
        ctx.data.update(own_names.put_back(ctx))
        raise
    except (WizardProblem, GateBusyError, ChangeSetError, duckdb.Error, OSError):
        # It holds under the names it has, and is kept there.
        logger.exception("A change could not be written in the place of what it changes")
        outcome = {"ok": False, "failures": []}
    if not outcome["ok"]:
        note_failures("the change did not hold in the place of the old one, and keeps its names", outcome["failures"])
        ctx.data.update(own_names.put_back(ctx))
        return
    ctx.data.update(checks=outcome["checks"], built=True)
    # What was changed is as much this answer's as what is new.
    ctx.data["build"]["created_files"] = sorted({*files_of_build(ctx.data["build"]), *moved.values()})
