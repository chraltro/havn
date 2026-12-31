"""Yesterday, the same everywhere: which sales a day is told by, whether it has been loaded, and whether it was a good one.

A company with a web shop and books has two sales a day that differ, and both
are right. A day is told by the web shop's, which are there the next morning;
where a number is of the books, it says so.

Module map:

- :func:`.missing_budget`: that yesterday is not loaded yet, and when it will be.
- :func:`loading`: which jobs load a source.
- :func:`usual`: "3 200 kr mer enn en vanlig søndag. Forrige søndag: 9 400 kr."
- :func:`basis`: whether an amount is with VAT, by what it is called.
- :func:`whose`: which of the two an answer is of, when the company has both.
- :func:`left`: "Igjen etter innkjøp og frakt: 12 400 kr".
- :func:`newest`: what a load brought, as what was sold on the newest day.
- :func:`loaded_at`: when the tables behind an answer were last loaded.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any, Iterable

from havn.engine.currency import project_currency
from havn.engine.orchestration.jobs import discover_jobs
from havn.engine.starts import job_next_run
from havn.engine.wizard import sessions
from havn.engine.wizard import library, warehouse
from havn.engine.wizard.numbers import money
from havn.engine.wizard.numbers.figures import day_of, say_period

logger = logging.getLogger("havn.wizard")

SHOP, BOOKS = "shop", "books"
#: The table and the day of the sales each shape gives.
SALES = {"webshop.v1": (SHOP, "bronze.shop_order", "order_date"), "accounting.v1": (BOOKS, "bronze.acc_invoice", "invoice_date")}
#: A usual Sunday is the middle one of the last eight, and there have to be four of them.
_WEEKS, _FEWEST = 8, 4
#: So near the usual it is as usual.
_NEAR = 0.1
_NO_VAT = re.compile(r"\b(?:uten|eks\w*\.?|excl?\w*\.?|before|without) (?:mva|moms|vat)\b", re.IGNORECASE)
_VAT = re.compile(r"\b(?:med|inkl\w*\.?|incl?\w*\.?|with) (?:mva|moms|vat)\b", re.IGNORECASE)


def sources_of(project_dir: Path) -> list[tuple[str, dict, tuple[str, str, str]]]:
    """``(name, entry, SALES of it)`` of the connected sources that have sales by the day, the web shop first."""
    from havn.engine.ingest_sources import project_sources

    found = []
    for name, entry in sorted(project_sources(project_dir).items()):
        src = library.source(str(entry.get("connector") or ""))
        if src and src.provides in SALES:
            found.append((name, entry, SALES[src.provides]))
    return sorted(found, key=lambda f: f[2][0] != SHOP)


def loaded_day(conn, entry: dict) -> date | None:
    """The day a source was last loaded, by the clock of this machine."""
    at = warehouse.last_sync(conn, str(entry.get("script") or ""))[0]
    if not isinstance(at, datetime):
        return None
    return (at.astimezone() if at.tzinfo else at).date()


def _reads(entry: dict, tables: Iterable[str]) -> bool:
    """Whether one of ``tables`` is of the source, where it was landed or in the shape havn gives it."""
    src = library.source(str(entry.get("connector") or ""))
    own = {f"landing.{x}".lower() for x in entry.get("tables") or []} | {x.lower() for x in library.PROVIDES.get(src.provides if src else None, ())}
    return bool(own & {str(x).lower() for x in tables})


def missing(conn, project_dir: Path, today: date, tables: Iterable[str] | None = None) -> dict | None:
    """``{"day", "sources", "at"}`` when yesterday cannot be there yet, because nothing has been loaded since it ended.

    ``at`` is when the next load begins by itself, or None. A source that has never been loaded is told of elsewhere.
    With ``tables`` it is asked of the sources they come from alone.
    """
    from havn.engine.wizard.meetings.meeting_schedule import scheduler_runs

    late = [(name, entry) for name, entry, _ in sources_of(project_dir)
            if (tables is None or _reads(entry, tables)) and (day := loaded_day(conn, entry)) is not None and day < today]
    if not late:
        return None
    # Nothing starts by itself where no scheduler runs, whatever the jobs say.
    at = [w for _, entry in late if (w := _next_load(project_dir, str(entry.get("script") or "")))] if conn is None or scheduler_runs(conn) else []
    return {"day": (today - timedelta(days=1)).isoformat(), "sources": [name for name, _ in late],
            "at": min(at).astimezone().isoformat(timespec="minutes") if at else None}


def loading(project_dir: Path, script: str) -> set[str]:
    """The names of the jobs that run ``script``."""
    name = Path(script).name
    return {job.name for job in discover_jobs(project_dir) if job.enabled and any(Path(str(t)).name == name for t in job.targets or [job.target])}


def loading_by_hand(project_dir: Path) -> bool:
    """Whether somebody has pressed "Load now" for one of these sources, and it is not done."""
    ours = {name for name, _, _ in sources_of(project_dir)}
    loads = [s for s in sessions.all_sessions(project_dir) if s.kind == "load_source"]
    return any((s.job or {}).get("status") == "running" and ours & set(s.data.get("sources") or []) for s in loads)


def _next_load(project_dir: Path, script: str) -> datetime | None:
    from havn.engine.scheduler import collect_schedules

    if not (jobs := loading(project_dir, script)):
        return None
    specs, _, _ = collect_schedules(project_dir)
    return min((at for spec in specs if spec.name in jobs and (at := job_next_run(spec, None))), default=None)


def usual(points: Iterable[tuple[Any, Any]], day: date, unit: str | None, locale: str) -> str | None:
    """How ``day`` stands against the same day of the week lately, in a sentence. None when too few of them are known."""
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.numbers.openings import amount

    by_day: dict[date, float] = {}
    for at, value in points:
        if (at := day_of(at)) and isinstance(value, (int, float)) or at and hasattr(value, "quantize"):
            by_day[at] = by_day.get(at, 0.0) + float(value)
    if day not in by_day:
        return None
    first = min(by_day)
    # A day between others with nothing on it is a day nothing was sold.
    others = [by_day.get(d, 0.0) for n in range(1, _WEEKS + 1) if (d := day - timedelta(weeks=n)) >= first]
    if len(others) < _FEWEST or (middle := median(others)) <= 0:
        return None
    gap = by_day[day] - middle
    name = pick(_WEEKDAYS[day.weekday()], locale)
    said = (t("day.as_usual", locale, weekday=name) if abs(gap) <= _NEAR * middle
            else t("day.more" if gap > 0 else "day.less", locale, amount=amount(abs(gap), unit, locale), weekday=name))
    last = by_day.get(day - timedelta(weeks=1))
    return " ".join([said, *([t("day.week_before", locale, weekday=name, amount=amount(last, unit, locale))] if last is not None else [])])


def basis(label: str, locale: str) -> str | None:
    """"uten mva" or "med mva" for an amount whose ``label`` says so."""
    from havn.engine.wizard.copy import t

    return t("day.no_vat", locale) if _NO_VAT.search(label or "") else t("day.with_vat", locale) if _VAT.search(label or "") else None


_WEEKDAYS = [{"nb": nb, "en": en} for nb, en in (("mandag", "Monday"), ("tirsdag", "Tuesday"), ("onsdag", "Wednesday"), ("torsdag", "Thursday"),
                                                 ("fredag", "Friday"), ("lørdag", "Saturday"), ("søndag", "Sunday"))]


def whose(project_dir: Path, tables: Iterable[str], locale: str) -> str | None:
    """"i nettbutikken" or "i regnskapet" for a number that reads ``tables`` of one of them, when the company has both."""
    from havn.engine.wizard.copy import t

    connected = sources_of(project_dir)
    if len({kind for _, _, (kind, _, _) in connected}) < 2:
        return None
    tables = list(tables)
    kinds = {kind for _, entry, (kind, _, _) in connected if _reads(entry, tables)}
    return t(f"day.in_{kinds.pop()}", locale) if len(kinds) == 1 else None


def newest(conn, project_dir: Path, user: dict, sources: list[str], today: date, locale: str) -> str | None:
    """What was sold on the newest whole day of the ``sources`` just loaded: "Salget i nettbutikken 28. desember: 48 665 kr."."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.numbers.openings import amount
    from havn.engine.wizard.saved import answers

    said, columns = {}, warehouse.source_columns(conn)
    for name, _, (kind, table, day) in sources_of(project_dir):
        if name not in sources or not {day, "amount_ex_vat"} <= set(columns.get(table, ())):
            continue
        rows = answers.read_rows(conn, f"SELECT CAST({day} AS VARCHAR), SUM(amount_ex_vat) FROM {table} WHERE {day} < $today "
                                       f"AND {day} >= $from GROUP BY 1 ORDER BY 1 DESC LIMIT 1", user,
                                 params={"today": today.isoformat(), "from": (today - timedelta(days=7)).isoformat()})["rows"]
        if rows and isinstance(rows[0][1], (int, float)) or rows and hasattr(rows[0][1], "quantize"):
            said[kind] = (date.fromisoformat(str(rows[0][0])[:10]), rows[0][1])
    unit = money.symbol(project_currency(project_dir))
    if len(said) == 2 and said[SHOP][0] == said[BOOKS][0] and said[BOOKS][1] >= said[SHOP][1] and _all_invoiced(conn, user, said[SHOP][0]):
        return t("day.sold_of_it", locale, day=said_day(said[SHOP][0], today, locale),
                 amount=amount(said[BOOKS][1], unit, locale),
                 shop=amount(said[SHOP][1], unit, locale))
    if len(said) == 2 and said[SHOP][0] >= said[BOOKS][0]:
        # One number for the day. The books differ, and what they differ by is said.
        day, sold = said[SHOP]
        beside = _beside(conn, user, day) if said[BOOKS][0] == day and abs(float(said[BOOKS][1]) - float(sold)) >= 1 else {}
        parts = [t(f"day.{k}", locale, amount=amount(v, unit, locale)) for k, v in beside.items() if abs(v) >= 1]
        return " ".join([t("day.sold_shop", locale, day=said_day(day, today, locale),
                           amount=amount(sold, unit, locale)),
                         *([t("day.books_say", locale, amount=amount(said[BOOKS][1], unit, locale), parts=_listed(parts, locale))] if parts else [])])
    return " ".join(t(f"day.sold_{kind}", locale, day=said_day(day, today, locale),
                      amount=amount(sold, unit, locale)) for kind, (day, sold) in said.items()) or None


def _all_invoiced(conn, user: dict, day: date) -> bool:
    """Whether every order of the web shop that day has its invoice in the books, so that the books hold those sales too."""
    from havn.engine.wizard.saved import answers

    try:
        ((orders, there),) = answers.read_rows(conn, "SELECT COUNT(*), COUNT(i.invoice_number) FROM bronze.shop_order AS o LEFT JOIN "
                                                     "(SELECT DISTINCT invoice_number FROM bronze.acc_invoice) AS i ON i.invoice_number = o.invoice_number "
                                                     "WHERE o.order_date = $day", user, params={"day": day.isoformat()})["rows"]
        return orders == there > 0
    except Exception:  # noqa: BLE001 - then the two stand beside each other
        logger.debug("Whether the books hold the web shop's sales could not be told", exc_info=True)
        return False


def _listed(parts: list[str], locale: str) -> str:
    """"a, b og c"."""
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {'og' if locale == 'nb' else 'and'} {parts[-1]}"


def _beside(conn, user: dict, day: date) -> dict[str, float]:
    """What the books of ``day`` have that the web shop did not sell that day, and what it sold that is not invoiced yet. Empty when it cannot be told."""
    from havn.engine.wizard.saved import answers

    try:
        ((outside, others),) = answers.read_rows(
            conn, "SELECT COALESCE(SUM(i.amount_ex_vat) FILTER (WHERE o.invoice_number IS NULL), 0), COALESCE(SUM(i.amount_ex_vat) FILTER (WHERE o.order_date <> $day), 0) "
                  "FROM bronze.acc_invoice AS i LEFT JOIN (SELECT invoice_number, MIN(order_date) AS order_date FROM bronze.shop_order "
                  "WHERE invoice_number IS NOT NULL GROUP BY 1) AS o ON o.invoice_number = i.invoice_number WHERE i.invoice_date = $day",
            user, params={"day": day.isoformat()})["rows"]
        ((waiting,),) = answers.read_rows(
            conn, "SELECT COALESCE(SUM(o.amount_ex_vat), 0) FROM bronze.shop_order AS o WHERE o.order_date = $day AND NOT EXISTS "
                  "(SELECT 1 FROM bronze.acc_invoice AS i WHERE i.invoice_number = o.invoice_number AND i.invoice_date = $day)",
            user, params={"day": day.isoformat()})["rows"]
        return {"outside": float(outside), "other_day": float(others), "waiting": float(waiting)}
    except Exception:  # noqa: BLE001 - then the one number stands alone
        logger.debug("What the books have beside the web shop could not be told", exc_info=True)
        return {}


def left(conn, user: dict, day: date, sold: Any, unit: str | None, locale: str) -> str | None:
    """What was left of ``sold`` in the web shop that ``day``, after purchase and freight. None when ``sold`` is something else."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.numbers.openings import amount
    from havn.engine.wizard.saved import answers

    columns = warehouse.source_columns(conn)
    if not {"quantity", "unit_cost", "order_id"} <= set(columns.get("bronze.shop_order_line", ())) or "order_id" not in columns.get("bronze.shop_order", ()):
        return None
    freight = "shipping_cost" in columns["bronze.shop_order"]
    try:
        ((sales, sent, goods, unknown),) = answers.read_rows(
            conn, f"SELECT SUM(o.amount_ex_vat), {'SUM(o.shipping_cost)' if freight else 'NULL'}, SUM(l.goods), COUNT(*) FILTER (WHERE l.goods IS NULL OR l.unknown > 0) "
                  "FROM bronze.shop_order AS o LEFT JOIN (SELECT order_id, SUM(quantity * unit_cost) AS goods, COUNT(*) FILTER (WHERE unit_cost IS NULL) AS unknown "
                  "FROM bronze.shop_order_line GROUP BY order_id) AS l ON l.order_id = o.order_id WHERE o.order_date = $day",
            user, params={"day": day.isoformat()})["rows"]
        if unknown or abs(float(sales) - float(sold)) >= 1:
            return None
        after = float(sales) - float(goods) - float(sent or 0)
    except Exception:  # noqa: BLE001 - no sales that day, or an amount this reader does not see
        logger.debug("What was left of the day could not be told", exc_info=True)
        return None
    return t("day.left" if sent else "day.left_goods", locale, amount=amount(after, unit, locale))


def said_day(day: date, today: date, locale: str) -> str:
    """"28. desember", with the year only when it is another one."""
    text = say_period(day, "day", locale) or day.isoformat()
    return text.removesuffix(str(day.year)).rstrip(", ") if day.year == today.year else text


def loaded_at(conn, project_dir: Path, tables: Iterable[str]) -> Any:
    """When the oldest of the loads behind these landing tables was. None when nothing says it."""
    from havn.engine.ingest_sources import project_sources

    tables = list(tables)
    loads = [warehouse.last_sync(conn, str(entry.get("script") or ""))[0] for entry in project_sources(project_dir).values() if _reads(entry, tables)]
    return min((x for x in loads if x is not None), default=None)
