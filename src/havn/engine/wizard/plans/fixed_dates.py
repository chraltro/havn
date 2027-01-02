"""Dates written into what havn makes, and whether they still hold when newer rows are loaded.

"What did we sell yesterday" is about another day tomorrow, and "costs this
year" about another year in January. Such a question is answered from the
newest date in the data, and never from a date written into the SQL. A date
the question names is another matter: October 2026 stays October 2026.

:func:`names_a_time` finds the dates in the user's own words, and a time without
one, such as Christmas, the plan tells of in ``answer.fixed_time``.
:func:`problems` is what the builder is asked to put right in a new plan, and
:func:`out_of_step` finds a calculation where one part has a year written in
and another follows the newest one. Those agree until the year is over.
:func:`the_time` is the one time a title or a question names, which its number stays at whatever period a page shows.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Iterable

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.wizard.numbers.periods import add_months
from havn.engine.wizard.plans.plan import table_refs

_YEAR = re.compile(r"(?<![\w.,-])(?:19|20)\d{2}(?![\w])")
_DATE = re.compile(r"^\s*((?:19|20)\d{2})-\d{2}(-\d{2})?")
_NAMED = re.compile(
    r"""(?<!\w)(
        jan(uary?|uar)? | feb(ruary?|ruar)? | mar(s|ch)? | apr(il)? | mai | may | jun[ei]? | jul[iy]? | aug(ust)?
      | sept?(ember)? | o[ck]t(ober)? | nov(ember)? | de[cs](ember)?
      | (q|k)[1-4] | [1-4]\.?\s*(kvartal|quarter|tertial) | (first|second|third|fourth|første|andre|tredje|fjerde)\s+(kvartal|quarter|tertial)
      | (uke|week)\s*\d{1,2} | \d{4}-\d{2} | \d{1,2}/\d{1,2} | \d{1,2}\.\s?\d{1,2}(?=\.)
      | (den|per|pr\.?|til|fra|by|on)\s+\d{1,2}\.\s?\d{1,2}
    )(?!\w)""", re.IGNORECASE | re.VERBOSE)
#: Functions that take a year out of a date: beside one of them, 2026 is a year and not an amount.
_YEAR_WORDS = re.compile(r"year|aar|år|yyyy", re.IGNORECASE)
_TIME_WORDS = re.compile(r"date|dato|day|dag|month|maned|måned|year|aar|år|week|uke|period|time|tid", re.IGNORECASE)


def names_a_time(*texts: Any) -> bool:
    """Whether somebody's own words have a day, a week, a month, a quarter or a year in them."""
    said = " ".join(str(t) for t in texts if t)
    return bool(_YEAR.search(said) or _NAMED.search(said))


#: Every month as it is written out or shortened, to its number.
_MONTH_NAMES = {name: i + 1 for i, names in enumerate((
    ("januar", "january", "jan"), ("februar", "february", "feb"), ("mars", "march", "mar"), ("april", "apr"), ("mai", "may"),
    ("juni", "june", "jun"), ("juli", "july", "jul"), ("august", "aug"), ("september", "sept", "sep"), ("oktober", "october", "okt", "oct"),
    ("november", "nov"), ("desember", "december", "des", "dec"))) for name in names}
MONTH = "|".join(sorted(_MONTH_NAMES, key=len, reverse=True))
#: A time that is all of itself: "31. oktober 2026", "oktober 2026", "3. kvartal 2026", "2026".
_WHOLE = [re.compile(p, re.IGNORECASE) for p in (
    rf"(?<!\w)(?P<day>\d{{1,2}})\.? (?P<name>{MONTH})\.? (?P<year>(?:19|20)\d{{2}})(?!\w)",
    rf"(?<!\w)(?P<name>{MONTH})\.? (?P<day>\d{{1,2}}),? (?P<year>(?:19|20)\d{{2}})(?!\w)",
    r"(?<!\w)(?P<day>\d{1,2})[./](?P<month>\d{1,2})[./](?P<year>(?:19|20)\d{2})(?!\w)",
    r"(?<!\w)(?P<year>(?:19|20)\d{2})-(?P<month>\d{2})-(?P<day>\d{2})(?!\w)",
    rf"(?<!\w)(?P<name>{MONTH})\.? (?P<year>(?:19|20)\d{{2}})(?!\w)",
    r"(?<!\w)(?P<quarter>[1-4])\.? ?(?:kvartal|quarter) (?P<year>(?:19|20)\d{2})(?!\w)",
    r"(?<!\w)[qk](?P<quarter>[1-4]) (?P<year>(?:19|20)\d{2})(?!\w)",
    r"(?<![\w.,-])(?P<year>(?:19|20)\d{2})(?!\w)")]
#: Before a date these make it the end of a stretch, and not the time itself.
_OPEN = re.compile(r"\b(fra|siden|etter|før|mot|enn|til|from|since|after|before|against|than|versus|vs\.?|to|until)( og med)?\s*$", re.IGNORECASE)


#: "Sales per month against last year" and "than in the same month last year" are of this one, or of the page's time.
_COMPARED = re.compile(_OPEN.pattern + r"|\b(med|with|to|samme|tilsvarende|same|corresponding)( (dag|uke|måned|kvartal|periode|tid|day|week|month|"
                       r"quarter|period|time))?( (in|of))?\s*$", re.IGNORECASE)


def the_time(*texts: Any) -> tuple[str, date, date] | None:
    """``(kind, first day, day after the last)`` of the one time somebody's words name in full, else None.

    ``kind`` is day, month, quarter or year. Two times, a stretch between them
    or a month without its year is not one time.
    """
    found: set[tuple[str, date, date]] = set()
    for text in (str(t) for t in texts if t):
        for pattern in _WHOLE:
            for m in pattern.finditer(text):
                if _OPEN.search(text[: m.start()]):
                    return None
                at = m.groupdict()
                try:
                    month = _MONTH_NAMES[at["name"].lower()] if at.get("name") else int(at.get("month") or 0)
                    if at.get("quarter"):
                        month = 3 * int(at["quarter"]) - 2
                    first = date(int(at["year"]), month or 1, int(at.get("day") or 1))
                except ValueError:
                    return None
                kind = "day" if at.get("day") else "quarter" if at.get("quarter") else "month" if month else "year"
                end = first + timedelta(days=1) if kind == "day" else add_months(first, {"month": 1, "quarter": 3, "year": 12}[kind])
                found.add((kind, first, end))
            text = pattern.sub(" ", text)
        if names_a_time(text):
            return None
    return found.pop() if len(found) == 1 else None


#: "januar til november 2026": both months are of the one year named.
_MONTHS = re.compile(rf"(?<!\w)(?P<first>{MONTH})\.?\s?(?:til og med|til|og med|to|through|[-–])\s?(?P<last>{MONTH})\.? (?P<year>(?:19|20)\d{{2}})(?!\w)",
                     re.IGNORECASE)
_BETWEEN = re.compile(r"\b(fra|siden|mellom|from|since|between)\b|\b(?:19|20)\d{2}\s*(?:(?:til og med|til|to|through)\s*(?=\w)|[-–]\s*(?=(?:19|20)\d{2}))", re.IGNORECASE)
#: Times that move with the calendar. This year against the last is about this year, so the newer of two stands first.
_MOVING = [(re.compile(p, re.IGNORECASE), kind) for p, kind in (
    (r"\bforrige regnskapsår|\b(last|previous) (financial|fiscal) year\b", "last_book_year"),
    (r"\b(dette |i )?regnskapsåret\b(?!\s*\d)|\b(this|the|current) (financial|fiscal) year\b(?!\s*\d)", "book_year"),
    (r"\bsiste (12|tolv) (måneder|måned)|\b(last|past) (12|twelve) months|\bsiste år(et)?\b|\b(the last|the past|past) year\b", "last12"),
    (r"\bi år\b|\bdette året\b|\bthis year\b|\byear to date\b", "this_year"),
    (r"\bi fjor\b|\bforrige år\b|\blast year\b|\bprevious year\b", "last_year"),
    (r"\bdenne måneden\b|\bthis month\b", "month"),
    (r"\bforrige måned\b|\blast month\b|\bprevious month\b", "month_before"),
    (r"\bi går\b|\byesterday\b", "day"))]


def window_of(title: str, today: date, last: date | None) -> str | None:
    """The period of a dashboard (:mod:`havn.engine.dashboards.windows`) that ``title`` names, None when it names none.

    A number called "Resultat oktober 2026" is that of October 2026 whatever period the page shows, and one called
    "Omsetning i 2026 mot 2025" is that of 2026. ``last`` is the newest day there are numbers for.
    """
    if m := _MONTHS.search(title):
        year = int(m["year"])
        first, end = (date(year, _MONTH_NAMES[m[k].lower()], 1) for k in ("first", "last"))
        return f"{first}_{add_months(end, 1) - timedelta(days=1)}" if first <= end else None
    found, text = [], title
    for pattern in _WHOLE:
        for m in pattern.finditer(text):
            if not _OPEN.search(text[: m.start()]) and (one := the_time(m[0])):
                found.append(one)
        text = pattern.sub(" ", text)
    if found:
        if _BETWEEN.search(title):
            return None
        kind, first, _ = max(found, key=lambda f: f[1])
        return {"day": f"{first}_{first}", "month": f"{first:%Y-%m}", "quarter": f"{first.year}-Q{(first.month + 2) // 3}",
                "year": str(first.year)}[kind]
    for pattern, kind in _MOVING:
        if all(_COMPARED.search(title[: m.start()]) for m in pattern.finditer(title)):
            continue
        at = last or today
        return {"day": f"{at}_{at}", "month": f"{today:%Y-%m}", "month_before": f"{add_months(today, -1):%Y-%m}"}.get(kind, kind)
    return None


#: A sentence about which stretch of time a number is of. The page says that itself, and a page can be set to another.
_WHICH_PERIOD = re.compile(
    r"\b(ingen|no)\b[^.]{0,20}\b(periode|period|tidsrom|time ?frame|dato|dates?)\b[^.]*\b(valgt|oppgitt|nevnt|angitt|bestemt|chosen|given|named|specified|stated|picked|mentioned|asked)\b"
    r"|\b(gjelder|dekker|omfatter|covers|applies to|is for|spans)\b[^.]*\b(hele (perioden|tidsrommet)|(whole|entire|full) period)\b", re.IGNORECASE)
#: A word for a day, a week, a month or a year that is another one later.
_ANOTHER_LATER = re.compile(
    r"\bi (går|dag|år|fjor)\b|\b(denne|forrige|siste|inneværende) (uken?|måneden?|kvartalet?|året?)\b"
    r"|\b(yesterday|today)\b|\b(this|last|the current|the latest) (week|month|quarter|year)\b", re.IGNORECASE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[\"«“(]?[A-ZÆØÅ])")


def _with_a_date(sentence: str) -> bool:
    return any(p.search(sentence) for p in _WHOLE)


def without_the_period(text: str) -> str:
    """``text`` without its sentences about which period a number is of, and those that say which date "yesterday" is.

    Such a sentence was true of the number the day it was first calculated. Under the same answer on a page set to
    another year, or on the next day, it is not. Other sentences with a date in them stand: they are about the data.
    """
    return " ".join(s for s in _SENTENCES.split(text) if not _WHICH_PERIOD.search(s) and not (
        _ANOTHER_LATER.search(s) and _with_a_date(s)))


def without_another_time(text: str | None, answer: dict, start: date | None, end: date | None) -> str | None:
    """``text`` about ``answer`` without its sentences on one month, year or day outside ``start`` up to ``end``.

    "October 2026 is shown first" was written when October was the newest month, and stands wrong over November's
    number. An answer called by a time is of that one wherever it stands, and keeps every sentence.
    """
    title = answer.get("title")
    if not text or start is None or end is None or names_a_time(*(title.values() if isinstance(title, dict) else [title])):
        return text
    return " ".join(s for s in _SENTENCES.split(text) if not (at := the_time(s)) or at[1] < end and start < at[2]) or None


#: A year as a planner puts it into a sentence, and how it is said without one: this year, the year before.
_IN_YEAR = {"nb": (r"\b(?:i|for|i løpet av)\s+", "i år", "i fjor"), "en": (r"\b(?:in|for|during)\s+", "this year", "last year")}


def without_the_year(raw: dict, text: str, today: date) -> None:
    """Takes this year and the last out of a proposed dashboard, where the owner's ``text`` named no time.

    A dashboard opened with the period 2026 shows 2026 for good. One opened with this year goes on to the next.
    """
    if names_a_time(text):
        return
    years = {str(today.year): "this_year", str(today.year - 1): "last_year"}
    raw["period"] = years.get(str(raw.get("period") or ""), raw.get("period"))
    for tile in raw.get("tiles") or []:
        if not isinstance(tile, dict):
            continue
        for key in ("question", "title"):
            for before, this, last in _IN_YEAR.values():
                for year, said in ((today.year, this), (today.year - 1, last)):
                    if isinstance(tile.get(key), str):
                        tile[key] = re.sub(rf"{before}{year}\b(?![-./]\d)", said, tile[key], flags=re.IGNORECASE)


def asked_in(answer: dict) -> list[str]:
    """What the user wrote and chose for an answer, and what it is called."""
    title = answer.get("title")
    return [str(x) for x in (answer.get("goal"), answer.get("question"),
                             *(c.get("answer") for c in answer.get("clarifications") or [] if isinstance(c, dict)),
                             *(title.values() if isinstance(title, dict) else [title])) if x]


def with_the_data(answer: dict) -> dict:
    """A saved answer whose period follows the data, where the question named none.

    The period was then the newest one on the day the answer was made. The
    figure is of the newest one there is now, and a comparison is between the
    newest period that is over and the one as far before it as when it was made.
    """
    if not (answer.get("period") or answer.get("comparison")) or not asked_in(answer) or answer.get("fixed_time") or names_a_time(*asked_in(answer)):
        return answer
    out = {k: v for k, v in answer.items() if k != "period"}
    if isinstance(answer.get("comparison"), dict):
        out["comparison"] = {**answer["comparison"], "moves": True}
    return out


# ---------------------------------------------------------------------------
# What SQL says about dates
# ---------------------------------------------------------------------------


def _parsed(sql: str):
    try:
        return sqlglot.parse_one(re.sub(r"\$\w+", "NULL", str(sql or "")), read="duckdb")
    except (sqlglot.errors.SqlglotError, RecursionError):
        return None


def years_in(sql: str) -> set[int]:
    """The years of the dates written into ``sql``."""
    tree = _parsed(sql)
    if tree is None:
        return set()
    out: set[int] = set()
    for literal in tree.find_all(exp.Literal):
        if literal.is_string:
            if m := _DATE.match(literal.this):
                out.add(int(m[1]))
            continue
        if not re.fullmatch(r"(19|20)\d{2}", literal.this):
            continue
        made = isinstance(literal.parent, (exp.DateFromParts, exp.Anonymous)) and "date" in literal.parent.sql().lower()
        beside = literal.find_ancestor(exp.Predicate) if not made else None
        if made or (beside is not None and _YEAR_WORDS.search(beside.sql(dialect="duckdb"))):
            out.add(int(literal.this))
    return out


def follows_the_newest(sql: str) -> bool:
    """Whether ``sql`` picks its rows by the newest date there is, or by today."""
    tree = _parsed(sql)
    if tree is None:
        return False
    if next(tree.find_all(exp.CurrentDate, exp.CurrentTimestamp), None) is not None:
        return True
    for select in tree.find_all(exp.Select):
        shown = [e.unalias() for e in select.expressions]
        if select is tree or not shown or select.args.get("group"):
            continue
        if all(next(e.find_all(exp.Max), None) is not None for e in shown) and any(
                _TIME_WORDS.search(e.sql(dialect="duckdb")) for e in shown):
            return True
    return False


def picks_the_newest(sql: str) -> bool:
    """Whether ``sql`` leaves out rows older than the newest there are. "Up to the newest day" leaves nothing out: the
    rows of the year before, moved on by a year, have to stop there."""
    tree = _parsed(sql)
    if tree is None:
        return False
    for cond in list(tree.find_all(exp.LTE, exp.GTE)):
        limit, of = (cond.expression, cond.this) if isinstance(cond, exp.LTE) else (cond.this, cond.expression)
        if next(limit.find_all(exp.Max), None) is not None and next(of.find_all(exp.Max), None) is None:
            cond.replace(exp.true())
    return follows_the_newest(tree.sql(dialect="duckdb"))


#: A year, a month or the last twelve months. A single day or a week of its own is something else.
_STRETCH = re.compile(r"\byear\(|\('(year|month)'|\bextract\((year|month)\b|interval '?(12'? months?|1'? years?)\b", re.IGNORECASE)


def drops_older(sql: str) -> bool:
    """Whether ``sql`` keeps only the rows of the newest year, month or twelve months, or of the ones before.

    What is right on the page that asked is empty on a dashboard that is set to another year.
    """
    tree = _parsed(sql)
    # Some months of a year, such as those of the summer, are what the question is about and no stretch up to now.
    if tree is None or any(next(p.find_all(exp.Month), None) and not next(p.find_all(exp.Max), None) for p in tree.find_all(exp.Between, exp.In)):
        return False
    newest = {e.alias_or_name.lower() for s in tree.find_all(exp.Select) if s is not tree for e in s.expressions
              if e.alias_or_name and next(e.find_all(exp.Max), None) is not None}

    def all_of(cond: Any) -> Iterable[Any]:
        cond = cond.unnest() if isinstance(cond, exp.Paren) else cond
        return [*all_of(cond.left), *all_of(cond.right)] if isinstance(cond, exp.And) else [cond]

    where = [w.this for w in tree.find_all(exp.Where)] + [j.args["on"] for j in tree.find_all(exp.Join) if j.args.get("on")]
    for cond in (c for w in where for c in all_of(w)):
        # Up to the newest day leaves nothing out.
        if isinstance(cond, (exp.EQ, exp.GT, exp.GTE, exp.Between, exp.In)) and _STRETCH.search(cond.sql(dialect="duckdb")) and (
                next(cond.find_all(exp.Max, exp.CurrentDate), None) is not None or any(c.name.lower() in newest for c in cond.find_all(exp.Column))):
            return True
    return False


def _reads(sql: str) -> set[str]:
    return table_refs(re.sub(r"\$\w+", "NULL", sql))[0]


def _below(queries: dict[str, str], names: Iterable[str], own: dict[str, str]) -> dict[str, str]:
    """The SQL of the models among ``names`` that are not ``own``, and of those they read."""
    out: dict[str, str] = {}
    queue = list(names)
    while queue:
        name = queue.pop()
        if name in queries and name not in own and name not in out:
            out[name] = queries[name]
            queue += _reads(out[name])
    return out


def parts_of_plan(plan: dict, queries: dict[str, str]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """``(the plan's own models, the models it builds on, its checks and the rows behind it)``, each by name."""
    from havn.engine.wizard.plans.plan import model_name, sql_body

    own = {name: sql_body(str(f.get("content") or "")) for f in plan.get("files") or []
           if isinstance(f, dict) and (name := model_name(str(f.get("path") or "")))}
    own = own or {str(m).lower(): queries[str(m).lower()] for m in plan.get("models") or [] if str(m).lower() in queries}
    drill = plan.get("drill") or {}
    checks = {f"control {c.get('id')}": str(c.get("sql") or "") for c in plan.get("controls") or [] if isinstance(c, dict)}
    checks.update({f"the rows behind {a.get('metric')}": str(a["sql"]) for a in drill.get("also") or [] if a.get("sql")})
    if drill.get("sql"):
        checks["drill.sql"] = str(drill["sql"])
    read = set().union(*(_reads(s) for s in (*own.values(), *checks.values())), set())
    return own, _below(queries, read, own), checks


def out_of_step(plan: dict, queries: dict[str, str]) -> list[str]:
    """Where one part of a calculation has a year written in, and another follows the newest date.

    ``plan`` has ``files``, or the names of its ``models``, and ``queries`` is the SQL of every silver and gold
    model there is. The parts agree now, and not when rows of the next year have been loaded.
    """
    own, below, checks = parts_of_plan(plan, queries)
    known = set().union(*(years_in(s) for s in (*own.values(), *below.values())), set())
    moving = [name for name, sql in {**own, **below}.items() if follows_the_newest(sql)]
    out = []
    for name, sql in checks.items():
        years = years_in(sql)
        if years and moving and not years & known:
            out.append(f"{name} has {_listed(years)} written in, while {', '.join(moving)} follows the newest date in the "
                       "data: pick its rows with the same expression as the model, on the table it reads, so that both move together")
    fixed = {name: years for name, sql in (own or checks).items() if (years := years_in(sql))}
    newest = [n for n in moving if n in below and not years_in(below[n])]
    if fixed and newest:
        out.append(f"{', '.join(sorted(fixed))} has {_listed(set().union(*fixed.values()))} written in and builds on "
                   f"{', '.join(newest)}, which keeps only the newest period: read a table that holds every period instead")
    return out


def of_another_time(plan: dict, queries: dict[str, str]) -> set[str]:
    """The ids of the controls that hold every date there is, or things as they are now, beside a number of a stated date.

    What is unpaid today of the bills from before 31 October is no control of what was unpaid on 31 October, and a
    difference between the two says nothing about either.
    """
    own, below, checks = parts_of_plan(plan, queries)
    years = set().union(*(years_in(s) for s in own.values()), set())
    title = plan.get("title")
    dated = names_a_time(*(title.values() if isinstance(title, dict) else [title])) and any(
        years_in(s) for s in (*own.values(), *below.values()))
    return {name.removeprefix("control ") for name, sql in checks.items() if name.startswith("control ") and (
        (years and not any(str(y) in sql for y in years) and not follows_the_newest(sql)) or (dated and _as_it_is_now(sql)))}


#: What the accounts keep as it is today, whatever date the row has.
_NOW = re.compile(r"outstanding|unpaid|open_?(amount|balance)|remaining|utest[åa]end|ubetalt|gjenst[åa]|rest_?bel[øo]p", re.IGNORECASE)


def _as_it_is_now(sql: str) -> bool:
    """Whether ``sql`` picks rows up to a date written in and adds up what is left on them today."""
    tree = _parsed(sql)
    return tree is not None and bool(years_in(sql)) and any(
        _NOW.search(c.name) for s in tree.find_all(exp.Sum) for c in s.find_all(exp.Column))


def _only_the_newest(plan: dict, queries: dict[str, str]) -> list[str]:
    """The models that throw away older rows the source has. Which time an answer is of belongs to the answer, and a dashboard may show another."""
    answer = plan.get("answer") or {}
    if answer.get("balance") and not spec_of(answer).grain:
        return []
    own, below, _ = parts_of_plan(plan, queries)
    how = ("answer.comparison picks the periods" if answer.get("comparison") else
           'say the time the question names in answer.window ("this_year", "last_year", "last12", "this_month", "last_month", "yesterday", "last_week", ...)')
    return [f"{name} keeps only the newest year or month: let it hold every date there is, and {how}" for name, sql in own.items() if drops_older(sql)] + [
        f"{name} keeps only the newest year or month, and the plan reads it: read a table that holds every date there is" for name, sql in below.items() if drops_older(sql)]


def _listed(years: set[int]) -> str:
    return ", ".join(str(y) for y in sorted(years))


def problems(plan: dict, queries: dict[str, str], said: Iterable[str], today: date) -> list[str]:
    """What in a new plan will be wrong when newer rows are loaded, for the builder to put right."""
    out = out_of_step(plan, queries) + _only_the_newest(plan, queries)
    if (plan.get("answer") or {}).get("fixed_time") or names_a_time(*said):
        return out
    own, _, checks = parts_of_plan(plan, queries)
    recent = {today.year - 1, today.year, today.year + 1}
    for name, sql in {**own, **checks}.items():
        if years := years_in(sql) & recent:
            out.append(f"{name} has {_listed(years)} written in, and the question names no date: take it from the newest date "
                       "in the data, such as (SELECT MAX(invoice_date) FROM the table), so that the answer is right next year too")
    answer = plan.get("answer") or {}
    if answer.get("period"):
        out.append("answer.period is a fixed date and the question names none: leave it out, the newest period is shown first by itself")
    return out
