"""Google Sheets connector — imports spreadsheet data via CSV export."""

from __future__ import annotations

import re
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, literal


_LINK = re.compile(r"docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)")
_GID = re.compile(r"[#?&]gid=(\d+)")

#: What a request gets instead of rows when the spreadsheet is not shared.
NOT_SHARED = "Google asks for a login: the spreadsheet is not shared with everyone who has the link"


def _address(config: dict[str, Any]) -> tuple[str, str, str]:
    """``(id, parameter, value)``: the spreadsheet, and the sheet by its name or by the number in a link.

    ``spreadsheet_id`` may be the whole link from the browser, which names the
    sheet that was open when it was copied.
    """
    given = str(config.get("spreadsheet_id") or "").strip()
    link, gid = _LINK.search(given), _GID.search(given)
    if link and gid and not config.get("sheet_name"):
        return link.group(1), "gid", gid.group(1)
    return link.group(1) if link else given, "sheet", config.get("sheet_name") or "Sheet1"


@register_connector
class GoogleSheetsConnector(BaseConnector):
    name = "google_sheets"
    display_name = "Google Sheets"
    description = "Import data from a public or shared Google Sheets spreadsheet."
    default_schedule = "0 */4 * * *"  # every 4 hours

    params = [
        ParamSpec("spreadsheet_id", "Google Sheets ID, or the whole link", example="1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms"),
        ParamSpec("sheet_name", "Sheet/tab name", required=False, default="Sheet1", example="Sheet1"),
        ParamSpec("table_name", "Target table name", required=False, example="sales_data"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        from urllib.parse import quote
        from urllib.request import urlopen

        spreadsheet_id, by, sheet = _address(config)
        if not spreadsheet_id:
            return {"success": False, "error": "spreadsheet_id is required"}

        url = (
            f"https://docs.google.com/spreadsheets/d/{quote(spreadsheet_id, safe='')}"
            f"/gviz/tq?tqx=out:csv&{by}={quote(sheet, safe='')}"
        )
        try:
            with urlopen(url, timeout=15) as resp:
                # Read just the header to verify access
                first_line = resp.readline()
                if first_line.lstrip()[:1] == b"<":
                    return {"success": False, "code": "not_shared", "error": NOT_SHARED}
                if first_line:
                    return {"success": True}
                return {"success": False, "error": "Empty response"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        sheet = config.get("sheet_name", "Sheet1")
        table_name = config.get("table_name") or sheet.lower().replace(" ", "_")
        return [DiscoveredResource(name=table_name, description=f"Sheet: {sheet}")]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")
        for t in tables:
            validate_identifier(t, "table name")

        spreadsheet_id, by, sheet = _address(config)
        table_name = tables[0] if tables else config.get("table_name") or sheet.lower().replace(" ", "_")
        validate_identifier(table_name, "table name")

        return f'''\
"""Auto-generated Google Sheets ingest script.

Imports data from spreadsheet {comment(spreadsheet_id)} (sheet: {comment(sheet)})
into {target_schema}.{table_name}.
"""

import os
import tempfile
from urllib.parse import quote
from urllib.request import urlopen

spreadsheet_id = {literal(spreadsheet_id)}
sheet_name = {literal(sheet)}

url = (
    f"https://docs.google.com/spreadsheets/d/{{quote(spreadsheet_id, safe='')}}"
    f"/gviz/tq?tqx=out:csv&{by}={{quote(sheet_name, safe='')}}"
)

print(f"Fetching Google Sheet: {{sheet_name}}...")
with urlopen(url, timeout=30) as resp:
    csv_data = resp.read()
if csv_data.lstrip()[:1] == b"<":
    raise RuntimeError({literal(NOT_SHARED)})

# Write to temp file for DuckDB
with tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False) as f:
    f.write(csv_data)
    tmp_path = f.name

db.execute("CREATE SCHEMA IF NOT EXISTS {target_schema}")
db.execute(f"""
    CREATE OR REPLACE TABLE {target_schema}.{table_name} AS
    SELECT * FROM read_csv('{{tmp_path}}', auto_detect=true)
""")

os.unlink(tmp_path)
rows = db.execute("SELECT COUNT(*) FROM {target_schema}.{table_name}").fetchone()[0]
print(f"Loaded {{rows}} rows into {target_schema}.{table_name}")
'''
