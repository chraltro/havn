"""Tripletex: customers, invoices and the general ledger of a Norwegian company."""

from __future__ import annotations

import ipaddress
import os
import re
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)

_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


#: Set by whoever runs havn, to demonstrate against a stand-in for Tripletex.
SERVER_VARIABLE = "HAVN_TRIPLETEX_URL"
_ONE_LABEL = re.compile(r"^[a-z]([a-z0-9_-]*[a-z0-9])?$")


def test_server(required: bool = False) -> str | None:
    """The address in ``HAVN_TRIPLETEX_URL``, which every request goes to instead of Tripletex, or None.

    The token is sent there, so plain http is accepted only for this machine
    and for a host name without dots, which is a container on the same
    network. ``required`` is for the script of a source that was connected
    to such a server: without the address it must not turn to Tripletex.
    """
    url = os.environ.get(SERVER_VARIABLE, "").strip()
    if not url:
        if required:
            raise ValueError(f"This source was connected to a test server, and {SERVER_VARIABLE} is not set")
        return None
    refused = ValueError(f"{SERVER_VARIABLE} must be an https address, or http for this machine or a host name without dots")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - raises for one that is not a number
    except ValueError:
        raise refused from None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password or parts.query or parts.fragment:
        raise refused
    if parts.scheme == "http" and not _ONE_LABEL.match(host):
        try:
            near = ipaddress.ip_address(host).is_loopback
        except ValueError:
            near = False
        if not near:
            raise refused
    return url.rstrip("/")


test_server.__test__ = False  # not a test, whatever pytest makes of the name


def _start_date(config: dict[str, Any]) -> date:
    """The first day to load; by default 1 January two years ago, which gives a full year to compare with."""
    raw = str(config.get("start_date") or "").strip()
    return date.fromisoformat(raw) if raw else date(date.today().year - 2, 1, 1)


def _mode(config: dict[str, Any]) -> str:
    return str(config.get("auth_mode") or "api_token")


@register_connector
class TripletexConnector(BaseConnector):
    name = "tripletex"
    display_name = "Tripletex"
    description = "Import everything a company has in Tripletex: customers, invoices, the general ledger, orders, projects, payroll and more."
    default_schedule = "0 5 * * *"
    can_leave_out = True
    params = [
        ParamSpec("auth_mode", "api_token for a token made in Tripletex, or consumer_token for a commercial integration",
                  required=False, default="api_token", param_type="enum", enum_values=["api_token", "consumer_token"]),
        ParamSpec("api_token", "API token from Company > API tokens in Tripletex (auth_mode api_token)",
                  required=False, secret=True),
        ParamSpec("consumer_token", "Consumer token issued by Tripletex (auth_mode consumer_token)",
                  required=False, secret=True),
        ParamSpec("employee_token", "Employee token from the company's user (auth_mode consumer_token)",
                  required=False, secret=True),
        ParamSpec("environment", "production, or test for a Tripletex test account",
                  required=False, default="production", param_type="enum", enum_values=["production", "test"]),
        ParamSpec("company_id", "For an accounting office: the id of the client whose books to load, as Tripletex lists it "
                  "for the token. Empty or 0 for the token's own company",
                  required=False, pattern=r"^\s*\d{1,12}\s*$", example="0"),
        ParamSpec("start_date", "First day to load, YYYY-MM-DD (default: 1 January two years ago)",
                  required=False, example="2024-01-01"),
    ]

    def _checked(self, config: dict[str, Any]) -> tuple[dict, Any]:
        """The result of :meth:`test_connection`, and the client it used (None when nothing was asked)."""
        from havn.connectors.tripletex_client import (
            BASE_URLS,
            Tripletex,
            TripletexError,
        )

        try:
            _start_date(config)
        except ValueError:
            return {"success": False, "code": "bad_date", "error": "start_date must be a date such as 2024-01-31"}, None
        needed = ("api_token",) if _mode(config) == "api_token" else ("consumer_token", "employee_token")
        tokens = {name: str(config.get(name) or "") for name in needed}
        missing = [name for name, value in tokens.items() if not value.strip()]
        if missing:
            return {"success": False, "code": "token_missing", "error": f"{' and '.join(missing)} is required"}, None
        try:
            base = test_server() or BASE_URLS[config.get("environment") or "production"]
        except ValueError as e:
            return {"success": False, "error": str(e)}, None
        # Someone is waiting for this answer, so a long rate limit is reported instead of sat out.
        client = Tripletex(base, **tokens, max_wait=5, company_id=config.get("company_id") or 0)
        try:
            client.check()
        except TripletexError as e:
            return {"success": False, "code": e.reason, "error": str(e)}, client
        return {"success": True}, client

    def on_test_server(self) -> bool:
        """Whether requests go to a stand-in that whoever runs havn has set up, and not to Tripletex."""
        try:
            return test_server() is not None
        except ValueError:
            return True

    def test_connection(self, config: dict[str, Any]) -> dict:
        return self._checked(config)[0]

    def account(self, config: dict[str, Any]) -> dict:
        """:meth:`test_connection`, and whose books the login opens.

        ``company`` is the one ``config`` picks, ``clients`` the ones an
        accounting office's token opens instead of, or besides, its own. Each is
        ``{"id", "name", "org_number"}``. What Tripletex refuses to tell is left out.
        """
        from havn.connectors.tripletex_client import TripletexError

        result, client = self._checked(config)
        out = {**result, "company": None, "clients": []}
        # An office's token may not read the office's own books, and is a working token all the same.
        if client is None or not (result["success"] or result["code"] in ("forbidden", "not_all_vouchers")):
            return out
        for key, ask in (("company", client.company), ("clients", client.clients)):
            try:
                out[key] = ask()
            except TripletexError:
                continue
        if client.company_id:
            wanted = str(client.company_id)
            out["company"] = next((c for c in out["clients"] if c["id"] == wanted),
                                  {"id": wanted, "name": None, "org_number": None})
        return out

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        from havn.connectors.tripletex_client import TABLES
        from havn.connectors.tripletex_tables import tables

        return [DiscoveredResource(name=t.name, schema="landing", description=t.en, suggested=t.name in TABLES) for t in tables().values()]

    def needs(self, table: str) -> set[str]:
        from havn.connectors.tripletex_client import DATED

        return {"id", *([DATED[table]] if table in DATED else [])}

    def known_tables(self) -> dict[str, dict]:
        from havn.connectors.tripletex_tables import GROUPS, about_persons, tables

        return {t.name: {"label": {"nb": t.nb, "en": t.en}, "group": dict(zip(("nb", "en"), GROUPS[t.group])), "persons": about_persons(t)}
                for t in tables().values()}

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        from havn.connectors.tripletex_client import BASE_URLS, TABLES
        from havn.connectors.tripletex_tables import tables as every_table

        validate_identifier(target_schema, "target schema")
        chosen = [t for t in every_table() if t in (tables or TABLES)]
        if not chosen:
            raise ValueError(f"Unknown Tripletex tables: {', '.join(tables)}")
        base = BASE_URLS[config.get("environment") or "production"]
        start = _start_date(config)
        tokens = ["api_token"] if _mode(config) == "api_token" else ["consumer_token", "employee_token"]
        login = []
        for name in tokens:
            ref = _REF.match(str(config.get(name) or ""))
            # Never the value itself, should a caller pass one.
            key = ref.group(1) if ref else f"TRIPLETEX_{name.upper()}"
            login.append(f'    {name}=os.environ.get("{key}", ""),')
        company = int(str(config.get("company_id") or "").strip() or 0)
        if company:
            login.append(f"    company_id={company},")
        # Asked for at every load, so a scheduled one follows the variable too.
        elsewhere = test_server() is not None
        return "\n".join([
            '"""Loads tables from Tripletex. Generated by the tripletex connector.',
            "",
            "How it is done is in havn, so a correction there reaches this script. Each load",
            "fetches the last three months again, and older months with an unpaid invoice.",
            "Once a week it fetches everything, which finds what was corrected further back.",
            'To change that, give load() recent_months or everything_every_days.',
            '"""',
            "",
            "import os",
            "from datetime import date",
            "",
            "from havn.connectors.tripletex_client import Tripletex, load",
            "",
            "client = Tripletex(",
            f'    "${{{SERVER_VARIABLE}}}",' if elsewhere else f'    "{base}",',
            *login,
            ")",
            "# To load further back, change the date.",
            f"start = date({start.year}, {start.month}, {start.day})",
            "tables = [",
            *[f'    "{name}",' for name in chosen],
            "]",
            "",
            f'load(db, tables, "{target_schema}", client, start, every_column=True)',
            "",
        ])

    def carried_over(self, script: str) -> dict[str, Any]:
        found = re.search(r"^start = date\((\d{4}), (\d{1,2}), (\d{1,2})\)", script, re.MULTILINE)
        return {"start_date": date(*map(int, found.groups())).isoformat()} if found else {}

    def has_own_copy(self, script: str) -> bool:
        return "class TripletexError(" in script
