"""One word, several numbers: what is called sales in one place and sales in another, and what keeps them apart.

An answer has SQL of its own, so a shop's sales and the books' are both called
"Salg", and a cost of goods with freight in it stands beside one without. That
is not wrong, but nobody could see it. Here the words are matched, the source
and the accounts of each number are read from its SQL, and the numbers are read
for the same dates, so that the page can say what the difference is and how
large. No language model has a say in any of it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from havn.engine.rounding import rounded

logger = logging.getLogger("havn.wizard.definitions")

#: What means the same in two languages and in the words of a bookkeeper and a shopkeeper.
_WORDS: dict[str, tuple[str, str, str]] = {
    "sales": ("Salg", "Sales", "omsetning|salg|salgsinntekt|salgsinntekter|driftsinntekter|revenue|sales|turnover|sales revenue|sales income"),
    "gross_margin": ("Bruttomargin", "Gross margin", "bruttomargin|dekningsgrad|gross margin|gross margin percent"),
    "cost_of_goods": ("Varekostnad", "Cost of goods", "varekostnad|varekostnader|varekost|varekjøp|cost of goods|cost of goods sold|cost of sales|cogs"),
    "gross_profit": ("Bruttofortjeneste", "Gross profit", "bruttofortjeneste|dekningsbidrag|bruttoresultat|gross profit|contribution|contribution margin"),
    "wages": ("Lønn", "Wages", "lønn|lønnskostnad|lønnskostnader|personalkostnad|personalkostnader|personal|wages|salaries|payroll|personnel|wage costs|payroll costs"),
    "result": ("Resultat", "Result", "resultat|driftsresultat|result|operating result|operating profit|profit"),
    "owed": ("Utestående", "Outstanding", "utestående|kundefordringer|skyldig|skyldig totalt|outstanding|receivables|total owed"),
    "overdue": ("Forfalt", "Overdue", "forfalt|forfalt beløp|overdue|overdue amount|past due"),
    "costs": ("Kostnader", "Costs", "kostnad|kostnader|sum kostnader|totale kostnader|costs|total costs|expenses"),
    "customers": ("Kunder", "Customers", "kunder|antall kunder|customers|number of customers"),
}
_CONCEPT = {word: key for key, (_, _, words) in _WORDS.items() for word in words.split("|")}
#: Said beside the name without making it another number.
_ASIDE = re.compile(
    r"\([^)]*\)|\b(faktisk|faktiske|fakturert|netto|ekskl?|eks|uten|inkl|mva|moms|excl|ex|excluding|vat|net|actual|invoiced|kr|nok|"
    r"thousand|tusen|this year|i år|hittil|so far|in the web ?shop|i nettbutikken|in the books|i regnskapet|percent|prosent)\b|[%.,]", re.IGNORECASE)
_THOUSANDS = re.compile(r"\b(thousand|tusen|tnok|tkr)\b", re.IGNORECASE)
#: A table's own word, where two tables of one source give two numbers.
_KINDS = (("invoice", re.compile("invoice|faktura")), ("ledger", re.compile("ledger|posting|voucher|hovedbok|bilag")),
          ("order", re.compile("order|ordre")))
_ACCOUNT = re.compile(r"account|konto", re.IGNORECASE)

#: How many other answers with the same word one page names.
MOST_SHOWN = 4

Ranges = frozenset[tuple[int, int]]


def concept(label: str | None) -> str | None:
    """What ``label`` is a word for, None where it says something of its own: last year's, a budget, a share."""
    text = " ".join(_ASIDE.sub(" ", str(label or "").lower()).split())
    return _CONCEPT.get(text)


def named(key: str, locale: str) -> str:
    return _WORDS[key][0 if locale == "nb" else 1]


@dataclass
class Meaning:
    """One number an answer has, and what it is made of."""

    slug: str
    title: str
    metric: str | None
    label: str
    concept: str
    #: The loaded tables its amounts are in.
    tables: list[str] = field(default_factory=list)
    accounts: Ranges = frozenset()
    #: What the answer writes its amounts in: 1000 when it is thousands.
    scale: int = 1
    answer: dict = field(default_factory=dict, repr=False)


# ---------------------------------------------------------------------------
# Read from the SQL
# ---------------------------------------------------------------------------


def _int(node: Any) -> int | None:
    from sqlglot import exp

    if isinstance(node, exp.Literal) and str(node.name).isdigit():
        return int(node.name)
    return None


def _of(node: Any) -> Ranges:
    """The accounts a condition lets through, as far as it names them in numbers."""
    from sqlglot import exp

    def account(x: Any) -> bool:
        while isinstance(x, (exp.Cast, exp.TryCast, exp.Paren)):
            x = x.this
        return isinstance(x, exp.Column) and bool(_ACCOUNT.search(x.name)) and "name" not in x.name.lower()

    out: set[tuple[int, int]] = set()
    ends: dict[str, int] = {}
    for x in node.walk():
        if isinstance(x.find_ancestor(exp.Not), exp.Not):
            continue
        if isinstance(x, exp.Between) and account(x.this):
            low, high = _int(x.args["low"]), _int(x.args["high"])
            if low is not None and high is not None:
                out.add((low, high))
        elif isinstance(x, exp.In) and account(x.this):
            out |= {(n, n) for e in x.expressions if (n := _int(e)) is not None}
        elif isinstance(x, exp.EQ) and account(x.this) and (n := _int(x.expression)) is not None:
            out.add((n, n))
        elif isinstance(x, (exp.GTE, exp.GT, exp.LTE, exp.LT)) and account(x.this) and (n := _int(x.expression)) is not None:
            ends["low" if isinstance(x, (exp.GTE, exp.GT)) else "high"] = n + isinstance(x, exp.GT) - isinstance(x, exp.LT)
    if len(ends) == 2:
        out.add((ends["low"], ends["high"]))
    return frozenset(out)


class Sql:
    """The project's models, for what one column of them is made of."""

    def __init__(self, queries: dict[str, str], columns: dict[str, set[str]]):
        self.queries = {k.lower(): v for k, v in queries.items()}
        #: Columns of the tables that are loaded, by ``schema.table``.
        self.columns = columns
        self._trees: dict[str, Any] = {}

    def tree(self, name: str) -> Any:
        import sqlglot

        if name not in self._trees:
            try:
                self._trees[name] = sqlglot.parse_one(self.queries[name], read="duckdb")
            except sqlglot.errors.SqlglotError:
                self._trees[name] = None
        return self._trees[name]

    def behind(self, model: str, names: set[str], seen: frozenset[str] = frozenset()) -> tuple[set[str], Ranges]:
        """``(loaded tables, accounts)`` that the columns ``names`` of ``model`` rest on."""
        from sqlglot import exp

        model = model.lower()
        if model in self.columns and model not in self.queries:
            return ({model} if names & self.columns[model] else set()), frozenset()
        if model in seen or model not in self.queries or (tree := self.tree(model)) is None:
            return set(), frozenset()
        made: dict[str, list] = {}
        for alias in tree.find_all(exp.Alias):
            made.setdefault(alias.alias.lower(), []).append(alias.this)
        todo, all_names, own = list(names), set(), set()
        while todo:
            name = todo.pop()
            if name in all_names:
                continue
            all_names.add(name)
            for part in made.get(name, []):
                own |= _of(part)
                if not isinstance(part, (exp.Subquery, exp.Select)):
                    # What picks the rows of a CASE is no part of the amount.
                    picks = {id(c) for i in part.find_all(exp.If) for c in i.this.find_all(exp.Column)}
                    todo += [c.name.lower() for c in part.find_all(exp.Column) if id(c) not in picks]
        where = frozenset().union(*(_of(w) for w in tree.find_all(exp.Where)), frozenset())
        ctes = {c.alias.lower() for c in tree.find_all(exp.CTE)}
        tables, below = set(), frozenset()
        for table in {f"{t.db}.{t.name}".lower() for t in tree.find_all(exp.Table) if t.db or t.name.lower() not in ctes}:
            read, accounts = self.behind(table, all_names, seen | {model})
            tables |= read
            below |= accounts
        return tables, frozenset(own) or where or below

    def groups(self, models: Iterable[str]) -> dict[str, Ranges]:
        """The accounts put under a word by a CASE: ``WHEN account IN (4300, 6100) THEN 'Varekostnad'``."""
        from sqlglot import exp

        out: dict[str, Ranges] = {}
        for model in models:
            if model.lower() in self.queries and (tree := self.tree(model.lower())) is not None:
                for branch in tree.find_all(exp.If):
                    word = branch.args.get("true")
                    if isinstance(word, exp.Literal) and word.is_string and (accounts := _of(branch.this)):
                        out[word.name] = out.get(word.name, frozenset()) | accounts
        return out


class Reader:
    """What the numbers of saved answers mean, for one reading of a page."""

    def __init__(self, conn, project_dir: Path, metrics: dict, locale: str, extra: dict[str, str] | None = None, sources: Any = None):
        from havn.engine.wizard import warehouse
        from havn.engine.wizard.parts import sources_now

        self.conn, self.project_dir, self.metrics, self.locale = conn, Path(project_dir), metrics, locale
        self.found = found = sources or sources_now(conn, self.project_dir)
        self.sql = Sql({**found.queries, **(extra or {})}, warehouse.source_columns(conn))
        self._accounts: dict[int, str] | None = None

    def of(self, answer: dict) -> list[Meaning]:
        """The numbers of ``answer`` that have a name others use too."""
        from havn.engine.dashboards.pictures import metric_label
        from havn.engine.wizard.copy import pick
        from havn.engine.wizard.plan import column_labels

        given = column_labels(answer, self.locale)
        title, out = pick(answer.get("title"), self.locale) or "", []
        names = [str(m) for m in (answer.get("spec") or {}).get("metrics") or []]
        for i, name in enumerate(names):
            metric = self.metrics.get(name)
            if metric is None:
                continue
            label = given.get(name.lower()) or metric_label(name, answer, self.locale)
            # A ready question has no name for its number but its own: "Omsetning per måned".
            kind = concept(label) or (concept(re.split(r"\s(?:per|by)\s", title)[0]) if i == 0 and len(names) == 1 else None)
            if kind is None:
                continue
            tables, accounts = self.sql.behind(str(metric.model), _names(str(metric.measure)))
            label = label if name.lower() in given else named(kind, self.locale)
            out.append(Meaning(str(answer["slug"]), title, name, label, kind, sorted(tables), accounts,
                               1000 if _THOUSANDS.search(f"{label} {_unit(answer, name)}") else 1, answer))
        for word, accounts in self.sql.groups(answer.get("models") or []).items():
            if (kind := concept(word)) in ("cost_of_goods", "wages") and not any(m.concept == kind for m in out):
                out.append(Meaning(str(answer["slug"]), title, None, word, kind, [], accounts, 1, answer))
        return out

    def basis(self, m: Meaning) -> str:
        """Where the number comes from: "Tripletex (fakturaene)"."""
        from havn.engine.wizard.copy import pick, t

        out: dict[str, None] = {}
        for table in m.tables:
            label = pick(self.found.names.get(self.found.source_of.get(table, "")) or {}, self.locale) or table
            kind = next((k for k, word in _KINDS if word.search(table.split(".")[-1])), None)
            out[f"{label} ({t(f'names.kind.{kind}', self.locale)})" if kind else label] = None
        return f" {t('names.and', self.locale)} ".join(out)

    def accounts_in_use(self) -> dict[int, str]:
        """The accounts with postings on them. A span of accounts is mostly numbers nobody uses."""
        from havn.engine.wizard.reconcile import values

        if self._accounts is None:
            self._accounts = {}
            for relation, columns in self.sql.columns.items():
                number = next((c for c in columns if c == "account_number"), None)
                if number and re.search("posting", relation):
                    try:
                        rows = values(self.conn, f'SELECT DISTINCT TRY_CAST("{number}" AS BIGINT) FROM {relation}')
                    except Exception:  # noqa: BLE001 - only the wording rests on it
                        logger.info("Accounts not read from %s", relation, exc_info=True)
                        continue
                    self._accounts.update({int(r[0]): "" for r in rows if r[0] is not None})
        return self._accounts

    def only_in(self, a: Meaning, b: Meaning) -> list[int]:
        """The accounts in use that ``a`` counts and ``b`` does not."""
        def held(ranges: Ranges) -> set[int]:
            return {n for n in self.accounts_in_use() if any(low <= n <= high for low, high in ranges)}

        return sorted(held(a.accounts) - held(b.accounts)) if a.accounts and b.accounts else []

    def says(self, m: Meaning) -> str:
        from havn.engine.wizard.copy import t

        label = _bare(m.label)
        return t("names.is" if label.lower() not in m.title.lower() else "names.quoted", self.locale, title=m.title, label=label)

    def accounts_apart(self, a: Meaning, b: Meaning) -> list[str]:
        """The accounts in use that only one of the two counts, a sentence for each of them."""
        from havn.engine.wizard.copy import t

        out = []
        for x, y in ((a, b), (b, a)):
            if more := self.only_in(x, y):
                shown = ", ".join(str(n) for n in more[:6]) + (" ..." if len(more) > 6 else "")
                out.append(t("names.accounts" if len(more) > 1 else "names.account", self.locale, accounts=shown, a=self.says(x)))
        return out

    def why(self, found: list[Meaning], everything: bool = False) -> list[str]:
        """What keeps numbers with one name apart: their time, their sources, their accounts, or the rows they take.

        ``everything``: they are not read for the same dates, but each for all it has.
        """
        from datetime import date

        from havn.engine.wizard.copy import t
        from havn.engine.wizard.fixed_dates import window_of

        by_basis: dict[str, list[Meaning]] = {}
        for m in found:
            by_basis.setdefault(self.basis(m) if m.tables else "", []).append(m)
        today = date.today()
        timed = [m for m in found if everything and window_of(m.title, today, today)]
        out = [t("names.time", self.locale, a=self.says(m)) for m in timed] if len(timed) < len(found) else []
        if not out and len(by_basis) > 1 and "" not in by_basis:
            out = [t("names.sources", self.locale)]
        for same in by_basis.values():
            for a, b in zip(same, same[1:]):
                out += self.accounts_apart(a, b) or [t("names.other_rows", self.locale, a=self.says(a), b=self.says(b))]
        return list(dict.fromkeys(out))


def _bare(label: str) -> str:
    """"Omsetning (kr)" is said as "Omsetning"."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", label) or label


def _names(measure: str) -> set[str]:
    import sqlglot
    from sqlglot import exp

    try:
        return {c.name.lower() for c in sqlglot.parse_one(f"SELECT {measure}", read="duckdb").find_all(exp.Column)}
    except sqlglot.errors.SqlglotError:
        return set()


def _unit(answer: dict, metric: str) -> str:
    from havn.engine.wizard.copy import pick

    each = answer.get("units") if isinstance(answer.get("units"), dict) else {}
    return str(pick(each.get(metric), "en") or pick(answer.get("unit"), "en") or "")


# ---------------------------------------------------------------------------
# For the pages
# ---------------------------------------------------------------------------


def _same(a: Any, b: Any) -> bool:
    """Whether two numbers are the one: an amount to the krone or half a thousandth, a percentage to its decimals."""
    a, b = float(a), float(b)
    large = max(abs(a), abs(b))
    return abs(a - b) <= (max(0.5, large * 0.0005) if large > 100 else 0.005)


def told_apart(reader: Reader, found: list[Meaning], value: Any, *, everything: bool = False) -> list[dict]:
    """For each word that stands for more than one number among ``found``: the numbers, and what keeps them apart.

    ``value(meaning)`` is its number for the dates they are compared over, or None.
    """
    out = []
    for key in dict.fromkeys(m.concept for m in found):
        kinds: list[tuple[Meaning, Any]] = []
        for m in (m for m in found if m.concept == key and m.metric):
            got = value(m)
            got = None if got is None else float(got) * m.scale
            if got is not None and not any(_same(got, v) for _, v in kinds):
                kinds.append((m, got))
        if len(kinds) < 2:
            continue
        (a, first), *rest = sorted(kinds, key=lambda k: -abs(k[1]))
        items = [{"slug": m.slug, "title": m.title, "label": m.label, "value": v, "from": reader.basis(m)} for m, v in [(a, first), *rest]]
        whole = key != "gross_margin"
        out.append({"name": named(key, reader.locale), "count": len(kinds), "items": items, "why": reader.why([m for m, _ in kinds], everything),
                    "difference": float(rounded(first - rest[0][1], 2)) if len(rest) == 1 else None, "unit": None if whole else "%"})
    return out


def _period(window: Any, locale: str) -> str:
    """The dates of a comparison in words, or that they are all there are."""
    from datetime import timedelta

    from havn.engine.wizard.copy import t
    from havn.engine.wizard.coverage import named as said
    from havn.engine.wizard.periods import add_months

    start, end = window.start, window.end
    if start is None or end is None:
        return t("names.all", locale)
    if (end - start).days <= 1:
        return said(start, "day", locale)
    first = said(start, "month", locale)
    if add_months(start, 1) == end:
        return first
    if start.day == end.day == 1:
        return t("covers.span", locale, first=first, last=said(end - timedelta(days=1), "month", locale))
    return t("covers.span", locale, first=said(start, "day", locale), last=said(end - timedelta(days=1), "day", locale))


def on_dashboard(run: Any) -> list[dict]:
    """The words that stand for more than one number on a dashboard, with the numbers for the same dates.

    A tile that is of a time of its own ("Resultat oktober 2026") decides which dates: that is the number a reader
    holds the others against.
    """
    from havn.engine.dashboards import store
    from havn.engine.dashboards.windows import Range
    from havn.engine.governed_query import GovernedQueryError
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard.fixed_dates import window_of

    reader = Reader(run.conn, run.project_dir, run.metrics, run.locale)
    found, fixed, shown = {}, {}, {}
    for widget in store.in_reading_order(run.dashboard):
        answer = run.source(widget) if store.source_of(widget) == "answer" else None
        if not answer or answer["slug"] in found:
            continue
        title = widget.get("title") or None
        found[answer["slug"]], shown[answer["slug"]] = [m for m in reader.of(answer)], widget
        for m in found[answer["slug"]]:
            m.title = title or m.title
        if own := window_of(title or reader_title(answer, run.locale), run.today, run.today):
            fixed[answer["slug"]] = run._window(own).range
    out = []
    for key in dict.fromkeys(m.concept for each in found.values() for m in each):
        about = [m for each in found.values() for m in each if m.concept == key]
        if len({m.slug for m in about}) < 2:
            continue
        readers = {m.slug: run._reader(m.answer, shown[m.slug]) for m in about}
        dated = all(m.metric and run.metrics[m.metric].time_dimension and not m.answer.get("balance") for m in about)
        window = next((fixed[m.slug] for m in about if m.slug in fixed), run.period.range) if dated else Range()

        def value(m: Meaning) -> Any:
            try:
                return readers[m.slug].total(window, m.metric)
            except (GovernedQueryError, MaskedColumnAccessError, ValueError, LookupError):
                return None
            except Exception:  # noqa: BLE001 - a number that cannot be read is not compared, and the page stands
                logger.info("Not compared: %s", m.slug, exc_info=True)
                return None

        out += [{**got, "span": _period(window, run.locale)} for got in told_apart(reader, about, value, everything=window.start is None and window.end is None)]
    return out


def elsewhere(conn, project_dir: Path, answer: dict, metrics: dict, user: dict, locale: str, window: Any,
              extra: dict[str, str] | None = None) -> list[dict]:
    """The saved answers that have a number with the name of ``answer``'s own and another meaning.

    ``extra`` is the SQL of its models when they are not saved yet. The numbers are for ``window`` where all of them
    have dates.
    """
    from havn.engine.dashboards.tiles import Reader as Numbers
    from havn.engine.dashboards.windows import Range
    from havn.engine.governed_query import GovernedQueryError
    from havn.engine.masking_rewriter import MaskedColumnAccessError
    from havn.engine.wizard import answers

    reader = Reader(conn, project_dir, metrics, locale, extra)
    own = reader.of(answer)
    saved = [a for a in answers.list_answers(project_dir) if a["slug"] != answer["slug"]]
    goods = goods_apart(reader, own, [reader.of(a) for a in saved])
    first = (answer.get("spec") or {}).get("metrics") or [None]
    mine = [m for m in own if m.metric == first[0]] or own[:1]
    out = [goods] if goods else []
    if not mine:
        return out
    others = [m for a in saved
              for m in reader.of(a) if m.concept == mine[0].concept and m.metric]
    # One line for each definition, from the answer that was made first.
    known = [mine[0]]
    for m in others:
        if any(reader.basis(m) == reader.basis(k) and not reader.accounts_apart(m, k) and _measured(reader, m) == _measured(reader, k) for k in known):
            continue
        known.append(m)
    about = known[:MOST_SHOWN + 1]
    if len(about) < 2:
        return out
    if not all(metrics[m.metric].time_dimension and not m.answer.get("balance") for m in about):
        window = Range()

    def value(m: Meaning) -> Any:
        try:
            return Numbers(conn, m.answer, metrics, user, [], locale).total(window, m.metric)
        except (GovernedQueryError, MaskedColumnAccessError, ValueError, LookupError):
            return None

    return [*out, *({**got, "span": _period(window, locale)} for got in told_apart(reader, about, value, everything=window.start is None and window.end is None))]


def _goods(reader: Reader, meanings: list[Meaning]) -> tuple[Meaning, set[int]] | None:
    """The accounts an answer counts as cost of goods: those it calls so, or those a gross margin takes off the sales."""
    for kinds in (("cost_of_goods",), ("gross_margin", "gross_profit")):
        for m in meanings:
            if m.concept in kinds and m.accounts:
                held = {n for n in reader.accounts_in_use() if any(low <= n <= high for low, high in m.accounts) and not 3000 <= n <= 3999}
                if held:
                    return m, held
    return None


def goods_apart(reader: Reader, first: list[Meaning], others: Iterable[list[Meaning]]) -> dict | None:
    """Where the cost of goods in ``first`` and in another answer is not of the same accounts.

    A gross margin says nothing of which accounts it takes off, so freight put under the cost of goods in one
    section went unnoticed in the margin beside it.
    """
    from havn.engine.wizard.copy import t

    mine = _goods(reader, first)
    if mine is None:
        return None
    why, slugs, also = [], {mine[0].slug}, []
    for each in others:
        other = _goods(reader, each)
        if other is None or other[1] == mine[1]:
            continue
        slugs.add(other[0].slug)
        also.append({"slug": other[0].slug, "title": other[0].title})
        for (a, has), (b, lacks) in ((mine, other), (other, mine)):
            if more := sorted(has - lacks):
                why.append(t("names.goods", reader.locale, accounts=", ".join(map(str, more[:6])) + (" ..." if len(more) > 6 else ""),
                             a=f"«{a.title}»", b=f"«{b.title}»"))
    return {"name": named("cost_of_goods", reader.locale), "count": len(slugs), "items": [], "also": also, "why": why, "difference": None,
            "unit": None, "span": None} if why else None


def in_report(conn, project_dir: Path, shown: list[dict], metrics: dict, user: dict, locale: str) -> dict[str, str]:
    """What to say in a section of a report about a number that has the name of one further up and is not the same.

    ``shown`` is ``{"answer", "start", "end"}`` for each section. The amounts stand in the report already.
    """
    from havn.engine.dashboards.tiles import Reader as Numbers
    from havn.engine.dashboards.windows import Range
    from havn.engine.wizard.copy import t

    reader = Reader(conn, project_dir, metrics, locale)
    read = [(s, reader.of(s["answer"])) for s in shown]
    out: dict[str, list[str]] = {}
    for i, (s, mine) in enumerate(read):
        if apart := next(filter(None, (goods_apart(reader, mine, [other]) for _, other in read[:i])), None):
            out.setdefault(s["answer"]["slug"], []).extend(apart["why"])
        window = Range(s["start"], s["end"])
        for m in (m for m in mine if m.metric and m.concept != "gross_margin"):
            before = [x for _, other in read[:i] for x in other if x.metric and x.concept == m.concept]
            dated = all(metrics[x.metric].time_dimension and not x.answer.get("balance") for x in [m, *before])

            def value(x: Meaning) -> Any:
                return Numbers(conn, x.answer, metrics, user, [], locale).total(window if dated else Range(), x.metric)

            for got in told_apart(reader, [before[0], m], value, everything=not dated) if before else []:
                other = next(x for x in got["items"] if x["slug"] == before[0].slug)
                out.setdefault(m.slug, []).append(
                    t("names.report", locale, name=_bare(m.label), a=f"«{before[0].title}»", one=reader.basis(m), two=other["from"])
                    if reader.basis(m) != other["from"] else " ".join(got["why"]))
    return {slug: " ".join(dict.fromkeys(said)) for slug, said in out.items()}


def _measured(reader: Reader, m: Meaning) -> tuple:
    metric = reader.metrics[m.metric]
    return str(metric.model).lower(), str(metric.measure)


def reader_title(answer: dict, locale: str) -> str:
    from havn.engine.wizard.copy import pick

    return pick(answer.get("title"), locale) or ""


def counted(conn, project_dir: Path, answer: dict, metrics: dict, locale: str) -> str | None:
    """Which accounts the answer's number counts, read from its models as they are now."""
    from havn.engine.wizard.copy import t

    reader = Reader(conn, project_dir, metrics, locale)
    metric = metrics.get(str(((answer.get("spec") or {}).get("metrics") or [""])[0]))
    if metric is None:
        return None
    tables, accounts = reader.sql.behind(str(metric.model), _names(str(metric.measure)))
    held = sorted(n for n in reader.accounts_in_use() if any(low <= n <= high for low, high in accounts))
    if not held:
        return None
    basis = reader.basis(Meaning(str(answer["slug"]), "", None, "", "", sorted(tables), accounts))
    return t("changed.counts", locale, accounts=_and([str(n) for n in held], locale), source=basis)


def _and(items: list[str], locale: str) -> str:
    from havn.engine.wizard.copy import t

    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {t('names.and', locale)} {items[-1]}"


def period_of(head: dict | None) -> Any:
    """The dates of the figure on an answer's page: its month, or all there is."""
    from datetime import date

    from havn.engine.dashboards.windows import Range
    from havn.engine.wizard.periods import MONTHS_IN, add_months

    if not head or not head.get("period") or head.get("grain") not in MONTHS_IN or head["grain"] == "week":
        return Range()
    start = date.fromisoformat(str(head["period"])[:10])
    return Range(start, add_months(start, MONTHS_IN[head["grain"]]))
