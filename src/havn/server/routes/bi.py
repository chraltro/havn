"""Connection details and "open in" files for Power BI, Tableau and Excel.

The data itself is served elsewhere: the PostgreSQL endpoint
(``havn.server.pgwire``) for Power BI and Tableau, the OData feed for Excel.
These routes tell a signed-in person where those are and hand out the small
files the tools open. The files hold an address and a table name, never a
password: the tool asks for it.
"""

from __future__ import annotations

import json
import re
from xml.sax.saxutils import quoteattr

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from havn.server import pgwire
from havn.server.deps import DbConnReadOnly, _clear_config_cache, _require_permission, log_audit_shared
from havn.server.pgwire.server import is_loopback

router = APIRouter()

DATABASE_NAME = "havn"


def _postgres(request: Request) -> dict:
    """Where the PostgreSQL endpoint is, as someone at ``request``'s address would reach it."""
    server = pgwire.active()
    if server is None:
        return {"enabled": False}
    settings = server.settings
    return {
        "enabled": True,
        "host": settings.public_host or request.url.hostname or settings.host,
        "port": settings.public_port or server.port,
        "database": DATABASE_NAME,
        # Whether a connection from another machine is encrypted, and so allowed at all.
        "encrypted": server.encrypted or settings.tls == "proxy",
        "tls": settings.tls,
        "local_only": is_loopback(settings.host)
        or (settings.tls == "required" and not server.encrypted),
    }


def reachable(request: Request) -> bool:
    """Whether Power BI or Tableau on the caller's own machine gets through to the PostgreSQL endpoint."""
    from havn.server.pgwire.server import is_loopback

    postgres = _postgres(request)
    return postgres["enabled"] and (not postgres["local_only"] or is_loopback(request.url.hostname or ""))


def _require_postgres(request: Request) -> dict:
    postgres = _postgres(request)
    if not postgres["enabled"]:
        raise HTTPException(
            409, "Power BI and Tableau are not turned on for this server. An administrator turns them on in Settings.",
        )
    return postgres


def _file_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._") or "havn"


@router.get("/api/bi/connection")
def connection(request: Request) -> dict:
    """What to type into a BI tool to reach this warehouse as the signed-in person."""
    user = _require_permission(request, "read")
    return {
        "username": user["username"],
        "postgres": _postgres(request),
        "odata": {"url": f"{request.url.scheme}://{request.url.netloc}/odata/"},
    }


class EndpointSwitch(BaseModel):
    on: bool
    port: int = Field(5433, ge=1, le=65535)
    cert: str = Field("", max_length=1000)
    key: str = Field("", max_length=1000)


def _may_switch(request: Request) -> dict:
    """Administrators only, and in person: the switch opens a port."""
    user = _require_permission(request, "manage_users")
    if user.get("agent"):
        raise HTTPException(403, "An administrator turns this on and off")
    return user


def _endpoint(request: Request) -> dict:
    """The endpoint as the switch in Settings shows it."""
    from havn.config import PostgresEndpointConfig, load_project
    from havn.server.deps import _get_project_dir

    try:
        configured = load_project(_get_project_dir()).server.postgres
    except Exception:
        configured = PostgresEndpointConfig()
    setup, active = pgwire.server.serve_setup, pgwire.active()
    fixed_by = None
    if setup is None:
        fixed_by = "This server was not started with havn serve, so the port is not opened from here."
    elif setup.fixed:
        fixed_by = "The port was given when the server was started (--pg-port or HAVN_PG_PORT), and is changed there."
    return {
        "on": active is not None,
        "port": active.port if active is not None else configured.port or 5433,
        "cert": configured.cert or "",
        "key": configured.key or "",
        "fixed_by": fixed_by,
        "postgres": _postgres(request),
    }


@router.get("/api/bi/endpoint")
def endpoint(request: Request) -> dict:
    """Whether Power BI and Tableau can connect, and what the switch would do."""
    _may_switch(request)
    return _endpoint(request)


@router.put("/api/bi/endpoint")
def switch_endpoint(body: EndpointSwitch, request: Request) -> dict:
    """Open or close the port Power BI and Tableau connect to, now and at the next start."""
    user = _may_switch(request)
    from havn import yamlio
    from havn.server.deps import _get_project_dir

    refused = _endpoint(request)["fixed_by"]
    if refused:
        raise HTTPException(409, refused)
    project_dir = _get_project_dir()
    path = project_dir / "project.yml"
    try:
        yamlio.check_editable(path)
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, f"project.yml cannot be read, so nothing was changed: {e}")
    cert, key = body.cert.strip(), body.key.strip()
    try:
        settings = None
        if body.on:
            settings = pgwire.server.serve_setup.settings(
                body.port, *((project_dir / name if name else None) for name in (cert, key)))
        pgwire.server.switch(settings)
    except pgwire.SettingsError as e:
        raise HTTPException(400, str(e))
    with yamlio.edit_yaml(path) as raw:
        postgres = yamlio.ensure_map(yamlio.ensure_map(raw, "server"), "postgres")
        if body.on:
            yamlio.set_value(postgres, "port", body.port)
            for name, value in (("cert", cert), ("key", key)):
                if value:
                    yamlio.set_value(postgres, name, value)
                else:
                    yamlio.delete_key(postgres, name)
        else:
            yamlio.delete_key(postgres, "port")
            if not postgres:
                yamlio.delete_key(raw, "server", "postgres")
            if not raw["server"]:
                yamlio.delete_key(raw, "server")
    _clear_config_cache()
    log_audit_shared(
        user=user["username"], action="config_change", resource="server.postgres",
        detail=f"on, port {body.port}" if body.on else "off",
        ip_address=request.client.host if request.client else None,
    )
    return _endpoint(request)


@router.get("/api/bi/powerbi.pbids")
def powerbi_file(request: Request, mode: str = "DirectQuery") -> Response:
    """A Power BI data source file: opening it starts Power BI Desktop on this warehouse.

    The format has no place for a table, so Power BI shows its navigator and
    the person picks there.
    """
    _require_permission(request, "read")
    postgres = _require_postgres(request)
    if mode not in ("DirectQuery", "Import"):
        raise HTTPException(400, "mode must be DirectQuery or Import")
    body = {
        "version": "0.1",
        "connections": [{
            "details": {
                "protocol": "postgresql",
                "address": {"server": f"{postgres['host']}:{postgres['port']}", "database": postgres["database"]},
            },
            "options": {},
            "mode": mode,
        }],
    }
    return Response(
        json.dumps(body, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{_file_name(postgres["host"])}.pbids"'},
    )


@router.get("/api/bi/tables")
def tables(request: Request, conn: DbConnReadOnly) -> dict:
    """The tables and views an outside tool can open, each model with its description and the saved answers that show it.

    ``kept`` is how many are left out for this person, because they hold numbers about people.
    """
    user = _require_permission(request, "read")
    from havn.engine.wizard.small_groups import kept_in
    from havn.engine.wizard.answers import titles_by_table
    from havn.engine.transform import discover_all_models
    from havn.server.deps import _get_project_dir

    try:
        described = {m.full_name.lower(): m.description for m in discover_all_models(_get_project_dir())}
    except Exception:
        described = {}
    shown_in = titles_by_table(_get_project_dir())
    rows = conn.execute(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema <> 'information_schema' "
        "AND table_schema NOT LIKE '\\_havn%' ESCAPE '\\' ORDER BY 1, 2"
    ).fetchall()
    kept = kept_in(conn, _get_project_dir(), user)
    left_out = {(schema, name) for schema, name in rows if kept((schema, name))}
    return {"kept": len(left_out), "tables": [
        {"schema": schema, "name": name, "description": described.get(f"{schema}.{name}".lower()) or "",
         "answers": shown_in.get(f"{schema}.{name}".lower()) or []}
        for schema, name in rows if (schema, name) not in left_out
    ]}


@router.get("/api/bi/tableau.tds")
def tableau_file(request: Request, conn: DbConnReadOnly, schema: str, table: str) -> Response:
    """A Tableau data source file for one table: opening it starts Tableau on that table."""
    from havn.engine.wizard.small_groups import REFUSED, kept_in
    from havn.server.deps import _get_project_dir

    user = _require_permission(request, "read")
    postgres = _require_postgres(request)
    found = conn.execute(
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = ? AND table_name = ? "
        "AND table_schema NOT LIKE '\\_havn%' ESCAPE '\\'",
        [schema, table],
    ).fetchone()
    if not found:
        raise HTTPException(404, f"No table {schema}.{table}")
    if kept_in(conn, _get_project_dir(), user)((schema, table)):
        raise HTTPException(403, REFUSED)

    def bracket(name: str) -> str:
        return "[" + name.replace("]", "]]") + "]"

    link = "postgres.havn"
    attributes = {
        "authentication": "username-password",
        "class": "postgres",
        "dbname": postgres["database"],
        "odbc-native-protocol": "yes",
        "one-time-sql": "",
        "port": str(postgres["port"]),
        "server": postgres["host"],
        "username": user["username"],
    }
    if postgres["encrypted"]:
        attributes["sslmode"] = "require"
    connection_xml = " ".join(f"{key}={quoteattr(value)}" for key, value in attributes.items())
    body = (
        "<?xml version='1.0' encoding='utf-8' ?>\n"
        f"<datasource formatted-name={quoteattr(f'{schema}.{table}')} inline='true' version='18.1' "
        "xmlns:user='http://www.tableausoftware.com/xml/user'>\n"
        "  <connection class='federated'>\n"
        "    <named-connections>\n"
        f"      <named-connection caption={quoteattr(postgres['host'])} name={quoteattr(link)}>\n"
        f"        <connection {connection_xml} />\n"
        "      </named-connection>\n"
        "    </named-connections>\n"
        f"    <relation connection={quoteattr(link)} name={quoteattr(table)} "
        f"table={quoteattr(bracket(schema) + '.' + bracket(table))} type='table' />\n"
        "  </connection>\n"
        "</datasource>\n"
    )
    return Response(
        body,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{_file_name(f"{schema}.{table}")}.tds"'},
    )
