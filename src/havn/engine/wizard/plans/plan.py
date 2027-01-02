"""Plans: the static checks every plan passes before a change set is made.

A plan is what a playbook holds and what the builder returns.
Each failure is one short sentence that can go
back to the model as it is: it names paths, models and rules, never data.
"""

from __future__ import annotations

import contextlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Callable, Iterable

import sqlglot
import yaml
from sqlglot import exp

from havn.engine import locked_months
from havn.engine.ai.spec import spec_of
from havn.engine.semantic import SemanticError, parse_metric
from havn.engine.sql_analysis import parse_grain, strip_config_comments
from havn.engine.wizard.copy import pick
from havn.engine.wizard.library import same_content
from havn.engine.wizard.warehouse import parser_reads

if TYPE_CHECKING:
    from havn.engine.wizard.plans.parts import SourceMap

MAX_FILES = 8
MAX_CONTROLS = 16
MAX_LINKS = 5
#: And how many it has with those havn adds from the joins it finds.
MOST_LINKS = 8
#: What may be done to a link's keys before they are compared: the text ones, or a period the dates fall in.
LINK_TEXT = ("trim", "lower", "number")
LINK_PERIODS = ("day", "week", "month", "quarter", "year")
MAX_FILE_CHARS = 20_000
MAX_CAVEAT = 240
#: What ``answer`` may hold beyond its query and chart; each is optional, and an answer file has the same keys.
ANSWER_EXTRAS = ("unit", "labels", "caveat", "range", "comparison", "period", "units", "scope", "balance", "numbered", "divided",
                 "window", "opens", "fixed_time", "statement")
#: Those of them that hold words in the session's language.
_ANSWER_TEXTS = ("unit", "labels", "caveat", "scope")
_LINK_TEXTS = ("rows", "finds")
#: What the answer's chart may be. The shared chart engine draws them all; ``table`` is no chart.
CHARTS = ("bar", "line", "grouped", "stacked", "stacked100", "pie", "combo", "table")
#: ``ratio`` is scale * sum(measure_column) / sum(denominator_column) over the drill's rows.
AGGREGATES = ("sum", "avg", "median", "count", "min", "max", "ratio", "none")
PATH_RE = re.compile(r"(transform/(silver|gold)/[a-z0-9_]+\.sql|metrics/[a-z0-9_]+\.yml|tests/unit/[a-z0-9_]+\.yml)")
CONFIG_KEYS = ("materialized", "schema")
DIRECTIVE_RE = re.compile(r"\s*(@\w*)")
#: ``error()`` puts a value into the error text, PIVOT turns values into column
#: names: both carry data past the gate, which only knows about rows.
_CARRIES_VALUES_RE = re.compile(r"\berror\s*\(|\bpivot(_wider)?\b", re.IGNORECASE)
#: What may stand in FROM besides a table. The others read the catalog, settings or files.
TABLE_FUNCTIONS = ("generate_series", "range", "unnest")
#: sqlglot takes ``{# ... #}`` for a comment and DuckDB does not.
TEMPLATE_MARKS = ("{#", "#}", "{%", "%}", "{{")


@dataclass
class PlanContext:
    """What the checks compare a plan with."""

    project_dir: Path
    #: ``schema.table`` (lower case) of every bronze and landing relation in the warehouse.
    source_tables: set[str]
    #: ``schema.name`` of every model the project already has.
    existing_models: set[str]
    #: Names of every metric the project already has.
    existing_metrics: set[str]
    #: ``schema.name`` of every silver and gold relation in the warehouse this session did not build.
    existing_relations: set[str] = field(default_factory=set)
    #: Paths this session created earlier (D11: it may write them again).
    session_files: set[str] = field(default_factory=set)
    #: The plan is a ready question's own, which may use a few things a model's may not.
    playbook: bool = False
    #: Which source each table comes from; None where that is not known, and the rules about it are left out.
    sources: SourceMap | None = None
    #: The table the user has said the number is to be read from.
    must_read: str | None = None


def failure(check: str, summary: str) -> dict:
    return {"check": check, "summary": summary}


def model_name(path: str) -> str | None:
    """``transform/gold/x.sql`` → ``gold.x``; None for other files."""
    p = PurePosixPath(path)
    if len(p.parts) == 3 and p.parts[0] == "transform" and p.suffix == ".sql":
        return f"{p.parts[1]}.{p.stem}"
    return None


def sql_body(content: str) -> str:
    return strip_config_comments(content).strip().rstrip(";").strip()


def table_refs(sql: str) -> tuple[set[str], list[str]]:
    """Schema-qualified relations ``sql`` reads, and the problems found reading them.

    DuckDB's parser says what is read. sqlglot has to agree, because the DAG,
    lineage and the masking that follows it are built from what sqlglot sees.
    """
    reads = parser_reads(sql)
    if reads is None:
        return set(), ["it is not a SELECT that can be checked (UNPIVOT, DESCRIBE and SHOW are not allowed)"]
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return set(), ["the SQL does not parse"]
    refs = {name for name in reads.tables if "." in name}
    problems = [f"{name} is not schema-qualified" for name in sorted(reads.unbound)]
    problems += [f"{name} names a database; use schema.table" for name in sorted(refs) if name.count(".") > 1]
    seen = Counter(".".join(p.name.lower() for p in t.parts) for t in tree.find_all(exp.Table)
                   if isinstance(t.this, exp.Identifier))
    if seen != reads.tables or any(mark in sql for mark in TEMPLATE_MARKS):
        problems.append("the SQL can be read in two ways; write it without template marks and with plain table names")
    if reads.shows:
        problems.append("DESCRIBE, SHOW and SUMMARIZE are not allowed")
    problems += [f"{name}() is not allowed in FROM; only {', '.join(TABLE_FUNCTIONS)} are"
                 for name in sorted(reads.table_functions - set(TABLE_FUNCTIONS))]
    return refs, problems


def is_read_only(sql: str) -> str | None:
    from havn.engine.sql_safety import strip_sql_comments_and_strings, validate_read_only_query

    if not sql.strip():
        return "is empty"
    try:
        validate_read_only_query(sql)
    except Exception as e:  # noqa: BLE001 - the validator's message names the rule, not data
        return f"is not one read-only SELECT ({str(e)[:160]})"
    bare = strip_sql_comments_and_strings(sql)
    if not re.match(r"[\s(]*(SELECT|WITH|FROM)\b", bare, re.IGNORECASE):
        return "is not a SELECT"
    reads = parser_reads(sql)
    if _CARRIES_VALUES_RE.search(bare) or (reads and "error" in reads.functions):
        return "uses error() or PIVOT, which are not allowed"
    return None


def plain_yaml(text: str) -> Any:
    """The one document in ``text``, or None when it is not valid or uses aliases.

    A few hundred characters of nested aliases expand to gigabytes as soon as
    something prints the value.
    """
    try:
        if any(isinstance(e, yaml.AliasEvent) for e in yaml.parse(text, Loader=yaml.SafeLoader)):
            return None
        return yaml.safe_load(text) or {}
    except (yaml.YAMLError, ValueError, RecursionError):
        return None


def selected_names(sql: str) -> list[str]:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return []
    try:
        return [n.lower() for n in tree.named_selects]
    except Exception:  # noqa: BLE001
        return []


_UNIQUE_LINE = re.compile(r"^@assert unique\(\s*(\w+)\s*\)[ \t]*$", re.MULTILINE)


def with_grain(content: str) -> str:
    """The model's text with ``@grain x`` for its first ``@assert unique(x)``, which checks the same and also says what
    one row is. With a grain already, only the check that repeats it goes."""
    grain = parse_grain(content)
    if grain:
        return _UNIQUE_LINE.sub(lambda m: "" if [m[1]] == grain else m[0], content) if len(grain) == 1 else content
    return _UNIQUE_LINE.sub(r"@grain \1", content, count=1)


def tidy(plan: dict, project_dir: Path) -> dict:
    """The plan with its SQL written the way the project's own ``.sqlfluff`` wants it, and the grain of a model said
    as one. A file that is on disk to the letter stays as it is."""
    from havn.lint.linter import tidied

    def one(f: dict) -> dict:
        path, content = str(f.get("path") or ""), f.get("content")
        if not PATH_RE.fullmatch(path) or not path.endswith(".sql") or not isinstance(content, str) or len(content) > MAX_FILE_CHARS:
            return f
        on_disk = project_dir / path
        if on_disk.is_file() and same_content(on_disk.read_text(encoding="utf-8"), content):
            return f
        return {**f, "content": tidied(with_grain(content), project_dir)}

    return {**plan, "files": [one(f) for f in plan["files"]]} if isinstance(plan.get("files"), list) else plan


#: A step that only says that something is read, put in order or shown. One that leaves something out is a real step.
_NO_STEP = re.compile(r"^(leser|viser|sorterer|lister|reads?|shows?|sorts?|lists?)\b(?!.*\b(bare|kun|som|uten|unntatt|only|that|which|where|without|except)\b)", re.IGNORECASE)


def real_steps(steps: Any) -> list[str]:
    """The steps that work something out. All of them where none does."""
    said = [str(s) for s in steps or []]
    return [s for s in said if not _NO_STEP.search(s)] or said


def in_words(value: Any) -> list[Any]:
    """The texts of ``value``: one from a model, one per language in a playbook."""
    return list(value.values()) if isinstance(value, dict) else [value]


def limit_or_none(value: Any) -> Decimal | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if not ok:
        return None
    return Decimal(int(value)) if float(value).is_integer() else Decimal(str(value))


def bad_range(raw: Any) -> bool:
    if raw is None:
        return False
    if not isinstance(raw, dict) or set(raw) - {"min", "max"}:
        return True
    if any(v is not None and limit_or_none(v) is None for v in raw.values()):
        return True
    low, high = bounds({"range": raw})
    return low is not None and high is not None and low >= high


def bounds(answer: dict) -> tuple[Decimal | None, Decimal | None]:
    """What the first metric can never go below and above; None where nothing is stated."""
    raw = answer.get("range")
    raw = raw if isinstance(raw, dict) else {}
    return limit_or_none(raw.get("min")), limit_or_none(raw.get("max"))


def keep_range(plan: dict, earlier: dict) -> dict:
    """``plan`` with bounds at least as narrow as those of ``earlier``.

    A repair must not get a number through by moving the limits it broke.
    """
    before, answer = earlier.get("answer"), plan.get("answer")
    if not isinstance(before, dict) or not isinstance(answer, dict) or bad_range(before.get("range")):
        return plan
    if not before.get("range") or bad_range(answer.get("range")):
        return plan
    kept = {}
    for key, tighter, old, new in zip(("min", "max"), (max, min), bounds(before), bounds(answer)):
        stated = [v for v in (old, new) if v is not None]
        if stated:
            limit = tighter(stated)
            kept[key] = int(limit) if limit == int(limit) else float(limit)
    return {**plan, "answer": {**answer, "range": kept}}


def nothing_strict(plan: dict) -> list[str]:
    """The number of the answer, when none of its controls has to match to the cent."""
    metrics = spec_of(plan.get("answer")).metrics
    controls = [c for c in plan.get("controls") or [] if isinstance(c, dict)]
    if not metrics or not controls or any(c.get("strict") and str(c.get("metric") or metrics[0]) == metrics[0] for c in controls):
        return []
    return [f"no control of {metrics[0]} is strict. Check it part by part: one strict control for each aggregate, with of, over the one table "
            f"that holds its amounts, and a column in the gold model for each part when it lacks one."]


#: A column that holds the code or number of a thing: ``customer_id``, ``org_number``.
CODE_RE = re.compile(r"^(.*?)_?(id|no|nr|num|number|nummer|code|kode|sku)$")
NAME_RE = re.compile(r"^(.+)_(name|navn)$")


def names_left_out(plan: dict, ctx: PlanContext, hidden: Iterable[tuple[str, str]] = ()) -> list[str]:
    """The lists that show the code or number of a thing, and not the name the same source has for it.

    ``hidden`` are the columns nobody who reads the answer may see.
    """
    known = ctx.sources and ctx.sources.with_plan(plan)
    spec = spec_of(plan.get("answer"))
    first = first_metric(plan)
    model = first and str(first.model).lower()
    if not known or not model or not spec.dimensions:
        return []
    from_ = {str(d): found for d in spec.dimensions if (found := known.origins(model, str(d).lower()))}
    out = []
    for dim, origins in from_.items():
        for table, column in sorted(origins):
            code = CODE_RE.match(column)
            if not code or not code[1]:
                continue
            # The name can stand in the register while the code comes from the invoices.
            registers = [t for t, has in sorted(known.columns.items()) if t != table and column in has
                         and known.source_of.get(t) == known.source_of.get(table)]
            at, name = next(((t, c) for t in (table, *registers) for c in sorted(known.columns.get(t, set()))
                             if (m := NAME_RE.match(c)) and m[1] == code[1]), (table, None))
            if name and (at, name) not in hidden and not any(c == name for o in from_.values() for _, c in o):
                out.append(f"the answer lists by {dim} and leaves out {name}, which {at} has: carry it through the models, declare it as a "
                           f"dimension of every metric in the answer and put it first in spec.dimensions, with a label. Its values may be "
                           f"hidden from you; the people who read the answer see them.")
                break
    return out[:1]


def sentences(plan: dict) -> list[str]:
    """What ``plan`` says in words, a sentence at a time."""
    answer = plan.get("answer") or {}
    said: list[str] = []
    for value in (plan.get("summary"), plan.get("caveat"), answer.get("caveat"), plan.get("assumptions"), plan.get("steps")):
        for one in value.values() if isinstance(value, dict) else [value]:
            said += [str(x) for x in (one if isinstance(one, list) else [one]) if x]
    return list(dict.fromkeys(s for text in said for s in re.split(r"(?<=[.!?])\s+", text) if s))


def with_links(plan: dict, ctx: PlanContext, locale: str) -> dict:
    """``plan`` with how rows of two sources find each other, where it does not say so and its SQL does.

    One for each pair of sources, and one for every join that leaves out the rows it finds no match for: what was left
    out is to be said whether or not the one who wrote the plan thought of it.
    """
    from havn.engine.wizard.copy import t

    links = plan.get("links") or []
    if not ctx.sources or ctx.playbook or not all(isinstance(ln, dict) for ln in links):
        return plan
    known = ctx.sources.with_plan(plan)
    said, added = list(links), []
    for model in plan_models(plan):
        for link, loses in known.links_of(model):
            if any(_same_link(link, other, known, only_sources=not loses) for other in said):
                continue
            one, other = (known.name(known.source_of[link[s]], locale) for s in ("left", "right"))
            added.append({**link, "rows": t("links.rows", locale, source=one)[:60],
                          "finds": t("links.finds", locale, source=other)[:60]})
            said.append(link)
    return {**plan, "links": [*links, *added][:MOST_LINKS]} if added and len(links) < MOST_LINKS else plan


def _same_link(link: dict, other: dict, known: SourceMap, only_sources: bool) -> bool:
    """Whether two links pair the same two sources, and on one side by the same column of the same table."""
    def sides(of: dict) -> list[tuple]:
        return [(str(of.get(s) or "").lower(), str(of.get(f"{s}_column") or "").lower()) for s in ("left", "right")]

    mine, theirs = sides(link), sides(other)
    if {known.source_of.get(table) for table, _ in mine} != {known.source_of.get(table) for table, _ in theirs}:
        return False
    return only_sources or bool(set(mine) & set(theirs))


def localise(plan: dict, locale: str) -> dict:
    """A plan from the model has plain strings; store them under the session's language."""
    out = dict(plan)
    for key in ("title", "summary"):
        if isinstance(out.get(key), str):
            out[key] = {locale: out[key]}
    for key in ("steps", "assumptions"):
        if isinstance(out.get(key), list):
            out[key] = {locale: list(out[key])}
    controls = []
    for c in out.get("controls") or []:
        c = dict(c)
        if isinstance(c.get("label"), str):
            c["label"] = {locale: c["label"]}
        controls.append(c)
    out["controls"] = controls
    if isinstance(out.get("links"), list):
        out["links"] = [{k: {locale: v} if k in _LINK_TEXTS and isinstance(v, str) else v for k, v in ln.items()}
                        for ln in out["links"]]
    if isinstance(out.get("answer"), dict):
        answer = dict(out["answer"])
        if isinstance(answer.get("unit"), str):
            answer["unit"] = {locale: answer["unit"].strip()}
        if isinstance(answer.get("caveat"), str):
            answer["caveat"] = {locale: answer["caveat"].strip()}
        if isinstance(answer.get("scope"), str):
            answer["scope"] = {locale: answer["scope"].strip()}
        if isinstance(answer.get("labels"), dict):
            answer["labels"] = {locale: dict(answer["labels"])}
        if isinstance(answer.get("comparison"), dict):
            answer["comparison"] = _comparison_words(answer["comparison"], lambda v: {locale: v} if isinstance(v, str) else v)
        out["answer"] = answer
    return out


def _comparison_words(comparison: dict, change: Callable[[Any], Any]) -> dict:
    """``comparison`` with ``change`` applied to its texts: its name and its parts' labels."""
    return {**comparison, "name": change(comparison.get("name")),
            "parts": [{**p, "label": change(p.get("label"))} for p in comparison.get("parts") or []],
            **({"by": {**by, "label": change(by.get("label"))}} if isinstance(by := comparison.get("by"), dict) else {})}


def plain(plan: dict, locale: str = "en") -> dict:
    """The plan as the model wrote it (for ``previous_plan``): one language, plain strings."""
    out = {k: v for k, v in plan.items() if k != "accepts_zero"}
    for key in ("title", "summary", "steps", "assumptions"):
        if isinstance(out.get(key), dict):
            out[key] = pick(out[key], locale)
    out["controls"] = [{**c, "label": pick(c.get("label"), locale)} for c in out.get("controls") or []]
    if isinstance(out.get("links"), list):
        out["links"] = [{k: pick(v, locale) if k in _LINK_TEXTS else v for k, v in ln.items()} for ln in out["links"]]
    if isinstance(out.get("answer"), dict):
        # What is read from the SQL is not the model's to say.
        out["answer"] = {k: pick(v, locale) if k in _ANSWER_TEXTS else v for k, v in out["answer"].items() if k != "numbered"}
        if isinstance(out["answer"].get("comparison"), dict):
            words = {k: v for k, v in out["answer"]["comparison"].items() if k != "moves"}
            out["answer"]["comparison"] = _comparison_words(words, lambda v: pick(v, locale))
    return out


def column_labels(answer: dict, locale: str) -> dict[str, str]:
    """What the answer calls its columns in words, by lower-cased column name; empty for a ready question."""
    said = {str(k).lower(): str(v).strip() for k, v in (pick(answer.get("labels"), locale) or {}).items() if str(v or "").strip()}
    # The second number of a name ("loss_2") is still a loss in the table it is counted in.
    return {**{re.sub(r"_\d+$", "", k): v for k, v in said.items()}, **said}


#: What a number that is a share of something is called.
PERCENT = re.compile(r"%|\bprosent|\bpercent|\bpct\b|_percent|_pct|_prosent", re.IGNORECASE)


def unit(answer: dict, locale: str) -> str | None:
    """What the answer's figure counts ("%", "days"), or None. A name such as "Margin (%)" is enough to say it."""
    name = spec_of(answer).metric
    each = answer.get("units") if isinstance(answer.get("units"), dict) else {}
    given = str(pick(answer.get("unit"), locale) or pick(each.get(name), locale) or "").strip()
    if given:
        return given
    return "%" if name and PERCENT.search(f"{name} {column_labels(answer, locale).get(name.lower(), '')}") else None


def caveat(answer: dict, locale: str, *, as_planned: bool = False) -> str | None:
    """How the answer differs from what was asked, in one or two sentences, or None.

    The period of the number stands beside it wherever it is shown, so what the caveat says of that is only for the
    one who reads the plan (``as_planned``).
    """
    from havn.engine.wizard.plans.fixed_dates import without_the_period

    said = str(pick(answer.get("caveat"), locale) or "").strip()
    return (said if as_planned else without_the_period(said)) or None


def caveat_now(conn, answer: dict, metrics: dict, user: dict, locale: str, start=None, end=None, figure=None) -> str | None:
    """:func:`caveat`, what was posted in a locked month between ``start`` and ``end`` after it was locked, how a
    payment is counted where the company has said so, the rows left out for having nothing where they are chosen from,
    which date the number goes by where another answer goes by another,
    and the orders with the same line twice between those dates, or in ``figure``, the first day the page's number is of and the day after the last."""
    from havn.engine.wizard.numbers import left_empty, past_balances, repeated_lines
    from havn.engine.wizard.plans import dated_by

    later = locked_months.later_postings(conn, answer, metrics, user, locale, start, end)
    project_dir = past_balances.project_of(conn)
    own = caveat(answer, locale)
    return " ".join(filter(None, [own, left_empty.said(conn, project_dir, answer, user, locale, own), later,
                                  past_balances.rule_said(project_dir, answer, locale),
                                  dated_by.said(conn, project_dir, answer, metrics, user, locale),
                                  repeated_lines.said(conn, project_dir, answer, user, locale, *(figure or (start, end)))])) or None


#: "so they are the same as in other answers": nobody has compared them, and they need not be.
_THE_SAME = re.compile(
    r",?\s*(?:så|slik at|og|so|so that|and)\s+(?:de|tallene|they|the (?:numbers|figures))\s+(?:er|blir|vil være|are|will be)\s+(?:de|det|the)?\s*(?:samme|like|same|equal)"
    r"[^.]*\b(?:andre|other)\s+(?:svar|answers)[^.]*", re.IGNORECASE)


def summary_of(answer: dict, locale: str) -> str | None:
    """What the answer says it shows, without a claim that its numbers are those of other answers."""
    said = pick(answer.get("summary"), locale)
    return _THE_SAME.sub("", said) if isinstance(said, str) else said


def scope(answer: dict, locale: str) -> str | None:
    """The part of the company the number covers, as it reads in a sentence ("i nettbutikken"), or None for all of it."""
    return str(pick(answer.get("scope"), locale) or "").strip() or None


def metrics_in(plan: dict) -> dict[str, Any]:
    """The definitions of the metrics in the plan's own files, by name. What cannot be read is left out."""
    found: dict[str, Any] = {}
    for f in plan.get("files") or []:
        path = str(f.get("path") or "")
        raw = plain_yaml(str(f.get("content") or "")) if path.startswith("metrics/") else None
        for entry in (raw.get("metrics") if isinstance(raw, dict) else None) or []:
            with contextlib.suppress(SemanticError, ValueError):
                m = parse_metric(entry, path)
                found.setdefault(m.name, m)
    return found


def first_metric(plan: dict) -> Any | None:
    """The definition of the metric the answer's figure shows, from the plan's own files."""
    return metrics_in(plan).get(spec_of(plan.get("answer")).metric)


def gold_models(plan: dict) -> list[str]:
    return [n for n in (model_name(str(f.get("path") or "")) for f in plan.get("files") or []) if n and n.startswith("gold.")]


def plan_models(plan: dict) -> list[str]:
    return [n for n in (model_name(str(f.get("path") or "")) for f in plan.get("files") or []) if n]


def source_tables_read(plan: dict) -> list[str]:
    """The tables the plan's models read that are not its own (for the review screen)."""
    out: set[str] = set()
    for f in plan.get("files") or []:
        if str(f.get("path") or "").endswith(".sql"):
            refs, _ = table_refs(sql_body(str(f.get("content") or "")))
            out |= refs
    return sorted(out - set(plan_models(plan)))
