"""Which of an answer's numbers are money, and the word that stands after them.

A metric says what it counts when that is a percentage or days. An amount says
nothing, and a reader has to guess whether 9 294 938 is kroner or pieces. The
name of the column it is added up from tells: an amount, a cost, sales.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.currency import project_currency
from havn.engine.wizard.plans.parts import expression, is_ratio
from havn.engine.wizard.plans.plan import column_labels

_CROWNS = ("NOK", "SEK", "DKK")
CURRENCY_CODES = {"kr", "nok", "sek", "dkk", "eur", "usd", "gbp", "chf"}

#: One of these words in the name of a column makes it an amount of money.
_AMOUNTS = set("""amount amounts sales revenue turnover income cost costs expense expenses profit loss result margin contribution price
    value balance cash debt owed outstanding overdue due unpaid paid salary salaries wage wages pay payroll fee fees discount tax vat
    freight shipping budget ebit ebitda equity receivable receivables payable payables credit debit
    salg omsetning inntekt inntekter kostnad kostnader utgift utgifter fortjeneste resultat dekningsbidrag beløp belop belop pris verdi saldo
    gjeld skyldig utestående utestaende forfalt lønn lonn rabatt avgift mva frakt innkjøp budsjett""".split())
#: Those of them that are only written where money is kroner.
_KRONER = set("""salg omsetning inntekt inntekter kostnad kostnader utgift utgifter fortjeneste dekningsbidrag beløp belop pris gjeld skyldig
    utestående utestaende forfalt lønn lonn rabatt avgift frakt innkjøp mva moms""".split())
_ENDINGS = ("beløp", "belop", "inntekt", "inntekter", "kostnad", "kostnader", "omsetning", "fortjeneste", "salg", "pris", "lønn")
#: And one of these makes it something else, whatever stands beside it. Thousands and other currencies are said by the answer itself.
_OTHER = set("""units unit_count quantity qty count number no antall stk pieces day days dager dag hour hours timer minutes shift shifts vakter
    orders ordre invoices fakturaer customers kunder employees ansatte persons people rows lines pct percent prosent share andel rate ratio
    index rank score tnok mnok thousand thousands tusen million millions kg tonnes liter liters litres km stock leave vacation holiday ferie
    currency valuta""".split())
#: The last word of a name says what it is, and the ones before it of what: "hour_cost" is a cost and "stock_value" a value.
_HEADS = set("cost costs kost kostnad kostnader expense expenses amount amounts beløp belop value verdi revenue".split())
_OF_WHAT = set("""hour hours timer day days dager shift shifts vakter stock orders ordre invoices fakturaer customers kunder
    employees ansatte unit units leave vacation holiday ferie km kg""".split())
#: What comes after one of these is taken off the number, and is not what it counts: "left after hours and materials".
_TAKEN_OFF = re.compile(r"\b(?:etter|after|minus|less|uten|without|before|før|net of|fratrukket|utenom|excluding)\b.*", re.IGNORECASE)
#: What is counted one by one.
_PIECES = {"units", "quantity", "qty", "antall", "stk", "pieces"}
#: What stands beside an amount and is one too.
_BESIDE = set("actual actuals variance difference deviation change diff faktisk virkelig avvik differanse endring forecast target prognose".split())
#: The same amount in another year, by nothing but its time.
_ANOTHER_TIME = re.compile(r"(?:last|previous|prior|this|current|forrige|dette|i)[ _](?:year|month|quarter|period|år|fjor|måned|kvartal|periode)|ifjor|fjoråret", re.IGNORECASE)
#: "Forfalt over 60 dager" is an amount, and the days only say which.
CONDITION = re.compile(r"\d+[ _]?(?:dager|dag|days|day|timer|hours|måneder|maneder|months|minutter|minutes)\b(?:er\b)?", re.IGNORECASE)
_SAID = re.compile(r"\b(?:antall|number of|prosent|percent|dager|days|timer|hours|tusen|thousand|million|andel|share|enheter|units)\b|%", re.IGNORECASE)



def symbol(currency: str | None) -> str | None:
    """What stands after an amount: "kr" for kroner, else the three letters."""
    return "kr" if currency in _CROWNS else currency


def _counted(tree: exp.Expression) -> list[str]:
    """The columns whose values are added up. What a CASE asks about, and what a sum is divided by, are not."""
    out: list[str] = []

    def visit(node: Any) -> None:
        if isinstance(node, exp.Column):
            out.append(node.name.lower())
        elif isinstance(node, exp.Case):
            for branch in [*(i.args.get("true") for i in node.args.get("ifs") or []), node.args.get("default")]:
                visit(branch)
        elif isinstance(node, exp.Filter):
            visit(node.this)
        elif isinstance(node, exp.Div):
            visit(node.this)
        elif isinstance(node, exp.Expression):
            for child in node.iter_expressions():
                visit(child)

    visit(tree)
    return out


def _words(column: str) -> set[str]:
    words = [w for w in re.split(r"[^a-zæøå0-9]+", CONDITION.sub(" ", column.lower())) if w]
    # A second number of the same name ends in _2.
    head = next((w for w in reversed(words) if not w.isdigit()), "")
    return set(words) - _OF_WHAT if head in _HEADS or _is_kost(head) else set(words)


def _is_kost(word: str) -> bool:
    """"Timekost" and "materialkost" are costs, and "frokost" is breakfast."""
    return word.endswith("kost") and word != "frokost"


def says_kroner(measure: Any) -> bool:
    """Whether what a measure adds up has a Scandinavian name for money."""
    tree = expression(str(measure or ""))
    return tree is not None and any(
        not words & (_OTHER | CURRENCY_CODES - {"kr", "nok"}) and (words & _KRONER or any(w.endswith(_ENDINGS) for w in words))
        for words in map(_words, _counted(tree)))


def _is_amount(column: str, own: str | None) -> bool:
    words = _words(column)
    if words & {"note", "notes"}:
        # How many credit notes there are is no amount of credit.
        words = words - {"credit", "debit"}
    if words & _OTHER or (words & CURRENCY_CODES) - {str(own or "").lower(), "kr"}:
        return False
    return bool(words & _AMOUNTS) or any(w.endswith(_ENDINGS) or _is_kost(w) for w in words)


def amount_column(column: str, currency: str | None, among: list[str] = ()) -> bool:
    """Whether a column of somebody's own query holds amounts of the project's money, by its name and by the columns it is ``among``."""
    return _is_amount(column, currency) or (
        bool(_words(column) & _BESIDE or _ANOTHER_TIME.fullmatch(column)) and not no_amount(column) and not _words(column) & CURRENCY_CODES and any(_is_amount(c, currency) for c in among))


def no_amount(column: str) -> bool:
    """Whether a column is surely something else than money, by its name: a count or a share."""
    return bool(_SAID.search(CONDITION.sub(" ", column)) or _words(column) & _OTHER)


def _cost_of(label: str) -> str:
    """``label`` without what the cost is of: "Kostnad timer" and "Hours cost" are amounts, "Kostnad i timer" is not."""
    words = label.split()
    ends = {w.lower() for w in (words[:1] + words[-1:])}
    if not any(w in _HEADS or _is_kost(w) for w in ends) or {w.lower() for w in words} & {"i", "in", "per", "pr"}:
        return label
    return " ".join(w for w in words if w.lower() not in _OF_WHAT)


def is_money(metric: Any, label: str | None, currency: str | None) -> bool:
    """Whether ``metric`` adds up money. False where its names leave a doubt: no unit is better than a wrong one."""
    if _SAID.search(CONDITION.sub(" ", _cost_of(_TAKEN_OFF.sub("", label or "")))):
        return False
    tree = expression(str(getattr(metric, "measure", "") or ""))
    if tree is None or tree.find(exp.Count) and not tree.find(exp.Sum):
        return False
    columns = _counted(tree)
    if not columns or not any(_is_amount(c, currency) for c in columns) or any((_words(c) & CURRENCY_CODES) - {str(currency or "").lower(), "kr"} for c in columns):
        return False
    # Units times a price are money. Units added to an amount are not something havn meets.
    if is_ratio(tree):
        below = [c.name.lower() for d in tree.find_all(exp.Div) for c in d.expression.find_all(exp.Column)]
        return not any(_is_amount(c, currency) for c in below)
    return True


def pieces(metric: Any, label: str | None, locale: str) -> str | None:
    """"stk" for a number that adds up how many were sold, so that 549 does not stand alone."""
    tree = expression(str(getattr(metric, "measure", "") or ""))
    if tree is None or is_ratio(tree) or not tree.find(exp.Sum):
        return None
    counted = _counted(tree)
    return ("stk" if locale == "nb" else "units") if counted and all(_words(c) & _PIECES for c in counted) else None


def units(answer: dict, metrics: dict, locale: str, currency: str | None) -> dict[str, str | None]:
    """What stands after each of the answer's numbers: its own unit, or the currency for an amount.

    Empty for a plain count, which has as many decimals as it needs, and None where nothing says what it is.
    """
    from havn.engine.dashboards.naming import units_of

    given, labels, own = units_of(answer, metrics, locale), column_labels(answer, locale), symbol(currency)
    out = {}
    for name, unit in given.items():
        if unit is None and own and is_money(metrics.get(name), labels.get(name.lower()), currency):
            unit = own
        elif unit is None:
            unit = pieces(metrics.get(name), labels.get(name.lower()), locale)
        out[name] = unit.strip() if unit is not None else None
    return out


def without_currency(answer: dict, metrics: dict, locale: str, project_dir: Path | None) -> bool:
    """Whether the answer has amounts of money and nothing says which currency they are in."""
    if project_dir is None or project_currency(project_dir):
        return False
    from havn.engine.dashboards.naming import units_of

    labels = column_labels(answer, locale)
    return any(unit is None and is_money(metrics.get(name), labels.get(name.lower()), None)
               for name, unit in units_of(answer, metrics, locale).items())


def first(answer: dict, metrics: dict, locale: str, project_dir: Path | None) -> str | None:
    """:func:`units` of the number the answer is about."""
    found = units(answer, metrics, locale, project_currency(project_dir) if project_dir is not None else None)
    return next(iter(found.values()), None)


def columns(answer: dict, metrics: dict, locale: str, project_dir: Path | None) -> dict[str, str]:
    """The currency of each of the answer's columns that holds amounts, by the column's name in small letters."""
    currency = project_currency(project_dir) if project_dir is not None else None
    return {name.lower(): unit for name, unit in units(answer, metrics, locale, currency).items() if unit and unit == symbol(currency)}


def of_rows(columns: list[str], types: list[str], project_dir: Path | None) -> dict[str, str]:
    """The currency of each column of the rows behind a number that holds amounts, by its name in small letters."""
    currency = project_currency(project_dir) if project_dir is not None else None
    if currency is None:
        return {}
    return {c.lower(): str(symbol(currency)) for c, kind in zip(columns, types)
            if str(kind).upper().startswith(("DECIMAL", "DOUBLE", "FLOAT", "BIGINT", "INTEGER", "HUGEINT")) and _is_amount(c, currency) and not no_amount(c)}


def named(label: str, unit: str | None) -> str:
    """"Budget (kr)" beside "10 697 kr" says it twice, and so does "Hours (h)" beside "16 hours"."""
    said = re.search(r"\s*\(([^()]+)\)$", label) if unit else None
    return label[:said.start()].strip() or label if said and str(unit).lower().startswith(said[1].lower()) else label


#: Below zero, one of these is a loss. A cost that has fallen is not, and a margin is of what is sold.
_EARNED = set("""profit loss result margin contribution ebit ebitda earnings cash surplus
    resultat driftsresultat fortjeneste bruttofortjeneste overskudd dekningsbidrag dekningsgrad margin bruttomargin likvider""".split())
_AGAINST = set("deviation difference variance change avvik differanse endring vs mot".split())
_SOLD = set("sales revenue turnover income salg omsetning inntekt inntekter salgsinntekter".split())


def is_earned(metric: Any, label: str | None) -> bool:
    """Whether a number below zero is bad news: a result, a margin, or sales against a budget or an earlier year."""
    tree = expression(str(getattr(metric, "measure", "") or ""))
    said = _words(str(getattr(metric, "name", "") or "")) | _words(label or "")
    counted = set().union(*map(_words, _counted(tree))) if tree is not None else set()
    if said & _EARNED or (counted & _EARNED and not said & {"cost", "costs", "kostnad", "kostnader"}):
        return True
    return bool(((said | counted) & _SOLD) and ((said | counted) & _AGAINST or (tree is not None and tree.find(exp.Sub))))


def look(settings: dict | None, answer: dict, metrics: dict, locale: str) -> dict | None:
    """How a chart of the answer looks, with ``losses`` where those are to be seen at a glance."""
    name = spec_of(answer).metric
    out = {**(settings or {}), **({"losses": True} if is_earned(metrics.get(name), column_labels(answer, locale).get(name.lower())) else {})}
    return out or None
