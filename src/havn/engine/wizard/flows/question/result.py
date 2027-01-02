"""The number as it is shown, what can be done with it, and saving it."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Iterable
from urllib.parse import quote

from havn.engine import account_names
from havn.engine.ai.catalog import lineage_for
from havn.engine.ai.gate import give_away
from havn.engine.ai.spec import QuerySpec, spec_of
from havn.engine.currency import project_currency
from havn.engine.dashboards import forms, look
from havn.engine.dashboards.forms import adds_up, metrics_of
from havn.engine.dashboards import numbered as sorted_names
from havn.engine.dashboards.numbered import is_numbered
from havn.engine.semantic import TIME_GRAINS, load_metrics
from havn.engine.utils import error_place
from havn.engine.wizard import jobs, notes, registry, sessions
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Answer, Ctx, Go, create
from havn.engine.wizard.flows.question import own_names
from havn.engine.wizard.flows.question.asking import (
    change_in_words,
    hidden_in,
    origin_of,
    read_from_tables,
    version_now,
    what_was_chosen,
)
from havn.engine.wizard.flows.question.files import (
    files_of_build,
    files_written,
    keep_locked_months,
    note_uncommitted,
    saved_answer_changed,
    undo_later,
)
from havn.engine.wizard.flows.question.schedule import after_confirm, cron_now, names_of_sources
from havn.engine.wizard.flows.question.shared import (
    MOST_ROWS,
    MOST_STEPS,
    SCHEDULES,
    answer_with_its_question,
    as_answer,
    as_sentence,
    columns_by_relation,
    in_full,
    json_value,
    models_here,
    origin,
    sources_behind,
    user_of,
)
from havn.engine.wizard.flows.question.stays import let_go
from havn.engine.wizard.numbers import (
    left_empty,
    money,
    openings,
    share_of_table,
    shared_time,
    shown_period,
    similar_names,
    small_groups,
    statement,
)
from havn.engine.wizard.numbers.coverage import next_period
from havn.engine.wizard.numbers.figures import day_of
from havn.engine.wizard.plans import definitions, same_figure, splitting
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.saved import answers, shown_on
from havn.engine.wizard.saved.answers import CHECK_FIELDS
from havn.engine.wizard.steps import action, make_step
from havn.engine.wizard.texts import explain, replies

logger = logging.getLogger("havn.wizard")


def table_payload(got: dict, labels: dict[str, str] | None = None, numbered: list[str] | None = None, locale: str = "nb",
                  adds: Iterable[str] = (), units: dict[str, str] | None = None) -> dict:
    """What :func:`.answers.read_rows` returned, as the client gets it; ``labels`` from :func:`.plan.column_labels`.

    A column whose names start with a number for the sorting (``numbered`` are those the plan wrote so) says so. The
    values stay as they are: the rows behind one are found by it. So do accounts and the lines
    of an income statement, which in English come with ``names``.
    ``adds`` are the columns whose rows can be added up, ``units`` the currency of those that hold amounts, and ``whole`` in ``got`` the
    shares of all of them.
    """
    masked, labels = set(got.get("masked") or []), labels or {}
    # A number beside a hidden name that anybody can look the name up by is hidden with it.
    beside = give_away(got["columns"], masked)
    known = {n.lower() for n in numbered or []}
    sorting = {n for i, n in enumerate(got["columns"])
               if str(got["column_types"][i]).upper().startswith(("VARCHAR", "ENUM")) and is_numbered([row[i] for row in got["rows"]], n.lower() in known)}
    # One hidden name tells the rows apart: ``*** 3f9a1c2e``. The others are stars and no more.
    plain = {i for i, n in enumerate(got["columns"]) if n in masked and str(got["column_types"][i]).upper() == "VARCHAR"}
    plain -= {min(plain)} if plain else set()
    plain |= {i for i, n in enumerate(got["columns"]) if n in beside}
    masked |= beside
    few, words = set(got.get("few") or []), got.get("few_text")
    # A sum without what is hidden or left out would be a wrong one.
    summed = {n.lower() for n in adds} - {n.lower() for n in masked} if not few else set()
    whole = got.get("whole") or {}
    english = {
        n: sorted_names.names([row[i] for row in got["rows"]], True, locale, n) if n in sorting else
        {v: f"{name} ({v})" for v, name in account_names.names([row[i] for row in got["rows"]], locale, n).items()}
        for i, n in enumerate(got["columns"])
        if locale == "en" and n not in masked
    }
    return {
        "columns": [{"name": n, "type": t, **({"hidden": True} if n in masked else {}),
                     **({"names": english[n]} if english.get(n) else {}),
                     **({"label": labels[n.lower()]} if n.lower() in labels else {}),
                     **({"numbered": True} if n in sorting else {}),
                     **({"adds": True} if n.lower() in summed else {}),
                     **({"unit": units[n.lower()]} if units and n.lower() in units else {}),
                     **({"total": json_value(whole[n])} if whole.get(n) is not None else {})}
                    for n, t in zip(got["columns"], got["column_types"])],
        "rows": [[words if v is None and at in few else json_value("***" if i in plain and v is not None else v)
                  for i, v in enumerate(row)] for at, row in enumerate(got["rows"])],
        "row_count": got["row_count"],
        "truncated": got["truncated"],
        **({"by": got["by"]} if got.get("by") else {}),
        **({"stops": got["stops"]} if got.get("stops") else {}),
    }


def summed_columns(answer: dict, metrics: dict) -> list[str]:
    """The numbers of ``answer`` whose rows can be added up. A share cannot, and neither can what is owed at the end of each month."""
    if answer.get("balance") and spec_of(answer).grain:
        return []
    return [m for m in metrics_of(answer) if m in metrics and adds_up(answer, metrics, m)]


def _comparison_payload(found: dict, locale: str) -> dict:
    out = {k: json_value(v) for k, v in found.items() if k not in ("parts", "groups", "rest", "spans")}
    out["spans"] = plain_values(found.get("spans"))
    out.update({k: pick(found[k], locale) if found.get(k) else None for k in ("name", "by", "relative_to")})
    # A group's label is a value from the data, and the part that moved it is a text of the plan.
    out["groups"] = [{**{k: json_value(v) for k, v in g.items()}, "label": json_value(account_names.said(g["label"], locale)), "part": pick(g["part"], locale) if g["part"] else None}
                     for g in found.get("groups") or []]
    out["rest"] = {k: json_value(v) for k, v in found["rest"].items()} if found.get("rest") else None
    out["parts"] = [{**{k: json_value(v) for k, v in p.items()}, "label": pick(p["label"], locale)}
                    for p in found["parts"]]
    return out


def plain_values(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: plain_values(v) for k, v in value.items()}
    return [plain_values(v) for v in value] if isinstance(value, (list, tuple)) else json_value(value)


def headline_payload(head: dict, unit: str | None, locale: str, labels: dict[str, str]) -> dict:
    """``labels`` are the answer's words for its columns: a second metric is only told of by name."""
    left_out = ("top", "periods", "comparison", "also", "picture", "span", "previous_span", "held", "held_before", "of", "unfinished", "lead", "budget")
    out = {k: json_value(v) for k, v in head.items() if k not in left_out}
    out.update({k: plain_values(head.get(k)) for k in ("span", "previous_span", "held", "held_before")})
    out["also"] = [{"label": money.named(labels[a["metric"].lower()], a.get("unit")), "value": json_value(a["value"]),
                    "previous": json_value(a["previous"]),
                    "unit": a.get("unit"), "of": a.get("of")}
                   for a in head.get("also") or [] if a["metric"].lower() in labels]
    out["comparison"] = _comparison_payload(head["comparison"], locale) if head.get("comparison") else None
    top = head.get("top")
    out["top"] = {k: json_value(v) for k, v in top.items()} if top else None
    out["periods"] = [[json_value(v) for v in p] for p in head.get("periods") or []]
    out["unit"] = unit
    if out.get("called"):
        out["called"] = money.named(out["called"], unit)
    out.update({k: plain_values(head.get(k)) for k in ("picture", "of", "unfinished", "lead", "budget")})
    return out


def explanation(conn, project_dir, answer: dict, metrics: dict, kept: dict | None, user: dict, locale: str, table: dict,
                head: dict | None) -> dict | None:
    """The kept text about an answer for this reader (:func:`.explain.shown`), next to the rows and figure of the same page."""
    names = [v for row in table["rows"] for v in row if isinstance(v, str)]
    names += [g.get("label") for g in ((head or {}).get("comparison") or {}).get("groups") or []]
    try:
        return explain.shown(conn, answer, metrics, kept, user, project_dir=project_dir, locale=locale, candidates=names)
    except Exception as e:  # noqa: BLE001 - the page has a sentence of its own
        logger.warning("No text about the answer: %s", error_place(e))  # a message can quote a value
        return None


def _answer_table(ctx: Ctx, plan: dict) -> tuple[dict, dict, dict | None]:
    """The answer's rows, its headline figure and the text about them, read as the person asking."""
    from havn.engine.dashboards.reader import Reader

    metrics, _ = load_metrics(ctx.rt.project_dir)
    with ctx.rt.read_cursor() as cur:
        answer = _over(ctx, cur, small_groups.guard(cur, ctx.rt.project_dir, answer_with_its_question(ctx, plan), ctx.user), metrics)
        got = answers.read_answer(cur, answer, metrics, ctx.user, ctx.locale)
        head = answers.headline(cur, answer, metrics, ctx.user, got, ctx.locale, project_dir=ctx.rt.project_dir)
        # What was said of the chart is known to be possible only now that it is there.
        settings, notes = look.settle(
            (answer.get("chart") or {}).get("look"), answer, forms.default_form(answer, metrics),
            pick(plan.get("title"), ctx.locale) or "", ctx.locale, Reader(cur, answer, metrics, ctx.user, locale=ctx.locale))
        left_out = left_empty.said(cur, ctx.rt.project_dir, answer, ctx.user, ctx.locale,
                                   plans.caveat(answer, ctx.locale))
        found = similar_names.in_table(got["columns"], got["rows"], answer["spec"].get("dimensions") or [])
        alike = similar_names.text(found, ctx.locale)
        notes = [*(n for n in (left_out, alike) if n), *notes, *(f"{n}." for n in look.unseen(settings, ctx.locale))]
        head.update(look=settings or None, look_notes=notes)
        labels = plans.column_labels(plan["answer"], ctx.locale)
        got["masked"] = answers.masked_columns(cur, ctx.rt.project_dir, answers.answer_sql(answer, metrics), got["columns"], ctx.user, got["rows"])
        got["whole"] = share_of_table.shares(cur, answer, metrics, ctx.user, QuerySpec.from_dict(answer["spec"]), got)
        got["by"] = share_of_table.subtotals(as_answer(plan), got)
        got["stops"] = statement.stops(answer, got, ctx.locale)
        table, head = table_payload(got, labels, answer.get("numbered"), ctx.locale, summed_columns(answer, metrics),
                                    money.columns(answer, metrics, ctx.locale, ctx.rt.project_dir)), headline_payload(
            head, money.first(answer, metrics, ctx.locale, ctx.rt.project_dir), ctx.locale, labels)
        head["time"] = answer.get("over")
        if apart := shared_time.said(metrics_of(answer), metrics, table, ctx.locale):
            head["look_notes"].append(apart)
        return table, head, explanation(cur, ctx.rt.project_dir, _over(ctx, cur, as_answer(plan), metrics), metrics, ctx.data.get("explanation"),
                                        ctx.user, ctx.locale, table, head)


def text_for_the_step(ctx: Ctx, made: dict) -> dict | None:
    """``made``, the text just written about the answer, as the step shows it to the one who asked."""
    ctx.data["explanation"] = made
    return _answer_table(ctx, ctx.data["plan"])[2]


def _over(ctx: Ctx, conn, answer: dict, metrics: dict) -> dict:
    """``answer`` over the stretch of time it is shown for."""
    from havn.engine.dashboards.windows import workspace_today

    return shown_period.put_on(conn, answer, metrics, ctx.user, ctx.locale, today=workspace_today(ctx.rt.config()))


def result_answer(session) -> dict:
    """The answer a session is showing, before it is confirmed, in the answer file's shape."""
    from havn.engine.wizard import flows

    if session.state != "result":
        raise flows.Conflict(session)
    plan = session.data["plan"]
    return {**answers.from_plan(plan), "models": plans.plan_models(plan)}


def checks_to_show(ctx: Ctx, plan: dict, checks: list[dict]) -> list[dict]:
    answer = {**answers.from_plan(plan), "models": plans.plan_models(plan),
              "sources": plans.source_tables_read(plan)}
    with ctx.rt.read_cursor() as cur:
        return answers.shown_checks(cur, ctx.rt.project_dir, checks, answer, ctx.user, ctx.locale)


def _names(ctx: Ctx, plan: dict, head: dict | None) -> list[dict]:
    """Where a changed number's name still means something else: said to the one who changes it."""
    metrics, _ = load_metrics(ctx.rt.project_dir)
    answer = {**answers.from_plan(plan), "title": plan.get("title"), "models": plans.plan_models(plan), "slug": ctx.data.get("replaces")}
    texts = {n: plans.sql_body(str(f.get("content") or "")) for f in plan.get("files") or [] if (n := plans.model_name(str(f.get("path") or "")))}
    try:
        with ctx.rt.read_cursor() as cur:
            return definitions.elsewhere(cur, ctx.rt.project_dir, answer, metrics, ctx.user, ctx.locale, definitions.period_of(head), texts)
    except Exception:  # noqa: BLE001 - the answer is what the step is for
        logger.warning("The numbers with one name were not compared", exc_info=True)
        return []


def _result_actions(ctx: Ctx) -> list[dict]:
    before = ctx.data.get("before") or {}
    # The same two in the same place every time. A change is kept as a change, and another question is kept beside.
    keep = action("confirm", ctx.t("result.confirm"), "primary")
    wrong = action("wrong", ctx.t("result.wrong"), "secondary")
    if not saved_answer_changed(ctx):
        out = [keep, wrong]
    elif ctx.data.get("apart"):
        out = [keep, wrong, {**action("swap", ctx.t("result.swap"), "quiet"), "skip_values": True}]
    else:
        out = [{**action("swap", ctx.t("result.keep_change"), "primary"), "skip_values": True}, wrong,
               action("confirm", ctx.t("result.both"), "quiet")]
    if (ctx.data.get("twice") or {}).get("another"):
        out.append({**action("read_there", ctx.t("twice.read_there"), "secondary"), "skip_values": True})
    if before and not before.get("saved"):
        out.append({**action("previous", ctx.t("result.previous"), "quiet"), "skip_values": True})
    return out


def _same_figure(ctx: Ctx, value) -> str | None:
    """The title of a saved answer that opens with the same number, counted in another way. What was compared before is not read again."""
    if not same_figure.tells(value):
        ctx.data.pop("compared", None)
        return None
    done = ctx.data.get("compared") or {}
    if done.get("value") != value:
        done = {"value": value, "slugs": [], "title": None}
    fresh = [a for a in answers.list_answers(ctx.rt.project_dir) if a["slug"] not in {*done["slugs"], ctx.data.get("replaces")}]
    if fresh and not done["title"]:
        metrics, _ = load_metrics(ctx.rt.project_dir)
        with ctx.rt.read_cursor() as cur:
            found = same_figure.among(cur, ctx.rt.project_dir, as_answer(ctx.data["plan"]), value, fresh, metrics, ctx.user, ctx.locale)
        done["title"] = pick(found.get("title"), ctx.locale) if found else None
    ctx.data["compared"] = {**done, "slugs": [*done["slugs"], *(a["slug"] for a in fresh)]}
    return done["title"]


def result_step(ctx: Ctx) -> dict:
    if taking := ctx.data.get("taking"):
        # Cut off while it was put in its place: it is shown as it stands beside what it changes.
        ctx.data.update(taking["beside"])
    plan = ctx.data["plan"]
    table, head, text = _answer_table(ctx, plan)
    checks = [{k: c[k] for k in CHECK_FIELDS if k in c} for c in checks_to_show(ctx, plan, ctx.data.get("checks") or [])]
    saved = saved_answer_changed(ctx)
    names = _names(ctx, plan, head) if saved else []
    ctx.data["same_name"] = _also_to_change(names, ctx.data.get("replaces"))
    there = ctx.data.get("twice") or {}
    same = _same_figure(ctx, head.get("value")) if not there else None
    if same:
        there = {"said": ctx.t("twice.same", where=ctx.t("twice.answer", title=same))}
    already = [there["said"]] if there and not there.get("another") else []
    return make_step(
        "result", "result", ctx.t("result.title"),
        # Another number for the same thing is for the reader to know of. That the number is there already is a detail.
        body=there["said"] if there.get("another") else None,
        props={
            "answer": {"title": pick(plan.get("title"), ctx.locale), "summary": plans.summary_of(plan, ctx.locale) or "",
                       "caveat": " ".join(filter(None, [plans.caveat(plan["answer"], ctx.locale), *head.pop("look_notes")])) or None,
                       "steps": plans.real_steps(pick(plan.get("steps"), ctx.locale)),
                       "sources": plans.source_tables_read(plan),
                       "read_from": read_from_tables(ctx, plan),
                       "assumptions": [*(pick(plan.get("assumptions"), ctx.locale) or []), *splitting.said(plan["answer"], ctx.locale),
                                       *already],
                       "choices": what_was_chosen(ctx), "origin": origin_of(ctx),
                       "put_right": answers.put_right(ctx.data.get("put_right"), ctx.locale, figures=not hidden_in(ctx, plan) and any("detail" in c for c in checks))},
            "time": head.pop("time", None),
            "headline": head,
            "explanation": text,
            "writing": bool(ctx.data.get("writing")),
            "table": table,
            "chart": (plan.get("answer") or {}).get("chart"),
            "checks": checks,
            "against": answers.checked_against(ctx.rt.project_dir, answers.from_plan(plan), checks,
                                               sources_behind(ctx, columns_by_relation(ctx)), ctx.locale),
            "names": names,
            "drill": bool((plan.get("drill") or {}).get("sql")),
            "drill_params": list((plan.get("drill") or {}).get("params") or []),
            "opens": answers.opens(answers.from_plan(plan)),
            "reply": _said_back(ctx, table),
            "noted": notes.shown(ctx.rt.project_dir, ctx.user, ctx.data.get("noted")),
        },
        actions=_result_actions(ctx),
        free_text={"enabled": True, "placeholder": ctx.t("result.placeholder")},
        error=ctx.data.pop("notice", None),
    )


def result_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "previous" and ctx.data.get("before"):
        now, before = version_now(ctx), ctx.data["before"]
        ctx.data.update(before, before=now)
        return Go("result")
    if answer.action == "read_there" and (there := ctx.data.get("twice")):
        # The answer that is shown stands until the new one is there.
        ctx.data.setdefault("clarifications", []).append({"question": there["told"], "answer": ctx.t("twice.read")})
        ctx.data.update(read_from=there["table"], mode="build")
        return Go("planning")
    if answer.action == "swap" and (saved := saved_answer_changed(ctx)):
        return _swap_asked(ctx, answer, saved)
    if answer.action in ("confirm", "replace"):
        return swap_handle(ctx, answer)
    if answer.values.get("redraw"):
        # Something it shows was decided outside it, such as the currency.
        return Go("result")
    if not answer.text:
        return Go("result", error=ctx.t("result.needs_text"))
    picked = answer.values.get("time")
    if (time := picked if picked in shown_period.WINDOWS else None) and ctx.data["plan"]["answer"].get("window"):
        ctx.data["plan"]["answer"]["window"] = time
        ctx.data.pop("objection", None)
        return Go("result")
    if answer.values.get("change"):
        return change_in_words(ctx, answer.text)
    if answer.values.get("look"):
        ctx.data["objection"] = answer.text
        sessions.save(ctx.rt.project_dir, ctx.session)
        return Go("@session", session=create(ctx.rt, "new_question", ctx.user, ctx.locale, source=ctx.session.id))
    ctx.data.update(objection=answer.text, told=None)
    return Go("telling")


def _swap_asked(ctx: Ctx, answer: Answer, saved: dict) -> Go:
    """A change that nobody else sees is saved as it was asked for. What others look at is asked about first."""
    if ctx.data.get("apart") or _seen(ctx, saved) != "":
        return Go("swap")
    return swap_handle(ctx, replace(answer, action="replace"))


def telling_step(ctx: Ctx) -> dict:
    return make_step("telling", "progress", ctx.t("telling.title"), props={"tasks": []})


def telling_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("tell", "running")
    plan, (metrics, _) = ctx.data["plan"], load_metrics(ctx.rt.project_dir)
    with ctx.rt.read_cursor() as cur:
        answer = _over(ctx, cur, small_groups.guard(cur, ctx.rt.project_dir, answer_with_its_question(ctx, plan), ctx.user), metrics)
    if replies.wants_a_change(ctx, handle, plan, ctx.data["objection"]):
        return change_in_words(ctx, ctx.data["objection"]).state
    ctx.data["told"] = replies.words(ctx, handle, {**answer, **{k: plan[k] for k in ("title", "summary", "steps", "assumptions") if k in plan}},
                                     metrics, ctx.data["objection"])
    handle.task("tell", "done")
    return "result"


def _said_back(ctx: Ctx, table: dict) -> dict | None:
    """The reply that stands over the answer, to what was last written about it."""
    if not ctx.data.get("objection"):
        return None
    return replies.for_reader(ctx.data.get("told"), [v for r in table["rows"] for v in r if isinstance(v, str)],
                              ctx.locale)


def _in_one(answer: dict, start: str | None, end: str | None) -> dict:
    """``answer`` as one figure of the time from ``start`` until ``end``, and not one for each month or year."""
    spec = spec_of(answer)
    whole = replace(spec, grain=None, start=start, end=end, order_by=[o for o in spec.order_by if o.field != spec.grain])
    kept = {k: v for k, v in answer.items() if k not in ("period", "comparison", "window")}
    return {**kept, "spec": whole.to_dict()}


def _over_the_same(both: list[dict], head_of) -> list[dict]:
    """The two answers over the same time when one has other steps than the other, or none when that cannot be said.

    The last quarter is not what the year has become: "show it per quarter" is held against that year as a whole.
    """
    grains = [spec_of(a).grain for a in both]
    if grains[0] == grains[1]:
        return both
    if any(a.get("balance") for a in both):
        return []
    longest = max(both, key=lambda a: TIME_GRAINS.index(g) if (g := spec_of(a).grain) else len(TIME_GRAINS))
    spec = spec_of(longest)
    start, end = spec.start, spec.end
    if spec.grain:
        if (day := day_of(head_of(longest)["period"])) is None:
            return []
        start, end = day.isoformat(), next_period(day, spec.grain).isoformat()
    return [_in_one(a, start, end) for a in both]


def _compared(ctx: Ctx) -> list[dict]:
    """What a change does to the figures: ``[{"name", "before", "after"}]``, those of the page first. Empty when the two answers are of different things."""
    metrics, _ = load_metrics(ctx.rt.project_dir)
    currency = project_currency(ctx.rt.project_dir)

    def shown(cur, plan: dict) -> dict:
        answer = small_groups.guard(cur, ctx.rt.project_dir, answer_with_its_question(ctx, plan), ctx.user)
        return _over(ctx, cur, answer, metrics)

    def headline_of(cur, answer: dict) -> tuple[dict, dict]:
        got = answers.read_answer(cur, answer, metrics, ctx.user, ctx.locale)
        return got, answers.headline(cur, answer, metrics, ctx.user, got, ctx.locale, project_dir=ctx.rt.project_dir)

    def read(cur, answer: dict) -> tuple[list[dict] | None, str | None]:
        got, head = headline_of(cur, answer)
        if head["opening"]:
            every = answers.opening_of(cur, answer, metrics, ctx.user, got, head, ctx.locale, ctx.rt.project_dir, count=len(got["rows"]))
            return [*head["opening"]["rows"], *(every or {}).get("rows", [])], None
        unit = money.units(answer, metrics, ctx.locale, currency).get(head["metric"])
        known = head["value"] is not None and not head["impossible"]
        return None, openings.amount(head["value"], unit, ctx.locale) if known else None

    with ctx.rt.read_cursor() as cur:
        both = [shown(cur, p) for p in (ctx.data["before"]["plan"], ctx.data["plan"])]
        both = _over_the_same(both, lambda a: headline_of(cur, a)[1])
        if not both:
            return []
        (was, one), (now, other) = (read(cur, a) for a in both)
    if was is not None and now is not None:
        after = {r["label"]: r["text"] for r in now}
        return [{"name": k, "before": v, "after": after[k]} for k, v in {r["label"]: r["text"] for r in was}.items() if k in after and after[k] != v]
    if was is None and now is None and one and other and one != other:
        return [{"name": pick(both[1].get("title"), ctx.locale), "before": one, "after": other}]
    return []


def moves(ctx: Ctx) -> bool:
    """Whether what was built changes figures the user has in front of them, so that it is theirs to say yes to."""
    if not ctx.data.get("before") or ctx.data.get("mode") != "change" or ctx.data.get("apart"):
        return False
    try:
        return bool(_compared(ctx))
    except Exception as e:  # noqa: BLE001 - the answer itself says what it is
        logger.warning("A changed answer was not held against the one before it: %s", error_place(e))
        return False


def proposal_step(ctx: Ctx) -> dict:
    rows, before = _compared(ctx), ctx.data["before"]
    steps = {k: [str(s) for s in pick(p.get("steps"), ctx.locale) or []] for k, p in (("was", before["plan"]), ("now", ctx.data["plan"]))}
    what = [as_sentence(ctx.data["changed_so"])] if ctx.data.get("changed_so") else [s for s in steps["now"] if s not in steps["was"]][:MOST_STEPS]
    asked = next(reversed(ctx.data.get("feedback") or []), None)
    more = len(rows) - MOST_ROWS
    return make_step(
        "proposal", "proposal", ctx.t("proposal.title"),
        props={"asked": asked, "what": what, "rows": rows[:MOST_ROWS], "more": ctx.t("proposal.more", count=more) if more > 0 else None,
               "back": f"/simple/a/{ctx.data['replaces']}" if before.get("saved") else None},
        actions=[action("use", ctx.t("proposal.use"), "primary"), {**action("keep", ctx.t("proposal.keep"), "secondary"), "skip_values": True}],
    )


def proposal_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "keep":
        undo_later(ctx, ctx.data.get("build"))
        ctx.data.update(ctx.data["before"], built=True, before=None, change=None)
    return Go("result")


def _seen(ctx: Ctx, saved: dict) -> str | None:
    """Where the answer ``saved`` is shown, in words: "" for nowhere, and None when that could not be read."""
    try:
        with ctx.rt.read_cursor() as cur:
            return shown_on.said(shown_on.places(cur, saved["slug"], ctx.user), ctx.locale)
    except Exception:  # noqa: BLE001 - it is asked all the same
        logger.warning("Where answer %s is shown could not be read", saved["slug"], exc_info=True)
        return None


def swap_step(ctx: Ctx) -> dict:
    """Which answer goes, by the name it has now, and who sees it."""
    saved = saved_answer_changed(ctx)
    if saved is None:
        return result_step(ctx)
    seen = _seen(ctx, saved)
    change = not ctx.data.get("apart")
    return make_step(
        "swap", "message", ctx.t("swap.title", title=pick(saved.get("title"), ctx.locale)),
        props={"tone": "info", "text": " ".join(filter(None, [ctx.t("swap.text"), ctx.t("swap.nobody") if seen == "" else seen]))},
        actions=[action("confirm", ctx.t("swap.keep_both"), "secondary" if change else "primary"),
                 action("replace", ctx.t("swap.yes"), "primary" if change else "secondary"),
                 action("to_answer", ctx.t("swap.back"), "quiet")],
    )


def swap_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action not in ("confirm", "replace"):
        return Go("result")
    if answer.action == "confirm" and (told := ctx.data.get("compared")) and not told["title"] and (title := _same_figure(ctx, told["value"])):
        # Somebody else saved it while this one was being looked at.
        ctx.data["notice"] = ctx.t("twice.just_saved", title=title)
        return Go("result")
    replace = answer.action == "replace"
    if ctx.data.get("taking") or own_names.to_take(ctx, replace):
        ctx.data["replacing"] = replace
        return Go("placing")
    confirm_answer(ctx, replace=replace)
    return Go(after_confirm(ctx))


def confirm_answer(ctx: Ctx, *, replace: bool = False) -> None:
    """Save the answer: as a new one, or in the place of the one it changes, which dashboards and reports then follow."""
    note_uncommitted(ctx)
    plan = ctx.data["plan"]
    models = models_here(ctx)
    sources: set[str] = set()
    for gold in plans.gold_models(plan):
        sources |= set(lineage_for(gold, models)["sources"])
    from_playbook = ctx.data.get("plan_source") == "playbook"
    replaced = saved_answer_changed(ctx) if replace else None
    if not replaced:
        plan["title"] = answers.own_title(ctx.rt.project_dir, plan.get("title"))
    built_files = [] if ctx.data.get("saved") else sorted(files_of_build(ctx.data.get("build") or {}))
    slug = answers.write_answer(
        ctx.rt.project_dir, plan,
        origin=origin(ctx),
        user=user_of(ctx), session_id=ctx.session.id,
        change_set_id=(ctx.data.get("build") or {}).get("cs"),
        models=plans.plan_models(plan), sources=sorted(sources),
        goal=in_full(ctx), clarifications=list(ctx.data.get("clarifications") or []), replaces=replaced,
        put_right=ctx.data.get("put_right"),
    )
    with ctx.rt.read_cursor() as cur:
        built = answers.built_at(cur, plans.plan_models(plan))
    answers.save_checks(ctx.rt.project_dir, slug, ctx.data.get("checks") or [], built=built)
    answers.update_answer(ctx.rt.project_dir, slug, question=in_full(ctx) or None)
    keep_locked_months(ctx)
    if ctx.data.get("explanation"):
        answers.save_explanation(ctx.rt.project_dir, slug, ctx.data["explanation"])
    if not from_playbook:
        # The answer is saved by now. A registry that cannot be written must not
        # stop the user, and a retry would save the answer twice.
        try:
            portable = registry.with_models_it_reads(plan, models, ctx.rt.project_dir)
            registry.write_candidate(ctx.rt.project_dir, portable, goal=in_full(ctx), locale=ctx.locale,
                                     session_id=ctx.session.id, columns=columns_by_relation(ctx))
        except Exception:  # noqa: BLE001
            logger.warning("No registry candidate for answer %s", slug, exc_info=True)
    let_go(ctx, ctx.data.get("before"), undo_later)
    # The way shared costs are divided here is the company's from now on.
    kept = splitting.keep(ctx.rt.project_dir, plan["answer"], ctx.locale)
    ctx.data["files"] = [f"simple/answers/{slug}.yml", *built_files, *(["simple/rules.yml"] if kept else [])]
    ctx.data.update({"answer_slug": slug, "sources": sorted(sources), "build": None, "before": None, "built": False,
                     "confirmed": True, "job": (replaced or {}).get("job")})


def _asks(slug: str, text: str) -> str:
    return f"/simple/a/{quote(slug)}?ask={quote(text)}"


def _also_to_change(names: list[dict], own: str | None) -> dict | None:
    """The first saved answer with the same name and another calculation."""
    return next(({"slug": i["slug"], "title": i["title"]} for n in names for i in [*n["items"], *n.get("also", [])] if i["slug"] != own), None)


def question_done_step(ctx: Ctx) -> dict:
    from havn.engine.wizard.meetings.meeting_schedule import scheduler_runs

    slug = ctx.data.get("answer_slug")
    known, cron = cron_now(ctx)
    with ctx.rt.read_cursor() as cur:
        asleep = known != "manual" and not scheduler_runs(cur)
    often = ctx.t(next((key for sid, key, _ in SCHEDULES if sid == known), "schedule.as_is"))
    fed_by = names_of_sources(ctx)
    text = (ctx.t("question_done.often_set" if asleep else "question_done.often", sources=fed_by, often=often[:1].lower() + often[1:]) if fed_by
            else ctx.t("question_done.often_own", often=often[:1].lower() + often[1:]))
    return make_step(
        "question_done", "message", ctx.t("question_done.title"),
        props={"tone": "success", "text": f"{ctx.t('question_done.text')} {text}", "files": files_written(ctx), "asleep": asleep,
               "show": ctx.rt.config().sharing.public_links and {"about": slug, "title": pick((ctx.data.get("plan") or {}).get("title"), ctx.locale) or ""}},
        actions=[
            action("open", ctx.t("question_done.open"), "primary", href=f"/simple/a/{slug}"),
            *([action("too", ctx.t("question_done.too", title=other["title"]), "secondary", href=_asks(other["slug"], ctx.data.get("change")))]
              if (other := ctx.data.get("same_name")) and ctx.data.get("change") and slug == ctx.data.get("replaces") else []),
            action("another", ctx.t("question_done.another"), "quiet", href="/simple?ask"),
            action("often", ctx.t("question_done.change_often"), "quiet"),
        ],
    )


def question_done_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "often":
        ctx.data["reschedule"] = True
        return Go("schedule")
    return Go("@session", session=flows.create(ctx.rt, "new_question", ctx.user, ctx.locale))
