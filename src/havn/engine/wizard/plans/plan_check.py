"""The rules a plan is held up against before anything is built from it."""

from __future__ import annotations

import re
from typing import Any, Iterable, Iterator

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import QuerySpec, SpecError, spec_of, validate_spec
from havn.engine.changesets.store import ChangeSetError, check_path
from havn.engine.semantic import SemanticError, parse_metric
from havn.engine.sql_analysis import parse_assertions, parse_config, parse_description, parse_grain
from havn.engine.wizard.library import same_content
from havn.engine.wizard.numbers import compare
from havn.engine.wizard.plans import parts, splitting
from havn.engine.wizard.plans.parts import aggregates, columns_in, expression, is_sum
from havn.engine.wizard.plans.plan import (
    AGGREGATES,
    CHARTS,
    CONFIG_KEYS,
    DIRECTIVE_RE,
    LINK_PERIODS,
    LINK_TEXT,
    MAX_CAVEAT,
    MAX_CONTROLS,
    MAX_FILE_CHARS,
    MAX_FILES,
    MOST_LINKS,
    PATH_RE,
    TEMPLATE_MARKS,
    PlanContext,
    bad_range,
    failure,
    in_words,
    is_read_only,
    limit_or_none,
    model_name,
    plain_yaml,
    plan_models,
    selected_names,
    source_tables_read,
    sql_body,
    table_refs,
)
from havn.engine.wizard.warehouse import parser_reads


def _directive_problems(path: str, content: str) -> list[str]:
    """Directive lines a plan may not hold. The engine reads them on any line of the file."""
    out = []
    configs = 0
    for line in content.split("\n"):
        m = DIRECTIVE_RE.match(line)
        if m and m.group(1) not in DIRECTIVES:
            out.append(f"{path} uses {m.group(1)}; only {', '.join(DIRECTIVES)} are allowed.")
        elif m and m.group(1) == "@config":
            configs += 1
        elif _LEGACY_DIRECTIVE_RE.match(line):
            out.append(f"{path}: write directives with @, not as comments.")
    if configs > 1:
        out.append(f"{path} may hold only one @config line.")
    return out


def _groups_typed_twice(sql_files: list[dict]) -> list[str]:
    """Names of groups that one model gives with CASE and another model types again.

    The two are joined on the text. A name changed in one of them finds no
    rows in the other, and its amount becomes 0 without a word.
    """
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

_LINK_KEYS = {"left", "left_column", "left_amount", "left_where", "right", "right_column", "right_amount", "normalise", "rows", "finds"}
_AS_IT_IS = ' Give the column as it is, and "number" in normalise when the number is inside its text.'
_PARAM_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_COUNT_DISTINCT_RE = re.compile(r"count\s*\(\s*distinct", re.IGNORECASE)
#: ``"amount >= 0"``: the engine reads the quoted text as the name of a column.
_QUOTED_ASSERT_RE = re.compile(r'"[^"]*[^"\w][^"]*"')
#: The directives a plan may use. ``@declassify`` would switch off masking and
#: row policies for the model's columns, and the others are an engineer's choices.
DIRECTIVES = ("@config", "@description", "@col", "@assert", "@grain")
_LEGACY_DIRECTIVE_RE = re.compile(r"\s*--\s*(config|depends_on|description|col|assert)\s*:")
#: The assertions the engine evaluates itself; any other is SQL (``quality.evaluate_assertion``).
_BUILTIN_ASSERT_RE = re.compile(
    r"row_count\s*(>=|<=|==|!=|>|<|=)\s*\d+|(no_nulls|unique)\(\s*\w+\s*\)"
    r"|accepted_values\(\w+,\s*\[[^\[\]()]*\]\)")
_WARN_RE = re.compile(r"severity\s*=\s*warn", re.IGNORECASE)
_SEVERITY_RE = re.compile(r",?\s*severity\s*=\s*\w+\s*$")
_TWO_TABLES = (
    "must add up the rows of exactly one table with no join. What is in other tables is looked up for each row, "
    "one value by its key: (SELECT o.order_date FROM bronze.orders AS o WHERE o.id = l.order_id), and the newest up "
    "to a date as (SELECT x.rate FROM bronze.x AS x WHERE x.code = ... AND x.day <= ... ORDER BY x.day DESC LIMIT 1).")


def check_plan(plan: dict, ctx: PlanContext) -> list[dict]:
    """Every way ``plan`` breaks the rules; empty when it may be built."""
    return _Check(plan, ctx).run()


class _Check:
    """One plan held up against the rules, part by part. What a part finds out is there for the next ones."""

    def __init__(self, plan: dict, ctx: PlanContext) -> None:
        self.plan, self.ctx = plan, ctx
        self.out: list[dict] = []
        self.files: list[dict] = _list(plan, "files")
        self.paths: list[str] = []
        #: What is on disk as it stands is not written again, so an engineer's own directives in it are no concern here.
        self.as_it_is: set[str] = set()
        self.existing = ctx.existing_models | ctx.existing_relations
        self.models: set[str] = set()
        self.gold: set[str] = set()
        self.metrics: dict[str, Any] = {}
        #: What the answer asks for.
        self.dims: list[str] = []
        self.grain: str | None = None
        self.asked: list[str] = []

    def run(self) -> list[dict]:
        self._size()
        for f in self.files:
            self._path(f)
        sql_files = [f for f in self.files if str(f.get("path") or "") in self.paths and str(f["path"]).endswith(".sql")]
        self.models = {name for f in sql_files if (name := model_name(f["path"]))}
        self.fail_all("plan_groups", (f"{p}." for p in _groups_typed_twice(sql_files)))
        for f in sql_files:
            self._model(f)
        documents = self._documents()
        if sql_files and self.ctx.must_read and self.ctx.must_read not in source_tables_read(self.plan):
            self.fail("plan_reads_what_is_there", f"The user chose to have the number read from {self.ctx.must_read}. Read it "
                                                  "from there in the gold model, and do not calculate it again.")
        for path, raw in documents:
            self._metrics(path, raw)
        self._answer()
        self._drill()
        self._controls()
        self.fail_all("plan_links", _link_problems(self.plan, self.ctx))
        return self.out

    def fail(self, check: str, summary: str) -> None:
        self.out.append(failure(check, summary))

    def fail_all(self, check: str, summaries: Iterable[str]) -> None:
        self.out += [failure(check, s) for s in summaries]

    # -- the files ----------------------------------------------------------

    def _size(self) -> None:
        if not self.files:
            self.fail("plan_files", "The plan has no files.")
        if len(self.files) > MAX_FILES:
            self.fail("plan_files", f"The plan has {len(self.files)} files; at most {MAX_FILES} are allowed.")
        for f in self.files:
            if len(str(f.get("content") or "")) > MAX_FILE_CHARS:
                self.fail("plan_files", f"{f.get('path')} is longer than {MAX_FILE_CHARS} characters.")

    def _path(self, f: dict) -> None:
        """An allowed path, for a new file or one that is there already to the letter."""
        path = str(f.get("path") or "")
        if not PATH_RE.fullmatch(path):
            return self.fail("plan_paths", f"{path or '(empty)'} is not an allowed path: use transform/silver/<name>.sql, "
                                           "transform/gold/<name>.sql, metrics/<name>.yml or tests/unit/<name>.yml.")
        try:
            check_path(path)
        except ChangeSetError as e:
            return self.fail("plan_paths", str(e))
        if path in self.paths:
            return self.fail("plan_paths", f"{path} appears twice.")
        self.paths.append(path)
        on_disk = self.ctx.project_dir / path
        if on_disk.is_file() and same_content(on_disk.read_text(encoding="utf-8"), str(f.get("content") or "")):
            self.as_it_is.add(path)
        elif path in self.ctx.session_files:
            pass
        elif on_disk.exists():
            self.fail("plan_new_files", f"{path} already exists; the plan may only create new files.")
        elif (name := model_name(path)) in self.existing:
            self.fail("plan_new_files", f"{name} already exists in the warehouse; the plan may only create "
                                        "new tables, so give the model another name.")

    def _documents(self) -> list[tuple[str, Any]]:
        """The metric files, read. Every YAML file must be one plain document."""
        out: list[tuple[str, Any]] = []
        for f in self.files:
            path = str(f.get("path") or "")
            if path not in self.paths or not path.endswith(".yml"):
                continue
            is_metrics = path.startswith("metrics/")
            raw = plain_yaml(str(f.get("content") or ""))
            if raw is None:
                self.fail("plan_metrics" if is_metrics else "plan_tests",
                          f"{path} is not valid YAML: write one plain document, without anchors or aliases.")
            elif is_metrics:
                out.append((path, raw))
        return out

    # -- the models ---------------------------------------------------------

    def _model(self, f: dict) -> None:
        path, content = f["path"], _universal(str(f.get("content") or ""))
        name, folder = model_name(path), path.split("/")[1]
        if path in self.as_it_is and not self.ctx.playbook:
            if folder == "gold":
                self.gold.add(name)
            return
        self._directives(path, folder, content)
        body = sql_body(content)
        if problem := is_read_only(body):
            return self.fail("plan_sql_select", f"{path} {problem}.")
        self._reads(path, folder, name, body)
        asserts = self._asserts(path, content)
        if folder == "gold":
            self.gold.add(name)
            self._gold_asserts(path, content, asserts)

    def _directives(self, path: str, folder: str, content: str) -> None:
        self.fail_all("plan_sql_config", _directive_problems(path, content))
        first = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
        if not first.startswith("@config"):
            self.fail("plan_sql_config", f"{path} must start with an @config line.")
        config = parse_config(content)
        if set(config) - set(CONFIG_KEYS):
            self.fail("plan_sql_config", f"{path}: @config may only set {' and '.join(CONFIG_KEYS)}.")
        if config.get("materialized") not in ("table", "view"):
            self.fail("plan_sql_config", f"{path}: materialized must be table or view.")
        if config.get("schema", "").lower() != folder:
            self.fail("plan_sql_config", f"{path}: schema must be {folder}, the file's folder.")
        if not parse_description(content).strip():
            self.fail("plan_sql_description", f"{path} needs an @description line.")

    def _reads(self, path: str, folder: str, name: str | None, body: str) -> None:
        refs, problems = table_refs(body)
        self.fail_all("plan_sql_reads", (f"{path}: {p}." for p in problems))
        for ref in sorted(refs):
            schema = ref.split(".")[0]
            if schema == "_havn":
                self.fail("plan_sql_reads", f"{path} reads {ref}; _havn is never allowed.")
            elif ref == name:
                self.fail("plan_sql_reads", f"{path} reads itself.")
            elif not self._is_there(ref):
                self.fail("plan_sql_reads", f"{path} reads {ref}, which is not a table "
                                            "that exists, a model in this plan or an existing model.")
            if folder != "gold":
                continue
            if schema == "landing":
                self.fail("plan_gold_layer", f"{path} reads {ref}; gold models read silver or bronze, never landing.")
            elif schema not in ("silver", "bronze", "_havn") and ref != name and (
                    ref in self.models or ref not in self.existing):
                self.fail("plan_gold_layer", f"{path} reads {ref}; gold models read silver or bronze models, or "
                                             "gold models that exist, never one in the same plan.")

    def _is_there(self, ref: str) -> bool:
        return ref in self.ctx.source_tables or ref in self.models or ref in self.existing

    def _asserts(self, path: str, content: str) -> list[str]:
        asserts = [a.strip() for a in parse_assertions(content)]
        if any(_QUOTED_ASSERT_RE.fullmatch(a) for a in asserts):
            self.fail("plan_sql_asserts", f"{path}: write @assert expressions without quotes around them.")
        for a in asserts:
            bare = _SEVERITY_RE.sub("", a)
            if not _BUILTIN_ASSERT_RE.fullmatch(bare) and (problem := _expression_problem(bare)):
                self.fail("plan_sql_asserts", f"{path}: @assert {a[:80]} {problem}.")
        return asserts

    def _gold_asserts(self, path: str, content: str, asserts: list[str]) -> None:
        firm = [_SEVERITY_RE.sub("", a) for a in asserts if not _WARN_RE.search(a)]
        if not any(re.fullmatch(r"row_count\s*(>\s*0|>=\s*1)", a) for a in firm):
            self.fail("plan_gold_asserts", f"{path} needs @assert row_count > 0.")
        unique = any(re.fullmatch(r"unique\(\s*\w+\s*\)", a) for a in firm)
        counted = any(_COUNT_DISTINCT_RE.search(a) for a in firm)
        if not (unique or counted or parse_grain(content)):
            self.fail("plan_gold_asserts", f"{path} needs a uniqueness check on its grain: "
                                           "@grain col, or @grain a, b for several columns.")

    # -- the metrics --------------------------------------------------------

    def _metrics(self, path: str, raw: Any) -> None:
        entries = raw.get("metrics") if isinstance(raw, dict) else None
        if not isinstance(entries, list) or not entries:
            return self.fail("plan_metrics", f"{path} must hold a metrics: list.")
        for entry in entries:
            try:
                m = parse_metric(entry, path)
            except (SemanticError, ValueError) as e:
                self.fail("plan_metrics", f"{path}: {e}")
                continue
            if (m.name in self.ctx.existing_metrics and path not in self.as_it_is) or m.name in self.metrics:
                self.fail("plan_metrics", f"{path}: a metric named {m.name} already exists.")
            if m.model.lower() not in self.gold:
                self.fail("plan_metrics", f"{path}: metric {m.name} must point at a gold model in this plan.")
            for label, expr in [("measure", m.measure)] + [("filter", x) for x in m.filters]:
                if problem := _expression_problem(expr):
                    self.fail("plan_metrics", f"{path}: the {label} of metric {m.name} {problem}.")
            self.metrics[m.name] = m

    # -- the answer ---------------------------------------------------------

    def _answer(self) -> None:
        answer = _dict(self.plan, "answer")
        spec = _dict(answer, "spec")
        self._spec(spec)
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", str(answer.get("slug") or "")):
            self.fail("plan_answer", "answer.slug must be lower case letters, digits and dashes.")
        self.fail_all("plan_answer", _chart_problems(answer, spec, self.dims, self.grain, self.metrics))
        self.out += _caveat_problems(answer.get("caveat"))
        scope = answer.get("scope")
        if scope is not None and not all(isinstance(text, str) and len(text) <= 60 for text in in_words(scope)):
            self.fail("plan_answer", "answer.scope must be a few words, at most 60 characters.")
        if answer.get("balance") not in (None, True, False):
            self.fail("plan_answer", "answer.balance must be true or false.")
        self.fail_all("plan_answer", splitting.problems(answer))
        if bad_range(answer.get("range")):
            self.fail("plan_answer", "answer.range must be {min, max}: numbers or null, with min below max.")
        period = answer.get("period")
        if period is not None and (self.grain not in compare.GRAINS or compare.day_or_none(period) is None):
            self.fail("plan_answer", "answer.period must be a date such as 2026-10-01, and needs a spec.grain "
                                     "of day, week, month, quarter or year.")
        if answer.get("comparison") is not None:
            first = self.metrics.get(self.asked[0]) if self.asked else None
            columns, dimensions = (_gold_columns(self.plan, first), first.dimensions) if first else ([], [])
            self.fail_all("plan_comparison", compare.problems(answer["comparison"], self.grain, columns, dimensions))

    def _spec(self, raw: dict) -> None:
        try:
            spec = QuerySpec.from_dict(raw)
            self.dims, self.grain, self.asked = list(spec.dimensions), spec.grain, list(spec.metrics)
            if not spec.metrics:
                self.fail("plan_answer", "answer.spec names no metric.")
            missing = [m for m in spec.metrics if m not in self.metrics]
            self.fail_all("plan_answer", (f"answer.spec names metric {m}, which is not in this plan." for m in missing))
            if spec.filters or spec.start or spec.end:
                self.fail("plan_answer", "answer.spec must have no filters and null start and end: a period with a date "
                                         "is spec.grain and answer.period, and anything else is filtered in the models.")
            if spec.metrics and not missing:
                self.fail_all("plan_answer", (f"answer.spec: {p}" for p in validate_spec(spec, self.metrics)))
        except SpecError as e:
            self.fail("plan_answer", f"answer.spec: {'; '.join(e.errors) if hasattr(e, 'errors') else e}")

    # -- the drill ----------------------------------------------------------

    def _drill(self) -> None:
        drill = _dict(self.plan, "drill")
        sql = str(drill.get("sql") or "")
        if problem := is_read_only(sql):
            self.fail("plan_drill", f"drill.sql {problem}.")
        else:
            self._drill_reads(sql, [str(p) for p in drill.get("params") or []])
            self._drill_columns(drill, sql)
        self.fail_all("plan_drill", _also_problems(drill, self.asked[1:], self.dims, self.models, self.ctx))
        if drill.get("aggregate") not in AGGREGATES:
            self.fail("plan_drill", f"drill.aggregate must be one of {', '.join(AGGREGATES)}.")

    def _drill_reads(self, sql: str, params: list[str]) -> None:
        refs, problems = table_refs(sql)
        self.fail_all("plan_drill", (f"drill.sql: {p}." for p in problems))
        for ref in sorted(r for r in refs if not self._is_there(r)):
            self.fail("plan_drill", f"drill.sql reads {ref}, which is not a model in this plan, an existing "
                                    "model or a bronze or landing table that exists.")
        for p in sorted(set(_PARAM_RE.findall(sql)) - set(params)):
            self.fail("plan_drill", f"drill.sql uses ${p}, which is not in drill.params.")
        allowed = set(self.dims) | ({"period"} if self.grain else set())
        for p in params:
            if p not in allowed:
                self.fail("plan_drill", f"drill param {p} is not a dimension of the answer"
                                        + (" or period." if self.grain else "."))

    def _drill_columns(self, drill: dict, sql: str) -> None:
        names = selected_names(_PARAM_RE.sub("NULL", sql))

        def selects(key: str) -> bool:
            column = str(drill.get(key) or "").lower()
            return bool(column) and (not names or "*" in names or column in names)

        if not selects("measure_column"):
            self.fail("plan_drill", "drill.sql must select drill.measure_column.")
        if drill.get("aggregate") != "ratio":
            return
        if not selects("denominator_column"):
            self.fail("plan_drill", "drill.aggregate is ratio, so drill.sql must select drill.denominator_column.")
        if drill.get("scale") is not None and not (limit_or_none(drill["scale"]) or 0) > 0:
            self.fail("plan_drill", "drill.scale must be a number above 0: 100 for a percentage, else 1.")

    # -- the controls -------------------------------------------------------

    def _controls(self) -> None:
        controls = _list(self.plan, "controls")
        if not controls:
            self.fail("plan_controls", "The plan needs at least one control.")
        if len(controls) > MAX_CONTROLS:
            self.fail("plan_controls", f"The plan has {len(controls)} controls; at most {MAX_CONTROLS} are allowed.")
        for c in controls:
            self.fail_all("plan_controls", (f"control {c.get('id') or '?'}{p}" for p in self._control(c)))

    def _control(self, c: dict) -> Iterator[str]:
        """What is wrong with one control, as it follows the control's name."""
        sql = str(c.get("sql") or "")
        if problem := is_read_only(sql):
            yield f" {problem}."
            return
        yield from (f": {p}" for p in _control_shape(sql, self.ctx))
        if c.get("metric") is not None and c["metric"] not in self.asked:
            yield ": metric must be one of the answer's metrics."
            return
        if c.get("newest") and (not self.grain or c.get("of")):
            yield ": newest is for a whole number per period."
        names = [c["metric"]] if c.get("metric") else self.asked
        metrics = [self.metrics[n] for n in names if n in self.metrics]
        if metrics:
            holds = (m for m in metrics if c.get("of") and _holds_part(m.measure, str(c["of"])))
            yield from (f": {p}" for p in _part_problems(c, next(holds, metrics[0]), self.plan, self.ctx))


def _list(raw: dict, key: str) -> list:
    return raw[key] if isinstance(raw.get(key), list) else []


def _dict(raw: dict, key: str) -> dict:
    return raw[key] if isinstance(raw.get(key), dict) else {}


def _gold_columns(plan: dict, metric: Any) -> list[str]:
    """The columns of the plan's gold model that ``metric`` reads; empty when they cannot be told."""
    gold = next((f for f in plan.get("files") or [] if model_name(str(f.get("path") or "")) == metric.model.lower()), {})
    return selected_names(sql_body(str(gold.get("content") or "")))


def _holds_part(measure: str, of: str) -> bool:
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
        if problem := is_read_only(sql):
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
        names = selected_names(_PARAM_RE.sub("NULL", sql))
        if "" in needs or (names and "*" not in names and needs - set(names)):
            out.append(f"{name}: sql must select {', '.join(sorted(needs))}.")
    return out


def _part_problems(control: dict, metric: Any, plan: dict, ctx: PlanContext) -> list[str]:
    """Why ``control`` cannot be compared with the part of the metric it names, or with the metric itself."""
    of = control.get("of")
    if of is not None and (not isinstance(of, str) or not of.strip()):
        return ["of must be an aggregate expression such as SUM(revenue)."]
    amount = not parts.may_be_ratio(str(control.get("sql") or ""))
    if of is None:
        tree = parts.expression(metric.measure)
        percent = "%" in in_words((plan.get("answer") or {}).get("unit"))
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
    out = [f"The plan has {len(links)} links; at most {MOST_LINKS} are allowed."] if len(links) > MOST_LINKS else []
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
                out.append(f"{name}: {table} has no column {column or '(empty)'}." + _AS_IT_IS * ("(" in column))
            amount = ln.get(f"{side}_amount")
            if amount is not None and (problem := _expression_problem(f"sum({amount})")):
                out.append(f"{name}: {side}_amount {problem}.")
        if where := ln.get("left_where"):
            tree = expression(str(where))
            if problem := _expression_problem(f"count(*) FILTER (WHERE {where})"):
                out.append(f"{name}: left_where {problem}.")
            elif tree is None or str(ln.get("left_column")).lower() in columns_in(tree):
                out.append(f"{name}: left_where says which rows the number is of, never which have a {ln.get('left_column')}.")
        steps = ln.get("normalise") or []
        periods = [s for s in steps if s in LINK_PERIODS] if isinstance(steps, list) else []
        if (not isinstance(steps, list) or any(s not in LINK_TEXT + LINK_PERIODS for s in steps)
                or (periods and len(steps) > 1)):
            out.append(f"{name}: normalise may hold {', '.join(LINK_TEXT)}, or one of {', '.join(LINK_PERIODS)}.")
        for key in ("rows", "finds"):
            if not all(isinstance(t, str) and t.strip() for t in in_words(ln.get(key))):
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


def _caveat_problems(caveat: Any) -> list[dict]:
    if caveat is None:
        return []
    texts = in_words(caveat)
    if not all(isinstance(t, str) for t in texts):
        return [failure("plan_answer", "answer.caveat must be text.")]
    if any(len(t) > MAX_CAVEAT for t in texts):
        return [failure("plan_answer", f"answer.caveat is longer than {MAX_CAVEAT} characters; say it in one or two sentences.")]
    return []


def without_unread_controls(plan: dict, ctx: PlanContext) -> dict:
    """``plan`` without the controls that read two tables, or that are of a number the answer has not got.

    A sum of two sources cannot be held against either of them, and the page
    says of each part whether it was checked. So such a control is left out
    instead of asked for once more, as long as a strict one still checks the
    same number.
    """
    controls = [c for c in plan.get("controls") or [] if isinstance(c, dict)]
    metrics = spec_of(plan.get("answer")).metrics
    shapes = [_control_shape(str(c.get("sql") or ""), ctx) for c in controls]
    of = [str(c.get("metric") or (metrics or [""])[0]) for c in controls]
    held = {m for c, m, shape in zip(controls, of, shapes) if c.get("strict") and not shape}
    kept = [c for c, m, shape in zip(controls, of, shapes)
            if m in metrics and (_TWO_TABLES not in shape or not (m in held or not c.get("strict") and len(controls) > 1))]
    return {**plan, "controls": kept} if kept and len(kept) < len(controls) else plan


def _looked_up(tree: exp.Expression) -> set[int]:
    """The tables a control only looks something up in for each row: one value of one row, by its key.

    The date and the currency of an order line are on the order, and what the currency was worth that day is in a third
    table. The database stops a query where such a look-up finds two rows, so however many there are they cannot count
    anything twice as a join can. The newest row up to a date is one row too, when it is picked by an order.
    """
    asked = [s.this for s in tree.find_all(exp.Subquery) if not isinstance(s.parent, (exp.In, exp.From, exp.Join))]
    return {id(table) for one in asked if (table := of_one_row(one)) is not None}


def of_one_row(one: Any) -> exp.Table | None:
    """The table ``one`` reads a single value from by its key, or None when it is another kind of query."""
    if not isinstance(one, exp.Select) or len(one.expressions) != 1:
        return None
    source, args = one.args.get("from_") or one.args.get("from"), one.args
    if any(v for k, v in args.items() if k not in ("expressions", "from", "from_", "where", "order", "limit")):
        return None
    if bool(args.get("order")) != bool(args.get("limit")) or args.get("limit") and args["limit"].expression.name != "1":
        return None
    # Added up, or cut to one row where no day says which, it would hide that there are two.
    value, where = one.expressions[0], args.get("where")
    plain = value.find(exp.Column) is not None and value.find(exp.Query, exp.AggFunc) is None
    keyed = where is not None and where.find(exp.EQ) is not None
    newest = not args.get("limit") or where is not None and where.find(exp.LT, exp.LTE) is not None
    return source.this if plain and keyed and newest and source and isinstance(source.this, exp.Table) else None


def _control_shape(sql: str, ctx: PlanContext) -> list[str]:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return ["the SQL does not parse."]
    tables, problems = table_refs(sql)
    problems = [f"{p}." for p in problems]
    # "Protective gear sold to one customer" has the group on the line and the customer on the order. IN picks rows
    # and cannot repeat one, which is what a join is kept out for.
    picks = {id(t) for i in tree.find_all(exp.In) if i.args.get("query") for t in i.args["query"].find_all(exp.Table)}
    picks |= _looked_up(tree)
    read_from = {f"{t.db}.{t.name}".lower() for t in tree.find_all(exp.Table) if id(t) not in picks and t.db}
    if list(tree.find_all(exp.Join)) or len(read_from) != 1:
        problems.append(_TWO_TABLES)
    elif any(n.startswith(("bronze.", "landing.")) and n not in ctx.source_tables for n in tables):
        problems.append("reads a table that does not exist.")
    elif not tables <= ctx.source_tables | ctx.existing_models | ctx.existing_relations:
        # A model of the plan itself would only be compared with itself.
        problems.append("must read a bronze or landing table, or a silver or gold table that existed before this plan.")
    names = selected_names(sql)
    if names != ["value"]:
        problems.append("must return one column named value.")
    return problems


def _universal(text: str) -> str:
    """``text`` with the line endings it gets when the project is read back."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _expression_problem(expr: str) -> str | None:
    """Why ``expr`` may not be a metric's measure or filter, or an assertion.

    These run as the system inside a query the engine writes, so they may use
    the columns of their own model and nothing else: no subquery, no other
    table and no function that reads files or settings.
    """
    sql = f"SELECT {expr} FROM own_model"
    problem = is_read_only(sql)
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
            or reads.table_functions or any(mark in sql for mark in TEMPLATE_MARKS)):
        return "may only use the columns of its own model: no subquery and no other table"
    return None
