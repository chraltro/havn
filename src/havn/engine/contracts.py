"""Data contracts & assertions framework.

Discovers YAML contract files in the contracts/ directory, evaluates them
against the warehouse, and tracks historical pass/fail results. Contracts
are standalone data quality rules that complement inline ``-- assert:`` comments.

Contract YAML format::

    contracts:
      - name: orders_not_empty
        description: "Orders table must have data"
        model: gold.orders
        assertions:
          - row_count > 0
          - no_nulls(order_id)
          - unique(order_id)
          - accepted_values(status, ['pending', 'shipped', 'delivered'])
          - "total_amount >= 0"
          - "row_count > {previous * 0.9}"
          - "freshness < 24h"

      - name: customers_fresh
        description: "Customers must be loaded within 24h"
        model: silver.customers
        severity: warn
        notify: [slack, log]
        escalate_after: 3
        assertions:
          - row_count > 0

A contract may also declare the shape of the model it guards::

      - name: orders_shape
        model: gold.orders
        strict: true          # an undeclared column is an error
        on_widen: warn        # warn (default) | error | ignore
        columns:
          - name: order_id
            type: BIGINT
            nullable: false
            description: "Surrogate key"
          - name: total_amount
            type: DOUBLE

Column declarations are checked against the schema the bind pass infers,
before anything is built, and again against the live table afterwards. See
:func:`check_contract_schema`.
"""

from __future__ import annotations

from havn.clock import stamp
from havn.textio import read_project_text

import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import yaml

from havn.engine.database import ensure_meta_table, log_run
from havn.engine.utils import validate_identifier

logger = logging.getLogger("havn.contracts")

# Regex for {previous}, {previous * N}, {previous + N}, {previous - N}
_PREVIOUS_RE = re.compile(
    r"\{previous\s*(?:([*/+\-])\s*([0-9]+(?:\.[0-9]+)?))?\}"
)

# Regex for freshness assertions: freshness < 24h, freshness < 7d
_FRESHNESS_RE = re.compile(
    r"freshness\s*(<=|>=|<|>)\s*(\d+(?:\.\d+)?)\s*(h|d|m|s)"
)


ON_WIDEN_POLICIES = ("warn", "error", "ignore")

# A column may not be declared with one of these; every one of them turns a
# DESCRIBE into something other than a plain column list.
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# The shape a DuckDB type name can take: MAP(VARCHAR, INTEGER), DECIMAL(10,2),
# STRUCT(a INTEGER), INTEGER[]. Deliberately no quotes, semicolons or dashes:
# the type text goes into a DESCRIBE unquoted, because there is no other way
# to say DECIMAL(10,2), so crafted YAML must not reach the parser.
_TYPE_TEXT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_ ,()\[\]]*")


@dataclass
class ContractColumn:
    """One column a contract promises the model will have."""

    name: str
    type: str
    nullable: bool | None = None  # None: the contract says nothing about nulls
    description: str = ""


@dataclass
class Contract:
    """A single data contract definition."""

    name: str
    model: str  # e.g. "gold.orders"
    assertions: list[str] = field(default_factory=list)
    description: str = ""
    severity: str = "error"  # "error" or "warn"
    path: Path | None = None  # source file
    notify: list[str] = field(default_factory=list)  # ["slack", "webhook", "log"]
    escalate_after: int = 0  # consecutive failures before severity upgrades
    columns: list[ContractColumn] = field(default_factory=list)
    strict: bool = False  # a column the contract does not declare is an error
    on_widen: str = "warn"  # "warn" | "error" | "ignore"
    errors: list[str] = field(default_factory=list)
    """Problems with the declaration itself, collected rather than raised.

    A contract file with one malformed column still loads, and its good
    columns are still checked. The messages surface in ``havn contracts``,
    ``GET /api/contracts`` and the validation report, so the author sees
    them without a broken file taking the whole run down.
    """

    def __post_init__(self) -> None:
        # Model names are lowercase (DuckDB identifiers are case-insensitive
        # and discovery lowercases them), so `model: silver.Customers` must
        # name the same model and find its state and profile rows.
        if isinstance(self.model, str):
            self.model = self.model.strip().lower()


@dataclass
class ContractSchemaFinding:
    """One difference between a contract's declared columns and the real ones."""

    contract_name: str
    model: str
    column: str
    kind: str
    """``missing_column``, ``extra_column``, ``type_widened``,
    ``type_narrowed``, ``type_changed`` or ``not_null_violated``."""

    severity: str  # "error" | "warning" | "info"
    message: str
    declared: str = ""
    actual: str = ""


@dataclass
class ContractResult:
    """Result of evaluating a single contract."""

    contract_name: str
    model: str
    passed: bool
    severity: str
    results: list[dict]  # [{expression, passed, detail}]
    duration_ms: int = 0
    error: str | None = None
    consecutive_failures: int = 0
    schema_findings: list[ContractSchemaFinding] = field(default_factory=list)
    """Column-contract differences, checked against the live table.

    The same check runs at validate time against the bind pass, before
    anything is built. It is repeated here so the post-build report is
    complete on its own, whether or not a validate ran.
    """

    @property
    def only_warns(self) -> bool:
        """Failed, but with ``severity: warn``: reported, and no reason to fail a command.

        ``severity`` is the effective one, so a contract that has escalated
        does not count here.
        """
        return not self.passed and self.severity == "warn"


class _TypeChecker:
    """Answers "is this a DuckDB type name?" the only way that is reliable.

    ``DESCRIBE SELECT CAST(NULL AS <type>)`` on a throwaway in-memory
    connection makes DuckDB itself parse the type. A hand-written list of type
    names would be wrong within one release, and would reject perfectly good
    nested types like ``STRUCT(a INTEGER, b VARCHAR[])``.

    The connection is opened on the first declared column and never if no
    contract declares any. Results are cached per type string, because a
    project tends to use the same dozen types everywhere.
    """

    def __init__(self) -> None:
        self._conn: duckdb.DuckDBPyConnection | None = None
        self._cache: dict[str, str] = {}
        self._broken = False

    def resolve(self, type_text: str) -> tuple[str | None, str]:
        """``(canonical_type, "")`` for a good type, ``(None, reason)`` for a bad one."""
        text = (type_text or "").strip()
        if not text:
            return None, "type is required"
        if not _TYPE_TEXT_RE.fullmatch(text):
            return None, "not a type name"
        if text in self._cache:
            return self._cache[text], ""
        if self._broken:
            # No connection to ask: accept the text as written rather than
            # reject a type that is probably fine.
            return text, ""
        if self._conn is None:
            try:
                self._conn = duckdb.connect(":memory:")
            except Exception as e:  # pragma: no cover - only under resource limits
                logger.debug("Contract type checking unavailable: %s", e)
                self._broken = True
                return text, ""
        try:
            rows = self._conn.execute(
                f"DESCRIBE SELECT CAST(NULL AS {text}) AS c"
            ).fetchall()
        except Exception as e:
            return None, _first_line(str(e))
        canonical = str(rows[0][1]) if rows else text
        self._cache[text] = canonical
        return canonical, ""

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None


def _first_line(text: str) -> str:
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped:
            return stripped
    return text


def _parse_columns(
    raw: object,
    contract_name: str,
    checker: _TypeChecker,
) -> tuple[list[ContractColumn], list[str]]:
    """Read a ``columns:`` block, collecting every problem instead of raising.

    A bad entry is dropped and reported; the rest of the block still loads, so
    one typo does not silently disable the whole contract's schema check.
    """
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], [f"contract '{contract_name}': columns: must be a list"]

    columns: list[ContractColumn] = []
    errors: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        where = f"contract '{contract_name}', column {index + 1}"
        if not isinstance(entry, dict):
            errors.append(f"{where}: each column must be a mapping with a name and a type")
            continue
        name = str(entry.get("name", "") or "").strip()
        if not name:
            errors.append(f"{where}: name is required")
            continue
        if not _IDENTIFIER_RE.match(name):
            errors.append(
                f"{where}: '{name}' is not a valid column name. Names must be "
                "letters, digits and underscores, and must not start with a digit."
            )
            continue
        if name.lower() in seen:
            errors.append(f"{where}: duplicate column '{name}'")
            continue
        seen.add(name.lower())

        canonical, reason = checker.resolve(str(entry.get("type", "") or ""))
        if canonical is None:
            errors.append(
                f"contract '{contract_name}', column '{name}': "
                f"'{entry.get('type')}' is not a DuckDB type ({reason})"
            )
            continue

        nullable = entry.get("nullable")
        if nullable is not None and not isinstance(nullable, bool):
            errors.append(
                f"contract '{contract_name}', column '{name}': "
                "nullable must be true or false"
            )
            nullable = None

        columns.append(ContractColumn(
            name=name,
            type=canonical,
            nullable=nullable,
            description=str(entry.get("description", "") or ""),
        ))
    return columns, errors


def discover_contracts(contracts_dir: Path) -> list[Contract]:
    """Discover all contract YAML files in the contracts/ directory.

    Each .yml file can contain a ``contracts:`` list with one or more
    contract definitions. A contract may declare ``columns:``, ``strict:``
    and ``on_widen:``; problems with those land in ``Contract.errors``
    rather than raising, so a project with one bad declaration still runs
    every other contract.
    """
    contracts: list[Contract] = []
    if not contracts_dir.exists():
        return contracts

    checker = _TypeChecker()
    try:
        for yml_file in sorted(contracts_dir.glob("*.yml")):
            try:
                raw = yaml.safe_load(read_project_text(yml_file)) or {}
                for c_raw in raw.get("contracts", []):
                    name = c_raw.get("name", yml_file.stem)
                    columns, errors = _parse_columns(
                        c_raw.get("columns"), name, checker
                    )
                    on_widen = str(c_raw.get("on_widen", "warn") or "warn").lower()
                    if on_widen not in ON_WIDEN_POLICIES:
                        errors.append(
                            f"contract '{name}': unknown on_widen '{on_widen}'. "
                            f"Supported: {', '.join(ON_WIDEN_POLICIES)}."
                        )
                        on_widen = "warn"
                    if not c_raw.get("model"):
                        errors.append(f"contract '{name}' names no model")
                    for message in errors:
                        logger.warning("%s: %s", yml_file, message)
                    contracts.append(Contract(
                        name=name,
                        model=c_raw.get("model") or "",
                        assertions=c_raw.get("assertions", []),
                        description=c_raw.get("description", ""),
                        severity=c_raw.get("severity", "error"),
                        path=yml_file,
                        notify=c_raw.get("notify", []),
                        escalate_after=int(c_raw.get("escalate_after", 0)),
                        columns=columns,
                        strict=bool(c_raw.get("strict", False)),
                        on_widen=on_widen,
                        errors=errors,
                    ))
            except Exception as e:
                # A contract that fails, rather than one that is not there: a typo in
                # the file must not switch off the checks in it.
                problem = " ".join(str(e).split())
                logger.warning("Failed to parse contract file %s: %s", yml_file, problem)
                contracts.append(Contract(
                    name=yml_file.stem, model="", assertions=[], path=yml_file,
                    errors=[f"contracts/{yml_file.name} cannot be read, so its checks do not run: {problem}"],
                ))
    finally:
        checker.close()

    return contracts


# ---------------------------------------------------------------------------
# Column contracts
# ---------------------------------------------------------------------------


def _base_type(type_text: str) -> str:
    """A type name with its parameters stripped, ``DECIMAL(38,1)`` to ``DECIMAL``.

    List suffixes survive, because ``VARCHAR[]`` really is a different thing
    from ``VARCHAR`` and must not be classified as a harmless widening.
    """
    text = re.sub(r"\s+", " ", (type_text or "").strip().upper())
    suffix = ""
    while text.endswith("[]"):
        text = text[:-2].strip()
        suffix += "[]"
    head = text.split("(", 1)[0].strip()
    return (head or text) + suffix


def classify_type_change(declared: str, actual: str) -> str:
    """``match``, ``type_widened``, ``type_narrowed`` or ``type_changed``.

    Reuses the type groups the sentinel already classifies source-schema
    changes with, so a contract and a source-schema alert say the same thing
    about the same change. Parameters are stripped first, which is what makes
    ``DOUBLE`` to ``DECIMAL(38,1)`` -- the shape a ``SUM`` of a double takes
    once DuckDB has resolved it -- read as a widening rather than a break.
    """
    from havn.engine.sentinel import _TYPE_GROUPS, _TYPE_WIDTH

    if re.sub(r"\s+", "", (declared or "").upper()) == re.sub(
        r"\s+", "", (actual or "").upper()
    ):
        return "match"

    declared_base = _base_type(declared)
    actual_base = _base_type(actual)
    if declared_base == actual_base:
        # Same type, different parameters: DECIMAL(10,2) to DECIMAL(38,2).
        return "match"

    declared_group = _TYPE_GROUPS.get(declared_base, declared_base)
    actual_group = _TYPE_GROUPS.get(actual_base, actual_base)
    if declared_group != actual_group:
        return "type_changed"

    declared_width = _TYPE_WIDTH.get(declared_base)
    actual_width = _TYPE_WIDTH.get(actual_base)
    if declared_width is None or actual_width is None:
        return "type_changed"
    if actual_width > declared_width:
        return "type_widened"
    if actual_width < declared_width:
        return "type_narrowed"
    return "match"


def check_contract_schema(
    contract: Contract,
    inferred: list[tuple[str, str]],
    *,
    nullability: dict[str, bool] | None = None,
) -> list[ContractSchemaFinding]:
    """Compare a contract's declared columns to a model's real ones.

    ``inferred`` is ``[(column, type), ...]``, from the bind pass before the
    build, from ``_havn.model_columns`` for a model the bind pass did not
    cover, or from a live ``DESCRIBE`` afterwards. All three are the same
    shape on purpose: the check does not care which one it got, so the
    pre-build and post-build reports cannot disagree.

    Severities:

    - missing column: error. The contract promised it and it is not there.
    - extra column: error when ``strict``, otherwise informational. A
      contract that declares three of a model's twenty columns is a normal
      way to use this.
    - widening (``INTEGER`` to ``BIGINT``, ``DOUBLE`` to ``DECIMAL``):
      whatever ``on_widen`` says, warn by default. Nothing downstream
      breaks, but the author should know.
    - narrowing or a change of category: error.
    - nullability: error when the contract declares ``nullable: false`` and
      the column admits nulls. Only checked when ``nullability`` is given;
      a plain ``DESCRIBE`` of a CTAS-built table reports every column as
      nullable, so the caller decides whether its source is meaningful.

    Args:
        contract: The contract whose ``columns`` block to check.
        inferred: The model's real ``(column, type)`` pairs, in order.
        nullability: ``{column: admits_nulls}`` when the caller knows.

    Returns:
        One finding per difference, declared columns first in declaration
        order, then extra columns in the order the model has them.
    """
    if not contract.columns:
        return []

    findings: list[ContractSchemaFinding] = []
    actual_by_name = {str(name).lower(): str(ctype) for name, ctype in inferred}
    nulls_by_name = {k.lower(): v for k, v in (nullability or {}).items()}

    def add(column: str, kind: str, severity: str, message: str, **extra: str) -> None:
        findings.append(ContractSchemaFinding(
            contract_name=contract.name,
            model=contract.model,
            column=column,
            kind=kind,
            severity=severity,
            message=message,
            **extra,
        ))

    for declared in contract.columns:
        key = declared.name.lower()
        if key not in actual_by_name:
            add(
                declared.name,
                "missing_column",
                "error",
                f"{contract.model} does not have the declared column "
                f"'{declared.name}' ({declared.type})",
                declared=declared.type,
            )
            continue

        actual = actual_by_name[key]
        verdict = classify_type_change(declared.type, actual)
        if verdict == "type_widened":
            severity = {"warn": "warning", "error": "error", "ignore": ""}.get(
                contract.on_widen, "warning"
            )
            if severity:
                add(
                    declared.name,
                    "type_widened",
                    severity,
                    f"{contract.model}.{declared.name} widened from the declared "
                    f"{declared.type} to {actual}",
                    declared=declared.type,
                    actual=actual,
                )
        elif verdict == "type_narrowed":
            add(
                declared.name,
                "type_narrowed",
                "error",
                f"{contract.model}.{declared.name} narrowed from the declared "
                f"{declared.type} to {actual}",
                declared=declared.type,
                actual=actual,
            )
        elif verdict == "type_changed":
            add(
                declared.name,
                "type_changed",
                "error",
                f"{contract.model}.{declared.name} is {actual}, the contract "
                f"declares {declared.type}",
                declared=declared.type,
                actual=actual,
            )

        if declared.nullable is False and nulls_by_name.get(key) is True:
            add(
                declared.name,
                "not_null_violated",
                "error",
                f"{contract.model}.{declared.name} admits nulls, the contract "
                "declares nullable: false",
                declared=declared.type,
                actual=actual,
            )

    declared_names = {c.name.lower() for c in contract.columns}
    for name, ctype in inferred:
        if str(name).lower() in declared_names:
            continue
        if contract.strict:
            add(
                str(name),
                "extra_column",
                "error",
                f"{contract.model} has an undeclared column '{name}' ({ctype}) "
                "and the contract is strict",
                actual=str(ctype),
            )
        else:
            add(
                str(name),
                "extra_column",
                "info",
                f"{contract.model} has a column the contract does not declare: "
                f"'{name}' ({ctype})",
                actual=str(ctype),
            )
    return findings


def describe_with_nullability(
    conn: duckdb.DuckDBPyConnection,
    model: str,
    *,
    relation: str | None = None,
) -> tuple[list[tuple[str, str]], dict[str, bool]]:
    """``([(column, type)], {column: admits_nulls})`` for a built object.

    DuckDB's ``DESCRIBE`` carries a ``null`` column of ``YES``/``NO``, but a
    table built by ``CREATE TABLE AS`` -- which is every havn model -- reports
    ``YES`` for every column, whether or not the data has a null in it. An
    all-``YES`` answer therefore says nothing, and taking it at face value
    would fail every ``nullable: false`` declaration in every project.

    So the nullability map comes back empty unless at least one column
    reports ``NO``, which only happens when the object really does carry a
    NOT NULL constraint. Where DuckDB does not distinguish, the check is
    skipped rather than guessed.
    """
    parts = model.split(".")
    if len(parts) != 2:
        return [], {}
    try:
        validate_identifier(parts[0], "contract model schema")
        validate_identifier(parts[1], "contract model name")
        target = relation or f'"{parts[0]}"."{parts[1]}"'
        rows = conn.execute(f"DESCRIBE {target}").fetchall()
    except Exception as e:
        logger.debug("Could not describe %s for its contract: %s", model, e)
        return [], {}

    columns: list[tuple[str, str]] = []
    nullability: dict[str, bool] = {}
    for row in rows:
        name = str(row[0])
        columns.append((name, str(row[1])))
        flag = str(row[2]).strip().upper() if len(row) > 2 and row[2] is not None else ""
        if flag in ("YES", "NO"):
            nullability[name] = flag == "YES"
    if not any(value is False for value in nullability.values()):
        return columns, {}
    return columns, nullability


def _previous_profile(conn: duckdb.DuckDBPyConnection, model: str) -> tuple | None:
    """The profile of the build before the latest one, or None.

    ``model_profiles`` holds only the latest profile, which every build
    overwrites before contracts run, so reading it made ``{previous}`` the
    current count and relative thresholds could never fail. The append-only
    ``profile_history`` keeps every build: the newest row is the build being
    checked, the one before it is the baseline. A single history row means the
    model has been built once and has no baseline yet.

    Only when there is no history at all (a warehouse from before
    profile_history existed, or a hand-seeded profile) does the stored
    ``model_profiles`` row stand in as the baseline.
    """
    try:
        history = conn.execute(
            "SELECT row_count, null_percentages, distinct_counts "
            "FROM _havn.profile_history WHERE model_path = ? "
            # rowid breaks ties between two builds inside one clock tick.
            "ORDER BY profiled_at DESC, rowid DESC LIMIT 2",
            [model],
        ).fetchall()
    except Exception:
        history = []
    if history:
        return history[1] if len(history) > 1 else None
    try:
        return conn.execute(
            "SELECT row_count, null_percentages, distinct_counts "
            "FROM _havn.model_profiles WHERE model_path = ?",
            [model],
        ).fetchone()
    except Exception:
        return None


def _resolve_previous(
    conn: duckdb.DuckDBPyConnection,
    model: str,
    expr: str,
    metric: str = "row_count",
) -> tuple[str | None, str | None]:
    """Resolve {previous} placeholders in an expression.

    Returns (resolved_expression, warning_or_None). If no previous baseline
    exists, returns (None, warning_message).
    """
    matches = list(_PREVIOUS_RE.finditer(expr))
    if not matches:
        return expr, None

    row = _previous_profile(conn, model)

    if not row:
        return None, f"No baseline available yet for {model}"

    prev_value = row[0]  # row_count by default

    resolved = expr
    for m in reversed(matches):
        operator = m.group(1)
        operand = m.group(2)

        if operator and operand:
            operand_f = float(operand)
            if operator == "*":
                computed = prev_value * operand_f
            elif operator == "/":
                computed = prev_value / operand_f if operand_f != 0 else 0
            elif operator == "+":
                computed = prev_value + operand_f
            elif operator == "-":
                computed = prev_value - operand_f
            else:
                computed = prev_value
        else:
            computed = prev_value

        # Use integer if it's a whole number
        if computed == int(computed):
            replacement = str(int(computed))
        else:
            replacement = str(computed)

        resolved = resolved[:m.start()] + replacement + resolved[m.end():]

    return resolved, None


def _evaluate_freshness(
    conn: duckdb.DuckDBPyConnection,
    model: str,
    expr: str,
) -> tuple[bool, str]:
    """Evaluate a freshness assertion like 'freshness < 24h'.

    Returns (passed, detail_message).
    """
    m = _FRESHNESS_RE.match(expr.strip())
    if not m:
        return False, f"Invalid freshness expression: {expr}"

    operator = m.group(1)
    value = float(m.group(2))
    unit = m.group(3)

    # Convert to hours. `m` means minutes (industry standard), not months.
    # Use `d` for days.
    if unit == "d":
        threshold_hours = value * 24
    elif unit == "m":
        threshold_hours = value / 60.0
    elif unit == "s":
        threshold_hours = value / 3600.0
    else:
        threshold_hours = value

    # Get last run time from model_state
    try:
        row = conn.execute(
            "SELECT last_run_at FROM _havn.model_state WHERE model_path = ?",
            [model],
        ).fetchone()
    except Exception:
        row = None

    if not row or not row[0]:
        return False, f"Model {model} has never been built"

    last_run_at = row[0]
    hours_since = conn.execute(
        "SELECT EXTRACT(EPOCH FROM (current_timestamp - ?::TIMESTAMP)) / 3600.0",
        [last_run_at],
    ).fetchone()[0]

    # Evaluate comparison
    if operator == "<":
        passed = hours_since < threshold_hours
    elif operator == "<=":
        passed = hours_since <= threshold_hours
    elif operator == ">":
        passed = hours_since > threshold_hours
    elif operator == ">=":
        passed = hours_since >= threshold_hours
    else:
        passed = False

    hours_since_r = round(hours_since, 1)
    # Clean display: "6h" not "6.0h"
    threshold_display = f"{int(value)}{unit}" if value == int(value) else f"{value}{unit}"

    if passed:
        detail = f"Model last built {hours_since_r}h ago, within threshold of {threshold_display}"
    else:
        detail = f"Model last built {hours_since_r}h ago, threshold is {threshold_display}"

    return passed, detail


def _get_consecutive_failures(
    conn: duckdb.DuckDBPyConnection,
    contract_name: str,
) -> int:
    """Get the consecutive failure count for a contract."""
    try:
        row = conn.execute(
            """
            SELECT consecutive_failures
            FROM _havn.contract_results
            WHERE contract_name = ?
            ORDER BY checked_at DESC
            LIMIT 1
            """,
            [contract_name],
        ).fetchone()
        return row[0] if row and row[0] is not None else 0
    except Exception:
        return 0


def evaluate_contract(
    conn: duckdb.DuckDBPyConnection,
    contract: Contract,
    *,
    relation: str | None = None,
) -> ContractResult:
    """Evaluate a single contract against the warehouse.

    Uses the same assertion evaluation logic as inline ``-- assert:`` comments.
    Supports {previous} placeholders for relative thresholds, freshness
    assertions, severity levels, and escalation.

    ``relation`` points the checks at another object than the contract's
    model, e.g. ``"_havn_verify"."gold"."orders"`` for a change set built into
    a scratch database. Freshness assertions are skipped then: a scratch
    build was made a moment ago and says nothing about the real table.
    """
    from havn.engine.transform import SQLModel, _evaluate_assertion

    start = time.perf_counter()
    results: list[dict] = []
    all_passed = True

    # Check table exists
    parts = contract.model.split(".")
    if not contract.model and contract.errors:
        return ContractResult(
            contract_name=contract.name, model="", passed=False, severity=contract.severity, results=[],
            error="; ".join(contract.errors),
        )
    if len(parts) != 2:
        return ContractResult(
            contract_name=contract.name,
            model=contract.model,
            passed=False,
            severity=contract.severity,
            results=[],
            error=f"Invalid model name: {contract.model}",
        )

    schema, name = parts

    # Validate identifiers to prevent SQL injection via crafted YAML
    try:
        validate_identifier(schema, "contract model schema")
        validate_identifier(name, "contract model name")
    except ValueError as e:
        return ContractResult(
            contract_name=contract.name,
            model=contract.model,
            passed=False,
            severity=contract.severity,
            results=[],
            error=str(e),
        )

    if relation is not None:
        # A scratch build (verified change sets): the relation is a quoted
        # catalog-qualified name havn built itself, not the contract's model.
        try:
            conn.execute(f"SELECT 1 FROM {relation} LIMIT 0")
            exists = True
        except Exception:
            exists = False
    else:
        # Scoped to the current database: information_schema spans every
        # attached one, so under --defer a model only the defer target holds
        # looked present and the contract ran against the target's copy.
        exists = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_catalog = current_database() "
            "AND lower(table_schema) = lower(?) AND lower(table_name) = lower(?)",
            [schema, name],
        ).fetchone()[0] > 0

    if not exists:
        return ContractResult(
            contract_name=contract.name,
            model=contract.model,
            passed=False,
            severity=contract.severity,
            results=[],
            error=f"Table {contract.model} does not exist",
        )

    # Build a minimal SQLModel for assertion evaluation
    dummy_model = SQLModel(
        path=contract.path or Path("."),
        name=name,
        schema=schema,
        full_name=relation or contract.model,
        sql="",
        query="",
        materialized="table",
    )

    for expr in contract.assertions:
        try:
            # Check for freshness assertions
            if _FRESHNESS_RE.match(expr.strip()) and relation is not None:
                results.append({
                    "expression": expr,
                    "passed": True,
                    "detail": "Freshness is not checked against a scratch build",
                    "skipped": True,
                })
                continue
            if _FRESHNESS_RE.match(expr.strip()):
                passed, detail = _evaluate_freshness(conn, contract.model, expr)
                results.append({
                    "expression": expr,
                    "passed": passed,
                    "detail": detail,
                })
                if not passed:
                    all_passed = False
                continue

            # Resolve {previous} placeholders
            resolved_expr = expr
            if "{previous" in expr:
                resolved, warning = _resolve_previous(conn, contract.model, expr)
                if resolved is None:
                    # No baseline — skip with warning
                    results.append({
                        "expression": expr,
                        "passed": True,  # don't fail on missing baseline
                        "detail": warning or "No baseline available yet",
                        "skipped": True,
                    })
                    continue
                resolved_expr = resolved

            ar = _evaluate_assertion(conn, dummy_model, resolved_expr)
            detail = ar.detail
            # If we resolved a {previous} placeholder, include context
            if resolved_expr != expr:
                detail = f"{ar.detail} (resolved from: {expr})"
            results.append({
                "expression": expr,
                "passed": ar.passed,
                "detail": detail,
            })
            if not ar.passed:
                all_passed = False
        except Exception as e:
            results.append({
                "expression": expr,
                "passed": False,
                "detail": f"Error: {e}",
            })
            all_passed = False

    # Column declarations, checked against the built object. The same check
    # runs before the build against the bind pass; repeating it here keeps
    # the post-build report complete on its own.
    schema_findings: list[ContractSchemaFinding] = []
    for message in contract.errors:
        results.append({
            "expression": "columns:",
            "passed": False,
            "detail": message,
        })
        all_passed = False
    if contract.columns:
        columns, nullability = describe_with_nullability(
            conn, contract.model, relation=relation
        )
        schema_findings = check_contract_schema(
            contract, columns, nullability=nullability
        )
        for finding in schema_findings:
            if finding.severity == "info":
                continue
            results.append({
                "expression": f"column {finding.column} ({finding.kind})",
                "passed": finding.severity != "error",
                "detail": finding.message,
                # A widening passes but is not nothing. Surfaces that only
                # know pass and fail would otherwise print it as "pass".
                "severity": finding.severity,
            })
            if finding.severity == "error":
                all_passed = False

    duration_ms = int((time.perf_counter() - start) * 1000)

    # Determine consecutive failures and effective severity
    prev_consecutive = _get_consecutive_failures(conn, contract.name)
    if all_passed:
        consecutive_failures = 0
    else:
        consecutive_failures = prev_consecutive + 1

    # Escalation: upgrade severity from warn to error after N consecutive failures
    effective_severity = contract.severity
    if (
        contract.escalate_after > 0
        and contract.severity == "warn"
        and consecutive_failures >= contract.escalate_after
    ):
        effective_severity = "error"
        logger.warning(
            "Contract '%s' escalated from warn to error after %d consecutive failures",
            contract.name,
            consecutive_failures,
        )

    return ContractResult(
        contract_name=contract.name,
        model=contract.model,
        passed=all_passed,
        severity=effective_severity,
        results=results,
        duration_ms=duration_ms,
        consecutive_failures=consecutive_failures,
        schema_findings=schema_findings,
    )


def _send_contract_alerts(
    conn: duckdb.DuckDBPyConnection,
    contract: Contract,
    cr: ContractResult,
    alert_config: dict | None = None,
) -> None:
    """Send alerts for a failed contract based on notify channels.

    Only sends on severity='error' by default. If notify list is empty,
    no alerts are sent.
    """
    if cr.passed:
        return
    if not contract.notify:
        return
    # Only alert on error severity by default
    if cr.severity != "error":
        return

    try:
        from havn.engine.alerts import Alert, AlertConfig, send_alert

        failed_assertions = [r for r in cr.results if not r.get("passed")]
        assertion_list = ", ".join(r.get("expression", "?") for r in failed_assertions)

        alert = Alert(
            alert_type="assertion_failed",
            target=cr.model,
            message=(
                f"Contract '{cr.contract_name}' failed for `{cr.model}`: {assertion_list}"
                + (f" (consecutive failures: {cr.consecutive_failures})" if cr.consecutive_failures > 1 else "")
            ),
            details={
                "contract": cr.contract_name,
                "model": cr.model,
                "failed_assertions": len(failed_assertions),
                "consecutive_failures": cr.consecutive_failures,
                "severity": cr.severity,
            },
        )

        config = AlertConfig(
            slack_webhook_url=(alert_config or {}).get("slack_webhook_url"),
            webhook_url=(alert_config or {}).get("webhook_url"),
            channels=contract.notify,
        )

        send_alert(alert, config, conn)
    except Exception as e:
        logger.warning("Failed to send contract alert for %s: %s", contract.name, e)


def run_contracts(
    conn: duckdb.DuckDBPyConnection,
    contracts_dir: Path,
    targets: list[str] | None = None,
    alert_config: dict | None = None,
) -> list[ContractResult]:
    """Discover and run all contracts. Returns results for each contract.

    Args:
        conn: DuckDB connection.
        contracts_dir: Path to contracts/ directory.
        targets: Optional list of contract names or model names to filter.
        alert_config: Optional dict with slack_webhook_url/webhook_url for alerts.

    Returns:
        List of ContractResult for each evaluated contract.
    """
    ensure_meta_table(conn)
    _ensure_contracts_table(conn)

    contracts = discover_contracts(contracts_dir)
    if not contracts:
        return []

    # Filter if targets specified
    if targets:
        target_set = set(targets)
        contracts = [
            c for c in contracts
            if c.name in target_set or c.model in target_set
        ]

    results: list[ContractResult] = []
    for contract in contracts:
        cr = evaluate_contract(conn, contract)
        results.append(cr)

        # Save to metadata
        _save_contract_result(conn, cr)
        log_run(
            conn,
            "contract",
            f"{cr.contract_name}:{cr.model}",
            "success" if cr.passed else "failed",
            cr.duration_ms,
        )

        # Send alerts if configured
        _send_contract_alerts(conn, contract, cr, alert_config)

    return results


def get_contract_history(
    conn: duckdb.DuckDBPyConnection,
    limit: int = 100,
    model: str | None = None,
) -> list[dict]:
    """Get recent contract evaluation history.

    Args:
        conn: DuckDB connection.
        limit: Max results.
        model: Optional model name to filter history.
    """
    try:
        if model:
            rows = conn.execute(
                """
                SELECT contract_name, model, passed, severity, detail,
                       checked_at, consecutive_failures
                FROM _havn.contract_results
                WHERE model = ?
                ORDER BY checked_at DESC
                LIMIT ?
                """,
                [model, limit],
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT contract_name, model, passed, severity, detail,
                       checked_at, consecutive_failures
                FROM _havn.contract_results
                ORDER BY checked_at DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
        return [
            {
                "contract_name": r[0],
                "model": r[1],
                "passed": r[2],
                "severity": r[3],
                "detail": r[4],
                "checked_at": stamp(r[5]),
                "consecutive_failures": r[6] if r[6] is not None else 0,
            }
            for r in rows
        ]
    except Exception:
        return []


def get_contract_model_history(
    conn: duckdb.DuckDBPyConnection,
    model: str,
    limit: int = 50,
) -> list[dict]:
    """Get contract evaluation history for a specific model."""
    return get_contract_history(conn, limit=limit, model=model)


def _ensure_contracts_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Kept for compatibility; the table is defined in :mod:`havn.engine.migrations`."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def _save_contract_result(
    conn: duckdb.DuckDBPyConnection,
    cr: ContractResult,
) -> None:
    """Save a contract evaluation result to the metadata table."""
    import json
    conn.execute(
        """
        INSERT INTO _havn.contract_results
            (contract_name, model, passed, severity, detail, checked_at, consecutive_failures)
        VALUES (?, ?, ?, ?, ?::JSON, current_timestamp, ?)
        """,
        [cr.contract_name, cr.model, cr.passed, cr.severity,
         json.dumps(cr.results), cr.consecutive_failures],
    )
