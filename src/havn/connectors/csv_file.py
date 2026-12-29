"""CSV/file connector — imports data from local files or URLs."""

from __future__ import annotations

import os
from pathlib import PureWindowsPath
from typing import Any
from urllib.parse import unquote, urlsplit

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.utils import plain_name


def _is_url(path: str) -> bool:
    return path.lower().startswith(("http://", "https://"))


@register_connector
class CSVConnector(BaseConnector):
    name = "csv"
    display_name = "CSV, Parquet or JSON file"
    description = "A file in the project, on this machine or at a web address, loaded again at each sync."
    default_schedule = None  # typically one-shot

    params = [
        ParamSpec("path", "The file, relative to the project's folder or in full, or a web address", param_type="path", example="data/customers.csv"),
        ParamSpec("format", "File format: csv, parquet, json (auto-detected if omitted)", required=False, param_type="enum", enum_values=["csv", "parquet", "json"], example="csv"),
        ParamSpec("table_name", "Target table name", required=False, example="customers"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        path = config.get("path", "")
        if not path:
            return {"success": False, "error": "path is required"}

        # URL test
        try:
            self._detect_format(config)
        except ValueError as e:
            return {"success": False, "error": str(e)}
        if _is_url(path):
            from urllib.request import urlopen
            try:
                with urlopen(path, timeout=15) as resp:
                    if resp.status < 400:
                        return {"success": True}
                    return {"success": False, "error": f"HTTP {resp.status}"}
            except Exception as e:
                return {"success": False, "error": str(e)}

        # Local file test. ``root`` is the project's folder.
        from pathlib import Path
        if (Path(config.get("root") or ".") / path).exists():
            return {"success": True}
        return {"success": False, "error": f"File not found: {path}"}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        from pathlib import Path

        path = config.get("path", "")
        table_name = config.get("table_name")
        if not table_name:
            name = unquote(urlsplit(path).path) if _is_url(path) else path
            table_name = plain_name(Path(name).name.split(".")[0] or "data")
        return [DiscoveredResource(name=table_name, description=path)]

    _FORMATS = ("csv", "parquet", "json")

    def _detect_format(self, config: dict[str, Any]) -> str:
        # Saved connections may hold "CSV" or " parquet"; normalise first so
        # `connectors regenerate` keeps working for them.
        fmt = str(config.get("format") or "").strip().lower()
        if fmt:
            # The format lands in generated code (reader name, temp-file
            # suffix), so only the known values are accepted.
            if fmt not in self._FORMATS:
                raise ValueError(
                    f"Unknown format {fmt!r}; expected one of: {', '.join(self._FORMATS)}"
                )
            return fmt
        path = config.get("path", "")
        lower = (urlsplit(path).path if _is_url(path) else path).lower()
        if lower.endswith((".xlsx", ".xls")):
            raise ValueError("This is an Excel file. Use the Spreadsheet connector for it.")
        for packed in (".gz", ".zst"):
            lower = lower.removesuffix(packed)
        if lower.endswith(".parquet") or lower.endswith(".pq"):
            return "parquet"
        if lower.endswith(".json") or lower.endswith(".jsonl") or lower.endswith(".ndjson"):
            return "json"
        return "csv"

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")
        for t in tables:
            validate_identifier(t, "table name")

        path = config.get("path", "")
        fmt = self._detect_format(config)
        table_name = tables[0] if tables else "data"
        is_url = _is_url(path)

        # repr() gives a valid Python literal for any path (quotes, backslashes, newlines).
        read = {"parquet": "read_parquet('{sql_path}')", "json": "read_json('{sql_path}', auto_detect=true)"}.get(fmt)

        def load(name: str) -> list[str]:
            if not read:
                return [f'rows = write_csv(db, {name}, "{target_schema}", "{table_name}")']
            return [
                f"""sql_path = {name}.replace("'", "''")""",
                f'rows = write_rows(db, f"SELECT * FROM {read}", "{target_schema}", "{table_name}")',
            ]

        helper = f"from havn.connectors.loading import {'write_rows' if read else 'write_csv'}"
        told = f'print(f"Loaded {{rows}} rows into {target_schema}.{table_name}")'
        if is_url:
            ending = urlsplit(path).path.lower()
            packed = next((p for p in (".gz", ".zst") if ending.endswith(p)), "")
            lines = [
                '"""Auto-generated CSV/file ingest script.',
                "",
                f"Imports data from the URL below into {target_schema}.{table_name}.",
                '"""',
                "",
                "import os",
                "import tempfile",
                "from urllib.request import urlopen",
                "",
                helper,
                "",
                f"url = {path!r}",
                "",
                'print(f"Downloading {url}...")',
                "with urlopen(url, timeout=60) as resp:",
                "    data = resp.read()",
                "",
                f'with tempfile.NamedTemporaryFile(mode="wb", suffix=".{fmt}{packed}", delete=False) as f:',
                "    f.write(data)",
                "    tmp_path = f.name",
                "",
                "try:",
                *(f"    {line}" for line in load("tmp_path")),
                "finally:",
                "    os.unlink(tmp_path)",
                told,
                "",
            ]
        else:
            whole = os.path.isabs(path) or PureWindowsPath(path).is_absolute()
            lines = [
                '"""Auto-generated CSV/file ingest script.',
                "",
                f"Imports data from the file below into {target_schema}.{table_name}.",
                '"""',
                "",
                *([] if whole else ["from pathlib import Path", ""]),
                helper,
                "",
                f"file_path = {path!r}" if whole else f"file_path = str(Path(__file__).resolve().parent.parent / {path!r})",
                "",
                'print(f"Reading {file_path}...")',
                *load("file_path"),
                told,
                "",
            ]
        return "\n".join(lines)
