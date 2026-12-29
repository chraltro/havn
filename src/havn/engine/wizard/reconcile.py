"""Reconciliation: prove a built answer against its own rows and an independent source.

R1 ``answer_runs``: the answer query returns rows, and no metric is empty on
every one of them: a model that looks for data the source does not hold
still builds.
``within_bounds``: the first metric is inside ``answer.range``, when the plan
states one. A number outside it is a nonsense answer that the other checks
can miss, because a control repeats the same formula. It fails when the
number as a whole or most rows are outside; a few rows are a warning that
names them.
``empty_part``: no part of the formula is zero over all the data. Such a part
is one the data does not hold, and the number then says nothing (a gross
margin of 100 % in books without a cost of goods). Present only when it fails,
or when the user has said that the zero is right.
R2 ``drill_sums_match``: for the largest rows, a seeded sample of the rest
and as many more as there is time for, the drill query's rows add up to the number shown.
R3 one check per control: the metric's grand total equals a number read
straight from a bronze or landing table, so a join that repeats rows is
caught even when the model's own rows agree with themselves. Where the source
has a date, each period is compared too (:mod:`.by_period`): a control over
all the months says nothing about the one a person reads.

A control may check one part of the number instead (``of``, an aggregate over
the metric's gold model). ``parts`` then puts the controls' own values into
the metric's formula and compares the result with the number shown.
``comparison`` does the same for the parts that explain a change between two periods.
``sources`` says whether every source the number is calculated from has a
control that agrees, and names the ones that do not. ``same_time`` is there
only as a warning: one part of the calculation has a year written in and
another follows the newest one, so they will part when the year is over.
``due_day`` is too: a bill counts as overdue on its own due date, in the model
and in the control alike, so that no sum shows it. Each of the plan's
``links`` gets a check of how many rows found a partner in the other source.

R2 and R3 are about the first metric, the one the answer's figure shows. Any
other metric gets a warning that says it was not checked.

These queries run as the system on a read cursor. Their numbers are shown to
the person who asked; only check ids, statuses and scrubbed summaries may go
back to a model.
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from havn.engine.rounding import rounded
from havn.engine.wizard import as_it_stood, by_period, due_dates

if TYPE_CHECKING:
    from havn.engine.wizard.parts import SourceMap

TOLERANCE = Decimal("0.005")
TOP_ROWS = 5
SAMPLE_ROWS = 20
#: How long the rows after those are recomputed for. The check says how many it came to.
DRILL_S = 2.0
LOCALES = ("nb", "en")
#: The share of rows, and of the amount on them, that must find a partner in the other source. A few
#: orders without a customer are normal in real books; more than one in fifty changes what a number says.
LINK_SHARE = Decimal("0.98")
#: How far a control that need not match to the cent may be off, as a share of the control. Beyond it the two are
#: not the same number.
FAR_OFF = Decimal("0.25")
#: The check a repair may not answer: the data gives an impossible number.
BOUNDS_CHECK = "within_bounds"
#: The check that asks the user what to show instead, when a repair does not find the missing part.
EMPTY_CHECK = "empty_part"
NAMED_ROWS = 3


def values(conn, sql: str, params: dict | None = None) -> list[tuple]:
    """Rows havn reads for itself, as the system: to compare or to count. No value goes from here to a model, and to a
    page only what the reader may see there anyway."""
    return (conn.execute(sql, params) if params else conn.execute(sql)).fetchall()


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return None


def _aggregate(values: list, how: str) -> Decimal | None:
    nums = [d for d in (_dec(v) for v in values) if d is not None]
    if how == "count":
        return Decimal(len(values))
    if not nums:
        return None
    if how == "sum":
        return sum(nums, Decimal(0))
    if how == "avg":
        return sum(nums, Decimal(0)) / len(nums)
    if how == "min":
        return min(nums)
    if how == "max":
        return max(nums)
    return None


def drill_value(columns: list[str], rows: list, drill: dict) -> Decimal | None:
    """The number the drill's rows give, or None when they give none.

    A ratio is ``scale * sum(measure_column) / sum(denominator_column)``, and
    is None when the denominator adds up to zero.
    """
    at = {c.lower(): i for i, c in enumerate(columns)}
    measure = [r[at[str(drill["measure_column"]).lower()]] for r in rows]
    if drill["aggregate"] != "ratio":
        return _aggregate(measure, str(drill["aggregate"]))
    above = _aggregate(measure, "sum")
    below = _aggregate([r[at[str(drill["denominator_column"]).lower()]] for r in rows], "sum")
    if above is None or not below:
        return None
    return Decimal(str(drill.get("scale") or 1)) * above / below


def _below_zero(columns: list[str], rows: list, drill: dict) -> bool:
    at = columns.index(str(drill["denominator_column"]).lower())
    return (_aggregate([r[at] for r in rows], "sum") or 0) < 0


def _same(a: Decimal | None, b: Decimal | None) -> bool:
    if a is None or b is None:
        return (a or Decimal(0)) == (b or Decimal(0)) or abs((a or Decimal(0)) - (b or Decimal(0))) <= TOLERANCE
    return abs(a - b) <= TOLERANCE


def _rounding(a: Decimal | None, b: Decimal | None) -> bool:
    """Whether two large amounts differ by less than one: 32 øre of eleven million is lines rounded one by one, and nothing is missing."""
    return a is not None and b is not None and not _same(a, b) and abs(a - b) < 1 and abs(a - b) <= abs(b) / 1_000_000


def _fmt(value: Decimal | None, locale: str) -> str:
    if value is None:
        return "null"
    # A count has no decimals to show; an amount keeps its two even when they are zero.
    whole = value.as_tuple().exponent == 0
    text = f"{value:,}" if whole else f"{rounded(value, 2):,}"
    if locale == "nb":
        text = text.replace(",", "\u00a0").replace(".", ",").replace("-", "\u2212")
    return text


def _check(cid: str, label: str | dict, status: str, detail: str | dict, summary: str | None = None, **extra) -> dict:
    """``detail`` is for the person (it may hold numbers and names); ``summary``
    is what a repair call may see, and holds neither."""
    if summary is None:
        summary = detail["en"] if isinstance(detail, dict) else detail
    out = {"id": cid, "label": label, "status": status, "detail": detail, "summary": summary}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def _stopped(cid: str, label: str | dict, error: Exception) -> dict:
    """A check whose query failed: what happened for the person, and the database's own words for a repair."""
    from havn.engine.ai.gate import scrub_text

    gone = re.search(r"Table with name (\S+) does not exist", str(error))
    return _check(cid, label, "fail", _t("check.no_table", name=gone[1]) if gone else _t("check.stopped"),
                  scrub_text(f"{type(error).__name__}: {error}", []))


def answer_sql(plan: dict, metrics: dict) -> str:
    from havn.engine.ai.spec import QuerySpec, compile_spec

    return compile_spec(QuerySpec.from_dict(plan["answer"]["spec"]), metrics)


def reconcile(conn, plan: dict, metrics: dict, *, seed: str, locale: str | None = None,
              sources: SourceMap | None = None) -> list[dict]:
    """Every check of a built plan, in order. Without ``sources``, what comes from where is not checked.

    Without a ``locale`` every text is ``{nb, en}``: checks are stored, and
    read later by someone who may use the other language.
    """
    checks = _reconcile(as_it_stood.through(conn), plan, metrics, seed, sources)
    return checks if locale is None else in_locale(checks, locale)


def in_locale(checks: list[dict], locale: str) -> list[dict]:
    from havn.engine.wizard.copy import pick

    return [{k: pick(v, locale) for k, v in c.items()} for c in checks]


def _t(key: str, **fmt) -> dict[str, str]:
    from havn.engine.wizard.copy import pick, t

    return {lo: t(key, lo, **{k: pick(v, lo) for k, v in fmt.items()}) for lo in LOCALES}


def _f(value: Decimal | None) -> dict[str, str]:
    return {lo: _fmt(value, lo) for lo in LOCALES}


def _reconcile(conn, plan: dict, metrics: dict, seed: str, sources: SourceMap | None) -> list[dict]:
    from havn.engine.ai.spec import QuerySpec
    from havn.engine.wizard.fixed_dates import of_another_time, out_of_step
    from havn.engine.wizard.plan import column_labels

    named = {lo: column_labels(plan["answer"], lo) for lo in LOCALES}
    checks: list[dict] = []
    spec = QuerySpec.from_dict(plan["answer"]["spec"])
    metric_name = spec.metrics[0]

    controls = plan.get("controls") or []

    # R1
    try:
        cur = conn.execute(answer_sql(plan, metrics))
        columns = [d[0] for d in cur.description]
        rows = cur.fetchall()
    except Exception as e:  # noqa: BLE001 - the summary is scrubbed below
        checks.append(_stopped("answer_runs", _t("check.answer_runs"), e))
        return checks
    if not rows:
        checks.append(_check("answer_runs", _t("check.answer_runs"), "fail", _t("check.empty"),
                             "the answer query returned no rows"))
        return checks
    at = {c.lower(): i for i, c in enumerate(columns)}
    empty = [m for m in spec.metrics if all(r[at[m.lower()]] is None for r in rows)]
    if empty:
        names = {lo: ", ".join(named[lo].get(m.lower(), m) for m in empty) for lo in LOCALES}
        checks.append(_check(
            "answer_runs", _t("check.answer_runs"), "fail", _t("check.empty_column", name=names),
            f"{', '.join(empty)} is null on every row: the tables do not hold what it is calculated from. Leave it out "
            "of the answer, and say in assumptions what the data does not hold"))
        if metric_name in empty:
            checks += _empty_check(conn, metrics[metric_name], controls, [], named, plan)
        return checks
    checks.append(_check("answer_runs", _t("check.answer_runs"), "pass",
                         _t("check.rows", rows=len(rows))))

    if (outside := _bounds_check(conn, columns, rows, plan["answer"], metrics[metric_name], spec, named)) is not None:
        checks.append(outside)

    if comparison := plan["answer"].get("comparison"):
        checks.append(_comparison_check(conn, plan["answer"], metrics))

    if plan.get("files"):
        # While the answer is made. One that is saved is shown without those percentages.
        for name in spec.metrics:
            if name in metrics and (said := _share_of_a_loss(conn, metrics[name], list(spec.dimensions))):
                checks.append(_check(f"share_{name}", {lo: named[lo].get(name.lower(), name) for lo in LOCALES}, "fail", _t("check.share_of_a_loss"), said))

    # R2
    drill = plan.get("drill") or {}
    label = _t("check.drill_sums_match")
    if drill.get("aggregate") in (None, "none"):
        checks.append(_check("drill_sums_match", label, "warn", _t("check.not_row_by_row")))
    else:
        from havn.engine.wizard.compare import by_its_weeks, periods

        always = {str(d) for d in periods(by_its_weeks(plan["answer"], metrics)["comparison"], spec.grain)} if comparison else set()
        checks.append(_drill_check(conn, columns, rows, spec, metric_name, drill, seed, label, always))

    # R3
    #: The value of each control that agrees with the answer, by its place in the plan.
    agreed: dict[int, Decimal | None] = {}
    #: The same number for each period, where the control could be divided into them.
    by: dict[int, dict | None] = {}
    #: The metric each control is about.
    owner: list[str] = []
    other_time = of_another_time(plan, sources.queries) if sources is not None else set()
    for i, control in enumerate(controls):
        cid = f"control_{control.get('id')}"
        clabel = control.get("label") or str(control.get("id"))
        owner.append(_speaks_for(control, spec, metrics))
        strict = bool(control.get("strict"))
        try:
            metric = metrics[owner[i]]
            part = replace(metric, measure=control["of"]) if control.get("of") else metric
            if control.get("newest"):
                # A level such as a balance has no total over the periods; the newest one stands for it.
                first = max(rows, key=lambda r: str(r[at[str(spec.grain).lower()]]))
                total = _dec(first[at[metric.name.lower()]])
            else:
                total = _total(conn, part)
            cur = conn.execute(str(control["sql"]))
            names = [d[0].lower() for d in cur.description]
            got = cur.fetchall()
            if names != ["value"] or len(got) != 1:
                raise ValueError("a control must return one row with one column named value")
            value = _dec(got[0][0])
        except Exception as e:  # noqa: BLE001
            checks.append(_stopped(cid, clabel, e))
            continue
        diff = (total or Decimal(0)) - (value or Decimal(0))
        rounded = _rounding(total, value)
        if rounded or _same(total, value):
            agreed[i] = value
            close = (lambda a, b: _same(a, b) or a is not None and b is not None and abs(a - b) < 1) if rounded else _same
            by[i] = None if control.get("newest") else by_period.of_control(conn, str(control["sql"]), part, spec.grain, close)
            apart = bool(by[i] and by[i]["differs"])
            checks.append(_check(cid, clabel, "warn" if apart else "pass",
                                 _t("check.rounding", difference=_f(abs(diff)), left=_f(total), right=_f(value)) if rounded
                                 else _together(value, rows, at, spec, control, plan["answer"], metric.name),
                                 "the total agrees with the control, but single periods do not: a date is not the same in both" if apart else None,
                                 left=_f(total), right=_f(value), difference=_f(diff), periods=None if rounded and not apart else by[i]))
        else:
            apart = str(control.get("id")) in other_time
            if apart and not plan.get("files"):
                # An answer that was made with such a control says nothing by it, rather than that a right number is wrong.
                continue
            far = abs(diff) > FAR_OFF * abs(value or Decimal(0))
            checks.append(_check(cid, clabel, "fail" if strict or far or apart else "warn",
                                 _t("check.warn_both", difference=_f(diff), left=_f(total), right=_f(value)),
                                 f"{'the part ' + str(control['of']) if control.get('of') else 'the metric'}"
                                 f"'s grand total differs from control {control.get('id')}"
                                 + (", which is not of the time the answer is of: it takes every date, or what is left on a bill today. Work it out for "
                                    "the same date, compare with what the ledger says of that date, or control another part of the "
                                    "number instead" if apart else "")
                                 + (" by more than a quarter of it: they do not measure the same, or the data lacks some of "
                                    "the postings the number needs; answer with cannot when it does" if far else ""),
                                 left=_f(total), right=_f(value), difference=_f(diff)))
    divided = _split_check(conn, plan["answer"], metrics)
    checks += divided
    if divided and divided[0]["status"] == "pass":
        # Every part of the shared costs was worked out from the books, so their sum is checked wherever it is a part of a number.
        for control in _parts_of_shared_costs(plan["answer"], spec.metrics, metrics):
            agreed[len(controls)] = _total(conn, metrics[plan["answer"]["drop"]["carries"]])
            controls, owner = [*controls, control], [*owner, control["metric"]]
    # What is said of the first number rests on its own controls.
    mine = [i for i, name in enumerate(owner) if name == metric_name]
    own, own_agreed = [controls[i] for i in mine], {n: agreed[i] for n, i in enumerate(mine) if i in agreed}
    checks += _empty_check(conn, metrics[metric_name], own, [r[at[metric_name.lower()]] for r in rows], named,
                           plan)
    if any(c.get("of") for c in own):
        checks += _parts_check(conn, metrics[metric_name], own, own_agreed, named, [by.get(i) for i in mine])
    if sources is not None and out_of_step(plan, sources.queries):
        checks.append(_check("same_time", _t("check.same_time"), "warn", _t("check.out_of_step")))
    if sources is not None and due_dates.problems(plan, sources.queries):
        checks.append(_check("due_day", _t("check.due_day"), "warn", _t("check.due_day_early")))
    if sources is not None:
        checks += _sources_check(metrics[metric_name], own, own_agreed, sources)
    for i, link in enumerate(plan.get("links") or []):
        sides = [sources.source_of.get(str(link[s]).lower()) if sources else None for s in ("left", "right")]
        if sides[0] is None or sides[0] != sides[1]:
            checks.append(_link_check(conn, i, link, sources))
    for extra in spec.metrics[1:]:
        label = {lo: named[lo].get(extra.lower(), extra) for lo in LOCALES}
        if extra == (plan["answer"].get("drop") or {}).get("carries") and divided and divided[0]["status"] == "pass":
            checks.append(_check(f"metric_{extra}", label, "pass", divided[0]["detail"]))
            continue
        found = _extra_check(conn, columns, rows, spec, extra, metrics, drill, controls, owner, agreed, seed, label, by, named)
        shown = [r[at[extra.lower()]] for r in rows] if extra.lower() in at else []
        # A ready question says where 0 is an ordinary number, such as nothing overdue between 31 and 60 days.
        ordinary = any(owner[i] == extra and controls[i].get("may_be_zero") for i in agreed)
        if found["status"] != "fail" and not ordinary and _is_nothing(conn, metrics[extra], shown):
            found = _check(found["id"], label, "warn", _t("check.zero_everywhere"))
        checks.append(found)
    return checks


def _together(value: Decimal | None, rows: list, at: dict[str, int], spec, control: dict, answer: dict, metric: str) -> dict[str, str]:
    """What a control that agrees says when its number is of all the periods together."""
    if control.get("newest") or not spec.grain or spec.grain.lower() not in at:
        return _t("check.control_pass", value=_f(value))
    days = {r[at[spec.grain.lower()]] for r in rows} - {None}
    if len(days) < 2:
        return _t("check.control_pass", value=_f(value))
    unit = {lo: _t(f"check.unit.{spec.grain}")[lo] for lo in LOCALES}
    if answer.get("balance"):
        # What stood on the account each month added up is an amount nobody has.
        return _t("check.control_balances", all=len(days), unit=unit)
    return _t("check.control_together", value=_f(value), all=len(days), unit=unit)


def _split_check(conn, answer: dict, metrics: dict) -> list[dict]:
    """Whether every product carries its own part of each month's shared costs, worked out again from the books."""
    from havn.engine.wizard import splitting

    label = _t("check.split")
    try:
        found = splitting.measure(lambda sql: conn.execute(sql).fetchall(), answer, metrics)
    except Exception as e:  # noqa: BLE001
        return [_stopped("split", label, e)]
    if found is None:
        return []
    if found["off"]:
        return [_check("split", label, "fail", _t("check.split_off", off=found["off"], rows=found["rows"]),
                       "the shared costs are not divided the one way there is: per product and month, the metric in answer.drop.carries must be "
                       "SUM(sales) * rate of that month, with the rate from shared_costs.rate, 0 in a month without one, and never scaled "
                       "up so that the products carry all of the costs")]
    return [_check("split", label, "pass", _t("check.split_pass", rows=found["rows"]))]


def _parts_of_shared_costs(answer: dict, names: list[str], metrics: dict) -> list[dict]:
    """A control for each metric that the divided costs are a part of, as a plan would write it."""
    from havn.engine.wizard import rules, splitting
    from havn.engine.wizard.parts import cover

    carries = metrics[answer["drop"]["carries"]]
    sql = splitting.rate(rules.ranges(answer["drop"]["split"]["accounts"]) or [])
    out = []
    for name in names:
        found = cover(metrics[name].measure, [carries.measure]) if metrics[name].model.lower() == carries.model.lower() else None
        if found and found.used:
            out.append({"id": "split", "label": _t("check.split"), "sql": sql, "strict": True, "metric": name,
                        "of": None if name == carries.name else carries.measure})
    return out


def _comparison_check(conn, answer: dict, metrics: dict) -> dict:
    """Whether both periods have a number, and the parts named for the change give it in each of them."""
    from havn.engine.wizard import compare

    label = _t("check.comparison")
    try:
        found = compare.read(answer, metrics, lambda sql: conn.execute(sql).fetchall())
        by = answer["comparison"].get("by")
    except Exception as e:  # noqa: BLE001
        return _stopped("comparison", label, e)
    if found["missing"]:
        return _check("comparison", label, "fail", _t("check.comparison_missing"),
                      "the answer has no number for answer.comparison.period or for the period it is compared with")
    if found["uneven"]:
        return _check("comparison", label, "warn", _t("check.comparison_uneven"))
    if not found["parts"] or (by and not found["groups"]):
        return _check("comparison", label, "fail", _t("check.comparison_differs"),
                      "scale * numerators / denominators over answer.comparison.parts does not give the metric in both periods, "
                      "or the groups of answer.comparison.by do not add up to it")
    return _check("comparison", label, "pass",
                  _t("check.comparison_pass", left=_f(found["previous"]), right=_f(found["value"]), change=_f(found["change"])))


def _total(conn, metric) -> Decimal | None:
    from havn.engine.semantic import compile_metric

    return _dec(conn.execute(compile_metric(metric)).fetchone()[0])


def _share_of_a_loss(conn, metric, dims: list[str]) -> str | None:
    """What is wrong with a percentage that is shown for rows whose whole is below zero, for the builder to put right.

    A credit note with no cost would have the best margin of all.
    """
    from havn.engine.wizard.parts import share_of

    of = share_of(metric.measure)
    if of is None or not dims:
        return None
    by = ", ".join(f'"{d}"' for d in dims)
    try:
        whole = _dec(conn.execute(f"SELECT {of} FROM {metric.model}").fetchone()[0])
        rows = [_dec(r[0]) for r in conn.execute(f"SELECT {of} FROM {metric.model} GROUP BY {by} HAVING ({metric.measure}) IS NOT NULL").fetchall()]
    except Exception:  # noqa: BLE001 - a formula of another kind; the other checks speak for it
        return None
    odd = sum(1 for v in rows if v is not None and whole and v * whole < 0)
    if not odd:
        return None
    return (f"{metric.name} is a percentage of {of}, which is below zero in {odd} of {len(rows)} rows, such as credit notes: they would show "
            f"as a good margin. Divide by CASE WHEN {of} {'>' if whole > 0 else '<'} 0 THEN {of} END, so that those rows have none")


def _is_zero(value: Decimal | None) -> bool:
    return value is None or abs(value) <= TOLERANCE


def _empty_check(conn, metric, controls: list[dict], shown: list, named: dict, plan: dict) -> list[dict]:
    """A failed check when a part of the formula is zero or missing over all the data, else nothing.

    A part that is zero in some periods is ordinary, so only the grand total
    counts. A ratio that is 0 or the whole on every row says the same thing
    when the missing part is hidden inside a column.
    """
    from havn.engine.wizard.parts import aggregates, columns_in, expression, is_ratio

    tree = expression(metric.measure)
    if tree is None:
        return []
    labels: dict[Any, dict] = {}
    for c in controls:
        part = expression(str(c["of"])) if c.get("of") else None
        if part is not None and part != tree:
            labels[part] = c.get("label") or str(c.get("id"))
    found = aggregates(tree)
    for part in found if len(found) > 1 else []:
        if part not in labels:
            words = {lo: ", ".join(named[lo].get(c, c.replace("_", " ")) for c in columns_in(part)) for lo in LOCALES}
            labels[part] = {lo: w or metric.name for lo, w in words.items()}
    detail = summary = None
    for part, label in labels.items():
        text = part.sql(dialect="duckdb")
        if _is_zero(_total(conn, replace(metric, measure=text))):
            detail = _t("check.part_is_zero", name=label)
            summary = f"{text} is 0 or null over all the data"
            break
    else:
        values = {v.quantize(Decimal("0.0001")) for v in (_dec(s) for s in shown) if v is not None}
        if is_ratio(tree) and len(shown) >= 3 and len(values) == 1 and abs(next(iter(values))) in (0, 1, 100):
            detail = _t("check.always_same", name={lo: named[lo].get(metric.name.lower(), metric.name) for lo in LOCALES},
                        value=_f(rounded(next(iter(values)))), rows=len(shown))
            summary = "the metric has the same value, 0 or the whole, on every row"
    if detail is None:
        return []
    return [_check(EMPTY_CHECK, _t("check.empty_part"), "warn" if plan.get("accepts_zero") else "fail", detail,
                   f"{summary}: the number says nothing. When the data does not hold that part, answer with cannot; "
                   "when a filter or a join of yours leaves it out, correct that")]


def _speaks_for(control: dict, spec, metrics: dict) -> str:
    """The metric a control is about: the one it names, else the first whose formula holds the part it names."""
    from havn.engine.wizard.parts import aggregates, expression

    if named := next((m for m in spec.metrics if m.lower() == str(control.get("metric") or "").lower()), None):
        return named
    part = expression(str(control["of"])) if control.get("of") else None
    for name in spec.metrics if part is not None else []:
        tree = expression(metrics[name].measure)
        if tree is not None and (part == tree or part in aggregates(tree)):
            return name
    return spec.metrics[0]


def _is_nothing(conn, metric, shown: list) -> bool:
    """Whether a number is 0 on every row and over all the data."""
    return bool(shown) and all(_is_zero(_dec(v)) for v in shown) and _is_zero(_total(conn, metric))


def _slack(measure: str) -> Decimal:
    """How far a number shown may be from the exact one: half of its last decimal when the metric rounds."""
    from sqlglot import exp

    from havn.engine.wizard.parts import expression

    tree = expression(measure)
    if not isinstance(tree, exp.Round):
        return TOLERANCE
    digits = tree.args.get("decimals")
    try:
        return TOLERANCE + Decimal(5).scaleb(-1 - int(digits.name if digits is not None else 0))
    except ValueError:
        return TOLERANCE


def _written_out(conn, metric, parts: list[str]) -> str | None:
    """The formula of ``metric`` with each column its model has worked out from the columns of ``parts`` written as they are.

    ``SUM(result)`` is ``(SUM(sales) - SUM(cost))`` when that is so on every row of the model as it is now, and in the whole.
    None when there is no such column.
    """
    from sqlglot import exp

    from havn.engine.wizard import made_of
    from havn.engine.wizard.behind import MOST_ADDED
    from havn.engine.wizard.parts import cover, expression

    def column(tree: Any) -> str | None:
        return tree.this.name if isinstance(tree, exp.Sum) and isinstance(tree.this, exp.Column) else None

    tree = expression(metric.measure)
    known = list(dict.fromkeys(c for p in parts if (c := column(expression(p)))))
    missing = list(dict.fromkeys(c for one in cover(metric.measure, parts).left if (c := column(one))))
    if tree is None or len(known) < 2 or not missing:
        return None
    listed = ", ".join(f'"{c}"' for c in [*known, *missing])
    rows = conn.execute(f"SELECT {listed} FROM {metric.model} LIMIT {MOST_ADDED + 1}").fetchall()
    if len(rows) > MOST_ADDED:
        return None
    instead = {}
    for n, name in enumerate(missing):
        if signs := made_of.signs([[r[j] for j in range(len(known))] for r in rows], [r[len(known) + n] for r in rows]):
            instead[name] = expression("(" + " ".join(f"{'+' if s > 0 else '-'} SUM({known[j]})" for j, s in signs).removeprefix("+ ") + ")")
    if not instead:
        return None
    out = tree.transform(lambda node: exp.Paren(this=instead[column(node)].copy()) if column(node) in instead else node)
    written = replace(metric, measure=out.sql(dialect="duckdb"))
    was, now = _total(conn, metric), _total(conn, written)
    return written.measure if (was is None) == (now is None) and (was is None or abs(was - now) <= _slack(metric.measure)) else None


def _extra_check(conn, columns, rows, spec, extra: str, metrics: dict, drill: dict, controls: list[dict], owner: list[str],
                 agreed: dict, seed: str, label, by: dict[int, dict | None], named: dict) -> dict:
    """Whether a further number in the table is right: as a whole from the source, and row by row.

    The whole is the metric's formula over the controls that agree, those of
    the first number included. The rows are recomputed as ``drill.also``
    says. Only both together make it a checked number.
    """
    from havn.engine.wizard.parts import columns_in, cover, expression

    metric, cid = metrics[extra], f"metric_{extra}"
    unchecked = _check(cid, label, "warn", _t("check.not_checked"))
    whole = next((i for i in agreed if owner[i] == extra and not controls[i].get("of")), None)
    known = [whole] if whole is not None else [i for i in agreed if metrics[owner[i]].model.lower() == metric.model.lower()]
    parts = [str(controls[i].get("of") or metrics[owner[i]].measure) for i in known]
    found = cover(metric.measure, parts)
    if found is not None and found.left and (written := _written_out(conn, metric, parts)):
        found = cover(written, parts)
    if found is None or not found.used:
        return unchecked
    if found.left:
        def names(trees: list) -> dict[str, str]:
            columns = list(dict.fromkeys(c for tree in trees for c in columns_in(tree)))
            return {lo: ", ".join(named[lo].get(c, c.replace("_", " ")).lower() if n else named[lo].get(c, c.replace("_", " ").capitalize())
                                  for n, c in enumerate(columns)) for lo in LOCALES}

        checked = [expression(parts[n]) for n in sorted(found.used)]
        return _check(cid, label, "warn", _t("check.partly", checked=names(checked), left=names(found.left)))
    got = _dec(conn.execute(found.sql({n: agreed[i] for n, i in enumerate(known)})).fetchone()[0])
    slack = _slack(metric.measure)
    shown = got if whole is not None else _total(conn, metric)
    if (got is None) != (shown is None) or (got is not None and abs(got - shown) > slack):
        return _check(cid, label, "fail", _t("check.warn_both", difference=_f((shown or Decimal(0)) - (got or Decimal(0))),
                                             left=_f(shown), right=_f(got)),
                      f"the formula of {extra} over the controlled parts does not give its grand total")
    what = _t("check.in_newest" if whole is not None and controls[whole].get("newest") else "check.in_all")
    value = _t("check.no_value") if shown is None else _f(shown)
    how = next((a for a in drill.get("also") or [] if str(a.get("metric")).lower() == extra.lower()), None)
    if how is None:
        return _check(cid, label, "warn", _t("check.extra_whole", value=value, what=what))
    each = _drill_check(conn, columns, rows, spec, extra, {**drill, "denominator_column": None, "scale": None,
                                                     **{k: v for k, v in how.items() if v is not None}}, seed,
                        label, set(), slack=slack)
    if each["status"] != "pass":
        return {**each, "id": cid}
    used = sorted(found.used)
    periods = by.get(whole) if whole is not None else by_period.from_parts(
        [by.get(known[n]) for n in used],
        lambda values: _dec(conn.execute(found.sql(dict(zip(used, values)))).fetchone()[0]))
    return _check(cid, label, "pass", _t("check.extra_pass", value=value, what=what, rows=each["detail"]),
                  periods={**periods, "tail": each["detail"]} if periods and not periods["differs"] else None)


def _parts_check(conn, metric, controls: list[dict], agreed: dict, named: dict, by: list[dict | None]) -> list[dict]:
    """Whether the metric's formula over the controlled parts gives the number shown.

    The formula is computed from the controls' values, not from the answer's,
    so what stands here rests on the sources alone.
    """
    from havn.engine.wizard.parts import columns_in, cover

    if len(agreed) < len(controls):
        # The part that differs says so on its own line; the formula over the rest proves nothing.
        return []
    label = _t("check.parts")
    found = cover(metric.measure, [str(c.get("of") or metric.measure) for c in controls])
    if found is None or not found.used:
        return [_check("parts", label, "warn", _t("check.parts_unused"))]
    if found.left:
        columns = list(dict.fromkeys(c for tree in found.left for c in columns_in(tree)))
        names = {lo: ", ".join(named[lo].get(c, c.replace("_", " ")) for c in columns) or metric.name for lo in LOCALES}
        return [_check("parts", label, "warn", _t("check.parts_left", name=names))]
    got, shown = _dec(conn.execute(found.sql(agreed)).fetchone()[0]), _total(conn, metric)
    if _same(got, shown) and (got is None) == (shown is None):
        each = by_period.from_parts(by, lambda values: _dec(conn.execute(found.sql(dict(enumerate(values)))).fetchone()[0]))
        return [_check("parts", label, "pass", _t("check.parts_pass", value=_f(got)), periods=each)]
    return [_check("parts", label, "fail", _t("check.warn_both", difference=_f((shown or Decimal(0)) - (got or Decimal(0))),
                                              left=_f(shown), right=_f(got)),
                   "the metric's formula over the controlled parts does not give the metric's grand total")]


def _sources_check(metric, controls: list[dict], agreed: dict, sources: SourceMap) -> list[dict]:
    """Whether every source the number is calculated from has a control that agrees; nothing for a single source."""
    from havn.engine.wizard.parts import aggregates, cover, expression
    from havn.engine.wizard.plan import table_refs

    tree, model = expression(metric.measure), metric.model.lower()
    if tree is None:
        return []
    needed = {s for part in aggregates(tree) for s in sources.of_expression(model, part)}
    if len(needed) < 2:
        return []
    found = cover(metric.measure, [str(c.get("of") or metric.measure) for c in controls])
    covered: set[str] = set()
    for i in (found.used if found else set()) & set(agreed):
        part = expression(str(controls[i].get("of") or metric.measure))
        reads = {sources.source_of.get(t) for t in table_refs(str(controls[i]["sql"]))[0]}
        covered |= reads & sources.of_expression(model, part)
    missing = sorted(needed - covered)

    def names(of: list[str]) -> dict[str, str]:
        return {lo: ", ".join(sources.name(s, lo) for s in of) for lo in LOCALES}

    if missing:
        return [_check("sources", _t("check.sources"), "warn", _t("check.sources_missing", name=names(missing)))]
    return [_check("sources", _t("check.sources"), "pass", _t("check.sources_all", name=names(sorted(needed))))]


def _link_key(column: str, steps: list[str]) -> str:
    from havn.engine.wizard.plan import LINK_PERIODS
    from havn.engine.wizard.warehouse import _q

    if steps and steps[0] in LINK_PERIODS:
        return f"CAST(date_trunc('{steps[0]}', TRY_CAST({_q(column)} AS TIMESTAMP)) AS VARCHAR)"
    key = f"CAST({_q(column)} AS VARCHAR)"
    for step in ("trim", "lower"):
        if step in steps:
            key = f"{step}({key})"
    return f"nullif({key}, '')"


def _matched(conn, side: str, other: str, link: dict) -> tuple[int, int, Decimal | None, Decimal]:
    """Rows of ``side``, those with a partner in ``other``, the amount on the rest, and the matched share of it all."""
    from havn.engine.wizard.warehouse import _q

    steps = list(link.get("normalise") or [])
    amount = link.get(f"{side}_amount")
    tables = {s: ".".join(_q(p) for p in str(link[s]).lower().split(".", 1)) for s in (side, other)}
    rows, found, lost, lost_size, size = conn.execute(
        f"WITH mine AS (SELECT {_link_key(link[side + '_column'], steps)} AS k, "
        f"TRY_CAST(({amount or 'NULL'}) AS DECIMAL(38, 2)) AS a FROM {tables[side]}), "
        f"theirs AS (SELECT DISTINCT {_link_key(link[other + '_column'], steps)} AS k FROM {tables[other]}) "
        "SELECT count(*), count(t.k), sum(m.a) FILTER (WHERE t.k IS NULL), "
        "sum(abs(m.a)) FILTER (WHERE t.k IS NULL), sum(abs(m.a)) FROM mine m LEFT JOIN theirs t ON t.k = m.k").fetchone()
    share = 1 - (_dec(lost_size) or Decimal(0)) / _dec(size) if size else Decimal(1)
    return rows, found, (_dec(lost) or Decimal(0)) if amount else None, share


def _link_check(conn, i: int, link: dict, sources: SourceMap | None) -> dict:
    """How many of the left table's rows found a partner in the right one, and the other way round.

    Only the left side is held to :data:`LINK_SHARE`: every order should have a
    customer, but a customer without an order is no error.
    """
    from havn.engine.wizard.copy import pick

    def name(table: str, locale: str) -> str:
        key = sources.source_of.get(table.lower()) if sources else None
        return sources.name(key, locale) if sources and key else table.split(".", 1)[-1]

    label = _t("check.link", left={lo: name(link["left"], lo) for lo in LOCALES},
               right={lo: name(link["right"], lo) for lo in LOCALES})
    try:
        rows, found, lost, share = _matched(conn, "left", "right", link)
        others, other_found, other_lost, _ = _matched(conn, "right", "left", link)
    except Exception as e:  # noqa: BLE001
        return _stopped(f"link_{i + 1}", label, e)
    share = min(share, Decimal(found) / rows if rows else Decimal(0))
    number = {k: _f(Decimal(v)) for k, v in {"rows": rows, "found": found, "others": others, "back": other_found}.items()}
    parts = [_t("check.link_found", all=number["rows"], found=number["found"],
                rows={lo: pick(link.get("rows"), lo) for lo in LOCALES},
                finds={lo: pick(link.get("finds"), lo) for lo in LOCALES})]
    if lost:
        parts.append(_t("check.link_lost", value=_f(lost)))
    parts.append(_t("check.link_back", found=number["back"], all=number["others"]))
    if other_lost:
        parts.append(_t("check.link_lost", value=_f(other_lost)))
    status = "fail" if not found else "pass" if share >= LINK_SHARE else "warn"
    missing = {"missing": rows - found} if status == "pass" and found < rows else {}
    return _check(f"link_{i + 1}", label, status, {lo: " ".join(p[lo] for p in parts) for lo in LOCALES},
                  f"{found} of {rows} rows of {link['left']} have a partner in {link['right']} on the link's columns", **missing)


def out_of_bounds(value: Any, answer: dict) -> bool:
    """Whether ``value`` is a number the answer's range says cannot be."""
    from havn.engine.wizard.plan import bounds

    low, high = bounds(answer)
    v = _dec(value)
    return v is not None and ((low is not None and v < low - TOLERANCE) or (high is not None and v > high + TOLERANCE))


def mostly_outside(values: list, answer: dict) -> bool:
    """Whether more than half of the rows hold a number that cannot be."""
    held = [v for v in values if v is not None]
    return 2 * sum(out_of_bounds(v, answer) for v in held) > len(held)


def _whole(conn, metric, spec, answer: dict) -> Decimal | None:
    """The number shown large: the grand total, or with periods that of the newest or the one asked about."""
    from havn.engine.semantic import compile_metric
    from havn.engine.wizard.compare import by_its_weeks, periods
    from havn.engine.wizard.warehouse import _q

    if not spec.grain:
        return _total(conn, metric)
    where = (f"WHERE CAST({_q(spec.grain)} AS DATE) = DATE '{periods(by_its_weeks(answer, {metric.name: metric})['comparison'], spec.grain)[0]}'"
             if answer.get("comparison") else "")
    row = conn.execute(f"SELECT * FROM ({compile_metric(metric, grain=spec.grain)}) AS q {where} "
                       f"ORDER BY {_q(spec.grain)} DESC NULLS LAST LIMIT 1").fetchone()
    return _dec(row[-1]) if row else None


def _bounds_check(conn, columns: list[str], rows: list, answer: dict, metric, spec, named: dict) -> dict | None:
    from havn.engine.wizard.plan import bounds, unit

    low, high = bounds(answer)
    names = [c.lower() for c in columns]
    if (low is None and high is None) or metric.name.lower() not in names:
        return None
    at = names.index(metric.name.lower())
    label = _t("check.within_bounds")
    outside = [r for r in rows if out_of_bounds(r[at], answer)]
    whole = _whole(conn, metric, spec, answer)
    whole_outside = out_of_bounds(whole, answer)

    def distance(v: Decimal) -> Decimal:
        return low - v if low is not None and v < low else v - high

    if whole_outside or mostly_outside([r[at] for r in rows], answer):
        # The value furthest out says it most clearly.
        worst = whole if whole_outside else max((_dec(r[at]) for r in outside), key=distance)
        under = low is not None and worst < low
        name = {lo: named[lo].get(metric.name.lower(), metric.name) for lo in LOCALES}
        return _check(BOUNDS_CHECK, label, "fail",
                      _t("check.too_low" if under else "check.too_high", name=name, value=_f(worst),
                         limit=_f(low if under else high)),
                      "the first metric as a whole, or most of its rows, is outside answer.range; correct the calculation "
                      "if another failure explains it, and never clamp, filter or hide the value")
    if outside:
        outside.sort(key=lambda r: distance(_dec(r[at])), reverse=True)
        under = low is not None and _dec(outside[0][at]) < low
        keys = [i for i, n in enumerate(names) if n in {str(k).lower() for k in (*spec.dimensions, spec.grain) if k}]

        def measured(value: Decimal, locale: str) -> str:
            u = unit(answer, locale) or ""
            return _fmt(value, locale) + (u if u == "%" and locale == "en" else f" {u}" if u else "")

        which = {}
        for lo in LOCALES:
            text = ", ".join(" ".join([*(str(r[i])[:80] for i in keys), measured(_dec(r[at]), lo)])
                             for r in outside[:NAMED_ROWS])
            more = len(outside) - NAMED_ROWS
            which[lo] = _t("check.and_more", which=text, count=more)[lo] if more > 0 else text
        limit = {lo: measured(low if under else high, lo) for lo in LOCALES}
        return _check(BOUNDS_CHECK, label, "warn",
                      _t("check.some_too_low" if under else "check.some_too_high", count=len(outside), rows=len(rows),
                         limit=limit, which=which, why=_t("check.some_why")),
                      f"{len(outside)} of {len(rows)} rows are outside answer.range")
    if low is not None and high is not None:
        detail = _t("check.between", min=_f(low), max=_f(high))
    else:
        detail = _t("check.no_lower", min=_f(low)) if low is not None else _t("check.no_higher", max=_f(high))
    return _check(BOUNDS_CHECK, label, "pass", detail)


def _place(spec, row, keys: dict[str, int], locale: str) -> str:
    """What one row of an answer is about, as a reader says it: its month and its names."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.figures import say_period

    words = [t("check.no_name", locale) if row[i] is None else (p == "period" and say_period(row[i], spec.grain, locale)) or str(row[i])
             for p, i in keys.items()]
    return ", ".join(words) or t("check.the_whole", locale)


def _drill_check(conn, columns, rows, spec, metric_name, drill, seed, label, always: set[str], *,
                 slack: Decimal = TOLERANCE) -> dict:

    lower = [c.lower() for c in columns]
    if metric_name.lower() not in lower:
        return _check("drill_sums_match", label, "fail", _t("check.drill_no_metric"),
                      "the answer has no column for its metric")
    value_at = lower.index(metric_name.lower())
    params = [str(p) for p in drill.get("params") or []]
    keys = {}
    for p in params:
        col = spec.grain if p == "period" else p
        if not col or col.lower() not in lower:
            return _check("drill_sums_match", label, "fail", _t("check.drill_no_column", name=p),
                          f"drill param {p} has no column in the answer")
        keys[p] = lower.index(col.lower())

    indexed = list(enumerate(rows))
    by_size = sorted(indexed, key=lambda ir: abs(_dec(ir[1][value_at]) or Decimal(0)), reverse=True)
    chosen = by_size[:TOP_ROWS]
    rest = sorted(i for i, _ in by_size[TOP_ROWS:])
    rng = random.Random(seed)
    for i in rng.sample(rest, min(SAMPLE_ROWS, len(rest))):
        chosen.append((i, rows[i]))
    if always:
        # Whatever the sample is, the largest rows of the periods the page compares are in it.
        when = lower.index(spec.grain.lower())
        have = {i for i, _ in chosen}
        chosen += [(i, r) for i, r in by_size if i not in have and str(r[when])[:10] in always][:SAMPLE_ROWS]

    ratio = drill["aggregate"] == "ratio"
    needs = [str(drill["measure_column"]).lower()] + ([str(drill["denominator_column"]).lower()] if ratio else [])
    # The rest of them too, as far as the time goes.
    have, until, tested = {i for i, _ in chosen}, time.monotonic() + DRILL_S, 0
    for at_row, row in [*chosen, *((i, r) for i, r in by_size if i not in have)]:
        if at_row not in have and time.monotonic() > until:
            break
        tested += 1
        bound = {p: row[i] for p, i in keys.items()}
        try:
            cur = conn.execute(str(drill["sql"]), bound) if bound else conn.execute(str(drill["sql"]))
            names = [d[0].lower() for d in cur.description]
            if set(needs) - set(names):
                return _check("drill_sums_match", label, "fail", _t("check.drill_no_measure"),
                              "the drill query does not select its measure column")
            found = cur.fetchall()
            got = drill_value(names, found, drill)
            if ratio and _dec(row[value_at]) is None and _below_zero(names, found, drill):
                # No share of an amount below zero is shown, whatever the rows would give.
                got = None
        except Exception as e:  # noqa: BLE001
            return _stopped("drill_sums_match", label, e)
        shown = _dec(row[value_at])
        # A missing sum is zero; a missing ratio is not.
        if abs((shown or Decimal(0)) - (got or Decimal(0))) > slack or (ratio and (shown is None) != (got is None)):
            where = {lo: _place(spec, row, keys, lo) for lo in LOCALES}
            return _check("drill_sums_match", label, "fail",
                          _t("check.drill_differs", where=where, left=_f(shown), right=_f(got)),
                          "for at least one answer row the drill rows do not add up to the number shown",
                          left=_f(shown), right=_f(got), difference=_f((shown or Decimal(0)) - (got or Decimal(0))))
    return _check("drill_sums_match", label, "pass", _t("check.drill_all", rows=tested) if tested == len(rows)
                  else _t("check.drill_checked", rows=tested, all=len(rows)))


def failures(checks: list[dict]) -> list[dict]:
    """What a repair call may see: id, status and the (already scrubbed) summary."""
    return [{"check": c["id"], "summary": c["summary"]} for c in checks if c["status"] == "fail"]


def read_books(conn, sql: str, params: list | None = None) -> list[tuple]:
    """The ledger and the invoices as they stood on a day, read as the system: totals to hold against each other, never shown as they are."""
    return conn.execute(sql, params or []).fetchall()


class Rewritten:
    """A connection that sends every statement through ``change`` first."""

    def __init__(self, conn, change: Callable[[str], str]) -> None:
        self._conn, self._change = conn, change

    def execute(self, sql: str, *params: Any):
        return self._conn.execute(self._change(sql), *params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)
