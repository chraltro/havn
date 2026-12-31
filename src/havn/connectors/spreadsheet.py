"""Spreadsheet connector: sheets of a .csv or .xlsx file into tables.

A sheet is a table, and sheets with the same headers can be one, with the
sheet's name as a column. That takes ``parts`` in the config, which the simple
view passes; without it, one sheet goes into one table.

It reads the file the way ``spreadsheet_reader`` describes: Norwegian numbers
and dates, a title above the headers, digits that are codes and not amounts.
The generated script holds what each column was taken for, so a later load
does not guess again.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from havn.connectors.spreadsheet_reader import SheetError, find_columns, find_header, identifier, read_sheet
from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.sql_safety import parser_conn


#: The words that say of a name that its numbers are in percent.
SAYS_PERCENT = re.compile(r"%|prosent|percent|pct", re.IGNORECASE)


def named(columns: list[dict]) -> list[dict]:
    """``columns`` with the table's name for each: a plain SQL name nobody else in the table has."""
    taken: set[str] = set()
    out = []
    for i, c in enumerate(columns, start=1):
        base = identifier(c["header"], f"column_{i}")
        if c.get("percent") and not SAYS_PERCENT.search(base):
            base += "_percent"
        if _reserved(base):
            base += "_col"
        name, n = base, 1
        while name in taken:
            n += 1
            name = f"{base}_{n}"
        taken.add(name)
        out.append({**c, "name": name})
    return out


def _reserved(name: str) -> bool:
    """Whether ``name`` has to be quoted in SQL."""
    import duckdb

    try:
        return bool(parser_conn().execute(
            "SELECT 1 FROM duckdb_keywords() WHERE keyword_name = ? AND keyword_category <> 'unreserved'", [name]).fetchall())
    except duckdb.Error:
        return False


@register_connector
class SpreadsheetConnector(BaseConnector):
    name = "spreadsheet"
    display_name = "Spreadsheet"
    description = "Load one sheet of an Excel (.xlsx) or CSV file, with Norwegian numbers and dates."
    default_schedule = None  # the file changes when someone replaces it

    params = [
        ParamSpec("file", "The file, relative to the project or in full", param_type="path", example="data/budget.xlsx"),
        ParamSpec("sheet", "Sheet to load (default: the first with something in it)", required=False, example="Budget"),
        ParamSpec("header", "Row number of the headers, 0 for none (default: found)", required=False, param_type="integer", example="1"),
    ]

    def _path(self, config: dict[str, Any]) -> Path:
        """The file. ``root`` is the project's folder, which only the wizard passes; the CLI runs in it."""
        return Path(config.get("root") or ".") / str(config.get("file") or "")

    def _read(self, config: dict[str, Any]) -> tuple[Any, int, list[dict]]:
        """The sheet, its header row, and its columns: the ones in ``config`` or the ones found."""
        sheet = read_sheet(self._path(config), config.get("sheet") or None)
        header = config.get("header")
        header = find_header(sheet) if header in (None, "") else int(header)
        return sheet, header, named(config.get("columns") or find_columns(sheet, header))

    def test_connection(self, config: dict[str, Any]) -> dict:
        try:
            self._read(config)
        except (FileNotFoundError, IsADirectoryError):
            return {"success": False, "error": "File not found"}
        except (SheetError, OSError) as e:
            return {"success": False, "error": str(e)}
        return {"success": True}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        sheet, _, columns = self._read(config)
        name = identifier(sheet.sheet or self._path(config).stem, "sheet")
        return [DiscoveredResource(name=name, description=f"{len(columns)} columns")]

    def preview(self, config: dict[str, Any], table: str) -> dict[str, Any]:
        return {"columns": [{"name": c["name"], "type": c["sql"]} for c in self._read(config)[2]], "rows": []}

    def _parts(self, config: dict[str, Any], tables: list[str]) -> list[dict]:
        """``{"table", "sheets": [(name, header row)], "columns", "sheet_column"}`` for each table to fill."""
        if config.get("parts"):
            return [p for p in config["parts"] if p["table"] in tables]
        if len(tables) != 1:
            raise ValueError("A spreadsheet loads into one table")
        sheet, header, columns = self._read(config)
        return [{"table": tables[0], "sheets": [(sheet.sheet, header)], "columns": columns}]

    def generate_script(self, config: dict[str, Any], tables: list[str], target_schema: str = "landing") -> str:
        validate_identifier(target_schema, "target schema")
        for t in tables:
            validate_identifier(t, "table name")
        lines = [
            '"""Loads a spreadsheet. Generated by the spreadsheet connector.',
            "",
            "Each column's type was settled when the file was connected. A later file with",
            "the same headers loads the same way, also when its columns have moved.",
            '"""',
            "",
            "from pathlib import Path",
            "",
            "from havn.connectors.spreadsheet_reader import fill, read_rows",
            "",
            f"FILE = Path(__file__).resolve().parent.parent / {str(config['file'])!r}",
            f'db.execute("CREATE SCHEMA IF NOT EXISTS {target_schema}")',
        ]
        keep = ("at", "header", "name", "kind", "sql", "style", "also", "percent")

        def told(c: dict) -> dict:
            return {k: c[k] for k in keep if k not in ("also", "percent") or c.get(k)}

        for part in self._parts(config, tables):
            columns, name_of_sheet = part["columns"], part.get("sheet_column")
            for name in [*(c["name"] for c in columns), *([name_of_sheet] if name_of_sheet else [])]:
                validate_identifier(name, "column name")
            table = f"{target_schema}.{part['table']}"
            # Written out in full: the DAG finds the tables a script creates by reading its text.
            ddl = ", ".join(f"{c['name']} {c['sql']}" for c in columns)
            lines += ["", "COLUMNS = [", *(f"    {told(c)!r}," for c in columns), "]"]
            (sheet, header), *more = [tuple(s) for s in part["sheets"]]
            if name_of_sheet:
                pairs = ", ".join(f"({s!r}, {h})" for s, h in [(sheet, header), *more])
                ddl += f", {name_of_sheet} VARCHAR"
                lines += [
                    "# Every sheet is read before the table is replaced, so a failed load leaves the last one in place.",
                    f"SHEETS = [{pairs}]",
                    "rows = [[*row, sheet] for sheet, header in SHEETS for row in read_rows(FILE, sheet=sheet, header=header, columns=COLUMNS)]",
                    f'COLUMNS.append({{"name": {name_of_sheet!r}, "sql": "VARCHAR"}})',
                ]
            else:
                lines += [
                    "# The sheet is read before the table is replaced, so a failed load leaves the last one in place.",
                    f"rows = read_rows(FILE, sheet={sheet!r}, header={header}, columns=COLUMNS)",
                ]
            lines += [
                f'db.execute("CREATE OR REPLACE TABLE {table} ({ddl})")',
                f'fill(db, "{table}", COLUMNS, rows)',
            ]
        return "\n".join(lines) + "\n"
