"""A figure put together by hand from the tables of the connected sources, and not only from what has been asked for.

Each table is offered with its amounts to add up, its number of rows and what
they can be split by: its own columns, and those of the source's other tables
that it points to, such as the name of an account or the date of an order.

Nothing is written until a figure is kept. Then the table with those columns
becomes a view in ``transform/silver`` and the number a metric on it, as an
engineer would have made them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

from havn.engine.semantic import MetricDef
from havn.engine.utils import quote_identifier as q

#: What a choice of this kind begins with where the other numbers have the name of a metric.
PREFIX = "fields:"
ROWS = "*"

_AMOUNT = re.compile(r"^(DECIMAL|NUMERIC|DOUBLE|FLOAT|REAL|HUGEINT|BIGINT|INTEGER|SMALLINT|TINYINT|U\w*INT)", re.IGNORECASE)
_DATE = re.compile(r"^(DATE|TIMESTAMP)", re.IGNORECASE)
_KEY = re.compile(r"(^|_)(id|number|nummer|code|kode)$", re.IGNORECASE)
#: Numbers that name a row, or that say nothing added up: a price per item, a share, a year.
_NOT_ADDED = re.compile(r"(^|_)(id|number|nummer|nr|code|kode|year|ar|aar|percent|prosent|rate|sats|price|pris)$|^unit_|(^|_)(percent|prosent|share|andel)(_|$)",
                        re.IGNORECASE)
_LAST = re.compile(r"^is_|e?mail|phone|description|^line_", re.IGNORECASE)

_WORDS = {
    "account_name": ("Kontonavn", "Account name"), "account_number": ("Kontonummer", "Account number"), "amount": ("Beløp", "Amount"),
    "amount_ex_vat": ("Beløp uten mva", "Amount excl. VAT"), "amount_inc_vat": ("Beløp med mva", "Amount incl. VAT"),
    "amount_outstanding": ("Utestående", "Outstanding"), "campaign": ("Kampanje", "Campaign"), "city": ("Sted", "City"),
    "currency": ("Valuta", "Currency"), "customer_name": ("Kunde", "Customer"), "description": ("Tekst", "Text"),
    "discount_amount": ("Rabatt", "Discount"), "due_date": ("Forfall", "Due date"), "email": ("E-post", "Email"),
    "invoice_date": ("Fakturadato", "Invoice date"), "invoice_number": ("Fakturanummer", "Invoice number"),
    "is_active": ("Aktiv", "Active"), "is_credit_note": ("Kreditnota", "Credit note"), "line_amount": ("Linjebeløp", "Line amount"),
    "line_number": ("Linje", "Line"), "order_date": ("Ordredato", "Order date"), "order_number": ("Ordrenummer", "Order number"),
    "org_number": ("Organisasjonsnummer", "Organisation number"), "phone": ("Telefon", "Phone"),
    "posting_date": ("Bokføringsdato", "Posting date"), "product": ("Vare", "Product"), "product_group": ("Varegruppe", "Product group"),
    "quantity": ("Antall", "Quantity"), "shipping_cost": ("Frakt", "Freight"), "voucher_number": ("Bilagsnummer", "Voucher number"),
    ROWS: ("Antall rader", "Number of rows"),
}


@dataclass
class Table:
    schema: str
    name: str
    #: The source, and the table's own name in it: "Tripletex, Hovedbok".
    label: dict[str, str]
    words: dict[str, str]
    columns: dict[str, str]
    #: ``{column: (key, other table)}`` for what comes from a table this one points to.
    borrowed: dict[str, tuple[str, Table]] = field(default_factory=dict)

    @property
    def full(self) -> str:
        return f"{self.schema}.{self.name}"

    def word(self, column: str, locale: str) -> str:
        held = self.borrowed.get(column)
        given = (held[1] if held else self).words.get(column)
        nb, en = _WORDS.get(column.lower(), (None, None))
        return given or (nb if locale == "nb" else en) or column.replace("_", " ").strip().capitalize()

    def every(self) -> dict[str, str]:
        return {**self.columns, **{c: other.columns[c] for c, (_, other) in self.borrowed.items()}}

    def dates(self) -> list[str]:
        return [c for c, kind in self.every().items() if _DATE.match(kind)]

    def sql(self) -> str:
        """The table with what it borrows. Its rows stay as many as they were, also when a key turns out not to be one."""
        others = {}
        for column, (key, other) in self.borrowed.items():
            others.setdefault((key, other.full), (other, []))[1].append(column)
        picked, joins = [f"    t.{q(c)}" for c in self.columns], []
        for i, ((key, _), (other, columns)) in enumerate(others.items()):
            picked += [f"    j{i}.{q(c)}" for c in columns]
            joins.append(f"LEFT JOIN (\n    SELECT * FROM {other.full}\n    QUALIFY COUNT(*) OVER (PARTITION BY {q(key)}) = 1\n) AS j{i} "
                         f"ON j{i}.{q(key)} = t.{q(key)}")
        return "\n".join(["SELECT", ",\n".join(picked), f"FROM {self.full} AS t", *joins])


def tables(conn, project_dir: Path, locale: str) -> list[Table]:
    """The tables of the connected sources: the ones havn has tidied where there are any, else as they were loaded."""
    from havn.engine.wizard import library, warehouse
    from havn.engine.wizard.flows import spreadsheet
    from havn.engine.ingest_sources import project_sources
    from havn.engine.wizard.flows.new_source import _table_label, source_label
    from havn.engine.wizard.plan import table_refs
    from havn.engine.wizard.tables import owners

    there = {f"{s}.{t}".lower(): (s, t) for s, t in warehouse.columns_in(conn, ("landing", "bronze"))}
    owner, out = owners(project_dir), []
    for name, entry in project_sources(project_dir).items():
        src = library.source(str(entry.get("connector") or ""))
        mine = [there[t] for t, o in owner.items() if o == name and t in there]
        tidy = [t for t in mine if t[0].lower() == "bronze"]
        parts = {p["table"].lower(): p for p in spreadsheet.parts_of(entry)}
        source, group = source_label(name, entry, locale), []
        for schema, table in tidy or mine:
            made_of = table
            file = Path(project_dir) / "transform" / schema / f"{table}.sql"
            if schema.lower() == "bronze" and file.is_file():
                reads = sorted(r for r in table_refs(_query_of(file))[0] if r.startswith("landing."))
                made_of = reads[0].split(".", 1)[1] if reads else table
            part = parts.get(made_of.lower()) or {}
            own = str(part.get("label") or _table_label(src, made_of, locale)).replace("_", " ")
            group.append(Table(schema, table, {locale: source if own == source else f"{source}, {own[:1].lower() + own[1:]}"},
                               {str(k): str(v) for k, v in (part.get("columns") or {}).items()},
                               dict(warehouse.columns_of(conn, schema, table))))
        for t in group:
            for other in group:
                key = next((c for c in t.columns if c in other.columns and _KEY.search(c)
                            and warehouse.is_unique(conn, other.schema, other.name, c)), None) if other is not t else None
                # What it points to, and not a table of the same things.
                if key is None or warehouse.is_unique(conn, t.schema, t.name, key):
                    continue
                for c in other.columns:
                    if c not in t.columns and c not in t.borrowed and not (_KEY.search(c) and c.lower().endswith("id")):
                        t.borrowed[c] = (key, other)
        out += group
    return out


def _query_of(file: Path) -> str:
    return "\n".join(line for line in file.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith(("@", "--")))


def _hidden(conn, project_dir: Path, table: Table, user: dict) -> set[str]:
    from havn.engine.wizard import answers

    names = list(table.every())
    return {str(c).lower() for c in answers.masked_columns(conn, project_dir, table.sql(), names, user)}


def _splits(table: Table, hidden: set[str]) -> list[str]:
    found = [c for c, kind in table.every().items()
             if c.lower() not in hidden and not _DATE.match(kind) and not re.search(r"(^|_)id$", c, re.IGNORECASE)
             and (not _AMOUNT.match(kind) or _KEY.search(c))]
    # Names of groups before the numbers and texts that name one row each.
    return sorted(found, key=lambda c: bool(_KEY.search(c) or _LAST.search(c)))


def _measures(table: Table, hidden: set[str]) -> list[str]:
    own = [c for c, kind in table.columns.items() if c.lower() not in hidden and _AMOUNT.match(kind) and not _NOT_ADDED.search(c)]
    return [*own, ROWS]


def numbers(conn, project_dir: Path, user: dict, locale: str) -> list[dict]:
    """The choices as :func:`.by_hand.numbers` has them, with ``group`` for the table and ``dates`` where there is more than one."""
    from havn.engine.wizard import by_hand

    out = []
    for table in tables(conn, project_dir, locale):
        hidden = _hidden(conn, project_dir, table, user)
        dates = [d for d in table.dates() if d.lower() not in hidden]
        splits = [{"name": c, "label": table.word(c, locale)} for c in _splits(table, hidden)]
        steps = by_hand._steps(conn, _metric(table, ROWS, dates[0]), user) if dates else []
        for column in _measures(table, hidden):
            out.append({
                "metric": f"{PREFIX}{table.full}:{column}", "label": table.word(column, locale), "description": None, "used_in": None,
                "group": table.label[locale], "splits": splits, "steps": steps,
                "dates": [{"name": d, "label": table.word(d, locale)} for d in dates] if len(dates) > 1 else [],
            })
    return out


def _metric(table: Table, column: str, day: str | None) -> MetricDef:
    name = re.sub(r"\W+", "_", f"{table.name}_{'rows' if column == ROWS else column}").lower()
    return MetricDef(name=name, model=f"silver.{table.name}_fields", measure="COUNT(*)" if column == ROWS else f"SUM({q(column)})",
                     time_dimension=day, dimensions=_splits(table, set()), from_sql=table.sql())


def chosen(conn, project_dir: Path, user: dict, choice: str, day: str | None, locale: str) -> tuple[Table, MetricDef, dict]:
    """``(table, metric, words)`` for a choice from :func:`numbers`. ValueError when it is not one of them."""
    from havn.engine.semantic import load_metrics

    full, _, column = choice.removeprefix(PREFIX).partition(":")
    table = next((t for t in tables(conn, project_dir, locale) if t.full == full), None)
    hidden = _hidden(conn, project_dir, table, user) if table else set()
    if table is None or column not in _measures(table, hidden):
        raise ValueError(f"There is no number called {choice}")
    dates = [d for d in table.dates() if d.lower() not in hidden]
    if day and day not in dates:
        raise ValueError(f"{full} has no date called {day}")
    made = _metric(table, column, day or next(iter(dates), None))
    made.dimensions = _splits(table, hidden)
    # A name that is taken is another number, or this one by another date.
    held, wanted, n = load_metrics(project_dir)[0], made.name, 2
    while (was := held.get(made.name)) and (was.model, was.measure, was.time_dimension) != (made.model, made.measure, made.time_dimension):
        made.name, n = f"{wanted}_{n}", n + 1
    words = {c.lower(): table.word(c, locale) for c in [*made.dimensions, *dates]}
    words[made.name] = table.word(column, locale)
    return table, made, words


def behind(table: Table, column: str, metric: MetricDef, answer: dict, locale: str) -> dict:
    """The rows behind a figure, and the same number straight from the source's own table, for the checks of the answer."""
    spec, day = answer["spec"], metric.time_dimension
    params = [d for d in spec.get("dimensions") or []]
    where = [f"{q(d)} IS NOT DISTINCT FROM ${d}" for d in params]
    if spec.get("grain"):
        params, where = ["period", *params], [f"DATE_TRUNC('{spec['grain']}', {q(day)}) IS NOT DISTINCT FROM $period", *where]
    counted = next(iter(table.columns))
    # Columns from the table itself, and what the figure is split by. What only joins tables says nothing to a reader.
    shown = [c for c in table.every() if (c in table.columns or c in params) and not re.search(r"(^|_)id$", c, re.IGNORECASE)]
    measured = counted if column == ROWS else column
    if measured not in shown:
        shown.insert(0, measured)
    sql = f"SELECT {', '.join(q(c) for c in shown)} FROM {metric.model}{' WHERE ' + ' AND '.join(where) if where else ''}"
    word = table.word(column, locale)
    return {
        "drill": {"sql": f"{sql} ORDER BY {q(day or measured)}", "params": params, "measure_column": measured,
                  "aggregate": "count" if column == ROWS else "sum"},
        "controls": [{"id": "loaded", "label": {locale: f"{word}: {table.label[locale]}"},
                      "sql": f"SELECT {'COUNT(*)' if column == ROWS else f'SUM({q(column)})'} AS value FROM {table.full}"}],
    }


def keep(project_dir: Path, table: Table, metric: MetricDef, build) -> MetricDef:
    """Write the view and the metric of a figure that is kept, and build the view. ``build(name)`` gives what went wrong, or None."""
    from havn.engine.semantic import load_metrics

    folder, text = Path(project_dir) / "transform" / "silver", None
    name, n = f"{table.name}_fields", 2
    while True:
        file = folder / f"{name}.sql"
        text = (f"@config materialized=view, schema=silver\n@description {table.full} with what it points to, for figures put together by hand\n\n"
                f"{table.sql()}\n")
        # Somebody has changed it, or the source has other columns now: the figures on it keep it.
        if not file.is_file() or file.read_text(encoding="utf-8") == text:
            break
        name, n = f"{table.name}_fields_{n}", n + 1
    made = [] if file.is_file() else [file]
    folder.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    kept = replace(metric, model=f"silver.{name}", from_sql="")
    if kept.name not in load_metrics(project_dir)[0]:
        entry = {"name": kept.name, "model": kept.model, "measure": kept.measure, "dimensions": kept.dimensions}
        if kept.time_dimension:
            entry["time_dimension"] = kept.time_dimension
        at = Path(project_dir) / "metrics" / f"{kept.name}.yml"
        at.parent.mkdir(parents=True, exist_ok=True)
        if not at.is_file():
            made.append(at)
            at.write_text(yaml.safe_dump({"metrics": [entry]}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    if wrong := build(kept.model):
        for path in made:
            path.unlink(missing_ok=True)
        raise ValueError(wrong)
    return kept
