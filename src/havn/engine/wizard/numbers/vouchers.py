"""From a voucher or invoice number among the rows behind a figure to the whole voucher, and to the document itself.

The rows behind a figure are the side of each voucher that the figure adds up.
The other side is what an accountant looks for: what a cost was paid from, or
which account the VAT went to. The postings come from the shared accounting
shape. A source says in its library file how its invoices lead to vouchers and
where a voucher is opened in the system itself. That opens with the reader's
own login there, so the system decides who may see the document.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from havn.config import read_raw_project
from havn.engine.ingest_sources import project_sources
from havn.engine.wizard import library

POSTINGS, ACCOUNTS, CUSTOMERS = "bronze.acc_ledger_posting", "bronze.acc_ledger_account", "bronze.acc_customer"
VOUCHER, INVOICE = "voucher_number", "invoice_number"
#: The vouchers of one invoice that are shown: its own, and its payments. The page says when there are more.
MOST_VOUCHERS = 20
#: The postings of them that are shown.
MOST_POSTINGS = 500

#: Rows of a query as the reader may see them, or None when it may not be read: ``read(sql, params)``.
Read = Callable[[str, dict], dict | None]


def of_source(project_dir: Path) -> dict | None:
    """How the connected books lead to a voucher: the source's own ``vouchers``.

    Without the address when what is loaded is not the real system.
    """
    for name, entry in project_sources(project_dir).items():
        src = library.source(entry.get("connector") or "")
        if not src or not src.vouchers:
            continue
        found = dict(src.vouchers)
        file = Path(project_dir) / "project.yml"
        connection = ((read_raw_project(file) if file.is_file() else {}).get("connections") or {}).get(name) or {}
        away = found.pop("not_where", None) or {}
        if entry.get("test_server") or any(str(connection.get(k)) == str(v) for k, v in away.items()):
            found.pop("address", None)
        return {**found, "connector": src.connector, "label": src.label}
    return None


def leads(columns: list[str], known: dict[str, set[str]], own: dict | None, read: Read) -> list[str]:
    """The columns among ``columns`` whose values lead to a voucher.

    ``known`` are the source's tables with their columns.
    """
    here = {c.lower(): c for c in columns}
    out = []
    if VOUCHER in known.get(POSTINGS, set()):
        if VOUCHER in here:
            out.append(here[VOUCHER])
        elif INVOICE in here and own and own.get("invoice") and own["postings"] in known:
            # Books that never carry the invoice's number on a posting would only give presses that lead nowhere.
            some = read(f"SELECT 1 AS found FROM {own['postings']} WHERE {own['invoice']} IS NOT NULL LIMIT 1", {})
            if some and some["rows"]:
                out.append(here[INVOICE])
    return out


def _numbers(by: str, value: str, own: dict | None, read: Read) -> list[str]:
    """The vouchers ``value`` stands for, the first one first."""
    if by == VOUCHER:
        return [value]
    if not own or not own.get("invoice"):
        return []
    got = read(
        f"SELECT {own['voucher']} AS voucher, MIN(date) AS day FROM {own['postings']} WHERE {own['invoice']} = $value "
        f"GROUP BY 1 HAVING voucher IS NOT NULL ORDER BY day, voucher LIMIT {MOST_VOUCHERS + 1}",
        {"value": value},
    )
    return [str(r[0]) for r in got["rows"]] if got else []


def _addresses(numbers: list[str], own: dict | None, read: Read) -> dict[str, str]:
    if not own or not own.get("address"):
        return {}
    marks = {f"n{i}": n for i, n in enumerate(numbers)}
    got = read(
        f"SELECT {own['voucher']} AS voucher, MIN({own['id']}) AS id FROM {own['postings']} "
        f"WHERE {own['voucher']} IN ({', '.join('$' + m for m in marks)}) "
        f"GROUP BY 1 HAVING COUNT(DISTINCT {own['id']}) = 1",
        marks,
    )
    if not got or got.get("masked"):
        return {}
    return {str(number): own["address"].replace("{id}", quote(str(at), safe="")) for number, at in got["rows"]}


def find(by: str, value: str, known: dict[str, set[str]], own: dict | None, read: Read) -> dict[str, Any] | None:
    """``{"vouchers": [{"number", "day", "address", "got"}], "more"}`` for a voucher's or an invoice's number.

    ``got`` has the postings as rows. None when the reader may not read them."""
    if VOUCHER not in known.get(POSTINGS, set()):
        return {"vouchers": [], "more": False}
    numbers = _numbers(by, value, own, read)
    more, numbers = len(numbers) > MOST_VOUCHERS, numbers[:MOST_VOUCHERS]
    if not numbers:
        return {"vouchers": [], "more": False}
    named = "account_name" in known.get(ACCOUNTS, set())
    who = "customer_name" in known.get(CUSTOMERS, set())
    marks = {f"n{i}": n for i, n in enumerate(numbers)}
    got = read(
        "SELECT p.voucher_number, p.posting_date, p.account_number, "
        + ("a.account_name, " if named else "") + ("c.customer_name, " if who else "")
        + f"p.description, p.amount FROM {POSTINGS} AS p "
        + (f"LEFT JOIN {ACCOUNTS} AS a ON a.account_number = p.account_number " if named else "")
        + (f"LEFT JOIN {CUSTOMERS} AS c ON c.customer_id = p.customer_id " if who else "")
        + f"WHERE p.voucher_number IN ({', '.join('$' + m for m in marks)}) "
        "ORDER BY p.posting_date, p.voucher_number, p.amount DESC, p.account_number, p.posting_id", marks)
    if got is None:
        return None
    addresses = _addresses(numbers, own, read)
    out = []
    for number in numbers:
        rows = [r[1:] for r in got["rows"] if str(r[0]) == number]
        if rows:
            out.append(
                {
                    "number": number,
                    "day": min((r[0] for r in rows if r[0] is not None), default=None),
                    "address": addresses.get(number),
                    "got": {
                        **got,
                        "columns": got["columns"][1:],
                        "column_types": got["column_types"][1:],
                        "rows": rows,
                        "row_count": len(rows),
                        "truncated": got["truncated"],
                    },
                }
            )
    return {"vouchers": out, "more": more}
