"""The total of a column that is the difference of two others.

December has a budget and no actual, and so no variance. The sum of the variances is then not the sum of the actuals
less that of the budgets: it covers only the rows that have both, and a line under the table says which ones it is
without. Where the page cannot tell which two columns one is the difference of, its total is left out rather than
shown beside two it does not follow from.

``frontend/src/table/differences.ts`` is the same rule for the browser, and ``tests/differences.json`` holds what the
tests of both read.
"""

from __future__ import annotations

import math
import re
from typing import Any, Callable, Sequence

_SAYS = re.compile(r"(?<![a-zæøå])(?:varian[cs]e|differen[cs]e|differans|diff(?![a-zæøå])|deviation|change|gap|delta|avvik|endring|forskjell)", re.IGNORECASE)
_ALL = re.compile(r"(?<![a-zæøå])(?:total|sum|i alt)", re.IGNORECASE)
_SHARE = re.compile(r"%|(^|[_ ])(prosent|percent|pct)([_ ]|$)", re.IGNORECASE)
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


def number(value: Any) -> float | None:
    """A cell as a number, or None for one that holds something else."""
    try:
        return None if value is None or isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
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


def _again(share: Numbers, d: Numbers, total: float, bases: list[Numbers]) -> float | None:
    """``share`` for the rows that have both, where it is ``d`` divided by one of ``bases``."""
    best: tuple[float, float] | None = None
    for base in bases:
        rows = [(s, z, b) for s, z, b in zip(share, d, base) if s is not None and z is not None and b]
        for times, off in ((100, 0.051), (1, 0.00051)):
            apart = max((abs(s - times * z / abs(b)) for s, z, b in rows), default=math.inf)
            under = _sum(b for z, b in zip(d, base) if z is not None and b is not None)
            if apart <= off and under and (best is None or apart < best[0]):
                best = (apart, times * total / abs(under))
    return float(f"{best[1]:.15g}") if best else None


def settled(called: Sequence[str], numbers: Sequence[Numbers | None], totals: Sequence[float | None],
            hows: Sequence[str] | None = None) -> tuple[list[float | None], list[dict], list[int]]:
    """``(totals, gaps, dropped)``: ``totals`` as they can stand beside each other.

    ``called`` is what each column is called, its name and heading together, and ``numbers`` has the cells of all the
    rows, with None for a column of words or codes. ``hows`` says which totals are a ``sum``. A gap is
    ``{"of", "has", "lacks", "rows"}``: the rows that have a number in one column and none in the other, and so are not
    in the total of the third. ``dropped`` are the columns that got no total because it would follow from nothing.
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
        if follows(d, pair, totals):
            continue
        x, y = (numbers[i] or [] for i in pair)
        without = {(has, lacks): [at for at, z in enumerate(own) if z is None and one[at] and other[at] is None]
                   for has, lacks, one, other in ((pair[0], pair[1], x, y), (pair[1], pair[0], y, x))}
        if any(z is None and x[at] is not None and y[at] is not None and x[at] != y[at] for at, z in enumerate(own)):
            dropped.append(d)
            continue
        if not any(without.values()):
            continue
        gaps += [{"of": d, "has": has, "lacks": lacks, "rows": rows} for (has, lacks), rows in without.items() if rows]
        for s in shares:
            if totals[s] is None:
                continue
            again = _again(numbers[s] or [], own, float(totals[d] or 0), [x, y])
            if again is not None:
                out[s] = again
            elif _SAYS.search(called[s]):
                dropped.append(s)
    for i in dropped:
        out[i] = None
    return out, gaps, dropped


def told(gaps: list[dict], columns: Sequence[str], rows: Sequence[Sequence[Any]], naming: Sequence[int]) -> list[dict]:
    """``gaps`` as they are sent along with a table: the columns by name, the first rows by what stands in the columns
    ``naming``. Where all the rows of a month are left out it is the month that is named, once."""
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
                    "names": names[:NAMED], "count": len(names) or len(g["rows"])})
    return out


def of_table(columns: Sequence[str], labels: Sequence[str | None], rows: Sequence[Sequence[Any]], numbers: Sequence[Numbers | None],
             totals: Sequence[float | None], hows: Sequence[str] | None = None, hidden: Any = ()) -> tuple[list[float | None], list[dict], list[int]]:
    """:func:`settled` with the gaps as they are sent along."""
    out, gaps, dropped = settled([f"{c}\n{label or ''}" for c, label in zip(columns, labels)], numbers, totals, hows)
    return out, told(gaps, columns, rows, [i for i, c in enumerate(columns) if numbers[i] is None and c not in hidden]), dropped


_TEXT = {
    "nb": ("{rows} har {has}, men ikke {lacks}, og er ikke med i summen av {of}.",) * 2,
    "en": ("{rows} has {has} but no {lacks}, and is not in the total of {of}.", "{rows} have {has} but no {lacks}, and are not in the total of {of}."),
}


def _low(name: str) -> str:
    return name[:1].lower() + name[1:] if name[1:2].islower() else name


def text(gaps: list[dict], locale: str, label: Callable[[str], str], cell: Callable[[str, Any], str]) -> str:
    """What stands under the table: "December has budget but no actual, and is not in the total of variance."."""
    nb, said = locale == "nb", []
    for g in gaps:
        names = [" / ".join(filter(None, (cell(c, v) for c, v in zip(g["by"], row)))) for row in g["names"]]
        names, count = [n for n in names if n], g["count"]
        if not names:
            names = [f"{count} {('rad' if count == 1 else 'rader') if nb else ('row' if count == 1 else 'rows')}"]
        elif count > len(names):
            names.append(f"{count - len(names)} {'andre' if nb else 'more'}" if count - len(names) > 1 else ("én til" if nb else "one more"))
        rows = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {'og' if nb else 'and'} {names[-1]}"
        line = _TEXT["nb" if nb else "en"][count > 1].format(rows=rows, has=_low(label(g["has"])), lacks=_low(label(g["lacks"])), of=_low(label(g["of"])))
        said.append(line[:1].upper() + line[1:])
    return " ".join(said)
