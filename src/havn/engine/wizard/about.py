"""Who and what the rows behind a number are about: the customer and the text of each voucher, invoice or order.

An answer's own rows have the number of the voucher and seldom more, and nobody
knows vouchers by their numbers. The accounts and the web shop have the rest.
"""

from __future__ import annotations

from typing import Any, Callable

from havn.engine.wizard.copy import t

WHO, WHAT = "customer_name", "description"

#: The column that names a row, where to look it up and what is found there.
_KNOWN = {
    "voucher_number": ("bronze.acc_ledger_posting", ("voucher_number", "account_number", "customer_id", "description"),
                       "SELECT DISTINCT p.voucher_number, p.account_number, p.description, c.customer_name FROM bronze.acc_ledger_posting AS p "
                       "LEFT JOIN bronze.acc_customer AS c ON c.customer_id = p.customer_id WHERE p.voucher_number IN ({keys})"),
    "invoice_number": ("bronze.acc_invoice", ("invoice_number", "customer_id"),
                       "SELECT DISTINCT i.invoice_number, c.customer_name FROM bronze.acc_invoice AS i "
                       "LEFT JOIN bronze.acc_customer AS c ON c.customer_id = i.customer_id WHERE i.invoice_number IN ({keys})"),
    "order_number": ("bronze.shop_order", ("order_number", "customer_name"),
                     "SELECT DISTINCT order_number, customer_name FROM bronze.shop_order WHERE order_number IN ({keys})"),
}


def tell(got: dict, columns: dict[str, set[str]], read: Callable[[str], dict], labels: dict[str, str], locale: str) -> dict[str, str]:
    """Put what is known of the rows of ``got`` after the column that names them, and return its names in words.

    ``columns`` are the source's tables with their columns. ``read`` gives the rows of a query as the reader may see
    them, with what is stars to them in ``masked``: that is left out, and so is what the rows say already.
    """
    here = [c.lower() for c in got["columns"]]
    found = next(((key, *_KNOWN[key]) for key in _KNOWN if key in here), None)
    if found is None or not got["rows"]:
        return {}
    key, table, needs, sql = found
    if not set(needs) <= columns.get(table, set()) or ("c.customer_name" in sql and "customer_name" not in columns.get("bronze.acc_customer", set())):
        return {}
    at = here.index(key)
    keys = sorted({str(r[at]) for r in got["rows"] if r[at] is not None})
    quoted = ", ".join("'" + k.replace("'", "''") + "'" for k in keys)
    if not keys or not (rows := read(sql.format(keys=quoted))):
        return {}
    names, masked = [c.lower() for c in rows["columns"]], {c.lower() for c in rows.get("masked") or []}
    account = here.index("account_number") if "account_number" in here and "account_number" in names else None

    def said(what: str) -> list[Any]:
        """One value for each row of ``got``: that of its own account where the voucher has several."""
        i, by = names.index(what), {}
        for r in rows["rows"]:
            if r[i] is not None and str(r[i]).strip():
                for k in {(str(r[0]), None), (str(r[0]), str(r[names.index("account_number")]) if account is not None else None)}:
                    by.setdefault(k, set()).add(str(r[i]))
        out = []
        for r in got["rows"]:
            own = by.get((str(r[at]), str(r[account]))) if account is not None else None
            values = own or by.get((str(r[at]), None)) or set()
            out.append(next(iter(values)) if len(values) == 1 else "")
        return out

    words, place = {}, at + 1
    # Both are looked up before the first is put in, which moves the columns after it.
    values = {name: said(name) for name in (WHO, WHAT) if name in names and name not in masked}
    for name, taken in ((WHO, "customer" in " ".join(here)), (WHAT, bool({"description", "text"} & set(here)))):
        if taken or not any(values.get(name) or []):
            continue
        got["columns"] = [*got["columns"][:place], name, *got["columns"][place:]]
        got["column_types"] = [*got["column_types"][:place], "VARCHAR", *got["column_types"][place:]]
        got["rows"] = [[*r[:place], v, *r[place:]] for r, v in zip(got["rows"], values[name])]
        place += 1
        if name not in labels:
            words[name] = t(f"about.{name}", locale)
    return words
