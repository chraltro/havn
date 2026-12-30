"""Plans: the static checks every plan passes before a change set is made.

A plan is what a playbook holds and what the builder returns.
Each failure is one short sentence that can go
back to the model as it is: it names paths, models and rules, never data.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Callable, Iterable

import yaml

if TYPE_CHECKING:
    from havn.engine.wizard.parts import SourceMap

MAX_FILES = 8
MAX_CONTROLS = 16
MAX_LINKS = 3
#: What may be done to a link's keys before they are compared: the text ones, or a period the dates fall in.
LINK_TEXT = ("trim", "lower")
LINK_PERIODS = ("day", "week", "month", "quarter", "year")
_LINK_KEYS = {"left", "left_column", "left_amount", "right", "right_column", "right_amount", "normalise", "rows", "finds"}
MAX_FILE_CHARS = 20_000
MAX_CAVEAT = 240
#: What ``answer`` may hold beyond its query and chart; each is optional, and an answer file has the same keys.
ANSWER_EXTRAS = ("unit", "labels", "caveat", "range", "comparison", "period", "units", "scope", "balance", "numbered", "divided",
                 "window", "opens", "fixed_time")
#: Those of them that hold words in the session's language.
_ANSWER_TEXTS = ("unit", "labels", "caveat", "scope")
_LINK_TEXTS = ("rows", "finds")
#: What the answer's chart may be. The shared chart engine draws them all; ``table`` is no chart.
CHARTS = ("bar", "line", "grouped", "stacked", "stacked100", "pie", "combo", "table")
#: ``ratio`` is scale * sum(measure_column) / sum(denominator_column) over the drill's rows.
AGGREGATES = ("sum", "avg", "median", "count", "min", "max", "ratio", "none")
_PATH_RE = re.compile(r"(transform/(silver|gold)/[a-z0-9_]+\.sql|metrics/[a-z0-9_]+\.yml|tests/unit/[a-z0-9_]+\.yml)")
_PARAM_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_COUNT_DISTINCT_RE = re.compile(r"count\s*\(\s*distinct", re.IGNORECASE)
#: ``"amount >= 0"``: the engine reads the quoted text as the name of a column.
_QUOTED_ASSERT_RE = re.compile(r'"[^"]*[^"\w][^"]*"')
#: The directives a plan may use. ``@declassify`` would switch off masking and
#: row policies for the model's columns, and the others are an engineer's choices.
DIRECTIVES = ("@config", "@description", "@col", "@assert", "@grain")
CONFIG_KEYS = ("materialized", "schema")
_DIRECTIVE_RE = re.compile(r"\s*(@\w*)")
_LEGACY_DIRECTIVE_RE = re.compile(r"\s*--\s*(config|depends_on|description|col|assert)\s*:")
#: The assertions the engine evaluates itself; any other is SQL (``quality._evaluate_assertion``).
_BUILTIN_ASSERT_RE = re.compile(
    r"row_count\s*(>=|<=|==|!=|>|<|=)\s*\d+|(no_nulls|unique)\(\s*\w+\s*\)"
    r"|accepted_values\(\w+,\s*\[[^\[\]()]*\]\)")
_WARN_RE = re.compile(r"severity\s*=\s*warn", re.IGNORECASE)
_SEVERITY_RE = re.compile(r",?\s*severity\s*=\s*\w+\s*$")
#: ``error()`` puts a value into the error text, PIVOT turns values into column
#: names: both carry data past the gate, which only knows about rows.
_CARRIES_VALUES_RE = re.compile(r"\berror\s*\(|\bpivot(_wider)?\b", re.IGNORECASE)
#: What may stand in FROM besides a table. The others read the catalog, settings or files.
TABLE_FUNCTIONS = ("generate_series", "range", "unnest")
#: sqlglot takes ``{# ... #}`` for a comment and DuckDB does not.
_TEMPLATE_MARKS = ("{#", "#}", "{%", "%}", "{{")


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
    from havn.engine.sql_analysis import strip_config_comments

    return strip_config_comments(content).strip().rstrip(";").strip()


def _universal(text: str) -> str:
    """``text`` with the line endings it gets when the project is read back."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def table_refs(sql: str) -> tuple[set[str], list[str]]:
    """Schema-qualified relations ``sql`` reads, and the problems found reading them.

    DuckDB's parser says what is read. sqlglot has to agree, because the DAG,
    lineage and the masking that follows it are built from what sqlglot sees.
    """
    import sqlglot
    from sqlglot import exp

    from havn.engine.wizard.warehouse import parser_reads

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
    if seen != reads.tables or any(mark in sql for mark in _TEMPLATE_MARKS):
        problems.append("the SQL can be read in two ways; write it without template marks and with plain table names")
    if reads.shows:
        problems.append("DESCRIBE, SHOW and SUMMARIZE are not allowed")
    problems += [f"{name}() is not allowed in FROM; only {', '.join(TABLE_FUNCTIONS)} are"
                 for name in sorted(reads.table_functions - set(TABLE_FUNCTIONS))]
    return refs, problems


def _is_read_only(sql: str) -> str | None:
    from havn.engine.sql_safety import (
        strip_sql_comments_and_strings,
        validate_read_only_query,
    )
    from havn.engine.wizard.warehouse import parser_reads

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


def _expression_problem(expr: str) -> str | None:
    """Why ``expr`` may not be a metric's measure or filter, or an assertion.

    These run as the system inside a query the engine writes, so they may use
    the columns of their own model and nothing else: no subquery, no other
    table and no function that reads files or settings.
    """
    import sqlglot
    from sqlglot import exp

    from havn.engine.wizard.warehouse import parser_reads

    sql = f"SELECT {expr} FROM own_model"
    problem = _is_read_only(sql)
    if problem:
        return problem
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return "is not a SQL expression"
    one = isinstance(tree, exp.Select) and len(tree.expressions) == 1 and not any(
        v for k, v in tree.args.items() if k not in ("expressions", "from", "from_"))
    star = any(not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star))
    queries = len(list(tree.find_all(exp.Query)))
    reads = parser_reads(sql)
    if (not one or star or queries != 1 or reads is None or reads.subqueries or set(reads.tables) != {"own_model"}
            or reads.table_functions or any(mark in sql for mark in _TEMPLATE_MARKS)):
        return "may only use the columns of its own model: no subquery and no other table"
    return None


def _directive_problems(path: str, content: str) -> list[str]:
    """Directive lines a plan may not hold. The engine reads them on any line of the file."""
    out = []
    configs = 0
    for line in content.split("\n"):
        m = _DIRECTIVE_RE.match(line)
        if m and m.group(1) not in DIRECTIVES:
            out.append(f"{path} uses {m.group(1)}; only {', '.join(DIRECTIVES)} are allowed.")
        elif m and m.group(1) == "@config":
            configs += 1
        elif _LEGACY_DIRECTIVE_RE.match(line):
            out.append(f"{path}: write directives with @, not as comments.")
    if configs > 1:
        out.append(f"{path} may hold only one @config line.")
    return out


def _plain_yaml(text: str) -> Any:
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


def _selected_names(sql: str) -> list[str]:
    import sqlglot

    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return []
    try:
        return [n.lower() for n in tree.named_selects]
    except Exception:  # noqa: BLE001
        return []


def _groups_typed_twice(sql_files: list[dict]) -> list[str]:
    """Names of groups that one model gives with CASE and another model types again.

    The two are joined on the text. A name changed in one of them finds no
    rows in the other, and its amount becomes 0 without a word.
    """
    import sqlglot
    from sqlglot import exp

    given: dict[str, set[str]] = {}
    typed: dict[str, set[str]] = {}
    for f in sql_files:
        try:
            tree = sqlglot.parse_one(sql_body(_universal(str(f.get("content") or ""))), read="duckdb")
        except sqlglot.errors.SqlglotError:
            continue
        cases = list(tree.find_all(exp.Case))
        inside = {id(s) for c in cases for s in c.find_all(exp.Literal)}
        given[f["path"]] = {
            b.this for c in cases for b in [*(i.args.get("true") for i in c.args.get("ifs") or []), c.args.get("default")]
            if isinstance(b, exp.Literal) and b.is_string
        }
        typed[f["path"]] = {s.this for s in tree.find_all(exp.Literal) if s.is_string and id(s) not in inside}
    out = []
    for path, names in given.items():
        for other, words in typed.items():
            again = sorted(names & words) if other != path else []
            if len(again) > 1:
                out.append(f"{other} types the group names of {path} again ({', '.join(repr(a) for a in again[:3])}). Write the "
                           "list of groups in one silver model, with a number and the bounds of each, and join both models to it "
                           "on the bounds or the number, never on a name")
    return out


def check_plan(plan: dict, ctx: PlanContext) -> list[dict]:
    """Every way ``plan`` breaks the rules; empty when it may be built."""
    from havn.engine.changesets.store import ChangeSetError, check_path
    from havn.engine.wizard import splitting
    from havn.engine.wizard.compare import problems as comparison_problems
    from havn.engine.wizard.library import same_content

    out: list[dict] = []
    files = plan.get("files") if isinstance(plan.get("files"), list) else []

    # 1. Size.
    if not files:
        out.append(failure("plan_files", "The plan has no files."))
    if len(files) > MAX_FILES:
        out.append(failure("plan_files", f"The plan has {len(files)} files; at most {MAX_FILES} are allowed."))
    for f in files:
        if len(str(f.get("content") or "")) > MAX_FILE_CHARS:
            out.append(failure("plan_files", f"{f.get('path')} is longer than {MAX_FILE_CHARS} characters."))

    # 2. Paths. 3. Only new files, or one that is there already to the letter.
    paths: list[str] = []
    #: What is on disk as it stands is not written again, so an engineer's own directives in it are no concern here.
    as_it_is: set[str] = set()
    for f in files:
        path = str(f.get("path") or "")
        if not _PATH_RE.fullmatch(path):
            out.append(failure("plan_paths", f"{path or '(empty)'} is not an allowed path: use transform/silver/<name>.sql, "
                                             "transform/gold/<name>.sql, metrics/<name>.yml or tests/unit/<name>.yml."))
            continue
        try:
            check_path(path)
        except ChangeSetError as e:
            out.append(failure("plan_paths", str(e)))
            continue
        if path in paths:
            out.append(failure("plan_paths", f"{path} appears twice."))
            continue
        paths.append(path)
        on_disk = ctx.project_dir / path
        reused = on_disk.is_file() and same_content(on_disk.read_text(encoding="utf-8"), str(f.get("content") or ""))
        if reused:
            as_it_is.add(path)
        if reused or path in ctx.session_files:
            continue
        name = model_name(path)
        if on_disk.exists():
            out.append(failure("plan_new_files", f"{path} already exists; the plan may only create new files."))
        elif name in ctx.existing_models or name in ctx.existing_relations:
            out.append(failure("plan_new_files", f"{name} already exists in the warehouse; the plan may only create "
                                                 "new tables, so give the model another name."))

    sql_files = [f for f in files if str(f.get("path") or "") in paths and str(f["path"]).endswith(".sql")]
    plan_models = {model_name(f["path"]) for f in sql_files}
    plan_models.discard(None)
    existing = ctx.existing_models | ctx.existing_relations

    # 4. to 7. SQL files.
    from havn.engine.sql_analysis import (
        parse_assertions,
        parse_config,
        parse_description,
        parse_grain,
    )

    out += [failure("plan_groups", f"{p}.") for p in _groups_typed_twice(sql_files)]
    gold_models: set[str] = set()
    for f in sql_files:
        path, content = f["path"], _universal(str(f.get("content") or ""))
        name = model_name(path)
        if path in as_it_is and not ctx.playbook:
            if path.startswith("transform/gold/"):
                gold_models.add(name)
            continue
        out += [failure("plan_sql_config", p) for p in _directive_problems(path, content)]
        folder = path.split("/")[1]
        first = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
        if not first.startswith("@config"):
            out.append(failure("plan_sql_config", f"{path} must start with an @config line."))
        config = parse_config(content)
        if set(config) - set(CONFIG_KEYS):
            out.append(failure("plan_sql_config", f"{path}: @config may only set {' and '.join(CONFIG_KEYS)}."))
        if config.get("materialized") not in ("table", "view"):
            out.append(failure("plan_sql_config", f"{path}: materialized must be table or view."))
        if config.get("schema", "").lower() != folder:
            out.append(failure("plan_sql_config", f"{path}: schema must be {folder}, the file's folder."))
        if not parse_description(content).strip():
            out.append(failure("plan_sql_description", f"{path} needs an @description line."))
        body = sql_body(content)
        problem = _is_read_only(body)
        if problem:
            out.append(failure("plan_sql_select", f"{path} {problem}."))
            continue
        refs, ref_problems = table_refs(body)
        for p in ref_problems:
            out.append(failure("plan_sql_reads", f"{path}: {p}."))
        for ref in sorted(refs):
            schema = ref.split(".")[0]
            if schema == "_havn":
                out.append(failure("plan_sql_reads", f"{path} reads {ref}; _havn is never allowed."))
            elif ref == name:
                out.append(failure("plan_sql_reads", f"{path} reads itself."))
            elif not (ref in ctx.source_tables or ref in plan_models or ref in existing):
                out.append(failure("plan_sql_reads", f"{path} reads {ref}, which is not a table "
                                                     "that exists, a model in this plan or an existing model."))
            if folder == "gold" and schema == "landing":
                out.append(failure("plan_gold_layer", f"{path} reads {ref}; gold models read silver or bronze, never landing."))
            elif folder == "gold" and schema not in ("silver", "bronze", "_havn") and ref != name and (
                    ref in plan_models or ref not in existing):
                out.append(failure("plan_gold_layer", f"{path} reads {ref}; gold models read silver or bronze models, or "
                                                      "gold models that exist, never one in the same plan."))
        asserts = [a.strip() for a in parse_assertions(content)]
        if any(_QUOTED_ASSERT_RE.fullmatch(a) for a in asserts):
            out.append(failure("plan_sql_asserts", f"{path}: write @assert expressions without quotes around them."))
        for a in asserts:
            problem = None if _BUILTIN_ASSERT_RE.fullmatch(_SEVERITY_RE.sub("", a)) else _expression_problem(
                _SEVERITY_RE.sub("", a))
            if problem:
                out.append(failure("plan_sql_asserts", f"{path}: @assert {a[:80]} {problem}."))
        if folder == "gold":
            gold_models.add(name)
            firm = [_SEVERITY_RE.sub("", a) for a in asserts if not _WARN_RE.search(a)]
            if not any(re.fullmatch(r"row_count\s*(>\s*0|>=\s*1)", a) for a in firm):
                out.append(failure("plan_gold_asserts", f"{path} needs @assert row_count > 0."))
            unique = any(re.fullmatch(r"unique\(\s*\w+\s*\)", a) for a in firm)
            counted = any(_COUNT_DISTINCT_RE.search(a) for a in firm)
            if not (unique or counted or parse_grain(content)):
                out.append(failure("plan_gold_asserts", f"{path} needs a uniqueness check on its grain: "
                                                        "@grain col, or @grain a, b for several columns."))

    for f in files:
        path = str(f.get("path") or "")
        if path in paths and path.endswith(".yml") and _plain_yaml(str(f.get("content") or "")) is None:
            out.append(failure("plan_metrics" if path.startswith("metrics/") else "plan_tests", f"{path} is not valid YAML: write one plain document, without anchors or aliases."))

    if ctx.must_read and sql_files and ctx.must_read not in source_tables_read(plan):
        out.append(failure("plan_reads_what_is_there", f"The user chose to have the number read from {ctx.must_read}. Read it from "
                                                       "there in the gold model, and do not calculate it again."))

    # 8. Metrics.
    from havn.engine.semantic import SemanticError, _parse_metric

    plan_metrics: dict[str, Any] = {}
    for f in files:
        path = str(f.get("path") or "")
        if path not in paths or not path.startswith("metrics/"):
            continue
        raw = _plain_yaml(str(f.get("content") or ""))
        if raw is None:
            continue  # said above
        entries = raw.get("metrics") if isinstance(raw, dict) else None
        if not isinstance(entries, list) or not entries:
            out.append(failure("plan_metrics", f"{path} must hold a metrics: list."))
            continue
        reused = path in as_it_is
        for entry in entries:
            try:
                m = _parse_metric(entry, path)
            except (SemanticError, ValueError) as e:
                out.append(failure("plan_metrics", f"{path}: {e}"))
                continue
            if (m.name in ctx.existing_metrics and not reused) or m.name in plan_metrics:
                out.append(failure("plan_metrics", f"{path}: a metric named {m.name} already exists."))
            if m.model.lower() not in gold_models:
                out.append(failure("plan_metrics", f"{path}: metric {m.name} must point at a gold model in this plan."))
            for label, expr in [("measure", m.measure)] + [("filter", x) for x in m.filters]:
                problem = _expression_problem(expr)
                if problem:
                    out.append(failure("plan_metrics", f"{path}: the {label} of metric {m.name} {problem}."))
            plan_metrics[m.name] = m

    # 9. The answer.
    answer = plan.get("answer") if isinstance(plan.get("answer"), dict) else {}
    spec_raw = answer.get("spec") if isinstance(answer.get("spec"), dict) else {}
    dims: list[str] = []
    spec_metrics: list[str] = []
    grain = None
    from havn.engine.ai.spec import QuerySpec, SpecError, validate_spec

    try:
        spec = QuerySpec.from_dict(spec_raw)
        dims, grain, spec_metrics = list(spec.dimensions), spec.grain, list(spec.metrics)
        if not spec.metrics:
            out.append(failure("plan_answer", "answer.spec names no metric."))
        for m in spec.metrics:
            if m not in plan_metrics:
                out.append(failure("plan_answer", f"answer.spec names metric {m}, which is not in this plan."))
        if spec.filters or spec.start or spec.end:
            out.append(failure("plan_answer", "answer.spec must have no filters and null start and end; "
                                              "filter in the models instead."))
        if all(m in plan_metrics for m in spec.metrics) and spec.metrics:
            for problem in validate_spec(spec, plan_metrics):
                out.append(failure("plan_answer", f"answer.spec: {problem}"))
    except SpecError as e:
        out.append(failure("plan_answer", f"answer.spec: {'; '.join(e.errors) if hasattr(e, 'errors') else e}"))
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", str(answer.get("slug") or "")):
        out.append(failure("plan_answer", "answer.slug must be lower case letters, digits and dashes."))

    out += [failure("plan_answer", p) for p in _chart_problems(answer, spec_raw, dims, grain, plan_metrics)]
    out += _caveat_problems(answer.get("caveat"))
    if answer.get("scope") is not None and not all(isinstance(t, str) and len(t) <= 60 for t in _in_words(answer["scope"])):
        out.append(failure("plan_answer", "answer.scope must be a few words, at most 60 characters."))
    if answer.get("balance") not in (None, True, False):
        out.append(failure("plan_answer", "answer.balance must be true or false."))
    out += [failure("plan_answer", p) for p in splitting.problems(answer)]
    if _bad_range(answer.get("range")):
        out.append(failure("plan_answer", "answer.range must be {min, max}: numbers or null, with min below max."))
    if answer.get("period") is not None:
        from havn.engine.wizard.compare import GRAINS, _day

        if grain not in GRAINS or _day(answer["period"]) is None:
            out.append(failure("plan_answer", "answer.period must be a date such as 2026-10-01, and needs a spec.grain "
                                              "of day, week, month, quarter or year."))
    if answer.get("comparison") is not None:
        first = plan_metrics.get(spec_metrics[0]) if spec_metrics else None
        out += [failure("plan_comparison", p) for p in
                comparison_problems(answer["comparison"], grain, _gold_columns(plan, first) if first else [],
                                    first.dimensions if first else [])]

    # 10. The drill.
    drill = plan.get("drill") if isinstance(plan.get("drill"), dict) else {}
    dsql = str(drill.get("sql") or "")
    params = [str(p) for p in drill.get("params") or []]
    problem = _is_read_only(dsql)
    if problem:
        out.append(failure("plan_drill", f"drill.sql {problem}."))
    else:
        refs, ref_problems = table_refs(dsql)
        out += [failure("plan_drill", f"drill.sql: {p}.") for p in ref_problems]
        for ref in sorted(refs - plan_models - existing - ctx.source_tables):
            out.append(failure("plan_drill", f"drill.sql reads {ref}, which is not a model in this plan, an existing "
                                             "model or a bronze or landing table that exists."))
        used = set(_PARAM_RE.findall(dsql))
        for p in sorted(used - set(params)):
            out.append(failure("plan_drill", f"drill.sql uses ${p}, which is not in drill.params."))
        allowed = set(dims) | ({"period"} if grain else set())
        for p in params:
            if p not in allowed:
                out.append(failure("plan_drill", f"drill param {p} is not a dimension of the answer"
                                                 + (" or period." if grain else ".")))
        measure = str(drill.get("measure_column") or "").lower()
        names = _selected_names(_PARAM_RE.sub("NULL", dsql))
        if not measure or (names and "*" not in names and measure not in names):
            out.append(failure("plan_drill", "drill.sql must select drill.measure_column."))
        if drill.get("aggregate") == "ratio":
            below = str(drill.get("denominator_column") or "").lower()
            if not below or (names and "*" not in names and below not in names):
                out.append(failure("plan_drill", "drill.aggregate is ratio, so drill.sql must select drill.denominator_column."))
            if drill.get("scale") is not None and not (_limit(drill["scale"]) or 0) > 0:
                out.append(failure("plan_drill", "drill.scale must be a number above 0: 100 for a percentage, else 1."))
    out += [failure("plan_drill", p) for p in _also_problems(drill, spec_metrics[1:], dims, plan_models, ctx)]
    if drill.get("aggregate") not in AGGREGATES:
        out.append(failure("plan_drill", f"drill.aggregate must be one of {', '.join(AGGREGATES)}."))

    # 11. Controls.
    controls = plan.get("controls") if isinstance(plan.get("controls"), list) else []
    if not controls:
        out.append(failure("plan_controls", "The plan needs at least one control."))
    if len(controls) > MAX_CONTROLS:
        out.append(failure("plan_controls", f"The plan has {len(controls)} controls; at most {MAX_CONTROLS} are allowed."))
    for c in controls:
        cid = str(c.get("id") or "?")
        csql = str(c.get("sql") or "")
        problem = _is_read_only(csql)
        if problem:
            out.append(failure("plan_controls", f"control {cid} {problem}."))
            continue
        out += [failure("plan_controls", f"control {cid}: {p}") for p in _control_shape(csql, ctx)]
        if c.get("metric") is not None and c["metric"] not in spec_metrics:
            out.append(failure("plan_controls", f"control {cid}: metric must be one of the answer's metrics."))
            continue
        if c.get("newest") and (not grain or c.get("of")):
            out.append(failure("plan_controls", f"control {cid}: newest is for a whole number per period."))
        spoken = [m for m in (plan_metrics.get(n) for n in ([c["metric"]] if c.get("metric") else spec_metrics)) if m]
        if metric := next((m for m in spoken if c.get("of") and _holds_part(m.measure, str(c["of"]))), spoken[0] if spoken else None):
            out += [failure("plan_controls", f"control {cid}: {p}") for p in _part_problems(c, metric, plan, ctx)]

    # 12. How rows of two sources find each other.
    out += [failure("plan_links", p) for p in _link_problems(plan, ctx)]
    return out


def _gold_columns(plan: dict, metric: Any) -> list[str]:
    """The columns of the plan's gold model that ``metric`` reads; empty when they cannot be told."""
    gold = next((f for f in plan.get("files") or [] if model_name(str(f.get("path") or "")) == metric.model.lower()), {})
    return _selected_names(sql_body(str(gold.get("content") or "")))


_UNIQUE_LINE = re.compile(r"^@assert unique\(\s*(\w+)\s*\)[ \t]*$", re.MULTILINE)


def with_grain(content: str) -> str:
    """The model's text with ``@grain x`` for its first ``@assert unique(x)``, which checks the same and also says what
    one row is. With a grain already, only the check that repeats it goes."""
    from havn.engine.sql_analysis import parse_grain

    grain = parse_grain(content)
    if grain:
        return _UNIQUE_LINE.sub(lambda m: "" if [m[1]] == grain else m[0], content) if len(grain) == 1 else content
    return _UNIQUE_LINE.sub(r"@grain \1", content, count=1)


def tidy(plan: dict, project_dir: Path) -> dict:
    """The plan with its SQL written the way the project's own ``.sqlfluff`` wants it, and the grain of a model said
    as one. A file that is on disk to the letter stays as it is."""
    from havn.engine.wizard.library import same_content
    from havn.lint.linter import tidied

    def one(f: dict) -> dict:
        path, content = str(f.get("path") or ""), f.get("content")
        if not _PATH_RE.fullmatch(path) or not path.endswith(".sql") or not isinstance(content, str) or len(content) > MAX_FILE_CHARS:
            return f
        on_disk = project_dir / path
        if on_disk.is_file() and same_content(on_disk.read_text(encoding="utf-8"), content):
            return f
        return {**f, "content": tidied(with_grain(content), project_dir)}

    return {**plan, "files": [one(f) for f in plan["files"]]} if isinstance(plan.get("files"), list) else plan


def _holds_part(measure: str, of: str) -> bool:
    from havn.engine.wizard.parts import aggregates, expression

    tree = expression(measure)
    return tree is not None and expression(of) in aggregates(tree)


def _also_problems(drill: dict, extras: list[str], dims: list[str], plan_models: set[str], ctx: PlanContext) -> list[str]:
    """What is wrong with ``drill.also``: how the rows of a further number in the table are recomputed.

    Each entry names the metric and what a drill has (``measure_column``,
    ``aggregate``, ``denominator_column``, ``scale``), read from the drill's
    own rows or from a ``sql`` with the same parameters.
    """
    also = drill.get("also")
    if also is None:
        return []
    if not isinstance(also, list) or not all(isinstance(a, dict) for a in also):
        return ["drill.also must be a list of objects."]
    out = []
    for a in also:
        name = f"drill.also for {a.get('metric')}"
        sql = str(a.get("sql") or drill.get("sql") or "")
        if a.get("metric") not in extras:
            out.append(f"{name}: not a further metric of the answer.")
        if problem := _is_read_only(sql):
            out.append(f"{name}: sql {problem}.")
            continue
        refs, ref_problems = table_refs(sql)
        out += [f"{name}: {p}." for p in ref_problems]
        out += [f"{name}: reads {r}, which is not there." for r in
                sorted(refs - plan_models - ctx.existing_models - ctx.source_tables)]
        if extra := sorted(set(_PARAM_RE.findall(sql)) - {str(p) for p in drill.get("params") or []}):
            out.append(f"{name}: sql uses {', '.join(extra)}, which is not in drill.params.")
        needs = {str(a.get("measure_column") or "").lower()}
        if a.get("aggregate") == "ratio":
            needs.add(str(a.get("denominator_column") or "").lower())
        elif a.get("aggregate") not in AGGREGATES or a["aggregate"] == "none":
            out.append(f"{name}: aggregate must be one of {', '.join(x for x in AGGREGATES if x != 'none')}.")
        names = _selected_names(_PARAM_RE.sub("NULL", sql))
        if "" in needs or (names and "*" not in names and needs - set(names)):
            out.append(f"{name}: sql must select {', '.join(sorted(needs))}.")
    return out


def _part_problems(control: dict, metric: Any, plan: dict, ctx: PlanContext) -> list[str]:
    """Why ``control`` cannot be compared with the part of the metric it names, or with the metric itself."""
    from havn.engine.wizard import parts

    of = control.get("of")
    if of is not None and (not isinstance(of, str) or not of.strip()):
        return ["of must be an aggregate expression such as SUM(revenue)."]
    amount = not parts.may_be_ratio(str(control.get("sql") or ""))
    if of is None:
        tree = parts.expression(metric.measure)
        percent = "%" in _in_words((plan.get("answer") or {}).get("unit"))
        if amount and not ctx.playbook and (percent or (tree is not None and parts.is_ratio(tree))):
            return [f"it adds up an amount, but {metric.name} is a ratio. Name the part it checks in of, "
                    "such as SUM(revenue)."]
        return []
    if problem := _expression_problem(of):
        return [f"of {problem}."]
    tree = parts.expression(of)
    if tree is None or not parts.aggregates(tree) or parts.bare_columns(tree):
        return ["of must be an aggregate expression such as SUM(revenue)."]
    has = _gold_columns(plan, metric)
    out = []
    if has and "*" not in has:
        out = [f"of uses {c}, which {metric.model} does not have." for c in parts.columns_in(tree) if c not in has]
    if amount and parts.is_ratio(tree):
        out.append("it adds up an amount, but its of is a ratio. Check each sum with its own control.")
    return out


def _link_problems(plan: dict, ctx: PlanContext) -> list[str]:
    links = plan.get("links")
    if links is None:
        links = []
    if not isinstance(links, list) or not all(isinstance(ln, dict) for ln in links):
        return ["links must be a list of objects."]
    out = [f"The plan has {len(links)} links; at most {MAX_LINKS} are allowed."] if len(links) > MAX_LINKS else []
    joined: list[set] = []
    for ln in links:
        name = f"link {ln.get('left')} to {ln.get('right')}"
        if unknown := sorted(set(ln) - _LINK_KEYS):
            out.append(f"{name}: unknown {', '.join(unknown)}.")
        for side in ("left", "right"):
            table, column = str(ln.get(side) or "").lower(), str(ln.get(f"{side}_column") or "")
            if table not in ctx.source_tables:
                out.append(f"{name}: {side} must be a bronze or landing table that exists.")
            elif not column or (ctx.sources and column.lower() not in ctx.sources.columns.get(table, {column.lower()})):
                out.append(f"{name}: {table} has no column {column or '(empty)'}.")
            amount = ln.get(f"{side}_amount")
            if amount is not None and (problem := _expression_problem(f"sum({amount})")):
                out.append(f"{name}: {side}_amount {problem}.")
        steps = ln.get("normalise") or []
        periods = [s for s in steps if s in LINK_PERIODS] if isinstance(steps, list) else []
        if (not isinstance(steps, list) or any(s not in LINK_TEXT + LINK_PERIODS for s in steps)
                or (periods and len(steps) > 1)):
            out.append(f"{name}: normalise may hold {' and '.join(LINK_TEXT)}, or one of {', '.join(LINK_PERIODS)}.")
        for key in ("rows", "finds"):
            if not all(isinstance(t, str) and t.strip() for t in _in_words(ln.get(key))):
                out.append(f"{name}: {key} must say in words what the rows are.")
        if ctx.sources:
            joined.append({ctx.sources.source_of.get(str(ln.get(s) or "").lower()) for s in ("left", "right")})
    if ctx.sources and not ctx.playbook:
        known = ctx.sources.with_plan(plan)
        for model in plan_models(plan):
            both = known.joins_sources(model)
            if both and not any(len(pair) == 2 and pair <= both for pair in joined):
                out.append(f"{model} joins {' and '.join(sorted(known.name(s, 'en') for s in both))}, two different "
                           "sources: say in links which columns their rows are joined on.")
    return out


def _chart_problems(answer: dict, spec: dict, dims: list[str], grain: str | None, metrics: dict) -> list[str]:
    """What answer.chart names that the answer does not have, or asks of numbers that cannot be drawn that way."""
    from havn.engine.dashboards.forms import MAX_ROWS, SUMS, metrics_of
    from havn.engine.dashboards.look import read as read_look
    from havn.engine.wizard.parts import is_sum

    chart, named = answer.get("chart"), [str(m) for m in spec.get("metrics") or []]
    if not isinstance(chart, dict) or chart.get("type") not in CHARTS:
        return [f"answer.chart.type must be one of {', '.join(CHARTS)}."]
    if chart["type"] == "table":
        return []
    out = [f"answer.chart.look names the color {c}; use one of the names or a hex value." for c in read_look(chart.get("look"), {})[1]]
    # The column the grain is cut from is the same axis.
    times = {str(metrics[m].time_dimension) for m in named if m in metrics and metrics[m].time_dimension} if grain else set()
    axes = [*dims, *([grain] if grain else [])]
    for key in ("x", "series"):
        if chart.get(key) and chart[key] not in axes and chart[key] not in times:
            out.append(f"answer.chart.{key} names {chart[key]}; it must be one of {', '.join(axes) or 'none'}.")
    if chart.get("series") and chart.get("series") == chart.get("x"):
        out.append("answer.chart.series must be another column than answer.chart.x.")
    y = chart.get("y") if isinstance(chart.get("y"), list) else [chart.get("y")]
    for m in (m for m in y if m and m not in named):
        out.append(f"answer.chart.y names {m}, which is not a metric of answer.spec.")
    drawn = [m for m in metrics_of({"spec": spec, "chart": chart}) if m in metrics]
    if chart["type"] in SUMS and (fixed := [m for m in (drawn[:1] if dims else drawn) if not is_sum(metrics[m].measure)]):
        out.append(f"answer.chart.type {chart['type']} needs numbers that can be added up, and {fixed[0]} is a share, an "
                   "average or a count of different things: use line or grouped.")
    if chart["type"] == "pie" and not dims:
        out.append("answer.chart.type pie needs a dimension in answer.spec.")
    for key in ("top", "bottom"):
        many = chart.get(key)
        if many is not None and (isinstance(many, bool) or not isinstance(many, int) or not 1 <= many <= MAX_ROWS):
            out.append(f"answer.chart.{key} must be a whole number from 1 to {MAX_ROWS}, or null.")
    return out


#: A step that only says that something is read, put in order or shown. One that leaves something out is a real step.
_NO_STEP = re.compile(r"^(leser|viser|sorterer|lister|reads?|shows?|sorts?|lists?)\b(?!.*\b(bare|kun|som|uten|unntatt|only|that|which|where|without|except)\b)", re.IGNORECASE)


def real_steps(steps: Any) -> list[str]:
    """The steps that work something out. All of them where none does."""
    said = [str(s) for s in steps or []]
    return [s for s in said if not _NO_STEP.search(s)] or said


def _in_words(value: Any) -> list[Any]:
    """The texts of ``value``: one from a model, one per language in a playbook."""
    return list(value.values()) if isinstance(value, dict) else [value]


def _caveat_problems(caveat: Any) -> list[dict]:
    if caveat is None:
        return []
    texts = _in_words(caveat)
    if not all(isinstance(t, str) for t in texts):
        return [failure("plan_answer", "answer.caveat must be text.")]
    if any(len(t) > MAX_CAVEAT for t in texts):
        return [failure("plan_answer", f"answer.caveat is longer than {MAX_CAVEAT} characters; say it in one or two sentences.")]
    return []


def _limit(value: Any) -> Decimal | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if not ok:
        return None
    return Decimal(int(value)) if float(value).is_integer() else Decimal(str(value))


def _bad_range(raw: Any) -> bool:
    if raw is None:
        return False
    if not isinstance(raw, dict) or set(raw) - {"min", "max"}:
        return True
    if any(v is not None and _limit(v) is None for v in raw.values()):
        return True
    low, high = bounds({"range": raw})
    return low is not None and high is not None and low >= high


def bounds(answer: dict) -> tuple[Decimal | None, Decimal | None]:
    """What the first metric can never go below and above; None where nothing is stated."""
    raw = answer.get("range")
    raw = raw if isinstance(raw, dict) else {}
    return _limit(raw.get("min")), _limit(raw.get("max"))


def keep_range(plan: dict, earlier: dict) -> dict:
    """``plan`` with bounds at least as narrow as those of ``earlier``.

    A repair must not get a number through by moving the limits it broke.
    """
    before, answer = earlier.get("answer"), plan.get("answer")
    if not isinstance(before, dict) or not isinstance(answer, dict) or _bad_range(before.get("range")):
        return plan
    if not before.get("range") or _bad_range(answer.get("range")):
        return plan
    kept = {}
    for key, tighter, old, new in zip(("min", "max"), (max, min), bounds(before), bounds(answer)):
        stated = [v for v in (old, new) if v is not None]
        if stated:
            limit = tighter(stated)
            kept[key] = int(limit) if limit == int(limit) else float(limit)
    return {**plan, "answer": {**answer, "range": kept}}


def without_unread_controls(plan: dict, ctx: PlanContext) -> dict:
    """``plan`` without the controls that read two tables, or that are of a number the answer has not got.

    A sum of two sources cannot be held against either of them, and the page
    says of each part whether it was checked. So such a control is left out
    instead of asked for once more, as long as a strict one still checks the
    same number.
    """
    controls = [c for c in plan.get("controls") or [] if isinstance(c, dict)]
    metrics = [str(m) for m in ((plan.get("answer") or {}).get("spec") or {}).get("metrics") or []]
    shapes = [_control_shape(str(c.get("sql") or ""), ctx) for c in controls]
    of = [str(c.get("metric") or (metrics or [""])[0]) for c in controls]
    held = {m for c, m, shape in zip(controls, of, shapes) if c.get("strict") and not shape}
    kept = [c for c, m, shape in zip(controls, of, shapes)
            if m in metrics and (_TWO_TABLES not in shape or not (m in held or not c.get("strict") and len(controls) > 1))]
    return {**plan, "controls": kept} if kept and len(kept) < len(controls) else plan


def nothing_strict(plan: dict) -> list[str]:
    """The number of the answer, when none of its controls has to match to the cent."""
    metrics = [str(m) for m in ((plan.get("answer") or {}).get("spec") or {}).get("metrics") or []]
    controls = [c for c in plan.get("controls") or [] if isinstance(c, dict)]
    if not metrics or not controls or any(c.get("strict") and str(c.get("metric") or metrics[0]) == metrics[0] for c in controls):
        return []
    return [f"no control of {metrics[0]} is strict. Check it part by part: one strict control for each aggregate, with of, over the one table "
            f"that holds its amounts, and a column in the gold model for each part when it lacks one."]


#: A column that holds the code or number of a thing: ``customer_id``, ``org_number``.
_CODE = re.compile(r"^(.*?)_?(id|no|nr|num|number|nummer|code|kode|sku)$")
_NAME = re.compile(r"^(.+)_(name|navn)$")


def names_left_out(plan: dict, ctx: PlanContext, hidden: Iterable[tuple[str, str]] = ()) -> list[str]:
    """The lists that show the code or number of a thing, and not the name the same source has for it.

    ``hidden`` are the columns nobody who reads the answer may see.
    """
    known = ctx.sources and ctx.sources.with_plan(plan)
    spec = (plan.get("answer") or {}).get("spec") or {}
    first = first_metric(plan)
    model = first and str(first.model).lower()
    if not known or not model or not spec.get("dimensions"):
        return []
    from_ = {str(d): found for d in spec["dimensions"] if (found := known.origins(model, str(d).lower()))}
    out = []
    for dim, origins in from_.items():
        for table, column in sorted(origins):
            code = _CODE.match(column)
            if not code or not code[1]:
                continue
            # The name can stand in the register while the code comes from the invoices.
            registers = [t for t, has in sorted(known.columns.items()) if t != table and column in has
                         and known.source_of.get(t) == known.source_of.get(table)]
            at, name = next(((t, c) for t in (table, *registers) for c in sorted(known.columns.get(t, set()))
                             if (m := _NAME.match(c)) and m[1] == code[1]), (table, None))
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
    """``plan`` with how rows of two sources find each other, where it does not say so and its SQL does."""
    from havn.engine.wizard.copy import t

    links = plan.get("links") or []
    if not ctx.sources or ctx.playbook or not all(isinstance(ln, dict) for ln in links):
        return plan
    known = ctx.sources.with_plan(plan)
    said = [{known.source_of.get(str(ln.get(s) or "").lower()) for s in ("left", "right")} for ln in links]
    added: list[dict] = []
    for model in plan_models(plan):
        both = known.joins_sources(model)
        if not both or any(len(pair) == 2 and pair <= both for pair in said) or not (link := known.link_of(model)):
            continue
        one, other = (known.name(known.source_of[link[s]], locale) for s in ("left", "right"))
        added.append({**link, "rows": t("links.rows", locale, source=one)[:60], "finds": t("links.finds", locale, source=other)[:60]})
        said.append({known.source_of[link["left"]], known.source_of[link["right"]]})
    return {**plan, "links": [*links, *added]} if added and len(links) + len(added) <= MAX_LINKS else plan


_TWO_TABLES = "must read exactly one table with no join."


def _control_shape(sql: str, ctx: PlanContext) -> list[str]:
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return ["the SQL does not parse."]
    tables, problems = table_refs(sql)
    problems = [f"{p}." for p in problems]
    # "Protective gear sold to one customer" has the group on the line and the customer on the order. IN picks rows
    # and cannot repeat one, which is what a join is kept out for.
    picks = {id(t) for i in tree.find_all(exp.In) if i.args.get("query") for t in i.args["query"].find_all(exp.Table)}
    read_from = {f"{t.db}.{t.name}".lower() for t in tree.find_all(exp.Table) if id(t) not in picks and t.db}
    if list(tree.find_all(exp.Join)) or len(read_from) != 1:
        problems.append(_TWO_TABLES)
    elif any(n.startswith(("bronze.", "landing.")) and n not in ctx.source_tables for n in tables):
        problems.append("reads a table that does not exist.")
    elif not tables <= ctx.source_tables | ctx.existing_models | ctx.existing_relations:
        # A model of the plan itself would only be compared with itself.
        problems.append("must read a bronze or landing table, or a silver or gold table that existed before this plan.")
    names = _selected_names(sql)
    if names != ["value"]:
        problems.append("must return one column named value.")
    return problems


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
    from havn.engine.wizard.copy import pick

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
    from havn.engine.wizard.copy import pick

    said = {str(k).lower(): str(v).strip() for k, v in (pick(answer.get("labels"), locale) or {}).items() if str(v or "").strip()}
    # The second number of a name ("loss_2") is still a loss in the table it is counted in.
    return {**{re.sub(r"_\d+$", "", k): v for k, v in said.items()}, **said}


#: What a number that is a share of something is called.
PERCENT = re.compile(r"%|\bprosent|\bpercent|\bpct\b|_percent|_pct|_prosent", re.IGNORECASE)


def unit(answer: dict, locale: str) -> str | None:
    """What the answer's figure counts ("%", "days"), or None. A name such as "Margin (%)" is enough to say it."""
    from havn.engine.wizard.copy import pick

    name = str(((answer.get("spec") or {}).get("metrics") or [""])[0])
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
    from havn.engine.wizard.copy import pick
    from havn.engine.wizard.fixed_dates import without_the_period

    said = str(pick(answer.get("caveat"), locale) or "").strip()
    return (said if as_planned else without_the_period(said)) or None


def caveat_now(conn, answer: dict, metrics: dict, user: dict, locale: str, start=None, end=None, figure=None) -> str | None:
    """:func:`caveat`, what was posted in a locked month between ``start`` and ``end`` after it was locked, how a
    payment is counted where the company has said so, which date the number goes by where another answer goes by another,
    and the orders with the same line twice between those dates, or in ``figure``, the first day the page's number is of and the day after the last."""
    from havn.engine import locked_months
    from havn.engine.wizard import as_it_stood, dated_by, repeated

    later = locked_months.later_postings(conn, answer, metrics, user, locale, start, end)
    project_dir = as_it_stood.project_of(conn)
    return " ".join(filter(None, [caveat(answer, locale), later, as_it_stood.rule_said(project_dir, answer, locale),
                                  dated_by.said(conn, project_dir, answer, metrics, user, locale),
                                  repeated.said(conn, project_dir, answer, user, locale, *(figure or (start, end)))])) or None


#: "so they are the same as in other answers": nobody has compared them, and they need not be.
_THE_SAME = re.compile(
    r",?\s*(?:så|slik at|og|so|so that|and)\s+(?:de|tallene|they|the (?:numbers|figures))\s+(?:er|blir|vil være|are|will be)\s+(?:de|det|the)?\s*(?:samme|like|same|equal)"
    r"[^.]*\b(?:andre|other)\s+(?:svar|answers)[^.]*", re.IGNORECASE)


def summary_of(answer: dict, locale: str) -> str | None:
    """What the answer says it shows, without a claim that its numbers are those of other answers."""
    from havn.engine.wizard.copy import pick

    said = pick(answer.get("summary"), locale)
    return _THE_SAME.sub("", said) if isinstance(said, str) else said


def scope(answer: dict, locale: str) -> str | None:
    """The part of the company the number covers, as it reads in a sentence ("i nettbutikken"), or None for all of it."""
    from havn.engine.wizard.copy import pick

    return str(pick(answer.get("scope"), locale) or "").strip() or None


def first_metric(plan: dict) -> Any | None:
    """The definition of the metric the answer's figure shows, from the plan's own files."""
    from havn.engine.semantic import SemanticError, _parse_metric

    wanted = str(((plan.get("answer") or {}).get("spec") or {}).get("metrics", [""])[0])
    for f in plan.get("files") or []:
        path = str(f.get("path") or "")
        raw = _plain_yaml(str(f.get("content") or "")) if path.startswith("metrics/") else None
        for entry in (raw.get("metrics") if isinstance(raw, dict) else None) or []:
            try:
                m = _parse_metric(entry, path)
            except (SemanticError, ValueError):
                continue
            if m.name == wanted:
                return m
    return None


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
