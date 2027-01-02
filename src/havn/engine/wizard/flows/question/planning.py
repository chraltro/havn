"""A plan from the language model: what it is told, and asking again until the plan holds."""

from __future__ import annotations

import contextvars
import re
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Callable

from havn.clock import now_utc
from havn.engine.ai.gate import table_context
from havn.engine.governance.catalog import pinned
from havn.engine.semantic import load_metrics
from havn.engine import descriptions, why
from havn.engine.wizard import jobs, notes, prompts, rules, warehouse
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.flows import Ctx, WizardProblem
from havn.engine.wizard.flows.question import writing
from havn.engine.wizard.flows.question.files import files_of_build, unconfirmed_files, used_elsewhere
from havn.engine.wizard.flows.question.shared import (
    MAX_MODELS_DESCRIBED,
    CannotAnswer,
    PlanFailed,
    as_sentence,
    built_relations,
    call_model,
    columns_by_relation,
    described,
    fail_message,
    in_full,
    models_here,
    playbooks_here,
    sources_behind,
)
from havn.engine.wizard.llm import InvalidModelOutput, validate_json
from havn.engine.wizard.numbers import due_dates, hidden, missing_budget, shown_period
from havn.engine.wizard.plans import changes, column_texts, lookup, plan_check, splitting
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans.fixed_dates import problems
from havn.engine.wizard.plans.shared_controls import shared_controls
from havn.engine.wizard.texts import text_check


def plan_context(ctx: Ctx, columns: dict[str, set[str]], *, playbook: bool) -> plans.PlanContext:
    metrics, _ = load_metrics(ctx.rt.project_dir)
    # What was built and did not hold is removed before the next build, so a new
    # plan may use its names again and may not read its models. An answer that
    # stands is not: it stays until the new one is confirmed.
    build = {} if ctx.data.get("built") else ctx.data.get("build") or {}
    own = files_of_build(build) - used_elsewhere(ctx, build)
    # What a change is put in the place of is written over.
    own |= set((ctx.data.get("taking") or {}).get("were") or ())
    own_models = {plans.model_name(p) for p in own}
    return plans.PlanContext(
        project_dir=ctx.rt.project_dir,
        source_tables=set(columns),
        existing_models={m.full_name.lower() for m in models_here(ctx)} - own_models,
        existing_metrics={n for n, m in metrics.items() if f"metrics/{m.source_path}" not in own},
        existing_relations=built_relations(ctx) - own_models,
        session_files=own,
        playbook=playbook,
        sources=sources_behind(ctx, columns),
        must_read=ctx.data.get("read_from"),
    )


def build_payload(ctx: Ctx, columns: dict[str, set[str]], pctx: plans.PlanContext) -> dict:
    """``build_plan``'s input. Table contents only through ``table_context``."""
    wizard = load_wizard_config(ctx.rt.config())
    tables = []
    # What a bronze model passes on is listed there, once.
    again = {d.lower() for m in models_here(ctx) if m.schema.lower() == "bronze" for d in m.depends_on}
    texts = described(ctx)
    with ctx.rt.read_cursor() as cur, pinned():
        for key in sorted(columns):
            schema, table = key.split(".", 1)
            shown = table_context(cur, schema, table, wizard.sample_rows, project_dir=ctx.rt.project_dir,
                                  values=wizard.share_results and key not in again, user=ctx.user)
            if pctx.sources:
                shown["source"] = pctx.sources.name(pctx.sources.source_of[key], ctx.locale)
            tables.append(descriptions.on_table(shown, texts))
    conventions = prompts.CONVENTIONS
    if name := ctx.data.get("own_name"):
        conventions += "\n" + prompts.OWN_NAMES.format(name=name)
    if form := ctx.data.get("shown_as"):
        conventions += "\n" + prompts.SHOWN_AS.format(form=form)
    if called := ctx.data.get("called"):
        conventions += "\n" + prompts.CALLED.format(names=", ".join(f"“{n}”" for n in called))
    if overdue := rules.on_overdue(ctx.rt.project_dir, columns):
        conventions += "\n" + overdue
    if own := rules.for_model(ctx.rt.project_dir):
        conventions += "\n" + prompts.OWN_RULES + own
    return {
        "goal": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "feedback": list(ctx.data.get("feedback") or []),
        "locale": ctx.locale,
        "tables": tables,
        "existing_models": _existing_models(ctx, pctx),
        "existing_metrics": _existing_metrics(ctx, pctx),
        "conventions": conventions,
        **({"divided": own} if (own := splitting.own_way(ctx.rt.project_dir)) else {}),
    }


def _asked_in_words(ctx: Ctx) -> list[str]:
    """What the user has written about this answer, and what the company's words mean."""
    said = [ctx.data.get("typed"), ctx.data.get("goal"), ctx.data.get("change"), *(ctx.data.get("feedback") or []),
            *(c.get("answer") for c in ctx.data.get("clarifications") or []),
            *(w["means"] for w in rules.load(ctx.rt.project_dir)["words"]), *notes.texts(ctx.rt.project_dir)]
    return [str(s) for s in said if s]


def _split_problems(ctx: Ctx, plan: dict, before: dict) -> list[dict]:
    """Whether the shared costs are divided the way the company does it. An answer that has a way already keeps it."""
    own = splitting.own_way(ctx.rt.project_dir)
    return [plans.failure("plan_split", p) for p in splitting.problems(plan.get("answer") or {}, own, splitting.how(before.get("answer") or {}))] if own else []


def tables_by_name(ctx: Ctx, columns: dict[str, set[str]], text: str | None = None) -> list[dict]:
    """Every table there is to choose from, by its columns and what is written of them.

    Those that are loaded come first, then :func:`model_columns`.
    """
    known = sources_behind(ctx, columns)
    loaded = [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
              for t in sorted(columns)]
    return descriptions.on_names(loaded, described(ctx)) + model_columns(ctx, text)


def model_columns(ctx: Ctx, text: str | None = None) -> list[dict]:
    """The silver and gold tables that are built, by the names of their columns, nearest to ``text`` or the question first."""
    with ctx.rt.read_cursor() as cur:
        found = warehouse.columns_in(cur, ("silver", "gold")) if cur is not None else {}
    unconfirmed = {plans.model_name(p) for p in unconfirmed_files(ctx)}
    out = [{"table": f"{schema}.{table}".lower(), "source": "calculated", "columns": sorted(c.lower() for c in cols)}
           for (schema, table), cols in found.items() if f"{schema}.{table}".lower() not in unconfirmed]
    said = [in_full(ctx), *(str(ctx.data.get(k) or "") for k in ("asks", "change"))]
    asked = _words_of(" ".join(said) if text is None else text)
    chosen = ctx.data.get("read_from")
    texts = described(ctx)
    about = {m["table"]: texts[m["table"]].about for m in out if m["table"] in texts}
    def fits(m: dict) -> int:
        return len(asked & _words_of(" ".join([m["table"], *m["columns"], about.get(m["table"], "")])))

    out.sort(key=lambda m: (m["table"] != chosen, -fits(m), m["table"]))
    return descriptions.on_names(out[:2 * MAX_MODELS_DESCRIBED], texts)


def _words_of(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-zæøå0-9]+", text.lower()) if len(w) > 2}


def _existing_models(ctx: Ctx, pctx: plans.PlanContext) -> list:
    """What the builder may read besides the sources: the nearest models with their columns, the others by name.

    The models of the plan being changed are left out: it holds them whole.
    """
    own = set(plans.plan_models(ctx.data.get("plan") or {}))
    texts = described(ctx)
    names = [m["table"] for m in model_columns(ctx) if m["table"] not in own
             and m["table"] in pctx.existing_models | pctx.existing_relations]
    out: list = []
    with ctx.rt.read_cursor() as cur, pinned():
        for name in names[:MAX_MODELS_DESCRIBED]:
            shown = table_context(cur, *name.split(".", 1), 2, project_dir=ctx.rt.project_dir, user=ctx.user)
            out.append(descriptions.on_table(shown, texts))
    told = {m["table"] for m in out} | own | {plans.model_name(p) for p in unconfirmed_files(ctx)}
    return out + sorted(n for n in pctx.existing_models | pctx.existing_relations
                        if n not in told and n.startswith(("silver.", "gold.")))


def _existing_metrics(ctx: Ctx, pctx: plans.PlanContext) -> list[dict]:
    """The numbers the company has defined, so that a new answer means the same by them."""
    metrics, _ = load_metrics(ctx.rt.project_dir)
    own = set(((ctx.data.get("plan") or {}).get("answer") or {}).get("spec", {}).get("metrics") or [])
    unconfirmed = unconfirmed_files(ctx)
    return [{"name": n, "description": m.description, "model": m.model, "measure": m.measure,
             "dimensions": list(m.dimensions), "time_dimension": m.time_dimension, "filters": list(m.filters)}
            for n, m in sorted(metrics.items()) if n in pctx.existing_metrics and n not in own
            and f"metrics/{m.source_path}" not in unconfirmed]


def ask_for_plan(ctx: Ctx, purpose: str, payload: dict, pctx: plans.PlanContext, *, harder: bool = False) -> tuple[dict, list[dict]]:
    """One builder call and the static checks of what it returned. CannotAnswer when it gives alternatives instead.

    For a change, and for a repair of a plan there is, the model gives the
    parts that change, and they are put together with ``previous_plan`` here.
    ``harder`` has it think longer.
    """
    change = "change" in payload
    before = payload.get("previous_plan") or {}
    system = prompts.CHANGE_PLAN if change else prompts.BUILD_PLAN if purpose == "build_plan" else prompts.REPAIR_PLAN
    schema = prompts.CHANGE_SCHEMA if change else prompts.BUILD_SCHEMA if purpose == "build_plan" else prompts.REPAIR_SCHEMA
    raw: dict = {}
    try:
        raw = lookup.ask(ctx, partial(call_model, effort=LAST_TRY_EFFORT) if harder else call_model, purpose, system,
                         payload, schema)
        notes.take(ctx.rt.project_dir, ctx.user, ctx.data, raw, afresh=purpose == "build_plan" or change)
        if done := raw.pop("changed", None):
            ctx.data["changed_so" if change else "repaired"] = done
        if cannot := raw.pop("cannot", None):
            raise CannotAnswer(as_sentence(cannot["reason"]), [a.strip() for a in cannot["alternatives"] if a.strip()])
        if change:
            # Once it is another question, what is changed in it later does not make it the saved one again.
            ctx.data["apart"] = bool(raw.pop("new_question", False) or (ctx.data.get("apart") and not ctx.data.get("saved")))
            if ctx.data["apart"] and not ctx.data.get("own_question"):
                ctx.data["own_question"] = ctx.data.get("change")
            raw = changes.merge(before, raw)
        elif before:
            raw = changes.merge(before, raw)
        if errors := validate_json(raw, prompts.PLAN_SCHEMA):
            raise InvalidModelOutput("", errors)
        dates, asked_time = shown_period.problems(raw), shown_period.named(raw.get("answer") or {})
        raw = shown_period.settled(raw)
        if change and changes.only_looks(before, raw):
            # Its calculation has been checked, by the rules of where it came from.
            looks = changes.take_looks(ctx.data["plan"], plans.localise(raw, ctx.locale))
            return raw, plan_check.check_plan(looks, plan_context(ctx, columns_by_relation(ctx), playbook=ctx.data.get("plan_source") == "playbook"))
        if not change:
            raw = plans.keep_range(raw, before)
        raw = column_texts.filled(plans.tidy(raw, ctx.rt.project_dir), before, described(ctx), ctx.locale)
        raw = free_names(ctx, raw, pctx)
        raw = shared_controls(plan_check.without_unread_controls(raw, pctx))
        raw = plans.with_links(raw, pctx, ctx.locale)
    except InvalidModelOutput as e:
        # What fits together so far is what the next one goes on from.
        whole = raw if raw.get("files") and raw.get("answer") else before if purpose == "repair_plan" and not change else {}
        return whole, [plans.failure("plan_schema", "; ".join(e.errors[:10]))]
    return raw, (plan_check.check_plan(raw, pctx) + _split_problems(ctx, raw, before) + _dates_that_stop(ctx, raw, pctx)
                 + [plans.failure(_TIME_CHECK if asked_time else _DATES_CHECK, p) for p in dates])


#: How much the model thinks when a plan has failed twice and there is one try left.
LAST_TRY_EFFORT = "medium"


def last_of_several(turn: int, rounds: int) -> bool:
    """Whether repair number ``turn``, counted from 0, is the last one and not the first."""
    return 0 < turn == rounds - 1


#: The check that a plan holds next year too. The builder is asked to put it right, and a plan is not lost over it.
_DATES_CHECK = "plan_fixed_date"
#: The check that the answer is of the time the question names.
_TIME_CHECK = "plan_window"
#: The check that a bill is not overdue on its due date. What the person has asked for in so many words may stand.
_DUE_CHECK = "plan_due_day"
#: The check that a month without a budget is left empty.
_NOUGHT_CHECK = "plan_missing_budget"
#: The check that a list of customers or products has their names. The number is right without them.
_NAMES_CHECK = "plan_names"
#: The check that something holds the number to the cent. A number that nothing can be held against is still an answer.
_STRICT_CHECK = "plan_strict_control"
_HIDDEN_CHECK = "plan_hidden_columns"


def that_stop_it(failures: list[dict]) -> list[dict]:
    """The failures a plan is refused for."""
    return [f for f in failures if f["check"] not in (_DATES_CHECK, _DUE_CHECK, _NOUGHT_CHECK, _NAMES_CHECK, _STRICT_CHECK, _HIDDEN_CHECK)]


def _dates_that_stop(ctx: Ctx, plan: dict, pctx: plans.PlanContext) -> list[dict]:
    from havn.engine.dashboards.windows import workspace_today

    said = _asked_in_words(ctx)
    queries = pctx.sources.queries if pctx.sources else {}
    return [*(plans.failure(_DATES_CHECK, p) for p in problems(plan, queries, said, workspace_today(ctx.rt.config()))),
            *(plans.failure(_DUE_CHECK, p) for p in due_dates.problems(plan, queries)),
            *(plans.failure(_NOUGHT_CHECK, p) for p in missing_budget.problems(plan, queries)),
            *(plans.failure(_NAMES_CHECK, p) for p in _names_left_out(ctx, plan, pctx)),
            *(plans.failure(_STRICT_CHECK, p) for p in plans.nothing_strict(plan))]


def _hidden_called_missing(ctx: Ctx, plan: dict, pctx: plans.PlanContext) -> list[str]:
    from havn.engine.ai.gate import hidden_columns

    if not pctx.sources or not (said := [s for s in plans.sentences(plan) if text_check.may_say_lacking(s)]):
        return []
    with ctx.rt.read_cursor() as cur, pinned():
        hidden = {t: hidden_columns(cur, *t.split(".", 1), ctx.rt.project_dir) for t in pctx.sources.columns if t.startswith(("bronze.", "silver.", "gold."))} \
            if cur is not None else {}
    hidden = {t: sorted(c) for t, c in sorted(hidden.items()) if c}
    if not hidden:
        return []
    try:
        found = text_check.called_missing(lambda payload: call_model(ctx, text_check.HIDDEN_PURPOSE, text_check.MISSING, payload, text_check.SCHEMA, text_check.TIER), said, hidden)
    except WizardProblem:
        return []
    return [f'"{s}" says that something is not in the data, and it is there with its values hidden from you: {why} '
            "Say that it is hidden and what was used instead." for s, why in found[:1]]


def second_look(ctx: Ctx, plan: dict, columns: dict[str, set[str]]) -> Callable[[], list[dict]]:
    """Have what ``plan`` says is not in the data read again while it is built. Called, it waits for the failures."""
    pctx = plan_context(ctx, columns, playbook=False)
    pool = ThreadPoolExecutor(1, "havn-second-look")
    here = contextvars.copy_context()
    reading = pool.submit(here.run, _hidden_called_missing, ctx, plans.plain(plan, ctx.locale), pctx)
    pool.shutdown(wait=False)
    return lambda: [plans.failure(_HIDDEN_CHECK, p) for p in reading.result()]


def _names_left_out(ctx: Ctx, plan: dict, pctx: plans.PlanContext) -> list[str]:
    if not plans.names_left_out(plan, pctx):
        return []
    with ctx.rt.read_cursor() as cur:
        nobody = hidden.columns(cur, ctx.rt.project_dir) if cur is not None else {}
    return plans.names_left_out(plan, pctx, {(table, c) for table, found in nobody.items() for c in found})


def reserved_files(ctx: Ctx, *, mine: bool = False) -> dict[str, str]:
    """``{path: text}`` of what the ready questions write. ``mine`` has those of the one being answered last."""
    playbooks = playbooks_here(ctx)
    own = playbooks.get(ctx.data.get("playbook_id") or "") if mine else None
    return {str(f["path"]): str(f.get("content") or "") for pb in [*playbooks.values(), *([own] if own else [])]
            for f in pb.plan.get("files") or []}


def free_names(ctx: Ctx, plan: dict, pctx: plans.PlanContext) -> dict:
    """``plan`` under names nobody else has. A name says nothing about whether the calculation is right, so one
    that is taken is no reason to refuse it. What the ready questions write is kept free for them."""
    reserved = reserved_files(ctx, mine=pctx.playbook)
    # The list of accounts is the company's own as soon as somebody has placed one.
    if held := (plan.get("answer") or {}).get("statement"):
        reserved.pop(f"transform/{str(held['list']).replace('.', '/', 1)}.sql", None)
    for path in (ctx.data.get("taking") or {}).get("were") or ():
        reserved.pop(path, None)
    free = changes.with_free_names(plan, pctx, reserved)
    if free is not plan:
        _remember_first_names(ctx, plan, free)
    return free


def _remember_first_names(ctx: Ctx, plan: dict, free: dict) -> None:
    """What each file and metric was called before another had the name, for when that one goes (:mod:`.own_names`)."""
    files, metrics = changes.moved_to(plan, free)
    known = ctx.data.setdefault("named", {"files": {}, "metrics": {}})
    for kind, found in (("files", files), ("metrics", metrics)):
        known[kind].update({new: known[kind].get(old, old) for new, old in found.items()})
    for new, old in files.items():
        why.note(why.DECIDED, f"{old} is written to {new}", "what has that name stands until this one is kept")


def _until_it_holds(ctx: Ctx, handle: jobs.JobHandle, purpose: str, payload: dict, pctx: plans.PlanContext) -> dict:
    """A plan that passes the static checks, as the model wrote it. PlanFailed after the last repair."""
    handle.task("plan", "running", ctx.t("writing.thinking"))
    raw, found = ask_for_plan(ctx, purpose, payload, pctx)
    _note_refused(ctx, "plan", found)
    handle.task("plan", "done", writing.written(ctx, raw))
    handle.task("plan_check", "running")
    rounds, earlier = load_wizard_config(ctx.rt.config()).max_repair_rounds, []
    base = {k: v for k, v in payload.items() if k != "change"}
    if payload.get("change"):
        base["feedback"] = [*payload["feedback"], payload["change"]]
    stands = None
    for turn in range(rounds if found else 0):
        if stands is not None:
            break
        if not that_stop_it(found):
            # The number is right today. One try at next year's, and it is not lost if that fails.
            stands = raw
        handle.task("repair", "running", ctx.t("repair.plan"), label=ctx.t("task.repair"))
        # A change nothing could be read of has still to be made.
        repair = dict(dict(base, previous_plan=raw) if raw or "change" not in payload else payload,
                      earlier_failures=failures_for_model(earlier), failures=failures_for_model(found))
        earlier += found
        raw, found = ask_for_plan(ctx, "repair_plan", repair, pctx, harder=last_of_several(turn, rounds))
        _note_refused(ctx, "repair", found)
        handle.task("repair", "failed" if that_stop_it(found) else "done")
        if not found:
            break
    if stands is not None and that_stop_it(found):
        raw, found = stands, []
    if found := that_stop_it(found):
        handle.task("plan_check", "failed")
        raise PlanFailed(fail_message(ctx, "problem.plan_invalid", found), found)
    handle.task("plan_check", "done")
    return raw


def _note_refused(ctx: Ctx, at: str, failures: list[dict]) -> None:
    """Keeps why a plan was sent back. The page says that it was; only this says for what."""
    if failures:
        note_failures(f"the plan was sent back at {at}", failures)
        ctx.data["refused"] = [*(ctx.data.get("refused") or []), {"at": at, "when": now_utc(),
                                                                 "why": failures_for_model(failures)}][-12:]


def note_failures(what: str, failures: list[dict]) -> None:
    """In the log of what was done (:mod:`havn.engine.why`): which checks, and not the figures they found."""
    checks = ", ".join(sorted({str(f["check"]) for f in failures}))
    why.note(why.FAILED, what, checks, more={"failures": failures_for_model(failures)})


def failures_for_model(failures: list[dict]) -> list[dict]:
    """Failures as a model gets them: check ids and scrubbed summaries only."""
    return [{"check": str(f["check"]), "summary": str(f["summary"])} for f in failures]


def plan_from_model(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> dict:
    """A whole plan for the question, checked and in the session's language."""
    pctx = plan_context(ctx, columns, playbook=False)
    return plans.localise(_until_it_holds(ctx, handle, "build_plan", build_payload(ctx, columns, pctx), pctx), ctx.locale)


def changed_plan(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> tuple[dict, bool]:
    """The current plan with the user's change in it, and whether its numbers are the same as before."""
    now = ctx.data["plan"]
    before = plans.plain(now, ctx.locale)
    pctx = plan_context(ctx, columns, playbook=False)
    payload = {**build_payload(ctx, columns, pctx), "previous_plan": before, "change": ctx.data.get("change") or ""}
    raw = _until_it_holds(ctx, handle, "build_plan", payload, pctx)
    after = plans.localise(raw, ctx.locale)
    if changes.only_looks(before, raw):
        return changes.take_looks(now, after), True
    return after, False
