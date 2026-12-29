"""What a product is sold for now, and what it must cost to break even: worked out here, for every place that says it.

"Now" is the price on the newest sale, and not an average. "Must" is the price to
put on it, in whole kroner, when as many are sold with as much discount as in the
period it is worked out from: this year so far, or the last twelve months until
March is over. The same product then has one such price, whatever period an answer
is of. With a higher price it also carries more of the shared costs and of the
freight, the way the answer divides them, so the answer itself shows zero at it.
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable

from havn.engine.wizard import rules
from havn.engine.wizard.periods import add_months
from havn.engine.wizard.splitting import ROUNDING, _FREIGHT, _months

#: A higher price than this many percent more is no advice.
MOST_RISE = 100
#: How far down the price is looked for, in percent.
_LEAST = -60
#: What the standard rate of VAT adds, by what the amounts are written in.
_VAT = {"kr": 25, "nok": 25, "sek": 25, "dkk": 25}
#: Less than this part taken off is no discount to speak of.
_SOME = 0.005
_LINES = "bronze.shop_order_line JOIN bronze.shop_order USING (order_id)"
#: Until this month is over there is too little of the year to say anything from.
_SHORT_YEAR = 3


@dataclass(frozen=True)
class Price:
    #: The price on the newest sale and its day, or None where the data has no prices.
    now: Decimal | None
    sold_on: date | None
    #: What one was sold for in the period, after discounts. None where nobody knows how many were sold.
    got: Decimal | None
    #: What it must cost with as much discount as in the period, and with none.
    must: Decimal | None
    bare: Decimal | None
    #: The discount in whole percent.
    discount: int
    #: How much more than in the period, in whole percent.
    percent: int
    #: The first day of the period.
    since: date
    #: Whether the prices are known to be without VAT.
    without_vat: bool

    @property
    def enough(self) -> bool:
        """Whether it already breaks even at the price it has now."""
        return self.now is not None and self.must is not None and self.now >= self.must


def since(today: date) -> date:
    """The first day of what a question without a time is about: this year, or twelve whole months until March is over."""
    first = today.replace(day=1)
    return add_months(first, -12) if today.month <= _SHORT_YEAR else first.replace(month=1)


def prices(fetch: Callable[[str], dict], read: Callable[..., dict], answer: dict, metrics: dict, keys: list[Any], *, freight: bool,
           units: str | None, today: date) -> dict[Any, Price]:
    """``{key: Price}`` for the products ``keys``. One is left out when it was not sold in the period, or no price would do.

    ``read`` gives the answer's rows with other metrics, per month and of all dates. ``units`` is the column that says how
    many were sold. Empty where the way the shared costs are divided is not known.
    """
    drop, dim = answer["drop"], str(answer["spec"]["dimensions"][0])
    split, carries, saves = drop.get("split") or {}, metrics.get(drop.get("carries")), metrics.get(drop.get("saves"))
    accounts = rules.ranges(str(split.get("accounts") or ""))
    if split.get("own") or not accounts or carries is None or saves is None or not all(str(split.get(k) or "").isidentifier() for k in ("month", "sales")):
        return {}

    def other(name: str, measure: str, of: Any = carries) -> Any:
        return replace(of, name=name, measure=measure, time_dimension=split["month"], unit="", label="")

    has = [c for c in fetch(f"SELECT * FROM {carries.model} LIMIT 0")["columns"] if _FREIGHT.search(c)] if freight else []
    more = {"price_saves": other("price_saves", saves.measure, saves), "price_sales": other("price_sales", f"SUM(\"{split['sales']}\")"),
            "price_part": other("price_part", carries.measure)}
    if has:
        more["price_freight"] = other("price_freight", f'SUM("{has[0]}")')
    if units:
        more["price_units"] = other("price_units", f'SUM("{units}")')
    got = read({**metrics, **more}, list(more), "month", whole=True)
    at = {c.lower(): i for i, c in enumerate(got["columns"])}
    every = [(r[at[dim.lower()]], date.fromisoformat(str(r[at["month"]])[:10]), {n: float(r[at[n]] or 0) for n in more})
             for r in got["rows"] if r[at["month"]] is not None]
    if not every:
        return {}
    newest = max(month for _, month, _ in every)
    # Data that ends in an earlier year is told of as it was then.
    first = since(today if newest >= since(today) else newest)
    books = {date.fromisoformat(str(m)[:10]): (float(costs or 0), float(income)) for m, costs, income in fetch(
        f"SELECT month, costs, income FROM ({_months(accounts)})")["rows"]}
    sold = {k: [(month, n) for key, month, n in every if key == k and month >= first] for k in keys}
    sold = {k: rows for k, rows in sold.items() if rows and _divided_so(rows, books)}
    shop = _shop(fetch, dim, list(sold), first)
    freights = _freights(fetch, dim, list(sold), first) if freight and sold else {}
    out = {}
    for k, rows in sold.items():
        whole = {n: sum(r[n] for _, r in rows) for n in more}
        lines = shop.get(k)
        if lines and abs(lines["net"] - whole["price_sales"]) > ROUNDING * 100:
            lines = None
        carried = freights.get(k) or {}
        if carried and (abs(carried[0][1] - whole["price_sales"]) > ROUNDING * 100 or has and abs(carried[0][0] - whole["price_freight"]) > ROUNDING * 100):
            # The orders are not those of the answer, or it divides the freight in another way: then the price does not change it.
            carried = {}
        # A month without income has no part for anybody.
        parts = [(n["price_sales"], *books[month]) for month, n in rows if month in books]
        k_ = _breaks_even(whole["price_saves"], whole["price_sales"], parts, {p: v[0] for p, v in carried.items()})
        if k_ is None:
            continue
        out[k] = _price(k_, whole["price_sales"], lines, whole.get("price_units") or (lines or {}).get("units"), first)
    return out


def _divided_so(rows: list[tuple[date, dict]], books: dict[date, tuple[float, float]]) -> bool:
    """Whether every month's part of the shared costs is by sales, as :mod:`splitting` says."""
    return any(month in books for month, _ in rows) and all(
        abs(n["price_part"] - (n["price_sales"] * books[month][0] / books[month][1] if month in books else 0)) <= ROUNDING for month, n in rows)


def _breaks_even(saves: float, sales: float, parts: list[tuple[float, float, float]], freights: dict[int, float]) -> float | None:
    """How many times the price of the period nothing is lost at, when as many are sold. None for more than :data:`MOST_RISE`."""
    if sales <= 0:
        return None

    def left(k: float) -> float:
        carried = sum(costs * s * k / (income + s * (k - 1)) for s, costs, income in parts)
        return saves + (k - 1) * sales - (_between(freights, (k - 1) * 100) - freights.get(0, 0)) - carried

    low, high = 1 + _LEAST / 100, 1 + MOST_RISE / 100
    if left(high) < 0:
        return None
    for _ in range(50):
        middle = (low + high) / 2
        low, high = (middle, high) if left(middle) < 0 else (low, middle)
    return high


def _between(known: dict[int, float], percent: float) -> float:
    if not known:
        return 0
    below = max((p for p in known if p <= percent), default=min(known))
    above = min((p for p in known if p >= percent), default=max(known))
    return known[below] if above == below else known[below] + (known[above] - known[below]) * (percent - below) / (above - below)


def _price(k: float, sales: float, lines: dict | None, units: float | None, first: date) -> Price:
    def up(value: float) -> Decimal:
        # Rounded up to a whole krone, but not for the last digits of a sum.
        return Decimal(math.ceil(value - 1e-6))

    percent = math.ceil((k - 1) * 100 - 1e-6)
    if not units or units <= 0:
        return Price(None, None, None, None, None, 0, percent, first, False)
    each = sales / units
    off = 1 - lines["net"] / lines["gross"] if lines and lines["gross"] > 0 else 0
    off = off if off >= _SOME else 0
    return Price(
        now=Decimal(str(lines["now"])) if lines else None, sold_on=lines["on"] if lines else None, got=Decimal(str(round(each, 2))),
        must=up(each * k / (1 - off)), bare=up(each * k) if off else None, discount=max(1, round(off * 100)) if off else 0, percent=percent,
        since=first, without_vat=bool(lines))


def _in(dim: str, keys: list[Any]) -> str:
    from havn.engine.semantic import _value_literal

    return f"\"{dim}\" IN ({', '.join(_value_literal(k, dim) for k in keys)})"


def _shop(fetch: Callable[[str], dict], dim: str, keys: list[Any], first: date) -> dict[Any, dict]:
    """What the orders of a web shop say of each product since ``first``. Empty where there are none, or the reader may not see them."""
    if not keys:
        return {}
    try:
        rows = fetch(
            f"SELECT \"{dim}\", CAST(SUM(quantity) AS DOUBLE), CAST(SUM(quantity * list_price) AS DOUBLE), CAST(SUM(line_amount) AS DOUBLE), "
            f"CAST(ARG_MAX(list_price, CAST(order_date AS VARCHAR) || order_id) AS DOUBLE), CAST(MAX(order_date) AS DATE), "
            f"CAST(SUM(amount_ex_vat) AS DOUBLE) FROM {_LINES} WHERE order_date >= DATE '{first}' AND {_in(dim, keys)} GROUP BY 1")["rows"]
    except Exception:  # noqa: BLE001 - a company without a web shop has its prices from the numbers of the answer
        return {}
    return {k: {"units": units, "gross": gross, "net": net, "now": now, "on": on if isinstance(on, date) else date.fromisoformat(str(on)[:10])}
            for k, units, gross, net, now, on, _ in rows if units and gross and net and now}


def _freights(fetch: Callable[[str], dict], dim: str, keys: list[Any], first: date) -> dict[Any, dict[int, tuple[float, float]]]:
    """``{product: {percent more on the price: (the freight it carries, what it was sold for)}}``, by its part of each order."""
    try:
        rows = fetch(
            f"WITH mine AS (SELECT \"{dim}\" AS k, order_id, CAST(SUM(line_amount) AS DOUBLE) AS own FROM {_LINES} "
            f"WHERE order_date >= DATE '{first}' AND {_in(dim, keys)} GROUP BY 1, 2 HAVING SUM(line_amount) > 0), "
            f"orders AS (SELECT order_id, CAST(SUM(line_amount) AS DOUBLE) AS whole, CAST(ANY_VALUE(shipping_cost) AS DOUBLE) AS freight "
            f"FROM {_LINES} WHERE order_date >= DATE '{first}' GROUP BY 1) "
            f"SELECT k, p, SUM(freight * own * (1 + p / 100.0) / (whole + own * p / 100.0)), SUM(own) "
            f"FROM mine JOIN orders USING (order_id) CROSS JOIN range({_LEAST}, {MOST_RISE + 1}, 2) t(p) GROUP BY 1, 2")["rows"]
    except Exception:  # noqa: BLE001 - as above: the freight then stays as it is
        return {}
    out: dict[Any, dict[int, tuple[float, float]]] = {}
    for k, p, carried, own in rows:
        out.setdefault(k, {})[int(p)] = (float(carried or 0), float(own))
    return out


# -- in words ------------------------------------------------------------------


def with_vat(value: Decimal, unit: str) -> Decimal | None:
    rate = _VAT.get(unit.lower())
    return (value * (100 + rate) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP) if rate else None


def payload(price: Price | None, unit: str, locale: str) -> dict | None:
    """The two prices as they are written, and what is said about them; None where only a percentage is known."""
    from havn.engine.wizard.copy import t

    if price is None or price.must is None:
        return None
    vat = _VAT.get(unit.lower()) if price.without_vat else None

    def money(value: Decimal | None) -> str | None:
        return whole(value, unit, locale) if value is not None else None

    return {"now": money(price.now), "must": money(price.must), "enough": price.enough,
            "vat": {"now": money(with_vat(price.now, unit)) if price.now is not None else None, "must": money(with_vat(price.must, unit)),
                    "label": t("price.vat", locale, percent=vat)} if vat else None,
            "said": said(price, unit, locale), "note": note(price, unit, locale),
            # The same, for what is worked out from them: numbers and dates as a page can carry them.
            "unit": unit, "amounts": {k: float(v) if isinstance(v, Decimal) else str(v) if isinstance(v, date) else v for k, v in asdict(price).items()}}


def _price_of(written: dict) -> Price:
    """The :class:`Price` a :func:`payload` was made from."""
    a = written["amounts"]
    return Price(**{**a, **{k: Decimal(str(a[k])) for k in ("now", "got", "must", "bare") if a[k] is not None},
                    **{k: date.fromisoformat(a[k]) for k in ("sold_on", "since") if a[k] is not None}})


def whole(value: Decimal, unit: str, locale: str) -> str:
    """A price nobody reads øre of, except one that is only some kroner."""
    from havn.engine.wizard.openings import amount

    return amount(value if abs(value) < 10 else value.quantize(Decimal(1), rounding=ROUND_HALF_UP), unit, locale)


def said(price: Price, unit: str, locale: str) -> str:
    """The one sentence: what it is sold for now, and what it must cost."""
    from havn.engine.wizard.copy import t

    if price.must is None:
        return ""
    must = whole(price.must, unit, locale)
    if price.enough:
        return t("price.enough", locale, now=whole(price.now, unit, locale))
    if price.now is not None:
        return t("price.said", locale, now=whole(price.now, unit, locale), must=must)
    return t("price.said_mean", locale, got=whole(price.got, unit, locale), must=must)


def note(price: Price, unit: str, locale: str) -> str:
    """What the price takes for given: the period, how many are sold and how much discount is given."""
    from havn.engine.wizard.copy import t

    when = t("price.this_year" if price.since.month == 1 and price.since.day == 1 else "price.last12", locale)
    out = [t("price.without_vat", locale)] if price.without_vat else []
    if price.bare is not None:
        out += [t("price.with_discount", locale, when=when, percent=price.discount), t("price.bare", locale, bare=whole(price.bare, unit, locale))]
    else:
        out.append(t("price.as_many", locale, when=when))
    return " ".join(out)


_ASKED = re.compile(r"\b(?:hva (?:må|bør|skal|burde)\b.*\b(?:koste\w*|prise?n?\w*)|hvilke[nt]? pris\w*|(?:ny|nye|riktig|riktige) pris\w*|pris\w*[^.?!]*\b(?:må|bør|skal)\b"
                    r"|(?:må|bør|skal)\b[^.?!]*\bpris\w*|what (?:must|should|do|does)\b.*\b(?:cost|price\w*)|(?:new|right) prices?|which price|break[- ]?even price)", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ \u00a0.]\d{3})+|\d{2,7})(?:[.,]\d{1,2})?(?![\d%])(?!\s*%)")
_ABOUT_PRICE = re.compile(r"\b(kost\w*|pris\w*|kr|kroner|selge\w*|selger|tar|costs?|price\w*|sells?|charge\w*)\b", re.IGNORECASE)


def asks(text: str) -> bool:
    """Whether ``text`` asks what something must cost."""
    return bool(_ASKED.search(text))


def named_in(text: str) -> Decimal | None:
    """The price somebody says it has: "drillen koster jo 2390 alt"."""
    found = _NUMBER.findall(text)
    if len(found) != 1 or not _ABOUT_PRICE.search(text):
        return None
    return Decimal(re.sub(r"\D", "", found[0]))


def against(written: dict, theirs: Decimal, locale: str) -> list[str]:
    """What is said to somebody who says that it costs ``theirs`` already."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.figures import say_period

    price, unit = _price_of(written), written["unit"]

    def money(value: Decimal) -> str:
        return whole(value, unit, locale)

    vat = with_vat(price.now, unit) if price.now is not None and price.without_vat else None
    out, as_now = [], price.now is not None and abs(theirs - price.now) <= 1
    if as_now:
        out.append(t("price.yes", locale, now=money(price.now)))
    elif vat is not None and abs(theirs - vat) <= 1:
        out.append(t("price.yes_vat", locale, theirs=money(theirs), now=money(price.now)))
        as_now = True
    elif price.now is not None:
        out.append(t("price.newest", locale, now=money(price.now), when=say_period(price.sold_on, "day", locale)))
    if as_now and price.discount and price.got is not None:
        out.append(t("price.after_discount", locale, got=money(price.got),
                     when=t("price.this_year" if price.since.month == 1 and price.since.day == 1 else "price.last12", locale)))
    mine = price.now if as_now else theirs
    if mine >= price.must:
        out.append(t("price.holds", locale, theirs=money(mine)))
    else:
        more = with_vat(price.must, unit) if price.without_vat else None
        out.append(t("price.still" if price.bare is not None else "price.still_bare", locale,
                     must=t("price.both", locale, must=money(price.must), more=money(more)) if more is not None else money(price.must)))
    if price.bare is not None:
        out.append(t("price.bare", locale, bare=money(price.bare)))
    return out
