"""Flow ``load_source``: load a source again now, or every one that does not have yesterday yet, with everything built on it.

loading → loaded, or load_failed with the reason and what can be done about it.
A load that fails leaves the rows from the last one where they are.
"""

from __future__ import annotations

import logging
from pathlib import Path

from havn.engine.ingest_sources import project_sources
from havn.engine.wizard import failures, jobs, placing, warehouse
from havn.engine.wizard.access import is_own_file, may_connect
from havn.engine.wizard.copy import num
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State, register_flow, spreadsheet
from havn.engine.wizard.flows.new_source import source_label
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")


def _begin(ctx: Ctx, source: str) -> str:
    """``source`` is one of them, or empty for all that have not been loaded since yesterday ended."""
    known = project_sources(ctx.rt.project_dir)
    names = [source] if source else late(ctx)
    labels = [source_label(n, known[n], ctx.locale) for n in names]
    ctx.data.update({"connection": names[0], "label": labels[0], "sources": names, "left": names, "labels": labels})
    return "loading"


def late(ctx: Ctx) -> list[str]:
    """The sources that do not have yesterday yet."""
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard import yesterday

    with ctx.rt.read_cursor() as cur:
        found = yesterday.missing(cur, ctx.rt.project_dir, workspace_today(ctx.rt.config())) if cur is not None else None
    return list(found["sources"]) if found else []


def _loading_step(ctx: Ctx) -> dict:
    return make_step("loading", "progress", ctx.t("loading.title"), props={"tasks": []})


def _loading_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.circuit_breaker import default_breaker

    rt = ctx.rt
    known = project_sources(rt.project_dir)
    names = ctx.data.get("sources") or [ctx.data["connection"]]
    handle.task("load", "running")
    # What was loaded before one of them stopped is not loaded twice.
    for name in list(ctx.data.get("left") or names):
        entry = known.get(name)
        ctx.data.update({"connection": name, "label": source_label(name, entry, ctx.locale) if entry else ctx.data["label"]})
        if entry is None:  # disconnected in another tab
            ctx.data["reason"] = ctx.t("load_source.gone", source=ctx.data["label"])
            return "load_failed"
        script = str(entry["script"])
        # A script that failed several times is left alone for a while. Somebody asking for it now has a reason to.
        default_breaker.reset(Path(script).name)
        run = handle.wait_for_gate(lambda script=script: rt.run_script(script, ctx.user), ctx.t("progress.waiting_gate"), "load")
        if run.get("status") != "success":
            ctx.data["reason"] = why(rt.project_dir, name, entry, str(run.get("error") or ""), ctx.locale)
            return "load_failed"
        ctx.data["held"] = [*(ctx.data.get("held") or []), *(str(h["column"]) for h in run.get("held") or [])]
        ctx.data["left"] = [n for n in ctx.data.get("left") or names if n != name]
    entries = {n: known[n] for n in names if n in known}
    with rt.read_cursor() as cur:
        ctx.data["rows"] = sum(warehouse.row_count(cur, "landing", t) for e in entries.values() for t in e.get("tables") or []
                               if warehouse.table_exists(cur, "landing", t))
    handle.task("load", "done", ctx.t("choose_tables.rows", rows=num(ctx.data["rows"], ctx.locale)))

    changes = [placing.Change(connection=n, tables=list(e.get("tables") or [])) for n, e in entries.items()]
    built = {x for change in changes for x in placing.behind(ctx, change)[0]}
    if built:
        handle.task("build", "running")
        models = placing._models(rt.project_dir, rt.config())
        run = handle.wait_for_gate(lambda: rt.run_transform([models[n].full_name for n in sorted(built)]),
                                   ctx.t("progress.waiting_gate"), "build")
        ctx.data["not_built"] = [] if run.get("status") == "success" else sorted(str(n) for n in run.get("failed") or [])
        for change in changes:
            placing.recheck(ctx, change)
    handle.task("build", "done")
    ctx.data["sold"] = _sold(ctx, names)
    return "loaded"


def _sold(ctx: Ctx, names: list[str]) -> str | None:
    """What was sold on the newest day that came, as this person may see it."""
    from havn.engine.dashboards.windows import workspace_today
    from havn.engine.wizard import yesterday

    try:
        with ctx.rt.read_cursor() as cur:
            return yesterday.newest(cur, ctx.rt.project_dir, ctx.user, names, workspace_today(ctx.rt.config()), ctx.locale)
    except Exception:  # noqa: BLE001 - the load went well, and the page says that
        logger.warning("What was sold on the newest day could not be read", exc_info=True)
        return None


def why(project_dir: Path, name: str, entry: dict, error: str, locale: str) -> str:
    """What stopped a load, in words: the known causes explained, and the rest as it was said, without secrets."""
    from havn.engine.secrets import mask_output
    from havn.engine.wizard.copy import t

    error = mask_output(error, project_dir)
    label = source_label(name, entry, locale)
    return failures.explain(str(entry.get("connector")), error, locale, source=label) or (
        t("load_source.said", locale, message=placing._scrub(error)[:300]) if error else t("load_source.silent", locale))


def _loaded_step(ctx: Ctx) -> dict:
    if ctx.data.get("sold"):
        text = f"{ctx.data['sold']} {ctx.t('load_source.again')}"
    else:
        text = ctx.t("load_source.done", source=" og ".join(ctx.data.get("labels") or [ctx.data["label"]]) if ctx.locale == "nb"
                     else " and ".join(ctx.data.get("labels") or [ctx.data["label"]]), rows=num(ctx.data["rows"], ctx.locale))
    if ctx.data.get("held"):
        text += " " + ctx.t("load_source.held", columns=", ".join(ctx.data["held"][:5]))
    if ctx.data.get("not_built"):
        text += " " + ctx.t("load_source.not_built", tables=", ".join(ctx.data["not_built"][:5]))
    return make_step("loaded", "message", ctx.t("load_source.done_title"),
                     props={"tone": "info" if ctx.data.get("not_built") else "success", "text": text},
                     actions=[action("home", ctx.t("action.home"), "primary", href="/simple"),
                              action("sources", ctx.t("removed.sources"), "quiet", href="/simple/sources")])


def _failed_step(ctx: Ctx) -> dict:
    entry = project_sources(ctx.rt.project_dir).get(ctx.data["connection"])
    actions = [action("sources", ctx.t("removed.sources"), "quiet", href="/simple/sources")]
    if entry:
        is_file = entry.get("connector") == spreadsheet.CONNECTOR
        if (may_connect(ctx.user) or is_own_file(entry, ctx.user)) and has_login(entry):
            actions.append(action("login", ctx.t("load_source.new_file" if is_file else "load_source.new_login"), "secondary"))
        actions.append(action("retry", ctx.t("action.retry"), "primary"))
    return make_step("load_failed", "message", ctx.t("load_source.failed_title", source=ctx.data["label"]),
                     props={"tone": "problem", "text": f"{ctx.data['reason']} {ctx.t('load_source.kept')}"}, actions=actions)


def _failed_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action != "login":
        return Go("loading")
    from havn.engine.wizard import flows

    return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale, source=ctx.data["connection"]))


def has_login(entry: dict) -> bool:
    """Whether there is something to fill in for this source: a login, an address or a file. The samples have none."""
    from havn.engine.wizard import library

    if entry.get("outside"):
        return False  # changed where it was made

    src = library.source(str(entry.get("connector") or ""))
    return entry.get("connector") == spreadsheet.CONNECTOR or bool(src and src.fields)


def has_tables(entry: dict) -> bool:
    """Whether the source has tables to choose between. An address has the one."""
    from havn.engine.connector import get_connector
    from havn.engine.wizard import library

    src = library.source(str(entry.get("connector") or ""))
    return bool(src) and (not src.one_table or get_connector(src.connector).keeps_table_names) and (not entry.get("outside") or bool(entry.get("takes")))


FLOW = register_flow(Flow(
    kind="load_source",
    start="loading",
    total=1,
    permissions=("execute",),
    identifiers=lambda ctx: list(ctx.data.get("sources") or [ctx.data.get("connection") or ""]),
    begin=_begin,
    states={
        "loading": State("loading", _loading_step, job=_loading_job,
                         tasks=lambda ctx: [("load", "task.load"), ("build", "task.pack_build")]),
        "loaded": State("loaded", _loaded_step, terminal=True),
        "load_failed": State("load_failed", _failed_step, _failed_handle),
    },
))
