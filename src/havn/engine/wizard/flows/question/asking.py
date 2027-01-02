"""From the goal to a plan that can be built, with the questions back to the person on the way."""

from __future__ import annotations

import json
import logging
import re
from decimal import Decimal
from difflib import SequenceMatcher
from urllib.parse import quote

from havn.engine.ai.gate import StandIns, stand_ins_in
from havn.engine.ai.spec import spec_of
from havn.engine.governed_query import GovernedQueryError
from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.people import has_permission
from havn.engine.semantic import load_metrics
from havn.engine.wizard import house, jobs, library, notes, prompts, registry, rules, sessions
from havn.engine.wizard.config import load_wizard_config, model_name
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Answer, Ctx, Go, WizardProblem
from havn.engine.wizard.flows.question import accounts, own_names, turns
from havn.engine.wizard.flows.question.files import (
    back_to_what_stands,
    has_one_to_go_back_to,
    saved_answer_changed,
    unconfirmed_files,
    undo_build,
    undo_files,
    undo_later,
)
from havn.engine.wizard.flows.question.planning import (
    changed_plan,
    free_names,
    tables_by_name,
    plan_context,
    plan_from_model,
)
from havn.engine.wizard.flows.question.shared import (
    MAX_CLARIFY_ROUNDS,
    MAX_PLAYBOOK_OPTIONS,
    VERSION,
    CannotAnswer,
    PlanFailed,
    built_relations,
    call_model,
    columns_by_relation,
    eligible_playbooks,
    files_lock,
    how_to_plan_again,
    models_here,
    playbooks_here,
    remember_names,
    sources_behind,
)
from havn.engine.wizard.flows.question.stays import let_go
from havn.engine.wizard.llm import InvalidModelOutput
from havn.engine.wizard.numbers import compare, hidden, statement
from havn.engine.wizard.numbers.coverage import named
from havn.engine.wizard.numbers.figures import day_of, say
from havn.engine.wizard.plans import already_built, changes, plan_check, splitting
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans.parts import combined
from havn.engine.wizard.plans.reconcile import NO_ROWS
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources import tables
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")


def version_now(ctx: Ctx) -> dict:
    return {k: ctx.data.get(k) for k in VERSION}


def _new_version(ctx: Ctx, plan: dict, source: str) -> None:
    """Make ``plan`` the one being worked on. An answer that was built stands behind it until this one is confirmed."""
    if ctx.data.get("built"):
        older = ctx.data.get("before")
        ctx.data["before"] = version_now(ctx)
        with files_lock:
            let_go(ctx, older, undo_files)
        ctx.data["build"] = None
    feedback = list(ctx.data.get("feedback") or [])
    if ctx.data.get("mode") == "change" and ctx.data.get("change"):
        feedback.append(ctx.data["change"])
    ctx.data.update(plan=plan, plan_source=source, checks=None, built=False, saved=False, feedback=feedback, change=None)


def _keep_action(ctx: Ctx) -> dict | None:
    """The button that drops the change and keeps the answer, or the plan nobody has built yet, as it was."""
    if not has_one_to_go_back_to(ctx):
        planned = ctx.data.get("plan") and ctx.data.get("mode") == "change" and ctx.data.get("change")
        return {**action("keep", ctx.t("change.keep_plan"), "quiet"), "skip_values": True} if planned else None
    standing = ctx.data if ctx.data.get("built") else ctx.data["before"]
    if standing.get("saved"):
        return action("keep", ctx.t("change.keep"), "quiet", href=f"/simple/a/{ctx.data['replaces']}")
    return {**action("keep", ctx.t("change.keep"), "quiet"), "skip_values": True}


def _keep(ctx: Ctx) -> Go:
    if not has_one_to_go_back_to(ctx):
        ctx.data["change"] = None
        return Go("plan_review")
    if not ctx.data.get("built"):
        undo_later(ctx, ctx.data.get("build"))
        back_to_what_stands(ctx)
    ctx.data["change"] = None
    return Go("result")


def change_in_words(ctx: Ctx, text: str) -> Go:
    ctx.data.update(change=text, mode="change", changed_so=None, told=None, objection=None)
    return Go("planning")


def goal_step(ctx: Ctx) -> dict:
    columns = columns_by_relation(ctx)
    if not columns and not built_relations(ctx):
        return make_step(
            "goal", "message", ctx.t("goal.title"),
            props={"tone": "info", "text": ctx.t("goal.no_source")},
            actions=[action("connect", ctx.t("goal.connect"), "primary"),
                     action("home", ctx.t("action.home"), "quiet", href="/simple")],
        )
    options = []
    for pb in eligible_playbooks(ctx, columns)[:MAX_PLAYBOOK_OPTIONS]:
        examples = pb.examples.get(ctx.locale) or pb.examples.get("en") or []
        options.append({"id": pb.id, "label": pick(pb.plan.get("title"), ctx.locale),
                        "description": pick(pb.plan.get("summary"), ctx.locale) or (examples[0] if examples else None)})
    return make_step(
        "goal", "choice", ctx.t("goal.title"),
        body=ctx.t("goal.sent" if model_name(ctx.rt.config()) else "goal.sent_other"),
        props={"options": options, "multiple": False, "selected": [],
               "text": ctx.data.get("typed")},
        actions=[action("continue", ctx.t("action.continue"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("goal.placeholder")},
    )


def goal_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "connect":
        return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale))
    left = {k: ctx.data.get(k) for k in ("build", "before")}
    ctx.data.clear()
    ctx.data.update({**left, "clarifications": [], "feedback": [], "clarify_rounds": 0})
    selected = answer.values.get("selected") or []
    if selected:
        pb = playbooks_here(ctx).get(selected[0])
        ctx.data.update({"mode": "ready", "playbook_id": selected[0],
                         "goal": pick(pb.plan.get("title"), ctx.locale) if pb else selected[0]})
    else:
        ctx.data.update({"mode": "route", "goal": answer.text or "", "typed": answer.text})
    return Go("planning")


def begin_from_saved(ctx: Ctx, slug: str) -> str:
    """Start from the saved answer ``slug`` as if just built, or ask on from another conversation's result."""
    if sessions.valid_id(slug):
        turns.from_result(ctx, slug)
        return "planning"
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


def follow_up_step(ctx: Ctx) -> dict:
    return make_step(
        "follow_up", "choice", ctx.t("follow_up.title"), body=ctx.data.get("of"),
        props={"options": [], "multiple": False, "selected": [], "text": ctx.data.get("change")},
        actions=[action("continue", ctx.t("action.continue"), "primary"),
                 action("home", ctx.t("follow_up.back"), "quiet", href=f"/simple/a/{ctx.data['replaces']}")],
        free_text={"enabled": True, "placeholder": ctx.t("follow_up.placeholder")},
    )


def follow_up_handle(ctx: Ctx, answer: Answer) -> Go:
    text = str(answer.text or "")
    if answer.values.get("look") and text:
        turns.from_saved(ctx, ctx.data["replaces"], text)
        return Go("planning")
    if ctx.data.get("plan"):
        return change_in_words(ctx, text)
    # Its files are gone or were made some other way: plan it again from its words, with the change.
    ctx.data.update(mode="build", feedback=[text], change=text)
    return Go("planning")


def planning_step(ctx: Ctx) -> dict:
    return make_step("planning", "progress", ctx.t("planning.title"), props={"tasks": []})


def planning_tasks(ctx: Ctx) -> list[tuple[str, str]]:
    mode = ctx.data.get("mode")
    if mode == "ready":
        return [("plan_check", "task.plan_check")]
    tasks = [("plan", "task.plan"), ("plan_check", "task.plan_check")]
    return [("route", "task.route")] + tasks if mode == "route" else tasks


def _read_first(ctx: Ctx, plan: dict, known: set[tuple[str, str]]) -> str:
    """Whether the plan is shown before it is calculated. ``known``: hidden columns the answer has already."""
    if house.load(ctx.rt.project_dir)["plan_first"] or _hidden_columns(ctx, plan) - known:
        return "plan_review"
    return "building"


def planning_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    own_names.put_back(ctx)  # when a restart cut off a change that was being put in its place
    columns = columns_by_relation(ctx)
    known = _hidden_columns(ctx, ctx.data["plan"]) if ctx.data.get("built") else set()
    remember_names(ctx, columns, None)
    if ctx.data.get("mode") == "route":
        handle.task("route", "running")
        nxt = _route(ctx, columns)
        handle.task("route", "done")
        if nxt in ("clarify", "looking") or "/" in nxt:
            return nxt
    if ctx.data.get("mode") == "ready":
        handle.task("plan", "done")
        handle.task("plan_check", "running")
        plan, source = ready_plan(ctx, handle, columns)
        handle.task("plan_check", "done")
        if source == "model" and ask_about_overlap(ctx, plan, columns):
            return "clarify"
        _new_version(ctx, plan, source)
    else:
        try:
            plan, same_numbers = changed_plan(ctx, handle, columns) if ctx.data.get("mode") == "change" else (
                plan_from_model(ctx, handle, columns), False)
        except CannotAnswer as e:
            ask_instead(ctx, e.reason, e.alternatives, by_model=True)
            return "clarify"
        except PlanFailed as e:
            return ask_after_failure(ctx, columns, e)
        if same_numbers and plan == ctx.data["plan"]:
            ctx.data.update(change=None, notice=ctx.t("change.nothing"))
            return "result" if ctx.data.get("built") else "plan_review"
        if same_numbers and ctx.data.get("built"):
            return _show_differently(ctx, plan)
        if not same_numbers and ask_about_overlap(ctx, plan, columns):
            return "clarify"
        _new_version(ctx, plan, ctx.data.get("plan_source") if same_numbers else "model")
    remember_names(ctx, columns, ctx.data["plan"])
    first = _read_first(ctx, ctx.data["plan"], known)
    # Accounts nobody has placed are asked about before there is a total to believe in.
    if waiting := accounts.not_placed(ctx, ctx.data["plan"]):
        ctx.data.update(accounts=waiting, then=first)
        return "accounts"
    return first


def accounts_step(ctx: Ctx) -> dict:
    return accounts.step(ctx, "accounts", ctx.data["plan"], [a for a in (_keep_action(ctx),) if a])


def accounts_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "keep":
        return _keep(ctx)
    if (lines := accounts.chosen(ctx, answer)) is None:
        return Go("accounts", error=ctx.t("accounts.missing"))
    ctx.data["plan"] = statement.place(ctx.data["plan"], lines)
    return Go(str(ctx.data["then"]))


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
    remember_names(ctx, columns_by_relation(ctx), plan)
    return "result"


def _route(ctx: Ctx, columns: dict[str, set[str]]) -> str:
    """The routing call; sets ``mode`` to ``ready`` or ``build``, or returns the state to go to."""
    offered = eligible_playbooks(ctx, columns)
    unconfirmed = unconfirmed_files(ctx)
    payload = {
        "text": turns.asked_now(ctx),
        "clarifications": list(ctx.data.get("clarifications") or []),
        "playbooks": library.describe_for_router(offered, ctx.locale),
        "tables": tables_by_name(ctx, columns),
        "existing_metrics": [{"name": m.name, "description": m.description}
                             for m in load_metrics(ctx.rt.project_dir)[0].values()
                             if f"metrics/{m.source_path}" not in unconfirmed],
        "own_rules": rules.for_model(ctx.rt.project_dir),
    }
    if earlier := turns.told(ctx, StandIns()):
        payload["earlier"] = earlier
    try:
        out = call_model(ctx, "route_question", prompts.ROUTE_QUESTION, payload, prompts.ROUTE_QUESTION_SCHEMA,
                         "router")
    except InvalidModelOutput:
        out = {"decision": "build"}
    ids = {pb.id for pb in offered}
    decision = out.get("decision")
    in_words = load_wizard_config(ctx.rt.config()).share_results
    if out.get("form") == "words" and in_words and out.get("about") is None and decision != "dashboard":
        # What has to be calculated, or could be meant in two ways, tempts a model to forget how it was asked.
        decision = out["decision"] = "findings"
    if earlier:
        decision = _in_the_light_of_it(ctx, out, in_words)
    if decision == "dashboard":
        # The other flow starts from what is typed, with what the user has chosen along the way.
        typed = ". ".join([str(ctx.data.get("goal") or ""), *(str(c["answer"]) for c in payload["clarifications"])])
        undo_build(ctx)
        ctx.data.clear()
        ctx.data["typed"] = typed
        return "new_dashboard/proposing"
    if decision == "findings" and in_words:
        return "looking"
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


def _in_the_light_of_it(ctx: Ctx, out: dict, in_words: bool) -> str | None:
    """What to do with a question asked on. One that is to be a chart leaves the answer it was asked under."""
    decision, whole = out.get("decision"), str(out.get("question") or "")[:300]
    # A label for a hidden name says nothing outside the answer it stands in: what was asked is answered in words.
    if (labels := stand_ins_in(" ".join([whole, *map(str, out.get("options") or [])]))) and in_words:
        return "findings"
    if decision not in ("findings", "clarify"):
        goal = whole if whole and not labels else turns.asked_now(ctx)
        turns.leave(ctx)
        ctx.data.update(goal=goal, feedback=[], about=None)
    return decision


def ask_instead(ctx: Ctx, reason: str, alternatives: list[str], *, show_anyway: dict | None = None,
                 title: str = "instead.title", retry: bool = False, by_model: bool = False) -> None:
    """Sets the question "what do you want to see instead?".

    ``by_model`` says that ``reason`` is the model's own. Any other may hold the
    figures of a check, which the user sees and a model never does.

    ``show_anyway`` is a plan that is built as it is when the user says its
    zero is right. ``retry`` offers the same once more, for a failure that
    another attempt may avoid.
    """
    registry.append_request(ctx.rt.project_dir, "question", ctx.data.get("change") or ctx.data.get("goal"))
    options = list(dict.fromkeys(alternatives))
    if show_anyway:
        options.append(ctx.t("instead.show_anyway"))
    if retry:
        options.append(ctx.t("instead.retry"))
    unchanged = ctx.t("change.unchanged") if has_one_to_go_back_to(ctx) else ""
    ctx.data["pending_question"] = {"question": " ".join(x for x in (reason, unchanged, ctx.t("instead.question")) if x),
                                    "told": " ".join([reason, ctx.t("instead.question")] if by_model else [ctx.t("instead.question")]),
                                    "options": options, "about": "instead", "title": title, "then": how_to_plan_again(ctx),
                                    "zero_plan": show_anyway, "reason": reason}


def ask_after_failure(ctx: Ctx, columns: dict[str, set[str]], e: PlanFailed) -> str:
    """No plan held. Say so, and offer what lies closest to the question."""
    by_model = ctx.data.get("plan_source") == "model" or ctx.data.get("mode") != "ready"
    # Trying a ready question again has a plan written for it: its own would fail the same way.
    reason, title = e.message, "instead.title" if e.final else "instead.failed"
    if e.failures and all(str(f["summary"]).startswith(NO_ROWS) for f in e.failures):
        reason, title = ctx.t("instead.none_why"), "instead.none"
    ask_instead(ctx, reason, close_by(ctx, columns, e.failures) if by_model else [], title=title, retry=not e.final)
    return "clarify"


def close_by(ctx: Ctx, columns: dict[str, set[str]], failures: list[dict]) -> list[str]:
    """Questions near the one that failed, from the model. None when it cannot say: the user can still write one."""
    payload = {
        "goal": ctx.data.get("goal") or "",
        "clarifications": list(ctx.data.get("clarifications") or []),
        "feedback": list(ctx.data.get("feedback") or []),
        "change": ctx.data.get("change"),
        "locale": ctx.locale,
        "title": pick((ctx.data.get("plan") or {}).get("title"), ctx.locale),
        "tables": tables_by_name(ctx, columns),
        "failures": [{"check": str(f["check"]), "summary": str(f["summary"])} for f in failures],
    }
    try:
        out = call_model(ctx, "repair_plan", prompts.CLOSE_BY, payload, prompts.CLOSE_BY_SCHEMA, "builder")
    except WizardProblem:
        return []
    said = [payload["goal"], payload["change"], *payload["feedback"], *payload["clarifications"]]
    return [a.strip() for a in out["alternatives"] if a.strip() and not any(_same_question(a, str(s)) for s in said if s)]


def _same_question(one: str, other: str) -> bool:
    """Whether two questions are the same but for a word or the punctuation. What failed is not offered again."""
    a, b = (re.findall(r"\w+", x.casefold()) for x in (one, other))
    return SequenceMatcher(None, a, b, autojunk=False).ratio() > 0.8


def ask_about_overlap(ctx: Ctx, plan: dict, columns: dict[str, set[str]]) -> bool:
    """Whether the user must first say if two sources hold the same amounts; sets the question.

    Only the user knows whether the webshop's orders are invoiced in the books
    too. The model cannot see it, and guessing wrong gives a number that
    passes every check, so this is decided from the plan's SQL and not left
    to the model. Asked once per question.
    """
    if ctx.data.get("overlap_settled"):
        return False
    known = sources_behind(ctx, columns)
    names = [known.name(s, ctx.locale) for s in combined(plan, known)]
    if not names:
        return False
    a, b = ", ".join(names[:-1]), names[-1]
    options = [ctx.t("overlap.apart"), ctx.t("overlap.unknown")]
    if len(names) == 2:
        options = [ctx.t("overlap.inside", a=a, b=b), ctx.t("overlap.inside", a=b, b=a), *options]
    ctx.data["pending_question"] = {"question": ctx.t("overlap.question", a=a, b=b), "options": options,
                                    "about": "overlap", "then": how_to_plan_again(ctx)}
    return True


def _has_model(ctx: Ctx) -> bool:
    """Whether there is a language model to write a plan. A provider given to the runtime is one."""
    from havn.engine.wizard.meetings.meeting_text import available

    return ctx.rt.provider is not None or available(ctx.rt.config())


def table_there_before(ctx: Ctx, plan: dict) -> dict | None:
    """The table that was there before and holds the number that was just built, and where to say that it is.

    Not for a ready question, whose tables havn knows, nor where the user has said what it is to be.
    """
    if ctx.data.get("twice_settled") or ctx.data.get("plan_source") != "model":
        return None
    models = {m.full_name.lower(): {d.lower() for d in m.depends_on} for m in models_here(ctx)}
    own, replaced = set(plans.plan_models(plan)), saved_answer_changed(ctx)
    left_out = own | {plans.model_name(p) for p in unconfirmed_files(ctx)} | (answers.relations_behind(replaced) if replaced else set())
    reads, queue = set(), list(own)
    while queue:
        for name in models.get(queue.pop(), set()) - reads:
            reads.add(name)
            queue.append(name)
    others = sorted(m for m in models if m.startswith(("silver.", "gold.")) and m not in left_out | reads)
    try:
        with ctx.rt.read_cursor() as cur:
            found = already_built.find(cur, plan, others)
    except Exception:  # noqa: BLE001 - the answer is right, whatever stands beside it
        logger.warning("Could not look for the number of session %s in other tables", ctx.session.id, exc_info=True)
        return None
    if found is None:
        return _another_number(ctx, plan, [o for o in others if o in models])
    table = found["table"]
    where = _where_it_is(ctx, table)
    said = ctx.t("twice.parts" if found.get("parts") else "twice.same" if found["exact"] else "twice.nearly", where=where)
    return {"table": table, "said": said, "told": f"The table {table} was there before and holds the number asked for. Shall the answer read it from there?"}


def _where_it_is(ctx: Ctx, table: str) -> str:
    """The table, by the saved answer it belongs to where there is one."""
    title = next((pick(a.get("title"), ctx.locale) for a in answers.list_answers(ctx.rt.project_dir) if table in (a.get("models") or [])), None)
    return ctx.t("twice.answer", title=title) if title else ctx.t("twice.table", table=table)


def _another_number(ctx: Ctx, plan: dict, others: list[str]) -> dict | None:
    """The table that is about the same thing and says something else, with its number beside. It is for the user to say which of them is right."""
    from havn.engine.dashboards.windows import workspace_today

    try:
        with ctx.rt.read_cursor() as cur:
            found = already_built.another_number(cur, plan, others)
            if found is None:
                return None
            table, rows = found["table"], []
            if found["key"]:
                try:
                    rows = answers.read_rows(cur, already_built.newest_rows(found), ctx.user)["rows"]
                except (GovernedQueryError, MaskedColumnAccessError):
                    logger.info("The number in %s is hidden, and is not said", table)
    except Exception:  # noqa: BLE001 - the answer is right, whatever stands beside it
        logger.warning("Could not look for tables about the same as session %s", ctx.session.id, exc_info=True)
        return None
    where, said = _where_it_is(ctx, table), None
    where = where[:1].upper() + where[1:]
    days = [d for r in rows if (d := day_of(r[0]))]
    grain = spec_of(plan["answer"]).grain
    if grain and days and len(days) == len(rows):
        day, value = rows[compare.newest_whole(days, grain, None, workspace_today(ctx.rt.config()))]
        if isinstance(value, (int, float, Decimal)):
            said = ctx.t("twice.another_of", where=where, column=found["column"], value=say(value, None, ctx.locale), period=named(day_of(day), grain, ctx.locale))
    return {"table": table, "said": said or ctx.t("twice.another", where=where), "another": True,
            "told": f"The table {table} was there before, is about the same and has another number. Shall the answer read it from there?"}


def ask_about_twice(ctx: Ctx, plan: dict, there: dict) -> None:
    """Sets the question whether to read the table that is there. The plan waits in it, and is built as it is when the
    user wants a number of its own."""
    ctx.data["pending_question"] = {
        "question": f"{there['said']} {ctx.t('twice.ask')}", "told": there["told"],
        "options": [ctx.t("twice.read"), ctx.t("twice.own")], "about": "twice", "table": there["table"], "then": how_to_plan_again(ctx),
        "own_plan": plan, "plan_source": ctx.data.get("plan_source")}


def ready_plan(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> tuple[dict, str]:
    """``(plan, where it is from)`` for the ready question chosen: its own plan, or one written for the
    same question when its own does not pass the static checks here, which would fail the same way every time, or when
    one of the company's own rules is about what it counts."""
    pb = playbooks_here(ctx).get(ctx.data.get("playbook_id") or "")
    if pb is None or not library.is_eligible(pb, columns):
        raise WizardProblem(ctx.t("problem.unexpected"))
    pctx = plan_context(ctx, columns, playbook=True)
    plan = free_names(ctx, statement.as_here(ctx.rt.project_dir, library.plan_of(pb)), pctx)
    said = [pick(pb.plan.get(k), lang) for k in ("title", "summary") for lang in ("nb", "en")]
    ruled = _has_model(ctx) and (rules.about(ctx.rt.project_dir, *said) or notes.about(ctx.rt.project_dir, *said))
    found = plan_check.check_plan(plan, pctx)
    if not found and not ruled:
        return plan, "playbook"
    if found:
        logger.error("Playbook %s fails its static checks: %s", pb.id, found)
    ctx.data.update(mode="build", playbook_id=None, plan=None, goal=". ".join(
        x.rstrip(".") for x in (pick(pb.plan.get(k), ctx.locale) for k in ("title", "summary")) if x))
    handle.task("plan", "running", label=ctx.t("task.plan"))
    return plan_from_model(ctx, handle, columns), "model"


def clarify_step(ctx: Ctx) -> dict:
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


def clarify_handle(ctx: Ctx, answer: Answer) -> Go:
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
    if q.get("about") == "instead" and ctx.data.get("change"):
        # What is worked out from here on, and what the page says it is working on.
        ctx.data["change"] = reply
    ctx.data["pending_question"] = {**q, "answered": True}
    if q.get("about") == "overlap":
        ctx.data["overlap_settled"] = True
    if q.get("zero_plan") and reply == ctx.t("instead.show_anyway"):
        _new_version(ctx, {**q["zero_plan"], "accepts_zero": True}, q.get("plan_source") or "model")
        return Go("building")
    ctx.data["mode"] = q.get("then") or "route"
    return Go("planning")


def _result_columns(plan: dict) -> list[str]:
    spec = spec_of(plan.get("answer"))
    cols = [str(spec.grain)] if spec.grain else []
    return cols + list(spec.dimensions) + list(spec.metrics)


def _hidden_columns(ctx: Ctx, plan: dict) -> set[tuple[str, str]]:
    """The columns nobody sees on these pages that a plan reads."""
    files = plan.get("files") or []
    texts = [plans.sql_body(str(f.get("content") or "")) for f in files if str(f.get("path")).endswith(".sql")]
    others = [str(f.get("content") or "") for f in files if not str(f.get("path")).endswith(".sql")]
    texts = hidden.without_unread(texts, f"{json.dumps(plan['answer'], default=str)} {' '.join(others)}")
    with ctx.rt.read_cursor() as cur:
        return hidden.of_answer(cur, ctx.rt.project_dir, plan["answer"], {}, texts) if cur is not None else set()


def hidden_in(ctx: Ctx, plan: dict) -> str | None:
    """What a plan says first when it reads hidden columns, named as a person knows them."""
    found = _hidden_columns(ctx, plan)
    return ctx.t("plan_review.hidden", columns=", ".join(hidden.labels(ctx.rt.project_dir, found))) if found else None


def where_hidden(ctx: Ctx, plan: dict) -> str | None:
    """The page where who sees the hidden columns of a plan is chosen, for the one who may choose it."""
    from havn.engine.wizard.flows.new_source import connections

    if not has_permission(ctx.user.get("role", ""), "manage_users") or not (found := _hidden_columns(ctx, plan)):
        return None
    tables = {relation.split(".")[-1].lower() for relation, _ in found}
    of = [name for name, entry in connections(ctx.rt.project_dir).items()
          if tables <= {str(x).lower() for x in entry.get("tables") or []}]
    return f"/simple/sources?columns={quote(of[0], safe='')}" if of else "/simple/sources"


def what_was_chosen(ctx: Ctx) -> list[str]:
    """What the user has answered and asked for along the way."""
    return [str(c.get("answer")) for c in ctx.data.get("clarifications") or [] if c.get("answer")] + list(ctx.data.get("feedback") or [])


def origin_of(ctx: Ctx) -> str:
    return "ready" if ctx.data.get("plan_source") == "playbook" else "built"


def read_from_tables(ctx: Ctx, plan: dict) -> list[str]:
    return tables.in_words(ctx.rt.project_dir, plans.source_tables_read(plan), ctx.locale)


def plan_review_step(ctx: Ctx) -> dict:
    plan = ctx.data["plan"]
    return make_step(
        "plan_review", "plan_review", ctx.t("plan_review.title"),
        body=pick(plan.get("title"), ctx.locale),
        props={
            "summary": plans.summary_of(plan, ctx.locale) or "",
            "caveat": plans.caveat(plan["answer"], ctx.locale, as_planned=True),
            "hidden": hidden_in(ctx, plan),
            "hidden_href": where_hidden(ctx, plan),
            "sources": plans.source_tables_read(plan),
            "read_from": read_from_tables(ctx, plan),
            "steps": plans.real_steps(pick(plan.get("steps"), ctx.locale)),
            "assumptions": [*(pick(plan.get("assumptions"), ctx.locale) or []), *splitting.said(plan["answer"], ctx.locale)],
            "choices": what_was_chosen(ctx),
            "result_columns": _result_columns(plan),
            "labels": plans.column_labels(plan["answer"], ctx.locale),
            "origin": origin_of(ctx),
        },
        actions=[a for a in (action("build", ctx.t("plan_review.build"), "primary"),
                             action("change", ctx.t("plan_review.change"), "secondary"), _keep_action(ctx)) if a],
        free_text={"enabled": True, "placeholder": ctx.t("plan_review.placeholder")},
        error=ctx.data.pop("notice", None),
    )


def plan_review_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "keep":
        return _keep(ctx)
    if answer.action == "build":
        return Go("building")
    if not answer.text:
        return Go("plan_review", error=ctx.t("plan_review.needs_text"))
    return change_in_words(ctx, answer.text)
