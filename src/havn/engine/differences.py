"""The total of a column that is the difference of two others.

Whether sales are over or under the budget is asked of all the sales and the whole budget. Sales without a product group
have no budget and so no variance in their own row, but they are sales, and count in the total. A month that has a budget
and no sales at all is not there to be held against anything, and is left out. A line under the table says which rows
have only one of the two, and whether the total counts them.

A difference that is not called one, such as a result, is of the rows that have both: income with no known cost is not
all profit. Where the page cannot tell which two columns one is the difference of, its total is left out rather than
shown beside two it does not follow from.

The same holds for a number that is asked for all at once: :func:`source` reads the model of a metric so that its sum is
the same as that of the rows.

``frontend/src/table/differences.ts`` is the same rule for the browser, and ``tests/differences.json`` holds what the
tests of both read.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any, Callable, Sequence

from havn.engine.utils import number_in
from havn.engine.wizard.numbers.figures import say_period

_SAYS = re.compile(r"(?<![a-zæøå])(?:varian[cs]e|differen[cs]e|differans|diff(?![a-zæøå])|deviation|change|gap|delta|avvik|endring|forskjell)", re.IGNORECASE)
_ALL = re.compile(r"(?<![a-zæøå])(?:total|sum|i alt)", re.IGNORECASE)
_SHARE = re.compile(r"%|(^|[_ ])(prosent|percent|pct)([_ ]|$)", re.IGNORECASE)
_WHEN = re.compile(r"month|quarter|period|måned|maned|kvartal|dato(?![a-zæøå])|date(?![a-z])|(?<![a-zæøå])(?:week|year|day|uke|år|dag)(?![a-zæøå])", re.IGNORECASE)
_NUMERIC = re.compile(r"(?:U?(?:TINY|SMALL|BIG|HUGE)?INT(?!ERVAL)|DECIMAL|NUMERIC|DOUBLE|FLOAT|REAL)", re.IGNORECASE)
_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2}(?:[ T].*)?)?")
#: What a rounded amount may be off by.
_OFF = 0.006
#: A table for people has no more columns of one kind to hold against each other.
_MOST = 12
#: How many rows are named; the others are counted.
NAMED = 3

Numbers = Sequence["float | None"]


def _pair(d: int, amounts: list[int], numbers: Sequence[Numbers | None], says: bool, called: Sequence[str]) -> tuple[int, int] | None:
    """The two columns ``d`` is the difference of: on every row that has them, and it is empty on one that lacks either."""
    for a in amounts:
        for b in amounts:
            if len({a, b, d}) < 3 or (not says and (d < max(a, b) or _ALL.search(called[a]))):
                continue
            seen = 0
            for x, y, z in zip(numbers[a], numbers[b], numbers[d]):  # type: ignore[arg-type]
                if z is not None and abs((x or 0) - (y or 0) - z) > _OFF + 1e-9 * abs(x or 0):
                    break
                seen += z is not None and bool(x) and bool(y)
            else:
                if seen > 1 or (seen and says):
                    return a, b
    return None


def pairs(called: Sequence[str], numbers: Sequence[Numbers | None]) -> dict[int, tuple[int, int] | None]:
    """The columns that are a difference, and of which two. None for one that is called so, but of columns that are not here."""
    amounts, out = _amounts(called, numbers), {}
    for d in amounts:
        says = bool(_SAYS.search(called[d]))
        pair = _pair(d, amounts, numbers, says, called)
        if pair or says:
            out[d] = pair
    return out


def follows(d: int, pair: tuple[int, int], totals: Sequence[float | None]) -> bool:
    """Whether the total is the difference of the two beside it already, since it was worked out from them and not added up."""
    x, y, z = (totals[i] for i in (*pair, d))
    return x is not None and y is not None and z is not None and abs(x - y - z) <= _OFF + 1e-9 * abs(x)


def shares_of_difference(called: Sequence[str], numbers: Sequence[Numbers | None]) -> list[int]:
    """The percentages that say they are of a difference."""
    return [i for i, n in enumerate(numbers) if n is not None and _is_share(called[i]) and _SAYS.search(called[i])]


def _amounts(called: Sequence[str], numbers: Sequence[Numbers | None]) -> list[int]:
    return [i for i, n in enumerate(numbers) if n is not None and not _is_share(called[i]) and any(v is not None for v in n)][:_MOST]


def _is_share(called: str) -> bool:
    return any(map(_SHARE.search, called.split("\n")))


def _sum(values: Any) -> float:
    return float(f"{math.fsum(values):.15g}")


def _again(share: Numbers, d: Numbers, total: float, bases: list[Numbers], counted: Sequence[bool]) -> float | None:
    """``share`` for the rows that are ``counted``, where it is ``d`` divided by one of ``bases``."""
    best: tuple[float, float] | None = None
    for base in bases:
        rows = [(s, z, b) for s, z, b in zip(share, d, base) if s is not None and z is not None and b]
        for times, off in ((100, 0.051), (1, 0.00051)):
            apart = max((abs(s - times * z / abs(b)) for s, z, b in rows), default=math.inf)
            under = _sum(b for b, counts in zip(base, counted) if counts and b is not None)
            if apart <= off and under and (best is None or apart < best[0]):
                best = (apart, times * total / abs(under))
    return float(f"{best[1]:.15g}") if best else None


def time_columns(called: Sequence[str], rows: Sequence[Sequence[Any]], naming: Sequence[int]) -> list[int]:
    """Which of the columns ``naming`` a row hold a time."""
    held = {i: [str(row[i]) for row in rows if row[i] is not None] for i in naming}
    return [i for i in naming if held[i] and (_WHEN.search(called[i]) or all(map(_DATE.fullmatch, held[i])))]


def periods_in(called: Sequence[str], rows: Sequence[Sequence[Any]], naming: Sequence[int]) -> list[str] | None:
    """Which month, or longer time, each row is of; None for a table without time in it. ``naming`` are the columns that say what a row is."""
    at = time_columns(called, rows, naming)
    return [" ".join(v[:7] if _DATE.fullmatch(v) else v for v in (str(row[i]) for i in at)) for row in rows] if at else None


def _covered(x: Numbers, y: Numbers, own: Numbers, periods: Sequence[str] | None) -> list[bool]:
    """Whether each row counts in the total: the period it is of has something of both."""
    of = periods or [""] * len(own)
    both = {p for p, v in zip(of, x) if v is not None} & {p for p, v in zip(of, y) if v is not None}
    return [z is not None or (p in both and (a is not None or b is not None)) for z, a, b, p in zip(own, x, y, of)]


def _each(x: Numbers, y: Numbers, own: Numbers, counted: Sequence[bool]) -> list[float | None]:
    return [None if not counts else z if z is not None else (a or 0) - (b or 0) for z, a, b, counts in zip(own, x, y, counted)]


def in_parts(called: Sequence[str], numbers: Sequence[Numbers | None], periods: Sequence[str] | None = None) -> dict[int, list[float | None]]:
    """What each row gives to the total of a difference, for the sums of some of the rows: also one with only one of the two."""
    out = {}
    for d, pair in pairs(called, numbers).items():
        own = numbers[d] or []
        if pair and None in own and _SAYS.search(called[d]):
            x, y = (numbers[i] or [] for i in pair)
            out[d] = _each(x, y, own, _covered(x, y, own, periods))
    return out


def settled(called: Sequence[str], numbers: Sequence[Numbers | None], totals: Sequence[float | None],
            hows: Sequence[str] | None = None, periods: Sequence[str] | None = None) -> tuple[list[float | None], list[dict], list[int]]:
    """``(totals, gaps, dropped)``: ``totals`` as they can stand beside each other.

    ``called`` is what each column is called, its name and heading together, and ``numbers`` has the cells of all the
    rows, with None for a column of words or codes. ``hows`` says which totals are a ``sum``, and ``periods`` which
    month each row is of. A gap is ``{"of", "has", "lacks", "rows", "counted"}``: the rows that have a number in one
    column and none in the other, and whether the total of the third counts them. ``dropped`` are the columns that got
    no total because it would follow from nothing.
    """
    out, gaps, dropped = list(totals), [], []
    shares = [i for i, n in enumerate(numbers) if n is not None and _is_share(called[i])]
    amounts = _amounts(called, numbers)
    for d in amounts:
        if totals[d] is None or (hows and hows[d] != "sum"):
            continue
        says, own = bool(_SAYS.search(called[d])), numbers[d] or []
        if None not in own:
            continue
        pair = _pair(d, amounts, numbers, says, called)
        if pair is None:
            if says and any(z is None and any(numbers[i][at] for i in amounts if i != d) for at, z in enumerate(own)):  # type: ignore[index]
                gone = [d, *(s for s in shares if totals[s] is not None and _SAYS.search(called[s]))]
                dropped += [i for i in gone if i not in dropped]
            continue
        if not says and follows(d, pair, totals):
            continue
        x, y = (numbers[i] or [] for i in pair)
        if any(z is None and x[at] is not None and y[at] is not None and x[at] != y[at] for at, z in enumerate(own)):
            dropped.append(d)
            continue
        counted = _covered(x, y, own, periods) if says else [z is not None for z in own]
        found = [{"of": d, "has": has, "lacks": lacks, "rows": rows, "counted": counts}
                 for counts in (True, False) for has, lacks, one, other in ((pair[0], pair[1], x, y), (pair[1], pair[0], y, x))
                 if (rows := [at for at, z in enumerate(own) if z is None and one[at] and other[at] is None and counted[at] == counts])]
        if not found:
            continue
        # Of three numbers each is the other two apart, and the gap is said of the one that is called a difference.
        of_these = {d, *pair}
        if says:
            gaps = [g for g in gaps if {g["of"], g["has"], g["lacks"]} != of_these]
        if not any({g["of"], g["has"], g["lacks"]} == of_these and _SAYS.search(called[g["of"]]) for g in gaps):
            gaps += found
        if says:
            out[d] = _sum(v for v in _each(x, y, own, counted) if v is not None)
        for s in shares:
            if totals[s] is None:
                continue
            again = _again(numbers[s] or [], own, float(out[d] or 0), [x, y], counted)
            if again is not None:
                out[s] = again
            elif _SAYS.search(called[s]):
                dropped.append(s)
    for i in dropped:
        out[i] = None
    return out, gaps, dropped


def told(gaps: list[dict], columns: Sequence[str], rows: Sequence[Sequence[Any]], naming: Sequence[int]) -> list[dict]:
    """``gaps`` as they are sent along with a table: the columns by name, the first rows by what stands in the columns
    ``naming``. Where a gap is all the rows of a month it is the month that is named, once."""
    out = []
    for g in gaps:
        by, names = list(naming)[:NAMED], []
        if by:
            names = [[rows[at][i] for i in by] for at in g["rows"]]
            for i in by:
                own = {str(rows[at][i]): [rows[at][i]] for at in g["rows"]}
                if len(own) <= len(names) and None not in (v for v, in own.values()) and sum(str(row[i]) in own for row in rows) == len(g["rows"]) and (len(own) < len(names) or len(by) > 1):
                    by, names = [i], list(own.values())
        out.append({"of": columns[g["of"]], "has": columns[g["has"]], "lacks": columns[g["lacks"]], "by": [columns[i] for i in by],
                    "names": names[:NAMED], "count": len(names) or len(g["rows"]), "counted": g["counted"]})
    return out


def of_table(columns: Sequence[str], labels: Sequence[str | None], rows: Sequence[Sequence[Any]], numbers: Sequence[Numbers | None],
             totals: Sequence[float | None], hows: Sequence[str] | None = None, hidden: Any = ()) -> tuple[list[float | None], list[dict], list[int]]:
    """:func:`settled` with the gaps as they are sent along."""
    called, naming = [f"{c}\n{label or ''}" for c, label in zip(columns, labels)], [i for i, c in enumerate(columns) if numbers[i] is None and c not in hidden]
    out, gaps, dropped = settled(called, numbers, totals, hows, periods_in(called, rows, naming))
    return out, told(gaps, columns, rows, naming), dropped


def of_payload(table: dict) -> tuple[list[float | None], list[dict]]:
    """``(totals, gaps)`` of a table as the simple view gets it: a sum where the rows add up, and the share of all of them."""
    from havn.engine.report_render import is_code

    columns, rows = table["columns"], table["rows"]
    numbers: list[list[float | None] | None] = []
    for i, c in enumerate(columns):
        held = [number_in(row[i]) for row in rows] if _NUMERIC.match(str(c.get("type") or "")) and not c.get("hidden") else None
        numbers.append(None if held is None or is_code(c["name"], [v for v in held if v is not None]) else held)
    totals = [_sum(v for v in n or [] if v is not None) if c.get("adds") else number_in(c.get("total")) for c, n in zip(columns, numbers)]
    return of_table([c["name"] for c in columns], [c.get("label") for c in columns], rows, numbers, totals,
                    ["sum" if c.get("adds") else "again" for c in columns], {c["name"] for c in columns if c.get("hidden")})[:2]


_TEXT = {
    "nb": ("{rows} har {has}, men ikke {lacks}, og er ", "{rows} har {has}, men ikke {lacks}, og er ", "regnet med i summen av {of}.", "ikke med i summen av {of}."),
    "en": ("{rows} has {has} but no {lacks}, and is ", "{rows} have {has} but no {lacks}, and are ", "counted in the total of {of}.", "not in the total of {of}."),
}


def low(name: str) -> str:
    return name[:1].lower() + name[1:] if name[1:2].islower() else name


def named(names: Sequence[str], count: int, locale: str) -> str:
    """The first of ``count`` rows by name, and how many more there are: "A, B and 3 more"."""
    nb, names = locale == "nb", list(names)
    if not names:
        return f"{count} {('rad' if count == 1 else 'rader') if nb else ('row' if count == 1 else 'rows')}"
    if count > len(names):
        names.append(f"{count - len(names)} {'andre' if nb else 'more'}" if count - len(names) > 1 else ("én til" if nb else "one more"))
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {'og' if nb else 'and'} {names[-1]}"


def text(gaps: list[dict], locale: str, label: Callable[[str], str], cell: Callable[[str, Any], str]) -> str:
    """What stands under the table: "December has budget but no actual, and is not in the total of variance."."""
    nb, said = locale == "nb", []
    for g in gaps:
        names = [" / ".join(filter(None, (cell(c, v) for c, v in zip(g["by"], row)))) for row in g["names"]]
        count = g["count"]
        rows = named([n for n in names if n], count, locale)
        one, many, counted, out = _TEXT["nb" if nb else "en"]
        line = ((many if count > 1 else one) + (counted if g["counted"] else out)).format(rows=rows, has=low(label(g["has"])), lacks=low(label(g["lacks"])), of=low(label(g["of"])))
        said.append(line[:1].upper() + line[1:])
    return " ".join(said)


def said_of(table: dict, gaps: list[dict], locale: str) -> str:
    """:func:`text` for a table as the simple view gets it."""
    of = {c["name"]: c for c in table["columns"]}

    def cell(name: str, value: Any) -> str:
        if value is not None and _DATE.fullmatch(str(value)) and str(of[name].get("type") or "").upper().startswith(("DATE", "TIMESTAMP")):
            return say_period(str(value)[:10], name.lower() if name.lower() in ("month", "quarter", "year", "week") else "day", locale)
        return "" if value is None else str(value)

    return text(gaps, locale, lambda name: str(of[name].get("label") or name.replace("_", " ")), cell)


# ---------------------------------------------------------------------------
# In the model of a metric
# ---------------------------------------------------------------------------


def says(*names: str) -> bool:
    """Whether one of ``names`` says it is how far two numbers are apart."""
    return any(map(_SAYS.search, names))


def _plain(node: Any) -> Any:
    """``node`` without what does not change which number it is: rounding, an empty one as 0, and the cases it is left empty in."""
    from sqlglot import exp

    while True:
        node = node.unnest()
        if isinstance(node, (exp.Cast, exp.Round, exp.Coalesce, exp.Alias)):
            node = node.this
        elif isinstance(node, exp.Case):
            said = [b for b in (*(i.args["true"] for i in node.args["ifs"]), node.args.get("default")) if b is not None and not isinstance(b, exp.Null)]
            if len(said) != 1:
                return node
            node = said[0]
        else:
            return node


def _passes(select: Any, column: str, within: dict[str, Any]) -> list[tuple[Any, str, Any]]:
    """``(select, name, what it is worked out as)`` for ``column`` of ``select``, and for each select inside that it only passes by."""
    from sqlglot import exp

    said = next((e for e in select.expressions if e.alias_or_name.lower() == column.lower()), None) if isinstance(select, exp.Select) else None
    if said is None:
        return []
    out = [(select, column.lower(), node := _plain(said))]
    if isinstance(node, exp.Column):
        sources = [select.args.get("from_", select.args.get("from")), *(select.args.get("joins") or [])]
        for table in (s.this for s in sources if s is not None):
            if node.table.lower() in ("", table.alias_or_name.lower()):
                inner = table.this if isinstance(table, exp.Subquery) else within.get(table.name.lower()) if isinstance(table, exp.Table) and not table.db else None
                if inner is not None and (deeper := _passes(inner, node.name, within)):
                    return out + deeper
    return out


def sums_apart(node: Any) -> tuple[str, str] | None:
    """The two columns whose sums ``node`` takes from each other: ``SUM(sales) - SUM(budget)``."""
    from sqlglot import exp

    sides = [_plain(side) for side in (node.this, node.expression)]
    names = [side.this.name.lower() for side in sides if isinstance(side, exp.Sum) and isinstance(side.this, exp.Column)]
    return (names[0], names[1]) if len(names) == 2 and names[0] != names[1] else None


def source(measure: str, apart: tuple[str | None, str, str], table: str, where: str, time: str | None, keys: Sequence[str],
           quoted: Callable[[str], str]) -> tuple[str, str]:
    """``(measure, table)`` for a difference that is asked for all at once, so that it is what its rows come to in :func:`settled`.

    A row with only one of the two counts where its month has both. A group with nothing to hold against anything has none.
    """
    from sqlglot import exp

    from havn.engine.wizard.plans.parts import columns_in, expression

    own, x, y = apart
    tree = expression(measure)
    used = [c for c in columns_in(tree) if c not in (own, x, y)] if isinstance(tree, exp.Expression) else []
    over = f"OVER (PARTITION BY date_trunc('month', {quoted(time)}))" if time else "OVER ()"
    both = f"count({quoted(x)}) {over} > 0 AND count({quoted(y)}) {over} > 0"
    kept = list(dict.fromkeys([*([time] if time else []), *keys, *(c for c in used if c != time and c not in keys)]))
    columns = [quoted(c) for c in kept] + [f"CASE WHEN {both} THEN {quoted(c)} END AS {quoted(c)}" for c in (x, y) if c not in kept]
    if own:
        columns += [f"CASE WHEN {quoted(own)} IS NOT NULL THEN {quoted(own)} WHEN {both} AND ({quoted(x)} IS NULL) <> ({quoted(y)} IS NULL) "
                    f"THEN coalesce({quoted(x)}, 0) - coalesce({quoted(y)}, 0) END AS {quoted(own)}",
                    f"{quoted(own)} IS NOT NULL AS has_own"]
        measure = f"CASE WHEN bool_or(has_own) OR (count({quoted(x)}) > 0 AND count({quoted(y)}) > 0) THEN {measure} END"
    body = "SELECT " + ", ".join(columns) + f" FROM {table}" + (f" {where}" if where else "")
    return measure, f"({body}) AS rows_of_both"


@lru_cache(maxsize=512)
def of_model(sql: str, column: str) -> tuple[str, str] | None:
    """The two columns of the model ``sql`` that ``column`` of it is the difference of, or None."""
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    within = {c.alias.lower(): c.this for c in tree.find_all(exp.CTE)}
    passed = _passes(tree, column, within)
    if not passed or not isinstance(passed[-1][2], exp.Sub):
        return None
    select, _, made = passed[-1]
    others = [e.alias_or_name for e in tree.expressions if e.alias_or_name and e.alias_or_name.lower() != column.lower()]
    ways = {name: [(node, at) for at, _, node in _passes(tree, name, within)] for name in others}
    found = [next((name for name, way in ways.items() if any(at is select and node == side for node, at in way)), None)
             for side in (_plain(made.this), _plain(made.expression))]
    return (found[0], found[1]) if found[0] and found[1] and found[0] != found[1] else None
