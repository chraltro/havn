"""CSV/file connector — imports data from local files or URLs."""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from urllib.parse import unquote, urlsplit

from havn.connectors.loading import DATA_ENDINGS as _ENDINGS
from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.utils import plain_name


_MOST = 200
#: ``DECIMAL(18, 2)``, ``TIMESTAMP WITH TIME ZONE``
_TYPE = re.compile(r"[A-Za-z][A-Za-z0-9_ ]*(\(\s*\d+\s*(,\s*\d+\s*)?\))?")


def _is_url(path: str) -> bool:
    return path.lower().startswith(("http://", "https://"))


def _bare(name: str) -> str:
    return name.lower().removesuffix(".gz").removesuffix(".zst")


def _format_of(name: str) -> str:
    return next((kind for kind, ends in _ENDINGS.items() if _bare(name).endswith(ends)), "csv")


def _table_of(path: str) -> str:
    return plain_name(PurePosixPath(path.replace("\\", "/")).name.split(".")[0] or "data")


def _pattern(root: Path, path: str) -> str | None:
    """The pattern a folder or a path with ``*`` stands for, or None for the name of one file."""
    path = path.replace("\\", "/") if os.sep == "\\" else path
    if (root / path).is_dir():
        return f"{path.rstrip('/')}/*" if path.strip("./") else "*"
    return path if any(c in path for c in "*?[") else None


def _types(config: dict[str, Any], table: str | None = None) -> dict[str, str]:
    """``{column: type}`` that ``zip: VARCHAR, payslips.amount: DECIMAL(18,2)`` says for ``table``."""
    out = {}
    for part in filter(str.strip, re.split(r",(?![^()]*\))", str(config.get("types") or ""))):
        name, colon, kind = (p.strip() for p in part.rpartition(":"))
        if not colon or not name or not _TYPE.fullmatch(kind):
            raise ValueError(f"The type {part.strip()!r} is written as a column and a type: zip_code: VARCHAR")
        only, dot, column = name.partition(".")
        if table is None or not dot:
            out[name] = kind.upper()
        elif only.lower() == table.lower():
            out[column] = kind.upper()
    return out


@register_connector
class CSVConnector(BaseConnector):
    name = "csv"
    display_name = "CSV, Parquet or JSON file"
    description = "A file, a folder or a pattern such as data/*.csv, in the project or on this machine, or a file at a web address. Loaded again at each sync."
    default_schedule = None  # typically one-shot
    can_leave_out = True

    params = [
        ParamSpec("path", "The file, folder or pattern (data/*.csv), relative to the project's folder or in full, or a web address", param_type="path", example="data/customers.csv"),
        ParamSpec("format", "File format: csv, parquet, json (auto-detected if omitted)", required=False, param_type="enum", enum_values=["csv", "parquet", "json"], example="csv"),
        ParamSpec("table_name", "Target table name. With a folder or a pattern, all the files go into this one table", required=False, example="customers"),
        ParamSpec("types", "Types to use in place of the ones found, as column: type", required=False, example="zip_code: VARCHAR, paid: DATE"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        path = config.get("path", "")
        if not path:
            return {"success": False, "error": "path is required"}

        # URL test
        try:
            self._detect_format(config)
            _types(config)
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

        try:
            files = self._files(config)
        except ValueError as e:
            return {"success": False, "error": str(e)}
        # ``root`` is the project's folder.
        if list(files.values()) == [path] and not (Path(config.get("root") or ".") / path).exists():
            return {"success": False, "error": f"File not found: {path}"}
        return {"success": True}

    def _files(self, config: dict[str, Any]) -> dict[str, str]:
        """``{table: file}`` of what the path names: a file, every file in a folder, or the ones a pattern finds.

        With a table name, all of a folder or a pattern goes into that one table, and the "file" is the pattern.
        """
        path, table = str(config.get("path") or ""), config.get("table_name")
        if _is_url(path):
            return {table or _table_of(unquote(urlsplit(path).path)): path}
        root = Path(config.get("root") or ".")
        pattern = None if (root / path).is_file() else _pattern(root, path)
        if pattern is None:
            return {table or _table_of(path): path}
        folder, _, name = pattern.rpartition("/")
        if any(c in folder for c in "*?["):
            raise ValueError("A pattern can be used in the name of the file, and not in the name of a folder")
        kinds = _ENDINGS[config["format"].strip().lower()] if config.get("format") else sum(_ENDINGS.values(), ())
        found = sorted(f.name for f in (root / folder).glob(name) if f.is_file() and not f.name.startswith(".")
                       and (name != "*" or _bare(f.name).endswith(kinds)))
        if not found:
            raise ValueError(f"No files match {path}")
        if len(found) > _MOST:
            raise ValueError(f"{len(found)} files match {path}. The most is {_MOST}; give the table a name to load them all into one")
        if table:
            kinds = {_format_of(f) for f in found} if not config.get("format") else {config["format"]}
            if len(kinds) > 1:
                raise ValueError(f"The files that match {path} are of different kinds: {', '.join(sorted(kinds))}")
            ends = {f[f.index("."):] if "." in f else "" for f in found}
            only = f"*{ends.pop()}" if name == "*" and len(ends) == 1 else name
            return {table: f"{folder}/{only}" if folder else only}
        out: dict[str, str] = {}
        for f in found:
            called = _table_of(f)
            if called in out:
                called = _table_of(f.replace(".", "_") + ".")
            out[called] = f"{folder}/{f}" if folder else f
        return out

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        return [DiscoveredResource(name=table, description=file) for table, file in self._files(config).items()]

    def preview(self, config: dict[str, Any], table: str) -> dict[str, Any]:
        import duckdb

        from havn.connectors.loading import file_rows
        from havn.engine.csv_reader import csv_problem
        from havn.engine.utils import serialize_value

        file = self._files(config).get(table)
        if file is None:
            raise ValueError(f"No file for the table {table}")
        if _is_url(file):
            raise ValueError("The columns of a file at a web address are shown when it is loaded")
        with duckdb.connect(":memory:") as db:
            try:
                where = str(Path(config.get("root") or ".") / file)
                query = file_rows(db, where, self._detect_format({**config, "path": file}), types=_types(config, table))
                columns = [{"name": n, "type": k} for n, k, *_ in db.execute(f"DESCRIBE {query}").fetchall()]
                rows = db.execute(f"SELECT * FROM ({query}) LIMIT 5").fetchall()
                # A type that does not fit is found now, and not at the first load.
                db.execute(f"SELECT count(COLUMNS(*)) FROM ({query})").fetchall()
            except duckdb.Error as e:
                raise ValueError(csv_problem(e).split("\n\nLINE ")[0]) from e
        return {"columns": columns, "rows": [[serialize_value(v) for v in row] for row in rows]}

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
        is_url = _is_url(path)
        root = Path(config.get("root") or ".")
        if not is_url and not (root / path).is_file() and _pattern(root, path) is not None:
            return self._script_for_several(config, tables, target_schema)
        fmt = self._detect_format(config)
        table_name = tables[0] if tables else "data"
        read, load = _loading(fmt, target_schema, table_name, _types(config, table_name))

        helper = f"from havn.connectors.loading import {read}"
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
            whole = _is_whole(path)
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

    def _script_for_several(self, config: dict[str, Any], tables: list[str], schema: str) -> str:
        """One load after the other, for a folder or a pattern."""
        files = self._files(config)
        gone = [t for t in tables if t not in files]
        if gone:
            raise ValueError(f"No file for {', '.join(gone)} in {config['path']}")
        body, helpers = [], set()
        for table in tables:
            file = files[table]
            read, load = _loading(self._detect_format({**config, "path": file}), schema, table, _types(config, table))
            helpers |= set(read.split(", "))
            body += [f"file_path = {file!r}" if _is_whole(file) else f"file_path = str(root / {file!r})",
                     'print(f"Reading {file_path}...")', *load("file_path"),
                     f'print(f"Loaded {{rows}} rows into {schema}.{table}")', ""]
        pattern = _pattern(Path(config.get("root") or "."), config["path"])
        if not config.get("table_name"):
            helpers.add("not_loaded")
            where = repr(pattern) if _is_whole(pattern) else f"str(root / {pattern!r})"
            body += ["# A file that came after the connection was made is named, and loaded when the connection is made again.",
                     f"not_loaded({where}, {sorted(PurePosixPath(files[t]).name for t in files if t in tables)!r})", ""]
        whole = _is_whole(pattern)
        return "\n".join([
            '"""Auto-generated CSV/file ingest script.', "", f"Imports the files below into {schema}.", '"""', "",
            *([] if whole else ["from pathlib import Path", ""]),
            f"from havn.connectors.loading import {', '.join(sorted(helpers))}", "",
            *([] if whole else ["root = Path(__file__).resolve().parent.parent", ""]), *body])


def _is_whole(path: str) -> bool:
    return os.path.isabs(path) or PureWindowsPath(path).is_absolute()


def _loading(fmt: str, schema: str, table: str, types: dict[str, str]) -> tuple[str, Any]:
    """What to import from ``havn.connectors.loading``, and the lines that load the file a variable names."""
    if fmt == "csv":
        more = f", types={types!r}" if types else ""
        return "write_csv", lambda name: [f'rows = write_csv(db, {name}, "{schema}", "{table}"{more})']
    if types:
        return "file_rows, write_rows", lambda name: [
            f'rows = write_rows(db, file_rows(db, {name}, "{fmt}", types={types!r}), "{schema}", "{table}")']
    read = {"parquet": "read_parquet('{sql_path}')", "json": "read_json('{sql_path}', auto_detect=true)"}[fmt]
    # repr() gives a valid Python literal for any path (quotes, backslashes, newlines).
    return "write_rows", lambda name: [
        f"""sql_path = {name}.replace("'", "''")""",
        f'rows = write_rows(db, f"SELECT * FROM {read}", "{schema}", "{table}")',
    ]
