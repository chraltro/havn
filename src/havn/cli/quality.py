"""Data quality commands: check, freshness, profile, assertions, contracts."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from havn.cli.base import (
    app,
    console,
    exit_model_not_found,
    load_config,
    pick_models,
    resolve_project,
    warehouse_exists,
)
from havn.cli.through_server import through_server
from havn.clock import said, took
from havn.console import count


@app.command()
@through_server()
def check(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Models to check, with the same selectors as havn transform (default: all)")] = None,
    unit_tests: Annotated[bool, typer.Option("--unit-tests/--no-unit-tests", help="Also run model unit tests from tests/unit/")] = True,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Validate SQL models, run inline assertions, contracts, and unit tests.

    Checks that SQL parses correctly, referenced tables exist in the DAG,
    sources.yml, the DuckDB catalog, or seeds. Validates column references
    against upstream tables. Then runs inline -- assert: assertions and
    YAML contracts from contracts/ against live data, and finally the unit
    tests in tests/unit/ (skip them with --no-unit-tests). Reports all errors.
    """
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.seeds import discover_seeds
    from havn.engine.transform import discover_all_models, run_assertions, validate_models

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir, env)
    seeds_dir = project_dir / "seeds"
    models = discover_all_models(project_dir, config)
    if not models:
        console.print("[yellow]No SQL models found in transform/[/yellow]")
        return

    if targets and targets != ["all"]:
        models = pick_models(targets, models, config, project_dir)
        if not models:
            console.print("Nothing selected; nothing to check.")
            return

    # Gather known table names from seeds and sources
    known_tables: set[str] = set()
    seeds = discover_seeds(seeds_dir)
    for s in seeds:
        known_tables.add(s["full_name"])
    for src in config.sources:
        for t in src.tables:
            known_tables.add(f"{src.schema}.{t.name}")

    # Gather declared source columns for column validation
    source_columns: dict[str, set[str]] = {}
    for src in config.sources:
        for t in src.tables:
            full = f"{src.schema}.{t.name}"
            source_columns[full] = {c.name for c in t.columns}

    conn = None
    if warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir)
        ensure_meta_table(conn)

    has_failure = False
    try:
        env_label = f" [dim](env={config.active_environment})[/dim]" if config.active_environment else ""
        console.print(f"[bold]Checking {len(models)} model(s)...{env_label}[/bold]")
        errors = validate_models(
            conn, models,
            known_tables=known_tables,
            source_columns=source_columns,
            deny_rules=list(config.policies.deny) if config.policies.deny else None,
        )
        if conn is not None:
            from havn.engine.governance.report import governance_warnings

            errors = list(errors) + governance_warnings(conn, project_dir, config, models)

        if errors:
            err_count = sum(1 for e in errors if e.severity == "error")
            warn_count = sum(1 for e in errors if e.severity == "warning")

            for e in errors:
                icon = "[red]error[/red]" if e.severity == "error" else "[yellow]warn[/yellow]"
                console.print(f"  {icon}  [bold]{e.model}[/bold]: {e.message}")

            console.print(f"  {err_count} error(s), {warn_count} warning(s)")
            if err_count:
                has_failure = True
        else:
            console.print(f"[green]All {len(models)} models passed validation.[/green]")

        # Run inline assertions against live data
        if conn:
            there = {f"{s}.{t}".lower() for s, t in conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = current_database()").fetchall()}
            unbuilt = {m.full_name.lower() for m in models if m.materialized != "ephemeral"} - there
            waiting = sum(len(m.assertions) for m in models if m.full_name.lower() in unbuilt)
            models_with_assertions = [m for m in models if m.assertions and m.full_name.lower() not in unbuilt]
            if models_with_assertions:
                console.print()
                console.print(f"[bold]Running assertions for {len(models_with_assertions)} model(s)...[/bold]")
                assertion_failures = 0
                for model in models_with_assertions:
                    try:
                        results = run_assertions(conn, model)
                        for ar in results:
                            if ar.passed:
                                console.print(f"  [green]pass[/green]  [bold]{model.full_name}[/bold]: {ar.expression}")
                            elif ar.severity == "warn":
                                console.print(f"  [yellow]warn[/yellow]  [bold]{model.full_name}[/bold]: {ar.expression} ({ar.detail})")
                            else:
                                console.print(f"  [red]FAIL[/red]  [bold]{model.full_name}[/bold]: {ar.expression} ({ar.detail})")
                                assertion_failures += 1
                    except Exception as e:
                        console.print(f"  [red]FAIL[/red]  [bold]{model.full_name}[/bold]: {e}")
                        assertion_failures += 1
                if assertion_failures:
                    has_failure = True

        # Run YAML contracts
        contracts_dir = project_dir / "contracts"
        if conn and contracts_dir.exists():
            from havn.engine.contracts import discover_contracts, evaluate_contract

            everything = discover_contracts(contracts_dir)
            contract_list = [c for c in everything if c.model.lower() not in unbuilt]
            waiting += sum(max(len(c.assertions), 1) for c in everything if c.model.lower() in unbuilt)
            if contract_list:
                console.print()
                console.print(f"[bold]Running {len(contract_list)} contract(s)...[/bold]")
                contract_failures = 0
                for contract in contract_list:
                    try:
                        cr = evaluate_contract(conn, contract)
                        bad = "[yellow]warn[/yellow]" if cr.only_warns else "[red]FAIL[/red]"
                        status = "[green]pass[/green]" if cr.passed else bad
                        console.print(f"  {status}  [bold]{cr.contract_name}[/bold] ({cr.model}) [{took(cr.duration_ms)}]")
                        for ar in cr.results:
                            if not ar["passed"]:
                                console.print(f"         {bad}  {ar['expression']} ({ar['detail']})")
                            elif ar.get("severity") == "warning":
                                console.print(f"         [yellow]warn[/yellow]  {ar['expression']} ({ar['detail']})")
                        if cr.error:
                            console.print(f"         {bad}  {cr.error}")
                        if not cr.passed and not cr.only_warns:
                            contract_failures += 1
                    except Exception as e:
                        console.print(f"  [red]FAIL[/red]  [bold]{contract.name}[/bold]: {e}")
                        contract_failures += 1
                if contract_failures:
                    has_failure = True

        if conn and unbuilt:
            names = ", ".join(sorted(unbuilt)[:5]) + (f" and {len(unbuilt) - 5} more" if len(unbuilt) > 5 else "")
            console.print()
            console.print(f"[yellow]Not built yet: {names}. {count(waiting, 'check')} skipped.[/yellow]")
        elif conn is None and any(m.assertions for m in models):
            console.print("[yellow]Nothing is built yet, so no check of the data was run.[/yellow]")

        # Unit tests last: they need no warehouse, so they still run (and
        # still fail the command) on a project that has never been built.
        if unit_tests:
            from havn.cli.unit_tests import run_and_report

            console.print()
            console.print("[bold]Running unit tests...[/bold]")
            if not run_and_report(project_dir, config, quiet_when_empty=True, conn=conn):
                has_failure = True

        if has_failure:
            raise typer.Exit(1)
    finally:
        if conn:
            conn.close()


@app.command()
@through_server()
def freshness(
    hours: Annotated[float, typer.Option("--hours", "-h", help="Max age in hours before a model is stale")] = 24.0,
    alert: Annotated[bool, typer.Option("--alert", help="Send alerts for stale models")] = False,
    sources: Annotated[bool, typer.Option("--sources", help="Include source-side row counts and freshness from @source_freshness contracts")] = False,
    source_min_rows: Annotated[int, typer.Option("--source-min-rows", help="Mark a model stale if any upstream source has fewer than N rows (with --sources)")] = 0,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Check model and source freshness.

    Without --sources, checks model freshness based on last build time.
    With --sources, also queries each model's ``@source_freshness``
    contracts to surface source row counts and max-on-column timestamps,
    so "fresh" can't mask an upstream that has zero rows.
    """
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.pipeline_alerts import alerts_configured
    from havn.engine.transform import check_freshness

    project_dir = resolve_project(project_dir)
    config = load_config(project_dir, env)
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        return

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        results = check_freshness(
            conn,
            max_age_hours=hours,
            include_sources=sources,
            source_min_rows=source_min_rows,
            transform_dir=project_dir / "transform" if sources else None,
            project_dir=project_dir,
        )
        if not results:
            console.print("[yellow]No model state found. Run a transform first.[/yellow]")
            return

        table = Table(title=f"Model Freshness (stale > {hours}h)")
        table.add_column("Model", style="bold")
        table.add_column("Last Run")
        table.add_column("Hours Ago", justify="right")
        table.add_column("Rows", justify="right")
        if sources:
            table.add_column("Sources")
        table.add_column("Status")

        stale_models = []
        for r in results:
            hours_ago = r["hours_since_run"]
            is_stale = r["is_stale"]
            if is_stale:
                stale_models.append(r)
            status = "[red]STALE[/red]" if is_stale else "[green]fresh[/green]"
            if r["kind"] == "gone":
                status = "[yellow]file gone[/yellow]"
            elif r["last_run_at"] is None:
                status = "[dim]inlined[/dim]" if r.get("inlined") else "[dim]not built[/dim]"
            row_cells = [
                r["model"],
                said(r["last_run_at"]) or "never",
                f"{hours_ago}h" if hours_ago is not None else "?",
                str(r["row_count"]) if r["row_count"] else "",
            ]
            if sources:
                src_list = r.get("sources", [])
                if not src_list:
                    src_label = "[dim]none[/dim]"
                else:
                    parts = []
                    for s in src_list:
                        marker = "[red]!" if s["is_stale"] else "[green]ok"
                        rc = f"{s['row_count']:,}" if s.get("row_count") is not None else "?"
                        parts.append(f"{marker}[/] {s['table']} ({rc} rows)")
                    src_label = "\n".join(parts)
                row_cells.append(src_label)
            row_cells.append(status)
            table.add_row(*row_cells)
        console.print(table)

        if stale_models:
            console.print(f"\n[yellow]{len(stale_models)} stale model(s)[/yellow]")
            if alert and alerts_configured(config.alerts):
                from havn.engine.alerts import alert_stale_models, delivery

                alert_stale_models(stale_models, delivery(config.alerts))
                console.print("[dim]Stale alert sent.[/dim]")
        else:
            console.print(f"\n[green]All models are fresh (within {hours}h).[/green]")
    finally:
        conn.close()


@app.command()
@through_server(writes=True)
def profile(
    model: Annotated[Optional[str], typer.Argument(help="Model name (e.g. gold.earthquake_summary)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show auto-computed profile stats for models (row counts, nulls, cardinality)."""
    import json as json_mod

    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        return

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)

        if model:
            # Show detailed profile for a specific model
            row = conn.execute(
                "SELECT model_path, row_count, column_count, null_percentages, distinct_counts, profiled_at "
                "FROM _havn.model_profiles WHERE model_path = ?",
                [model],
            ).fetchone()
            if not row:
                from havn.engine.transform import discover_all_models

                # A model the project no longer defines can still have a
                # profile row, so only an unknown name is an error.
                models = discover_all_models(project_dir, config)
                if not any(model.lower() in (m.full_name, m.name) for m in models):
                    exit_model_not_found(model, models)
                console.print(f"[yellow]No profile data for '{model}'. Run havn transform first.[/yellow]")
                return

            model_path, row_count, col_count, null_pcts_json, distinct_json, profiled_at = row
            null_pcts = json_mod.loads(null_pcts_json) if null_pcts_json else {}
            distinct = json_mod.loads(distinct_json) if distinct_json else {}

            console.print(f"[bold]{model_path}[/bold]  ({row_count:,} rows, {col_count} columns)")
            console.print(f"  Profiled at: {str(profiled_at)[:19]}\n")

            table = Table(title="Column Statistics")
            table.add_column("Column", style="bold")
            table.add_column("Null %", justify="right")
            table.add_column("Distinct", justify="right")
            table.add_column("Status")

            for col_name in null_pcts:
                null_pct = null_pcts.get(col_name, 0)
                dist = distinct.get(col_name, 0)
                if null_pct > 50:
                    status = "[red]high nulls[/red]"
                elif null_pct > 0:
                    status = "[yellow]has nulls[/yellow]"
                else:
                    status = "[green]ok[/green]"
                table.add_row(col_name, f"{null_pct}%", str(dist), status)
            console.print(table)
        else:
            # Show summary for all profiled models
            rows = conn.execute(
                "SELECT model_path, row_count, column_count, profiled_at "
                "FROM _havn.model_profiles ORDER BY model_path"
            ).fetchall()
            from havn.engine.transform.presence import presence

            there = presence(conn, project_dir, [r[0] for r in rows])
            rows = [r for r in rows if r[0] in there]
            if not rows:
                console.print("[yellow]No profile data. Run havn transform first.[/yellow]")
                return

            table = Table(title="Model Profiles")
            table.add_column("Model", style="bold")
            table.add_column("Rows", justify="right")
            table.add_column("Columns", justify="right")
            table.add_column("Profiled At")
            for r in rows:
                table.add_row(r[0], f"{r[1]:,}", str(r[2]), str(r[3])[:19] if r[3] else "")
            console.print(table)
    finally:
        conn.close()


@app.command()
@through_server()
def assertions(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show recent data quality assertion results."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        return

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        rows = conn.execute(
            """
            SELECT model_path, expression, passed, detail, checked_at
            FROM _havn.assertion_results
            ORDER BY checked_at DESC
            LIMIT 50
            """
        ).fetchall()
        if not rows:
            console.print("[yellow]No assertion results yet. Add -- assert: comments to your SQL models.[/yellow]")
            console.print()
            console.print("[dim]Example:[/dim]")
            console.print("  [dim]-- assert: row_count > 0[/dim]")
            console.print("  [dim]-- assert: no_nulls(email)[/dim]")
            console.print("  [dim]-- assert: unique(customer_id)[/dim]")
            return

        table = Table(title="Data Quality Assertions")
        table.add_column("Model", style="bold")
        table.add_column("Assertion")
        table.add_column("Status")
        table.add_column("Detail")
        table.add_column("Checked At")
        for r in rows:
            status = "[green]PASS[/green]" if r[2] else "[red]FAIL[/red]"
            table.add_row(r[0], r[1], status, r[3] or "", str(r[4])[:19] if r[4] else "")
        console.print(table)
    finally:
        conn.close()


@app.command()
@through_server()
def contracts(
    targets: Annotated[Optional[list[str]], typer.Argument(help="Contract names or model names to run")] = None,
    history: Annotated[bool, typer.Option("--history", help="Show contract history instead of running")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")] = None,
) -> None:
    """Run data contracts from the contracts/ directory.

    Contracts are YAML files that define assertions against specific models.
    They complement inline -- assert: comments with standalone, reusable rules.

    Example contracts/orders.yml:

        contracts:
          - name: orders_not_empty
            model: gold.orders
            assertions:
              - row_count > 0
              - unique(order_id)
    """
    from havn.config import load_project
    from havn.engine.contracts import (
        discover_contracts,
        get_contract_history,
        run_contracts,
    )
    from havn.engine.database import open_warehouse

    project_dir = resolve_project(project_dir)
    config = load_project(project_dir)
    if not warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir)
    try:
        if history:
            results = get_contract_history(conn, limit=50)
            if not results:
                console.print("[yellow]No contract history yet.[/yellow]")
                return
            table = Table(title="Contract History")
            table.add_column("Contract", style="bold")
            table.add_column("Model")
            table.add_column("Status")
            table.add_column("Severity")
            table.add_column("Checked At")
            for r in results:
                status = "[green]PASS[/green]" if r["passed"] else "[red]FAIL[/red]"
                sev = "[yellow]warn[/yellow]" if r["severity"] == "warn" else r["severity"]
                table.add_row(r["contract_name"], r["model"], status, sev, said(r["checked_at"]))
            console.print(table)
            return

        contracts_dir = project_dir / "contracts"
        if not contracts_dir.exists():
            console.print("[yellow]No contracts/ directory found.[/yellow]")
            console.print("Create contracts/my_contract.yml to get started.")
            return

        if targets:
            contracts = discover_contracts(contracts_dir)
            known = {name for c in contracts for name in (c.name, c.model)}
            missing = [t for t in targets if t not in known]
            if missing:
                console.print(f"[red]No contract is named {', '.join(missing)}, and none is for a model of that name.[/red]")
                if contracts:
                    console.print(f"[dim]Contracts: {', '.join(c.name for c in contracts)}[/dim]")
                raise typer.Exit(1)

        results = run_contracts(conn, contracts_dir, targets=targets, alert_config=config.alerts)
        if not results:
            console.print("[yellow]No contracts found.[/yellow]")
            return

        # The declared shape is part of the contract, so show it next to the
        # result rather than making the reader open the YAML to find out what
        # was promised.
        declared = {
            c.name: c
            for c in discover_contracts(contracts_dir)
            if c.columns or c.errors
        }

        console.print(f"[bold]Running {len(results)} contract(s)...[/bold]")
        console.print()

        for cr in results:
            bad = "[yellow]WARN[/yellow]" if cr.only_warns else "[red]FAIL[/red]"
            status = "[green]PASS[/green]" if cr.passed else bad
            console.print(f"  {status}  [bold]{cr.contract_name}[/bold] ({cr.model}) [{took(cr.duration_ms)}]")
            contract = declared.get(cr.contract_name)
            if contract is not None and contract.columns:
                strict = " [dim](strict)[/dim]" if contract.strict else ""
                console.print(f"         [dim]columns:[/dim]{strict}")
                for col in contract.columns:
                    null_note = "" if col.nullable is None else (
                        " NULL" if col.nullable else " NOT NULL"
                    )
                    desc = f"  [dim]{col.description}[/dim]" if col.description else ""
                    console.print(f"           {col.name} {col.type}{null_note}{desc}")
            for ar in cr.results:
                if not ar["passed"]:
                    console.print(f"         {bad}  {ar['expression']} ({ar['detail']})")
                elif ar.get("severity") == "warning":
                    console.print(f"         [yellow]warn[/yellow]  {ar['expression']} ({ar['detail']})")
                else:
                    console.print(f"         [green]pass[/green]  {ar['expression']}")
            if cr.error:
                console.print(f"         [red]Error:[/red] {cr.error}")

        console.print()
        passed = sum(1 for cr in results if cr.passed)
        warned = sum(1 for cr in results if cr.only_warns)
        failed = len(results) - passed - warned
        with_warnings = f", {warned} with a warning" if warned else ""
        if failed:
            console.print(f"[red]{failed} contract(s) failed[/red], {passed} passed{with_warnings}.")
            raise typer.Exit(1)
        if warned:
            console.print(f"[yellow]{warned} contract(s) with a warning[/yellow], {passed} passed.")
        else:
            console.print(f"[green]All {passed} contract(s) passed.[/green]")
    finally:
        conn.close()
