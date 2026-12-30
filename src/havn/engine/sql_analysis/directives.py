"""The @directives at the top of a model file: patterns, accepted values, parsers."""

from __future__ import annotations

import logging
import re

logger = logging.getLogger("havn.sql_analysis")


# --- Config directive patterns ---
# Primary syntax: bare @decorators on their own lines, before the SQL.
#   @config materialized=table, schema=silver
#   @config(materialized=table, schema=silver)
#   @depends_on bronze.customers, bronze.orders
#
# Legacy syntax (still supported): SQL comments with "-- config:" etc.

# Two sub-patterns per directive:
# 1. Parenthesised: @config(...)  — content is inside parens
# 2. Space/colon:   @config ...   — content follows directly
CONFIG_PAREN = re.compile(r"^@config\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
CONFIG_SPACE = re.compile(r"^@config\s*:?\s+(.+)$", re.MULTILINE)
_DEPENDS_PAREN = re.compile(r"^@depends_on\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_DEPENDS_SPACE = re.compile(r"^@depends_on\s*:?\s+(.+)$", re.MULTILINE)
_DESCRIPTION_PAREN = re.compile(r"^@description\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_DESCRIPTION_SPACE = re.compile(r"^@description\s*:?\s+(.+)$", re.MULTILINE)
_COL_PAREN = re.compile(r"^@col\s*\(\s*(\w+):\s*(.+?)\s*\)$", re.MULTILINE)
_COL_SPACE = re.compile(r"^@col\s*:?\s+(\w+):\s*(.+)$", re.MULTILINE)
_ASSERT_PAREN = re.compile(r"^@assert\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_ASSERT_SPACE = re.compile(r"^@assert\s*:?\s+(.+)$", re.MULTILINE)
_GRAIN_PAREN = re.compile(r"^@grain\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_GRAIN_SPACE = re.compile(r"^@grain\s*:?\s+(.+)$", re.MULTILINE)
_OWNER_PAREN = re.compile(r"^@owner\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_OWNER_SPACE = re.compile(r"^@owner\s*:?\s+(.+)$", re.MULTILINE)
_SOURCE_FRESHNESS_PAREN = re.compile(r"^@source_freshness\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_SOURCE_FRESHNESS_SPACE = re.compile(r"^@source_freshness\s*:?\s+(.+)$", re.MULTILINE)
_PII_PAREN = re.compile(r"^@pii\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_PII_SPACE = re.compile(r"^@pii\s*:?\s+(.+)$", re.MULTILINE)
_DECLASSIFY_PAREN = re.compile(r"^@declassify\s*\(\s*(.+?)\s*\)$", re.MULTILINE)
_DECLASSIFY_SPACE = re.compile(r"^@declassify\s*:?\s+(.+)$", re.MULTILINE)

# Combined for use in parse functions (try paren first, then space)
CONFIG_PATTERN = (CONFIG_PAREN, CONFIG_SPACE)
DEPENDS_PATTERN = (_DEPENDS_PAREN, _DEPENDS_SPACE)
DESCRIPTION_PATTERN = (_DESCRIPTION_PAREN, _DESCRIPTION_SPACE)
COL_PATTERN = (_COL_PAREN, _COL_SPACE)
ASSERT_PATTERN = (_ASSERT_PAREN, _ASSERT_SPACE)
GRAIN_PATTERN = (_GRAIN_PAREN, _GRAIN_SPACE)
OWNER_PATTERN = (_OWNER_PAREN, _OWNER_SPACE)
SOURCE_FRESHNESS_PATTERN = (_SOURCE_FRESHNESS_PAREN, _SOURCE_FRESHNESS_SPACE)
PII_PATTERN = (_PII_PAREN, _PII_SPACE)
DECLASSIFY_PATTERN = (_DECLASSIFY_PAREN, _DECLASSIFY_SPACE)

# Legacy "-- config:" syntax (still supported for backward compatibility)
LEGACY_CONFIG_PATTERN = re.compile(r"^--\s*config:\s*(.+)$", re.MULTILINE)
_LEGACY_DEPENDS_PATTERN = re.compile(r"^--\s*depends_on:\s*(.+)$", re.MULTILINE)
_LEGACY_DESCRIPTION_PATTERN = re.compile(r"^--\s*description:\s*(.+)$", re.MULTILINE)
_LEGACY_COL_PATTERN = re.compile(r"^--\s*col:\s*(\w+):\s*(.+)$", re.MULTILINE)
_LEGACY_ASSERT_PATTERN = re.compile(r"^--\s*assert:\s*(.+)$", re.MULTILINE)

META_PREFIXES = (
    "@config",
    "@depends_on",
    "@description",
    "@col",
    "@assert",
    "@grain",
    "@owner",
    "@source_freshness",
    "@pii",
    "@declassify",
    # Legacy
    "-- config:",
    "-- depends_on:",
    "-- description:",
    "-- col:",
    "-- assert:",
)


_COMMENTED = re.compile(r"^--[ \t]*(@(?:" + "|".join(p[1:] for p in META_PREFIXES if p.startswith("@")) + r"))\b",
                        re.MULTILINE)


def commented_directives(sql: str) -> list[str]:
    """The directives in ``sql`` that stand behind ``--``, and so do nothing: each once, as written."""
    return list(dict.fromkeys(_COMMENTED.findall(sql)))


def _search_patterns(patterns: tuple[re.Pattern, ...], sql: str) -> re.Match | None:
    """Try multiple patterns in order, returning the first match."""
    for p in patterns:
        m = p.search(sql)
        if m:
            return m
    return None


def _finditer_patterns(patterns: tuple[re.Pattern, ...], sql: str) -> list[re.Match]:
    """Collect all matches from multiple patterns."""
    matches = []
    for p in patterns:
        matches.extend(p.finditer(sql))
    return matches


# Every key `@config` understands, in one place so later work extends this
# set rather than adding another silently-ignored key. Discovery reads
# exactly these; `validate_models` reports anything else instead of letting
# a typo like `materialised=table` quietly build a view.
CONFIG_KEYS = frozenset({
    "schema",
    "materialized",
    "unique_key",
    "incremental_strategy",
    "incremental_filter",
    "partition_by",
    "watermark",
    "on_schema_change",
    "tags",
    # Snapshot (SCD2) keys. Named exactly as dbt names them so a migration is
    # a search and replace rather than a translation table.
    "strategy",
    "updated_at",
    "check_cols",
    "hard_deletes",
    # Microbatch keys, named exactly as dbt names them.
    "event_time",
    "batch_size",
    "begin",
    "lookback",
    # Live models (continuous refresh) and CDC apply.
    "live",
    "live_interval",
    "cdc_op",
    "cdc_seq",
    "cdc_deletes",
})

# How a CDC-applying model treats a delete event.
CDC_DELETE_POLICIES = frozenset({"hard", "soft"})

# Accepted values of `materialized`, checked at validation time rather than
# only when execution reaches "Unknown materialization".
MATERIALIZATIONS = frozenset(
    {"view", "table", "incremental", "ephemeral", "snapshot"}
)

# How a snapshot model decides that a source row changed.
SNAPSHOT_STRATEGIES = frozenset({"check", "timestamp"})

# What a snapshot model does with a key that vanished from its source.
HARD_DELETE_POLICIES = frozenset({"ignore", "invalidate", "new_record"})

# How an incremental model gets its rows into the target.
INCREMENTAL_STRATEGIES = frozenset(
    {"delete+insert", "merge", "append", "microbatch"}
)

# The window a microbatch model processes at a time. UTC boundaries.
BATCH_SIZES = frozenset({"hour", "day", "month", "year"})

# Accepted values of `on_schema_change`, the policy an incremental model
# applies when its query's columns no longer line up with the target table.
ON_SCHEMA_CHANGE_POLICIES = frozenset({
    "append_new_columns",
    "ignore",
    "fail",
    "sync_all_columns",
})


def parse_config(sql: str) -> dict[str, str]:
    """Parse config from SQL header.

    Primary syntax::

        @config materialized=table, schema=silver
        @config(materialized=table, schema=silver)

    Legacy syntax (still supported)::

        -- config: materialized=table, schema=silver
    """
    match = _search_patterns(CONFIG_PATTERN, sql) or LEGACY_CONFIG_PATTERN.search(sql)
    if not match:
        return {}
    return _split_config_pairs(match.group(1))


# A config value runs until the next ``, key=`` boundary (or the end of the
# header). Splitting naively on every comma truncates every setting whose value
# legitimately contains one -- a composite ``unique_key=customer_id, event_date``
# silently became ``customer_id``, which turns an incremental delete+insert into
# a destructive partial-key delete. Same for
# ``incremental_filter=WHERE x IN (1,2)``.
_CONFIG_PAIR_RE = re.compile(
    r"(\w+)\s*=\s*(.*?)\s*(?=,\s*\w+\s*=|$)",
    re.DOTALL,
)


def _split_config_pairs(body: str) -> dict[str, str]:
    """Parse a ``key=value, key=value`` config body, tolerating commas in values."""
    config: dict[str, str] = {}
    for key, value in _CONFIG_PAIR_RE.findall(body):
        config[key.strip()] = value.strip().rstrip(",").strip()
    return config


def parse_depends(sql: str) -> list[str]:
    """Parse dependencies from SQL header.

    Multiple @depends_on lines are merged in order, preserving the first
    occurrence of each table. Legacy ``-- depends_on:`` lines are appended
    after canonical ones.
    """
    deps: list[str] = []
    seen: set[str] = set()
    matches = _finditer_patterns(DEPENDS_PATTERN, sql) + list(
        _LEGACY_DEPENDS_PATTERN.finditer(sql)
    )
    for m in matches:
        for dep in m.group(1).split(","):
            # Lowercased to match model full names and auto-extracted refs:
            # ``@depends_on Silver.Z`` must order silver.z first.
            d = dep.strip().lower()
            if d and d not in seen:
                deps.append(d)
                seen.add(d)
    return deps


def parse_assertions(sql: str) -> list[str]:
    """Parse assertion expressions from SQL header.

    Primary syntax::

        @assert row_count > 0
        @assert(unique(id))

    Legacy syntax (still supported)::

        -- assert: row_count > 0
    """
    results = [m.group(1).strip() for m in _finditer_patterns(ASSERT_PATTERN, sql)]
    results.extend(m.group(1).strip() for m in _LEGACY_ASSERT_PATTERN.finditer(sql))
    return results


def parse_assertion_specs(sql: str) -> list[tuple[str, str]]:
    """Parse assertions with optional ``severity=warn|error`` qualifier.

    Returns a list of (expression, severity) tuples. Default severity is
    ``error`` (matches historical behavior — ``severity=`` was not
    parsed, but assertion failures already failed loudly).

    Examples::

        @assert row_count > 0
        @assert no_nulls(email), severity=warn
        @assert unique(id), severity=error
    """
    raw = parse_assertions(sql)
    out: list[tuple[str, str]] = []
    for expr in raw:
        severity = "error"
        # Trailing ", severity=..." segment is the only contract here. We
        # split on the LAST comma so commas inside the expression itself
        # (e.g. ``accepted_values(col, ['a', 'b'])``) are preserved.
        if "severity=" in expr:
            head, _, tail = expr.rpartition("severity=")
            head = head.rstrip().rstrip(",").rstrip()
            sev = tail.strip().rstrip(")").rstrip(",").strip().lower()
            if sev in ("warn", "warning", "error"):
                severity = "warn" if sev.startswith("warn") else "error"
                expr = head
            elif sev:
                # Unknown severity literal — warn but accept the
                # assertion at the default severity. Strip the qualifier
                # from the expression so it doesn't end up parsed as
                # SQL by ``evaluate_assertion``.
                logger.warning(
                    "Unrecognized severity %r on assertion %r; "
                    "defaulting to 'error'. Use severity=warn|error.",
                    sev, head,
                )
                expr = head
            else:
                # Empty severity= (e.g. trailing comma, blank value).
                # Strip the qualifier and use the default.
                logger.warning(
                    "Empty severity= qualifier on assertion %r; "
                    "defaulting to 'error'.", head,
                )
                expr = head
        out.append((expr.strip(), severity))
    return out


def parse_grain(sql: str) -> list[str]:
    """Parse grain columns from ``@grain`` directive.

    Returns list of column names (single or composite grain). Empty list
    if no @grain directive is present.

    Examples::

        @grain transaction_id
        @grain customer_id, reporting_month
    """
    match = _search_patterns(GRAIN_PATTERN, sql)
    if not match:
        return []
    return [c.strip() for c in match.group(1).split(",") if c.strip()]


def parse_owner(sql: str) -> str:
    """Parse owner label from ``@owner`` directive.

    Examples::

        @owner @data-platform-team
        @owner alice@example.com
    """
    match = _search_patterns(OWNER_PATTERN, sql)
    return match.group(1).strip() if match else ""


def parse_pii(sql: str) -> list[str]:
    """Columns a model classifies as PII, from ``@pii`` lines.

    ``@pii email, phone`` tags the model's own output columns. The tag
    follows column lineage downstream (see ``havn.engine.governance``).
    Several lines may be used; names are lowercased and deduplicated.
    """
    cols: list[str] = []
    seen: set[str] = set()
    for m in _finditer_patterns(PII_PATTERN, sql):
        for raw in m.group(1).split(","):
            name = raw.strip().strip('"').lower()
            if name and name not in seen:
                seen.add(name)
                cols.append(name)
    return cols


def parse_declassify(sql: str) -> dict[str, str]:
    """``@declassify`` lines: ``{column: reason}``.

    ``@declassify email_domain: only the domain is kept`` stops an inherited
    PII classification (and its masking) at this model's column.
    ``@declassify rows: aggregated per region`` stops inherited row policies
    at this model; the key ``"*rows"`` carries that reason. A column that is
    literally called ``rows`` is declassified with ``@declassify "rows"``.
    """
    out: dict[str, str] = {}
    for m in _finditer_patterns(DECLASSIFY_PATTERN, sql):
        body = m.group(1).strip()
        names, _, reason = body.partition(":")
        for raw in names.split(","):
            raw = raw.strip()
            if not raw:
                continue
            if raw.lower() == "rows":
                out["*rows"] = reason.strip()
            else:
                out[raw.strip('"').lower()] = reason.strip()
    return out


def parse_source_freshness(sql: str) -> list[dict]:
    """Parse source-freshness contracts from ``@source_freshness`` directives.

    Multiple lines allowed (one per source). Each yields a dict::

        {"table": "landing.transactions", "max_age_seconds": 86400,
         "on": "created_at", "severity": "error"}

    Syntax::

        @source_freshness landing.transactions, max_age=24h, on=created_at
        @source_freshness landing.customers, max_age=7d, on=loaded_at, severity=warn
    """
    matches = _finditer_patterns(SOURCE_FRESHNESS_PATTERN, sql)
    specs: list[dict] = []
    for m in matches:
        body = m.group(1).strip()
        # First token is the source table; remaining are key=value pairs.
        parts = [p.strip() for p in body.split(",") if p.strip()]
        if not parts:
            continue
        spec: dict = {
            "table": parts[0],
            "max_age_seconds": 86400,  # 24h default
            "on": None,
            "severity": "error",
        }
        for kv in parts[1:]:
            if "=" not in kv:
                continue
            key, value = (s.strip() for s in kv.split("=", 1))
            if key == "max_age":
                spec["max_age_seconds"] = parse_duration(value)
            elif key == "on":
                spec["on"] = value
            elif key == "severity":
                v = value.lower()
                spec["severity"] = "warn" if v.startswith("warn") else "error"
        specs.append(spec)
    return specs


def parse_duration(s: str) -> int:
    """Parse a duration string like ``24h``, ``7d``, ``30m``, ``45s`` into seconds.

    Bare integers are interpreted as seconds. Malformed inputs fall back
    to the 24h default and log a warning rather than crash, so a typo in
    one ``@source_freshness`` line doesn't take down the whole project's
    discovery pass.
    """
    s = s.strip().lower()
    if not s:
        return 86400  # 24h default
    try:
        if s[-1].isdigit():
            return int(s)
        n = int(s[:-1])
        unit = s[-1]
        if unit == "s":
            return n
        if unit == "m":
            return n * 60
        if unit == "h":
            return n * 3600
        if unit == "d":
            return n * 86400
    except ValueError:
        pass
    logger.warning(
        "Unrecognized duration %r in @source_freshness; falling back to 24h. "
        "Use s/m/h/d suffixes (e.g. 24h, 7d).", s,
    )
    return 86400


def parse_description(sql: str) -> str:
    """Parse description from SQL header.

    Primary syntax::

        @description Customer dimension table
        @description(Customer dimension table)

    Legacy syntax (still supported)::

        -- description: Customer dimension table
    """
    match = _search_patterns(DESCRIPTION_PATTERN, sql) or _LEGACY_DESCRIPTION_PATTERN.search(sql)
    return match.group(1).strip() if match else ""


def parse_column_docs(sql: str) -> dict[str, str]:
    """Parse column documentation from SQL header.

    Primary syntax::

        @col id: Primary key
        @col(id: Primary key)

    Legacy syntax (still supported)::

        -- col: id: Primary key
    """
    docs = {m.group(1): m.group(2).strip() for m in _finditer_patterns(COL_PATTERN, sql)}
    docs.update({m.group(1): m.group(2).strip() for m in _LEGACY_COL_PATTERN.finditer(sql)})
    return docs


def strip_config_comments(sql: str) -> str:
    """Blank out config/depends/description/col/assert lines, return the query.

    Directive lines are replaced by empty lines rather than deleted, and
    leading blanks are kept, so line N of the result is line N of the file.
    Directives are allowed anywhere (an ``@assert`` below the SQL is legal),
    so deleting them shifted every later line by a non-constant amount and
    nothing built on sqlglot or SQLFluff line numbers could point back at the
    right source line.

    Everything that consumes the result either wraps it in ``CREATE ... AS``,
    which tolerates leading blank lines, or strips it first.
    """
    query_lines = []
    for line in sql.split("\n"):
        stripped = line.strip()
        if any(stripped.startswith(prefix) for prefix in META_PREFIXES):
            query_lines.append("")
            continue
        query_lines.append(line)
    return "\n".join(query_lines)
