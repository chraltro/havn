"""Flow ``draft_report``: have the language model draft the words of a meeting report, in the background.

writing → written. It is started for a report's id, or for one box of it
(``<id>/@summary``, ``<id>/<slug>``). The report's page starts it and reads the
report when it has ended; nobody is shown its steps.
"""

from __future__ import annotations

from havn.engine.wizard import jobs
from havn.engine.wizard.flows import Ctx, Flow, State, register_flow
from havn.engine.wizard.steps import action, make_step


def draft(ctx: Ctx, report_id: str, boxes: list[str] | None = None, check=lambda: None) -> bool:
    """Write the drafts of one report. True when there is a new one."""
    from havn.engine import meeting_store as store
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import meeting_text

    with ctx.rt.read_cursor() as cur:
        report = store.get_report(cur, report_id)
    if report is None or report["state"] != store.DRAFT:
        return False
    metrics, _ = load_metrics(ctx.rt.project_dir)
    return meeting_text.write(report, metrics, ctx.user, config=ctx.rt.config(), project_dir=ctx.rt.project_dir,
                              locale=ctx.locale, read=ctx.rt.read_cursor, write_to=ctx.rt.write_cursor,
                              provider=ctx.rt.provider, session=ctx.session, boxes=boxes, check=check)


def _begin(ctx: Ctx, about: str) -> str:
    report, _, box = about.partition("/")
    ctx.data.update({"report": report, "box": box or None})
    return "writing"


def _writing_step(ctx: Ctx) -> dict:
    return make_step("writing", "progress", ctx.t("draft.title"), props={"tasks": []})


def _writing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("draft", "running")
    box = ctx.data.get("box")
    ctx.data["made"] = draft(ctx, ctx.data["report"], [box] if box else None, handle.check)
    handle.task("draft", "done" if ctx.data["made"] else "failed")
    return "written"


def _written_step(ctx: Ctx) -> dict:
    made = ctx.data.get("made")
    return make_step("written", "message", ctx.t("draft.title"),
                     props={"tone": "success" if made else "info", "text": ctx.t("draft.done" if made else "draft.none")},
                     actions=[action("open", ctx.t("report.open"), "primary", href=f"/simple/reports/{ctx.data['report']}")])


FLOW = register_flow(Flow(
    kind="draft_report",
    start="writing",
    total=1,
    permissions=("write",),
    begin=_begin,
    states={
        "writing": State("writing", _writing_step, job=_writing_job, tasks=lambda ctx: [("draft", "task.draft")]),
        "written": State("written", _written_step, terminal=True),
    },
))
