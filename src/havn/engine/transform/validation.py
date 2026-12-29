"""Validation of a whole project: references, columns, bind errors, declared schemas."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import duckdb

from havn.engine.sql_analysis import commented_directives, fetch_column_catalog

from .config_checks import unbounded_incremental, validate_model_config
from .models import SQLModel, ValidationError

if TYPE_CHECKING:
    from sqlglot import exp

logger = logging.getLogger("havn.transform")


def _unqualified_candidates(
    col: exp.Column,
    col_name: str,
    parsed: exp.Expression,
    depends_on: list[str],
    column_catalog: dict[str, set[str]] | dict[str, list[str]],
) -> set[str]:
    """Upstream tables an unqualified ``col`` could have come from.

    Scoped to the SELECT the column is written in: the tables that SELECT
    reads directly. Only when the scope cannot be determined does this fall
    back to every dependency of the model, which is the broad check that
    used to run unconditionally and reported a CTE's own columns as
    ambiguous with unrelated siblings.
    """
    scope_tables = _enclosing_select_tables(col, parsed)
    if _merged_by_a_join(col, col_name):
        return set()
    candidates = scope_tables if scope_tables is not None else set(depends_on)
    return {
        dep for dep in candidates
        if dep in column_catalog and col_name in column_catalog[dep]
    }


def _merged_by_a_join(col: exp.Column, col_name: str) -> bool:
    """Whether a join of the SELECT ``col`` sits in makes one column of the two: ``USING (id)``, or a natural join."""
    from sqlglot import exp

    select = col.find_ancestor(exp.Select)
    joins = select.args.get("joins") or [] if select is not None else []
    return any((j.args.get("method") or "").upper() == "NATURAL" or col_name in {i.name.lower() for i in j.args.get("using") or []} for j in joins)


def _enclosing_select_tables(
    col: exp.Column, parsed: exp.Expression
) -> set[str] | None:
    """Real tables read directly by the SELECT that ``col`` sits in.

    Returns None when the column has no enclosing SELECT, or when that
    SELECT reads something this cannot resolve to a concrete table (a
    subquery or a CTE), since the columns then depend on that inner
    projection rather than on a table in the catalog.
    """
    from sqlglot import exp

    select = col.find_ancestor(exp.Select)
    if select is None:
        return None

    tables: set[str] = set()
    for source in list(select.find_all(exp.Table)):
        # Only sources of THIS select; a correlated subquery has its own.
        if source.find_ancestor(exp.Select) is not select:
            continue
        db_name, table_name = source.db or "", source.name or ""
        # No schema qualifier means a CTE reference or a bare table name.
        # Neither resolves against the catalog, so the scope is unknown and
        # the caller falls back to the broad check rather than guessing.
        if not db_name or not table_name:
            return None
        tables.add(f"{db_name}.{table_name}".lower())
    return tables or None


def validate_models(
    conn: duckdb.DuckDBPyConnection | None,
    models: list[SQLModel],
    known_tables: set[str] | None = None,
    source_columns: dict[str, set[str]] | None = None,
    landing_schemas: set[str] | None = None,
    deny_rules: list | None = None,
    *,
    bind: bool = False,
    project_dir=None,
    schema_drift: bool | None = None,
) -> list[ValidationError]:
    """Validate all models without executing them.

    Checks:
    - SQL parses correctly (sqlglot)
    - Referenced tables exist (in DAG, DuckDB catalog, sources.yml, or seeds)
    - Column references exist in upstream tables (when resolvable)
    - Ambiguous column references (column in multiple upstream tables without qualifier)
    - All depends_on references resolve to DAG models or existing catalog objects
    - Incremental models have a unique_key when using merge/delete+insert strategy
    - No model writes to a landing schema (would overwrite raw data)

    Args:
        conn: DuckDB connection for catalog lookups.
        models: List of SQL models to validate.
        known_tables: Additional known table names (e.g. from seeds, sources).
        source_columns: Column sets declared in sources.yml, keyed by table name.
        landing_schemas: Schema names reserved for raw/landing data.
        bind: Resolve every model through the DuckDB binder as well, which
            also enables the contract column check and the schema drift
            warning, both of which need an inferred schema.
        project_dir: Project root, used to find contracts and settings.
        schema_drift: Report a model whose output shape has moved since its
            last build. ``None`` reads ``validation.schema_drift`` from
            project.yml, where it is off by default.
    """
    from sqlglot import exp

    model_names = {m.full_name for m in models}
    errors: list[ValidationError] = []

    # Build catalog of known tables (existing in DuckDB + model names + extra)
    all_known_tables: set[str] = set(model_names)
    if known_tables:
        all_known_tables.update(t.lower() for t in known_tables)
    if conn:
        try:
            rows = conn.execute(
                "SELECT table_schema || '.' || table_name FROM information_schema.tables"
            ).fetchall()
            all_known_tables.update(r[0].lower() for r in rows)
        except Exception as e:
            logger.debug("Could not get table columns from catalog: %s", e)

    # Build column catalog: table -> set of columns
    column_catalog: dict[str, set[str]] = {}
    if source_columns:
        for table_name, cols in source_columns.items():
            column_catalog.setdefault(table_name.lower(), set()).update(
                c.lower() for c in cols
            )
    if conn:
        for table_fqn, cols in fetch_column_catalog(conn).items():
            column_catalog.setdefault(table_fqn, set()).update(
                c.lower() for c in cols
            )

    for model in models:
        if model.is_python:
            # What discovery read off the file: syntax, @model keys, the
            # function's parameters, dynamic ref() calls. The table and
            # dependency checks below (4-7) apply to it like any model; the
            # SQL-level ones in between do not.
            from .python_models import python_validation_errors

            errors.extend(python_validation_errors(model))
            continue

        for directive in commented_directives(model.sql):
            errors.append(ValidationError(
                model=model.full_name,
                severity="warning",
                message=f"`-- {directive}` is a comment and has no effect. Remove the `--` in front of {directive}.",
            ))

        # 1. Parse check. ``model.ast`` is the tree discovery already parsed.
        parsed = model.ast
        if parsed is None:
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=f"SQL parse error: {model.parse_error}",
            ))
            continue

        # CTEs look like exp.Table refs in the AST; collect their names so we
        # can skip catalog/column lookups against them.
        cte_names: set[str] = set()
        cte_columns: dict[str, set[str]] = {}
        for cte in parsed.find_all(exp.CTE):
            cte_alias = (cte.alias or "").lower()
            if not cte_alias:
                continue
            cte_names.add(cte_alias)
            cols: set[str] = set()
            inner = cte.this
            if isinstance(inner, exp.Select):
                star_seen = False
                for proj in inner.expressions:
                    if isinstance(proj, exp.Alias):
                        cols.add(proj.alias.lower())
                    elif isinstance(proj, exp.Column):
                        if proj.name == "*" or isinstance(proj.this, exp.Star):
                            star_seen = True
                        elif proj.name:
                            cols.add(proj.name.lower())
                    elif isinstance(proj, exp.Star):
                        star_seen = True
                # If the CTE selects *, we cannot enumerate its columns
                # statically — leave the column set empty (we'll skip
                # validation rather than flag false positives).
                if star_seen:
                    cols = set()
            cte_columns[cte_alias] = cols

        def _is_cte_ref(table: exp.Table) -> bool:
            return (table.name or "").lower() in cte_names and not (table.db or "")

        # 2. Check referenced tables exist
        for table in parsed.find_all(exp.Table):
            if _is_cte_ref(table):
                continue
            db_name = table.db or ""
            table_name = table.name or ""
            if db_name and table_name:
                fqn = f"{db_name}.{table_name}".lower()
                from havn.engine.sql_analysis import SKIP_SCHEMAS
                if fqn not in all_known_tables and db_name.lower() not in SKIP_SCHEMAS:
                    errors.append(ValidationError(
                        model=model.full_name,
                        severity="error",
                        message=f"Referenced table '{fqn}' does not exist",
                    ))

        # 3. Check column references
        # Column names already reported ambiguous for this model.
        ambiguous_reported: set[str] = set()
        # Build alias map for this model (excluding CTE references)
        alias_map: dict[str, str] = {}
        # Aliases that point to CTEs: e.g. `FROM flows f` -> {"f": "flows"}.
        cte_alias_map: dict[str, str] = {}
        for table in parsed.find_all(exp.Table):
            if _is_cte_ref(table):
                cte_name = (table.name or "").lower()
                cte_alias_map[cte_name] = cte_name
                alias = (table.alias or "").lower()
                if alias:
                    cte_alias_map[alias] = cte_name
                continue
            db_name = table.db or ""
            table_name = table.name or ""
            alias = table.alias or ""
            if db_name and table_name:
                fqn = f"{db_name}.{table_name}".lower()
                if alias:
                    alias_map[alias.lower()] = fqn
                alias_map[fqn] = fqn

        for col in parsed.find_all(exp.Column):
            col_name = col.name.lower() if col.name else ""
            table_ref = col.table.lower() if col.table else ""

            # Skip "*" tokens — sqlglot represents `b.*` as Column(name="*", table="b").
            if col_name == "*":
                continue

            if table_ref and col_name:
                # CTE-qualified (or aliased CTE-qualified) column.
                cte_target = cte_alias_map.get(table_ref)
                if cte_target:
                    cte_cols = cte_columns.get(cte_target, set())
                    # Only error if we have any CTE outputs recorded and the
                    # column genuinely isn't there. If we couldn't infer the
                    # CTE's columns (e.g. SELECT * inside the CTE), skip.
                    if cte_cols and col_name not in cte_cols:
                        errors.append(ValidationError(
                            model=model.full_name,
                            severity="error",
                            message=f"Column '{col_name}' not found in CTE '{cte_target}'",
                        ))
                    continue

                resolved_table = alias_map.get(table_ref, table_ref)
                if resolved_table in column_catalog:
                    if col_name not in column_catalog[resolved_table]:
                        errors.append(ValidationError(
                            model=model.full_name,
                            severity="error",
                            message=f"Column '{col_name}' not found in table '{resolved_table}'",
                        ))
            elif col_name and not table_ref:
                # Unqualified column — ambiguous only against the tables
                # readable where it is written, not against every upstream the
                # model happens to touch. A CTE that selects from one table
                # resolves its own columns unambiguously even when a sibling
                # CTE reads a table sharing the column name.
                found_in = sorted(_unqualified_candidates(
                    col, col_name, parsed, model.depends_on, column_catalog
                ))
                # One warning per column, not one per mention: the same name is
                # usually written several times in a model and repeating an
                # identical message buries the distinct ones.
                if len(found_in) > 1 and col_name not in ambiguous_reported:
                    ambiguous_reported.add(col_name)
                    errors.append(ValidationError(
                        model=model.full_name,
                        severity="warning",
                        message=f"Ambiguous column '{col_name}' found in multiple tables: {', '.join(found_in)}",
                    ))

    # --- Additional pre-build validations ---

    errors.extend(validate_model_config(models))

    # Default landing schemas if not provided
    _landing = {s.lower() for s in landing_schemas} if landing_schemas else {"landing"}

    for model in models:
        # 4. Check all depends_on references resolve
        for dep in model.depends_on:
            dep_lower = dep.lower()
            if dep_lower not in all_known_tables:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=f"Dependency '{dep}' not found in DAG or database catalog",
                ))

        # 5. Incremental models should have unique_key for merge/delete+insert
        if model.materialized == "incremental":
            if unbounded := unbounded_incremental(model):
                errors.append(ValidationError(model=model.full_name, severity="error", message=unbounded))
            elif (
                model.incremental_strategy in ("merge", "delete+insert")
                and not model.unique_key and not model.is_python and not model.cdc_op
            ):
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="warning",
                    message=(
                        f"Incremental model uses '{model.incremental_strategy}' strategy "
                        "but has no unique_key, so rows are added and never replaced. "
                        "A row its filter lets through twice is there twice."
                    ),
                ))

        # 6. Assertions need a table to query, and an ephemeral model never
        #    becomes one.
        if model.materialized == "ephemeral" and (model.assertions or model.grain):
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=(
                    "assertions cannot run on ephemeral models; move them to a "
                    "consumer. An ephemeral model is inlined into its consumers "
                    "as a CTE and never materialized, so there is nothing to "
                    "query after the build."
                ),
            ))

        # 7. Model must not write to a landing schema
        if model.schema.lower() in _landing:
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=(
                    f"Model writes to landing schema '{model.schema}' — "
                    "transforms must not overwrite raw data"
                ),
            ))

    # 8. Deny-list policies: refuse models in forbidden schemas that
    #    reference forbidden columns. Catches PII leaks at compile time.
    if deny_rules:
        from .deny import violated_rules

        for model in models:
            for rule in violated_rules(model, deny_rules):
                reason = f"  ({rule.reason})" if rule.reason else ""
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=(
                        f"Policy violation: column '{rule.column}' is forbidden "
                        f"in schema '{model.schema}'.{reason}"
                    ),
                ))

    # 8. Shadow bind pass: hand the SQL to the DuckDB binder.
    #
    # Everything above is name-level. The binder is what resolves types,
    # function signatures and columns on upstreams that were never built. It
    # needs a writable connection to attach its throwaway catalog, so it is
    # opt-in rather than on by default.
    if bind and conn is not None:
        errors.extend(
            _bind_errors(conn, models, project_dir, schema_drift=schema_drift)
        )

    return errors


def _bind_errors(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
    project_dir=None,
    *,
    schema_drift: bool | None = None,
) -> list[ValidationError]:
    """Run the shadow bind pass and render it as ``ValidationError`` rows.

    The bind pass produces an inferred schema per model as a side result, so
    two checks that need one ride along here: contract column declarations,
    and (when ``schema_drift`` is on) a model whose output shape has moved
    since its last build. ``schema_drift`` defaults to whatever
    ``validation.schema_drift`` says in project.yml.
    """
    from .bind import as_validation_message, bind_models

    errors: list[ValidationError] = []
    try:
        result = bind_models(conn, models, project_dir=project_dir)
    except Exception as e:  # pragma: no cover - defensive
        logger.debug("Bind pass failed: %s", e)
        return errors

    for warning in result.warnings:
        errors.append(ValidationError(
            model="",
            severity="warning",
            message=warning.message,
        ))
    for model_name, bind_errors in result.errors.items():
        for err in bind_errors:
            errors.append(ValidationError(
                model=model_name,
                severity="error",
                message=as_validation_message(err),
                line=err.line,
            ))

    errors.extend(_contract_schema_errors(conn, project_dir, result.schemas))

    if schema_drift is None:
        schema_drift = _schema_drift_enabled(project_dir)
    if schema_drift:
        errors.extend(_schema_drift_warnings(conn, models, result.schemas))
    return errors


def _schema_drift_enabled(project_dir) -> bool:
    """Whether ``validation.schema_drift: warn`` is set in project.yml."""
    if project_dir is None:
        return False
    try:
        from pathlib import Path

        from havn.config import load_project

        config = load_project(Path(project_dir))
    except Exception as e:  # pragma: no cover - a bad project.yml is reported elsewhere
        logger.debug("Could not read validation settings: %s", e)
        return False
    validation = getattr(config, "validation", None)
    return str(getattr(validation, "schema_drift", "off") or "off").lower() == "warn"


def _schema_drift_warnings(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
    schemas: dict[str, list[tuple[str, str]]],
) -> list[ValidationError]:
    """Report models whose output shape has moved since their last build.

    This is the contract check without a contract: the schema recorded at the
    last successful build is the baseline, and the bind pass says what the
    file would produce now. A column that vanished is a downstream break
    whether or not anybody wrote it down.

    Off by default. The equivalence rules have not been tuned on a real
    project yet, and a warning that fires on every model is a warning nobody
    reads.
    """
    from havn.engine.contracts import classify_type_change

    from .columns import load_model_columns

    warnings: list[ValidationError] = []
    for model in models:
        bound = schemas.get(model.full_name)
        if not bound:
            continue
        baseline = load_model_columns(conn, model.full_name)
        if not baseline:
            # Never built: there is nothing it could have drifted from.
            continue

        before = {c["name"].lower(): (c["name"], c["type"]) for c in baseline}
        after = {name.lower(): (name, ctype) for name, ctype in bound}

        added = [after[k][0] for k in after if k not in before]
        removed = [before[k][0] for k in before if k not in after]
        retyped = [
            f"{after[k][0]} {before[k][1]} -> {after[k][1]}"
            for k in after
            if k in before
            and classify_type_change(before[k][1], after[k][1]) != "match"
        ]
        if not (added or removed or retyped):
            continue

        parts: list[str] = []
        if added:
            parts.append(f"added {', '.join(added)}")
        if removed:
            parts.append(f"removed {', '.join(removed)}")
        if retyped:
            parts.append(f"retyped {', '.join(retyped)}")
        warnings.append(ValidationError(
            model=model.full_name,
            severity="warning",
            message=(
                f"output schema of {model.full_name} changes: {'; '.join(parts)}"
            ),
        ))
    return warnings


def _inferred_schema(
    conn: duckdb.DuckDBPyConnection,
    model: str,
    schemas: dict[str, list[tuple[str, str]]],
) -> list[tuple[str, str]]:
    """The best (column, type) list available for ``model`` before the build.

    The bind pass is the first choice: it reflects the file as it is written
    now, not the last build. A model outside the chain that was bound falls
    back to the schema recorded at its last build, which is at least real.
    Neither available means the shape is unknown and the caller must not
    invent a finding from it.
    """
    bound = schemas.get(model)
    if bound:
        return bound
    from .columns import load_model_columns

    return [(c["name"], c["type"]) for c in load_model_columns(conn, model)]


def _contract_schema_errors(
    conn: duckdb.DuckDBPyConnection,
    project_dir,
    schemas: dict[str, list[tuple[str, str]]],
) -> list[ValidationError]:
    """Check every contract's declared columns against the inferred schema.

    This is the whole point of putting columns in a contract: a break is
    reported before the build, on a warehouse where the table may not exist
    at all, rather than after a model has already replaced good data with
    the wrong shape.
    """
    if project_dir is None:
        return []
    from pathlib import Path

    from havn.engine.contracts import check_contract_schema, discover_contracts

    contracts_dir = Path(project_dir) / "contracts"
    if not contracts_dir.exists():
        return []
    try:
        contracts = discover_contracts(contracts_dir)
    except Exception as e:  # pragma: no cover - defensive
        logger.debug("Could not read contracts for validation: %s", e)
        return []

    errors: list[ValidationError] = []
    for contract in contracts:
        for message in contract.errors:
            errors.append(ValidationError(
                model=contract.model,
                severity="error",
                message=message,
            ))
        if not contract.columns:
            continue
        inferred = _inferred_schema(conn, contract.model, schemas)
        if not inferred:
            # Never bound, never built: the shape is unknown, and a guess
            # here would be a false break on a fresh checkout.
            continue
        for finding in check_contract_schema(contract, inferred):
            if finding.severity == "info":
                # An undeclared column on a non-strict contract is the normal
                # way to cover three columns of twenty. It belongs in the
                # contract report, not in every validate run.
                continue
            errors.append(ValidationError(
                model=contract.model,
                severity=finding.severity,
                message=f"contract '{contract.name}': {finding.message}",
            ))
    return errors
