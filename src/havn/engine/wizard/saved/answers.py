"""Answers: what the simple view's first page shows, one YAML file each.

``simple/answers/<slug>.yml`` in the project, plain data written by server
code. Rows are always read as the person looking, through the governed
read path, so masking and row policies apply to the simple view exactly as
they do to ``/api/query``.
"""

from __future__ import annotations

import copy
import itertools
import json
import logging
import os
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import partial, reduce
from pathlib import Path
from typing import Any, Callable, Iterable

import sqlglot
import yaml
from sqlglot import exp

from havn.clock import now_utc
from havn.engine import locked_months
from havn.engine.ai.spec import OrderTerm, QuerySpec, spec_of
from havn.engine.currency import project_currency
from havn.engine.dashboards import numbered
from havn.engine.dashboards.numbered import in_plan
from havn.engine.dashboards.windows import Range
from havn.engine.governance.catalog import get_snapshot
from havn.engine.governance.rewrite import made_from
from havn.engine.governance.viewer import viewer_from_user
from havn.engine.masking import SIMPLE_VIEW, STAND_IN
from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.people import has_permission
from havn.engine.read_path import run_read_query
from havn.engine.semantic import load_metrics
from havn.engine.utils import quote_identifier, quote_path
from havn.engine.wizard import library, warehouse
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import (
    against_budget,
    compare,
    coverage,
    hidden,
    money,
    openings,
    past_balances,
    shown_period,
    small_groups,
    yesterday,
)
from havn.engine.wizard.numbers.due_dates import DUE
from havn.engine.wizard.numbers.figures import day_of, say_period
from havn.engine.wizard.numbers.periods import add_months, stands_for
from havn.engine.wizard.plans import by_period, fixed_dates
from havn.engine.wizard.plans.fixed_dates import with_the_data
from havn.engine.wizard.plans.plan import ANSWER_EXTRAS, column_labels, scope, sql_body, table_refs
from havn.engine.wizard.plans.reconcile import in_locale, mostly_outside, out_of_bounds
from havn.engine.wizard.saved import answer_file, front_page, written_for
from havn.engine.wizard.sources import own_totals, who_sees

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


def exists(project_dir: Path, slug: str) -> bool:
    return _path(project_dir, slug).is_file()


def free_slug(project_dir: Path, slug: str) -> str:
    from havn.engine.wizard.saved import deleted_answers

    base = slug if valid_slug(slug) else "answer"
    candidate, n = base, 1
    while _path(project_dir, candidate).exists() or deleted_answers.held(project_dir, candidate):
        n += 1
        candidate = f"{base[:74]}-{n}"
    return candidate


def replace_file(project_dir: Path, slug: str, text: str) -> None:
    """Write the answer's file as ``text`` has it."""
    path = _path(project_dir, slug)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    _parsed.pop(str(path), None)


def _write(path: Path, data: dict) -> None:
    if (data.get("comparison") or {}).get("moves"):
        # Worked out from the question's words each time the file is read.
        data = {**data, "comparison": {k: v for k, v in data["comparison"].items() if k != "moves"}}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(answer_file.dump(data), encoding="utf-8")
    os.replace(tmp, path)
    _parsed.pop(str(path), None)


def write_file(project_dir: Path, slug: str, data: dict) -> None:
    """Write ``data`` as the answer file ``slug``, whole."""
    _write(_path(project_dir, slug), data)


def from_plan(plan: dict) -> dict:
    """What an answer file keeps of its plan's calculation: the inverse of :func:`as_plan`."""
    from havn.engine.wizard.plans import splitting

    answer = plan["answer"]
    # What the SQL writes is what counts; an answer without its files keeps what was found when it was made.
    numbered = in_plan(plan) if plan.get("files") else answer.get("numbered")
    return {
        "spec": answer["spec"],
        "chart": answer.get("chart"),
        **{k: answer[k] for k in ANSWER_EXTRAS if answer.get(k) and k != "numbered"},
        # Why it was done in another way than before is only of the time it was made.
        **({"divided": {"how": how}} if (how := splitting.how(answer)) else {}),
        **({"numbered": numbered} if numbered else {}),
        "drill": plan.get("drill"),
        "controls": plan.get("controls"),
        **{k: plan[k] for k in ("links", "accepts_zero") if plan.get(k)},
    }


def write_answer(project_dir: Path, plan: dict, *, origin: str, user: str, session_id: str,
                 change_set_id: str | None, models: list[str], sources: list[str], goal: str = "",
                 clarifications: list[dict] | None = None, replaces: dict | None = None,
                 put_right: list[dict] | None = None) -> str:
    """Write the answer file for a confirmed plan; returns the slug it got.

    ``replaces`` is the saved answer it takes the place of: the slug stays, so
    dashboards and reports show the new one. ``goal`` and ``clarifications``
    are what the user asked for, for the next time the answer is changed.
    """
    now = now_utc()
    before = replaces or {}
    slug = before.get("slug") or free_slug(project_dir, str((plan.get("answer") or {}).get("slug") or "answer"))
    data = {
        "slug": slug,
        "title": plan.get("title"),
        "summary": plan.get("summary"),
        "steps": plan.get("steps"),
        "assumptions": plan.get("assumptions"),
        **from_plan(plan),
        # What the numbers are called in the file, for one that somebody has reviewed.
        **({"accounts": before["accounts"]} if before.get("accounts") else {}),
        "models": models,
        "written_for": written_for.now(project_dir, models, from_plan(plan)),
        "sources": sources,
        "origin": origin,
        "goal": goal,
        "clarifications": clarifications or [],
        **({"put_right": put_right} if put_right else {}),
        "created_by": before.get("created_by") or user,
        "created_at": before.get("created_at") or now,
        **({"changed_by": user, "changed_at": now} if before else {}),
        "session_id": session_id,
        "change_set_id": change_set_id,
        "job": before.get("job"),
        **({"front": before["front"]} if before.get("front") else {}),
    }
    _write(_path(project_dir, slug), data)
    return slug


def own_title(project_dir: Path, title: Any) -> Any:
    """``title`` with a number after it where a saved answer has that name already, so that two on one page can be told apart."""
    taken = [a.get("title") for a in list_answers(project_dir)]
    names = {str(x).strip().casefold() for t in taken for x in (t.values() if isinstance(t, dict) else [t])}
    words = {k: str(v) for k, v in title.items() if v} if isinstance(title, dict) else {"": str(title or "")}
    if not any(w.strip().casefold() in names for w in words.values()):
        return title
    number = next(n for n in itertools.count(2) if not any(f"{w.strip()} {n}".casefold() in names for w in words.values()))
    new = {k: f"{w.strip()} {number}" for k, w in words.items()}
    return new if isinstance(title, dict) else new[""]


_parsed: dict[str, tuple[tuple[int, int], dict]] = {}


def _read(path: Path) -> dict:
    """The file as a mapping. A page reads the same answer many times, and parsing it is the slow part."""
    st = path.stat()
    state = (st.st_size, st.st_mtime_ns)
    hit = _parsed.get(str(path))
    if hit is None or hit[0] != state:
        if len(_parsed) > 2000:
            _parsed.clear()
        hit = _parsed[str(path)] = (state, answer_file.load(path.read_text(encoding="utf-8")))
    return copy.deepcopy(hit[1])


def load_answer(project_dir: Path, slug: str) -> dict:
    return with_the_data(_stored(project_dir, slug))


def _stored(project_dir: Path, slug: str) -> dict:
    """The answer as its file has it."""
    path = _path(project_dir, slug)
    if not path.is_file():
        raise KeyError(slug)
    data = _read(path)
    data["slug"] = slug
    return data


def update_answer(project_dir: Path, slug: str, **changes: Any) -> dict:
    data = _stored(project_dir, slug)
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

    front_page.forget_answer(project_dir, slug)
    return True


def take_files(project_dir: Path, slugs: Iterable[str]) -> dict[str, str]:
    """``{slug: file}`` of saved answers, for :func:`put_back`."""
    return {slug: _path(project_dir, slug).read_text(encoding="utf-8") for slug in slugs}


def put_back(project_dir: Path, files: dict[str, str]) -> None:
    """Write answers that were deleted again. One that has a new answer in its place is left."""
    for slug, text in files.items():
        path = _path(project_dir, slug)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")


def titles_by_table(project_dir: Path) -> dict[str, list[dict]]:
    """What the answers that show each model are called, in both languages, by the model's name in lower case."""
    metrics, out = load_metrics(Path(project_dir))[0], {}
    for a in list_answers(project_dir):
        shown = {str(metrics[m].model).lower() for m in map(str, spec_of(a).metrics) if m in metrics}
        for table in shown:
            out.setdefault(table, []).append({locale: pick(a.get("title"), locale) or a["slug"] for locale in ("nb", "en")})
    return out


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
        out.append(with_the_data(data))
    out.sort(key=lambda a: str(a.get("created_at") or ""), reverse=True)
    return out


def answer_spec(answer: dict):
    """What the answer reads. A spec over time that names no order reads newest first."""
    spec = QuerySpec.from_dict(answer["spec"])
    if spec.grain and all(t.field == spec.grain for t in spec.order_by):
        # The names within a period stand with the largest first, not in the order they happened to come.
        spec.order_by = [*(spec.order_by or [OrderTerm(spec.grain)]), OrderTerm(spec.metrics[0])]
    if spec.limit and spec.limit >= RESULT_ROW_CAP:
        # The read stops at the cap by itself, and then says that rows are missing.
        spec.limit = None
    return spec


def answer_sql(answer: dict, metrics: dict) -> str:
    """The answer's query."""
    from havn.engine.ai.spec import compile_spec

    return compile_spec(answer_spec(answer), metrics)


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
                        "unit": units.get(m)})
    return out


def _budget_beside(answer: dict, metrics: dict, period: Any, value: Any, run: Any, locale: str) -> dict | None:
    """The budget an answer over time has beside its figure, for the same period."""
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec

    def total(name: str) -> Any:
        spec = QuerySpec.from_dict(answer["spec"])
        spec.metrics, spec.dimensions, spec.limit = [name], [], None
        spec.order_by = [OrderTerm(str(spec.grain))]
        found = next((r[-1] for r in run(compile_spec(spec, metrics)) if str(r[0])[:10] == str(period)[:10]), None)
        return found if isinstance(found, (int, float, Decimal)) else None

    return against_budget.against(answer, metrics, value, total, locale)


def _picture(conn, answer: dict, metrics: dict, user: dict, locale: str, grain: str | None, day: Any,
             currency: str | None = None, project_dir: Path | None = None) -> dict | None:
    """What the answer's chart is drawn from (:mod:`havn.engine.dashboards.pictures`), or None when it has none.

    A chart per name in an answer over time is of the period the figure is of,
    so that its bars add up to it.
    """
    from havn.engine.dashboards import forms, naming, pictures
    from havn.engine.dashboards.look import of_answer
    from havn.engine.dashboards.reader import Reader, day_after, to_day

    form = forms.default_form(answer, metrics)
    if form in ("figure", "table") or (form in ("line", "column") and len(forms.metrics_of(answer)) < 2):
        # One number over time is drawn from the headline's own periods.
        return None
    reader, r = Reader(conn, answer, metrics, user, locale=locale), None
    reader.currency, reader.opens = currency, project_dir
    if grain and form in ("bars", "pie"):
        if day is None:
            return None
        start = to_day(day)
        r = Range(start, day_after(start, grain))
    try:
        way = forms.own_way(answer, metrics)
        drawn = pictures.picture(reader, form, r, together=bool(of_answer(answer).get("oneChart")), way=way)
        return naming.label(pictures.as_way(drawn, way), answer, locale)
    except Exception:  # noqa: BLE001 - the figure and the table still show; the reason is logged for the engineer
        logger.warning("No chart for answer %s", answer.get("slug"), exc_info=True)
        return None


def _covered(head: dict, answer: dict, metrics: dict, run) -> None:
    """Say which part of a year or a quarter the figure is for, and hold it against as much of the one before.

    Nothing is said of the period before when the figure itself covers
    something that cannot be cut out of that one.
    """
    from havn.engine.ai.spec import QuerySpec, compile_spec

    grain, asked, before = head["grain"], compare.day_or_none(head["period"]), compare.day_or_none(head["previous_period"])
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
    """The figure that stands for the answer (:func:`_covering`), and in ``opening`` the names it opens with
    where the question is who or which (:mod:`.openings`)."""
    answer = small_groups.guard(conn, project_dir, answer, user)
    out = _covering(conn, answer, metrics, user, table, locale, project_dir)
    try:
        out["opening"] = None if out["impossible"] or out["value"] is None else opening_of(conn, answer, metrics, user, table, out, locale, project_dir)
    except Exception:  # noqa: BLE001 - the figure still shows; the reason is logged for the engineer
        logger.warning("What answer %s opens with could not be told", answer.get("slug"), exc_info=True)
        out["opening"] = None
    if out["opening"]:
        out["lead"] = None
    elif out["grain"] == "day" and out["value"] is not None:
        _of_the_day(conn, out, answer, metrics, user, locale, project_dir)
    out["yours"] = who_sees.said(conn, project_dir, answer, user, locale, out["value"] is None and not table["rows"])
    if has_permission(user.get("role", ""), "write") and money.without_currency(answer, metrics, locale, project_dir):
        out["asks_currency"] = True
    return out


def _of_the_day(conn, head: dict, answer: dict, metrics: dict, user: dict, locale: str, project_dir: Path | None) -> None:
    """How the day stands against a usual one, what was left of it, and that yesterday is not here yet when it is of an earlier one."""
    unit = (money.units(answer, metrics, locale, project_currency(project_dir) if project_dir is not None else None).get(head["metric"]) or "").strip()
    if (day := day_of(head["period"])) is None or unit == "%":
        return
    called = pick(((answer.get("labels") or {}).get(locale) or {}).get(head["metric"]), locale) or ""
    head["basis"] = yesterday.basis(f"{called} {pick(answer.get('title'), locale) or ''} {head['metric'].replace('_', ' ')}", locale) if unit else None
    head["than_usual"] = yesterday.usual(head["periods"], day, unit or None, locale)
    head["left"] = yesterday.left(conn, user, day, head["value"], unit or None, locale) if unit else None
    if project_dir is not None and not answer.get("period"):
        late = yesterday.missing(conn, project_dir, date.today(), answer.get("sources") or [])
        head["late"] = late if late and str(day) < late["day"] else None


def opening_of(conn, answer: dict, metrics: dict, user: dict, table: dict, head: dict, locale: str, project_dir: Path | None, *,
               count: int | None = None) -> dict | None:
    """:func:`.openings.opening` of the rows in ``table``, for the time ``head`` is of. ``count`` is how many names, when it is not the usual number."""
    from havn.engine.dashboards import forms, naming, numbered, pictures

    form, spec = forms.default_form(answer, metrics), QuerySpec.from_dict(answer["spec"])
    if table["truncated"] or not openings.is_list(answer, form):
        return None
    dim, names = spec.dimensions[0].lower(), [c.lower() for c in table["columns"]]
    if dim not in names or dim in {m.lower() for m in table.get("masked") or []}:
        return None
    grain, few = spec.grain, set(table.get("few") or [])
    of_it = [i for i, r in enumerate(table["rows"]) if not grain or r[0] == head["period"]]
    rows = [table["rows"][i] for i in of_it if i not in few]
    by = openings.asked_metric(answer)
    units = money.units(answer, metrics, locale, project_currency(project_dir) if project_dir is not None else None)
    return openings.opening(
        answer, table["columns"], rows, locale, form=form, unit=units.get(by), at=None if shown_period.beside(answer) else openings.when(head, locale), by=by,
        about=None if by == spec.metrics[0] and not naming.nature(metrics.get(by), answer, locale) else naming.group_label(by, answer, metrics, locale),
        adds=pictures.adds_up(answer, metrics, by), whole=head["value"] if by == spec.metrics[0] else None, more=len(of_it) - len(rows), count=count,
        names=numbered.names({r[names.index(dim)] for r in rows}, spec.dimensions[0] in (answer.get("numbered") or []), locale, spec.dimensions[0]))


def _covering(conn, answer: dict, metrics: dict, user: dict, table: dict, locale: str, project_dir: Path | None) -> dict:
    """:func:`_headline`, with what the data does not cover taken out of the comparisons and named in ``covers``.

    A number for a period before that the data only has a part of is taken out
    of ``table`` too, which is why the figure is read before the rows are shown.
    """
    from havn.engine.dashboards.figure import beside
    from havn.engine.dashboards.reader import Reader, day_after

    out = {**_headline(conn, answer, metrics, user, table, locale, project_dir), "covers": None}
    out["covers"] = (answer.get("over") or {}).get("nothing")
    if out["few"]:
        out["covers"] = small_groups.note(answer, locale)
    grain, day = out["grain"], compare.day_or_none(out["period"])
    if not grain and out["value"] is not None and not out["impossible"] and not out["lead"] and not out["comparison"]:
        reader = Reader(conn, answer, metrics, user, locale=locale)
        reader.currency = project_currency(project_dir) if project_dir is not None else None
        out["also"] = [{"metric": a["metric"], "value": a["value"], "previous": None, "unit": a["unit"], "of": a["of"]} for a in beside(reader, None)]
    if out["held"] and not out["impossible"]:
        out["so_far"] = coverage.so_far(coverage.of(conn, metrics.get(out["metric"]), user, project_dir), *out["held"], date.today())
    if out["impossible"] or not grain or grain == "day" or day is None:
        return out
    cover = coverage.of(conn, metrics.get(out["metric"]), user, project_dir)
    ends = compare.day_or_none((out["span"] or [None, None])[1]) or day_after(day, grain)
    out["so_far"] = coverage.so_far(cover, day, ends, date.today())
    if out["unfinished"] and out["unfinished"]["until"] is None and cover is not None:
        newest = out["unfinished"]["at"]
        out["unfinished"]["day"] = cover.upto(newest, day_after(newest, grain), date.today())
    if not out["few"] and (hole := coverage.gaps(out["periods"], grain, locale)):
        out["covers"] = hole
    if cover is None:
        return out
    before = compare.day_or_none(out["previous_period"])
    if (before and not out["comparison"] and not out.get("previous_span")
            and not (cover.whole(before, day_after(before, grain)) and cover.whole(day, day_after(day, grain)))):
        out.update(previous=None, previous_period=None, also=[{**a, "previous": None} for a in out["also"]])
    try:
        out["covers"] = " ".join(filter(None, [_uncovered(conn, answer, metrics, user, table, out, cover, day, locale), out["covers"]])) or None
    except Exception:  # noqa: BLE001 - the figure still shows; the reason is logged for the engineer
        logger.warning("What answer %s covers could not be told", answer.get("slug"), exc_info=True)
    return out


def _uncovered(conn, answer: dict, metrics: dict, user: dict, table: dict, head: dict, cover, day: date, locale: str) -> str | None:
    """The sentence about the periods on the page that are not whole. Takes what is compared with such a one out."""
    from havn.engine.dashboards import forms, pictures
    from havn.engine.dashboards.reader import Reader

    grain, reader = str(head["grain"]), Reader(conn, answer, metrics, user, locale=locale, cover=cover)
    shown = [day]
    if pictures.along_time(reader, forms.default_form(answer, metrics)):
        shown = [d for p, _ in head["periods"] if (d := compare.day_or_none(p)) is not None]
    held = coverage.held_back(reader, cover, grain, spec_of(answer).metrics)
    left_out: set[date] = set()
    names = [c.lower() for c in table["columns"]]
    if grain in names:
        left_out |= coverage.blank(table["rows"], names, names.index(grain), held)
    drawn = head["picture"]
    if drawn and drawn["grain"] and not drawn.get("split"):
        left_out |= coverage.blank(drawn["rows"], [drawn["x"], *(s["metric"] for s in drawn["series"])], 0, held)
    head["also"] = [a for a in head["also"] if day not in held.get(a["metric"], ())]
    return coverage.note(cover, shown, grain, locale, left_out, date.today())


def among(project_dir: Path | None, answer: dict, locale: str) -> str | None:
    """What the number is taken from, for the words beside it. Along time a title that says it is enough, and sales are
    those of the web shop or of the books, where there are both."""
    part, title = scope(answer, locale), str(pick(answer.get("title"), locale) or "")
    if not spec_of(answer).grain:
        return part
    part = part or (yesterday.whose(project_dir, answer.get("sources") or [], locale) if project_dir is not None else None)
    return None if not part or part.casefold() in title.casefold() else part


def _of_many(answer: dict, days: list[date], totals: list, whole: int) -> tuple[int | None, list]:
    """Where the period to open with is, and the rows with nothing before it when the question is which period."""
    at = openings.of_many(answer, days, [r[-1] for r in totals], whole)
    if at is None:
        return (None if openings.stretch(answer) else whole), totals
    # How it stood in the month before is no part of which month had the most.
    return at, totals[:at + 1] if openings.is_which(answer) else totals


def _headline(conn, answer: dict, metrics: dict, user: dict, table: dict, locale: str = "en", project_dir: Path | None = None) -> dict:
    """The one figure that stands for the answer, and the facts a sentence about it may use.

    The figure is the metric itself with the dimensions taken away (per period
    when the answer has one), so it is right for an average as well as a sum.
    It is the newest period that is over, or the one the question named (:func:`.compare.newest_whole`).
    ``table`` is what :func:`read_rows` returned for :func:`answer_sql`; the
    number of rows behind the figure and the largest of them come from it.
    A period the question named and the data does not have gives no value, with
    the period still in ``period``: the newest one is an answer to something else.
    """
    from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec
    from havn.engine.dashboards import forms, naming, numbered, pictures
    from havn.engine.dashboards.figure import unfinished
    from havn.engine.dashboards.look import of_answer
    from havn.engine.dashboards.reader import Reader, to_day

    spec = QuerySpec.from_dict(answer["spec"])
    spec_metrics = list(spec.metrics)
    metric, grain, dims = spec.metrics[0], spec.grain, spec.dimensions
    spec.metrics, spec.dimensions = [metric], []
    spec.order_by = [OrderTerm(grain)] if grain else []
    spec.limit = None

    def run(sql: str) -> list:
        return read_rows(conn, sql, user)["rows"]

    whole = small_groups.hide(conn, answer, metrics, spec, read_rows(conn, compile_spec(spec, metrics), user), locale)
    totals = whole["rows"]
    out: dict[str, Any] = {"value": None, "metric": metric, "label": column_labels(answer, locale).get(metric.lower()), "grain": grain, "period": None, "previous": None,
                           "previous_period": None, "count": None, "top": None, "periods": [], "impossible": False,
                           "comparison": None, "also": [], "picture": None, "of": None, "share": None, "unfinished": None, "lead": None,
                           "called": None, "among": among(project_dir, answer, locale),
                           "look": money.look(of_answer(answer), answer, metrics, locale), "span": None, "previous_span": None, "held": None, "held_before": None,
                           "as_of": None, "about": None, "so_far": None, "budget": None, "few": bool(whole.get("few") or table.get("few"))}
    if not grain:
        out.update(standing(conn, project_dir, answer, user, metrics=metrics))
    names = [c.lower() for c in table["columns"]]
    if metric.lower() in names and mostly_outside([r[names.index(metric.lower())] for r in table["rows"]], answer):
        # New data can make a number that was right impossible. It is then no answer to show.
        return {**out, "impossible": True}
    if not totals:
        return out
    out["type"] = str(whole["column_types"][-1])
    at: int | None = 0
    if grain:
        out["periods"] = [[r[0], r[-1]] for r in totals]
    named = openings.stretch(answer)
    if grain and answer.get("period") and not named and (day := compare.day_or_none(answer["period"])):
        asked = compare.bucket(day, grain, metrics[metric].week_starts)
        at = next((i for i, r in enumerate(totals) if str(r[0])[:10] == str(asked)), None)
        if at is None:
            out["period"] = asked
    elif grain and None not in (days := [compare.day_or_none(r[0]) for r in totals]):
        stands = bool(naming.stands_at(answer, metrics.get(metric), days[0], grain))
        at = compare.newest_whole(days[:2], grain, answer.get("window"), date.today(), stands=stands)
        if answer.get("window") != compare.RUNNING and not whole.get("few"):
            # How far sales are from a budget that ends in April is about April, however long the sales go on.
            at = next((i for i in range(at, len(totals)) if totals[i][-1] is not None), at)
        at, totals = _of_many(answer, days, totals, at)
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
    currency = project_currency(project_dir) if project_dir is not None else None
    out["called"] = naming.called(answer, locale, metrics, counts=money.units(answer, metrics, locale, currency).get(metric))
    out["picture"] = _picture(conn, answer, metrics, user, locale, grain, out["period"] if out["value"] is not None else None, currency, project_dir)
    if grain and not dims and grain.lower() in names and not table["truncated"]:
        out["also"] = _beside(
            out, spec_metrics[1:], names, table, money.units(answer, metrics, locale, currency))
    if grain in ("quarter", "year") and not out["comparison"] and out["value"] is not None:
        _covered(out, answer, metrics, run)
    out["stands"] = naming.stands_at(answer, metrics.get(metric), out["period"], grain)
    if grain and not out["comparison"] and out["value"] is not None and not table.get("masked"):
        out["budget"] = _budget_beside(answer, metrics, out["period"], out["value"], run, locale)
        if (out["budget"] or {}).get("deviates"):
            # How far one month was from its budget says nothing of how far another is.
            out.update(previous=None, previous_period=None)
        if out["budget"] and dims and not table["truncated"]:
            if said := against_budget.counted(answer, metrics, table["columns"], [r for r in table["rows"] if r[0] == out["period"]], locale):
                out["budget"]["note"] = said
    form = forms.default_form(answer, metrics)
    if grain and out["periods"]:
        out["unfinished"] = unfinished(Reader(conn, answer, metrics, user, locale=locale),
                                             to_day(out["periods"][0][0]), grain, date.today())
    if not dims or metric.lower() not in names or table["truncated"]:
        if dims and form in LISTS and out["value"] is not None:
            out["of"] = pictures.figure_of(answer, metrics, None, out["picture"])
        return out
    at = names.index(metric.lower())
    rows = [r for r in table["rows"] if r[at] is not None and (not grain or r[0] == out["period"])]
    # The figure is of the groups that are too small to show as well.
    out["count"] = len(rows) + sum(1 for i in table.get("few") or [] if not grain or table["rows"][i][0] == out["period"])
    if form in LISTS and out["value"] is not None:
        out["of"] = pictures.figure_of(answer, metrics, out["count"] if len(dims) == 1 else None, out["picture"])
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
            shown = numbered.names({r[label_at] for r in rows}, dims[0] in (answer.get("numbered") or []), locale, dims[0])
            out["top"] = {"label": shown.get(best[label_at], best[label_at]), "value": best[by_at], "lowest": lowest, "metric": by}
            if by != metric:
                # Its own name and unit, for the sentence that says which number they are in order of.
                out["top"].update(called=column_labels(answer, locale).get(by.lower()), unit=money.units(answer, metrics, locale, currency).get(by))
            if out["value"] is not None and pictures.asks_which(answer):
                out["lead"] = {k: out["top"][k] for k in ("label", "value")}
    return out


def policies_for(conn, project_dir: Path, user: dict):
    """The masks and row policies that apply to ``user``."""
    viewer = viewer_from_user(user)
    return get_snapshot(conn, project_dir, simple_view=viewer.simple_view, on_page=viewer.on_page).for_viewer(viewer)


def masked_columns(conn, project_dir: Path, sql: str, columns: list[str], user: dict, rows: list | None = None) -> list[str]:
    """Which of ``columns`` hold masked values for ``user``: a mask, explicit or
    inherited, on a column of that name in a table ``sql`` reads. With ``rows``, the result, also the numbers under
    another name that are made of such a column and came out empty."""
    policies = policies_for(conn, project_dir, user)
    if not policies.masks:
        return []
    read = {(t.db.lower(), t.name.lower()) for t in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Table)}
    hit = {str(m["column_name"]).lower() for m in policies.masks
           if (m["schema_name"].lower(), m["table_name"].lower()) in read}
    empty = [c for i, c in enumerate(columns) if c.lower() not in hit and all(r[i] is None for r in rows)] if rows else []
    if empty:
        made = made_from(sql, columns, policies.masks, conn)
        hit |= {c.lower() for c in empty if c in made}
    return [c for c in columns if c.lower() in hit]


def relations_behind(answer: dict) -> set[str]:
    """Every relation an answer's checks read: its models, their sources and its controls' tables."""
    out = {str(m).lower() for m in [*(answer.get("models") or []), *(answer.get("sources") or [])]}
    drill = answer.get("drill") or {}
    for sql in [drill.get("sql"), *(a.get("sql") for a in drill.get("also") or []), *(c.get("sql") for c in answer.get("controls") or [])]:
        if sql:
            out |= table_refs(str(sql))[0]
    out |= {str(ln[s]).lower() for ln in answer.get("links") or [] for s in ("left", "right")}
    return out


def data_until(answer: dict, one: Callable[[str], Any], project_dir: Path | None = None) -> date | None:
    """The day an answer without time in it is about: the last date in the data that it counts up to.

    Such an answer measures what is overdue or recent on the newest date of
    its own tables, and its controls, the rows behind it and its models in
    ``project_dir`` say which:
    ``(SELECT MAX(invoice_date) FROM bronze.acc_invoice)``. ``one`` gives the
    value a query returns, or None. None when the answer names no such date.
    """
    asked: dict[str, None] = {}
    texts = [c.get("sql") for c in answer.get("controls") or []] + [(answer.get("drill") or {}).get("sql")]
    for name in (answer.get("models") or []) if project_dir is not None else []:
        file = Path(project_dir) / "transform" / f"{str(name).replace('.', '/', 1)}.sql"
        texts.append(sql_body(file.read_text(encoding="utf-8")) if file.is_file() else None)
    for text in filter(None, texts):
        try:
            tree = sqlglot.parse_one(re.sub(r"\$\w+", "NULL", str(text)), read="duckdb")
        except sqlglot.errors.SqlglotError:
            continue
        for select in tree.find_all(exp.Select):
            whole = select is not tree and len(select.expressions) == 1 and not (select.args.get("where") or select.args.get("group"))
            newest = select.find(exp.Max) if whole else None
            table = select.find(exp.Table)
            columns = list(newest.find_all(exp.Column)) if newest else []
            if table is None or not table.db or len(columns) != 1 or len(list(select.find_all(exp.Table))) != 1:
                continue
            asked[f'SELECT MAX({quote_identifier(columns[0].name)}) FROM {quote_path(table.db, table.name)}'] = None
    # Text when it was read for a page. A number is no date: the newest of a year or an amount.
    today = date.today()
    return max((d for v in map(one, asked) if (d := day_of(v)) and d <= today), default=None)


def as_of(conn, answer: dict, user: dict, project_dir: Path | None = None) -> date | None:
    """:func:`data_until` as ``user`` reads the data."""
    def one(sql: str) -> Any:
        try:
            rows = read_rows(conn, sql, user)["rows"]
        except MaskedColumnAccessError:
            return None
        return rows[0][0] if rows else None

    return data_until(answer, one, project_dir)


def standing(conn, project_dir: Path | None, answer: dict, user: dict, title: str | None = None,
             metrics: dict | None = None) -> dict:
    """What an answer without time in it is about: ``{"as_of": the day it stands at, "about": (kind, first day)}``.

    The day or the period its name or question gives. When they give none, the last date in the data that it counts
    up to, else the day its data was loaded, and with ``metrics`` the dates it is added up over in ``held``, and those
    it is held against in ``held_before``. The day and the period are both
    None when the question names more than one time: no single date is then true of the number, and its name says
    which one it is.
    """
    from havn.engine.wizard.meetings import meeting

    metric = spec_of(answer).metric.lower()
    named = [title or pick(answer.get("title"), "nb"), column_labels(answer, "nb").get(metric), answer.get("goal")]
    for text in named:
        if text and (found := fixed_dates.the_time(text)):
            kind, first, _ = found
            return {"as_of": first, "about": None} if kind == "day" else {"as_of": None, "about": (kind, first)}
    if fixed_dates.names_a_time(*named) or answer.get("fixed_time"):
        return {"as_of": None, "about": None}
    if project_dir is not None and (whole := _taken_from(project_dir, answer)) and not (metrics and held(conn, answer, metrics, user)):
        # One number is of the time the answer it comes from is about.
        return standing(conn, project_dir, whole, user, metrics=metrics)
    day = as_of(conn, answer, user, project_dir)
    if day is None and project_dir is not None:
        loaded = meeting.loaded_at(conn, project_dir, answer)
        day = loaded.date() if loaded is not None else None
    if not metrics:
        return {"as_of": day, "about": None}
    stretch, before = held(conn, answer, metrics, user) or (None, None)
    return {"as_of": day, "about": None, "held": stretch, "held_before": before}


def _taken_from(project_dir: Path, answer: dict) -> dict | None:
    """The answer a number put together by hand was taken from, about that number alone, or None when it is gone."""
    name = spec_of(answer).metric
    try:
        whole = load_answer(project_dir, str(answer["number_of"])) if answer.get("number_of") else None
    except (KeyError, ValueError):
        return None
    if whole is None or whole.get("number_of") or name not in spec_of(whole).metrics:
        return None
    return {**whole, "spec": {**whole["spec"], "metrics": [name, *(m for m in spec_of(whole).metrics if m != name)]}}


def held(conn, answer: dict, metrics: dict, user: dict) -> tuple[list[date], list[date] | None] | None:
    """The first day and the day after the last one of what a number is added up over, when no period was asked for,
    and the same of an earlier stretch it is held against.

    Whole months where the data has one date a month. None for a number that is not added up over dates, such as what
    is owed now.
    """
    from havn.engine.dashboards.reader import Reader, day_after

    reader = Reader(conn, answer, metrics, user)
    if reader.grain:
        return None
    if not reader.dated:
        return _held_behind(conn, answer, user)
    try:
        days = [d for d, _ in reader.series("day")]
    except Exception:  # noqa: BLE001 - the figure still shows, with the day it stands at
        logger.warning("The dates behind answer %s could not be read", answer.get("slug"), exc_info=True)
        return None
    if not days:
        return None
    unit = stands_for(days, reader.metrics[reader.metric].time_dimension)
    return [days[0], day_after(days[-1], unit)], None


def _held_behind(conn, answer: dict, user: dict) -> tuple[list[date], list[date] | None] | None:
    """:func:`held` for a number whose table has no date left in it: from the first to the last day of all the rows behind it.

    Rows from the same months of two years, and of no month between them, are two stretches."""
    drill = answer.get("drill") or {}
    if drill.get("aggregate") not in ("sum", "count", "ratio") or answer.get("balance"):
        return None
    try:
        tree = sqlglot.parse_one(str(drill["sql"]), read="duckdb")
    except (KeyError, sqlglot.errors.SqlglotError):
        return None
    if not isinstance(tree, exp.Select) or tree.args.get("limit") or tree.args.get("group"):
        return None
    given = (exp.Parameter, exp.Placeholder)
    if where := tree.args.get("where"):
        # Without the name that was pressed: the rows of all of them.
        kept = [c for c in ([*where.this.flatten()] if isinstance(where.this, exp.And) else [where.this]) if not c.find(*given)]
        tree.set("where", exp.Where(this=exp.and_(*kept)) if kept else None)
    names = [n.lower() for n in tree.named_selects]
    dates = [n for n in names if n.endswith(("date", "day_or_none", "dato")) or n in ("day", "dato")]
    # What is owed is counted on a day, not over the days its bills are from.
    if tree.find(*given) or len(dates) != 1 or any(DUE.search(n) for n in names):
        return None
    tree.set("order", None)
    day = exp.column(dates[0], quoted=True)
    behind = tree.subquery("behind").sql(dialect="duckdb")
    shown = day.sql(dialect="duckdb")
    try:
        rows = read_rows(conn, f"SELECT date_trunc('month', {shown}), MIN({shown}), MAX({shown}) FROM {behind} GROUP BY 1 ORDER BY 1", user)["rows"]
    except Exception:  # noqa: BLE001 - the figure still shows, with the day it stands at
        logger.warning("The dates of the rows behind answer %s could not be read", answer.get("slug"), exc_info=True)
        return None
    found = [[day_of(v) for v in r] for r in rows if None not in r]
    if not found:
        return None
    months = [m for m, _, _ in found]
    gaps = [i for i, (a, b) in enumerate(zip(months, months[1:]), 1) if add_months(a, 1) != b]
    if len(gaps) == 1 and gaps[0] * 2 == len(months) and [add_months(m, 12) for m in months[:gaps[0]]] == months[gaps[0]:]:
        now, then = found[gaps[0]:], found[:gaps[0]]
        end = add_months(now[-1][0], 1)
        # The first of the months that has only its last days in it is not a whole one, and neither is one that is running.
        return [now[0][0], end if end <= date.today() else now[-1][2] + timedelta(days=1)], [then[0][0], add_months(then[-1][0], 1)]
    return [found[0][1], found[-1][2] + timedelta(days=1)], None


def is_limited(conn, project_dir: Path, relations: Iterable[str], user: dict) -> bool:
    """Whether a masking or row policy limits ``user`` on one of ``relations`` or a table under it.

    A name that everybody sees as stars changes no number, and does not count. A number hidden from everybody follows
    into what is made of it, so only the relation itself is looked at. See :mod:`.hidden`.
    """
    policies = policies_for(conn, project_dir, user)
    if not policies.subject_to_policies:
        return False
    masked: dict[bool, set] = {True: set(), False: set()}
    for p in policies.masks:
        if p["method"] != STAND_IN:
            masked[p.get("origin") == SIMPLE_VIEW].add((p["schema_name"].lower(), p["table_name"].lower()))
    limited = masked[False] | set(policies.rows) | set(policies.opaque)
    for name in relations:
        schema, _, table = name.partition(".")
        key = (schema, table)
        if key in limited or key in masked[True] or limited & set(policies.snapshot.catalog.closure(key)):
            return True
    return False


def shown_checks(conn, project_dir: Path, checks: list[dict], answer: dict, user: dict, locale: str, day: Any = None) -> list[dict]:
    """``checks`` in ``locale``, as ``user`` may see them, about the period that begins on ``day`` or else the newest.

    The checks compare totals over every row, read as the system. Someone a
    masking or row policy limits on any table behind the answer gets which
    checks there are and how they went, without the figures or names in them.
    So does everybody where a group is of too few persons.
    """
    from havn.engine.wizard.copy import pick, t

    # What is worked out per period is said of the one the page shows.
    checks = [{k: v for k, v in c.items() if k != "periods"} | ({"detail": by_period.said(
        c["periods"], str(day or answer.get("period") or max(c["periods"]["values"]))[:10], locale, pick(c["periods"].get("tail"), locale))}
        if c.get("periods") else {}) for c in checks]
    # The same sum is a part of two numbers in one answer, and is checked for both. It is said once.
    once: dict[tuple, dict] = {}
    for c in in_locale(checks, locale):
        once.setdefault((str(c.get("label")), c.get("status"), str(c.get("detail"))), c)
    checks = list(once.values())
    if any(c.get("status") == "fail" for c in checks) and written_for.changed(project_dir, answer):
        # They hold the new calculation against the old one. That is news about the calculation, and no error in it.
        checks = [{"id": "calculation_changed", "label": t("check.calculation_changed", locale), "status": "warn"},
                  *({**c, "status": "warn"} if c.get("status") == "fail" else c for c in checks)]
    checks += _lost(conn, project_dir, answer, locale)
    checks += own_totals.checks(conn, partial(_behind, project_dir, answer), locale)
    return _as_seen(conn, project_dir, checks, answer, user, locale)


def _as_seen(conn, project_dir: Path, checks: list[dict], answer: dict, user: dict, locale: str) -> list[dict]:
    if checks and (is_limited(conn, project_dir, relations_behind(answer), user) or hidden.of_answer(conn, project_dir, answer, {})
                   or small_groups.keeps_back(conn, project_dir, answer, user)):
        return [_without_figures(c, locale) for c in checks]
    return checks


def loaded_checks(conn, project_dir: Path, answer: dict, user: dict, locale: str) -> list[dict]:
    """Whether everything behind ``answer`` was loaded, as its sources' own totals say it. Empty when nobody has compared them."""
    return _as_seen(conn, project_dir, own_totals.checks(conn, partial(_behind, project_dir, answer), locale), answer, user, locale)


#: What a check may say of a calculation without a figure, a name or a value in it.
_ONLY_WORDS = ("not_row_by_row", "out_of_step", "due_day_early", "zero_everywhere", "comparison_uneven", "not_checked", "parts_unused", "sources_some")


def _only_words(check: dict, locale: str) -> bool:
    from havn.engine.wizard.copy import t

    return check.get("detail") in [t(f"check.{key}", locale) for key in _ONLY_WORDS]


def _without_figures(check: dict, locale: str) -> dict:
    """``check`` for somebody who may not read what it compared. The label says what holds when it passes, so a warning
    keeps its reason where that is only words: "Every source is checked" alone says the opposite of what was found."""
    from havn.engine.wizard.copy import t

    if check.get("id") == "sources" and check.get("status") == "warn":
        check = {**check, "detail": t("check.sources_some", locale)}
    return {k: check[k] for k in ("id", "label", "status", *(("detail",) if _only_words(check, locale) else ())) if k in check}


def tell_figures(checks: list[dict], locale: str) -> bool:
    """Whether the reader of ``checks`` (:func:`shown_checks`) was given what they compared."""
    return any("detail" in c and not _only_words(c, locale) for c in checks)


def _reads_behind(project_dir: Path, answer: dict) -> dict[str, list[str]]:
    """Every table the answer is made of, however far back, and what each of them reads."""
    from havn.engine.transform.discovery import discover_all_models

    reads = {m.full_name.lower(): [d.lower() for d in m.depends_on] for m in discover_all_models(project_dir)}
    seen: set[str] = set()
    left = [*(str(m).lower() for m in answer.get("models") or []), *(str(s).lower() for s in answer.get("sources") or [])]
    while left:
        if (name := left.pop()) not in seen:
            seen.add(name)
            left += reads.get(name, [])
    return {name: reads.get(name, []) for name in seen}


def _behind(project_dir: Path, answer: dict) -> set[str]:
    return set(_reads_behind(project_dir, answer))


def _joined_behind(project_dir: Path, answer: dict) -> set[str]:
    """The answer's models, and every model behind them that puts tables together. An empty column in one that reads
    a single table may be one the answer has no use for."""
    own = {str(m).lower() for m in answer.get("models") or []}
    return own | {name for name, reads in _reads_behind(project_dir, answer).items() if len(reads) > 1}


def _lost(conn, project_dir: Path, answer: dict, locale: str) -> list[dict]:
    """A note for each column behind the answer that lost its values: the checks may read the same empty column, and agree."""
    from havn.engine.anomaly import lost_values
    from havn.engine.wizard.copy import t

    try:
        found = lost_values(conn)
        behind = _joined_behind(project_dir, answer) if found else set()
        found = [f for f in found if f["model"].lower() in behind]
    except Exception:  # noqa: BLE001 - the answer is what the page is for
        logger.warning("Whether a table behind %s lost values could not be told", answer.get("slug"), exc_info=True)
        return []
    return [{
        "id": f"lost_{i}", "status": "warn", "label": t("check.lost_values", locale),
        "detail": t("check.lost_all" if f["share"] >= 100 else "check.lost_more", locale, column=f["column"], table=f["model"]),
        "left": "",
    } for i, f in enumerate(found)]


def put_right(found: list[dict] | None, locale: str, *, figures: bool) -> list[str]:
    """What failed while the answer was made and what was changed, a line for each. Without ``figures`` no amount is in it."""
    from havn.engine.wizard.copy import pick, t

    out = []
    for f in found or []:
        detail = pick(f.get("detail"), locale) if figures else None
        out.append(" ".join(filter(None, [
            f"{pick(f.get('label'), locale)}: {str(detail).rstrip('.')}." if detail else f"{pick(f.get('label'), locale)}.",
            pick(f.get("changed"), locale) or t("repair.done", locale)])))
    return out


def checked_against(project_dir: Path, answer: dict, checks: list[dict], sources: Any, locale: str) -> list[str]:
    """What the controls that agree were read from, as a person says it: "regnskapet", or a spreadsheet's own name."""
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard.copy import COPY, t
    from havn.engine.wizard.flows.new_source import source_label

    agreed = {str(c.get("id")) for c in checks if c.get("status") == "pass"}
    known, out = project_sources(project_dir), []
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


def holding(conn, live: bool = False) -> Callable[[str], str] | None:
    """What makes a checked query read what the pages show: the locked months, and the books as they stood on a day. None when neither is asked for."""
    holds = [h for h in (past_balances.holder(conn), None if live else locked_months.holder(conn)) if h]
    return (lambda q: reduce(lambda said, h: h(said), holds, q)) if holds else None


def read_rows(conn, sql: str, user: dict, *, params: dict | None = None, limit: int = RESULT_ROW_CAP, live: bool = False) -> dict:
    """Run ``sql`` as ``user`` through the governed read path.

    A locked month has the rows it was locked with, unless what the models say now is asked for (``live``). What is
    owed is as it stood on the day :func:`.past_balances.on` holds for.
    """
    result = run_read_query(conn, sql, user=user, params=params, limit=limit, task_label="simple view", hold=holding(conn, live))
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


def read_answer(conn, answer: dict, metrics: dict, user: dict, locale: str, read: Callable[..., dict] = read_rows) -> dict:
    """The rows of an answer, without the numbers that are about too few persons."""
    got = small_groups.hide(conn, answer, metrics, answer_spec(answer), read(conn, answer_sql(answer, metrics), user), locale)
    first = metrics.get(spec_of(answer).metric)
    got["rows"] = numbered.from_the_first_day(got, answer_spec(answer).order_by, first.week_starts if first else 0)
    return openings.asked_first(answer, got)


def opens(answer: dict) -> list[str]:
    """The answer's metrics that have rows behind each number of theirs: the first, and those ``drill.also`` tells of."""
    drill = answer.get("drill") or {}
    metrics = spec_of(answer).metrics
    if not drill.get("sql") or not metrics:
        return []
    also = {str(a.get("metric")).lower() for a in drill.get("also") or []}
    return [metrics[0], *(m for m in metrics[1:] if m.lower() in also)]


def drill_of(answer: dict, metric: str) -> dict:
    """``answer`` with the rows behind ``metric`` in place of those behind its first number."""
    if metric not in opens(answer):
        raise KeyError(metric)
    drill = answer["drill"]
    how = next((a for a in drill.get("also") or [] if str(a.get("metric")).lower() == metric.lower()), None)
    if how is None:
        return answer
    own = {k: v for k, v in how.items() if v is not None and k != "metric"}
    return {**answer, "drill": {**drill, "denominator_column": None, "scale": None, **own}}


def drill_params(answer: dict, row: dict) -> dict:
    """The drill query's parameters from one answer row (``period`` is the grain column)."""
    grain = spec_of(answer).grain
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
CHECK_FIELDS = ("id", "label", "status", "detail", "left", "right", "difference", "periods", "missing")


def checks_path(project_dir: Path, slug: str) -> Path:
    if not valid_slug(slug):
        raise KeyError(slug)
    return Path(project_dir) / ".havn" / "wizard" / "checks" / f"{slug}.json"


def built_at(conn, models: list[str]) -> dict[str, str | None]:
    """When each model was last built, as text: the snapshot staleness compares against.

    A rule of the company that changed how what is in them is counted is as good as a new build.
    """
    out: dict[str, str | None] = {m: (str(v) if (v := warehouse.last_built(conn, m)) is not None else None) for m in models}
    if changed := past_balances.changed_at(past_balances.project_of(conn), models):
        out["rule.payments"] = changed
    return out


def save_checks(project_dir: Path, slug: str, checks: list[dict], *, built: dict | None = None) -> dict:
    """Store checks with the build times they were made against; a later build makes them stale.

    The text about the figures (:mod:`.explain`) stays: it knows itself what it was written from.
    """
    before = load_checks(project_dir, slug)
    kept, now = before.get("explanations"), now_utc()
    mended = _mended(before, checks, built or {}, now)
    return _write_checks(project_dir, slug, {
        "checked_at": now,
        "built_at": built or {},
        "checks": [{k: c[k] for k in CHECK_FIELDS if k in c} for c in checks],
        **({"mended": mended} if mended else {}),
        **({"explanations": kept} if kept else {}),
    })


def name_source(project_dir: Path, called: dict[str, tuple[str, str]]) -> None:
    """The new name of a source in the words of the stored checks, which were written with the one it had. ``{locale: (old, new)}``."""
    def said(value: Any, old: str, new: str) -> Any:
        return re.sub(rf"(?<!\w){re.escape(old)}(?!\w)", lambda _: new, value) if isinstance(value, str) else value

    def told(value: Any) -> Any:
        return {k: said(v, *called[k]) if k in called else v for k, v in value.items()} if isinstance(value, dict) else value

    folder = Path(project_dir) / ".havn" / "wizard" / "checks"
    for path in folder.glob("*.json") if any(old != new for old, new in called.values()) else ():
        data = load_checks(project_dir, path.stem)
        now = {**data, **{k: [{**c, **{x: told(c[x]) for x in ("label", "detail") if x in c}} for c in data[k]] for k in ("checks", "mended") if data.get(k)}}
        if now != data:
            _write_checks(project_dir, path.stem, now)


def _mended(before: dict, checks: list[dict], built: dict, now: str) -> list[dict]:
    """The checks that did not agree the last time and do now, with what had happened in between."""
    passes = {str(c.get("id")) for c in checks if c.get("status") == "pass"}
    fresh = [{"id": c.get("id"), "label": c.get("label"), "detail": c.get("detail"), "failed_at": before.get("checked_at"), "passed_at": now,
              "after": "update" if built != before.get("built_at") else "check"}
             for c in before.get("checks") or [] if c.get("status") == "fail" and str(c.get("id")) in passes]
    new = {str(c["id"]) for c in fresh}
    return [*(c for c in before.get("mended") or [] if str(c.get("id")) in passes - new), *fresh]


def mended(stored: dict, locale: str, *, figures: bool) -> list[str]:
    """A line for each check that failed once and agrees now: when, and what was done. Without ``figures`` no amount is in it."""
    from havn.engine.wizard.copy import pick, t

    out = []
    for c in stored.get("mended") or []:
        detail = pick(c.get("detail"), locale) if figures else None
        out.append(t(f"check.mended_{c.get('after') or 'check'}", locale, label=str(pick(c.get("label"), locale)).rstrip("."),
                     failed=say_period(str(c.get("failed_at"))[:10], "day", locale), passed=say_period(str(c.get("passed_at"))[:10], "day", locale))
                   + (f" {t('check.mended_was', locale)} {detail}" if detail else ""))
    return out


def save_explanation(project_dir: Path, slug: str, text: dict) -> None:
    """Keep ``text`` beside the answer's checks, one in each language."""
    data = load_checks(project_dir, slug)
    _write_checks(project_dir, slug, {**data, "explanations": {**(data.get("explanations") or {}), text["locale"]: text}})


def drop_explanation(project_dir: Path, slug: str, locale: str) -> None:
    """Leave the text about an answer in ``locale`` out: the page has a sentence of its own."""
    data = load_checks(project_dir, slug)
    if locale in (data.get("explanations") or {}):
        _write_checks(project_dir, slug, {**data, "explanations": {k: v for k, v in data["explanations"].items() if k != locale}})


def explanation_in(stored: dict, locale: str) -> dict | None:
    """The text about an answer in ``locale`` from what :func:`load_checks` returned."""
    return (stored.get("explanations") or {}).get(locale)


def _write_checks(project_dir: Path, slug: str, data: dict) -> dict:
    path = checks_path(project_dir, slug)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return data


def load_checks(project_dir: Path, slug: str) -> dict:
    path = checks_path(project_dir, slug)
    if not path.is_file():
        return {"checked_at": None, "checks": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked_at": None, "checks": []}


def put_back_checks(project_dir: Path, slug: str, kept: dict) -> None:
    """Write again what :func:`load_checks` read before the answer was deleted."""
    _write_checks(project_dir, slug, kept)


def delete_checks(project_dir: Path, slug: str) -> None:
    path = checks_path(project_dir, slug)
    if path.is_file():
        path.unlink()


def as_plan(answer: dict) -> dict:
    """The answer file in the shape :func:`havn.engine.wizard.plans.reconcile.reconcile` reads."""
    return {"title": answer.get("title"), "models": list(answer.get("models") or []),
            "answer": {k: answer.get(k) for k in ("spec", "chart", *ANSWER_EXTRAS)},
            "drill": answer.get("drill") or {}, "controls": answer.get("controls") or [],
            "links": answer.get("links") or [], "accepts_zero": bool(answer.get("accepts_zero"))}
