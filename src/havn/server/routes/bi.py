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

from havn.server.deps import DbConnReadOnly, _require_permission

router = APIRouter()

DATABASE_NAME = "havn"


def _postgres(request: Request) -> dict:
    """Where the PostgreSQL endpoint is, as someone at ``request``'s address would reach it."""
    from havn.server import pgwire
    from havn.server.pgwire.server import is_loopback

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


def _require_postgres(request: Request) -> dict:
    postgres = _postgres(request)
    if not postgres["enabled"]:
        raise HTTPException(
            409, "The PostgreSQL endpoint is not running. Start havn with --pg-port to connect Power BI or Tableau.",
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
    """The tables and views an outside tool can open, each model with its description."""
    _require_permission(request, "read")
    from havn.engine.transform import discover_all_models
    from havn.server.deps import _get_project_dir

    try:
        described = {m.full_name.lower(): m.description for m in discover_all_models(_get_project_dir())}
    except Exception:
        described = {}
    rows = conn.execute(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema <> 'information_schema' "
        "AND table_schema NOT LIKE '\\_havn%' ESCAPE '\\' ORDER BY 1, 2"
    ).fetchall()
    return {"tables": [
        {"schema": schema, "name": name, "description": described.get(f"{schema}.{name}".lower()) or ""}
        for schema, name in rows
    ]}


@router.get("/api/bi/tableau.tds")
def tableau_file(request: Request, conn: DbConnReadOnly, schema: str, table: str) -> Response:
    """A Tableau data source file for one table: opening it starts Tableau on that table."""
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
