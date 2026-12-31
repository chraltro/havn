"""An answer in words, a sentence for each thing it says.

looking → findings. Each sentence has the rows it was written from under it, read as the person who asked, and a
question that makes a chart of it. Nothing is built. What is asked on the page is answered under what stands there
(:mod:`.turns`), and an answer that is saved stands among the answers of the one who asked.
"""

from __future__ import annotations

import logging
import re

from havn.engine.ai.gate import stand_ins_in
from havn.engine.currency import project_currency
from havn.engine.dashboards.windows import workspace_today
from havn.engine.wizard import jobs, notes, rules
from havn.engine.wizard.flows import Answer, Ctx, Go, WizardProblem
from havn.engine.wizard.flows.question.planning import build_payload, plan_context
from havn.engine.wizard.flows.question.result import table_payload
from havn.engine.wizard.flows.question.shared import call_model, columns_by_relation, remember_names
from havn.engine.wizard.flows.question.turns import asked_now, leave, rows_behind, seeds, told, turns, words_in
from havn.engine.wizard.llm import InvalidModelOutput
from havn.engine.wizard.numbers import money
from havn.engine.wizard.plans import lookup
from havn.engine.wizard.steps import action, make_step
from havn.engine.wizard.texts import findings, replies, text_check

logger = logging.getLogger("havn.wizard")

#: How long a question can be and still be the heading over its answer.
_HEADING = 90


def looking_step(ctx: Ctx) -> dict:
    return make_step("looking", "progress", ctx.t("looking.title"), props={"tasks": []})


def looking_tasks(ctx: Ctx) -> list[tuple[str, str]]:
    return [("look", "task.look"), ("look_check", "task.look_check")]


def looking_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Answer what is asked now, under what has been answered already."""
    before = list(turns(ctx))
    turn = {"asked": asked_now(ctx), "asked_for": 0, "findings": []}
    try:
        if by_name := _look(ctx, handle, turn):
            # Only a calculation can choose by a name that the model may not see: it goes on as a chart or a table.
            goal = by_name if before and not stand_ins_in(by_name) else turn["asked"]
            leave(ctx)
            ctx.data.update(goal=goal, mode="build", feedback=[], about=None)
            return "planning"
    except (WizardProblem, InvalidModelOutput) as e:
        # What stands is not taken away because this one could not be answered.
        if not before:
            raise
        turn["said"] = e.message if isinstance(e, WizardProblem) else ctx.t("findings.none")
    ctx.data["turns"] = [*before, turn]
    for key in ("asks", "lookups"):
        ctx.data.pop(key, None)
    return "findings"


def _look(ctx: Ctx, handle: jobs.JobHandle, turn: dict) -> str | None:
    """Fill in ``turn``, or return the question when it is about somebody whose name is hidden from the model."""
    handle.task("look", "running")
    columns = columns_by_relation(ctx)
    remember_names(ctx, columns, None)
    built = build_payload(ctx, columns, plan_context(ctx, columns, playbook=None))
    payload = findings.payload(built, workspace_today(ctx.rt.config()), rules.for_model(ctx.rt.project_dir),
                               money.symbol(project_currency(ctx.rt.project_dir)))
    seen = lookup.Seen()
    payload.update(goal=turn["asked"], earlier=told(ctx, seen.names))
    # Another try at the same looks for itself. A question about what stands begins with the rows that is from.
    ctx.data["lookups"] = seeds(ctx)
    asked_for: int | None = None
    by_name: str | None = None

    def write(before: list[text_check.Sentence] | None) -> list[dict]:
        nonlocal asked_for, by_name
        again = {} if before is None else {
            "your_last_findings": [{"text": s.text, "problems": s.wrong} for s in before]}
        got = lookup.ask(ctx, call_model, findings.PURPOSE, findings.SYSTEM, {**payload, **again}, findings.SCHEMA,
                         seen)
        notes.take(ctx.rt.project_dir, ctx.user, ctx.data, got, afresh=before is None)
        asked_for = int(got.get("asked_for") or 0) if asked_for is None else asked_for
        by_name = got.get("by_name") or by_name
        return findings.tidy(got, ctx.locale)

    right = _that_hold(ctx, handle, write, seen, lambda: by_name)
    if by_name and not right:
        return by_name
    handle.task("look_check", "done")
    if not right:
        raise WizardProblem(ctx.t("findings.none"))
    names, results = seen.names, seen.results()
    turn["noted"] = ctx.data.pop("noted", None)
    turn.update(findings=[findings.finished(f, results, names).kept() for f in right], asked_for=asked_for or 0)


def _that_hold(ctx: Ctx, handle: jobs.JobHandle, write, seen: lookup.Seen, by_name) -> list[dict]:
    """The findings that hold, after one more try for those that did not. None when it is asked ``by_name``."""
    first = write(None)
    if by_name():
        return []
    right, wrong = _sorted_out(ctx, handle, first, seen)
    if wrong or not first:
        try:
            again = write([*wrong, *(text_check.Sentence(f["text"], [f["lookup"]]) for f in right)])
        except InvalidModelOutput:
            again = []
        had = {f["text"] for f in right}
        held = _sorted_out(ctx, handle, [f for f in again if f["text"] not in had], seen)[0]
        # All of them written anew say what the first ones said, in other words.
        whole = len(again) >= len(first) and all(f in held or f["text"] in had for f in again)
        right = again if whole else _in_order(first, right, again, held)
    return _one_of_each(right)[:findings.MOST]


def _sorted_out(
    ctx: Ctx, handle: jobs.JobHandle, given: list[dict], seen: lookup.Seen,
) -> tuple[list[dict], list[text_check.Sentence]]:
    """Those that hold, and those that do not with what is wrong."""
    handle.check()
    handle.task("look", "done")
    handle.task("look_check", "running")
    read = _checked(ctx, given, seen)
    return [f for f, s in zip(given, read) if not s.wrong], [s for s in read if s.wrong]


def _in_order(first: list[dict], right: list[dict], again: list[dict], held: list[dict]) -> list[dict]:
    """The most important one first, as the model put them: one written anew stands where the one it replaces stood."""
    was = [f["text"] for f in first]
    gone = [i for i, text in enumerate(was) if text not in {f["text"] for f in right}]
    anew = [f["text"] for f in again if f["text"] not in was]
    # A second try writes all of them again, or only those that did not hold.
    at = dict(zip(anew, [*gone, *range(len(was), len(was) + len(anew))]))
    if len(again) >= len(was):
        at = {f["text"]: i for i, f in enumerate(again)}
    return sorted([*right, *held], key=lambda f: at[f["text"]] if f["text"] in at else was.index(f["text"]))


def _one_of_each(kept: list[dict]) -> list[dict]:
    """A second try can say in other words what already held: one for each question and each set of numbers."""
    out: list[dict] = []
    questions, numbers = set(), {()}
    for f in kept:
        asks, says = f["question"].casefold(), _numbers(f["text"])
        if asks not in questions and (says not in numbers or not says):
            out.append(f)
        questions.add(asks)
        numbers.add(says)
    return out


def _numbers(text: str) -> tuple[str, ...]:
    return tuple(sorted(re.findall(r"\d+", text)))


def _checked(ctx: Ctx, given: list[dict], seen: lookup.Seen) -> list[text_check.Sentence]:
    results = seen.results()
    out = [text_check.Sentence(f["text"], [f["lookup"]]) for f in given]
    for s in out:
        s.wrong = findings.problems(s, results, ctx.locale)
    plain = [s for s in out if not s.wrong]
    used = {s.uses[0] for s in plain}
    tables = [{"id": i, "sql": told["sql"], **told["found"]} for i, told in results.items() if i in used]
    columns = sorted({c for f in seen.found if f["told"]["id"] in used for c in f["sent"]})

    def read(to_read: dict, columns: list[str]) -> dict:
        return call_model(ctx, text_check.PURPOSE, findings.CHECK, {**to_read, "figures": tables}, text_check.SCHEMA,
                          text_check.TIER, columns=columns)

    text_check.verdicts(read, plain, [], limits={}, locale=ctx.locale, columns=columns)
    if wrong := [s for s in out if s.wrong]:
        # What is wrong can quote a value, so only how many there were is logged.
        logger.info("%d of %d findings of session %s did not hold", len(wrong), len(out), ctx.session.id)
    return out


def findings_step(ctx: Ctx) -> dict:
    shown = [turn for turn in turns(ctx) if not turn.get("chart")]
    first, kept = shown[0], bool(ctx.data.get("kept"))
    goal = str(first["asked"] or "")
    title = goal if 0 < len(goal) <= _HEADING else ctx.t("findings.answer")
    home = ctx.t("action.home")
    actions = [action("home", home, "secondary", href="/simple"), action("save", ctx.t("result.confirm"), "primary")]
    if kept:
        actions = [action("unsave", ctx.t("findings.unsave"), "quiet"), action("home", home, "primary", href="/simple")]
    return make_step(
        "findings", "findings", ctx.t("findings.title") if first["asked_for"] else title,
        props={"turns": [_turn(ctx, turn) for turn in shown], "kept": kept, "about": ctx.data.get("about")},
        actions=[*actions, action("wrong", ctx.t("findings.ask"), "secondary")],
        free_text={"enabled": True, "placeholder": ctx.t("findings.placeholder")},
    )


def _turn(ctx: Ctx, turn: dict) -> dict:
    asked, items = int(turn["asked_for"] or 0), [_item(ctx, f) for f in turn["findings"]]
    fewer = ctx.t("findings.fewer", count=len(items), asked=asked) if len(items) < asked else None
    return {"asked": turn["asked"], "items": items[:asked] if asked else items, "said": turn.get("said") or fewer,
            "noted": notes.shown(ctx.rt.project_dir, ctx.user, turn.get("noted"))}


def _item(ctx: Ctx, finding: dict) -> dict:
    """A finding as its reader sees it. A hidden name is put back only when it is in the rows they may read."""
    got = rows_behind(ctx, finding)
    # A name in the text can stand further down than the rows that are shown.
    names = words_in(got)

    if got:
        got.update(rows=got["rows"][:findings.SHOWN], truncated=got["truncated"] or len(got["rows"]) > findings.SHOWN)

    def said(text: str) -> str:
        told = {"lines": [text], "names": finding["names"], "salt": finding["salt"]}
        return " ".join(replies.for_reader(told, names, ctx.locale)["lines"])

    return {"text": said(finding["text"]), "question": said(finding["question"]),
            "table": table_payload(got, locale=ctx.locale) if got else None}


def findings_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action in ("save", "unsave"):
        ctx.data["kept"] = answer.action == "save"
        return Go("findings")
    if not (said := " ".join(str(answer.text or "").split())):
        return Go("findings", error=ctx.t("result.needs_text"))
    # A chart of one of them is asked for here too, so what was written is sorted like any question.
    turns(ctx)
    ctx.data.update(asks=said, mode="route", clarify_rounds=0)
    return Go("planning")
