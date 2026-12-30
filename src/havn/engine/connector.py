"""Data connector framework.

Connectors auto-generate ingest scripts from templates, test connections,
and schedule syncs. Community-contributed connectors implement a simple
contract: a class that can test, discover, and generate scripts.
"""

from __future__ import annotations

import ast
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from havn.textio import read_project_text

logger = logging.getLogger("havn.connector")


# ---------------------------------------------------------------------------
# Connector contract
# ---------------------------------------------------------------------------


@dataclass
class ParamSpec:
    """Describes a single configuration parameter for a connector."""

    name: str
    description: str
    required: bool = True
    default: Any = None
    secret: bool = False  # stored in .env instead of project.yml
    # Validation fields
    param_type: str = "string"  # "string", "integer", "boolean", "enum", "url", "path"
    pattern: str | None = None  # regex pattern for validation
    enum_values: list[str] | None = None  # valid values for enum type
    min_value: int | float | None = None  # minimum for integer type
    max_value: int | float | None = None  # maximum for integer type
    example: str | None = None  # example value for documentation


def validate_param(spec: ParamSpec, value: Any) -> str | None:
    """Validate a parameter value against its spec.

    Returns an error message string if validation fails, or ``None`` if valid.
    """
    # Required check
    if spec.required and (value is None or (isinstance(value, str) and not value.strip())):
        return f"{spec.name} is required"

    # Nothing more to validate if value is absent and not required
    if value is None or (isinstance(value, str) and not value.strip()):
        return None

    # Type-specific checks
    ptype = spec.param_type

    if ptype == "integer":
        try:
            num = int(value)
        except (TypeError, ValueError):
            return f"{spec.name} must be an integer, got {value!r}"
        if spec.min_value is not None and num < spec.min_value:
            lo, hi = spec.min_value, spec.max_value
            if hi is not None:
                return f"{spec.name} must be between {lo} and {hi}, got {num}"
            return f"{spec.name} must be at least {lo}, got {num}"
        if spec.max_value is not None and num > spec.max_value:
            lo, hi = spec.min_value, spec.max_value
            if lo is not None:
                return f"{spec.name} must be between {lo} and {hi}, got {num}"
            return f"{spec.name} must be at most {hi}, got {num}"

    elif ptype == "boolean":
        if isinstance(value, bool):
            pass
        elif isinstance(value, str):
            if value.lower() not in ("true", "false", "1", "0", "yes", "no"):
                return f"{spec.name} must be a boolean (true/false), got {value!r}"
        else:
            return f"{spec.name} must be a boolean, got {type(value).__name__}"

    elif ptype == "enum":
        if spec.enum_values and str(value) not in spec.enum_values:
            allowed = ", ".join(spec.enum_values)
            return f"{spec.name} must be one of [{allowed}], got {value!r}"

    elif ptype == "url":
        s = str(value)
        if not s.startswith(("http://", "https://")):
            return f"{spec.name} must be a valid URL starting with http:// or https://, got {value!r}"

    elif ptype == "path":
        # Paths just need to be non-empty strings (already checked above)
        pass

    # Regex pattern check (applies to any type)
    if spec.pattern is not None:
        s = str(value)
        if not re.search(spec.pattern, s):
            return f"{spec.name} must match pattern {spec.pattern}, got {value!r}"

    return None


def validate_connector_config(connector: "BaseConnector", config: dict[str, Any]) -> list[str]:
    """Validate all params for a connector.

    Returns a list of error messages (empty if everything is valid).
    """
    errors: list[str] = []
    for spec in connector.params:
        value = config.get(spec.name, spec.default)
        # Skip validation for env-var references (${VAR}) — resolved at runtime
        if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
            continue
        err = validate_param(spec, value)
        if err:
            errors.append(err)
    return errors


@dataclass
class DiscoveredResource:
    """A table, endpoint, or sheet discovered by a connector."""

    name: str
    schema: str = ""
    description: str = ""
    #: How many rows it has, when the system tells without being asked for them all.
    rows: int | None = None
    #: Whether it is taken when nobody says which tables they want.
    suggested: bool = True


def in_schemas(found: Iterable[tuple[str, str]], schema: str) -> list[DiscoveredResource]:
    """The tables of a database: those of ``schema`` first, and the others as ``sales.orders``.

    ``found`` is ``(schema, table)`` for each. Only those of ``schema`` are taken when nobody chooses.
    """
    own, others = [], []
    for where, table in sorted(found):
        if where.lower() == schema.lower():
            own.append(DiscoveredResource(f"{where}.{table}" if "." in table else table, schema=where))
        elif "." not in where:
            others.append(DiscoveredResource(f"{where}.{table}", schema=where, suggested=False))
    return own + others


class BaseConnector:
    """Base class for all data connectors.

    Community contributors implement a subclass and register it with
    ``@register_connector``.  The minimum contract is:

    - ``name``: short identifier (e.g. ``"postgres"``)
    - ``display_name``: human-readable name (e.g. ``"PostgreSQL"``)
    - ``description``: one-liner
    - ``params``: list of ``ParamSpec`` describing configuration
    - ``test_connection(config)``: verify the connection works
    - ``discover(config)``: list available tables / resources
    - ``generate_script(config, tables, target_schema)``: emit a Python ingest script

    The script is code that runs on the server, so values from ``config`` go
    into it through ``havn.engine.connector_script``, never as plain text.
    """

    name: str = ""
    display_name: str = ""
    description: str = ""
    params: list[ParamSpec] = []
    default_schedule: str | None = None  # cron expression or None
    #: The script gets table names as the source writes them, and names its own tables from them.
    keeps_table_names: bool = False
    #: Its scripts write through :mod:`havn.connectors.loading`, which can leave columns out.
    can_leave_out: bool = False

    def test_connection(self, config: dict[str, Any]) -> dict:
        """Test the connection.

        Returns ``{"success": True}`` or ``{"success": False, "error": "..."}``
        """
        raise NotImplementedError

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        """Discover available tables / resources."""
        raise NotImplementedError

    def preview(self, config: dict[str, Any], table: str) -> dict[str, Any]:
        """The columns and the first rows of a resource: ``{"columns": [{"name", "type"}], "rows": [...]}``.

        Raises ValueError with what to tell when they cannot be shown.
        """
        raise ValueError("The columns of this source are shown when it is loaded")

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        """Return the contents of a Python ingest script."""
        raise NotImplementedError

    def known_tables(self) -> dict[str, dict[str, Any]]:
        """``{table: {"label", "group"}}`` for the tables that have a name for people, each in ``nb`` and ``en``.

        ``"persons"`` says whether the rows are about persons (an employee, a leave), where the connector knows. A
        customer with an account manager is not, though a column of it names an employee.
        """
        return {}

    def needs(self, table: str) -> set[str]:
        """The columns of ``table`` the connector cannot load it without, in lower case."""
        return set()

    def carried_over(self, script: str) -> dict[str, Any]:
        """Settings that only ``script`` knows, for when it is made anew."""
        return {}

    def has_own_copy(self, script: str) -> bool:
        """Whether ``script`` carries the connector's code as it was once, and gets no corrections."""
        return False


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

CONNECTORS: dict[str, type[BaseConnector]] = {}
_builtins_loaded = False


def register_connector(cls: type[BaseConnector]) -> type[BaseConnector]:
    """Class decorator that registers a connector."""
    CONNECTORS[cls.name] = cls
    return cls


def _ensure_connectors_loaded() -> None:
    """Ensure built-in connectors are registered (lazy import)."""
    global _builtins_loaded
    if _builtins_loaded:
        return
    # One registered from outside, under a built-in's name too, stays.
    outside = dict(CONNECTORS)
    import havn.connectors.builtin  # noqa: F401

    CONNECTORS.update(outside)
    _builtins_loaded = True


def get_connector(name: str) -> BaseConnector:
    """Instantiate a connector by name."""
    _ensure_connectors_loaded()
    if name not in CONNECTORS:
        raise ValueError(
            f"Unknown connector: {name!r}. "
            f"Available: {', '.join(sorted(CONNECTORS))}"
        )
    return CONNECTORS[name]()


def list_connectors() -> list[dict[str, Any]]:
    """Return metadata for every registered connector."""
    _ensure_connectors_loaded()
    results = []
    for name in sorted(CONNECTORS):
        cls = CONNECTORS[name]
        inst = cls()
        results.append({
            "name": inst.name,
            "display_name": inst.display_name,
            "description": inst.description,
            "params": [
                {
                    "name": p.name,
                    "description": p.description,
                    "required": p.required,
                    "secret": p.secret,
                    "default": p.default,
                    "param_type": p.param_type,
                    "pattern": p.pattern,
                    "enum_values": p.enum_values,
                    "min_value": p.min_value,
                    "max_value": p.max_value,
                    "example": p.example,
                }
                for p in inst.params
            ],
            "default_schedule": inst.default_schedule,
        })
    return results


# ---------------------------------------------------------------------------
# High-level operations (used by CLI and API)
# ---------------------------------------------------------------------------


_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_identifier(value: str, label: str = "identifier") -> str:
    """Validate that a value is a safe SQL/Python identifier.

    Raises ``ValueError`` if the value contains unsafe characters.
    """
    if not value or not _IDENTIFIER_RE.fullmatch(value):
        raise ValueError(
            f"Invalid {label}: {value!r}. "
            "Must start with a letter or underscore and contain only "
            "letters, digits, and underscores."
        )
    return value


def _sanitize_name(raw: str) -> str:
    """Turn an arbitrary string into a safe Python/SQL identifier."""
    s = re.sub(r"[^a-zA-Z0-9_]", "_", raw.lower())
    s = re.sub(r"_+", "_", s).strip("_")
    if not s or s[0].isdigit():
        s = "_" + s
    return s


def _filled(connector: BaseConnector, config: dict[str, Any]) -> dict[str, Any]:
    """``config`` without the fields left blank, which then have their default."""
    given = {k: v for k, v in config.items() if v is not None and v != ""}
    defaults = {p.name: p.default for p in connector.params if p.default is not None}
    return {**defaults, **given}


def _placed(connector: BaseConnector, config: dict[str, Any], project_dir: Path | None) -> dict[str, Any]:
    """``config`` with the project's folder as ``root``, for a connector that reads a file."""
    if not any(p.param_type == "path" for p in connector.params):
        return config
    return {**config, "root": str(project_dir or ".")}


def _discover(connector: BaseConnector, config: dict[str, Any]) -> list[DiscoveredResource]:
    """What the source has. Raises ValueError with a message for the reader when it cannot say."""
    from havn.engine.secrets import redact

    try:
        return connector.discover(config)
    except Exception as e:
        secrets = [config.get(p.name) for p in connector.params if p.secret]
        raise ValueError(redact(str(e), *secrets)) from None


def names_here(connector: BaseConnector, tables: list[str]) -> dict[str, str]:
    """``{the table's name in the warehouse: the name the connector takes}``, in the same order."""
    from havn.engine.connector_script import landing_names

    return landing_names(tables) if connector.keeps_table_names else {_sanitize_name(t): _sanitize_name(t) for t in tables}


def _checked_names(connector: BaseConnector, tables: list[str]) -> list[str]:
    """The table names for the script. Raises ValueError for one that cannot be used."""
    from havn.engine.connector_script import landing_names

    if connector.keeps_table_names:
        landing_names(tables)
        return list(dict.fromkeys(tables))
    names = [_sanitize_name(t) for t in tables]
    for table, name in zip(tables, names):
        validate_identifier(name, f"table name derived from '{table}'")
    return names


def _test(connector: BaseConnector, config: dict[str, Any]) -> dict[str, Any]:
    """The connector's own test, its message without the secrets just typed in."""
    from havn.engine.secrets import redact

    result = connector.test_connection(config)
    if result.get("error"):
        secrets = [config.get(p.name) for p in connector.params if p.secret]
        result["error"] = redact(str(result["error"]), *secrets)
    return result


def left_out_of(connector: BaseConnector, config: dict[str, Any], tables: list[str]) -> dict[str, list[str]]:
    """The columns ``config`` leaves out of ``tables``, under the names the tables have in the warehouse."""
    given = config.get("leave_out")
    if not connector.can_leave_out or not isinstance(given, dict):
        return {}
    by_name = {str(t).lower(): [str(c) for c in names] for t, names in given.items() if isinstance(names, list) and names}
    return {t: by_name[t.lower()] for t in names_here(connector, tables) if t.lower() in by_name}


def script_of(connector: BaseConnector, config: dict[str, Any], tables: list[str], target_schema: str = "landing") -> str:
    """The ingest script, with the columns to leave out named at its top."""
    text = connector.generate_script(config, tables, target_schema)
    away = left_out_of(connector, config, tables)
    if not away:
        return text
    first = ast.parse(text).body[0]
    after = first.end_lineno if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) else 0
    lines = text.split("\n")
    names = "".join(f"    {t!r}: {columns!r},\n" for t, columns in away.items())
    add = f"\nfrom havn.connectors.loading import leaving_out\n\n# Columns that are never written to the warehouse.\ndb = leaving_out(db, {{\n{names}}})"
    return "\n".join([*lines[:after], *add.split("\n"), *lines[after:]])


def setup_connector(
    project_dir: Path,
    connector_type: str,
    connection_name: str,
    config: dict[str, Any],
    tables: list[str] | None = None,
    target_schema: str = "landing",
    schedule: str | None = None,
    *,
    replace: bool = False,
    leave_out: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Full connector setup: test, discover, generate script, update project.yml.

    ``leave_out`` has the columns that are never written to the warehouse, by table.

    A connection that has the name already is left alone, unless ``replace``
    is given; the answer then has ``exists``.

    Returns a summary dict with keys: status, connection_name, script_path,
    tables, schedule.
    """
    connector = get_connector(connector_type)

    # 0. Validate identifiers before anything touches the filesystem or DB
    try:
        validate_identifier(target_schema, "target schema")
        validate_identifier(_sanitize_name(connection_name), "connection name")
    except ValueError as e:
        return {"status": "error", "error": str(e)}

    from havn.config import read_raw_project
    from havn.engine.cron import CronError, parse_cron

    if schedule and schedule.strip():
        try:
            parse_cron(schedule)
        except CronError as e:
            return {"status": "error", "error": f"{schedule!r} is not a valid cron expression, such as 0 6 * * *: {e}"}
    project_file = project_dir / "project.yml"
    raw = read_raw_project(project_file) if project_file.exists() else {}
    for other in raw.get("connections") or {}:
        if other == connection_name:
            if not replace:
                return {"status": "error", "exists": True,
                        "error": f"There is already a connection named '{connection_name}'"}
        elif _sanitize_name(str(other)) == _sanitize_name(connection_name):
            return {"status": "error", "error": f"The name '{connection_name}' is too close to '{other}': "
                                                "both would use the same script and secrets. Choose another name."}

    # 0b. Validate connector config parameters
    validation_errors = validate_connector_config(connector, config)
    if validation_errors:
        return {
            "status": "error",
            "error": "Configuration validation failed:\n" + "\n".join(f"  - {e}" for e in validation_errors),
            "validation_errors": validation_errors,
        }

    asked, config = config, _placed(connector, _filled(connector, config), project_dir)

    # The connector's own schedule holds when none is given; an empty one means none.
    schedule = (connector.default_schedule if schedule is None else schedule.strip()) or None

    # 1. Test connection
    test_result = _test(connector, config)
    if not test_result.get("success"):
        return {
            "status": "error",
            "error": test_result.get("error", "Connection test failed"),
        }

    # 2. Discover resources if no tables specified
    if not tables:
        try:
            found = _discover(connector, config)
            tables = [r.name for r in found if r.suggested] or [r.name for r in found]
        except ValueError as e:
            return {"status": "error", "error": str(e)}

    if not tables:
        return {
            "status": "error",
            "error": "No tables or resources found to sync",
        }

    # 3. Validate all table names are safe identifiers
    try:
        tables = _checked_names(connector, tables)
    except ValueError as e:
        return {"status": "error", "error": str(e)}

    from havn.engine.secrets import one_line

    # 4. Separate secrets BEFORE generating script so the script gets
    #    env-var references (${CONN_NAME_PARAM}) instead of raw values.
    safe_name = _sanitize_name(connection_name)
    secret_params = {}
    yml_params: dict[str, Any] = {"type": connector_type}
    script_config = dict(config)
    for pspec in connector.params:
        val = asked.get(pspec.name)
        if val is None or val == "":
            continue
        if pspec.secret:
            env_key = f"{safe_name.upper()}_{pspec.name.upper()}"
            try:
                secret_params[env_key] = one_line(str(val))
            except ValueError as e:
                return {"status": "error", "error": f"{pspec.name}: {e}"}
            yml_params[pspec.name] = f"${{{env_key}}}"
            script_config[pspec.name] = f"${{{env_key}}}"
        else:
            yml_params[pspec.name] = val

    if leave_out := left_out_of(connector, {"leave_out": leave_out}, tables):
        yml_params["leave_out"] = leave_out

    # 5. Generate ingest script (secrets are now ${ENV_VAR} references)
    try:
        script_content = script_of(connector, {**script_config, "leave_out": leave_out}, tables, target_schema)
    except ValueError as e:
        return {"status": "error", "error": str(e)}
    taken = _taken_by_another(project_dir, raw.get("connections") or {}, connection_name, script_content)
    if taken:
        return {"status": "error", "error": taken}
    script_filename = f"connector_{safe_name}.py"
    ingest_dir = project_dir / "ingest"
    ingest_dir.mkdir(parents=True, exist_ok=True)
    script_path = ingest_dir / script_filename
    script_path.write_text(script_content, encoding="utf-8")

    # 6. Write secrets to .env
    if secret_params:
        from havn.engine.secrets import set_secret

        for key, value in secret_params.items():
            set_secret(project_dir, key, value)

    # 7. Update project.yml — add connection and optionally a sync stream
    from havn.yamlio import YamlLoadError

    try:
        _update_project_yml(
            project_dir,
            connection_name=connection_name,
            connection_params=yml_params,
            script_filename=script_filename,
            schedule=schedule,
            loads=[f"{target_schema}.{t}" for t in names_here(connector, tables)],
        )
    except YamlLoadError as e:
        return {"status": "error", "error": f"Could not add the connection to project.yml: {e}"}

    return {
        "status": "success",
        "connection_name": connection_name,
        "connector_type": connector_type,
        "script_path": script_path.relative_to(project_dir).as_posix(),
        "tables": tables,
        "schedule": schedule,
    }


def test_connector(
    connector_type: str,
    config: dict[str, Any],
    project_dir: Path | None = None,
) -> dict[str, Any]:
    """Test a connector without setting anything up. A relative path is from ``project_dir``."""
    connector = get_connector(connector_type)
    validation_errors = validate_connector_config(connector, config)
    if validation_errors:
        return {
            "success": False,
            "error": "Configuration validation failed:\n" + "\n".join(f"  - {e}" for e in validation_errors),
            "validation_errors": validation_errors,
        }
    return _test(connector, _placed(connector, _filled(connector, config), project_dir))


def discover_connector(
    connector_type: str,
    config: dict[str, Any],
    project_dir: Path | None = None,
) -> list[dict[str, str]]:
    """Discover available resources for a connector. A relative path is from ``project_dir``."""
    connector = get_connector(connector_type)
    resources = _discover(connector, _placed(connector, _filled(connector, config), project_dir))
    return [
        {"name": r.name, "schema": r.schema, "description": r.description, "suggested": r.suggested}
        for r in resources
    ]


def preview_connector(connector_type: str, config: dict[str, Any], table: str, project_dir: Path | None = None) -> dict[str, Any]:
    """What a table of a source would hold, before it is made. Raises ValueError with a message for the reader."""
    from havn.engine.secrets import redact

    connector = get_connector(connector_type)
    try:
        return connector.preview(_placed(connector, _filled(connector, config), project_dir), table)
    except Exception as e:
        secrets = [config.get(p.name) for p in connector.params if p.secret]
        raise ValueError(redact(str(e), *secrets)) from None


def sync_connector(
    project_dir: Path,
    connection_name: str,
) -> dict[str, Any]:
    """Run the ingest script for a configured connector."""
    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.engine.runner import run_script

    config = load_project(project_dir)

    safe_name = _sanitize_name(connection_name)
    script_path = project_dir / "ingest" / f"connector_{safe_name}.py"
    if not script_path.exists():
        return {
            "status": "error",
            "error": f"Ingest script not found: {script_path.name}",
        }

    conn = open_warehouse(config, project_dir)
    try:
        result = run_script(conn, script_path, "ingest")
        if result.get("status") == "success":
            result["tables"] = _what_came(conn, script_path)
        return result
    finally:
        conn.close()


def _what_came(conn, script_path: Path) -> list[dict[str, Any]]:
    """Rows and columns of each table a script loads, and how many lines were left out where that is known."""
    import duckdb

    script = read_project_text(script_path)
    tables, schema = _tables_in(script, here=True)
    out = []
    for table in tables:
        try:
            got = conn.execute(f'SELECT count(*) FROM "{schema}"."{table}"').fetchall()[0][0]
            columns = len(conn.execute(f'DESCRIBE "{schema}"."{table}"').fetchall())
        except duckdb.Error:
            continue  # the script names a table it does not make
        # A line of a CSV file that cannot be read stops the whole load, so one that went well left none out.
        out.append({"table": f"{schema}.{table}", "rows": got, "columns": columns,
                    **({"rejected": 0} if "write_csv(" in script else {})})
    return out


def _loaded_by(script_path: Path) -> tuple[list[str], str]:
    """``(tables, schema here)`` of a script a connector wrote; no tables when it does not say.

    The tables are named as the connector takes them: as in the source for a
    database, as here for the others.
    """
    return _tables_in(read_project_text(script_path)) if script_path.exists() else ([], "landing")


def _taken_by_another(project_dir: Path, connections: dict, name: str, script: str) -> str | None:
    """What to tell when ``script`` fills a table that another connection fills. Each would empty it for the other."""
    tables, schema = _tables_in(script, here=True)
    ours = {(schema.lower(), t.lower()) for t in tables}
    for other in connections:
        path = project_dir / "ingest" / f"connector_{_sanitize_name(str(other))}.py"
        if other == name or not path.exists():
            continue
        tables, schema = _tables_in(read_project_text(path), here=True)
        both = sorted(ours & {(schema.lower(), t.lower()) for t in tables})
        if both:
            return (f"{'.'.join(both[0])} is filled by the connection '{other}' already, and each would replace the "
                    "rows of the other. Choose another schema or another name for the table.")
    return None


def _tables_in(text: str, here: bool = False) -> tuple[list[str], str]:
    """:func:`_loaded_by` for the text of a script. With ``here``, the tables as the warehouse names them."""
    one = (re.search(r'write_(?:rows|csv)\(.*?"(\w+)", "(\w+)"[,)]', text, re.DOTALL)
           or re.search(r"CREATE OR REPLACE TABLE (\w+)\.(\w+)", text))
    where = re.search(r'db, tables, "(\w+)"|write_rows\(db, \w+, "(\w+)"|CREATE SCHEMA IF NOT EXISTS (\w+)', text)
    schema = one.group(1) if one else next((g for g in where.groups() if g), "landing") if where else "landing"
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [], schema
    for node in tree.body:
        name = getattr(node.targets[0], "id", None) if isinstance(node, ast.Assign) else None
        if name not in ("tables", "RESOURCES", "OBJECTS"):
            continue
        try:
            value = ast.literal_eval(node.value)
        except ValueError:
            continue
        if name == "tables":
            return [str(t) for t in (value.values() if isinstance(value, dict) and not here else value)], schema
        service = re.search(rf'{schema}(?:\.|", f")(\w+?_)\{{', text)
        return [f"{service.group(1)}{key}" for key in value] if service else [], schema
    created = re.findall(rf"CREATE OR REPLACE TABLE {schema}\.(\w+)", text)
    return created or list(dict.fromkeys(re.findall(r'write_(?:rows|csv)\(.*?"\w+", "(\w+)"[,)]', text, re.DOTALL))), schema


def _written_from(
    project_dir: Path, connection_name: str, entry: dict[str, Any], env: dict[str, str], changes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The ingest script that the settings in ``entry`` give, with ``changes`` to them, and what it takes to test them.

    ``{"path", "text", "tables", "connector", "resolved"}``, or an answer with ``status`` "error". The tables and the
    schema chosen at setup are in the script that is there, and nowhere else.
    """
    try:
        connector = get_connector(str(entry.get("type", "")))
    except ValueError as e:
        return {"status": "error", "error": str(e)}

    path = project_dir / "ingest" / f"connector_{_sanitize_name(connection_name)}.py"
    config: dict[str, Any] = {k: v for k, v in entry.items() if k != "type"}
    if path.is_file():
        config.update(connector.carried_over(read_project_text(path)))
    config.update(changes or {})
    config = _placed(connector, _filled(connector, config), project_dir)
    resolved = {
        key: env.get(val[2:-1], val) if isinstance(val, str) and val.startswith("${") and val.endswith("}") else val
        for key, val in config.items()
    }

    tables, target_schema = _loaded_by(path)
    if (changes or {}).get("table_name"):
        tables = [str(changes["table_name"])]
    if not tables:
        try:
            found = _discover(connector, resolved)
            tables = [r.name for r in found if r.suggested] or [r.name for r in found]
        except ValueError as e:
            return {"status": "error", "error": f"The script was left as it was. The source could not be read: {e}"}
    if not tables:
        return {"status": "error", "error": "The script was left as it was: the source has no tables."}
    try:
        validate_identifier(target_schema, "target schema")
        tables = _checked_names(connector, tables)
        text = script_of(connector, config, tables, target_schema)
    except ValueError as e:
        return {"status": "error", "error": str(e)}
    return {"path": path, "text": text, "tables": tables, "connector": connector, "resolved": resolved}


def _change_to(project_dir: Path, path: Path, text: str) -> dict[str, Any] | None:
    """The lines of ``path`` that go and come when ``text`` takes its place; None when it is the same already."""
    from havn.engine.git_changes import text_change

    old = read_project_text(path) if path.is_file() else None
    return None if old == text else text_change(path.relative_to(project_dir).as_posix(), old, text)


def regenerate_connector(
    project_dir: Path,
    connection_name: str,
    config_overrides: dict[str, Any] | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Re-generate the ingest script for an existing connector.

    Reads the current config from project.yml, applies any overrides,
    and rewrites the ingest script.  Useful after connector code is
    updated or when config values change. ``change`` in the answer is what is
    different from the script that was there; with ``dry_run`` nothing is written.
    """
    from havn.config import read_raw_project
    from havn.engine.secrets import load_env

    # Read as written: with ${NAME} filled in, the script would not know which secret to ask for.
    raw = read_raw_project(project_dir / "project.yml")
    entry = (raw.get("connections") or {}).get(connection_name)
    if not isinstance(entry, dict):
        return {"status": "error", "error": f"Connection '{connection_name}' not found in project.yml"}
    made = _written_from(project_dir, connection_name, entry, load_env(project_dir), config_overrides)
    if "error" in made:
        return made
    path = made["path"]
    change = _change_to(project_dir, path, made["text"])
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(made["text"], encoding="utf-8")
    return {
        "status": "success",
        "connection_name": connection_name,
        "connector_type": str(entry.get("type", "")),
        "script_path": path.relative_to(project_dir).as_posix(),
        "tables": made["tables"],
        "change": change,
    }


def _shape(text: str) -> tuple[list[str], set[str]]:
    """What a script does, without the values: its statements by name, and the settings it gives."""
    import ast

    tree = ast.parse(text)
    said = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    names = [ast.unparse(n) if isinstance(n, (ast.Import, ast.ImportFrom)) else
             ast.unparse(n.targets[0]) if isinstance(n, ast.Assign) else
             ast.unparse(n.value.func) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) else type(n).__name__ for n in said]
    return sorted(names), {str(k.arg) for n in ast.walk(tree) if isinstance(n, ast.Call) for k in n.keywords}


def is_as_made(project_dir: Path, connection_name: str) -> bool:
    """Whether the ingest script of a connection is as its connector writes it, so that it can be written again.

    A line, a function or a setting somebody has added makes it theirs. An older havn may have written it.
    """
    from havn.config import read_raw_project

    entry = (read_raw_project(project_dir / "project.yml").get("connections") or {}).get(connection_name)
    path = project_dir / "ingest" / f"connector_{_sanitize_name(connection_name)}.py"
    if not isinstance(entry, dict) or not path.is_file():
        return False
    tables, schema = _loaded_by(path)
    if not tables or schema != "landing":
        return False
    made = _written_from(project_dir, connection_name, entry, {})
    if "error" in made:
        return False
    try:
        (now, given), (then, gives) = _shape(read_project_text(path)), _shape(made["text"])
    except SyntaxError:
        return False
    return now == then and given <= gives


def edit_connector(
    project_dir: Path,
    connection_name: str,
    config: dict[str, Any] | None = None,
    schedule: str | None = None,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Change some of the settings of a connection, or when it runs.

    ``config`` holds only what changes; ``schedule`` is None to leave it and
    empty for none. The connection is tested with the new settings first. A
    script that somebody has edited is not written over: the answer then has
    ``status`` "edited" with the ``change``, and nothing is saved until the
    call comes again with ``overwrite``.
    """
    from havn import yamlio
    from havn.config import read_raw_project
    from havn.engine.cron import CronError, parse_cron
    from havn.engine.secrets import load_env, one_line, set_secret

    raw = read_raw_project(project_dir / "project.yml")
    entry = (raw.get("connections") or {}).get(connection_name)
    if not isinstance(entry, dict):
        return {"status": "error", "error": f"Connection '{connection_name}' not found in project.yml"}
    if schedule is not None and schedule.strip():
        try:
            parse_cron(schedule)
        except CronError as e:
            return {"status": "error", "error": f"{schedule!r} is not a valid cron expression, such as 0 6 * * *: {e}"}

    changes, secrets, script, tables = dict(config or {}), {}, None, None
    if changes:
        env = load_env(project_dir)
        now = _written_from(project_dir, connection_name, entry, env)
        if "error" in now:
            return now
        connector = now["connector"]
        specs = {p.name: p for p in connector.params}
        unknown = sorted(set(changes) - set(specs))
        if unknown:
            return {"status": "error", "error": f"A {entry.get('type')} connection has no setting named {', '.join(unknown)}"}
        for key in [k for k, p in specs.items() if p.secret and changes.get(k)]:
            name = f"{_sanitize_name(connection_name).upper()}_{key.upper()}"
            try:
                secrets[name] = one_line(str(changes[key]))
            except ValueError as e:
                return {"status": "error", "error": f"{key}: {e}"}
            changes[key] = f"${{{name}}}"
        then = _written_from(project_dir, connection_name, entry, {**env, **secrets}, changes)
        if "error" in then:
            return then
        problems = validate_connector_config(connector, {**entry, **changes})
        if problems:
            return {"status": "error", "error": "\n".join(problems), "validation_errors": problems}
        tested = _test(connector, then["resolved"])
        if not tested.get("success"):
            return {"status": "error", "error": tested.get("error", "Connection test failed")}
        taken = _taken_by_another(project_dir, raw.get("connections") or {}, connection_name, then["text"])
        if taken:
            return {"status": "error", "error": taken}
        by_hand = now["path"].is_file() and _change_to(project_dir, now["path"], now["text"]) is not None
        change = _change_to(project_dir, then["path"], then["text"])
        if by_hand and change and not overwrite:
            return {"status": "edited", "connection_name": connection_name, "change": change,
                    "script_path": then["path"].relative_to(project_dir).as_posix()}
        script, tables = (then["path"], then["text"]), then["tables"]
        loaded, loads = ([f"{schema}.{t}" for t in names] for names, schema in
                         (_tables_in(text, here=True) for text in (now["text"], then["text"])))

    try:
        with yamlio.edit_yaml(project_dir / "project.yml") as doc:
            saved = doc["connections"][connection_name]
            for key, value in changes.items():
                if value is None or value == "":
                    yamlio.delete_key(doc, "connections", connection_name, key)
                else:
                    yamlio.set_value(saved, key, value)
            if script and loaded != loads:
                _build_from(doc, connection_name, loaded, loads)
            if schedule is not None:
                _schedule_sync(doc, connection_name, schedule.strip() or None, project_dir)
    except yamlio.YamlLoadError as e:
        return {"status": "error", "error": f"Could not change project.yml: {e}"}
    for name, value in secrets.items():
        set_secret(project_dir, name, value)
    if script:
        script[0].parent.mkdir(parents=True, exist_ok=True)
        script[0].write_text(script[1], encoding="utf-8")
    return {"status": "success", "connection_name": connection_name, "tables": tables}


def _build_from(doc: Any, connection_name: str, loaded: list[str], loads: list[str]) -> None:
    """Let the connection's own stream build what reads the tables it loads now, where it named those it loaded before."""
    before, after = [f"source:{t}+" for t in loaded], [f"source:{t}+" for t in loads]
    stream = (doc.get("streams") or {}).get(f"sync-{_sanitize_name(connection_name)}")
    for step in (stream.get("steps") if isinstance(stream, dict) else None) or []:
        if isinstance(step, dict) and step.get("transform") == before:
            step["transform"] = after


def _schedule_sync(doc: Any, connection_name: str, schedule: str | None, project_dir: Path) -> None:
    """Set when the connection's own stream runs. One that somebody has taken away comes back when it gets a time."""
    from havn import yamlio

    name, script = f"sync-{_sanitize_name(connection_name)}", f"connector_{_sanitize_name(connection_name)}"
    streams = yamlio.ensure_map(doc, "streams")
    if isinstance(streams.get(name), dict):
        yamlio.set_value(streams[name], "schedule", schedule)
    elif schedule:
        tables, schema = _tables_in(read_project_text(project_dir / "ingest" / f"{script}.py"), here=True)
        yamlio.set_value(streams, name, _sync_stream(connection_name, script, [f"{schema}.{t}" for t in tables], schedule))


def remove_connector(
    project_dir: Path,
    connection_name: str,
) -> dict[str, Any]:
    """Remove a connector: delete script, remove from project.yml."""
    from havn.yamlio import YamlLoadError

    safe_name = _sanitize_name(connection_name)
    script_path = project_dir / "ingest" / f"connector_{safe_name}.py"

    # project.yml first: if it cannot be edited, nothing is removed.
    try:
        removed_config = _remove_from_project_yml(project_dir, connection_name)
    except YamlLoadError as e:
        return {
            "status": "error",
            "error": f"Could not remove the connection from project.yml: {e}",
            "invalid_config": True,
        }

    removed_script = False
    if script_path.exists():
        script_path.unlink()
        removed_script = True

    if not removed_script and not removed_config:
        return {"status": "error", "error": f"Connector '{connection_name}' not found"}

    return {
        "status": "success",
        "removed_script": removed_script,
        "removed_config": removed_config,
    }


# Words that make a key a secret when they stand alone in it, so that `auth` and
# `authHeader` count and `author` does not.
_SECRET_WORDS = frozenset((
    "password", "passwords", "passwd", "passphrase", "passcode", "pass", "pwd", "pw",
    "secret", "secrets", "token", "tokens", "credential", "credentials", "creds",
    "auth", "authorization", "bearer", "jwt", "cookie", "signature", "sig",
    "apikey", "accesskey", "secretkey", "privatekey",
))
# `key` alone is often a column name (primary_key, pagination_key).
_SECRET_KEY_PREFIXES = frozenset((
    "api", "access", "account", "auth", "client", "encryption", "license", "master",
    "private", "secret", "service", "shared", "signing", "storage", "subscription",
))
_PLAIN_HEADERS = frozenset(("accept", "accept-encoding", "accept-language", "content-type", "user-agent"))
_URL_LOGIN = re.compile(r"(?<=://)([^/?#\s:@]*):[^\s]*@")
_URL_TOKEN = re.compile(r"(?<=://)[^/?#\s:@]+@")
_ASSIGNMENT = re.compile(r"([\w.-]+)(\s*=\s*)('[^']*'|\"[^\"]*\"|[^;&\s]+)")


def looks_secret(key: str) -> bool:
    """Whether a setting with this name most likely holds a secret."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key))
    words = [w for w in re.split(r"[^a-z0-9]+", spaced.lower()) if w]
    if any(w in _SECRET_WORDS for w in words):
        return True
    return any(w in ("key", "keys") and before in _SECRET_KEY_PREFIXES
               for before, w in zip(words, words[1:]))


def _mask_text(value: str) -> str:
    """Mask logins inside a value: URLs, connection strings and JSON objects."""
    if value.lstrip().startswith(("{", "[")):
        try:
            return json.dumps(_mask_value(json.loads(value)))
        except ValueError:
            pass
    # user:password@host keeps the user name; token@host has nothing to keep.
    value = _URL_LOGIN.sub(r"\1:***@", value)
    value = _URL_TOKEN.sub(lambda m: m.group(0) if "***" in m.group(0) else "***@", value)
    return _ASSIGNMENT.sub(
        lambda m: f"{m.group(1)}{m.group(2)}***" if looks_secret(m.group(1)) else m.group(0), value
    )


def _mask_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _mask_param(k, v, frozenset()) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_value(v) for v in value]
    return _mask_text(value) if isinstance(value, str) else value


def _mask_param(key: str, value: Any, secret_names: frozenset[str], known: frozenset[str] = frozenset()) -> Any:
    if value is None or value == "":
        return value
    if key in secret_names or (key not in known and looks_secret(key)):
        return "***"
    if str(key).lower() == "headers":
        headers = value
        if isinstance(value, str):
            try:
                headers = json.loads(value)
            except ValueError:
                return "***"
        if not isinstance(headers, dict):
            return "***"
        masked = {h: v if str(h).lower() in _PLAIN_HEADERS else "***" for h, v in headers.items()}
        return json.dumps(masked) if isinstance(value, str) else masked
    return _mask_value(value)


def mask_connection_params(connector_type: str, params: dict[str, Any]) -> dict[str, Any]:
    """The settings of a connection, safe to show to anyone who may read the project.

    Masked are the parameters the connector itself calls secret, every other
    key that looks like one, and logins inside URLs and connection strings.
    A parameter the connector declares without ``secret`` is shown whatever its
    name (``auth_mode``, ``pagination_key``).
    """
    _ensure_connectors_loaded()
    connector = CONNECTORS.get(connector_type)
    specs = connector.params if connector is not None else []
    secret_names = frozenset(p.name for p in specs if p.secret)
    known = frozenset(p.name for p in specs)
    return {k: _mask_param(k, v, secret_names, known) for k, v in params.items()}


def _has_own_copy(connector_type: str, script_path: Path) -> bool:
    try:
        return script_path.is_file() and get_connector(connector_type).has_own_copy(read_project_text(script_path))
    except (ValueError, OSError, UnicodeDecodeError):
        return False


def list_configured_connectors(project_dir: Path) -> list[dict[str, Any]]:
    """List connectors that are configured in project.yml."""
    from havn.config import load_project

    config = load_project(project_dir)
    results = []
    for name, conn_config in config.connections.items():
        safe_name = _sanitize_name(name)
        script_path = project_dir / "ingest" / f"connector_{safe_name}.py"
        results.append({
            "name": name,
            "type": conn_config.type,
            "has_script": script_path.exists(),
            "script_path": f"ingest/connector_{safe_name}.py",
            "params": mask_connection_params(conn_config.type, conn_config.params),
            "own_copy": _has_own_copy(conn_config.type, script_path),
            "stream": f"sync-{safe_name}",
            "schedule": getattr(config.streams.get(f"sync-{safe_name}"), "schedule", None),
        })
    return results


# ---------------------------------------------------------------------------
# project.yml helpers
# ---------------------------------------------------------------------------


def _update_project_yml(
    project_dir: Path,
    connection_name: str,
    connection_params: dict[str, Any],
    script_filename: str,
    schedule: str | None = None,
    loads: list[str] | None = None,
) -> None:
    """Add a connection and sync stream to project.yml. The stream builds what reads the tables it ``loads``.

    The file is edited in place: the user's comments and formatting stay.
    """
    from havn import yamlio

    config_path = project_dir / "project.yml"
    stream_name = f"sync-{_sanitize_name(connection_name)}"
    with yamlio.edit_yaml(
        config_path,
        create=lambda: {"name": project_dir.name, "database": {"path": "warehouse.duckdb"}},
    ) as raw:
        # Add connection (a missing or null `connections:` becomes a mapping)
        connections = yamlio.ensure_map(raw, "connections")
        yamlio.set_value(connections, connection_name, connection_params)

        # Add sync stream
        streams = yamlio.ensure_map(raw, "streams")
        yamlio.set_value(streams, stream_name,
                         _sync_stream(connection_name, script_filename.replace(".py", ""), loads, schedule))


def _sync_stream(connection_name: str, script: str, loads: list[str] | None, schedule: str | None) -> dict[str, Any]:
    return {
        "description": f"Sync data from {connection_name}",
        "steps": [
            {"ingest": [script]},
            {"transform": [f"source:{table}+" for table in loads] if loads else ["all"]},
        ],
        "schedule": schedule,
    }


def _remove_from_project_yml(project_dir: Path, connection_name: str) -> bool:
    """Remove a connection and its sync stream from project.yml."""
    config_path = project_dir / "project.yml"
    if not config_path.exists():
        return False

    from havn import yamlio

    removed = False
    stream_name = f"sync-{_sanitize_name(connection_name)}"
    # Nothing is written unless something was removed (an unchanged
    # document is never rewritten).
    with yamlio.edit_yaml(config_path) as raw:
        # Remove connection
        if yamlio.delete_key(raw, "connections", connection_name):
            removed = True
        # Remove sync stream
        if yamlio.delete_key(raw, "streams", stream_name):
            removed = True

    return removed
