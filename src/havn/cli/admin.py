"""Admin commands: serve, snapshot, ci, secrets, users."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.markup import escape
from rich.table import Table

from havn.cli import _resolve_project, _warehouse_exists, app, console
from havn.cli.through_server import through_server
from havn.clock import said
from havn.console import plain


# --- serve ---


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Host to bind to")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to bind to")] = 3000,
    watch_files: Annotated[bool, typer.Option("--watch", "-w", help="Watch files for changes")] = False,
    scheduler_on: Annotated[bool, typer.Option("--schedule", "-s", envvar="HAVN_SCHEDULE", help="Enable cron scheduler")] = False,
    auth: Annotated[bool, typer.Option("--auth", envvar="HAVN_AUTH", help="Enable authentication")] = False,
    trusted_proxy: Annotated[Optional[list[str]], typer.Option("--trusted-proxy", help="Address or network of a reverse proxy whose X-Forwarded-For is believed (repeatable; 'none' believes nobody)")] = None,
    pg_port: Annotated[Optional[int], typer.Option("--pg-port", envvar="HAVN_PG_PORT", help="Port of the PostgreSQL endpoint for Power BI, Tableau and other SQL clients (off when not given)")] = None,
    pg_host: Annotated[Optional[str], typer.Option("--pg-host", envvar="HAVN_PG_HOST", help="Host the PostgreSQL endpoint binds to (default: --host)")] = None,
    pg_cert: Annotated[Optional[Path], typer.Option("--pg-cert", envvar="HAVN_PG_CERT", help="TLS certificate (PEM, with its chain) for the PostgreSQL endpoint")] = None,
    pg_key: Annotated[Optional[Path], typer.Option("--pg-key", envvar="HAVN_PG_KEY", help="Private key of --pg-cert")] = None,
    pg_tls: Annotated[Optional[str], typer.Option("--pg-tls", envvar="HAVN_PG_TLS", help="required (default): other machines must encrypt; proxy: a trusted proxy in front ends TLS; off: no encryption")] = None,
    pg_proxy_protocol: Annotated[Optional[bool], typer.Option("--pg-proxy-protocol/--no-pg-proxy-protocol", envvar="HAVN_PG_PROXY_PROTOCOL", help="With --pg-tls proxy: the proxy opens every connection with a PROXY protocol header that names the client")] = None,
    env: Annotated[Optional[str], typer.Option("--env", "-e", help="Environment to use")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Start the web UI server."""
    import uvicorn

    from havn import setup_logging
    from havn.engine.scheduler import FileWatcher, SchedulerThread

    setup_logging()
    project_dir = _resolve_project(project_dir)

    from havn.engine import server_client, server_key

    other = server_client.running(project_dir)
    if other is not None and other.get("env") == env:
        console.print(
            f"[red]havn serve already runs for this project at "
            f"{server_client.base_url(other.get('host') or '127.0.0.1', int(other.get('port', 3000)))} "
            f"(PID {other.get('pid')}). Only one process can have the warehouse open: stop that one first.[/red]",
            soft_wrap=True,
        )
        raise typer.Exit(1)

    import havn.server.app as server_app

    from havn.server import setup_guard

    # Before anything that could run a script: this takes the setup code out
    # of the environment.
    try:
        setup_guard.configure(project_dir)
    except setup_guard.SetupGuardError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    from havn.server.trusted_proxy import forwarding_options

    proxies = trusted_proxy or _configured_proxies(project_dir)
    try:
        forwarding = forwarding_options(proxies)
    except ValueError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)

    server_app.PROJECT_DIR = project_dir
    server_app.AUTH_ENABLED = auth
    server_app.ACTIVE_ENV = env

    # Start optional background services
    threads = []
    if watch_files:
        from havn.engine.write_queue import cursor_for
        from havn.server.deps import _get_config_cached, _get_shared_conn, reregister_macros_on_shared_conns

        watcher = FileWatcher(
            project_dir,
            on_macro_change=reregister_macros_on_shared_conns,
            # Rebuild on a cursor of the server's shared connection, never
            # a second connection of its own in this process.
            connect=lambda: cursor_for(_get_shared_conn()),
            config_loader=_get_config_cached,
            sign_in=auth,
        )
        watcher.start()
        threads.append(watcher)
        console.print("[bold]File watcher enabled[/bold]")

    scheduler = None
    if scheduler_on:
        from havn.engine.scheduler import SchedulerConfigError

        from havn.server.deps import _get_config_cached

        # The server's own resolution (--env, the environment switched to
        # in the UI, the checked-out branch's warehouse), so scheduled runs
        # build the warehouse the UI shows.
        scheduler = SchedulerThread(project_dir, config_loader=_get_config_cached, sign_in=auth)
        try:
            scheduler.start()
        except SchedulerConfigError as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(1)
        threads.append(scheduler)
        console.print("[bold]Scheduler enabled[/bold]")

    if auth:
        console.print("[bold]Authentication enabled[/bold]")
    else:
        console.print("[dim]Auth disabled (use --auth to enable)[/dim]")

    if env:
        console.print(f"[bold]Environment: {env}[/bold]")

    # Bind-or-fail when --port was explicit; otherwise try a few neighbors.
    # Auto-incrementing past an explicit --port is a footgun for automation
    # harnesses (the kit's playwright driver kept hitting a stale leftover
    # server because havn silently moved off the requested port).
    import socket
    import sys as _sys

    explicit_port = any(arg == "--port" or arg.startswith("--port=") for arg in _sys.argv)

    def _is_busy(p: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            return s.connect_ex((host, p)) == 0

    original_port = port
    if _is_busy(port):
        if explicit_port:
            console.print(
                f"[red]Port {port} is already in use. "
                f"Stop the other process or pick a different --port.[/red]"
            )
            raise typer.Exit(code=2)
        for _ in range(10):
            port += 1
            if not _is_busy(port):
                break
        else:
            console.print(
                f"[red]No free port found in range {original_port}-{port}.[/red]"
            )
            raise typer.Exit(code=2)
        console.print(
            f"[yellow]Port {original_port} in use, using {port}. "
            f"Pass --port {original_port} to fail fast instead.[/yellow]"
        )

    pg_settings = _postgres_settings(project_dir, host, pg_port, pg_host, pg_cert, pg_key, pg_tls, proxies,
                                     pg_proxy_protocol)
    from havn.server import pgwire

    pgwire.server.serve_setup = pgwire.server.ServeSetup(
        lambda to_port, to_cert, to_key: _postgres_settings(
            project_dir, host, to_port, pg_host, pg_cert or to_cert, pg_key or to_key, pg_tls, proxies,
            pg_proxy_protocol),
        fixed=pg_port is not None,
    )
    if pg_settings is not None:
        try:
            pg_server = pgwire.start_for_serve(pg_settings)
        except pgwire.SettingsError as e:
            console.print(f"[red]PostgreSQL endpoint: {escape(str(e))}[/red]")
            raise typer.Exit(1)
        console.print(f"[bold]PostgreSQL endpoint at {pg_settings.host}:{pg_server.port}[/bold]")
        remote = not _is_loopback(pg_settings.host)
        if pg_settings.tls == "off" and remote:
            console.print(
                "[bold red]WARNING: the PostgreSQL endpoint is not encrypted.[/bold red] Passwords and data "
                "cross the network as plain text. Give --pg-cert and --pg-key, or put a TLS proxy in front "
                "and use --pg-tls proxy."
            )
        elif pg_settings.tls == "required" and not pg_server.encrypted and remote:
            console.print(
                "[yellow]The PostgreSQL endpoint has no certificate, so only programs on this machine can "
                "connect. Give --pg-cert and --pg-key to let other machines in.[/yellow]"
            )

    if not auth and not _is_loopback(host):
        console.print(
            f"[bold red]WARNING: this server is open.[/bold red] It listens on {host} without sign-in, so "
            f"everyone who can reach port {port} is an admin and can run scripts on this machine. "
            "Turn sign-in on with --auth or HAVN_AUTH=1."
        )
    console.print(f"[bold]Starting havn server at http://{host}:{port}[/bold]")

    # Sidecar lockfile so other CLI processes (havn query, havn tables, havn
    # history) can detect a running server and route through HTTP rather
    # than failing to open the warehouse (DuckDB's process-level lock blocks
    # even read-only opens from outside).
    serve_info = project_dir / ".havn" / "serve.json"
    serve_info.parent.mkdir(parents=True, exist_ok=True)
    import json as _json, os as _os
    if other is None:
        serve_info.write_text(_json.dumps({
            "host": host,
            "port": port,
            # A copy of this folder brings the file along, and has no server.
            "project": str(project_dir.resolve()),
            "pid": _os.getpid(),
            "auth": auth,
            "env": env,
        }), encoding="utf-8")
        server_key.create(project_dir)
    else:
        console.print(
            f"[yellow]Commands such as havn query keep going to the server at port {other.get('port')}, "
            "which was here first.[/yellow]"
        )
    import signal

    from havn.engine import heartbeat
    from havn.server import nightly_backup
    from havn.server.deps import _get_config, warehouse_answers

    nightly_backup.start_for_serve()

    def _ill() -> str | None:
        if scheduler is not None and not scheduler.is_alive():
            return "the scheduler has stopped"
        return warehouse_answers()

    heartbeat.start(_get_config, _ill)
    terminated = False

    def _on_sigterm(_signum, _frame):
        nonlocal terminated
        terminated = True
        raise SystemExit

    # uvicorn raises SIGTERM again once it has shut down. The default action
    # would end the process there, before the cleanup below.
    default_sigterm = signal.signal(signal.SIGTERM, _on_sigterm)
    server_app.app.state.warm_up = True
    try:
        # A browser tab keeps a stream open for as long as it is there.
        uvicorn.run(server_app.app, host=host, port=port, timeout_graceful_shutdown=_LAST_ANSWERS_S, **forwarding)
    finally:
        # From here a second SIGTERM ends the process at once.
        signal.signal(signal.SIGTERM, default_sigterm)
        try:
            if _json.loads(serve_info.read_text(encoding="utf-8")).get("pid") == _os.getpid():
                serve_info.unlink()
                server_key.drop(project_dir)
        except Exception:
            pass
        heartbeat.stop()
        nightly_backup.stop_for_serve()
        # Also when it was turned on in Settings while the server ran.
        pgwire.stop_for_serve()
        if scheduler is not None:
            # No new runs; cancel queued ones, give running ones the
            # scheduler's grace period and then stop them. Its workers are
            # daemon threads, so a run that goes on ends with the process.
            from havn.engine.scheduler import STOP_SECONDS

            scheduler.stop()
            scheduler.join(timeout=scheduler.shutdown_grace + STOP_SECONDS + 5)
        if terminated:
            # Whoever sent it (systemd, Docker) sees the signal, not an error.
            signal.raise_signal(signal.SIGTERM)


#: Seconds a stopping server gives the answers it is still writing.
_LAST_ANSWERS_S = 5


def _is_loopback(host: str) -> bool:
    import ipaddress

    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _postgres_settings(project_dir: Path, web_host: str, port, host, cert, key, tls, proxies: list[str],
                       proxy_protocol: bool | None = None):
    """The PostgreSQL endpoint as configured: options and environment first, then project.yml. None when off."""
    from havn.config import POSTGRES_TLS_MODES, PostgresEndpointConfig, load_project
    from havn.server.pgwire import PgSettings

    try:
        configured = load_project(project_dir).server.postgres
    except Exception as e:  # the server starts without a readable project.yml too
        if port is None:
            return None
        console.print(f"[yellow]Could not read server.postgres: {escape(str(e))}[/yellow]")
        configured = PostgresEndpointConfig()
    port = port if port is not None else configured.port
    if port is None:
        return None
    tls = (tls or configured.tls).lower()
    if tls not in POSTGRES_TLS_MODES:
        console.print(f"[red]--pg-tls must be one of {', '.join(POSTGRES_TLS_MODES)}[/red]")
        raise typer.Exit(1)

    def path(given, from_config):
        if given:
            return Path(given).resolve()
        if not from_config:
            return None
        return Path(from_config) if Path(from_config).is_absolute() else project_dir / from_config

    return PgSettings(
        port=port,
        host=host or configured.host or web_host,
        cert=path(cert, configured.cert),
        key=path(key, configured.key),
        tls=tls,
        trusted_proxies=list(proxies),
        proxy_protocol=configured.proxy_protocol if proxy_protocol is None else proxy_protocol,
        public_host=configured.public_host,
        public_port=configured.public_port,
    )


def _configured_proxies(project_dir: Path) -> list[str]:
    from havn.config import load_project

    try:
        return load_project(project_dir).server.trusted_proxies
    except Exception as e:  # the server starts without a readable project.yml too
        console.print(f"[yellow]Could not read server.trusted_proxies: {escape(str(e))}[/yellow]")
        return []


# --- snapshot ---


snapshot_app = typer.Typer(name="snapshot", help="Manage named snapshots of project + data state.")
app.add_typer(snapshot_app)


@snapshot_app.command("create")
@through_server(writes=True)
def snapshot_create(
    name: Annotated[Optional[str], typer.Argument(help="Snapshot name (auto-generated if omitted)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Create a named snapshot of the current project and data state."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.snapshot import create_snapshot

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        result = create_snapshot(conn, project_dir, name)
        console.print(f"[green]Snapshot '{result['name']}' created.[/green]")
        console.print(f"  Tables: {result['table_count']}, Files: {result['file_count']}")
    finally:
        conn.close()


@snapshot_app.command("list")
@through_server()
def snapshot_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """List all snapshots."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.snapshot import list_snapshots

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    if not _warehouse_exists(config, project_dir):
        console.print("[yellow]No warehouse database found.[/yellow]")
        return

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        snapshots = list_snapshots(conn)
        if not snapshots:
            console.print("[yellow]No snapshots. Create one with: havn snapshot create[/yellow]")
            return

        table = Table(title="Snapshots")
        table.add_column("Name", style="bold")
        table.add_column("Created")
        table.add_column("Tables", justify="right")
        table.add_column("Files", justify="right")
        for s in snapshots:
            sigs = s.get("table_signatures", {})
            manifest = s.get("file_manifest", {})
            table.add_row(
                s["name"],
                said(s["created_at"]),
                str(len(sigs) if isinstance(sigs, dict) else 0),
                str(len(manifest) if isinstance(manifest, dict) else 0),
            )
        console.print(table)
    finally:
        conn.close()


@snapshot_app.command("delete")
@through_server(writes=True)
def snapshot_delete(
    name: Annotated[str, typer.Argument(help="Snapshot name to delete")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Delete a snapshot."""
    from havn.config import load_project
    from havn.engine.database import ensure_meta_table, open_warehouse
    from havn.engine.snapshot import delete_snapshot

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    if not _warehouse_exists(config, project_dir):
        console.print("[red]No warehouse database found.[/red]")
        raise typer.Exit(1)

    conn = open_warehouse(config, project_dir)
    try:
        ensure_meta_table(conn)
        if delete_snapshot(conn, name):
            console.print(f"[green]Snapshot '{name}' deleted.[/green]")
        else:
            console.print(f"[red]Snapshot '{name}' not found.[/red]")
            raise typer.Exit(1)
    finally:
        conn.close()


# --- ci ---


ci_app = typer.Typer(name="ci", help="GitHub Actions CI integration.")
app.add_typer(ci_app)


@ci_app.command("generate")
def ci_generate(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Generate GitHub Actions workflows that put a data diff on every pull request."""
    from havn.engine.ci import generate_workflow

    project_dir = _resolve_project(project_dir)
    result = generate_workflow(project_dir)
    console.print(f"[green]Generated {result['path']}[/green] [dim](pull requests: build what changed, post the data diff)[/dim]")
    console.print(f"[green]Generated {result['base_path']}[/green] [dim](pushes to {result['main']}: build and upload the base warehouse)[/dim]")
    console.print()
    console.print("[bold]Next steps:[/bold]")
    console.print(f"  1. Check how {result['base_path']} builds the base: [bold]{result['build']}[/bold]")
    console.print("  2. Commit and push to your repository; the base workflow runs on the first push")
    console.print("  3. Open a pull request to see the row-level data diff as a PR comment")


@ci_app.command("comment")
def ci_comment(
    markdown: Annotated[str, typer.Option("--markdown", "-m", help="Markdown file to post (from havn branch diff --markdown)")] = "havn-data-diff.md",
    repo: Annotated[Optional[str], typer.Option("--repo", help="GitHub repo (owner/repo)")] = None,
    pr: Annotated[Optional[int], typer.Option("--pr", help="Pull request number")] = None,
) -> None:
    """Post a markdown data diff to a pull request, updating havn's earlier comment."""
    from havn.engine.ci import post_markdown_comment

    result = post_markdown_comment(markdown, repo, pr)
    if result.get("error"):
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(1)
    verb = "Updated" if result.get("updated") else "Posted"
    console.print(f"[green]{verb} the data diff on PR #{result.get('pr')}[/green]")


@ci_app.command("diff-comment")
def ci_diff_comment(
    json_path: Annotated[str, typer.Option("--json", help="Path to diff-results.json")] = "diff-results.json",
    repo: Annotated[Optional[str], typer.Option("--repo", help="GitHub repo (owner/repo)")] = None,
    pr: Annotated[Optional[int], typer.Option("--pr", help="Pull request number")] = None,
) -> None:
    """Post a formatted diff comment to a GitHub pull request."""
    from havn.engine.ci import post_diff_comment

    result = post_diff_comment(json_path, repo, pr)
    if result.get("error"):
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(1)
    console.print(f"[green]Posted diff comment to PR #{result.get('pr')}[/green]")


# --- secrets ---

secrets_app = typer.Typer(name="secrets", help="Manage .env secrets.")
app.add_typer(secrets_app)


@secrets_app.command("list")
def secrets_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """List all secrets (keys only, values masked)."""
    from havn.engine.secrets import list_secrets

    project_dir = _resolve_project(project_dir)
    secrets = list_secrets(project_dir)

    if not secrets:
        console.print("[yellow]No secrets found. Add them to .env[/yellow]")
        return

    table = Table(title="Secrets")
    table.add_column("Key", style="bold")
    table.add_column("Value (masked)")
    table.add_column("Set?")
    for s in secrets:
        table.add_row(s["key"], s["masked_value"], "[green]Yes[/green]" if s["is_set"] else "[red]No[/red]")
    console.print(table)


@secrets_app.command("set")
def secrets_set(
    key: Annotated[str, typer.Argument(help="Secret key")],
    value: Annotated[str, typer.Argument(help="Secret value")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Set or update a secret in .env."""
    from havn.engine.secrets import set_secret

    project_dir = _resolve_project(project_dir)
    try:
        set_secret(project_dir, key, value)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    console.print(f"[green]Secret '{key}' set.[/green]")


@secrets_app.command("delete")
def secrets_delete(
    key: Annotated[str, typer.Argument(help="Secret key")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Delete a secret from .env."""
    from havn.engine.secrets import delete_secret

    project_dir = _resolve_project(project_dir)
    if delete_secret(project_dir, key):
        console.print(f"[green]Secret '{key}' deleted.[/green]")
    else:
        console.print(f"[red]Secret '{key}' not found.[/red]")
        raise typer.Exit(1)


# --- users ---

users_app = typer.Typer(name="users", help="Manage platform users.")
app.add_typer(users_app)


@users_app.command("list")
@through_server()
def users_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Print the users as JSON, for a script to read")] = False,
) -> None:
    """List all users."""
    from havn.config import load_project
    from havn.engine.auth import list_users
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    conn = open_warehouse(config, project_dir)
    try:
        users = list_users(conn)
        if json_output:
            import json

            plain(json.dumps(users, ensure_ascii=False))
            return
        if not users:
            console.print("[yellow]No users. Create one with: havn users create <username> <password>[/yellow]")
            return

        table = Table(title="Users")
        table.add_column("Username", style="bold")
        table.add_column("Role")
        table.add_column("Display Name")
        table.add_column("Last Login")
        for u in users:
            role_style = {"admin": "red", "editor": "yellow", "viewer": "green"}.get(u["role"], "")
            table.add_row(
                u["username"],
                f"[{role_style}]{u['role']}[/{role_style}]",
                u["display_name"] or "",
                said(u["last_login"]) or "never",
            )
        console.print(table)
    finally:
        conn.close()


@users_app.command("create")
def users_create(
    username: Annotated[str, typer.Argument(help="Username")],
    password: Annotated[Optional[str], typer.Argument(help="Password (at least 8 characters); other users of the machine can see it here, so prefer --password-stdin")] = None,
    role: Annotated[str, typer.Option("--role", "-r", help="Role: admin, editor, viewer")] = "viewer",
    password_stdin: Annotated[bool, typer.Option("--password-stdin", help="Read the password from standard input")] = False,
    attribute: Annotated[Optional[list[str]], typer.Option("--attribute", "-a", help="Attribute as key=value, for example simple_only=true (repeatable)")] = None,
    no_python: Annotated[bool, typer.Option("--no-python", help="For an editor: SQL only, so that masks hold for them everywhere")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Create a new user."""
    from havn.config import load_project
    from havn.engine.audit import log_from_command_line
    from havn.engine.auth import (
        MIN_PASSWORD_LENGTH,
        create_user,
        normalize_attributes,
        set_user_attributes,
    )
    from havn.engine.database import open_warehouse

    attributes: dict[str, str] = {}
    for given in attribute or []:
        key, eq, value = given.partition("=")
        key = key.strip().lower()
        if not eq or key in attributes:
            why = "is given twice" if eq else "must be key=value"
            console.print(f"[red]--attribute {escape(given)} {why}.[/red]")
            raise typer.Exit(1)
        attributes[key] = value.strip()
    if no_python:
        attributes["no_python"] = "true"
    try:
        attributes = normalize_attributes(attributes)
    except ValueError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    if password_stdin == (password is not None):
        console.print("[red]Give the password either as an argument or with --password-stdin.[/red]")
        raise typer.Exit(1)
    if password_stdin:
        import sys

        password = sys.stdin.read().rstrip("\r\n")
    if len(password) < MIN_PASSWORD_LENGTH:
        console.print(f"[red]Password must be at least {MIN_PASSWORD_LENGTH} characters.[/red]")
        raise typer.Exit(1)
    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    conn = open_warehouse(config, project_dir)
    try:
        # One transaction: an account meant to be limited by an attribute
        # must not exist without it.
        conn.begin()
        user = create_user(conn, username, password, role)
        if attributes:
            set_user_attributes(conn, username, attributes)
        log_from_command_line(conn, "user_create", username, " ".join([f"role={role}", *(f"{k}={v}" for k, v in attributes.items())]))
        conn.commit()
        console.print(f"[green]User '{user['username']}' created with role '{user['role']}'[/green]")
        from havn.engine.no_python import is_no_python

        if role == "editor" and not is_no_python({"role": role, "attributes": attributes}):
            console.print("[yellow]This role can read everything, masked or not, since it can run Python.[/yellow] "
                          "[dim]--no-python takes that away.[/dim]")
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    finally:
        conn.close()


@users_app.command("delete")
def users_delete(
    username: Annotated[str, typer.Argument(help="Username to delete")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Delete a user."""
    from havn.config import load_project
    from havn.engine.audit import log_from_command_line
    from havn.engine.auth import LastAdminError, delete_user
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)
    conn = open_warehouse(config, project_dir)
    try:
        if delete_user(conn, username):
            from havn.engine.query_store import remove_person

            log_from_command_line(conn, "user_delete", username)

            remove_person(project_dir, username)
            console.print(f"[green]User '{username}' deleted.[/green]")
        else:
            console.print(f"[red]User '{username}' not found.[/red]")
            raise typer.Exit(1)
    except LastAdminError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    finally:
        conn.close()
