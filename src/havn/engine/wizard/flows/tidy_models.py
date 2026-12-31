"""Flow ``tidy_models``: several models about one thing become one.

writing → proposal → applying → done → undoing → undone. The engineer view starts it, and shows its steps itself. A
proposal is only made when every row of everything that reads the models is as it was (engine/tidy).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from havn.engine.ai.gate import scrub_text
from havn.engine.changesets import ChangeSetError, create_change_set, discard_change_set
from havn.engine.secrets import mask_output
from havn.engine.semantic import load_metrics
from havn.engine.tidy import apply, find, merge, prompt, prove
from havn.engine.transform.discovery import discover_all_models
from havn.engine.used_by import downstream_of, used_by
from havn.engine.wizard import jobs, llm, warehouse
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State, WizardProblem, register_flow
from havn.engine.wizard.flows.question.shared import files_lock, user_of
from havn.engine.wizard.plans import parts
from havn.engine.wizard.plans.placing import again, insist_on
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources.disconnect import digest, wizard_texts
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.tidy")
ATTEMPTS = 3


def _begin(ctx: Ctx, asked: str) -> str:
    """``asked`` is JSON: the models, and what was decided about their conditions."""
    ctx.data["asked"] = json.loads(asked)
    return "writing"


def _progress(state: str):
    return lambda ctx: make_step(
        state, "progress", ctx.t("tidy.title"), props={"tasks": [], "asked": ctx.data["asked"]}
    )


# -- working it out -------------------------------------------------------------


def _group(ctx: Ctx, cur: Any) -> dict[str, Any]:
    """The models as they go together now. They may have changed since the page was read."""
    models = find.by_name(discover_all_models(ctx.rt.project_dir, ctx.rt.config()))
    found = find.find(cur, ctx.rt.project_dir, ctx.rt.config(), models)
    asked = set(ctx.data["asked"]["models"])
    group = next((g for g in found.groups if asked <= {m["name"].lower() for m in g["models"]}), None)
    if group is None:
        raise WizardProblem(ctx.t("tidy.changed"), final=True)
    return group


def _task(ctx: Ctx, cur: Any, group: dict[str, Any]) -> merge.Task:
    asked = ctx.data["asked"]
    members = [m["name"].lower() for m in group["models"] if m["name"].lower() in asked["models"]]
    if barred := merge.own_rules(cur, ctx.rt.project_dir, members):
        raise WizardProblem(ctx.t("tidy.own_rules", model=barred[0]), final=True)
    task = merge.task(
        cur, ctx.rt.project_dir, ctx.rt.config(), members, asked.get("choices") or {}, group["conditions"]
    )
    if len(task.readers) > merge.MOST_READERS:
        raise WizardProblem(ctx.t("tidy.too_many", count=len(task.readers)), final=True)
    return task


def _payload(ctx: Ctx, cur: Any, task: merge.Task) -> dict[str, Any]:
    columns = {f"{s}.{t}".lower(): c for (s, t), c in _typed(cur).items()}
    before = {m.full_name.lower(): m for m in task.before()}

    def sql(name: str) -> str:
        return mask_output(before[name].sql, ctx.rt.project_dir)

    held = {c["id"]: c["sql"] for c in ctx.data["conditions"]}
    decided = [
        {"condition": held[i], "holds_for": "all of them" if how == "everywhere" else "none of them"}
        for i, how in (ctx.data["asked"].get("choices") or {}).items()
        if i in held and how in ("everywhere", "nowhere")
    ]
    return {
        "locale": ctx.locale,
        "models": [
            {
                "name": n,
                "sql": sql(n),
                "rows": warehouse.row_count(cur, *n.split(".", 1)),
                "columns": columns.get(n, {}),
            }
            for n in task.members
        ],
        "readers": [{"name": n, "sql": sql(n)} for n in task.readers],
        "names_taken": sorted(set(task.models) - set(task.members)),
        **({"decided": decided} if decided else {}),
    }


def _typed(cur: Any) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    for schema, table, column, kind in warehouse.every_column(cur):
        out.setdefault((schema, table), {})[column] = kind
    return out


def _tried(
    ctx: Ctx, handle: jobs.JobHandle, cur: Any, task: merge.Task, said: dict
) -> tuple[merge.Merge | None, list[Any], int]:
    """The merge when it holds, or what is wrong with it. The number is how many models were compared."""
    made, wrong = merge.read(task, said, warehouse.relations(cur))
    if made is None:
        return None, wrong, 0
    after, wrong = merge.after(task, made)
    if wrong:
        return None, wrong, 0
    handle.task("tidy_prove", "running")
    names = sorted({c for cols in _typed(cur).values() for c in cols} | set(task.models) | {made.shared})
    try:
        found = prove.held_against(cur, task.before(), after, set(task.members), made.stands_for, check=handle.check)
    except prove.CannotBuild as e:
        return None, [{"model": e.model, "does_not_build": scrub_text(e.message, names)}], 0
    except TimeoutError:
        raise WizardProblem(ctx.t("tidy.too_slow"), final=True) from None
    return made, [{"model": n, **d} for n, d in found.items() if d], len(found)


def _written(ctx: Ctx, handle: jobs.JobHandle, cur: Any, task: merge.Task, payload: dict) -> tuple[merge.Merge, int]:
    said, wrong = None, []
    wizard = load_wizard_config(ctx.rt.config())
    for _ in range(ATTEMPTS):
        handle.check()
        handle.task("tidy_write", "running")
        more = {"last_answer": said, "problems": wrong} if said else {}
        with ctx.rt.write_cursor() as own:
            said = llm.call(
                "merge_models",
                system=prompt.MERGE,
                payload=payload | more,
                schema=prompt.SCHEMA,
                session=ctx.session,
                conn=own,
                tier="builder",
                provider=ctx.rt.provider,
                cap=wizard.monthly_token_cap,
            )
        made, wrong, compared = _tried(ctx, handle, cur, task, said)
        if made and not wrong:
            handle.task("tidy_write", "done")
            handle.task("tidy_prove", "done")
            return made, compared
        logger.info("A merge of %s did not hold: %s", ", ".join(task.members), wrong[:5])
    first = wrong[0]
    if isinstance(first, dict) and "does_not_build" not in first:
        raise WizardProblem(ctx.t("tidy.not_same", model=first["model"]))
    raise WizardProblem(
        ctx.t(
            "tidy.not_written", why=first if isinstance(first, str) else f"{first['model']}: {first['does_not_build']}"
        )
    )


def _writing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    rt = ctx.rt
    handle.task("tidy_read", "running")
    with rt.read_cursor() as cur:
        if cur is None:
            raise WizardProblem(ctx.t("tidy.changed"), final=True)
        group = _group(ctx, cur)
        ctx.data["conditions"] = group["conditions"]
        task = _task(ctx, cur, group)
        were = apply.answer_texts(rt.project_dir)
        payload = _payload(ctx, cur, task)
        handle.task("tidy_read", "done")
        made, compared = _written(ctx, handle, cur, task, payload)
        moved = _moved(cur, task) if task.decided else []
        uses = used_by(rt.project_dir, rt.config(), cur, task.members, models=list(task.models.values()))["uses"]
    ctx.data["merge"] = {
        "change_set": _checked(ctx, handle, task, made.files),
        "shared": made.shared,
        "members": task.members,
        "gone": made.gone,
        "kept": task.kept,
        "new": made.shared not in task.models,
        "readers": task.readers,
        "compared": compared,
        "answers": made.answers,
        "were": {s: were[s] for s in made.answers},
        "rule": made.rule if task.decided else None,
        "moved": moved,
        "uses": [{k: u.get(k) for k in ("kind", "name", "id")} for u in uses],
        "targets": [
            made.shared,
            *(n for n in task.members if n in task.kept and n != made.shared),
            *(n for n in downstream_of(task.models.values(), task.members) if n.lower() not in task.members),
        ],
    }
    return "proposal"


def _checked(ctx: Ctx, handle: jobs.JobHandle, task: merge.Task, files: dict[str, str | None]) -> str:
    """The files as a change set the project's own checks have passed."""
    rt = ctx.rt
    handle.task("tidy_check", "running")
    cs = create_change_set(
        rt.project_dir,
        [{"path": p, "content": c} for p, c in files.items()],
        source=_source(ctx, task),
        title=f"Merge {', '.join(task.members)}",
    )
    report = rt.verify(cs.id, str(ctx.user.get("role") or "viewer")).report or {}
    if not report.get("ok"):
        why = next((c["summary"] for c in report.get("checks") or [] if c["status"] == "fail"), "")
        discard_change_set(rt.project_dir, cs.id)
        raise WizardProblem(ctx.t("tidy.checks", why=why))
    handle.task("tidy_check", "done")
    return cs.id


def _source(ctx: Ctx, task: merge.Task) -> str:
    """Files only the wizard has written stay its own: they go when the last answer that uses them does."""
    made = wizard_texts(ctx.rt.project_dir)
    paths = [merge.rel(task, n) for n in task.members]
    own = all(digest((ctx.rt.project_dir / p).read_text(encoding="utf-8")) in made.get(p, ()) for p in paths)
    return "wizard" if own else "tidy"


def _moved(cur: Any, task: merge.Task) -> list[dict[str, Any]]:
    """The models whose rows change by what was decided: ``{model, rows_before, rows_after}``."""
    found = prove.held_against(cur, list(task.models.values()), task.before(), set(task.decided), {})
    return [
        {"model": n, "rows_before": d.get("rows_before"), "rows_after": d.get("rows_after")}
        for n, d in found.items()
        if d and n not in task.members
    ]


# -- the proposal -----------------------------------------------------------------

_SHOWN = ("shared", "members", "gone", "kept", "new", "readers", "compared", "rule", "moved", "uses", "change_set")


def _props(ctx: Ctx, tone: str, text: str) -> dict[str, Any]:
    held = ctx.data.get("merge") or {}
    return {
        "tone": tone,
        "text": text,
        "merge": {**{k: held.get(k) for k in _SHOWN}, "answers": sorted(held.get("answers") or {})},
    }


def _proposal_step(ctx: Ctx) -> dict:
    return make_step(
        "proposal",
        "message",
        ctx.t("tidy.ready"),
        props=_props(ctx, "info", ctx.t("tidy.ready")),
        actions=[action("apply", ctx.t("tidy.apply"), "primary"), action("discard", ctx.t("tidy.discard"), "quiet")],
    )


def _proposal_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "apply":
        return Go("applying")
    _discard(ctx)
    return Go("closed")


def _discard(ctx: Ctx) -> None:
    try:
        discard_change_set(ctx.rt.project_dir, ctx.data["merge"]["change_set"])
    except ChangeSetError as e:
        logger.debug("Nothing to discard: %s", e)


def _applying_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    rt, held = ctx.rt, ctx.data["merge"]
    if not held.get("applied"):
        _write_files(ctx, handle)
        held = ctx.data["merge"]
    handle.task("tidy_files", "done")
    handle.task("tidy_build", "running")
    try:
        why = _build(ctx, held["targets"])
    except RuntimeError:  # another run kept the warehouse for itself, and nothing was built
        _files_back(ctx)
        raise WizardProblem(ctx.t("problem.gate_timeout"), final=True) from None
    if why is not None:
        _put_back(ctx)
        raise WizardProblem(ctx.t("tidy.build_failed", why=scrub_text(why, held["targets"])), final=True)
    with rt.write_cursor() as cur:
        apply.drop(cur, held["gone"])
    _check_answers(ctx, list(held["were"]))
    handle.task("tidy_build", "done")
    return "done"


def _check_answers(ctx: Ctx, slugs: list[str]) -> None:
    """Hold each answer against its sources again. It says when that was last done, and its models were built after."""
    metrics, _ = load_metrics(ctx.rt.project_dir)
    with ctx.rt.read_cursor() as cur:
        known = parts.sources_now(cur, ctx.rt.project_dir, ctx.rt.config())
        for a in answers.list_answers(ctx.rt.project_dir):
            if a["slug"] in slugs:
                again(cur, ctx.rt.project_dir, a, metrics, known)


def _build(ctx: Ctx, targets: list[str]) -> str | None:
    """What went wrong, or None. The job's own wait stops for a cancelled session, and this is to be finished."""
    result = insist_on(jobs, lambda: ctx.rt.run_transform(targets))
    return (
        None
        if result.get("status") == "success"
        else str(result.get("error") or ", ".join(map(str, result.get("failed") or [])))
    )


def _write_files(ctx: Ctx, handle: jobs.JobHandle) -> None:
    rt, held, user = ctx.rt, ctx.data["merge"], user_of(ctx)
    handle.task("tidy_files", "running")
    with files_lock:
        try:
            were = apply.files(
                rt.project_dir, held["change_set"], held["answers"], held["were"], user, words_hold=not held["moved"]
            )
        except (ChangeSetError, apply.Edited):
            _discard(ctx)
            raise WizardProblem(ctx.t("tidy.changed"), final=True) from None
        now = apply.answer_texts(rt.project_dir, list(were))
        ctx.data["merge"] = held | {"were": were, "now": now, "applied": True}
        handle.checkpoint(merge=ctx.data["merge"])
    rt.invalidate()


def _files_back(ctx: Ctx) -> None:
    held = ctx.data["merge"]
    with files_lock:
        apply.undo_files(ctx.rt.project_dir, held["change_set"], held["were"], held["now"], user_of(ctx))
    ctx.data["merge"] = held | {"applied": False}
    ctx.rt.invalidate()


def _put_back(ctx: Ctx) -> None:
    """The files and the tables as they were."""
    rt, held = ctx.rt, ctx.data["merge"]
    _files_back(ctx)
    models = [*held["members"], *(t for t in held["targets"] if t not in held["members"] and t != held["shared"])]
    if why := _build(ctx, models):
        logger.error("The models could not be built as they were: %s", why)
    if held["new"]:
        with rt.write_cursor() as cur:
            apply.drop(cur, [held["shared"]])
    _check_answers(ctx, list(held["were"]))


def _done_step(ctx: Ctx) -> dict:
    return make_step(
        "done",
        "message",
        ctx.t("tidy.done"),
        props=_props(ctx, "success", ctx.t("tidy.done")),
        actions=[action("close", ctx.t("tidy.close"), "primary"), action("undo", ctx.t("tidy.undo"), "quiet")],
    )


def _undoing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("tidy_files", "running")
    try:
        _put_back(ctx)
    except (ChangeSetError, apply.Edited):
        raise WizardProblem(ctx.t("tidy.undo_edited"), final=True) from None
    handle.task("tidy_files", "done")
    handle.task("tidy_build", "done")
    return "undone"


def _last(state: str, tone: str):
    return lambda ctx: make_step(
        state,
        "message",
        ctx.t(f"tidy.{state}"),
        props=_props(ctx, tone, ctx.t(f"tidy.{state}")),
        actions=[action("home", ctx.t("action.home"), "primary", href="/")],
    )


_FILES = [("tidy_files", "task.tidy_files"), ("tidy_build", "task.tidy_build")]
FLOW = register_flow(
    Flow(
        kind="tidy_models",
        start="writing",
        total=1,
        begin=_begin,
        states={
            "writing": State(
                "writing",
                _progress("writing"),
                job=_writing_job,
                tasks=lambda ctx: [(f"tidy_{x}", f"task.tidy_{x}") for x in ("read", "write", "prove", "check")],
            ),
            "proposal": State("proposal", _proposal_step, handle=_proposal_handle),
            "applying": State("applying", _progress("applying"), job=_applying_job, tasks=lambda ctx: _FILES),
            "done": State("done", _done_step, handle=lambda ctx, a: Go("undoing" if a.action == "undo" else "closed")),
            "undoing": State("undoing", _progress("undoing"), job=_undoing_job, tasks=lambda ctx: _FILES),
            "undone": State("undone", _last("undone", "info"), terminal=True),
            "closed": State("closed", _last("closed", "info"), terminal=True),
        },
    )
)
