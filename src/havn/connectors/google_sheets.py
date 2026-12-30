"""Google Sheets connector — imports spreadsheet data via CSV export."""

from __future__ import annotations

import logging
import re
import zipfile
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, literal, tables_code
from havn.engine.utils import plain_name

logger = logging.getLogger("havn.connectors")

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


def sheet_in(table: str) -> str:
    """The sheet that ``Budget: Q1`` is about, and nothing for the name of a spreadsheet with one sheet."""
    return table.partition(": ")[2]


def _sheets(spreadsheet_id: str) -> list[str]:
    """The names of the sheets, or none when Google does not give the whole file away."""
    from urllib.parse import quote
    from urllib.request import urlopen

    from havn.connectors.spreadsheet_reader import MAX_BYTES, SheetError, sheet_names

    url = f"https://docs.google.com/spreadsheets/d/{quote(spreadsheet_id, safe='')}/export?format=xlsx"
    try:
        with urlopen(url, timeout=60) as resp:
            return sheet_names(resp.read(MAX_BYTES + 1))
    except (OSError, ValueError, zipfile.BadZipFile, SheetError) as e:
        logger.info("Could not list the sheets: %s", e)
        return []


@register_connector
class GoogleSheetsConnector(BaseConnector):
    name = "google_sheets"
    display_name = "Google Sheets"
    description = "Import data from a public or shared Google Sheets spreadsheet."
    default_schedule = "0 */4 * * *"  # every 4 hours
    can_leave_out = True
    keeps_table_names = True

    params = [
        ParamSpec("spreadsheet_id", "Google Sheets ID, or the whole link", example="1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms"),
        ParamSpec("sheet_name", "Sheet/tab name. Empty lets you choose among them all", required=False, example="Sheet1"),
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
        sheet, name = config.get("sheet_name"), config.get("table_name")
        every = [] if sheet else _sheets(_address(config)[0])
        if len(every) > 1:
            return [DiscoveredResource(name=f"{name or 'sheet'}: {one}") for one in every]
        sheet = sheet or (every or ["Sheet1"])[0]
        return [DiscoveredResource(name=name or plain_name(sheet), description=f"Sheet: {sheet}")]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")
        spreadsheet_id, by, sheet = _address(config)
        if any(sheet_in(t) for t in tables):
            return _script_for_sheets(spreadsheet_id, tables, target_schema)
        for t in tables:
            validate_identifier(t, "table name")

        table_name = tables[0] if tables else config.get("table_name") or plain_name(sheet)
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

from havn.connectors.loading import write_csv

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

try:
    rows = write_csv(db, tmp_path, "{target_schema}", "{table_name}")
finally:
    os.unlink(tmp_path)
print(f"Loaded {{rows}} rows into {target_schema}.{table_name}")
'''


def _script_for_sheets(spreadsheet_id: str, tables: list[str], target_schema: str) -> str:
    return f'''\
"""Auto-generated Google Sheets ingest script.

Imports sheets of spreadsheet {comment(spreadsheet_id)} into {target_schema}.*
"""

import os
import tempfile
from urllib.parse import quote
from urllib.request import urlopen

from havn.connectors.loading import write_csv

spreadsheet_id = {literal(spreadsheet_id)}

# What each table is called here, and the sheet it is, after the colon
{tables_code(tables)}

for table, name in tables.items():
    sheet = name.partition(": ")[2]
    url = (
        f"https://docs.google.com/spreadsheets/d/{{quote(spreadsheet_id, safe='')}}"
        f"/gviz/tq?tqx=out:csv&sheet={{quote(sheet, safe='')}}"
    )
    print(f"Fetching Google Sheet: {{sheet}}...")
    with urlopen(url, timeout=30) as resp:
        csv_data = resp.read()
    if csv_data.lstrip()[:1] == b"<":
        raise RuntimeError({literal(NOT_SHARED)})
    if not csv_data.strip():
        print(f"{{sheet}} is empty")
        continue

    # Write to temp file for DuckDB
    with tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False) as f:
        f.write(csv_data)
        tmp_path = f.name

    try:
        rows = write_csv(db, tmp_path, "{target_schema}", table)
    finally:
        os.unlink(tmp_path)
    print(f"Loaded {{rows}} rows into {target_schema}.{{table}}")
'''
