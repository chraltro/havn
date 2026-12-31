"""What has been asked and answered in words so far, so that the next question can lean on it.

``ctx.data["turns"]`` holds one entry for each question: ``{"asked", "asked_for", "findings"}``, the first one
first, with ``said`` where nothing was found and ``chart`` for a saved answer or a result it all began at. ``asks`` is
the question being answered now. A name that is hidden from the model has a label that is the same within one call and
no longer, so what is told of earlier answers gets new labels each time (:func:`told`).
"""

from __future__ import annotations

import copy
import re

from havn.engine.ai.gate import StandIns, find_values, stand_ins_in
from havn.engine.governed_query import GovernedQueryError
from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.semantic import load_metrics
from havn.engine.wizard import sessions
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Ctx, enter
from havn.engine.wizard.plans import lookup
from havn.engine.wizard.saved import answers

#: Earlier questions the model is told of, and queries of the last answer it has from the start.
TOLD, SEEDS = 4, 6
_LABEL = re.compile(r"\s+\d+\]$")
_HIDDEN = "(hidden)"


def turns(ctx: Ctx) -> list[dict]:
    """Every question answered in words here. One from before there could be several is the only one."""
    if "turns" not in ctx.data and ctx.data.get("findings"):
        ctx.data["turns"] = [{"asked": ctx.data.get("goal"), "asked_for": ctx.data.pop("asked_for", 0),
                              "findings": ctx.data.pop("findings")}]
    return ctx.data.setdefault("turns", [])


def asked_now(ctx: Ctx) -> str:
    return str(ctx.data.get("asks") or ctx.data.get("goal") or "")


def rows_behind(ctx: Ctx, finding: dict) -> dict | None:
    """The rows a sentence was written from, as the one who asks may see them."""
    try:
        with ctx.rt.read_cursor() as cur:
            return answers.read_rows(cur, finding["sql"], {**ctx.user, "simple_view": True}, limit=lookup.ROWS)
    except (GovernedQueryError, MaskedColumnAccessError):
        return None


def words_in(rows: dict | None) -> list[str]:
    return [v for row in (rows or {}).get("rows") or [] for v in row if isinstance(v, str)]


def told(ctx: Ctx, names: StandIns) -> list[dict]:
    """``[{"asked", "told": [{"text", "question"}]}]`` for a model, with the labels of ``names`` for what is hidden."""
    return [{"asked": turn["asked"], "told": [_relabelled(ctx, f, names) for f in turn["findings"]]}
            for turn in turns(ctx)[-TOLD:] if turn["findings"]]


def _relabelled(ctx: Ctx, finding: dict, names: StandIns) -> dict:
    out = {"text": finding["text"], "question": finding["question"]}
    if not (used := set(stand_ins_in(" ".join(out.values())))):
        return out
    marks = finding.get("names") or {}
    values = find_values(marks, finding.get("salt") or "", words_in(rows_behind(ctx, finding))) or {}
    # A name that is another one's stars for this person stays hidden: a label would say that they are the same.
    now = {label: names.token(_LABEL.sub("", label[1:]), value) for label, value in values.items() if value != "***"}
    for label in used:
        # All at once, so that a new label is not taken for an old one.
        now.setdefault(label, _HIDDEN)
    either = re.compile("|".join(re.escape(label) for label in used))
    return {k: either.sub(lambda m: str(now[m.group(0)]), text) for k, text in out.items()}


def seeds(ctx: Ctx) -> list[dict]:
    """What the last answer was written from, looked up again: a question about it is often in the same rows."""
    last = next((turn for turn in reversed(turns(ctx)) if turn["findings"]), None)
    found = list(dict.fromkeys(f["sql"] for f in last["findings"])) if last else []
    return [{"why": "what the answer before this one was written from", "sql": sql} for sql in found[:SEEDS]]


def leave(ctx: Ctx) -> None:
    """The question goes on as a chart. The answer in words stays behind as it was, in a conversation of its own."""
    if words := [turn for turn in turns(ctx) if not turn.get("chart")]:
        now = ctx.session
        stays = sessions.Session(id=sessions.new_id(), kind=now.kind, user=now.user, locale=now.locale,
                                 revision=1,
                                 data={"goal": words[0]["asked"], **{k: ctx.data.get(k) for k in ("kept", "about")},
                                       "turns": copy.deepcopy(turns(ctx))})
        enter(Ctx(ctx.rt, stays, ctx.user), "findings")
        sessions.save(ctx.rt.project_dir, stays)
    for key in ("turns", "asks", "kept", "lookups"):
        ctx.data.pop(key, None)


def from_saved(ctx: Ctx, slug: str, asks: str) -> None:
    """Ask on from the saved answer ``slug``, which stays as it is."""
    saved = answers.load_answer(ctx.rt.project_dir, slug)
    _begin(ctx, saved, asks, {"title": pick(saved.get("title"), ctx.locale) or slug, "href": f"/simple/a/{slug}"})


def from_result(ctx: Ctx, session_id: str) -> None:
    """Ask on from the answer another conversation has built, with what was last written about it."""
    other = sessions.load(ctx.rt.project_dir, session_id)
    if other.user != ctx.session.user or not other.data.get("plan"):
        raise sessions.SessionNotFound(session_id)
    plan = other.data["plan"]
    answer = {**answers.from_plan(plan), "title": plan.get("title"), "summary": plan.get("summary")}
    _begin(ctx, answer, str(other.data.get("objection") or ""),
           {"title": pick(plan.get("title"), ctx.locale) or "", "href": f"/simple/new/{session_id}"})


def _begin(ctx: Ctx, answer: dict, asks: str, about: dict) -> None:
    text = ". ".join(x for x in (about["title"], pick(answer.get("summary"), ctx.locale)) if x)
    seen = {"text": text, "question": about["title"], "names": {}, "salt": "",
            "sql": answers.answer_sql(answer, load_metrics(ctx.rt.project_dir)[0])}
    ctx.data.clear()
    ctx.data.update(goal=asks, asks=asks, about=about, mode="route", feedback=[], clarifications=[],
                    turns=[{"asked": about["title"], "asked_for": 0, "findings": [seen], "chart": True}])
