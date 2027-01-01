"""The figures a language model writes a text from, and what plain code can tell of the text.

Whoever asks a model for a text sends the figures as a list. A
:class:`Figure` has an id, what it is, whom it is about, its period and its
kind. The model gives each sentence with the ids of the figures it used, and
:func:`problems` holds the sentence against those and no others::

    problems(sentence, cited, every, locale)    # [] when nothing is wrong

* every number is one of them, rounded the ordinary way ("1,2 mill." for
  1 234 567), with a unit that fits its kind;
* every month, quarter, year and name in it belongs to one of them, and a
  number that stands right before a period, or is about somebody, is that
  period's or theirs;
* a change is not said to go the other way.

This is the first line only. It knows a few words, and is not meant to know
more: whether a sentence follows from its figures is for a second reader
(:mod:`.text_check`).

Nothing here reads the warehouse or calls a model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from havn.engine.rounding import places, rounded

MONTHS = {
    "nb": ("januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober", "november",
           "desember"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
}
#: "May" and "mars" are words of their own too, so an English month counts only with a capital.
_MONTH_AT = {m: i + 1 for names in (*MONTHS.values(), [m.capitalize() for m in MONTHS["nb"]]) for i, m in enumerate(names)}
_ONES = {
    "nb": ("to", "tre", "fire", "fem", "seks", "sju", "åtte", "ni", "ti", "elleve", "tolv", "tretten", "fjorten", "femten",
           "seksten", "sytten", "atten", "nitten"),
    "en": ("two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
           "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"),
}
_TENS = {
    "nb": ("tjue", "tretti", "førti", "femti", "seksti", "sytti", "åtti", "nitti", "hundre"),
    "en": ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred"),
}
_ONE = {"nb": ("en", "én", "ett", "ett"), "en": ("one",)}


def _numerals(locale: str) -> dict[str, int]:
    """Number words up to a hundred, as they are written in one word or with a hyphen."""
    ones = {w: i + 2 for i, w in enumerate(_ONES[locale])}
    ones |= {"syv": 7} if locale == "nb" else {}
    out = {**ones, "dusin": 12, "dozen": 12}
    for i, ten in enumerate(_TENS[locale]):
        out[ten] = 10 * (i + 2)
        if i < 8:
            small = {**{w: v for w, v in ones.items() if v < 10}, **{w: 1 for w in _ONE[locale]}}
            out |= {f"{ten}{'-' if locale == 'en' else ''}{w}": 10 * (i + 2) + v for w, v in small.items()}
    return out


_NUMERALS = {lo: _numerals(lo) for lo in _ONES}
_NUMERAL_RE = {lo: re.compile(r"\b(" + "|".join(sorted(words, key=len, reverse=True)) + r")\b", re.IGNORECASE)
               for lo, words in _NUMERALS.items()}
_FRACTIONS = {
    "nb": r"halvparten|halvert\w*|halverin\w*|dobbel\w*|dobl\w*|firedobl\w*|tredobl\w*|\w*tredel\w*|\w*tredjedel\w*|\w*firedel\w*"
          r"|\w*fjerdedel\w*|\w*femdel\w*|\w*femtedel\w*|\w*tidel\w*|\w*tiendedel\w*|ganger så",
    "en": r"half|halved|halving|double[sd]?|doubling|twice|triple[sd]?|tripling|thirds?|two-thirds|quarter of|fifths?|tenths?|times as",
}
_SCALES = {"tusen": 3, "thousand": 3, "k": 3, "mill": 6, "millioner": 6, "million": 6, "m": 6, "milliard": 9, "milliarder": 9,
           "mrd": 9, "billion": 9, "bn": 9}
_UNITS = (("points", r"prosentpoeng|percentage points?|points?"), ("percent", r"prosent|percent|%"),
          ("money", r"kr(?![\w])|kroner|nok\b"), ("days", r"dager|dag\b|days?\b"))
_NUMBER_RE = re.compile(
    r"(?:(?<![\w.,%])(?P<sign>[-−+]))?(?<![\w.,])(?P<digits>\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?!\w)"
    r"(?:[ \u00a0\u202f]?(?P<scale>" + "|".join(sorted(_SCALES, key=len, reverse=True)) + r")\b\.?)?"
    r"(?:[ \u00a0\u202f-]?(?P<unit>" + "|".join(u for _, u in _UNITS) + r"))?", re.IGNORECASE)
_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})(?:-(\d{2}))?(?:[T ]\d{2}:\d{2}\S*)?")
_YEAR_RE = re.compile(r"(?<![\w.,])(?:19|20)\d{2}(?![\w%]|[.,]\d| ?(?:%|kr\b|kroner))")
_ORDINALS = {"første": 1, "andre": 2, "tredje": 3, "fjerde": 4, "first": 1, "second": 2, "third": 3, "fourth": 4}
_QUARTER_RE = re.compile(r"\b(?:([1-4])\. kvartal|Q([1-4])\b|(" + "|".join(_ORDINALS) + r") (?:kvartal|quarter))", re.IGNORECASE)
_MONTH_RE = re.compile(r"(?:\b(\d{1,2})\.? )?\b(" + "|".join(_MONTH_AT) + r")\b(?: (\d{4})\b)?")
_AND_TO = r"og|til|til og med|and|to|through"
_MONTHS_RE = re.compile(rf"{_MONTH_RE.pattern}(?: (?:{_AND_TO}) {re.sub(r'[?]P<[a-z]+>', '', _MONTH_RE.pattern)})?")
_UP = r"øk\w*|ste[gi]\w*|voks\w*|opp|oppgang\w*|løft\w*|høyere|rose|rise[ns]?|rising|increas\w*|grew|grow\w*|up(?! to)|lift\w*|higher|above"
_DOWN = r"fall\w*|falt|sank|sunk\w*|synk\w*|ned|nedgang\w*|reduser\w*|lavere|fell|drop\w*|declin\w*|decreas\w*|down|lower|below"
#: How far ordinary rounding to whole thousands or millions may be from the figure.
_FAR = Decimal("0.05")
_CENT = Decimal("0.01")


def say(value: Any, unit: str | None = None, locale: str = "nb", *, signed: bool = False,
        digits: int | None = None) -> str | None:
    """``value`` as a person writes it: whole from a thousand up, one decimal for a percentage.
    Give ``digits`` for one that stands beside others."""
    if value is None or isinstance(value, bool):
        return None
    digits = places([value], unit) if digits is None else digits
    v = rounded(value, digits)
    text = f"{abs(v):,.{digits}f}"
    if locale == "nb":
        text = text.replace(",", " ").replace(".", ",")
    sign = "-" if v < 0 else "+" if signed and v > 0 else ""
    if unit == "points":
        unit = "prosentpoeng" if locale == "nb" else "percentage points"
    return sign + text + (("" if unit == "%" and locale == "en" else " ") + unit if unit else "")


def percent_of(moved: Any, before: Any, most: float = 100) -> float | None:
    """``moved`` in percent of ``before``, or None where that says nothing: from zero or a loss, down to a loss, or up by more than ``most``.

    In a sentence the amount says better that something is more than twice as much. A report has a column for it.
    """
    if before <= 0 or before + moved < 0:
        return None
    percent = float(moved) / float(before) * 100
    return percent if percent <= most else None


def day_of(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    m = _ISO_RE.match(str(value or ""))
    try:
        return date(int(m[1]), int(m[2]), int(m[3] or 1)) if m else None
    except ValueError:
        return None


def say_period(value: Any, grain: str | None, locale: str) -> str | None:
    """"november 2026", "4. kvartal 2026", "2026", "3. november 2026"."""
    d = day_of(value)
    if d is None:
        return None if value is None else str(value)
    if grain == "year":
        return str(d.year)
    if grain == "quarter":
        q = (d.month - 1) // 3 + 1
        return f"{q}. kvartal {d.year}" if locale == "nb" else f"Q{q} {d.year}"
    month = f"{MONTHS[locale][d.month - 1]} {d.year}"
    if grain == "month":
        return month
    day = f"{d.day}. {month}" if locale == "nb" else f"{d.day} {month}"
    return day if grain != "week" else f"uken fra {day}" if locale == "nb" else f"the week of {day}"


def say_span(start: date, end: date, locale: str) -> str:
    """From ``start`` up to, not including, ``end``, both the first of a month: "januar til november 2026"."""
    last = end - timedelta(days=1)
    if (start.year, start.month) == (last.year, last.month):
        return say_period(start, "month", locale)
    if (start.month, last.month) == (1, 12) and start.year == last.year:
        return str(start.year)
    if start.year == last.year and start.month % 3 == 1 and last.month == start.month + 2:
        return say_period(start, "quarter", locale)
    first = MONTHS[locale][start.month - 1] if start.year == last.year else say_period(start, "month", locale)
    return f"{first} {_TO[locale]} {say_period(last, 'month', locale)}"


_TO = {"nb": "til", "en": "to"}


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------

#: ``amount`` has no unit of its own: money in the company's currency unless its name says something else.
#: ``text`` is words that may be repeated, with the numbers and dates in them.
KINDS = ("money", "amount", "percent", "points", "count", "days", "text")


@dataclass(frozen=True)
class Figure:
    """One figure as a model gets it. ``about`` is a name from the data; what is no name is in ``what``."""

    id: str
    what: str
    value: str
    kind: str
    about: str | None = None
    period: str | None = None
    #: The value is the difference between two others, and ``value`` has its sign.
    change: bool = False
    #: Its place among the others: "1 of 18, largest first".
    place: str | None = None

    def sent(self) -> dict:
        out = {"id": self.id, "what": self.what, "about": self.about, "period": self.period, "kind": self.kind,
               "value": self.value, "place": self.place}
        if self.change:
            out["direction"] = "down" if self.value.startswith("-") else "up" if self.value.startswith("+") else "none"
        return {k: v for k, v in out.items() if v is not None}


@dataclass(frozen=True)
class _Number:
    value: Decimal
    kind: str | None  # of the unit written after it, or None
    step: Decimal     # the size of its last digit
    signed: bool
    text: str
    start: int = 0
    end: int = 0

    def is_near(self, other: _Number) -> bool:
        """Whether this number, as written, is ``other`` rounded to the digits it has."""
        if self.value.is_nan():
            return False
        off = abs(abs(self.value) - abs(other.value))
        if off <= _CENT / 2 and self.step <= other.step:
            return True
        return off <= self.step / 2 and (self.step <= 1 or off <= _FAR * abs(other.value))


def _kind(unit: str) -> str | None:
    return next((k for k, u in _UNITS if re.fullmatch(u, unit, re.IGNORECASE)), None) if unit else None


def _numbers(text: str, locale: str) -> list[_Number]:
    out = []
    for m in _NUMBER_RE.finditer(text):
        raw = re.sub(r"[ \u00a0\u202f]", "", m["digits"])
        point, group = (",", ".") if locale == "nb" else (".", ",")
        if group in raw and not re.fullmatch(r"\d{1,3}(?:%s\d{3})+(?:%s\d+)?" % (re.escape(group), re.escape(point)), raw):
            raw, point = raw.replace(point, ""), group  # "12.5" in Norwegian
        else:
            raw = raw.replace(group, "")
        raw = raw.replace(point, ".")
        try:
            value = Decimal(raw)
        except ArithmeticError:  # two decimal points
            value, raw = Decimal("NaN"), "0"
        scale = _SCALES.get((m["scale"] or "").lower(), 0)
        places = len(raw.partition(".")[2])
        zeros = len(raw) - len(raw.rstrip("0")) if not places and not scale and value >= 1000 else 0
        value = value.scaleb(scale) * (-1 if m["sign"] in ("-", "−") else 1)
        out.append(_Number(value, _kind(m["unit"] or ""), Decimal(1).scaleb(scale - places + zeros), bool(m["sign"]),
                           m.group(0).strip(), m.start(), m.end()))
    return out


@dataclass
class _Dates:
    """The periods a text names. A month without a year has the year that comes after it, or None."""

    years: set[int] = field(default_factory=set)
    months: set[tuple[int | None, int]] = field(default_factory=set)
    quarters: set[tuple[int | None, int]] = field(default_factory=set)
    days: set[tuple[int, int]] = field(default_factory=set)

    @classmethod
    def of(cls, text: str) -> _Dates:
        out = cls()
        for m in _ISO_RE.finditer(text):
            if d := day_of(m.group(0)):
                out._add(d.year, d.month, d.day if m[3] else None)
        text = _ISO_RE.sub(" ", text)
        years = [(m.start(), int(m.group(0))) for m in _YEAR_RE.finditer(text)]
        out.years |= {y for _, y in years}

        def year_after(at: int) -> int | None:
            return next((y for i, y in years if i >= at), None)

        for m in _MONTH_RE.finditer(text):
            out._add(int(m[3]) if m[3] else year_after(m.end()), _MONTH_AT[m[2]], int(m[1]) if m[1] else None)
        for m in _QUARTER_RE.finditer(text):
            out.quarters.add((year_after(m.end()), _quarter(m)))
        return out

    def _add(self, year: int | None, month: int, day: int | None) -> None:
        if year:
            self.years.add(year)
        self.months.add((year, month))
        if day:
            self.days.add((month, day))

    def has(self, year: int | None, month: int, day: int | None = None) -> bool:
        return any(m == month and year in (None, y) for y, m in self.months) and (day is None or (month, day) in self.days)

    def has_quarter(self, year: int | None, quarter: int) -> bool:
        months = {(y, (m - 1) // 3 + 1) for y, m in self.months}
        return any(q == quarter and (year is None or y in (None, year)) for y, q in self.quarters | months)


def _quarter(m: re.Match) -> int:
    return int(m[1] or m[2] or 0) or _ORDINALS[m[3].lower()]


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

#: Between two numbers that share the unit of the last one: "fra 41,6 i september til 32,7 %".
_MAX_BETWEEN = 4
_CLAUSE_RE = re.compile(r"[;:]\s|,\s|\b(?:mens|men|og|while|but|and|whereas)\b", re.IGNORECASE)
_NEXT_PERIOD_RE = re.compile(r"^\W{0,2}(?:i|in|for|per|as of) ")
#: What may follow a number that carries no unit, when it is not a count of something.
_GOES_ON_RE = re.compile(r"^\W*(?:$|(?:i|til|og|mot|fra|per|for|eller|av|in|to|and|from|against|of|or|than|enn|på|så|mens|men|while|but)\b)|^\W*[,.;:)]",
                         re.IGNORECASE)


def _named(name: str, text: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text))


def _spoken_of(name: str, text: str) -> bool:
    """Whether ``text`` names ``name``, in any inflection: "lønnen" for "Lønn"."""
    if _named(name, text):
        return True
    if name.startswith("["):
        return False
    said = re.findall(r"\w+", text.lower())
    return any(w.startswith(own[:4]) for own in re.findall(r"\w{3,}", name.lower()) for w in said)


def problems(text: str, cited: list[Figure], every: list[Figure], locale: str) -> list[str]:
    """What in ``text`` its figures do not bear out, in English, for the model that wrote it."""
    out: list[str] = []
    # What the number is may be said without naming it as a source: "the last 12 months".
    cited = [*cited, *(f for f in every if f.kind == "text" and f not in cited)]
    if m := re.search(rf"\b(?:{_FRACTIONS[locale]})\b", text, re.IGNORECASE):
        out.append(f'"{m.group(0)}" is not a figure you were given; write the share or the number from the message')

    own = {f.about for f in cited if f.about}
    said = " ".join([*own, *(f.what for f in cited), *(f.value for f in cited if f.kind == "text")])
    for name in sorted({f.about for f in every if f.about} - own):
        if _named(name, text) and not _named(name, said):
            out.append(f"the sentence names {name}, and none of the figures you gave for it are about {name}")

    known = _Dates.of(" ; ".join(" ; ".join(filter(None, (f.what, f.about, f.period, f.value if f.kind == "text" else None)))
                                 for f in cited))
    bare = text
    # "Konto 3000" is a name and not a number, and neither is a stand-in.
    for name in sorted(own, key=len, reverse=True):
        bare = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", lambda m: "x" * len(m.group(0)), bare)
    bare = re.sub(r"\[[^\[\]]*\]", lambda m: "x" * len(m.group(0)), bare)

    def blank(m: re.Match) -> str:
        return " " * len(m.group(0))

    def month(m: re.Match) -> str:
        if not known.has(int(m[3]) if m[3] else None, _MONTH_AT[m[2]], int(m[1]) if m[1] else None):
            out.append(f'"{m.group(0)}" is not the period of any figure you gave for the sentence')
        return blank(m)

    def quarter(m: re.Match) -> str:
        if not known.has_quarter(None, _quarter(m)):
            out.append(f'"{m.group(0)}" is not the period of any figure you gave for the sentence')
        return blank(m)

    def year(m: re.Match) -> str:
        if int(m.group(0)) not in known.years:
            out.append(f'"{m.group(0)}" is not the period of any figure you gave for the sentence')
        return blank(m)

    rest = _YEAR_RE.sub(year, _QUARTER_RE.sub(quarter, _MONTH_RE.sub(month, bare)))
    # Number words are read as digits. The places of the others are kept, for what stands beside them.
    words = [(m.start(), m.end(), _NUMERALS[locale][m[1].lower()]) for m in _NUMERAL_RE[locale].finditer(rest)]
    found = _numbers(rest, locale)
    for start, end, value in words:
        after = _numbers(f"{value}{rest[end:]}", locale)
        if after:
            n, moved = after[0], end - len(str(value))
            found.append(replace(n, start=start, end=n.end + moved, text=rest[start:n.end + moved].strip()))
    found.sort(key=lambda n: n.start)
    for i, n in enumerate(found):
        later = found[i + 1] if i + 1 < len(found) else None
        shared = later.kind if later and n.kind is None and len(rest[n.end:later.start].split()) <= _MAX_BETWEEN else None
        counts = not _GOES_ON_RE.search(rest[n.end:])
        near = [f for f in cited for g in _values(f, locale) if n.is_near(g) and _fits(n, f, shared, counts)]
        if not near:
            if n.kind is None and n.value == len(own):
                continue  # "the two largest", of whom it names two
            other = any(n.is_near(g) for f in cited for g in _values(f, locale))
            out.append(f'"{n.text}" ' + ("is not one of the figures you gave for the sentence" if not other
                                         else "has another unit than the figure it is taken from" if n.kind
                                         else "stands without the unit of the figure it is taken from"))
        else:
            out += _mismatch(n, near, text, bare, locale)
    return list(dict.fromkeys(out))


def _values(f: Figure, locale: str) -> list[_Number]:
    """The numbers a figure lets a text use: its value, and those in the words of what it is."""
    dated = " ".join([f.what, f.value]) if f.kind == "text" else f.what
    loose = [replace(n, kind="text") for n in _numbers(_strip_dates(dated), locale)]
    # What a figure is, is in English: "the three largest together".
    loose += [_Number(Decimal(_NUMERALS[lo][m[1].lower()]), "text", Decimal(1), False, m[1])
              for lo in {locale, "en"} for m in _NUMERAL_RE[lo].finditer(dated)]
    return loose if f.kind == "text" else [*_numbers(f.value, locale)[:1], *loose]


def _strip_dates(text: str) -> str:
    return _YEAR_RE.sub(" ", _QUARTER_RE.sub(" ", _MONTH_RE.sub(" ", _ISO_RE.sub(" ", text))))


def _fits(n: _Number, f: Figure, shared: str | None, counts: bool) -> bool:
    """Whether the unit ``n`` is written with is one ``f`` can have. ``counts``: a word it counts comes after it."""
    kind = n.kind or shared
    if kind == "money" and f.kind in ("money", "amount") or kind == f.kind:
        return True
    if n.kind == "days":
        return f.kind == "text"
    if n.kind is not None:
        return False
    if f.kind == "amount":
        return not counts
    return f.kind in ("count", "text")


def _mismatch(n: _Number, near: list[Figure], text: str, bare: str, locale: str) -> list[str]:
    """Whom, when and which way: what is wrong with ``n`` though the number itself is given."""
    names = {f.about for f in near}
    if None not in names and not any(_spoken_of(str(a), text) for a in names):
        return [f'"{n.text}" is about {" or ".join(sorted(map(str, names)))}, and the sentence does not say so']
    rest = bare[n.end:]
    if at := _NEXT_PERIOD_RE.search(rest):
        rest = rest[at.end():]
        if said := _MONTHS_RE.match(rest) or _YEAR_RE.match(rest):
            first, *more = [_Dates.of(x) for x in re.split(rf" (?:{_AND_TO}) ", said.group(0))]
            for f in near:
                own = _Dates.of(f.period or f.what)
                if f.change or f.kind == "text":
                    break
                if not first.months:  # a year, and all of it unless the figure is named by its months
                    if first.years <= own.years and (len(own.months) != 1 or f.period is None):
                        break
                elif _is_span(f, locale) == bool(more) and all(own.has(y, m) for d in (first, *more) for y, m in d.months):
                    break
            else:
                return [f'"{n.text}" is not the figure for {said.group(0)}, but for {near[0].period or "no single month"}']
    changes = [f for f in near if f.change]
    if n.signed and not changes and all(f.kind != "text" for f in near):
        below = {f.value.startswith("-") for f in near}
        if len(below) == 1 and (n.value < 0) not in below:
            return [f'"{n.text}" has the wrong sign']
    if len(changes) < len(near) or len({f.value[:1] for f in changes}) != 1 or changes[0].value[:1] not in "+-":
        return []
    up = changes[0].value.startswith("+")
    begins = max((m.end() for m in _CLAUSE_RE.finditer(bare[:n.start])), default=0)
    ends = next((n.end + m.start() for m in _CLAUSE_RE.finditer(bare[n.end:])), len(bare))
    says = [bool(re.search(rf"\b(?:{w})\b", text[begins:ends], re.IGNORECASE)) for w in (_UP, _DOWN)]
    if says in ([True, False], [False, True]) and says[0] != up:
        return [f'"{n.text}" is a {"rise" if up else "fall"}, and the sentence says the opposite']
    return []


def _is_span(f: Figure, locale: str) -> bool:
    return f" {_TO[locale]} " in (f.period or "")


_CAUSE = {
    "nb": r"fordi|skyldes|skyldtes|på grunn av|årsaken|årsak|derfor|forårsake\w*|som følge av|takket være",
    "en": r"because|due to|caused?|causes|reason|therefore|thanks to|as a result of|driven by",
}


def names_a_cause(text: str, locale: str) -> str | None:
    """The word with which ``text`` says why something happened, or None."""
    m = re.search(rf"\b(?:{_CAUSE[locale]})\b", text, re.IGNORECASE)
    return m.group(0) if m else None


def keep_together(text: str) -> str:
    """``text`` with its numbers kept from breaking over two lines."""
    text = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "\u00a0", text)
    return re.sub(r"(?<=\d) (?=(?:%|kr\b|mill\b|mrd\b|million|milliard|prosent|tusen))", "\u00a0", text)
