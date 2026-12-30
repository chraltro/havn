"""Flow ``remove_source``: disconnect a source the wizard connected.

confirm → removing → removed. The confirm step names the answers that go with
the source. A source whose script was changed by hand is not removed here.
"""

from __future__ import annotations

from havn.engine.wizard import jobs
from havn.engine.wizard.access import is_own_file
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State, register_flow, spreadsheet
from havn.engine.wizard.flows.new_source import connections, may_change, source_label
from havn.engine.wizard.sources import disconnect
from havn.engine.wizard.steps import action, make_step


def _begin(ctx: Ctx, source: str) -> str:
    entry = connections(ctx.rt.project_dir)[source]
    ctx.data["connection"] = source
    ctx.data["label"] = source_label(source, entry, ctx.locale)
    ctx.data["mine"] = is_own_file(entry, ctx.user)
    ctx.data["is_file"] = entry.get("connector") == spreadsheet.CONNECTOR
    return "confirm"


def _sources_link(ctx: Ctx, key: str, kind: str) -> dict:
    return action("sources", ctx.t(key), kind, href="/simple/sources")


def _confirm_step(ctx: Ctx) -> dict:
    label = ctx.data["label"]
    title = ctx.t("remove.title", source=label)
    try:
        removal = disconnect.plan(ctx.rt.project_dir, ctx.rt.config(), ctx.data["connection"])
    except KeyError:  # removed in another tab
        return _removed_step(ctx)
    if removal.blocked:
        return make_step("confirm", "message", title,
                         props={"tone": "info", "text": ctx.t(removal.blocked, source=label)},
                         actions=[_sources_link(ctx, "removed.sources", "primary")])
    return make_step(
        "confirm", "message", title,
        props={"tone": "info", "text": ctx.t("remove.text_file" if ctx.data.get("is_file") else "remove.text", source=label), "groups": disconnect.groups(ctx, removal)},
        actions=[_sources_link(ctx, "remove.keep", "quiet"), action("remove", ctx.t("remove.confirm"), "primary")])


def _confirm_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "connect":  # the source was gone already
        return _removed_handle(ctx, answer)
    return Go("removing")


def _removing_step(ctx: Ctx) -> dict:
    return make_step("removing", "progress", ctx.t("removing.title", source=ctx.data["label"]), props={"tasks": []})


def _tasks(ctx: Ctx) -> list[tuple[str, str]]:
    return [(i, "task.remove_file" if i == "remove_files" and ctx.data.get("is_file") else key) for i, key in disconnect.TASKS]


def _removing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    disconnect.remove(ctx, handle, ctx.data["connection"])
    return "removed"


def _removed_step(ctx: Ctx) -> dict:
    return make_step(
        "removed", "message", ctx.t("removed.title"),
        props={"tone": "success", "text": ctx.t("removed.text", source=ctx.data["label"])},
        actions=[action("connect", ctx.t("removed.connect"), "primary"),
                 _sources_link(ctx, "removed.sources", "quiet")])


def _removed_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale))


FLOW = register_flow(Flow(
    kind="remove_source",
    start="confirm",
    total=2,
    allowed=may_change,
    forbidden_key="needs_admin",
    identifiers=lambda ctx: [ctx.data.get("connection") or ""],
    begin=_begin,
    states={
        "confirm": State("confirm", _confirm_step, _confirm_handle),
        "removing": State("removing", _removing_step, job=_removing_job, tasks=_tasks),
        "removed": State("removed", _removed_step, _removed_handle, terminal=True),
    },
))
