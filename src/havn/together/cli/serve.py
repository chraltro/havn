"""``havn serve`` where people sign in, and where Power BI and Tableau get in."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Optional

import typer
from rich.markup import escape

from havn.cli import app, console, resolve_project
from havn.cli.serve import Serving, run

if TYPE_CHECKING:
    from havn.together.pgwire import PgSettings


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
    project_dir = resolve_project(project_dir)
    proxies = trusted_proxy or _configured_proxies(project_dir)
    postgres = Postgres(pg_port, pg_host, pg_cert, pg_key, pg_tls, pg_proxy_protocol)
    run(Serving(project_dir, host=host, port=port, watch=watch_files, schedule=scheduler_on, env=env, auth=auth,
                proxies=proxies, beside=[SignIn(), postgres]))


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _configured_proxies(project_dir: Path) -> list[str]:
    from havn.config import load_project

    try:
        return load_project(project_dir).server.trusted_proxies
    except Exception as e:  # the server starts without a readable project.yml too
        console.print(f"[yellow]Could not read server.trusted_proxies: {escape(str(e))}[/yellow]")
        return []


class SignIn:
    """Says whether people sign in, and warns when nobody does on a server others can reach."""

    def start(self, serving: Serving) -> None:
        if serving.auth:
            console.print("[bold]Authentication enabled[/bold]")
            return
        console.print("[dim]Auth disabled (use --auth to enable)[/dim]")
        if not _is_loopback(serving.host):
            console.print(
                f"[bold red]WARNING: this server is open.[/bold red] It listens on {serving.host} without sign-in, so "
                f"everyone who can reach port {serving.port} is an admin and can run scripts on this machine. "
                "Turn sign-in on with --auth or HAVN_AUTH=1."
            )

    def stop(self) -> None:
        pass


class Postgres:
    """The PostgreSQL endpoint beside the web page, when a port for it is given."""

    def __init__(self, port: int | None, host: str | None, cert: Path | None, key: Path | None, tls: str | None,
                 proxy_protocol: bool | None) -> None:
        self.port, self.host, self.cert, self.key, self.tls = port, host, cert, key, tls
        self.proxy_protocol = proxy_protocol

    def start(self, serving: Serving) -> None:
        from havn.together import pgwire

        def settings(port, cert, key) -> PgSettings | None:
            return postgres_settings(serving.project_dir, serving.host, port, self.host, cert, key, self.tls,
                                     serving.proxies, self.proxy_protocol)

        # Turned on in Settings while the server runs, it has what was given here.
        pgwire.server.serve_setup = pgwire.server.ServeSetup(
            lambda port, cert, key: settings(port, self.cert or cert, self.key or key), fixed=self.port is not None)
        given = settings(self.port, self.cert, self.key)
        if given is None:
            return
        try:
            server = pgwire.start_for_serve(given)
        except pgwire.SettingsError as e:
            console.print(f"[red]PostgreSQL endpoint: {escape(str(e))}[/red]")
            raise typer.Exit(1)
        console.print(f"[bold]PostgreSQL endpoint at {given.host}:{server.port}[/bold]")
        if _is_loopback(given.host):
            return
        if given.tls == "off":
            console.print(
                "[bold red]WARNING: the PostgreSQL endpoint is not encrypted.[/bold red] Passwords and data "
                "cross the network as plain text. Give --pg-cert and --pg-key, or put a TLS proxy in front "
                "and use --pg-tls proxy."
            )
        elif given.tls == "required" and not server.encrypted:
            console.print(
                "[yellow]The PostgreSQL endpoint has no certificate, so only programs on this machine can "
                "connect. Give --pg-cert and --pg-key to let other machines in.[/yellow]"
            )

    def stop(self) -> None:
        from havn.together import pgwire

        # Also when it was turned on in Settings while the server ran.
        pgwire.stop_for_serve()


def postgres_settings(project_dir: Path, web_host: str, port, host, cert, key, tls, proxies: list[str],
                      proxy_protocol: bool | None = None) -> PgSettings | None:
    """The PostgreSQL endpoint as configured: options and environment first, then project.yml. None when off."""
    from havn.config import POSTGRES_TLS_MODES, PostgresEndpointConfig, load_project
    from havn.together.pgwire import PgSettings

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

    def path(given: Any, from_config: str | None) -> Path | None:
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
