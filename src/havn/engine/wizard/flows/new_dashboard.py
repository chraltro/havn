"""Flow ``new_dashboard``: the dashboard someone describes, or a ready set, and changes to one there is.

pick (→ proposing (→ clarify → planning) → proposal) → building →
dashboard_done, with problem. What the user wrote decides what is on it: one
model call names the numbers it takes. An answer that exists is used when it
is exactly one of them; every other number gets a plan of its own, written and
checked the way ``new_question`` does it, several at the same time. The user
sees how each is calculated before anything is built. Then they are built one
after another, each with its own checks. A number the data cannot give, or
that fails its checks, is named with the reason, and the rest carry on. A
ready set never calls a model.

Started for a dashboard (``target``), the same steps change that one. The model
is told what stands on it and says what is to be different, the user sees each
difference, and :mod:`~havn.engine.wizard.dashboard_change` carries them out.
Nothing on it changes before all of that has gone well: a new number that
cannot be made brings the user back to the proposal, without it.
"""

from __future__ import annotations

import datetime as _dt
import logging
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any

from havn.engine.dashboards import forms, history, look, store
from havn.engine.dashboards.tiles import Reader
from havn.engine.dashboards.windows import ROLLING, resolve, valid_period, workspace_today
from havn.engine.wizard import dashboard_change, dashboard_sets, jobs
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import (
    Answer,
    Ctx,
    Flow,
    Forbidden,
    Go,
    State,
    WizardProblem,
    _cancelled_step,
    new_question,
    problem,
    register_flow,
)
from havn.engine.wizard.runtime import GateBusyError
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")

READY, SAVED = "ready:", "answer:"
MAX_OFFERED = 60
#: Plans written at the same time. Each is a process of its own when the model is an agent CLI.
PLANNERS = 3


# ---------------------------------------------------------------------------
# The dashboard to change
# ---------------------------------------------------------------------------


#: A dashboard havn makes by itself has no more on it than somebody can take in.
MOST_AT_ONCE, FEW = 6, 3


def _begin(ctx: Ctx, dashboard_id: str) -> str:
    """Start with the dashboard the session is to change, or with none: then one is made at once of what there is.
    The caller has checked that the user sees it."""
    if not dashboard_id:
        return _at_once(ctx)
    ctx.data["target"] = dashboard_id
    try:
        ctx.data["title"] = _target(ctx)["name"]
    except WizardProblem as e:
        raise Forbidden(e.message) from None
    return "pick"


def _at_once(ctx: Ctx) -> str:
    """The answers there are, filled up from the first ready dashboard while they are few. The choice when there is nothing."""
    offered = _offered(ctx)
    own = [{"id": k, "form": v["form"], "size": "small" if v["form"] == "figure" else "wide"} for k, v in offered.items() if k.startswith(SAVED)]
    items, name = own[:MOST_AT_ONCE], ctx.t("dashboard.own")
    if len(items) < FEW and (sets := _set_items(ctx, offered)):
        ready, more = sets[0]
        name = name if items else pick(ready.title, ctx.locale)
        items += [i for i in more if i["id"] not in {x["id"] for x in items}]
    if not items:
        return "pick"
    ctx.data.update({"title": name, "items": items, "suggestions": [], "at_once": True})
    return "building"


def _target(ctx: Ctx) -> dict:
    """The dashboard as it is now. A problem when it is gone, or runs as someone who sees more than this user."""
    from havn.engine.sharing import published_run_as_rank, role_rank

    with ctx.rt.write_cursor() as cur:
        d = store.in_simple_view(store.load_dashboard(cur, ctx.data["target"]))
        if d is None:
            raise WizardProblem(ctx.t("change.gone"), final=True)
        if published_run_as_rank(cur, d["id"])[0] > role_rank(ctx.user.get("role")):
            raise WizardProblem(ctx.t("dashboard.published"), final=True)
    return d


# ---------------------------------------------------------------------------
# What there is to choose from
# ---------------------------------------------------------------------------


def _saved_by_question(ctx: Ctx) -> dict[str, dict]:
    """The answer each ready question already has here, by the question's id."""
    from havn.engine.wizard import answers

    out: dict[str, dict] = {}
    for a in answers.list_answers(ctx.rt.project_dir):
        kind, _, question = str(a.get("origin") or "").partition(":")
        if kind == "playbook":
            out[question] = a
    return out


def _offered(ctx: Ctx) -> dict[str, dict]:
    """Everything a dashboard can hold, by id: saved answers, and ready questions without an answer yet."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.plan import unit

    out: dict[str, dict] = {}
    for a in answers.list_answers(ctx.rt.project_dir):
        if not isinstance(a.get("spec"), dict):
            continue
        out[SAVED + a["slug"]] = {"title": pick(a.get("title"), ctx.locale) or a["slug"],
                                  "description": pick(a.get("summary"), ctx.locale) or "",
                                  "forms": forms.forms_for(a), "form": forms.default_form(a),
                                  "steps": forms.steps_for(a), "numbers": _numbers(a, ctx.locale), "unit": unit(a, ctx.locale), "shape": a}
    saved = _saved_by_question(ctx)
    for pb in new_question._eligible(ctx, new_question._workspace(ctx)):
        if pb.id not in saved:
            shape = pb.plan["answer"]
            out[READY + pb.id] = {"title": pick(pb.plan.get("title"), ctx.locale),
                                  "description": pick(pb.plan.get("summary"), ctx.locale) or "",
                                  "forms": forms.forms_for(shape), "form": forms.default_form(shape),
                                  "steps": forms.steps_for(shape), "numbers": _numbers(shape, ctx.locale), "unit": unit(shape, ctx.locale),
                                  "shape": shape}
    return dict(list(out.items())[:MAX_OFFERED])


def reusable(ctx: Ctx, offered: dict[str, dict], text: str) -> dict[str, dict]:
    """The items of ``offered`` that can stand for a number asked for in ``text``, each with ``reach`` where it has a time in it.

    An answer without words in the user's language is left out unless the user names it: a page in English with
    Norwegian titles on it is not what was asked for.
    """
    named = text.lower()
    return {k: {**v, "reach": lambda first, last, shape=v["shape"]: _reaches(ctx, shape, first, last)}
            for k, v in offered.items()
            if not k.startswith(SAVED) or not isinstance(v["shape"].get("title"), dict) or ctx.locale in v["shape"]["title"]
            or v["title"].lower() in named}


def _reaches(ctx: Ctx, answer: dict, first: Any, last: Any) -> bool:
    """Whether a saved answer has numbers from ``first`` to ``last``, as far as the data behind it goes."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import coverage

    grain = (answer.get("spec") or {}).get("grain")
    if not answer.get("slug") or not grain:
        return True
    metrics, _ = load_metrics(ctx.rt.project_dir)
    try:
        with ctx.rt.read_cursor() as cur:
            reader = Reader(cur, answer, metrics, ctx.user, locale=ctx.locale)
            days = [d for d, _ in reader.series(str(grain))]
            cover = coverage.of(cur, metrics.get(reader.metric), ctx.user, ctx.rt.project_dir)
    except Exception:  # noqa: BLE001 - it is offered as before; the reason is logged for the engineer
        logger.warning("The periods of answer %s could not be read", answer["slug"], exc_info=True)
        return True
    if not days or cover is None:
        return bool(days)
    start, end = days[0], coverage._next(days[-1], str(grain))
    return not ((first and first < start and not start <= cover.first)
                or (last and last >= end and cover.last >= end))


def _numbers(shape: dict, locale: str) -> list[str]:
    """What the answer calls each of its numbers."""
    from havn.engine.dashboards.pictures import metric_label

    return [metric_label(m, shape, locale) for m in forms.metrics_of(shape)]


def _set_items(ctx: Ctx, offered: dict[str, dict]) -> list[tuple[dashboard_sets.ReadySet, list[dict]]]:
    """The ready sets this workspace has the data for, as items of ``offered``."""
    where = {k.removeprefix(READY): k for k in offered if k.startswith(READY)}
    for question, a in _saved_by_question(ctx).items():
        if SAVED + a["slug"] in offered:
            where[question] = SAVED + a["slug"]
    return [(s, [{"id": where[q], "form": form, "size": size} for q, form, size in items])
            for s, items in dashboard_sets.offered_sets(set(where))]


# ---------------------------------------------------------------------------
# pick
# ---------------------------------------------------------------------------


def _pick_step(ctx: Ctx) -> dict:
    if ctx.data.get("target"):
        return make_step(
            "pick", "choice", ctx.t("change.ask"),
            props={"options": [], "multiple": False, "selected": [], "text": ctx.data.get("typed"),
                   **({"tries": _tries(ctx)} if ctx.data.get("notice") else {})},
            actions=[_leave(ctx), action("continue", ctx.t("change.propose"), "primary")],
            free_text={"enabled": True, "placeholder": ctx.t("change.placeholder")},
            error=ctx.data.pop("notice", None),
        )
    offered = _offered(ctx)
    if not offered and not new_question._workspace(ctx) and not new_question._model_columns(ctx, ""):
        return make_step(
            "pick", "message", ctx.t("dashboard.title"),
            props={"tone": "info", "text": ctx.t("dashboard.nothing")},
            actions=[action("connect", ctx.t("goal.connect"), "primary"),
                     action("home", ctx.t("action.home"), "quiet", href="/simple")],
        )
    options = []
    for s, items in _set_items(ctx, offered):
        titles = [offered[i["id"]]["title"] for i in items]
        options.append({"id": s.id, "label": pick(s.title, ctx.locale),
                        "description": ctx.t("dashboard.set_holds", titles=", ".join(titles))})
    return make_step(
        "pick", "choice", ctx.t("dashboard.title"),
        body=ctx.t("dashboard.ready_or_own") if options else None,
        props={"options": options, "multiple": False, "selected": [], "text": ctx.data.get("typed")},
        actions=[action("continue", ctx.t("dashboard.propose"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("dashboard.placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _tries(ctx: Ctx) -> list[str]:
    """What can be written instead, after something that could not be done: about this dashboard, ready to be sent."""
    d = _target(ctx)
    tiles = [t for t in dashboard_change.tiles_of(d, ctx.rt.project_dir, ctx.locale).values() if t.get("title")]
    timed = next((t for t in tiles if "line" in (t.get("forms") or ()) and t.get("form") != "line"), None)
    return [x for x in (
        ctx.t("change.try_colour"),
        timed and ctx.t("change.try_line", title=timed["title"]),
        len(tiles) > 1 and ctx.t("change.try_first", title=tiles[-1]["title"]),
        ctx.t("change.try_text")) if x]


def _leave(ctx: Ctx) -> dict:
    return {**action("leave", ctx.t("change.leave"), "quiet"), "skip_values": True}


def _pick_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "leave":
        return Go("cancelled")

    if answer.action == "connect":
        return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale))
    kept = {k: ctx.data[k] for k in ("build", "target") if ctx.data.get(k)}
    ctx.data.clear()
    ctx.data.update({**kept, "typed": answer.text})
    if kept.get("target"):
        return _change_handle(ctx)
    selected = answer.values.get("selected") or []
    if not selected:
        return Go("proposing")
    for s, items in _set_items(ctx, _offered(ctx)):
        if s.id == selected[0]:
            ctx.data.update({"title": pick(s.title, ctx.locale), "items": items, "suggestions": []})
            return Go("building")
    return Go("pick")


def _change_handle(ctx: Ctx) -> Go:
    """A question the dashboard suggests is a number to add, as it is written. Anything else is read by the model."""
    question = ctx.data["typed"]
    try:
        d = _target(ctx)
    except WizardProblem as e:
        return problem(ctx, e.message)
    ctx.data["title"] = d["name"]
    if question not in (d["settings"].get("suggestions") or []):
        return Go("proposing")
    item = {**dashboard_sets.new_item(question, set()), "asked": question}
    change = dashboard_change.unchanged(d, dashboard_change.tiles_of(d, ctx.rt.project_dir, ctx.locale))
    ctx.data.update({"items": [item], "suggestions": [], "change": {**change, "order": [*change["order"], item["id"]]}})
    return Go("planning")


# ---------------------------------------------------------------------------
# proposing and proposal
# ---------------------------------------------------------------------------


def _proposing_step(ctx: Ctx) -> dict:
    title = ctx.t("change.proposing" if ctx.data.get("target") else "dashboard.proposing")
    return make_step("proposing", "progress", title, props={"tasks": []})


def _proposing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """What the dashboard is to show, then a plan for each number that is not there yet."""
    from havn.engine.wizard import prompts
    from havn.engine.wizard.fixed_dates import without_the_year
    from havn.engine.wizard.llm import CapReached

    handle.task("propose", "running")
    d = _target(ctx) if ctx.data.get("target") else None
    offered, columns = reusable(ctx, _offered(ctx), str(ctx.data.get("typed") or "")), new_question._workspace(ctx)
    known = new_question._sources(ctx, columns)
    payload = {
        "text": ctx.data.get("typed") or "",
        "locale": ctx.locale,
        "today": workspace_today(ctx.rt.config()).isoformat(),
        "tables": [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
                   for t in sorted(columns)] + new_question._model_columns(ctx, str(ctx.data.get("typed") or "")),
        "items": [{"id": k, **{f: v[f] for f in ("title", "description", "numbers", "unit", "forms", "steps")}} for k, v in offered.items()],
    }
    system, schema, tiles = prompts.PLAN_DASHBOARD, prompts.PLAN_DASHBOARD_SCHEMA, {}
    if d:
        tiles = dashboard_change.tiles_of(d, ctx.rt.project_dir, ctx.locale)
        payload["dashboard"] = dashboard_change.told(d, tiles)
        system, schema = prompts.CHANGE_DASHBOARD, prompts.CHANGE_DASHBOARD_SCHEMA
    try:
        raw = new_question._call(ctx, "plan_dashboard", system, payload, schema, "builder")
    except WizardProblem as e:
        why = "cap" if isinstance(e, CapReached) else "no_model"
        ctx.data["notice"] = ctx.t(f"{'change' if d else 'dashboard'}.{why}")
        return "pick"
    handle.task("propose", "done")
    if raw.get("period") and not valid_period(raw["period"]):
        raw["note"] = " ".join(str(x) for x in (raw.get("note"), ctx.t("dashboard.no_period")) if x)
    if there := look.elsewhere(raw.get("elsewhere"), ctx.locale):
        raw["note"] = " ".join(str(x) for x in (raw.get("note"), there) if x)
    without_the_year(raw, payload["text"], workspace_today(ctx.rt.config()))
    _dated(ctx, raw)
    if d:
        change, items, ideas = dashboard_change.read_change(raw, d, tiles, offered, prompts.MAX_NEW_TILES, ctx.locale,
                                                                   payload["text"])
        change["looks"] = dashboard_change.settle_looks(change, lambda tile, raw, form: _look(ctx, raw, tile, form, tile["answer"]))
        ctx.data.update({"title": d["name"], "change": change, "items": items, "suggestions": ideas})
        return _plan_new(ctx, handle, columns)
    got = dashboard_sets.clean_proposal(raw, offered, prompts.MAX_NEW_TILES)
    if not got["items"]:
        ctx.data["notice"] = " ".join(x for x in (ctx.t("dashboard.no_match"), got["note"]) if x)
        return "pick"
    ctx.data.update({"title": got["title"] or ctx.t("dashboard.untitled"), "suggestions": got["suggestions"],
                     "items": got["items"], "period": raw.get("period") if valid_period(raw.get("period")) else None,
                     "note": got["note"], "texts": [x["text"] for x in dashboard_change.texts_in(raw)]})
    return _plan_new(ctx, handle, columns)


def _dated(ctx: Ctx, raw: dict) -> None:
    """The period the whole dashboard opens with is what each tile has to show, unless it has one of its own.

    One that follows the calendar gives no dates: a tile made for them would show the same days tomorrow."""

    period = raw.get("period")
    if not valid_period(period) or period in ("all", "last12", *ROLLING):
        return
    r = resolve(period, workspace_today(ctx.rt.config()), None).range
    for tile in raw.get("tiles") or []:
        if isinstance(tile, dict) and not tile.get("from") and not tile.get("to") and r.start and r.end:
            tile.update({"from": r.start.isoformat(), "to": (r.end - _dt.timedelta(days=1)).isoformat()})


def _look(ctx: Ctx, raw: Any, of: dict, form: str | None, slug: str | None) -> tuple[dict, list[str]]:
    """What was said of a chart's look as settings, and why some of it is not done. ``of`` has its title and its shape."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers

    if not raw:
        return {}, []
    try:
        saved = answers.load_answer(ctx.rt.project_dir, slug) if slug else None
    except KeyError:
        saved = None
    if saved is None:
        return look.settle(raw, of.get("shape") or {}, form, of["title"], ctx.locale)
    metrics, _ = load_metrics(ctx.rt.project_dir)
    with ctx.rt.read_cursor() as cur:
        reader = Reader(cur, saved, metrics, ctx.user, locale=ctx.locale) if cur is not None else None
        return look.settle(raw, saved, form, of["title"], ctx.locale, reader)


# ---------------------------------------------------------------------------
# Plans for the new numbers
# ---------------------------------------------------------------------------


class _Part(Ctx):
    """One number of the dashboard, as the question it would be on its own."""

    def __init__(self, ctx: Ctx, item: dict) -> None:
        super().__init__(ctx.rt, ctx.session, ctx.user)
        self._own = _question_data(item)

    @property
    def data(self) -> dict:
        return self._own


def _question_data(item: dict) -> dict:
    """What ``new_question`` keeps in a session, for the question of ``item``."""
    return {"goal": item["question"], "clarifications": list(item.get("clarifications") or []), "feedback": [],
            "overlap_settled": bool(item.get("settled")), "twice_settled": "read_from" in item, "read_from": item.get("read_from"),
            "asked_instead": False, "own_name": item["name"],
            # What was said of how it is to look is told to whoever plans the numbers: a pie takes parts, and a colour a name.
            "shown_as": item["form"] if item.get("form") in forms.NAMED else None,
            "called": [c["of"] for c in ((item.get("look") or {}).get("colors") or []) if c.get("of")],
            "plan": item.get("plan"), "plan_source": "model", "playbook_id": None}


def _is_new(item: dict) -> bool:
    return "question" in item


def _plan_new(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> str:
    """Write the plans that are missing, and say where to go: a question first, the proposal, or back."""
    write_plans(ctx, handle, columns)
    return _next_state(ctx)


def write_plans(ctx: Ctx, handle: jobs.JobHandle, columns: dict[str, set[str]]) -> None:
    """A plan, a question to the user or a reason there is none, for each of ``items`` that has none of them."""
    todo = [i for i in ctx.data["items"] if _is_new(i) and not i.get("plan") and not i.get("why")]
    for item in todo:
        handle.task(item["id"], "waiting", label=item["title"])
    if todo:
        _in_parallel(handle, [lambda i=item: _plan_one(ctx, handle, i, columns) for item in todo])
    new_question._remember_names(ctx, columns, None)
    offered = _offered(ctx)
    for item in _standing(ctx, offered):
        item["settings"], item["looks"] = _look_of(ctx, item, offered)
    shown = {i["id"] for i in ctx.data["items"]}
    for item in ctx.data["items"]:
        other = item.pop("or", None)
        # Both on the board is no choice to make.
        if other not in shown and all(x in offered and x.startswith(SAVED) for x in (other, item["id"])):
            item["ask"] = {"question": ctx.t("dashboard.two_ways"), "about": other, "title": "dashboard.which",
                           "options": [offered[item["id"]]["title"], offered[other]["title"], ctx.t("dashboard.both")]}


def _look_of(ctx: Ctx, item: dict, offered: dict[str, dict]) -> tuple[dict, list[str]]:
    """See :func:`_look`, for a number that is to be added."""
    known = offered.get(item["id"]) or {}
    shape = item["plan"]["answer"] if item.get("plan") else known.get("shape") or {}
    slug = item["id"].removeprefix(SAVED) if item["id"].startswith(SAVED) else None
    return _look(ctx, item.get("look"), {"title": _title_of(ctx, item, offered), "shape": shape}, item.get("form"), slug)


def _in_parallel(handle: jobs.JobHandle, work: list) -> None:
    """Run ``work`` a few at a time. A cancel is noticed at once; what has started ends on its own and is dropped."""
    pool = ThreadPoolExecutor(max_workers=PLANNERS, thread_name_prefix=threading.current_thread().name)
    try:
        left: set[Future] = {pool.submit(w) for w in work}
        while left:
            done, left = wait(left, timeout=1, return_when=FIRST_COMPLETED)
            for f in done:
                f.result()
            handle.check()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _plan_one(ctx: Ctx, handle: jobs.JobHandle, item: dict, columns: dict[str, set[str]]) -> None:
    """Puts a checked plan in ``item``, or ``ask``: what the user has to say first, or ``why`` there is none."""
    part = _Part(ctx, item)
    new_question._remember_names(part, columns, None)
    handle.task(item["id"], "running")
    try:
        part.handle = _OneAnswer(handle, ctx, item["id"])
        plan = new_question._model_plan(part, part.handle, columns)
        if new_question._ask_about_overlap(part, plan, columns):
            item["ask"] = part.data["pending_question"]
        else:
            shape, metrics = plan["answer"], _metrics_in(plan)
            title = pick(plan.get("title"), ctx.locale) or item["title"]
            form = forms.fit_form(shape, item["form"], metrics)
            item.update(plan=plan, title=title, form=form, form_note=_not_as(ctx, title, item["form"], form, shape, metrics))
    except new_question.CannotAnswer as e:
        item.update(why=e.reason, instead=e.alternatives)
    except jobs.JobCancelled:
        raise
    except Exception as e:  # noqa: BLE001 - this number is left out and named, the rest carry on
        item["why"] = _why(part, e)
    handle.task(item["id"], "failed" if item.get("why") else "done", item.get("why"))


def _metrics_in(plan: dict) -> dict:
    """The definition of the number a plan is about, which says whether its parts can be added up."""
    from havn.engine.wizard.plan import first_metric

    metric = first_metric(plan)
    return {metric.name: metric} if metric else {}


def _not_as(ctx: Ctx, title: str, asked: str | None, form: str, shape: dict, metrics: dict | None = None) -> str | None:
    """A sentence on why ``title`` is shown as ``form`` and not as the pie that was asked for."""
    why = forms.why_not(shape, asked, metrics) if asked in forms.NAMED and asked != form else None
    return ctx.t("form.not", title=title, form=ctx.t(f"form.{asked}"), why=ctx.t(f"form.why_{why}"),
                 instead=ctx.t(f"form.{form}")) if why else None


def _next_state(ctx: Ctx) -> str:
    """Where a session goes with the plans it has: a question first, then the proposal, or back when nothing is left."""
    items, change = ctx.data["items"], ctx.data.get("change")
    if asked := next((i["ask"] for i in items if i.get("ask")), None):
        ctx.data["pending_question"] = asked
        return "clarify"
    if any(not i.get("why") for i in items) or (change and dashboard_change.does_something(change)):
        return "proposal"
    said = [ctx.t("dashboard.cannot"), *(_named(i) for i in items)] if items else [ctx.t("change.none")]
    if change:
        refused = change["refused"] and ctx.t("change.refused", titles=", ".join(change["refused"]))
        why = [change["note"], refused, *(change.get("looks") or [])]
        said += why if any(why) or items else [ctx.t("change.say_more")]
    ctx.data["notice"] = " ".join(x for x in said if x)
    return "pick"


def _named(item: dict) -> str:
    return f"{item['title']}: {new_question._sentence(item['why'])}"


def _clarify_handle(ctx: Ctx, answer: Answer) -> Go:
    """One answer goes to every number that waits for the same question."""
    q = ctx.data.get("pending_question") or {}
    selected = answer.values.get("selected") or []
    reply = q["options"][int(selected[0][1:]) - 1] if selected else answer.text
    if not reply:
        return Go("clarify", error=ctx.t("clarify.needs_text"))
    if q.get("title") == "dashboard.which":
        return _which(ctx, q, str(reply))
    for item in ctx.data["items"]:
        if (item.get("ask") or {}).get("question") == q.get("question"):
            item.pop("ask")
            item.update(settled=True, clarifications=[*(item.get("clarifications") or []),
                                                      {"question": q.get("told") or q.get("question"), "answer": reply}])
            if q.get("about") == "twice":
                item["read_from"] = q["table"] if reply == ctx.t("twice.read") else None
                if reply == ctx.t("twice.own"):
                    item["plan"] = q["own_plan"]
    return Go("clarify" if _next_state(ctx) == "clarify" else "planning")


def _which(ctx: Ctx, q: dict, reply: str) -> Go:
    """One of two saved answers to the same question, or both of them."""
    if reply not in q["options"]:
        return Go("clarify", error=ctx.t("dashboard.which_one"))
    items = ctx.data["items"]
    at = next(i for i, item in enumerate(items) if item.get("ask") == q)
    item, known = items[at], _offered(ctx).get(q["about"])
    item.pop("ask")
    if known and reply != q["options"][0]:
        other = {**item, "id": q["about"], "form": item["form"] if item["form"] in known["forms"] else known["form"],
                 "step": item["step"] if item["step"] in known["steps"][1:] else None}
        items[at:at + 1] = [item, other] if reply == q["options"][2] else [other]
    return Go("clarify" if _next_state(ctx) == "clarify" else "planning")


def _planning_step(ctx: Ctx) -> dict:
    return {**_proposing_step(ctx), "state": "planning"}


def _planning_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    return _plan_new(ctx, handle, new_question._workspace(ctx))


# ---------------------------------------------------------------------------
# proposal
# ---------------------------------------------------------------------------


def _title_of(ctx: Ctx, item: dict, offered: dict[str, dict]) -> str:
    if _is_new(item):
        return item["title"]
    known = offered[item["id"]]
    own = known["steps"][0] if known["steps"] else None
    return forms.title_rows(forms.title_per(known["title"], own, item.get("step"), ctx.locale),
                            forms.asked_rows(known.get("shape") or {}), item.get("rows"))


def _proposal_step(ctx: Ctx) -> dict:
    offered, change = _offered(ctx), ctx.data.get("change")
    items = _standing(ctx, offered)
    missing = any(not i["id"].startswith(SAVED) for i in items)
    children: list[dict] = []
    if change:
        children += _changes(ctx, change, items, offered)
    else:
        rows = [[_title_of(ctx, i, offered), _shown(ctx, i, offered),
                 ctx.t("dashboard.is_saved" if i["id"].startswith(SAVED) else "dashboard.is_new")] for i in items]
        rows = [[ctx.t("change.text_tile"), text, ctx.t("dashboard.is_new")] for text in ctx.data.get("texts") or []] + rows
        children.append({"kind": "table", "columns": [ctx.t("dashboard.col_answer"), ctx.t("dashboard.col_form"),
                                                      ctx.t("dashboard.col_state")], "rows": rows})
    if missing or (items and not change):
        children.insert(0, {"kind": "text", "value": ctx.t("dashboard.will_build" if missing else "dashboard.all_saved")})
    period, note = ((change or ctx.data).get(k) for k in ("period", "note"))
    if period:
        children.append({"kind": "text", "value": ctx.t(
            "dashboard.period", period=dashboard_change.period_words(period, ctx.locale))})
    if new := [i for i in items if _is_new(i)]:
        children.append({"kind": "text", "value": ctx.t("dashboard.how")})
        children += [{"kind": "note", "tone": "info", "value": _how(ctx, i)} for i in new]
    if gone := [i for i in ctx.data["items"] if i.get("why")]:
        children.append({"kind": "text", "value": ctx.t("dashboard.cannot")})
        children += [{"kind": "note", "tone": "warn", "value": _named(i)} for i in gone]
    if refused := (change or {}).get("refused"):
        children.append({"kind": "note", "tone": "warn", "value": ctx.t("change.refused", titles=", ".join(refused))})
    for why in dict.fromkeys([*((change or {}).get("looks") or []), *(w for i in items for w in i.get("looks") or [])]):
        children.append({"kind": "note", "tone": "warn", "value": why})
    for why in dict.fromkeys(filter(None, (_form_note(ctx, i, offered) for i in items))):
        children.append({"kind": "note", "tone": "warn", "value": why})
    if note:
        children.append({"kind": "note", "tone": "warn", "value": note})
    if ctx.data.get("suggestions"):
        children.append({"kind": "text", "value": ctx.t("dashboard.suggested")})
        children += [{"kind": "note", "tone": "info", "value": s} for s in ctx.data["suggestions"]]
    if change:
        children.append({"kind": "text", "value": ctx.t("change.rest")})
    return make_step(
        "proposal", "compose", ctx.t("change.review", title=ctx.data["title"]) if change else ctx.data["title"],
        props={"children": children}, error=ctx.data.pop("notice", None),
        actions=[*([_leave(ctx)] if change else []),
                 action("create", ctx.t("change.do" if change else "dashboard.create"), "primary"),
                 {**action("change", ctx.t("dashboard.rewrite"), "secondary"), "skip_values": True}],
    )


def _form_note(ctx: Ctx, item: dict, offered: dict[str, dict]) -> str | None:
    """Why a number does not get the form that was asked for, when it does not."""
    if _is_new(item):
        return item.get("form_note")
    known = offered.get(item["id"]) or {}
    return _not_as(ctx, _title_of(ctx, item, offered), item.get("asked_form"), item["form"], known.get("shape") or {})


def _shown(ctx: Ctx, item: dict, offered: dict[str, dict], lower: bool = False) -> str:
    """How a number that is to be added will look: its form, how many rows, and what was said of its colours and axes."""
    form = ctx.t(f"form.{item['form']}")
    shape = item["plan"]["answer"] if item.get("plan") else (offered.get(item["id"]) or {}).get("shape") or {}
    rows = [ctx.t("change.rows", rows=item["rows"])] if item.get("rows") else []
    return ". ".join([form.lower() if lower else form, *rows, *look.said(item.get("settings") or {}, shape, ctx.locale)])


def _changes(ctx: Ctx, change: dict, items: list[dict], offered: dict[str, dict]) -> list[dict]:
    """What will be different, one line per tile, and the dashboard's own name."""
    added = {}
    for i in items:
        what = ctx.t("change.added" if i["id"].startswith(SAVED) else "change.made")
        added[_ref(i)] = (_title_of(ctx, i, offered),
                          ctx.t("change.shown_as", what=what, form=_shown(ctx, i, offered, lower=True)))
    out: list[dict] = []
    if rows := dashboard_change.said(change, added, ctx.locale):
        out.append({"kind": "table", "columns": [ctx.t("change.col_tile"), ctx.t("change.col_change")], "rows": rows})
    if change["title"]:
        out.append({"kind": "text", "value": ctx.t("change.renamed", title=change["title"])})
    return out


def _standing(ctx: Ctx, offered: dict[str, dict]) -> list[dict]:
    """The numbers that can go on the dashboard: they exist, or there is a plan for them."""
    return [i for i in ctx.data["items"] if not i.get("why") and (i.get("plan") or i["id"] in offered)]


def _ref(item: dict) -> str:
    """What a change calls ``item`` by: its id from before it was built."""
    return item.get("ref") or item["id"]


def _how(ctx: Ctx, item: dict) -> str:
    from havn.engine.wizard import plan as plans

    plan = item["plan"]
    said = [pick(plan.get("summary"), ctx.locale), plans.caveat(plan["answer"], ctx.locale)]
    return f"{item['title']}: " + " ".join(new_question._sentence(x) for x in said if x)


def _proposal_handle(ctx: Ctx, answer: Answer) -> Go:
    return Go({"change": "pick", "leave": "cancelled"}.get(answer.action, "building"))


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------


class _OneAnswer(jobs.JobHandle):
    """The job's handle for one answer: the steps of its build show as the detail of one line."""

    def __init__(self, handle: jobs.JobHandle, ctx: Ctx, line: str) -> None:
        super().__init__(handle.project_dir, handle.session_id, handle.job_id)
        self._ctx, self._line = ctx, line

    def task(self, task_id: str, status: str, detail: str | None = None, *, label: str | None = None) -> None:
        if detail or status == "running":
            super().task(self._line, "running", detail or self._ctx.t(f"task.{task_id}"))


class _Asks(Exception):
    """A plan that had to be repaired brought in something only the user can say."""

    def __init__(self, question: dict) -> None:
        super().__init__(question.get("question"))
        self.question = question


def _building_step(ctx: Ctx) -> dict:
    return make_step("building", "progress", ctx.data["title"], props={"tasks": []})


def _building_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Build what is missing, then write the dashboard with everything that stands, or the changes to it."""
    change = ctx.data.get("change")
    known = sum(1 for i in ctx.data["items"] if i.get("why"))
    _note_saved(ctx)
    if change and not dashboard_change.has_room(_target(ctx), change, sum(
            _ref(i) not in change.get("instead", {}) for i in _standing(ctx, _offered(ctx)))):
        raise WizardProblem(ctx.t("change.no_room", most=store.MAX_ANSWER_TILES), final=True)
    items, failed = build_missing(ctx, handle, {"arrange": "change.arrange" if change else "task.arrange"})
    if any(i.get("ask") for i in ctx.data["items"]) or (change and len(failed) > known):
        # The user has something to say first, or approved more than there is. What was made is kept until then.
        for f in failed[known:]:
            item = next(i for i in ctx.data["items"] if i["id"] == f["item"])
            item.pop("plan", None)
            item.update(title=f["title"], why=f["why"])
        if change and len(failed) > known:
            ctx.data["notice"] = ctx.t("change.not_yet")
        return _next_state(ctx)
    handle.task("arrange", "running")
    tiles = _tiles(ctx, items)
    if change:
        _change_dashboard(ctx, change, tiles)
    elif tiles:
        _make_dashboard(ctx, tiles)
    else:
        raise WizardProblem(ctx.t("dashboard.none_built") + "".join(f" {f['title']}: {f['why']}" for f in failed))
    handle.task("arrange", "done")
    # What could not be planned was left out of a change before the user approved it.
    ctx.data["failed"] = [] if change else failed
    return "dashboard_done"


def _tiles(ctx: Ctx, items: list[dict]) -> list[dict]:
    """What to put on the dashboard, each with its saved answer."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers

    out, late = [], []
    metrics = load_metrics(ctx.rt.project_dir)[0]
    for i in items:
        try:
            saved = answers.load_answer(ctx.rt.project_dir, i["id"].removeprefix(SAVED))
        except KeyError:
            continue
        title = i.get("title") or pick(saved.get("title"), ctx.locale) or saved["slug"]
        form = forms.fit_form(saved, i["form"], metrics)
        note = _not_as(ctx, title, i["form"], form, saved, metrics) or _below_zero(ctx, title, form, saved, metrics)
        late += [note] if note else []
        settings, why = _look(ctx, i.get("look"), {"title": title}, form, saved["slug"])
        # The names in the data are first known when it is made.
        late += [w for w in why if w not in (i.get("looks") or [])]
        out.append({"id": _ref(i), "answer": saved, "form": form, "size": i.get("size"), "step": i.get("step"),
                    "rows": i.get("rows"), "look": settings})
    ctx.data["looks"] = late
    return out


def _below_zero(ctx: Ctx, title: str, form: str, saved: dict, metrics: dict) -> str | None:
    """A pie with a loss in it is drawn as bars, which is only known when the numbers are there."""
    from havn.engine.dashboards.pictures import picture

    if form != "pie":
        return None
    try:
        with ctx.rt.read_cursor() as cur:
            drawn = picture(Reader(cur, saved, metrics, ctx.user, locale=ctx.locale), form)
    except Exception:  # noqa: BLE001 - the tile itself says why it cannot be read
        return None
    return ctx.t("form.not", title=title, form=ctx.t("form.pie"), why=ctx.t("form.why_minus"),
                 instead=ctx.t("form.bars")) if drawn and drawn["form"] != "pie" else None


def _about_this_year(ctx: Ctx, tiles: list[dict]) -> bool:
    """Whether a tile is of this year alone, or holds it against the one before."""
    from havn.engine.semantic import load_metrics

    metrics, year = load_metrics(ctx.rt.project_dir)[0], workspace_today(ctx.rt.config()).year
    for tile in tiles:
        grain = (tile["answer"].get("spec") or {}).get("grain")
        if not grain or grain == "year":
            continue
        if look.has_year_before(tile["answer"]):
            return True
        try:
            with ctx.rt.read_cursor() as cur:
                days = Reader(cur, tile["answer"], metrics, ctx.user).series("year")
        except Exception:  # noqa: BLE001 - the tile itself says why it cannot be read
            continue
        if days and days[0][0].year == year:
            return True
    return False


def _make_dashboard(ctx: Ctx, tiles: list[dict]) -> None:
    from havn.engine.wizard import answers
    from havn.engine.wizard.access import may_open_dashboard

    settings: dict[str, Any] = {"simple": True, "suggestions": ctx.data.get("suggestions") or []}
    if ctx.data.get("period"):
        settings["period"] = ctx.data["period"]
    elif {forms.fit_step(i["answer"], i["step"]) for i in tiles} - {None} == {"year"}:
        # Years beside each other, not the last twelve months.
        settings["period"] = "all"
    elif _about_this_year(ctx, tiles):
        settings["period"] = "this_year"
    widgets = [store.answer_widget(i["answer"], i["form"], i["size"], step=i["step"], rows=i["rows"], settings=i["look"]) for i in tiles]
    widgets = [store.text_line(text) for text in ctx.data.get("texts") or []] + widgets
    saved = answers.list_answers(ctx.rt.project_dir)
    slugs = {a["slug"] for a in saved}
    had = any(str(a.get("created_at") or "") < ctx.session.created_at for a in saved)
    with ctx.rt.write_cursor() as cur:
        seen = [d for d in store.list_dashboards(cur) if may_open_dashboard(d, ctx.user)]
        front = store.front_of(seen, slugs, workspace_today(ctx.rt.config()))
        if had and not front:
            settings.update(store.NOT_ON_FRONT)
        made = store.create_from_answers(cur, ctx.data["title"], widgets, user=new_question._username(ctx), settings=settings)
    ctx.data.update({"dashboard": made, "front": front["name"] if front else "" if had else None})


def _change_dashboard(ctx: Ctx, change: dict, tiles: list[dict]) -> None:
    d = _target(ctx)
    asked = [i["asked"] for i in ctx.data["items"] if i.get("asked") and not i.get("why")]
    try:
        with ctx.rt.write_cursor() as cur:
            with history.step(cur, d["id"], new_question._username(ctx)):
                gone = dashboard_change.carry_out(cur, ctx.rt.project_dir, d["id"], change, tiles, asked=asked,
                                                  ideas=ctx.data.get("suggestions") or [], user=new_question._username(ctx))
    except KeyError:
        raise WizardProblem(ctx.t("change.gone"), final=True) from None
    except store.DashboardError:
        raise WizardProblem(ctx.t("change.no_room", most=store.MAX_ANSWER_TILES), final=True) from None
    ctx.data.update({"dashboard": d["id"], "gone": gone})


def _note_saved(ctx: Ctx) -> None:
    """What was built before the server restarted, or before a retry, is an answer by now."""
    saved = _saved_by_question(ctx)
    for item in ctx.data["items"]:
        made = saved.get(item["id"].removeprefix(READY)) if item["id"].startswith(READY) else None
        if made:
            item.update(ref=_ref(item), id=SAVED + made["slug"])


def build_missing(ctx: Ctx, handle: jobs.JobHandle, after: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Build the ``items`` that are not answers yet, one after another.

    Returns the items that have an answer and the ones that got none, with the
    reason. An item only the user can settle gets ``ask``, and is in neither.
    ``after`` are the tasks that follow and their labels, shown as waiting
    meanwhile.
    """
    new_question.undo_build(ctx)
    _note_saved(ctx)
    offered = _offered(ctx)
    items = _standing(ctx, offered)
    # ``lacks``: the data does not hold it, so another try would say the same.
    failed = [{"title": i["title"], "why": i["why"], "item": i["id"], "lacks": bool(i.get("instead"))}
              for i in ctx.data["items"] if i.get("why")]
    todo = [i for i in items if not i["id"].startswith(SAVED)]
    for item in todo:
        handle.task(item["id"], "waiting", label=_title_of(ctx, item, offered))
    for task, label in after.items():
        handle.task(task, "waiting", label=ctx.t(label))

    for item in todo:
        handle.check()
        line, title = item["id"], _title_of(ctx, item, offered)
        handle.task(line, "running")
        try:
            ctx.handle = _OneAnswer(handle, ctx, line)
            slug = (_build_new if _is_new(item) else _build_one)(ctx, ctx.handle, item)
        except jobs.JobCancelled:
            raise
        except _Asks as e:
            item.pop("plan", None)
            item["ask"] = e.question
            handle.task(line, "waiting")
        except Exception as e:  # noqa: BLE001 - this answer is left out, the rest carry on
            why = _why(ctx, e)
            failed.append({"title": title, "why": why, "item": item["id"]})
            handle.task(line, "failed", why)
            new_question.undo_build(ctx)
        else:
            item.pop("plan", None)
            item.pop("question", None)
            item.update(ref=_ref(item), id=SAVED + slug)
            handle.checkpoint(items=ctx.data["items"], build=None)
            handle.task(line, "done")

    handle.check()
    return [i for i in items if i["id"].startswith(SAVED)], failed


def _build_new(ctx: Ctx, handle: jobs.JobHandle, item: dict) -> str:
    """Build, check and save a number planned for this dashboard, repaired as a question's plan is; returns the slug."""
    ctx.data.update({"build": None, "pending_question": None, **_question_data(item)})
    new_question._remember_names(ctx, new_question._workspace(ctx), item["plan"])
    if new_question._building_job(ctx, handle, confirmed=False) != "result":
        asked = ctx.data.get("pending_question") or {}
        if asked.get("about") in ("overlap", "twice"):
            raise _Asks(asked)
        raise WizardProblem(asked.get("reason") or asked.get("question") or ctx.t("problem.unexpected"))
    return _save(ctx)


def _build_one(ctx: Ctx, handle: jobs.JobHandle, item: dict) -> str:
    """Build, check and save one ready question; returns the answer's slug."""
    # What was asked, answered and put right for the number built before this one is not about this one.
    ctx.data.update({"playbook_id": item["id"].removeprefix(READY), "plan_source": "playbook", "plan": None,
                     "goal": "", "clarifications": [], "feedback": [], "put_right": None})
    columns = new_question._workspace(ctx)
    new_question._remember_names(ctx, columns, None)
    plan, source = new_question.ready_plan(ctx, handle, columns)
    if source == "model":
        # From here on it is a number of its own, and is asked about and repaired as any other.
        new = dashboard_sets.new_item(ctx.data["goal"], set())
        item.update(question=new["question"], name=new["name"], title=pick(plan.get("title"), ctx.locale), plan=plan)
        if new_question._ask_about_overlap(ctx, plan, columns):
            raise _Asks(ctx.data["pending_question"])
        return _build_new(ctx, handle, item)
    new_question._remember_names(ctx, columns, plan)
    ctx.data["plan"] = plan
    result = new_question._attempt(ctx, handle, plan)
    if not result["ok"]:
        raise WizardProblem(new_question._fail_message(ctx, "problem.build_failed", result["failures"]))
    ctx.data["checks"] = result["checks"]
    return _save(ctx)


def _save(ctx: Ctx) -> str:
    """Save the answer that was just built and put it on a schedule."""
    new_question._confirm(ctx)
    slug = str(ctx.data["answer_slug"])
    try:
        # Every morning, unless the source already has a schedule someone chose.
        new_question.save_jobs(ctx, new_question.SCHEDULES[0][2], keep=True)
    except Exception:  # noqa: BLE001 - the answer stands; it is updated by hand until it has a job
        logger.warning("No job for answer %s", slug, exc_info=True)
    return slug


def _why(ctx: Ctx, e: Exception) -> str:
    if isinstance(e, WizardProblem):
        return e.message
    if isinstance(e, GateBusyError):
        return ctx.t("problem.gate_timeout")
    logger.error("An answer for a dashboard could not be built", exc_info=e)
    return new_question._scrub(ctx, f"{type(e).__name__}: {e}") or ctx.t("problem.unexpected")


# ---------------------------------------------------------------------------
# dashboard_done
# ---------------------------------------------------------------------------


def _done_step(ctx: Ctx) -> dict:
    failed, change, front = ctx.data.get("failed") or [], ctx.data.get("change"), ctx.data.get("front")
    dashboard = ctx.data["dashboard"]
    href = f"/simple/d/{dashboard}"
    props: dict[str, Any] = {"tone": "success", "text": ctx.t("change.done" if change else "dashboard.done")}
    if failed:
        props = {"tone": "problem", "text": ctx.t("dashboard.done_without"),
                 "details": "\n".join(f"{f['title']}: {f['why']}" for f in failed)}
    elif (gone := ctx.data.get("gone")) or ctx.data.get("looks"):
        said = [ctx.t("change.gone_tiles", titles=", ".join(gone))] if gone else [props["text"]]
        props = {"tone": "info", "text": " ".join([*said, *(ctx.data.get("looks") or [])])}
    elif front is None or ctx.data.get("at_once"):
        # Nothing to read here: the client goes on to the dashboard.
        props["forward"] = href
    if front is not None and not failed:
        props["text"] += " " + (ctx.t("dashboard.on_front", title=front) if front else ctx.t("dashboard.front_answers"))
    if change and change["period"]:
        # Whoever asked for a period sees it, also when they had chosen another one here before.
        props["period"] = {"dashboard": dashboard, "id": change["period"]}
    return make_step("dashboard_done", "message", ctx.data["title"], props=props,
                     actions=[action("home", ctx.t("action.home"), "quiet", href="/simple"),
                              *([action("retry", ctx.t("dashboard.retry"), "secondary")] if any(map(_can_retry, failed)) else []),
                              *([action("front", ctx.t("dashboard.to_front"), "secondary")] if front is not None else []),
                              action("open", ctx.t("dashboard.open"), "primary", href=href)])


def _can_retry(f: dict) -> bool:
    return bool(f.get("item")) and not f.get("lacks")


def _retry(ctx: Ctx) -> Go:
    """Have new plans written for what could not be made, as an addition to the dashboard there is now."""
    offered = _offered(ctx)
    ctx.data["target"] = ctx.data["dashboard"]
    try:
        d = _target(ctx)
    except WizardProblem as e:
        return problem(ctx, e.message)
    again = {f["item"]: f for f in ctx.data.get("failed") or [] if _can_retry(f)}
    here = {str(w.get("source_ref")): w["id"] for w in d["widgets"] if store.source_of(w) == "answer"}
    items, order, names = [], [], set()
    for i in ctx.data["items"]:
        if f := again.get(i["id"]):
            # A ready question's own plan would fail the same way, so its words are what is planned from.
            question = i.get("question") or ". ".join(
                x.rstrip(".") for x in (f["title"], (offered.get(i["id"]) or {}).get("description")) if x)
            new = {**dashboard_sets.new_item(question, names, i.get("name"), f["title"]),
                   **{k: i[k] for k in ("form", "step", "size", "rows", "look", "clarifications", "settled") if i.get(k)}}
            items.append(new)
            order.append(new["id"])
        elif w := here.get(i["id"].removeprefix(SAVED)):
            order.append(w)
    change = dashboard_change.unchanged(d, dashboard_change.tiles_of(d, ctx.rt.project_dir, ctx.locale))
    ctx.data.update({"title": d["name"], "typed": " ".join(new_question._sentence(i["question"]) for i in items), "items": items,
                     "suggestions": [], "failed": [], "looks": [],
                     "change": {**change, "order": [*order, *(w for w in change["order"] if w not in order)]}})
    return Go("planning")


def _done_handle(ctx: Ctx, answer: Answer) -> Go:
    """What is left to choose: another try at what could not be made, and whether the new dashboard is the one on the front page."""
    if answer.action == "retry":
        return _retry(ctx)
    try:
        with ctx.rt.write_cursor() as cur:
            store.show_on_front(cur, ctx.data["dashboard"])
    except KeyError:
        logger.info("Dashboard %s was deleted before it got to the front page", ctx.data["dashboard"])
    ctx.data["front"] = None
    return Go("dashboard_done")


def _stopped_step(ctx: Ctx) -> dict:
    """Cancelled: back to the dashboard that was to be changed, which is as it was."""
    if not ctx.data.get("target"):
        return _cancelled_step(ctx)
    href = f"/simple/d/{ctx.data['target']}"
    return make_step("cancelled", "message", ctx.t("cancelled.title"),
                     props={"tone": "info", "text": ctx.t("change.left"), "forward": href},
                     actions=[action("open", ctx.t("dashboard.open"), "primary", href=href)])


FLOW = register_flow(Flow(
    kind="new_dashboard",
    start="pick",
    total=3,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=new_question._identifiers,
    begin=_begin,
    abandon=new_question.undo_build,
    states={
        "pick": State("pick", _pick_step, _pick_handle, index=1),
        "proposing": State("proposing", _proposing_step, job=_proposing_job,
                           tasks=lambda ctx: [("propose", "task.change" if ctx.data.get("target") else "task.propose")], index=2),
        "clarify": State("clarify", new_question._clarify_step, _clarify_handle, index=2),
        "planning": State("planning", _planning_step, job=_planning_job, index=2),
        "proposal": State("proposal", _proposal_step, _proposal_handle, index=2),
        "building": State("building", _building_step, job=_building_job, index=3),
        "dashboard_done": State("dashboard_done", _done_step, _done_handle, terminal=True),
        "cancelled": State("cancelled", _stopped_step, terminal=True),
    },
))
