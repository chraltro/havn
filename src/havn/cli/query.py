"""Query and inspection commands: query, tables, history."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from havn.cli import _load_config, _resolve_project, _warehouse_exists, app, console
from havn.clock import said, took
from havn.console import plain


@app.command()
def query(
    sql: Annotated[str, typer.Argument(help="SQL query to execute")],
    csv: Annotated[bool, typer.Option("--csv", help="Output as CSV")] = False,
    json_output: Annotated[bool, typer.Option("--json", help="Output as JSON")] = False,
    limit: Annotated[int, typer.Option("--limit", "-n", min=0, help="Max rows to return (0 = all)")] = 0,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Run an ad-hoc SQL query against the warehouse."""
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)

    if csv and json_output:
        raise typer.BadParameter("--csv and --json cannot be used together; pick one.")

    sql = sql.strip()
    if not sql:
        console.print("[red]Empty query. Provide a SQL statement to execute.[/red]")
        raise typer.Exit(1)

    # If a havn server is running against this project, the warehouse file
    # is locked by that process (DuckDB acquires a process-level lock). Route
    # the query through the server's HTTP API so users don't have to stop
    # the server to drop into the CLI.
    if _try_route_via_server(project_dir, sql, csv, json_output, limit, config=config if env else None,
                             instead=lambda said: not env and _in_the_branch(config, project_dir, said, sql, csv, json_output, limit)):
        return

    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir, read_only=True)
    from havn.engine.governance.viewer import run_by_agent

    try:
        if run_by_agent():
            from havn.engine.governed_query import QueryIdentity, run_governed_query

            data = run_governed_query(
                conn, sql, QueryIdentity(username="agent", role="editor", source="cli", attributes={}, agent=True),
                limit=limit or 50_000, project_dir=project_dir)
            _print_rows(data["columns"], data["rows"], csv, json_output)
            return
        from havn.engine.listings import spell_out_tables

        result = conn.execute(spell_out_tables(sql))
        if result.description is None:
            console.print("[yellow]Query executed successfully (no results returned).[/yellow]")
            return
        columns = [desc[0] for desc in result.description]
        # -n stops the fetch, rather than fetching every row and dropping most.
        rows = result.fetchmany(limit) if limit > 0 else result.fetchall()
        _print_rows(columns, rows, csv, json_output)
    except Exception as e:
        from rich.markup import escape

        from havn.engine.other_dialects import with_hint

        err_msg = with_hint(str(e), sql)
        if "read-only mode" in err_msg:
            _err_console().print("[red]Query error:[/red] havn query is read-only. Use [bold]havn run[/bold] for write operations.")
        else:
            _err_console().print(f"[red]Query error:[/red] {escape(err_msg)}")
        raise typer.Exit(1)
    finally:
        conn.close()


def _in_the_branch(config, project_dir: Path, said: str, sql: str, csv: bool, json_output: bool, limit: int) -> bool:
    """Read ``sql`` from the checked-out branch's own tables, when the server has none such (``said``).

    Beside a server with sign-in ``havn transform`` builds there, and the server reads the shared ones.
    """
    from havn.engine.branches import on_its_own
    from havn.engine.database import open_warehouse
    from havn.engine.governance.viewer import run_by_agent
    from havn.engine.listings import spell_out_tables

    if run_by_agent() or not ("not built yet" in said or "does not exist" in said):
        return False
    try:
        own = on_its_own(config, unless_said=True)
        if not own.branch.active or not _warehouse_exists(own, project_dir):
            return False
        conn = open_warehouse(own, project_dir, read_only=True)
        try:
            result = conn.execute(spell_out_tables(sql))
            columns = [d[0] for d in result.description]
            rows = result.fetchmany(limit) if limit > 0 else result.fetchall()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - what the server said stands
        return False
    _print_rows(columns, rows, csv, json_output)
    _err_console().print(f"Read from the tables of branch {own.branch.git_branch}: the shared ones have none such.", style="dim", markup=False)
    return True


def _err_console():
    """Errors and warnings go to stderr, so they never land in piped CSV/JSON."""
    from havn.console import HavnConsole

    return HavnConsole(stderr=True)


def _print_rows(columns: list, rows: list, csv: bool, json_output: bool, via: str | None = None) -> None:
    """Write a query result as CSV, JSON or a table.

    CSV and JSON are written to stdout verbatim. Through Rich they were
    wrapped at the terminal width, so a long value split a CSV row across
    two lines, and anything shaped like markup (``[bold]``) was swallowed.
    Table cells are plain text for the same reason.
    """
    import json as json_mod

    if csv:
        import csv as _csv
        import io as _io

        buf = _io.StringIO()
        writer = _csv.writer(buf, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow(row)
        plain(buf.getvalue().rstrip("\n"))
        return
    if json_output:
        data = [dict(zip(columns, [_json_safe(v) for v in row])) for row in rows]
        plain(json_mod.dumps(data, indent=2, default=str))
        return
    from rich.markup import escape
    from rich.text import Text

    table = Table(show_lines=len(columns) > 8)
    for col in columns:
        table.add_column(escape(str(col)), no_wrap=False, max_width=60)
    for row in rows:
        table.add_row(*[Text(str(v)) for v in row])
    console.print(table)
    footer = f"{len(rows)} {'row' if len(rows) == 1 else 'rows'}"
    if via:
        footer += f" (via server at {via})"
    console.print(f"[dim]{escape(footer)}[/dim]")


def _json_safe(v):
    """Convert DuckDB values to JSON-safe types. JSON has no word for infinity or not-a-number."""
    import datetime
    import math

    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    if isinstance(v, (datetime.date, datetime.datetime)):
        return str(v)
    return v


def _pid_alive(pid: int) -> bool:
    """Return True if the given PID names a live process, False otherwise.

    Used to detect stale ``.havn/serve.json`` lockfiles when a `havn serve`
    process was SIGKILL'd or crashed without running its finally-block
    cleanup.
    """
    if pid <= 0:
        return False
    import os, sys
    if sys.platform == "win32":
        # On Windows, os.kill(pid, 0) raises OSError with errno EINVAL for
        # signal 0; use the OpenProcess + GetExitCodeProcess Win32 dance via
        # ctypes. STILL_ACTIVE is 259.
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) == 0:
                    return False
                return exit_code.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            # If the introspection itself errors, assume alive (safer to
            # attempt HTTP than to delete a possibly-valid lockfile).
            return True
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            # Process exists but is owned by another user.
            return True
        except OSError:
            return False


def _is_held(config, project_dir: Path) -> bool:
    """Whether another process has this configuration's warehouse open."""
    import duckdb

    from havn.engine.database import open_warehouse

    if not _warehouse_exists(config, project_dir):
        return False
    try:
        open_warehouse(config, project_dir, read_only=True).close()
    except duckdb.IOException:
        return True
    except duckdb.Error:
        return False
    return False


def _ask_server(project_dir: Path, method: str, path: str, body: dict | None = None,
                *, what: str = "Query error", config=None, instead=None) -> tuple[object, str] | None:
    """``(JSON answer, server label)`` from a running ``havn serve`` for this project.

    None when no server is running, and the caller opens the file itself. An
    error answer is printed and ends the command, so nothing is tried a second
    time around the server.

    Stale-lockfile recovery: if ``.havn/serve.json`` references a dead PID, or
    the address does not answer, the lockfile is removed.

    ``config`` is given when the command names an environment. The server may
    have another one open, so it is asked only when it holds that warehouse.
    ``instead`` is given an error answer, and says whether it had the answer itself.
    """
    import json as _json
    import urllib.error
    import urllib.request

    from rich.markup import escape

    from havn.engine import server_client

    info_path = project_dir / ".havn" / "serve.json"
    base = server_client.find(project_dir)

    def no_server() -> None:
        if server_client.agent_server():
            # The warehouse is that server's, and this may be a copy of the project.
            _err_console().print(f"[red]{escape(what)}:[/red] the havn server did not answer")
            raise typer.Exit(1)
        info_path.unlink(missing_ok=True)

    if base is None:
        if info_path.exists():
            no_server()
        return None
    if config is not None and not server_client.agent_server() and not _is_held(config, project_dir):
        return None
    req = urllib.request.Request(
        base + path, data=_json.dumps(body).encode("utf-8") if body is not None else None,
        headers=server_client.headers(project_dir), method=method,
    )
    try:
        with server_client.open_request(req, 60) as resp:
            return _json.loads(resp.read().decode("utf-8")), base.removeprefix("http://")
    # HTTPError must come FIRST: it subclasses URLError (and so OSError), so the
    # broad clause below would otherwise swallow every server-side error --
    # deleting a perfectly valid serve.json lockfile and falling back to opening
    # the warehouse directly, which then fails because the server holds the lock.
    # A 400 for bad SQL would surface as a confusing lock error.
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode("utf-8")
        except Exception:
            err_body = str(e)
        said = server_client.error_message(err_body, e.code)
        if instead is not None and instead(said):
            raise typer.Exit(0)
        _err_console().print(f"[red]{escape(what)}:[/red] {escape(said)}")
        raise typer.Exit(1)
    except (urllib.error.URLError, ConnectionError, OSError):
        no_server()
        return None


def _fetch_via_server(project_dir: Path, sql: str, limit: int = 0, *, config=None, instead=None) -> tuple[list, list, str, bool] | None:
    """Run ``sql`` on a running ``havn serve``: ``(columns, rows, server_label, truncated)``, or None without one."""
    # Typed by a person, and so worth finding again on the query page.
    payload: dict = {"sql": sql, "remember": sys.stdout.isatty()}
    if limit > 0:
        # The server stops at the limit; without it, -n 10 still moved up
        # to 50,000 rows over HTTP to print ten.
        payload["limit"] = limit
    answer = _ask_server(project_dir, "POST", "/api/query", payload, config=config, instead=instead)
    if answer is None:
        return None
    data, label = answer
    return data.get("columns", []), data.get("rows", []), label, bool(data.get("truncated", False))


def _try_route_via_server(project_dir: Path, sql: str, csv: bool, json_output: bool, limit: int, *, config=None, instead=None) -> bool:
    """Backwards-compat wrapper for the original `havn query` call site."""
    fetched = _fetch_via_server(project_dir, sql, limit, config=config, instead=instead)
    if fetched is None:
        return False
    columns, rows, server_label, truncated = fetched
    server_returned = len(rows)
    if limit > 0:
        rows = rows[:limit]
    _print_rows(columns, rows, csv, json_output, via=server_label)
    # Cut short by the server's own cap, not by the -n the user asked for.
    if truncated and not (limit > 0 and server_returned >= limit):
        # Always to stderr — must not contaminate CSV/JSON output piped to a file.
        _err_console().print(
            f"[yellow]warning:[/yellow] result truncated by server at "
            f"{server_returned:,} rows. Re-run with the project's warehouse "
            f"file directly (stop [bold]havn serve[/bold]) for full results."
        )
    return True


@app.command()
def tables(
    schema: Annotated[Optional[str], typer.Argument(help="Schema to list (all if omitted)")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """List tables and views in the warehouse."""
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = _load_config(project_dir, env)

    # ``table_catalog = current_database()`` filters out the DuckLake
    # ``__ducklake_metadata_warehouse`` internal catalog, which would
    # otherwise leak its bookkeeping tables here.
    if schema:
        # Inline the schema filter (parameter substitution isn't available
        # via the HTTP routing path, but we validate the identifier so we
        # don't open a SQL-injection hole).
        from havn.engine.utils import validate_identifier
        try:
            validate_identifier(schema, "schema")
        except ValueError as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(1)
        sql = f"""
            SELECT table_schema, table_name, table_type
            FROM information_schema.tables
            WHERE table_catalog = current_database()
              AND table_schema NOT IN ('information_schema', '_havn')
              AND table_schema = '{schema}'
            ORDER BY table_schema, table_name
        """
    else:
        sql = """
            SELECT table_schema, table_name, table_type
            FROM information_schema.tables
            WHERE table_catalog = current_database()
              AND table_schema NOT IN ('information_schema', '_havn')
            ORDER BY table_schema, table_name
        """

    # Prefer routing through `havn serve` if it's running, so the warehouse
    # lock doesn't bounce us out.
    fetched = _fetch_via_server(project_dir, sql, config=config if env else None)
    if fetched is not None:
        _columns, rows, server_label, _truncated = fetched
        if not rows:
            console.print("[yellow]No tables found.[/yellow]")
            return
        table = Table(title="Warehouse Objects")
        table.add_column("Schema", style="cyan")
        table.add_column("Name", style="bold")
        table.add_column("Type")
        for row in rows:
            type_style = "dim" if row[2] == "VIEW" else ""
            table.add_row(row[0], row[1], row[2], style=type_style)
        console.print(table)
        console.print(f"[dim](via server at {server_label})[/dim]")
        return

    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found. Run a pipeline first.[/yellow]")
        return

    conn = open_warehouse(config, project_dir, read_only=True)
    try:
        result = conn.execute(sql).fetchall()
        if not result:
            console.print("[yellow]No tables found.[/yellow]")
            return

        table = Table(title="Warehouse Objects")
        table.add_column("Schema", style="cyan")
        table.add_column("Name", style="bold")
        table.add_column("Type")
        for row in result:
            type_style = "dim" if row[2] == "VIEW" else ""
            table.add_row(row[0], row[1], row[2], style=type_style)
        console.print(table)
    finally:
        conn.close()


@app.command()
def history(
    limit: Annotated[int, typer.Option("--limit", "-n", help="Number of entries")] = 20,
    show_all: Annotated[bool, typer.Option("--all", "-a", help="Include skipped rows (models found unchanged)")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show recent run history.

    Models that change detection found unchanged are logged as skipped. They
    are hidden unless --all is given, so a few no-op runs do not push the
    runs that built something out of the list.
    """
    import duckdb
    from rich.markup import escape

    from havn.config import load_project
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)

    # Inline limit (server route doesn't accept parameters via /api/query).
    # ``int`` typing on the CLI option already validates this.
    where = "" if show_all else "WHERE status <> 'skipped'"
    sql = f"""
        SELECT run_type, target, status, started_at, duration_ms, rows_affected, error
        FROM _havn.run_log
        {where}
        ORDER BY started_at DESC
        LIMIT {int(limit)}
    """
    hidden_sql = "SELECT count(*) FROM _havn.run_log WHERE status = 'skipped'"

    rows: list = []
    hidden = 0
    server_label: str | None = None
    # Not as SQL: the run log is in havn's own schema, which a query reaches
    # only as an administrator, while everybody may see the history.
    answer = _ask_server(
        project_dir, "GET", f"/api/history?limit={int(limit)}&skipped={'true' if show_all else 'false'}",
        what="Could not read the history")
    if answer is not None:
        runs, server_label = answer
        rows = [[said(r[c]) if c == "started_at" and r.get(c) else r.get(c) for c in ("run_type", "target", "status", "started_at", "duration_ms", "rows_affected",
                                    "error")] for r in runs]
    else:
        if not _warehouse_exists(config, project_dir):
            console.print("[yellow]No warehouse database found.[/yellow]")
            return
        conn = open_warehouse(config, project_dir, read_only=True)
        try:
            try:
                rows = conn.execute(sql).fetchall()
                if not show_all:
                    hidden = conn.execute(hidden_sql).fetchone()[0]
            except duckdb.CatalogException:
                console.print("[yellow]No run history yet.[/yellow]")
                return
        finally:
            conn.close()

    if server_label and not show_all:
        note = "Skipped rows are hidden; --all shows them"
    else:
        note = f"{hidden} skipped {'row' if hidden == 1 else 'rows'} hidden; --all shows them" if hidden else ""
    if not rows:
        console.print("[yellow]No run history yet.[/yellow]" if not note
                      else "[yellow]No runs besides skipped ones.[/yellow]")
        if note:
            console.print(f"[dim]{note}[/dim]")
        return

    # One line for each run, the target whole: several models differ only in
    # their last characters. An error takes the room the others need, so in a
    # terminal that is not wide the errors stand under the table.
    has_errors = any(row[6] for row in rows)
    wide = console.room >= 130
    table = Table(title="Run History")
    table.add_column("Time")
    table.add_column("Target", style="bold", no_wrap=True)
    table.add_column("Type", style="cyan")
    table.add_column("Status")
    table.add_column("Took", justify="right")
    table.add_column("Rows", justify="right")
    if has_errors and wide:
        table.add_column("Error")

    failed = []
    for row in rows:
        color = {"success": "green", "skipped": "dim"}.get(row[2], "red")
        at = str(row[3])[:19] if row[3] else ""
        if not wide:
            at = at[5:]
        error = (row[6] or "").strip()
        cells = [at, row[1], row[0], f"[{color}]{row[2]}[/{color}]", took(row[4]) if row[4] else "", str(row[5]) if row[5] else ""]
        if has_errors and wide:
            cells.append(escape(error.partition("\n")[0]))
        elif error:
            failed.append((at, row[1], error.partition("\n")[0]))
        table.add_row(*cells)

    console.print(table)
    for at, target, error in failed:
        console.print(f"[dim]{at}[/dim] [red]{escape(target)}:[/red] {escape(error)}")
    if note:
        console.print(f"[dim]{note}[/dim]")
    if server_label:
        console.print(f"[dim](via server at {server_label})[/dim]")


@app.command("api")
def api_read(
    path: Annotated[str, typer.Argument(help="Address on the server, for example /api/dag")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Print what the running server answers on an address (GET), as JSON.

    Signs in with HAVN_TOKEN, or with the key of the server you started yourself.
    """
    import json as json_mod

    project_dir = _resolve_project(project_dir)
    if not path.startswith("/"):
        # Never a full address: the token goes with the request.
        raise typer.BadParameter("give an address on the server that starts with /, for example /api/dag")
    answer = _ask_server(project_dir, "GET", path, what=path)
    if answer is None:
        _err_console().print("[yellow]No havn server is running for this project. Start one with havn serve.[/yellow]")
        raise typer.Exit(1)
    plain(json_mod.dumps(answer[0], indent=1, ensure_ascii=False))
