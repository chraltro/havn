"""Tripletex: customers, invoices and the general ledger of a Norwegian company."""

from __future__ import annotations

import inspect
import re
from datetime import date
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)

_DESCRIPTIONS = {
    "tripletex_customer": "Customers, inactive ones included",
    "tripletex_invoice": "Outgoing invoices and credit notes",
    "tripletex_ledger_account": "The chart of accounts",
    "tripletex_ledger_posting": "Postings in the general ledger",
}
_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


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
    description = "Import customers, invoices and the general ledger from Tripletex."
    default_schedule = "0 5 * * *"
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
        # Someone is waiting for this answer, so a long rate limit is reported instead of sat out.
        client = Tripletex(BASE_URLS[config.get("environment") or "production"], **tokens, max_wait=5,
                           company_id=config.get("company_id") or 0)
        try:
            client.check()
        except TripletexError as e:
            return {"success": False, "code": e.reason, "error": str(e)}, client
        return {"success": True}, client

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
        return [DiscoveredResource(name=n, schema="landing", description=d) for n, d in _DESCRIPTIONS.items()]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        from havn.connectors import tripletex_client
        from havn.connectors.tripletex_client import BASE_URLS, TABLES

        validate_identifier(target_schema, "target schema")
        chosen = [t for t in TABLES if t in (tables or TABLES)]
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
        lines = [
            "import os",
            "",
            "client = Tripletex(",
            f'    "{base}",',
            *login,
            ")",
            f"start = date({start.year}, {start.month}, {start.day})",
            "end = datetime.now(timezone.utc).date() + timedelta(days=1)",
            "",
            "# Everything is fetched before a table is replaced, so a failed load leaves the last one in place.",
            "rows = {",
            *[f'    "{name}": client.rows("{name}", start, end),' for name in chosen],
            "}",
            "",
            f'db.execute("CREATE SCHEMA IF NOT EXISTS {target_schema}")',
        ]
        for name in chosen:
            # Written out in full: the DAG finds the tables a script creates by reading its text.
            columns = ", ".join(f"{c} {t}" for c, t in TABLES[name])
            lines += [
                "",
                f'db.execute("CREATE OR REPLACE TABLE {target_schema}.{name} ({columns})")',
                f'fill(db, "{target_schema}.{name}", rows["{name}"])',
            ]
        return (
            "# Auto-generated by the tripletex connector.\n"
            "# Loads everything dated from the start date to today. To load further\n"
            "# back, change `start` near the end of this file.\n\n"
            + inspect.getsource(tripletex_client)
            + "\n\n"
            + "\n".join(lines)
            + "\n"
        )
