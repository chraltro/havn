"""Running a dashboard's saved widget queries with filters and parameters.

Shared by the dashboard editor routes, published dashboards and scheduled
reports. Every query goes through :mod:`havn.engine.governed_query`, so
masking (and any later governance pass) applies to the final SQL, filter
predicates included.

Filter and parameter values are always bound as named parameters
(``$f0``, ``$p_region``). Only filter *column names* reach the SQL text, and
those must be plain ASCII identifiers (``col`` or ``table.col``), quoted on
the way in.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import re
from functools import lru_cache
from typing import Any, Callable

import duckdb
import sqlglot
from sqlglot import exp

from havn.clock import stamp
from havn.engine.dashboards import placed, totals
from havn.engine.dashboards.widget import config_of
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, describe_governed_query, run_governed_query
from havn.engine.utils import number_in, quote_relation
from havn.engine.wizard.plans.parts import adds

logger = logging.getLogger("havn.engine.dashboards.queries")

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
PARAM_RE = re.compile(r"\$\{(\w+)\}")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?$")

# Filter types the dashboard filter bar offers (DashboardFilterBar.jsx).
#: What a list filter is set to for the rows without a value. The page has it as EMPTY in filters/words.ts.
EMPTY = "\u2205"
FILTER_TYPES = {"dropdown", "multi_select", "date_range", "text", "number_range", "toggle"}

MAX_FILTER_LIST = 1000
MAX_FILTER_TEXT = 500

DEFAULT_WIDGET_TIMEOUT_S = 30
WIDGET_ROW_CAP = 10_000


class FilterValueError(ValueError):
    """A filter or parameter value does not fit its declared type."""


def parse_json(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except (json.JSONDecodeError, TypeError):
        return val


_DASHBOARD = """
    SELECT id, name, description, layout, filters, settings,
           created_by, updated_by, created_at, updated_at, is_template
    FROM _havn.dashboards
"""
_WIDGETS = """
    SELECT id, widget_type, chart_type, title, sql_query, config,
           position, filters, cache_ttl, sort_order, created_at,
           source, source_ref, dashboard_id
    FROM _havn.dashboard_widgets
"""


def load_dashboard(conn: duckdb.DuckDBPyConnection, dashboard_id: str) -> dict | None:
    """Load a dashboard row and its widgets (saved SQL included)."""
    row = conn.execute(f"{_DASHBOARD} WHERE id = ?", [dashboard_id]).fetchone()
    if not row:
        return None
    widgets = conn.execute(f"{_WIDGETS} WHERE dashboard_id = ? ORDER BY sort_order, created_at", [dashboard_id])
    return _dashboard(row, [_widget(w) for w in widgets.fetchall()])


def load_all(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Every dashboard as :func:`load_dashboard` gives it, the first one made first. Templates are left out."""
    rows = conn.execute(f"{_DASHBOARD} WHERE is_template IS NOT TRUE ORDER BY created_at, id").fetchall()
    widgets: dict[str, list[dict]] = {}
    for w in conn.execute(f"{_WIDGETS} ORDER BY sort_order, created_at").fetchall():
        widgets.setdefault(w[13], []).append(_widget(w))
    return [_dashboard(row, widgets.get(row[0], [])) for row in rows]


def _widget(w: tuple) -> dict:
    return {
        "id": w[0],
        "widget_type": w[1],
        "chart_type": w[2],
        "title": w[3],
        "sql_query": w[4],
        "config": parse_json(w[5]) or {},
        "position": parse_json(w[6]) or {},
        "filters": parse_json(w[7]) or [],
        "cache_ttl": w[8] or 0,
        "sort_order": w[9],
        "created_at": w[10],
        "source": w[11] or "sql",
        "source_ref": w[12],
    }


def _dashboard(row: tuple, widgets: list[dict]) -> dict:
    return {
        "id": row[0],
        "name": row[1],
        "description": row[2] or "",
        "layout": parse_json(row[3]) or {},
        "filters": parse_json(row[4]) or [],
        "settings": parse_json(row[5]) or {},
        "created_by": row[6],
        "updated_by": row[7],
        "created_at": row[8],
        "updated_at": row[9],
        "is_template": row[10],
        "widgets": widgets,
    }


def runs_query(widget: dict) -> bool:
    """True for widgets that show data: an answer, a metric, or ``sql_query`` when that is SQL to run.

    Text widgets keep their markdown in ``sql_query`` as a fallback for
    ``config.content``; it is never executed.
    """
    if widget.get("widget_type") in ("text", "image", "divider"):
        return False
    return (widget.get("source") or "sql") != "sql" or bool((widget.get("sql_query") or "").strip())


def declared_filter_types(dashboard_filters: list | None) -> dict[str, str]:
    """Map each declared filter column to its filter type."""
    out: dict[str, str] = {}
    for f in dashboard_filters or []:
        if not isinstance(f, dict):
            continue
        col = f.get("column")
        if isinstance(col, str) and IDENT_RE.match(col):
            ftype = f.get("type") if f.get("type") in FILTER_TYPES else "dropdown"
            out[col] = ftype
    return out


def declared_parameters(settings: dict | None) -> dict[str, dict]:
    """Map each declared dashboard parameter name to its definition."""
    out: dict[str, dict] = {}
    for p in (settings or {}).get("parameters") or []:
        if isinstance(p, dict) and isinstance(p.get("name"), str) and re.match(r"^\w+$", p["name"]):
            out[p["name"]] = p
    return out


def _scalar(value: Any, what: str) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > MAX_FILTER_TEXT:
            raise FilterValueError(f"{what} is too long")
        return value
    raise FilterValueError(f"{what} must be a single value")


def _number(value: Any, what: str) -> float | int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise FilterValueError(f"{what} must be a number")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return float(value) if any(c in value for c in ".eE") else int(value)
        except ValueError:
            pass
    raise FilterValueError(f"{what} must be a number")


def _date(value: Any, what: str) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, str) and ISO_DATE_RE.match(value.strip()):
        return value.strip()
    raise FilterValueError(f"{what} must be a date (YYYY-MM-DD)")


def normalize_filter_value(ftype: str, value: Any, column: str = "filter") -> Any:
    """Validate a filter value against its declared type and return it normalised.

    Returns ``None`` when the filter is effectively unset.
    """
    what = f"Filter '{column}'"
    if value is None or value == "":
        return None
    if ftype == "multi_select":
        if not isinstance(value, list):
            value = [value]
        if len(value) > MAX_FILTER_LIST:
            raise FilterValueError(f"{what} has too many values")
        vals = [_scalar(v, what) for v in value]
        return vals or None
    if value == EMPTY:
        return value
    if ftype == "date_range":
        if not isinstance(value, dict):
            raise FilterValueError(f"{what} must be a date range")
        frm, to = _date(value.get("from"), what), _date(value.get("to"), what)
        if frm is None and to is None:
            return None
        return {"from": frm, "to": to}
    if ftype == "number_range":
        if not isinstance(value, dict):
            raise FilterValueError(f"{what} must be a number range")
        lo, hi = _number(value.get("min"), what), _number(value.get("max"), what)
        if lo is None and hi is None:
            return None
        return {"min": lo, "max": hi}
    if ftype == "toggle":
        if value is True or value == "true":
            return True
        if value is False or value == "false":
            return None
        raise FilterValueError(f"{what} must be on or off")
    if ftype == "text":
        if not isinstance(value, str):
            value = str(_scalar(value, what))
        return _scalar(value, what)
    # dropdown and unknown types: one value
    return _scalar(value, what)


def infer_type(value: Any) -> str:
    if isinstance(value, list):
        return "multi_select"
    if isinstance(value, dict):
        if "from" in value or "to" in value:
            return "date_range"
        if "min" in value or "max" in value:
            return "number_range"
    if value is True:
        return "toggle"
    return "dropdown"


def quote_column(col: str) -> str:
    # Callers have already checked IDENT_RE, so no quote can appear inside.
    return quote_relation(col)


def or_empty(column: str, found: str | None, empty: bool) -> str | None:
    """``found``, and the rows without a value in ``column`` too when ``empty``: IN never finds them."""
    if not empty:
        return found
    return f"({found} OR {column} IS NULL)" if found else f"{column} IS NULL"


def kind_of(types: dict[str, str], column: str, value: Any) -> str:
    """How ``value`` of ``column`` is read: as the page's own filter on it, or as it looks when that is another kind.

    A column can have two filters, such as a list and a range, and only one of them is in ``types``. A switch has no
    word for the rows that are off, so those come as a list of one when their mark is pressed."""
    declared, looks = types.get(column), infer_type(value)
    ranges = ("date_range", "number_range")
    if not declared or looks == "multi_select" or (looks in ranges and declared not in ranges):
        return looks
    return "dropdown" if declared == "number_range" and isinstance(value, (int, float)) else declared


def _filter_condition(col: str, ftype: str, value: Any, idx: int, params: dict) -> str | None:
    qcol = quote_column(col)
    key = f"f{idx}"
    if ftype == "multi_select":
        names = []
        for j, v in enumerate(v for v in value if v != EMPTY):
            params[f"{key}_{j}"] = v
            names.append(f"${key}_{j}")
        return or_empty(qcol, f"{qcol} IN ({', '.join(names)})" if names else None, EMPTY in value)
    if value == EMPTY:
        return f"{qcol} IS NULL"
    if ftype in ("date_range", "number_range"):
        lo_key, hi_key = ("from", "to") if ftype == "date_range" else ("min", "max")
        parts = []
        if value.get(lo_key) is not None:
            params[f"{key}_lo"] = value[lo_key]
            parts.append(f"{qcol} >= ${key}_lo")
        if value.get(hi_key) is not None:
            params[f"{key}_hi"] = value[hi_key]
            if ftype == "date_range" and ISO_DATE_RE.match(str(value[hi_key])) and len(str(value[hi_key])) == 10:
                # A date "to" includes the whole day for timestamp columns.
                parts.append(f"{qcol} < CAST(${key}_hi AS DATE) + INTERVAL 1 DAY")
            else:
                parts.append(f"{qcol} <= ${key}_hi")
        return " AND ".join(parts) or None
    if ftype == "text":
        params[key] = value
        return f"CAST({qcol} AS VARCHAR) ILIKE '%' || ${key} || '%'"
    params[key] = value
    return f"{qcol} = ${key}"


def build_widget_sql(
    sql: str,
    filters: dict | None,
    parameters: dict | None,
    filter_types: dict[str, str] | None = None,
    around: frozenset[str] = frozenset(),
) -> tuple[str, dict]:
    """Return ``(sql, params)`` for a widget's saved SQL with filters applied.

    * ``${name}`` placeholders become ``$p_name`` bound to ``parameters[name]``
      (``NULL`` when the parameter is not supplied).
    * Each filter becomes a predicate on the outermost SELECT (so it filters
      before any GROUP BY there), or on a wrapping ``SELECT *`` when the
      query is not a plain SELECT. Columns must be identifiers; values are
      bound, never spliced.
    * A ``{{period}}`` that nobody has put dates in by now is all of time.
    * A filter in ``around`` is on a column the query itself makes, so it goes
      on a ``SELECT *`` around the whole query.

    Filters whose column is not an identifier are skipped. Values are
    validated against ``filter_types`` (declared on the dashboard) or, when
    a column is not declared, against the shape of the value.
    """
    filters = filters or {}
    parameters = parameters or {}
    filter_types = filter_types or {}
    params: dict[str, Any] = {}
    base = placed.filled(sql.strip().rstrip(";").strip())

    unresolved: list[str] = []

    def _param(m: re.Match) -> str:
        name = m.group(1)
        if name in parameters:
            params[f"p_{name}"] = _scalar(parameters[name], f"Parameter '{name}'")
            return f"$p_{name}"
        unresolved.append(name)
        return "NULL"

    base = PARAM_RE.sub(_param, base)
    if unresolved:
        logger.debug("Dashboard query had unresolved parameters: %s", unresolved)

    conditions: list[str] = []
    outside: list[str] = []
    for idx, (col, raw_value) in enumerate(filters.items()):
        if not isinstance(col, str) or not IDENT_RE.match(col):
            continue
        ftype = kind_of(filter_types, col, raw_value)
        value = normalize_filter_value(ftype, raw_value, col)
        if value is None:
            continue
        cond = _filter_condition(col, ftype, value, idx, params)
        if cond:
            (outside if col in around else conditions).append(cond)

    if conditions:
        base = _where(base, conditions)
    if outside:
        # Trailing newline so a final `-- comment` cannot swallow the wrapper.
        base = f"SELECT * FROM ({base}\n) AS _made WHERE {_all(outside)}"
    return base, params


def _all(conditions: list[str]) -> str:
    return " AND ".join(f"({c})" for c in conditions)


def _where(base: str, conditions: list[str]) -> str:
    """``base`` with ``conditions`` on its outermost SELECT."""
    predicate = _all(conditions)
    try:
        parsed = sqlglot.parse_one(base, read="duckdb")
        if isinstance(parsed, exp.Select):
            return parsed.where(predicate, dialect="duckdb", copy=True).sql(dialect="duckdb")
    except Exception:
        logger.debug("Could not parse widget SQL for filter injection; wrapping", exc_info=True)
    return f"SELECT * FROM ({base}\n) AS _w WHERE {predicate}"


def where_filters_fit(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    identity: QueryIdentity,
    filters: dict,
    parameters: dict | None = None,
    filter_types: dict[str, str] | None = None,
) -> tuple[frozenset[str], list[str]]:
    """``(around, left)``: the filters that only fit around the query, and those that do not fit at all.

    The query is described with each filter, as it would run for ``identity``, and is not run.
    Raises :class:`GovernedQueryError` for a filter that is refused.
    """
    around, left = set(), []
    for column, value in filters.items():
        for wrapped in (frozenset(), frozenset({column})):
            final, params = build_widget_sql(sql, {column: value}, parameters, filter_types, wrapped)
            try:
                describe_governed_query(conn, final, identity, params=params or None)
            except GovernedQueryError as e:
                if not e.does_not_fit:
                    raise  # a column this person may not search in is refused, and not passed over
                continue
            around |= wrapped
            break
        else:
            left.append(column)
    return frozenset(around), left


@lru_cache(maxsize=512)
def _sums(sql: str) -> tuple[bool, ...]:
    """For each column of ``sql``, whether its rows are parts of one sum, so that a row can be said as a share of it."""
    try:
        tree = sqlglot.parse_one(placed.marked(sql), read="duckdb")
    except sqlglot.errors.SqlglotError:
        return ()
    if not isinstance(tree, exp.Select) or tree.is_star or any(tree.args.get(k) for k in ("limit", "offset", "having", "qualify")):
        return ()
    group = tree.args.get("group")
    if group is None or any(group.args.get(k) for k in ("rollup", "cube", "grouping_sets")):
        return ()
    return tuple(adds(e.unalias()) for e in tree.expressions)


def run_widget_query(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    identity: QueryIdentity,
    *,
    filters: dict | None = None,
    parameters: dict | None = None,
    filter_types: dict[str, str] | None = None,
    timeout_s: float | None = None,
    row_cap: int = WIDGET_ROW_CAP,
    around: frozenset[str] = frozenset(),
    table: dict | None = None,
    narrow: Callable[[str], str] | None = None,
) -> dict:
    """Run one widget's saved SQL through the governed read path.

    Returns ``{columns, column_types, rows, row_count, truncated, adds}``; ``adds`` names the columns whose rows are
    parts of one sum. With ``table``, the settings of a table with a line of totals, also what :func:`totals.line` gives.
    ``narrow`` rewrites the query before it runs, for the rows a relation leaves.
    Raises :class:`~havn.engine.governed_query.GovernedQueryError` or
    :class:`FilterValueError`.
    """
    if not sql or not sql.strip():
        return {"columns": [], "column_types": [], "rows": [], "row_count": 0, "truncated": False}
    final_sql, params = build_widget_sql(sql, filters, parameters, filter_types, around)
    final_sql = narrow(final_sql) if narrow else final_sql

    def read(text: str, cap: int = row_cap) -> dict:
        return run_governed_query(
            conn,
            text,
            identity,
            params=params or None,
            timeout_s=timeout_s if timeout_s is not None else DEFAULT_WIDGET_TIMEOUT_S,
            row_cap=cap,
            task_label=f"widget:{identity.source}",
        )

    result = read(final_sql)
    sums = () if result["truncated"] else _sums(sql)
    return {
        "columns": result["columns"],
        "column_types": result["column_types"],
        "rows": result["rows"],
        "row_count": result["row_count"],
        "truncated": result["truncated"],
        "adds": [c for c, whole in zip(result["columns"], sums) if whole] if len(sums) == len(result["columns"]) else [],
        **({"masked": result["masked"]} if result.get("masked") else {}),
        **(totals.line(final_sql, result, table, lambda text: read(text, 1)) if table is not None and result["rows"] else {}),
    }


# ---------------------------------------------------------------------------
# The dashboard's period on a widget with SQL of its own
# ---------------------------------------------------------------------------


def period_column(widget: dict) -> str | None:
    """The column a widget's own SQL names for the dashboard's period (``config.periodColumn``, or the first that
    stands with ``{{period ...}}`` in the query), or None."""
    column = config_of(widget).get("periodColumn")
    own = column if isinstance(column, str) and IDENT_RE.match(column) else None
    return next(iter(placed.columns_in(widget.get("sql_query"), own) or []), own)


def _step_with_dates(sql: str, column: str) -> tuple[str, str]:
    """``(query, column)``: the step of ``sql`` that places the period, with the steps it can read; else ``sql`` as it is."""
    if placed.columns_in(sql) is None:
        return sql, column
    try:
        tree = sqlglot.parse_one(placed.marked(PARAM_RE.sub(r"$_\1", sql)), read="duckdb")
    except Exception:
        return sql, column
    mark = next((n for n in tree.find_all(exp.Anonymous) if n.name.upper() == "HAVN_PERIOD"), None)
    step = mark.find_ancestor(exp.Select) if mark else None
    if step is None:
        return sql, column
    named = (placed.columns_in(mark.sql(dialect="duckdb"), column) or [column])[0]
    out = step.copy()
    if step is not tree and tree.args.get("with_" if "with_" in tree.arg_types else "with") and not out.ctes:
        # A step may read the steps before it, and not itself or those after.
        for cte in tree.ctes:
            if cte.find(exp.Select) is step or any(n is step for n in cte.find_all(exp.Select)):
                break
            out = out.with_(cte.alias, as_=cte.this.copy(), dialect="duckdb")
    return re.sub(r"\$_(\w+)", r"${\1}", out.sql(dialect="duckdb")), named


def months_with_rows(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    column: str,
    identity: QueryIdentity,
    parameters: dict | None = None,
) -> list[_dt.date]:
    """The first day of each month ``column`` has a date in, among the rows the widget's query reads.

    The query keeps its tables, joins and conditions, and gives up what it
    selects, groups and sorts by. Nothing for a query that is not one plain
    SELECT: its date column is not known to be in reach. A step that says
    ``{{period}}`` itself is read in place of the whole.
    """
    sql, column = _step_with_dates(sql, column)
    base, params = build_widget_sql(sql, None, parameters)
    try:
        parsed = sqlglot.parse_one(base, read="duckdb")
    except Exception:
        logger.debug("Could not parse widget SQL for its months", exc_info=True)
        return []
    if not isinstance(parsed, exp.Select):
        return []
    for part in ("group", "having", "order", "limit", "offset", "qualify", "distinct"):
        parsed.set(part, None)
    parsed.set("expressions", [])
    quoted = quote_column(column)
    months = (parsed.select(f"DATE_TRUNC('month', {quoted}) AS month", dialect="duckdb")
              .where(f"{quoted} IS NOT NULL", dialect="duckdb").distinct().sql(dialect="duckdb"))
    got = run_governed_query(conn, months, identity, params=params or None, timeout_s=DEFAULT_WIDGET_TIMEOUT_S,
                             row_cap=WIDGET_ROW_CAP, task_label=f"widget:{identity.source}")
    out = []
    for (value,) in got["rows"]:
        if isinstance(value, _dt.datetime):
            value = value.date()
        elif isinstance(value, str):
            try:
                value = _dt.date.fromisoformat(value[:10])
            except ValueError:
                continue
        if isinstance(value, _dt.date):
            out.append(value)
    return sorted(out)


# ---------------------------------------------------------------------------
# Freshness and KPI helpers
# ---------------------------------------------------------------------------


def widget_table_refs(sql: str) -> list[str]:
    """Schema-qualified tables a widget's SQL reads (lowercased)."""
    if not sql:
        return []
    try:
        from havn.engine.sql_analysis import extract_table_refs

        return [r.lower() for r in extract_table_refs(PARAM_RE.sub("NULL", placed.marked(sql)))]
    except Exception:
        return []


def dashboard_freshness(conn: duckdb.DuckDBPyConnection, widgets: list[dict], refs: set[str] | None = None) -> dict:
    """Last build time of the models the dashboard's widgets read.

    ``refs`` are those models when the caller knows them; otherwise they are
    read from the widgets' own SQL.

    Returns ``{"as_of": <oldest last build>, "newest": ..., "models": [{name,
    last_built_at}], "unknown": [tables with no build record]}``. ``as_of`` is
    the oldest build, because the dashboard is only as fresh as its stalest
    input.
    """
    if refs is None:
        refs = set()
        for w in widgets:
            if runs_query(w):
                refs.update(widget_table_refs(w.get("sql_query") or ""))
    if not refs:
        return {"as_of": None, "newest": None, "models": [], "unknown": []}
    built: dict[str, Any] = {}
    try:
        placeholders = ", ".join("?" for _ in refs)
        for name, last_run in conn.execute(
            f"SELECT model_path, last_run_at FROM _havn.model_state WHERE model_path IN ({placeholders})",
            sorted(refs),
        ).fetchall():
            built[name] = last_run
    except duckdb.Error:
        logger.debug("model_state lookup failed", exc_info=True)
    models = [
        {"name": name, "last_built_at": _iso(built[name])}
        for name in sorted(built)
    ]
    times = [built[n] for n in built if built[n] is not None]
    return {
        "as_of": _iso(min(times)) if times else None,
        "newest": _iso(max(times)) if times else None,
        "models": models,
        "unknown": sorted(refs - set(built)),
    }


def _iso(value: Any) -> str | None:
    return stamp(value)


def kpi_value(result: dict, column: str | None = None) -> tuple[str | None, Any]:
    """The headline value of a result: ``column`` (or the first numeric one) of row one."""
    columns = result.get("columns") or []
    rows = result.get("rows") or []
    if not columns or not rows:
        return None, None
    first = rows[0]
    if column and column in columns:
        return column, first[columns.index(column)]
    for i, v in enumerate(first):
        if number_in(v) is not None:
            return columns[i], v
    return columns[0], first[0]


def validate_viewer_inputs(
    dashboard: dict, filters: dict | None, parameters: dict | None
) -> tuple[dict, dict, dict[str, str]]:
    """Keep only the dashboard's declared filters and parameters, validated.

    Used where the caller is not trusted to pick columns: published links and
    scheduled reports. Returns ``(filters, parameters, filter_types)``.
    Parameters not supplied take their declared default. Raises
    :class:`FilterValueError` for an undeclared filter or parameter, or a
    value that does not fit its declared type.
    """
    types = declared_filter_types(dashboard.get("filters"))
    clean_filters: dict = {}
    for col, value in (filters or {}).items():
        if col not in types:
            raise FilterValueError(f"'{col}' is not a filter on this dashboard")
        v = normalize_filter_value(types[col], value, col)
        if v is not None:
            clean_filters[col] = v
    declared = declared_parameters(dashboard.get("settings"))
    for name in parameters or {}:
        if name not in declared:
            raise FilterValueError(f"'{name}' is not a parameter on this dashboard")
    clean_params: dict = {}
    for name, p in declared.items():
        value = (parameters or {}).get(name, p.get("default"))
        clean_params[name] = _scalar(value, f"Parameter '{name}'")
    return clean_filters, clean_params, types
