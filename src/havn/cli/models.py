"""Model analysis commands: promote, debug, impact, lineage."""

from __future__ import annotations

from havn.textio import read_project_text

import re
from pathlib import Path
from typing import Annotated, Optional

import typer

from havn.cli import _load_config, _resolve_project, _warehouse_exists, app, console
from havn.cli.through_server import through_server
from havn.console import plain


# --- promote ---


@app.command()
def promote(
    sql_source: Annotated[str, typer.Argument(help="SQL source string, or path to a .sql/.dpnb file")] = "",
    name: Annotated[str, typer.Option("--name", "-n", help="Model name")] = "",
    schema: Annotated[str, typer.Option("--schema", "-s", help="Target schema")] = "bronze",
    description: Annotated[str, typer.Option("--desc", help="Model description")] = "",
    file: Annotated[Optional[Path], typer.Option("--file", "-f", help="Read SQL from a file instead of positional arg")] = None,
    overwrite: Annotated[bool, typer.Option("--overwrite", help="Overwrite existing model file")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Promote SQL to a transform model file.

    Takes a SQL query and creates a proper .sql model file in the transform
    directory with auto-generated config and depends_on comments.

    SQL can be provided as a positional argument, via --file, or piped from stdin.
    """
    from havn.engine.notebook import promote_sql_to_model
    from havn.engine.transform import build_dag, discover_all_models

    project_dir = _resolve_project(project_dir)
    transform_dir = project_dir / "transform"

    # Resolve SQL source: --file flag, positional arg (file path or literal), or stdin
    if file:
        if not file.exists():
            console.print(f"[red]File not found: {file}[/red]")
            raise typer.Exit(1)
        sql_source = read_project_text(file)
    elif sql_source:
        source_path = Path(sql_source)
        is_file_name = source_path.suffix in (".sql", ".dpnb") and len(sql_source.split()) == 1
        if is_file_name and not source_path.exists():
            console.print(f"[red]File not found: {sql_source}[/red]")
            raise typer.Exit(1)
        if is_file_name:
            if source_path.suffix == ".dpnb":
                import json as _json
                nb_data = _json.loads(read_project_text(source_path))
                sql_cells = [c["source"] for c in nb_data.get("cells", []) if c.get("type") == "sql"]
                if not sql_cells:
                    console.print("[red]No SQL cells found in notebook[/red]")
                    raise typer.Exit(1)
                sql_source = sql_cells[-1]  # Use the last SQL cell
            else:
                sql_source = read_project_text(source_path)
    else:
        console.print("[red]SQL source is required (positional arg, --file, or pipe)[/red]")
        raise typer.Exit(1)

    if not name:
        console.print("[red]Model name is required (--name)[/red]")
        raise typer.Exit(1)

    try:
        model_path = promote_sql_to_model(
            sql_source=sql_source,
            model_name=name,
            schema=schema,
            transform_dir=transform_dir,
            description=description,
            overwrite=overwrite,
        )

        rel_path = model_path.relative_to(project_dir).as_posix()
        console.print(f"[green]Model created:[/green] {rel_path}")

        # Validate the new model fits into the DAG
        try:
            models = discover_all_models(project_dir)
            build_dag(models)
            console.print(f"[green]DAG validation passed[/green] ({len(models)} models)")
        except Exception as e:
            console.print(f"[yellow]DAG validation warning:[/yellow] {e}")

    except FileExistsError as e:
        console.print(f"[red]{e}[/red]")
        console.print("[dim]Use --overwrite to replace the existing model file.[/dim]")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]Failed to promote: {e}[/red]")
        raise typer.Exit(1)


# --- debug ---


@app.command()
@through_server()
def debug(
    model_name: Annotated[str, typer.Argument(help="Model to debug (e.g. silver.customers)")],
    anyway: Annotated[bool, typer.Option("--anyway", help="Make the notebook also when the last build was good")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Generate a debug notebook for a failed model.

    Creates a .dpnb notebook pre-populated with:
    - Error description from the run log
    - SQL cells for each upstream dependency
    - The failing model's SQL for interactive editing
    - Assertion failure diagnostics (if applicable)

    Use this to interactively debug transform failures.
    """
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.notebook import generate_debug_notebook, save_notebook

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    transform_dir = project_dir / "transform"
    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)

        # What the last build said. An error from before it is over.
        last = conn.execute(
            "SELECT status, started_at FROM _havn.run_log WHERE target = ? AND run_type = 'transform' "
            "AND status <> 'skipped' ORDER BY started_at DESC LIMIT 1", [model_name],
        ).fetchone()
        failing = conn.execute(
            "SELECT count(*) FROM _havn.assertion_results WHERE model_path = ? AND NOT passed "
            "AND checked_at = (SELECT max(checked_at) FROM _havn.assertion_results WHERE model_path = ?)", [model_name, model_name],
        ).fetchone()[0]
        if last and last[0] == "success" and not failing and not anyway:
            console.print(f"[green]{model_name} was built without an error {str(last[1])[:16]}, so there is nothing to debug.[/green] "
                          "[dim]--anyway makes the notebook all the same.[/dim]")
            return

        # Look up most recent error from run log
        error_message = None
        try:
            row = conn.execute(
                "SELECT error FROM _havn.run_log "
                "WHERE target = ? AND status IN ('error', 'assertion_failed') "
                "ORDER BY started_at DESC LIMIT 1",
                [model_name],
            ).fetchone()
            if row and row[0]:
                error_message = row[0]
        except Exception:
            pass

        # Check for assertion failures
        assertion_failures = None
        try:
            assertion_rows = conn.execute(
                "SELECT expression, detail FROM _havn.assertion_results "
                "WHERE model_path = ? AND passed = false "
                "ORDER BY checked_at DESC LIMIT 10",
                [model_name],
            ).fetchall()
            if assertion_rows:
                assertion_failures = [
                    {"expression": r[0], "detail": r[1]} for r in assertion_rows
                ]
        except Exception:
            pass

        nb = generate_debug_notebook(
            conn, model_name, transform_dir,
            error_message=error_message,
            assertion_failures=assertion_failures,
        )

        safe_name = model_name.replace(".", "_")
        nb_path = project_dir / "notebooks" / f"debug_{safe_name}.dpnb"
        save_notebook(nb_path, nb)

        rel_path = nb_path.relative_to(project_dir).as_posix()
        console.print(f"[green]Debug notebook created:[/green] {rel_path}")
        if error_message:
            console.print(f"  [dim]Error: {error_message[:120]}{'...' if len(error_message) > 120 else ''}[/dim]")
        if assertion_failures:
            for af in assertion_failures:
                console.print(f"  [red]FAIL[/red]  assert: {af['expression']} ({af.get('detail', '')})")
        console.print()
        console.print(f"Open with: [bold]havn serve[/bold] and navigate to notebooks, or edit {rel_path} directly.")

    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    finally:
        conn.close()


# --- impact ---


def _known_columns(conn, model: str) -> list[str]:
    """Output columns of a built model: the persisted schema, else the catalog.

    Empty when neither knows the model (not built yet), so callers keep their
    behaviour rather than guess.
    """
    from havn.engine.sql_analysis import fetch_column_catalog
    from havn.engine.transform.columns import load_model_columns

    persisted = load_model_columns(conn, model)
    if persisted:
        return [c["name"] for c in persisted]
    return fetch_column_catalog(conn).get(model.lower(), [])


@app.command()
@through_server()
def impact(
    model: Annotated[str, typer.Argument(help="Model name (e.g. silver.customers)")],
    column: Annotated[Optional[str], typer.Option("--column", "-c", help="Specific column to trace")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Output as JSON")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Analyze downstream impact of changing a model or column.

    Shows all models and columns that would be affected by a change.
    """
    import json as json_mod

    from rich.markup import escape

    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.transform import discover_all_models, impact_analysis

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    models = discover_all_models(project_dir, config)
    model_map = {m.full_name: m for m in models}

    # Resolve model name
    if model not in model_map:
        matches = [m for m in models if m.name == model]
        if matches:
            model = matches[0].full_name
        else:
            console.print(f"[red]Model '{model}' not found.[/red]")
            available = [m.full_name for m in models]
            if available:
                console.print(f"[dim]Available: {', '.join(available)}[/dim]")
            raise typer.Exit(1)

    conn = None
    if _warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir)
        ensure_meta_table(conn)

    try:
        if column and conn:
            known = _known_columns(conn, model)
            if known and column.lower() not in {c.lower() for c in known}:
                console.print(f"[red]Column '{escape(column)}' is not in {model}.[/red]")
                console.print(f"[dim]Columns: {escape(', '.join(known))}[/dim]")
                raise typer.Exit(1)
        from havn.engine.used_by import in_words, used_by

        result = impact_analysis(models, model, column=column, conn=conn)
        result["uses"] = used_by(project_dir, config, conn, [model], models=models)["uses"]

        if json_output:
            plain(json_mod.dumps(result, indent=2))
            return

        console.print(f"[bold]Impact analysis for {model}[/bold]")
        if column:
            console.print(f"  Column: [cyan]{column}[/cyan]")
        console.print()

        downstream = result["downstream_models"]
        if not downstream:
            console.print("  [green]No downstream models affected.[/green]")
        else:
            console.print(f"  [yellow]{len(downstream)} downstream model(s) affected:[/yellow]")
            for ds in downstream:
                console.print(f"    {ds}")

        if result["uses"]:
            console.print()
            console.print(f"  [yellow]Used by {in_words(result['uses'])}:[/yellow]")
            for use in result["uses"]:
                through = f"  [dim]through {escape(use['through'])}[/dim]" if use["through"] else ""
                console.print(f"    {use['kind']}: {escape(use['name'])}{through}")

        if result.get("affected_columns"):
            console.print()
            console.print(f"  [yellow]Affected columns:[/yellow]")
            for ac in result["affected_columns"]:
                clause = ac.get("clause", "select")
                where = "" if clause == "select" else f"  [dim]({clause})[/dim]"
                console.print(f"    {ac['model']}.{ac['column']}{where}")

        if result.get("impact_chain"):
            console.print()
            console.print("  [dim]Impact chain:[/dim]")
            for parent, children in result["impact_chain"].items():
                console.print(f"    {parent} -> {', '.join(children)}")
    finally:
        if conn:
            conn.close()


# --- lineage ---


@app.command()
@through_server()
def lineage(
    model: Annotated[str, typer.Argument(help="Model name (e.g. gold.earthquake_summary)")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Output as JSON")] = False,
) -> None:
    """Show column-level lineage for a model. Traces each output column back to its source."""
    import json as json_mod

    from rich.markup import escape

    from havn.engine.database import open_warehouse
    from havn.engine.transform import discover_all_models, extract_column_lineage

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir)
    models = discover_all_models(project_dir, config)
    model_map = {m.full_name: m for m in models}

    target = model_map.get(model.lower())  # model names are lowercase
    if not target:
        # Try matching by short name
        matches = [m for m in models if m.name == model]
        if matches:
            target = matches[0]
        else:
            console.print(f"[red]Model '{model}' not found.[/red]")
            available = [m.full_name for m in models]
            if available:
                console.print(f"[dim]Available: {', '.join(available)}[/dim]")
            raise typer.Exit(1)

    if target.parse_error:
        # sqlglot underlines the offending token with ANSI codes.
        reason = re.sub(r"\x1b\[[0-9;]*m", "", target.parse_error)
        console.print(f"[red]Could not parse the SQL of {target.full_name}:[/red] {escape(reason)}")
        raise typer.Exit(1)

    # Open the warehouse (when present) so SELECT * and unqualified columns
    # can resolve through information_schema.
    conn = None
    if _warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir)
    try:
        lineage_map = extract_column_lineage(target, conn=conn)
    finally:
        if conn:
            conn.close()

    if json_output:
        plain(json_mod.dumps(lineage_map, indent=2))
        return

    console.print(f"[bold]Column lineage for {target.full_name}:[/bold]\n")
    for out_col, sources in lineage_map.items():
        if sources:
            source_strs = [f"{s['source_table']}.{s['source_column']}" for s in sources]
            console.print(f"  [cyan]{out_col}[/cyan] <- {', '.join(source_strs)}")
        else:
            console.print(f"  [cyan]{out_col}[/cyan] <- [dim](computed)[/dim]")


# --- explain ---


@app.command()
@through_server()
def explain(
    model: Annotated[str, typer.Argument(help="Model name (e.g. silver.fact_transactions)")],
    analyze: Annotated[bool, typer.Option("--analyze", "-a", help="Run EXPLAIN ANALYZE (executes the query)")] = False,
    raw: Annotated[bool, typer.Option("--raw", help="Print DuckDB's raw EXPLAIN text instead of the parsed tree")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output the parsed plan tree as JSON")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show DuckDB's query plan for a model's SQL.

    With ``--analyze`` the query actually executes and node-level timings
    are surfaced. Use this to find the hot join/scan when a transform is
    slow without leaving havn.
    """
    import json as json_mod

    import duckdb
    from rich.markup import escape

    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.engine.explain import (
        enrich_plan_dict,
        explain_analyze_query,
        explain_query,
        plan_to_dict,
    )
    from havn.engine.transform import discover_all_models

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        raise typer.Exit(1)

    models = discover_all_models(project_dir, config)

    target = next((m for m in models if m.full_name == model.lower()), None) or next(
        (m for m in models if m.name == model), None
    )
    if target is None:
        console.print(f"[red]Model '{model}' not found.[/red]")
        if models:
            console.print(f"[dim]Available: {', '.join(m.full_name for m in models)}[/dim]")
        raise typer.Exit(1)
    if target.is_python:
        console.print(
            f"[yellow]{target.full_name} is a Python model: there is no SQL "
            "query to explain. Explain a query against its built table with "
            "`havn query \"EXPLAIN SELECT ...\"`.[/yellow]"
        )
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir, read_only=not analyze)
    try:
        if analyze:
            plan, text = explain_analyze_query(conn, target.query)
        else:
            plan, text = explain_query(conn, target.query)
    except duckdb.Error as e:
        # The model's SQL does not run against this warehouse: a missing
        # table, a build that has not happened yet. `havn query` words it the same way.
        console.print(f"[red]Query error:[/red] {escape(str(e))}")
        raise typer.Exit(1)
    finally:
        conn.close()

    if raw:
        console.print(text)
        return

    plan_dict = plan_to_dict(plan)
    if analyze:
        plan_dict = enrich_plan_dict(plan_dict)

    if json_output:
        plain(json_mod.dumps(plan_dict, indent=2))
        return

    from rich.tree import Tree

    title = f"[bold]{'EXPLAIN ANALYZE' if analyze else 'EXPLAIN'} {target.full_name}[/bold]"
    if analyze and "_total_time_ms" in plan_dict:
        title += f"  [dim]({plan_dict['_total_time_ms']} ms total)[/dim]"
    tree = Tree(title)
    _render_plan(plan_dict, tree, analyze=analyze)
    console.print(tree)


def _render_plan(node: dict, parent, *, analyze: bool) -> None:
    """Recursively render a plan node into a Rich Tree."""
    parts = [f"[bold]{node.get('operator', '?')}[/bold]"]
    if node.get("table"):
        parts.append(f"[cyan]{node['table']}[/cyan]")
    if node.get("estimated_rows") is not None:
        parts.append(f"[dim]~{node['estimated_rows']:,} rows[/dim]")
    if analyze and node.get("actual_rows") is not None:
        parts.append(f"[green]{node['actual_rows']:,} actual[/green]")
    if analyze and node.get("actual_time_ms") is not None:
        pct = node.get("time_percentage")
        pct_str = f" ({pct}%)" if pct is not None else ""
        parts.append(f"[yellow]{node['actual_time_ms']:.2f} ms{pct_str}[/yellow]")
    label = "  ".join(parts)
    branch = parent.add(label)
    for child in node.get("children", []):
        _render_plan(child, branch, analyze=analyze)
