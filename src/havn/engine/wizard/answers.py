"""Answers: what the simple view's first page shows, one YAML file each.

``simple/answers/<slug>.yml`` in the project, plain data written by server
code. Rows are always read as the person looking, through the governed
read path, so masking and row policies apply to the simple view exactly as
they do to ``/api/query``.
"""

from __future__ import annotations

import copy
import logging
import os
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

logger = logging.getLogger("havn.wizard")

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
DRILL_ROW_CAP = 500
RESULT_ROW_CAP = 5000
#: Forms with a line per name, above which one number alone says nothing of what it is.
LISTS = ("bars", "pie", "table")


def answers_dir(project_dir: Path) -> Path:
    return Path(project_dir) / "simple" / "answers"


def valid_slug(slug: str) -> bool:
    return bool(_SLUG_RE.match(slug or ""))


def _path(project_dir: Path, slug: str) -> Path:
    if not valid_slug(slug):
        raise KeyError(slug)
    return answers_dir(project_dir) / f"{slug}.yml"


def free_slug(project_dir: Path, slug: str) -> str:
    base = slug if valid_slug(slug) else "answer"
    candidate, n = base, 1
    while _path(project_dir, candidate).exists():
        n += 1
        candidate = f"{base[:74]}-{n}"
    return candidate


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, path)
    _parsed.pop(str(path), None)


def write_file(project_dir: Path, slug: str, data: dict) -> None:
    """Write ``data`` as the answer file ``slug``, whole."""
    _write(_path(project_dir, slug), data)


def from_plan(plan: dict) -> dict:
    """What an answer file keeps of its plan's calculation: the inverse of :func:`as_plan`."""
    from havn.engine.wizard.plan import ANSWER_EXTRAS

    from havn.engine.dashboards.numbered import in_plan

    answer = plan["answer"]
    # What the SQL writes is what counts; an answer without its files keeps what was found when it was made.
    numbered = in_plan(plan) if plan.get("files") else answer.get("numbered")
    return {
        "spec": answer["spec"],
        "chart": answer.get("chart"),
        **{k: answer[k] for k in ANSWER_EXTRAS if answer.get(k) and k != "numbered"},
        **({"numbered": numbered} if numbered else {}),
        "drill": plan.get("drill"),
        "controls": plan.get("controls"),
        **{k: plan[k] for k in ("links", "accepts_zero") if plan.get(k)},
    }


def write_answer(project_dir: Path, plan: dict, *, origin: str, user: str, session_id: str,
                 change_set_id: str | None, models: list[str], sources: list[str], goal: str = "",
                 clarifications: list[dict] | None = None, replaces: dict | None = None) -> str:
    """Write the answer file for a confirmed plan; returns the slug it got.

    ``replaces`` is the saved answer it takes the place of: the slug stays, so
    dashboards and reports show the new one. ``goal`` and ``clarifications``
    are what the user asked for, for the next time the answer is changed.
    """
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    before = replaces or {}
    slug = before.get("slug") or free_slug(project_dir, str((plan.get("answer") or {}).get("slug") or "answer"))
    data = {
        "slug": slug,
        "title": plan.get("title"),
        "summary": plan.get("summary"),
        "steps": plan.get("steps"),
        "assumptions": plan.get("assumptions"),
        **from_plan(plan),
        "models": models,
        "sources": sources,
        "origin": origin,
        "goal": goal,
        "clarifications": clarifications or [],
        "created_by": before.get("created_by") or user,
        "created_at": before.get("created_at") or now,
        **({"changed_by": user, "changed_at": now} if before else {}),
        "session_id": session_id,
        "change_set_id": change_set_id,
        "job": before.get("job"),
    }
    _write(_path(project_dir, slug), data)
    return slug


_parsed: dict[str, tuple[tuple[int, int], dict]] = {}


def _read(path: Path) -> dict:
    """The file as a mapping. A page reads the same answer many times, and parsing it is the slow part."""
    st = path.stat()
    state = (st.st_size, st.st_mtime_ns)
    hit = _parsed.get(str(path))
    if hit is None or hit[0] != state:
        if len(_parsed) > 2000:
            _parsed.clear()
        hit = _parsed[str(path)] = (state, yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    return copy.deepcopy(hit[1])


def load_answer(project_dir: Path, slug: str) -> dict:
    path = _path(project_dir, slug)
    if not path.is_file():
        raise KeyError(slug)
    data = _read(path)
    data["slug"] = slug
    return data


def update_answer(project_dir: Path, slug: str, **changes: Any) -> dict:
    data = load_answer(project_dir, slug)
    data.update(changes)
    _write(_path(project_dir, slug), data)
    return data


def rename_answer(project_dir: Path, slug: str, title: str, locale: str) -> dict:
    """Give the answer the name the user typed, in every language it has one: nobody translates it."""
    now = load_answer(project_dir, slug).get("title")
    return update_answer(project_dir, slug, title={k: title for k in (now if isinstance(now, dict) and now else [locale])})


def delete_answer(project_dir: Path, slug: str) -> bool:
    path = _path(project_dir, slug)
    if not path.is_file():
        return False
    path.unlink()
    return True


def list_answers(project_dir: Path) -> list[dict]:
    d = answers_dir(project_dir)
    if not d.is_dir():
        return []
    out = []
    for path in sorted(d.glob("*.yml")):
        try:
            data = _read(path)
        except (yaml.YAMLError, OSError):
            continue
        data["slug"] = path.stem
        out.append(data)
    out.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    return out


def answer_sql(answer: dict, metrics: dict) -> str:
    """The answer's query. A spec over time that names no order reads newest first."""
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec

    spec = QuerySpec.from_dict(answer["spec"])
    if spec.grain and not spec.order_by:
        spec.order_by = [OrderTerm(spec.grain), OrderTerm(spec.metrics[0])]
    if spec.limit and spec.limit >= RESULT_ROW_CAP:
        # The read stops at the cap by itself, and then says that rows are missing.
        spec.limit = None
    return compile_spec(spec, metrics)


def _beside(head: dict, metrics: list[str], names: list[str], table: dict, units: dict) -> list[dict]:
    """The answer's other metrics in the figure's period and the one before, from the rows already read."""
    at = names.index(str(head["grain"]).lower())
    rows = {str(r[at])[:10]: r for r in table["rows"]}
    now, before = (rows.get(str(head[k])[:10]) for k in ("period", "previous_period"))
    masked = {m.lower() for m in table.get("masked") or []}
    out = []
    for m in metrics:
        if m.lower() in names and m.lower() not in masked and now and now[names.index(m.lower())] is not None:
            i = names.index(m.lower())
            out.append({"metric": m, "value": now[i], "previous": before[i] if before else None,
                        "unit": (units.get(m) or "").strip() or None})
    return out


def _picture(conn, answer: dict, metrics: dict, user: dict, locale: str, grain: str | None, day: Any) -> dict | None:
    """What the answer's chart is drawn from (:mod:`havn.engine.dashboards.pictures`), or None when it has none.

    A chart per name in an answer over time is of the period the figure is of,
    so that its bars add up to it.
    """
    from havn.engine.dashboards import forms, pictures, tiles
    from havn.engine.dashboards.look import of_answer
    from havn.engine.dashboards.windows import Range

    form = forms.default_form(answer, metrics)
    if form in ("figure", "table") or (form in ("line", "column") and len(forms.metrics_of(answer)) < 2):
        # One number over time is drawn from the headline's own periods.
        return None
    reader, r = tiles.Reader(conn, answer, metrics, user, locale=locale), None
    if grain and form in ("bars", "pie"):
        if day is None:
            return None
        start = tiles._day(day)
        r = Range(start, tiles._next(start, grain))
    try:
        return pictures.label(pictures.picture(reader, form, r, together=bool(of_answer(answer).get("oneChart"))), answer, locale)
    except Exception:  # noqa: BLE001 - the figure and the table still show; the reason is logged for the engineer
        logger.warning("No chart for answer %s", answer.get("slug"), exc_info=True)
        return None


def _covered(head: dict, answer: dict, metrics: dict, run) -> None:
    """Say which part of a year or a quarter the figure is for, and hold it against as much of the one before.

    Nothing is said of the period before when the figure itself covers
    something that cannot be cut out of that one.
    """
    from havn.engine.ai.spec import QuerySpec, compile_spec
    from havn.engine.wizard import compare

    grain, asked, before = head["grain"], compare._day(head["period"]), compare._day(head["previous_period"])
    held = compare.months(answer, metrics, run)
    if held is None or asked is None:
        return
    whole = (asked, compare.after(asked, grain))
    covers = (max(asked, held.first), min(whole[1], held.end()))
    if covers != whole:
        head["span"] = list(covers)
    part = compare.window(asked, before, grain, held, date.today()) if before else None
    if part is None or (part.even and not part.cut):
        return
    then: dict[str, Any] = {}
    # Two months of a quarter say nothing beside the first two of the one before.
    if part.even and covers == part.now and grain == "year":
        spec = QuerySpec.from_dict(answer["spec"])
        names = [head["metric"], *(a["metric"] for a in head["also"])]
        rows = run(compile_spec(QuerySpec(metrics=names, filters=spec.filters, start=part.then[0].isoformat(),
                                          end=part.then[1].isoformat()), metrics))
        then = dict(zip(names, rows[0])) if rows else {}
        head["previous_span"] = list(part.then)
    head.update(previous=then.get(head["metric"]))
    if head["previous"] is None:
        head["previous_period"] = None
    head["also"] = [{**a, "previous": then.get(a["metric"])} for a in head["also"]]


def headline(conn, answer: dict, metrics: dict, user: dict, table: dict, locale: str = "en", *,
             project_dir: Path | None = None) -> dict:
    """:func:`_headline`, with what the data does not cover taken out of the comparisons and named in ``covers``.

    A number for a period before that the data only has a part of is taken out
    of ``table`` too, which is why the figure is read before the rows are shown.
    """
    from havn.engine.dashboards.tiles import _next
    from havn.engine.wizard import compare, coverage

    out = {**_headline(conn, answer, metrics, user, table, locale), "covers": None}
    grain, day = out["grain"], compare._day(out["period"])
    if out["impossible"] or not grain or grain == "day" or day is None:
        return out
    cover = coverage.of(conn, metrics.get(out["metric"]), user, project_dir)
    if cover is None:
        return out
    before = compare._day(out["previous_period"])
    if (before and not out["comparison"] and not out.get("previous_span")
            and not (cover.whole(before, _next(before, grain)) and cover.whole(day, _next(day, grain)))):
        out.update(previous=None, previous_period=None, also=[{**a, "previous": None} for a in out["also"]])
    try:
        out["covers"] = _uncovered(conn, answer, metrics, user, table, out, cover, day, locale)
    except Exception:  # noqa: BLE001 - the figure still shows; the reason is logged for the engineer
        logger.warning("What answer %s covers could not be told", answer.get("slug"), exc_info=True)
    return out


def _uncovered(conn, answer: dict, metrics: dict, user: dict, table: dict, head: dict, cover, day: date, locale: str) -> str | None:
    """The sentence about the periods on the page that are not whole. Takes what is compared with such a one out."""
    from havn.engine.dashboards import forms, pictures, tiles
    from havn.engine.wizard import compare, coverage

    grain, reader = str(head["grain"]), tiles.Reader(conn, answer, metrics, user, locale=locale, cover=cover)
    shown = [day]
    if pictures.along_time(reader, forms.default_form(answer, metrics)):
        shown = [d for p, _ in head["periods"] if (d := compare._day(p)) is not None]
    held = coverage.held_back(reader, cover, grain, (answer.get("spec") or {}).get("metrics") or [])
    left_out: set[date] = set()
    names = [c.lower() for c in table["columns"]]
    if grain in names:
        left_out |= coverage.blank(table["rows"], names, names.index(grain), held)
    drawn = head["picture"]
    if drawn and drawn["grain"] and not drawn.get("split"):
        left_out |= coverage.blank(drawn["rows"], [drawn["x"], *(s["metric"] for s in drawn["series"])], 0, held)
    head["also"] = [a for a in head["also"] if day not in held.get(a["metric"], ())]
    return coverage.note(cover, shown, grain, locale, left_out)


def _headline(conn, answer: dict, metrics: dict, user: dict, table: dict, locale: str = "en") -> dict:
    """The one figure that stands for the answer, and the facts a sentence about it may use.

    The figure is the metric itself with the dimensions taken away (per period
    when the answer has one), so it is right for an average as well as a sum.
    It is the newest period, or the one the question named.
    ``table`` is what :func:`read_rows` returned for :func:`answer_sql`; the
    number of rows behind the figure and the largest of them come from it.
    A period the question named and the data does not have gives no value, with
    the period still in ``period``: the newest one is an answer to something else.
    """
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec
    from havn.engine.dashboards import forms, numbered, pictures, tiles
    from havn.engine.dashboards.look import of_answer
    from havn.engine.wizard import compare
    from havn.engine.wizard.reconcile import mostly_outside, out_of_bounds

    spec = QuerySpec.from_dict(answer["spec"])
    spec_metrics = list(spec.metrics)
    metric, grain, dims = spec.metrics[0], spec.grain, spec.dimensions
    spec.metrics, spec.dimensions = [metric], []
    spec.order_by = [OrderTerm(grain)] if grain else []
    spec.limit = None

    def run(sql: str) -> list:
        return read_rows(conn, sql, user)["rows"]

    totals = run(compile_spec(spec, metrics))
    out: dict[str, Any] = {"value": None, "metric": metric, "grain": grain, "period": None, "previous": None,
                           "previous_period": None, "count": None, "top": None, "periods": [], "impossible": False,
                           "comparison": None, "also": [], "picture": None, "of": None, "share": None, "unfinished": None,
                           "look": of_answer(answer) or None, "span": None, "previous_span": None,
                           "as_of": None if grain else as_of(conn, answer, user)}
    names = [c.lower() for c in table["columns"]]
    if metric.lower() in names and mostly_outside([r[names.index(metric.lower())] for r in table["rows"]], answer):
        # New data can make a number that was right impossible. It is then no answer to show.
        return {**out, "impossible": True}
    if not totals:
        return out
    at: int | None = 0
    if grain:
        out["periods"] = [[r[0], r[-1]] for r in totals]
    if grain and answer.get("period") and (day := compare._day(answer["period"])):
        asked = compare.bucket(day, grain)
        at = next((i for i, r in enumerate(totals) if str(r[0])[:10] == str(asked)), None)
        if at is None:
            out["period"] = asked
    if at is not None:
        out["value"] = totals[at][-1]
    if grain and at is not None:
        out["period"] = totals[at][0]
        if len(totals) > at + 1:
            out["previous_period"], out["previous"] = totals[at + 1][0], totals[at + 1][-1]

    if answer.get("comparison"):
        # The question is about one period, which need not be the newest.
        found = compare.read(answer, metrics, run)
        out["comparison"] = found
        out.update({k: found[k] for k in ("value", "period", "previous", "previous_period")})
        out["span"] = (found["spans"] or {}).get("period")
        out["period"] = next((p for p, _ in out["periods"] if str(p)[:10] == str(found["period"])), found["period"])

    if out_of_bounds(out["value"], answer):
        return {**out, "value": None, "previous": None, "periods": [], "comparison": None, "impossible": True}
    out["share"] = pictures.all_or_none(out["value"], answer)
    out["picture"] = _picture(conn, answer, metrics, user, locale, grain, out["period"] if out["value"] is not None else None)
    if grain and not dims and grain.lower() in names and not table["truncated"]:
        out["also"] = _beside(out, spec_metrics[1:], names, table, pictures.units_of(answer, metrics, locale))
    if grain in ("quarter", "year") and not out["comparison"] and out["value"] is not None:
        _covered(out, answer, metrics, run)
    form = forms.default_form(answer, metrics)
    if grain and out["periods"]:
        out["unfinished"] = tiles.unfinished(tiles.Reader(conn, answer, metrics, user, locale=locale),
                                             tiles._day(out["periods"][0][0]), grain, date.today())
    if not dims or metric.lower() not in names or table["truncated"]:
        if dims and form in LISTS and out["value"] is not None:
            out["of"] = pictures.figure_of(answer, metrics, None, out["picture"])
        return out
    at = names.index(metric.lower())
    rows = [r for r in table["rows"] if r[at] is not None and (not grain or r[0] == out["period"])]
    out["count"] = len(rows)
    if form in LISTS and out["value"] is not None:
        out["of"] = pictures.figure_of(answer, metrics, len(rows) if len(dims) == 1 else None, out["picture"])
    label_at = names.index(dims[0].lower()) if len(dims) == 1 and dims[0].lower() in names else None
    if rows and label_at is not None and dims[0].lower() not in {m.lower() for m in table.get("masked") or []}:
        # The question's own order says which of them it is about: the first of the lowest, or the largest.
        terms = [t for t in QuerySpec.from_dict(answer["spec"]).order_by if t.field in spec_metrics]
        lowest = bool(terms) and terms[0].direction == "asc"
        by = terms[0].field if terms and terms[0].field.lower() in names else metric
        by_at = names.index(by.lower())
        rows = [r for r in rows if isinstance(r[by_at], (int, float, Decimal))]
        if rows:
            best = (min if lowest else max)(rows, key=lambda r: r[by_at])
            shown = numbered.names({r[label_at] for r in rows}, dims[0] in (answer.get("numbered") or []))
            out["top"] = {"label": shown.get(best[label_at], best[label_at]), "value": best[by_at], "lowest": lowest, "metric": by}
    return out


def policies_for(conn, project_dir: Path, user: dict):
    """The masks and row policies that apply to ``user``."""
    from havn.engine.governance.catalog import get_snapshot
    from havn.engine.governance.viewer import viewer_from_user

    viewer = viewer_from_user(user)
    return get_snapshot(conn, project_dir, simple_view=viewer.simple_view).for_viewer(viewer)


def masked_columns(conn, project_dir: Path, sql: str, columns: list[str], user: dict) -> list[str]:
    """Which of ``columns`` hold masked values for ``user``: a mask, explicit or
    inherited, on a column of that name in a table ``sql`` reads."""
    import sqlglot
    from sqlglot import exp

    policies = policies_for(conn, project_dir, user)
    if not policies.masks:
        return []
    read = {(t.db.lower(), t.name.lower()) for t in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Table)}
    hit = {str(m["column_name"]).lower() for m in policies.masks
           if (m["schema_name"].lower(), m["table_name"].lower()) in read}
    return [c for c in columns if c.lower() in hit]


def relations_behind(answer: dict) -> set[str]:
    """Every relation an answer's checks read: its models, their sources and its controls' tables."""
    from havn.engine.wizard.plan import table_refs

    out = {str(m).lower() for m in [*(answer.get("models") or []), *(answer.get("sources") or [])]}
    drill = answer.get("drill") or {}
    for sql in [drill.get("sql"), *(a.get("sql") for a in drill.get("also") or []), *(c.get("sql") for c in answer.get("controls") or [])]:
        if sql:
            out |= table_refs(str(sql))[0]
    out |= {str(ln[s]).lower() for ln in answer.get("links") or [] for s in ("left", "right")}
    return out


def data_until(answer: dict, one: Callable[[str], Any]) -> date | None:
    """The day an answer without time in it is about: the last date in the data that it counts up to.

    Such an answer measures what is overdue or recent on the newest date of
    its own tables, and its controls and the rows behind it say which:
    ``(SELECT MAX(invoice_date) FROM bronze.acc_invoice)``. ``one`` gives the
    value a query returns, or None. None when the answer names no such date.
    """
    import sqlglot
    from sqlglot import exp

    from havn.engine.wizard.figures import day_of

    asked: dict[str, None] = {}
    texts = [c.get("sql") for c in answer.get("controls") or []] + [(answer.get("drill") or {}).get("sql")]
    for text in filter(None, texts):
        try:
            tree = sqlglot.parse_one(re.sub(r"\$\w+", "NULL", str(text)), read="duckdb")
        except sqlglot.errors.SqlglotError:
            continue
        for select in tree.find_all(exp.Select):
            newest = select.find(exp.Max) if select is not tree and len(select.expressions) == 1 and not select.args.get("where") else None
            table = select.find(exp.Table)
            columns = list(newest.find_all(exp.Column)) if newest else []
            if table is None or not table.db or len(columns) != 1 or len(list(select.find_all(exp.Table))) != 1:
                continue
            asked[f'SELECT MAX("{columns[0].name}") FROM "{table.db}"."{table.name}"'] = None
    # Text when it was read for a page. A number is no date: the newest of a year or an amount.
    today = date.today()
    return max((d for v in map(one, asked) if (d := day_of(v)) and d <= today), default=None)


def as_of(conn, answer: dict, user: dict) -> date | None:
    """:func:`data_until` as ``user`` reads the data."""
    from havn.engine.masking_rewriter import MaskedColumnAccessError

    def one(sql: str) -> Any:
        try:
            rows = read_rows(conn, sql, user)["rows"]
        except MaskedColumnAccessError:
            return None
        return rows[0][0] if rows else None

    return data_until(answer, one)


def is_limited(conn, project_dir: Path, relations: Iterable[str], user: dict) -> bool:
    """Whether a masking or row policy limits ``user`` on one of ``relations`` or a table under it."""
    policies = policies_for(conn, project_dir, user)
    if not policies.subject_to_policies:
        return False
    limited = policies.masked | set(policies.rows) | set(policies.opaque)
    for name in relations:
        schema, _, table = name.partition(".")
        key = (schema, table)
        if key in limited or limited & set(policies.snapshot.catalog.closure(key)):
            return True
    return False


def shown_checks(conn, project_dir: Path, checks: list[dict], answer: dict, user: dict, locale: str) -> list[dict]:
    """``checks`` in ``locale``, as ``user`` may see them.

    The checks compare totals over every row, read as the system. Someone a
    masking or row policy limits on any table behind the answer gets which
    checks there are and how they went, without the figures or names in them.
    """
    from havn.engine.wizard.reconcile import in_locale

    checks = in_locale(checks, locale)
    if is_limited(conn, project_dir, relations_behind(answer), user):
        return [{k: c[k] for k in ("id", "label", "status") if k in c} for c in checks]
    return checks


def checked_against(project_dir: Path, answer: dict, checks: list[dict], sources: Any, locale: str) -> list[str]:
    """What the controls that agree were read from, as a person says it: "regnskapet", or a spreadsheet's own name."""
    from havn.engine.wizard import library
    from havn.engine.wizard.copy import COPY, t
    from havn.engine.wizard.flows.new_source import connections, source_label
    from havn.engine.wizard.plan import table_refs

    agreed = {str(c.get("id")) for c in checks if c.get("status") == "pass"}
    known, out = connections(project_dir), []
    for control in answer.get("controls") or []:
        if f"control_{control.get('id')}" not in agreed:
            continue
        for table in sorted(table_refs(str(control.get("sql") or ""))[0]):
            key = sources.source_of.get(table)
            if key is None:
                continue
            entry = known.get(key)
            src = library.source(entry.get("connector") or "") if entry else None
            shape = f"against.{src.provides}" if src and src.provides else ""
            name = t(shape, locale) if shape in COPY else (
                source_label(key, entry, locale) if entry else sources.name(key, locale))
            if name not in out:
                out.append(name)
    return out


def read_rows(conn, sql: str, user: dict, *, params: dict | None = None, limit: int = RESULT_ROW_CAP) -> dict:
    """Run ``sql`` as ``user`` through the governed read path."""
    from havn.engine.read_path import run_read_query

    result = run_read_query(conn, sql, user=user, params=params, limit=limit, task_label="simple view")
    # The read path keeps DECIMAL as text for /api/query. The simple view sums
    # and compares these, so they become Decimal here and turn into floats only
    # when a response is serialised: a float carries 15 to 17 digits, and a
    # DECIMAL(38,2) total can need more.
    decimal_at = [i for i, t in enumerate(result.column_types) if str(t).upper().startswith("DECIMAL")]
    rows = [list(r) for r in result.rows]
    for r in rows:
        for i in decimal_at:
            if isinstance(r[i], str):
                try:
                    r[i] = Decimal(r[i])
                except InvalidOperation:
                    pass
    return {"columns": result.columns, "column_types": result.column_types, "rows": rows,
            "row_count": result.row_count, "truncated": result.truncated}


def drill_params(answer: dict, row: dict) -> dict:
    """The drill query's parameters from one answer row (``period`` is the grain column)."""
    grain = (answer.get("spec") or {}).get("grain")
    out = {}
    for p in (answer.get("drill") or {}).get("params") or []:
        key = grain if p == "period" else p
        if key not in row:
            raise KeyError(p)
        out[p] = row[key]
    return out


# ---------------------------------------------------------------------------
# Stored reconciliation results
# ---------------------------------------------------------------------------

#: What of a check the person sees; ``summary`` is for repair calls and stays out.
CHECK_FIELDS = ("id", "label", "status", "detail", "left", "right", "difference")


def checks_path(project_dir: Path, slug: str) -> Path:
    if not valid_slug(slug):
        raise KeyError(slug)
    return Path(project_dir) / ".havn" / "wizard" / "checks" / f"{slug}.json"


def built_at(conn, models: list[str]) -> dict[str, str | None]:
    """When each model was last built, as text: the snapshot staleness compares against."""
    from havn.engine.wizard import warehouse

    return {m: (str(v) if (v := warehouse.last_built(conn, m)) is not None else None) for m in models}


def save_checks(project_dir: Path, slug: str, checks: list[dict], *, built: dict | None = None) -> dict:
    """Store checks with the build times they were made against; a later build makes them stale.

    The text about the figures (:mod:`explain`) stays: it knows itself what it was written from.
    """
    kept = load_checks(project_dir, slug).get("explanations")
    return _write_checks(project_dir, slug, {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "built_at": built or {},
        "checks": [{k: c[k] for k in CHECK_FIELDS if k in c} for c in checks],
        **({"explanations": kept} if kept else {}),
    })


def save_explanation(project_dir: Path, slug: str, text: dict) -> None:
    """Keep ``text`` beside the answer's checks, one in each language."""
    data = load_checks(project_dir, slug)
    _write_checks(project_dir, slug, {**data, "explanations": {**(data.get("explanations") or {}), text["locale"]: text}})


def explanation_in(stored: dict, locale: str) -> dict | None:
    """The text about an answer in ``locale`` from what :func:`load_checks` returned."""
    return (stored.get("explanations") or {}).get(locale)


def _write_checks(project_dir: Path, slug: str, data: dict) -> dict:
    import json

    path = checks_path(project_dir, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return data


def load_checks(project_dir: Path, slug: str) -> dict:
    import json

    path = checks_path(project_dir, slug)
    if not path.is_file():
        return {"checked_at": None, "checks": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked_at": None, "checks": []}


def delete_checks(project_dir: Path, slug: str) -> None:
    path = checks_path(project_dir, slug)
    if path.is_file():
        path.unlink()


def as_plan(answer: dict) -> dict:
    """The answer file in the shape :func:`havn.engine.wizard.reconcile.reconcile` reads."""
    from havn.engine.wizard.plan import ANSWER_EXTRAS

    return {"answer": {k: answer.get(k) for k in ("spec", "chart", *ANSWER_EXTRAS)},
            "drill": answer.get("drill") or {}, "controls": answer.get("controls") or [],
            "links": answer.get("links") or [], "accepts_zero": bool(answer.get("accepts_zero"))}
