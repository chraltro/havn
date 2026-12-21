"""Reconciliation: prove a built answer against its own rows and an independent source.

R1 ``answer_runs``: the answer query returns rows, and no metric is empty on
every one of them: a model that looks for data the source does not hold
still builds.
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


def _check(cid: str, label: str, status: str, detail: str, summary: str | None = None, **extra) -> dict:
    """``detail`` is for the person (it may hold numbers and names); ``summary``
    is what a repair call may see, and holds neither."""
    out = {"id": cid, "label": label, "status": status, "detail": detail,
           "summary": summary if summary is not None else detail}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def answer_sql(plan: dict, metrics: dict) -> str:
    from havn.engine.ai.spec import QuerySpec, compile_spec

    return compile_spec(QuerySpec.from_dict(plan["answer"]["spec"]), metrics)


def reconcile(conn, plan: dict, metrics: dict, *, seed: str, locale: str) -> list[dict]:
    """The three kinds of check for a built plan, in order."""
    from havn.engine.ai.gate import scrub_text
    from havn.engine.ai.spec import QuerySpec
    from havn.engine.semantic import compile_metric
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.plan import column_labels

    labels = column_labels(plan["answer"], locale)
    checks: list[dict] = []
    spec = QuerySpec.from_dict(plan["answer"]["spec"])
    metric_name = spec.metrics[0]

    # R1
    try:
        cur = conn.execute(answer_sql(plan, metrics))
        columns = [d[0] for d in cur.description]
        rows = cur.fetchall()
    except Exception as e:  # noqa: BLE001 - the summary is scrubbed below
        checks.append(_check("answer_runs", t("check.answer_runs", locale), "fail",
                             scrub_text(f"{type(e).__name__}: {e}", [])))
        return checks
    if not rows:
        checks.append(_check("answer_runs", t("check.answer_runs", locale), "fail", t("check.empty", locale),
                             "the answer query returned no rows"))
        return checks
    at = {c.lower(): i for i, c in enumerate(columns)}
    empty = [m for m in spec.metrics if all(r[at[m.lower()]] is None for r in rows)]
    if empty:
        named = ", ".join(labels.get(m.lower(), m) for m in empty)
        checks.append(_check(
            "answer_runs", t("check.answer_runs", locale), "fail", t("check.empty_column", locale, name=named),
            f"{', '.join(empty)} is null on every row: the tables do not hold what it is calculated from. Leave it out "
            "of the answer, and say in assumptions what the data does not hold"))
        return checks
    checks.append(_check("answer_runs", t("check.answer_runs", locale), "pass",
                         t("check.rows", locale, rows=len(rows))))

    # R2
    drill = plan.get("drill") or {}
    label = t("check.drill_sums_match", locale)
    if drill.get("aggregate") == "none":
        checks.append(_check("drill_sums_match", label, "warn", t("check.not_row_by_row", locale)))
    else:
        checks.append(_drill_check(conn, columns, rows, spec, metric_name, drill, seed, label, locale))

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
        clabel = pick(control.get("label"), locale) or str(control.get("id"))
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
            checks.append(_check(cid, clabel, "pass", t("check.control_pass", locale, value=_fmt(value, locale)),
                                 left=_fmt(total, locale), right=_fmt(value, locale), difference=_fmt(diff, locale)))
        else:
            checks.append(_check(cid, clabel, "fail" if strict else "warn",
                                 t("check.warn", locale, difference=_fmt(diff, locale))
                                 + " " + t("check.both", locale, left=_fmt(total, locale), right=_fmt(value, locale)),
                                 f"the metric's grand total differs from control {control.get('id')}",
                                 left=_fmt(total, locale), right=_fmt(value, locale), difference=_fmt(diff, locale)))
    for extra in spec.metrics[1:]:
        checks.append(_check(f"metric_{extra}", labels.get(extra.lower(), extra), "warn",
                             t("check.not_checked", locale)))
    return checks


def _drill_check(conn, columns, rows, spec, metric_name, drill, seed, label, locale) -> dict:
    from havn.engine.ai.gate import scrub_text
    from havn.engine.wizard.copy import t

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

    measure = str(drill["measure_column"]).lower()
    how = str(drill["aggregate"])
    for _, row in chosen:
        bound = {p: row[i] for p, i in keys.items()}
        try:
            cur = conn.execute(str(drill["sql"]), bound) if bound else conn.execute(str(drill["sql"]))
            names = [d[0].lower() for d in cur.description]
            if measure not in names:
                return _check("drill_sums_match", label, "fail", "the drill query does not select its measure column")
            at = names.index(measure)
            got = _aggregate([r[at] for r in cur.fetchall()], how)
        except Exception as e:  # noqa: BLE001
            return _check("drill_sums_match", label, "fail", scrub_text(f"{type(e).__name__}: {e}", []))
        shown = _dec(row[value_at])
        if not _same(shown, got):
            where = ", ".join(f"{p}={row[i]}" for p, i in keys.items())
            return _check("drill_sums_match", label, "fail",
                          t("check.drill_differs", locale, where=where, left=_fmt(shown, locale), right=_fmt(got, locale)),
                          "for at least one answer row the drill rows do not add up to the number shown",
                          left=_fmt(shown, locale), right=_fmt(got, locale), difference=_fmt((shown or Decimal(0)) - (got or Decimal(0)), locale))
    return _check("drill_sums_match", label, "pass", t("check.drill_checked", locale, rows=len(chosen)))


def failures(checks: list[dict]) -> list[dict]:
    """What a repair call may see: id, status and the (already scrubbed) summary."""
    return [{"check": c["id"], "summary": c["summary"]} for c in checks if c["status"] == "fail"]
