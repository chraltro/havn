"""Reconciliation: prove a built answer against its own rows and an independent source.

R1 ``answer_runs``: the answer query returns rows, and no metric is empty on
every one of them: a model that looks for data the source does not hold
still builds.
``within_bounds``: every row of the first metric is inside ``answer.range``,
when the plan states one. A number outside it is a nonsense answer that the
other checks can miss, because a control repeats the same formula.
R2 ``drill_sums_match``: for the largest rows and a seeded sample of the
rest, the drill query's rows add up to the number shown.
R3 one check per control: the metric's grand total equals a number read
straight from a bronze or landing table, so a join that repeats rows is
caught even when the model's own rows agree with themselves.

R2 and R3 are about the first metric, the one the answer's figure shows. Any
other metric gets a warning that says it was not checked.

These queries run as the system on a read cursor. Their numbers are shown to
the person who asked; only check ids, statuses and scrubbed summaries may go
back to a model.
"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Any

TOLERANCE = Decimal("0.005")
TOP_ROWS = 5
SAMPLE_ROWS = 20
LOCALES = ("nb", "en")
#: The check a repair may not answer: the data gives an impossible number.
BOUNDS_CHECK = "within_bounds"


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


def _same(a: Decimal | None, b: Decimal | None) -> bool:
    if a is None or b is None:
        return (a or Decimal(0)) == (b or Decimal(0)) or abs((a or Decimal(0)) - (b or Decimal(0))) <= TOLERANCE
    return abs(a - b) <= TOLERANCE


def _fmt(value: Decimal | None, locale: str) -> str:
    if value is None:
        return "null"
    # A count has no decimals to show; an amount keeps its two even when they are zero.
    whole = value.as_tuple().exponent == 0
    text = f"{value:,}" if whole else f"{value.quantize(Decimal('0.01')):,}"
    if locale == "nb":
        text = text.replace(",", "\u00a0").replace(".", ",")
    return text


def _check(cid: str, label: str | dict, status: str, detail: str | dict, summary: str | None = None, **extra) -> dict:
    """``detail`` is for the person (it may hold numbers and names); ``summary``
    is what a repair call may see, and holds neither."""
    if summary is None:
        summary = detail["en"] if isinstance(detail, dict) else detail
    out = {"id": cid, "label": label, "status": status, "detail": detail, "summary": summary}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def answer_sql(plan: dict, metrics: dict) -> str:
    from havn.engine.ai.spec import QuerySpec, compile_spec

    return compile_spec(QuerySpec.from_dict(plan["answer"]["spec"]), metrics)


def reconcile(conn, plan: dict, metrics: dict, *, seed: str, locale: str | None = None) -> list[dict]:
    """The three kinds of check for a built plan, in order.

    Without a ``locale`` every text is ``{nb, en}``: checks are stored, and
    read later by someone who may use the other language.
    """
    checks = _reconcile(conn, plan, metrics, seed)
    return checks if locale is None else in_locale(checks, locale)


def in_locale(checks: list[dict], locale: str) -> list[dict]:
    from havn.engine.wizard.copy import pick

    return [{k: pick(v, locale) for k, v in c.items()} for c in checks]


def _t(key: str, **fmt) -> dict[str, str]:
    from havn.engine.wizard.copy import pick, t

    return {lo: t(key, lo, **{k: pick(v, lo) for k, v in fmt.items()}) for lo in LOCALES}


def _f(value: Decimal | None) -> dict[str, str]:
    return {lo: _fmt(value, lo) for lo in LOCALES}


def _reconcile(conn, plan: dict, metrics: dict, seed: str) -> list[dict]:
    from havn.engine.ai.gate import scrub_text
    from havn.engine.ai.spec import QuerySpec
    from havn.engine.semantic import compile_metric
    from havn.engine.wizard.plan import column_labels

    named = {lo: column_labels(plan["answer"], lo) for lo in LOCALES}
    checks: list[dict] = []
    spec = QuerySpec.from_dict(plan["answer"]["spec"])
    metric_name = spec.metrics[0]

    # R1
    try:
        cur = conn.execute(answer_sql(plan, metrics))
        columns = [d[0] for d in cur.description]
        rows = cur.fetchall()
    except Exception as e:  # noqa: BLE001 - the summary is scrubbed below
        checks.append(_check("answer_runs", _t("check.answer_runs"), "fail",
                             scrub_text(f"{type(e).__name__}: {e}", [])))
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
        return checks
    checks.append(_check("answer_runs", _t("check.answer_runs"), "pass",
                         _t("check.rows", rows=len(rows))))

    if (outside := _bounds_check(rows, at.get(metric_name.lower()), plan["answer"], named, metric_name)) is not None:
        checks.append(outside)

    # R2
    drill = plan.get("drill") or {}
    label = _t("check.drill_sums_match")
    if drill.get("aggregate") in (None, "none"):
        checks.append(_check("drill_sums_match", label, "warn", _t("check.not_row_by_row")))
    else:
        checks.append(_drill_check(conn, columns, rows, spec, metric_name, drill, seed, label))

    # R3
    try:
        (total,) = conn.execute(compile_metric(metrics[metric_name])).fetchone()
        total = _dec(total)
    except Exception as e:  # noqa: BLE001
        total = None
        total_error = scrub_text(f"{type(e).__name__}: {e}", [])
    else:
        total_error = None
    for control in plan.get("controls") or []:
        cid = f"control_{control.get('id')}"
        clabel = control.get("label") or str(control.get("id"))
        strict = bool(control.get("strict"))
        if total_error:
            checks.append(_check(cid, clabel, "fail", total_error))
            continue
        try:
            cur = conn.execute(str(control["sql"]))
            names = [d[0].lower() for d in cur.description]
            got = cur.fetchall()
            if names != ["value"] or len(got) != 1:
                raise ValueError("a control must return one row with one column named value")
            value = _dec(got[0][0])
        except Exception as e:  # noqa: BLE001
            checks.append(_check(cid, clabel, "fail", scrub_text(f"{type(e).__name__}: {e}", [])))
            continue
        diff = (total or Decimal(0)) - (value or Decimal(0))
        if _same(total, value):
            checks.append(_check(cid, clabel, "pass", _t("check.control_pass", value=_f(value)),
                                 left=_f(total), right=_f(value), difference=_f(diff)))
        else:
            checks.append(_check(cid, clabel, "fail" if strict else "warn",
                                 _t("check.warn_both", difference=_f(diff), left=_f(total), right=_f(value)),
                                 f"the metric's grand total differs from control {control.get('id')}",
                                 left=_f(total), right=_f(value), difference=_f(diff)))
    for extra in spec.metrics[1:]:
        checks.append(_check(f"metric_{extra}", {lo: named[lo].get(extra.lower(), extra) for lo in LOCALES}, "warn",
                             _t("check.not_checked")))
    return checks


def out_of_bounds(value: Any, answer: dict) -> bool:
    """Whether ``value`` is a number the answer's range says cannot be."""
    from havn.engine.wizard.plan import bounds

    low, high = bounds(answer)
    v = _dec(value)
    return v is not None and ((low is not None and v < low - TOLERANCE) or (high is not None and v > high + TOLERANCE))


def _bounds_check(rows: list, at: int | None, answer: dict, named: dict, metric: str) -> dict | None:
    from havn.engine.wizard.plan import bounds

    low, high = bounds(answer)
    if (low is None and high is None) or at is None:
        return None
    label = _t("check.within_bounds")
    outside = [_dec(r[at]) for r in rows if out_of_bounds(r[at], answer)]
    if outside:
        # The value furthest out says it most clearly.
        worst = max(outside, key=lambda v: (low - v) if low is not None and v < low else (v - high))
        under = low is not None and worst < low
        name = {lo: named[lo].get(metric.lower(), metric) for lo in LOCALES}
        return _check(BOUNDS_CHECK, label, "fail",
                      _t("check.too_low" if under else "check.too_high", name=name, value=_f(worst),
                         limit=_f(low if under else high)),
                      "the first metric leaves answer.range on at least one row; correct the calculation if another "
                      "failure explains it, and never clamp, filter or hide the value")
    if low is not None and high is not None:
        detail = _t("check.between", min=_f(low), max=_f(high))
    else:
        detail = _t("check.no_lower", min=_f(low)) if low is not None else _t("check.no_higher", max=_f(high))
    return _check(BOUNDS_CHECK, label, "pass", detail)


def _drill_check(conn, columns, rows, spec, metric_name, drill, seed, label) -> dict:
    from havn.engine.ai.gate import scrub_text

    lower = [c.lower() for c in columns]
    if metric_name.lower() not in lower:
        return _check("drill_sums_match", label, "fail", "the answer has no column for its metric")
    value_at = lower.index(metric_name.lower())
    params = [str(p) for p in drill.get("params") or []]
    keys = {}
    for p in params:
        col = spec.grain if p == "period" else p
        if not col or col.lower() not in lower:
            return _check("drill_sums_match", label, "fail", f"drill param {p} has no column in the answer")
        keys[p] = lower.index(col.lower())

    indexed = list(enumerate(rows))
    by_size = sorted(indexed, key=lambda ir: abs(_dec(ir[1][value_at]) or Decimal(0)), reverse=True)
    chosen = by_size[:TOP_ROWS]
    rest = sorted(i for i, _ in by_size[TOP_ROWS:])
    rng = random.Random(seed)
    for i in rng.sample(rest, min(SAMPLE_ROWS, len(rest))):
        chosen.append((i, rows[i]))

    ratio = drill["aggregate"] == "ratio"
    needs = [str(drill["measure_column"]).lower()] + ([str(drill["denominator_column"]).lower()] if ratio else [])
    for _, row in chosen:
        bound = {p: row[i] for p, i in keys.items()}
        try:
            cur = conn.execute(str(drill["sql"]), bound) if bound else conn.execute(str(drill["sql"]))
            names = [d[0].lower() for d in cur.description]
            if set(needs) - set(names):
                return _check("drill_sums_match", label, "fail", "the drill query does not select its measure column")
            got = drill_value(names, cur.fetchall(), drill)
        except Exception as e:  # noqa: BLE001
            return _check("drill_sums_match", label, "fail", scrub_text(f"{type(e).__name__}: {e}", []))
        shown = _dec(row[value_at])
        # A missing sum is zero; a missing ratio is not.
        if not _same(shown, got) or (ratio and (shown is None) != (got is None)):
            where = ", ".join(f"{p}={row[i]}" for p, i in keys.items())
            return _check("drill_sums_match", label, "fail",
                          _t("check.drill_differs", where=where, left=_f(shown), right=_f(got)),
                          "for at least one answer row the drill rows do not add up to the number shown",
                          left=_f(shown), right=_f(got), difference=_f((shown or Decimal(0)) - (got or Decimal(0))))
    return _check("drill_sums_match", label, "pass", _t("check.drill_checked", rows=len(chosen)))


def failures(checks: list[dict]) -> list[dict]:
    """What a repair call may see: id, status and the (already scrubbed) summary."""
    return [{"check": c["id"], "summary": c["summary"]} for c in checks if c["status"] == "fail"]
