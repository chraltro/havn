"""What came in from a source, in the figures somebody ticks off against the system it came from.

For each table: how many rows, the first and the last date, how many vouchers, and the sum of debit and of credit.
For a file, the sums of its amounts, which are what the last line in Excel says. Plain code, read as the person who
looks, so row policies and masks count here as everywhere else.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from havn.connectors.spreadsheet_reader import words
from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.wizard.contents")

#: Dates that say something else than when a row happened.
_OTHER_DATES = {"due", "forfall", "forfallsdato", "changed", "endret", "updated", "oppdatert", "loaded", "birth", "fodselsdato", "fodt",
                "delivery", "levering", "end", "slutt", "slutter"}
_VOUCHERS = ("voucher_id", "voucher_number", "bilagsnummer", "bilagsnr", "bilag", "voucher")
_DEBIT, _CREDIT, _AMOUNT = ("debit", "debet"), ("credit", "kredit"), ("amount", "belop")
#: Numbers of a file that name or count something, and are never added up.
_NOT_ADDED = {"year", "ar", "month", "maned", "week", "uke", "id", "nr", "nummer", "number", "no", "rate", "sats", "price", "pris", "percent", "prosent", "share", "andel"}
#: Numbers that are added up also when all of them are whole.
_ADDED = {"amount", "belop", "sum", "total", "totalt", "timer", "hours", "antall", "quantity", "kr", "nok", "kroner", "debet", "debit", "kredit", "credit"}
MAX_SUMS = 4


def _measures(columns: list[tuple[str, str]], hidden: set[str], file: bool) -> dict[str, str]:
    """``{what: expression}`` for a table with ``columns``. ``hidden`` ones say nothing here."""
    seen = {c.lower(): (c, t.upper()) for c, t in columns if c.lower() not in hidden}
    out: dict[str, str] = {}
    dates = [c for c, t in seen.values() if t.startswith(("DATE", "TIMESTAMP")) and not set(words(c)) & _OTHER_DATES]
    if dates:
        out["first"], out["last"] = f"min({quote_identifier(dates[0])})", f"max({quote_identifier(dates[0])})"
    numbers = {k: c for k, (c, t) in seen.items() if re.match(r"DECIMAL|DOUBLE|FLOAT|U?(BIG|HUGE|SMALL|TINY)?INT", t)}
    voucher = next((v for v in _VOUCHERS if v in seen), None)
    if voucher:
        column = quote_identifier(seen[voucher][0])
        year = next((quote_identifier(seen[y][0]) for y in ("voucher_year", "bilagsar") if y in seen), None)
        if voucher != "voucher_id" and (year or dates):
            # A voucher number starts again every year.
            column = f"({column}, {year or f'year({quote_identifier(dates[0])})'})"
        out["vouchers"] = f"count(DISTINCT {column})"
        debit, credit = (next((numbers[n] for n in names if n in numbers), None) for names in (_DEBIT, _CREDIT))
        amount = next((numbers[n] for n in _AMOUNT if n in numbers), None)
        if debit and credit:
            out["debit"], out["credit"] = f"sum({quote_identifier(debit)})", f"sum({quote_identifier(credit)})"
        elif amount:
            out["debit"], out["credit"] = (f"coalesce(sum({quote_identifier(amount)}) FILTER (WHERE {quote_identifier(amount)} {s} 0), 0)" for s in (">", "<"))
    elif file:
        added = [c for k, c in numbers.items() if not set(words(c.replace("_", " "))) & _NOT_ADDED]
        # A column of whole numbers only is as likely the number of an employee or an invoice, and is added up when its name says it is an amount.
        out.update({f"sum:{c}": f"sum({quote_identifier(c)})" if set(words(c.replace("_", " "))) & _ADDED else f"CASE WHEN bool_or({quote_identifier(c)} <> floor({quote_identifier(c)})) THEN sum({quote_identifier(c)}) END"
                    for c in added})
    return out


def table_contents(conn, schema: str, table: str, read: Callable[[str], dict], *, file: bool = False) -> dict:
    """``{"rows", "columns", "first", "last", "vouchers", "debit", "credit", "sums"}``; what a table does not have is left out.

    ``read(sql)`` runs a query as the reader and returns its ``rows``.
    """
    from havn.engine.ai.gate import hidden_columns, people_columns
    from havn.engine.wizard import warehouse

    columns = warehouse.columns_of(conn, schema, table)
    # What nobody has decided on yet is a question about the language model, not about who reads this.
    hidden = {c for c, why in hidden_columns(conn, schema, table).items() if why != "undecided"} - people_columns(conn, schema, table)
    found = _measures(columns, hidden, file)
    relation, out = f"{quote_identifier(schema)}.{quote_identifier(table)}", {"schema": schema, "name": table, "columns": len(columns)}
    names = ["rows", *found]
    try:
        row = read(f"SELECT {', '.join(f'{e} AS m{i}' for i, e in enumerate(['count(*)', *found.values()]))} FROM {relation}")["rows"][0]
    except Exception as e:  # noqa: BLE001 - a table whose rows this person may not count still stands in the list
        logger.info("What is in %s.%s is not said: %s", schema, table, e)
        return out
    sums: list[dict[str, Any]] = []
    for name, value in zip(names, row):
        if value is None:
            continue
        if name.startswith("sum:"):
            if len(sums) == MAX_SUMS:
                continue
            sums.append({"column": name[4:], "sum": value})
        else:
            out[name] = value
    return {**out, **({"sums": sums} if sums else {})}
