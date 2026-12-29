"""Project configuration: project.yml parsing and defaults."""

from __future__ import annotations

from havn.textio import read_project_text

import functools
import logging
import os
import re
from pathlib import Path
from typing import Any, Callable, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator, model_validator


_MEMORY = re.compile(r"(\d+(?:\.\d+)?)\s*(%|[kmgt](?:i?b)?)", re.IGNORECASE)
_MEMORY_FACTOR = {"k": 1000, "m": 1000**2, "g": 1000**3, "t": 1000**4}
_MEMORY_LEAST = 16 * 1000**2


def check_memory_limit(value: str) -> str:
    """``value`` as DuckDB can use it; ValueError when no warehouse would open with it.

    DuckDB takes ``0GB`` and ``10KB`` without a word and fails at the first
    query, so a limit is checked before anything connects.
    """
    text = value.strip()
    if text.lower() == "none":
        return text
    found = _MEMORY.fullmatch(text)
    if not found:
        raise ValueError(f"memory_limit is {text!r}. Write a size, such as 4GB or 512MB, or a share, such as 75%")
    number, unit = float(found[1]), found[2].lower()
    if unit == "%":
        if number < 1:
            raise ValueError(f"memory_limit is {text!r}. The smallest share is 1%")
    elif number * _MEMORY_FACTOR[unit[0]] < _MEMORY_LEAST:
        raise ValueError(f"memory_limit is {text!r}. DuckDB needs at least 16MB")
    elif number * _MEMORY_FACTOR[unit[0]] > 1000 * _MEMORY_FACTOR["t"]:
        raise ValueError(f"memory_limit is {text!r}. The most that can be set is 1000TB")
    return text


class DatabaseConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    backend: Literal["duckdb", "ducklake"] = "duckdb"
    path: str = "warehouse.duckdb"           # duckdb backend only
    catalog: str | None = None                # ducklake: postgres URI or .ducklake file
    data_path: str | None = None              # ducklake: local dir or s3:// URI
    metadata_schema: str | None = None        # ducklake: Postgres schema override (cloud)
    encrypted: bool = False                   # ducklake: Parquet encryption
    memory_limit: str | None = None           # e.g. "4GB", "75%", "512MB"
    threads: int | None = None                # max DuckDB threads

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        # Every command and every worker opens the warehouse for itself, so a
        # database in memory would be a new empty one each time.
        if value.strip().startswith(":memory:"):
            raise ValueError("the warehouse is a file, and ':memory:' is not one. Use a name such as test_warehouse.duckdb")
        return value

    @field_validator("memory_limit", mode="before")
    @classmethod
    def _validate_memory_limit(cls, value: Any) -> Any:
        if value is None or not str(value).strip():
            return None
        return check_memory_limit(str(value))

    @model_validator(mode="after")
    def _validate_ducklake(self) -> "DatabaseConfig":
        if self.backend == "ducklake":
            if not self.catalog:
                raise ValueError("ducklake backend requires 'catalog'")
            if not self.data_path:
                raise ValueError("ducklake backend requires 'data_path'")
        return self


class ConnectionConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str = ""
    params: dict[str, Any] = Field(default_factory=dict)


class StreamStep(BaseModel):
    """A single step in a stream: ingest, transform, or export."""
    model_config = ConfigDict(extra="ignore")

    action: str  # "ingest", "transform", "export"
    targets: list[str]  # script names or model paths, ["all"] for everything


class StreamConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    description: str = ""
    steps: list[StreamStep] = Field(default_factory=list)
    schedule: str | None = None  # cron expression or None for on-demand
    retries: int = 0  # number of retry attempts for failed steps
    retry_delay: int = 5  # seconds between retries
    webhook_url: str | None = None  # POST notification on completion/failure
    # Per-stream overrides of the `scheduler:` defaults; None = use the default.
    # Kept as written; `havn validate` and scheduler start report bad values.
    overlap: Any = None   # "skip" | "queue"
    catchup: Any = None   # bool
    timezone: Any = None  # IANA name, or "local"
    # Unit tests before a model is built; None = `quality.unit_tests_before_build`.
    unit_tests: bool | None = None


SCHEDULER_OVERLAP_POLICIES = ("skip", "queue")


POSTGRES_TLS_MODES = ("required", "proxy", "off")


class PostgresEndpointConfig(BaseModel):
    """``server.postgres:`` in project.yml: the PostgreSQL endpoint that BI tools connect to.

    Off until ``port`` is set. ``tls`` is ``required`` (remote clients must
    encrypt, which needs ``cert`` and ``key``), ``proxy`` (a reverse proxy in
    front ends TLS) or ``off``. ``proxy_protocol`` says that proxy opens each
    connection with a PROXY protocol header naming the client. ``public_host`` and ``public_port`` are what
    people outside type, when that differs from what the server listens on.
    """
    model_config = ConfigDict(extra="ignore")

    port: int | None = None
    host: str | None = None
    cert: str | None = None
    key: str | None = None
    tls: str = "required"
    # With ``tls: proxy``: the proxy opens every connection with a PROXY protocol header.
    proxy_protocol: bool = False
    public_host: str | None = None
    public_port: int | None = None


class ServerConfig(BaseModel):
    """``server:`` in project.yml: how ``havn serve`` listens."""
    model_config = ConfigDict(extra="ignore")

    # Addresses or networks of reverse proxies whose X-Forwarded-For is
    # believed; checked by server/trusted_proxy.py.
    trusted_proxies: list[str] = Field(default_factory=list)
    postgres: PostgresEndpointConfig = Field(default_factory=PostgresEndpointConfig)


def _port(value: Any, name: str) -> int | None:
    if value is None or value == "":
        return None
    try:
        port = int(value) if not isinstance(value, bool) else -1
    except (TypeError, ValueError):
        port = -1
    if not 0 < port < 65536:
        raise ProjectConfigError(f"project.yml: '{name}' must be a port number, not {value!r}")
    return port


def _parse_server(raw: Any) -> ServerConfig:
    section = _mapping(raw or None, "server")
    given = section.get("trusted_proxies") or []
    pg = _mapping(section.get("postgres"), "server.postgres")
    tls = str(pg.get("tls") or "required").lower()
    if tls not in POSTGRES_TLS_MODES:
        raise ProjectConfigError(
            f"project.yml: 'server.postgres.tls' must be one of {', '.join(POSTGRES_TLS_MODES)}, not {pg.get('tls')!r}"
        )

    def text(key: str) -> str | None:
        value = pg.get(key)
        return str(value) if value not in (None, "") else None

    return ServerConfig(
        trusted_proxies=[str(a) for a in (given if isinstance(given, list) else [given])],
        postgres=PostgresEndpointConfig(
            port=_port(pg.get("port"), "server.postgres.port"),
            host=text("host"), cert=text("cert"), key=text("key"), tls=tls,
            public_host=text("public_host"),
            public_port=_port(pg.get("public_port"), "server.postgres.public_port"),
        ),
    )


class BackupConfig(BaseModel):
    """``backup:`` in project.yml: the copy ``havn serve`` takes of the warehouse each night."""
    model_config = ConfigDict(extra="ignore")

    nightly: bool = True
    at: str = Field("03:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    #: Nightly ones to keep. Backups somebody took themselves are not counted, and not removed.
    keep: int = Field(7, ge=1, le=365)


class SchedulerConfig(BaseModel):
    """``scheduler:`` in project.yml: how ``havn schedule start`` / ``serve --schedule`` run.

    ``max_concurrent`` is the size of the worker pool. It defaults to 1: runs
    in one warehouse that overlap can fail on DuckDB write-write conflicts
    (metadata tables, landing tables two ingest scripts both replace), so
    only raise it for streams and jobs that write disjoint tables.

    ``overlap``, ``catchup`` and ``timezone`` are defaults that a stream (in
    project.yml) or a job file can override. ``problems`` collects values
    that could not be read; they are reported by ``havn validate`` and stop
    the scheduler from starting, instead of being silently replaced.
    """
    model_config = ConfigDict(extra="ignore")

    max_concurrent: int = 1
    overlap: str = "skip"
    catchup: bool = False
    timezone: str | None = None   # IANA name; None = server local time
    history_days: int = 30        # retention of _havn.schedule_history
    #: What runs that start by themselves are made from (engine/main_code.py): a branch, or "folder".
    #: None: the main branch on a server with sign-in, else the folder.
    branch: str | None = None
    problems: list[str] = Field(default_factory=list)


def parse_bool_setting(value: Any) -> bool | None:
    """A YAML boolean (or "true"/"false"/"yes"/"no"/"on"/"off"); None if not one."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("true", "yes", "on", "1"):
            return True
        if v in ("false", "no", "off", "0"):
            return False
    return None


def _parse_waking(raw: dict) -> dict[str, Any]:
    """The part of ``alerts:`` about mail, runs that did not start and the watcher. A value that cannot be read is logged and left at its default."""
    out: dict[str, Any] = {}
    to = raw.get("email_to")
    if to:
        out["email_to"] = [str(a).strip() for a in (to if isinstance(to, list) else str(to).split(",")) if str(a).strip()]
    for key, least in (("not_started_minutes", 0), ("heartbeat_minutes", 1)):
        if raw.get(key) is None:
            continue
        try:
            out[key] = max(least, int(raw[key]))
        except (TypeError, ValueError):
            logging.getLogger("havn.config").warning("alerts.%s must be a whole number, not %r", key, raw[key])
    if raw.get("heartbeat_url"):
        out["heartbeat_url"] = str(raw["heartbeat_url"]).strip()
    out["heartbeat_internal"] = parse_bool_setting(raw.get("heartbeat_internal")) or False
    return out


def _parse_scheduler(raw_section: Any) -> SchedulerConfig:
    """Parse ``scheduler:``. Never raises; unreadable values go to ``problems``."""
    if raw_section is None:
        return SchedulerConfig()
    if not isinstance(raw_section, dict):
        return SchedulerConfig(problems=["scheduler: must be a mapping"])
    problems: list[str] = []
    cfg = SchedulerConfig()

    if "max_concurrent" in raw_section:
        raw = raw_section["max_concurrent"]
        try:
            value = int(raw)
            if isinstance(raw, bool) or value < 1 or str(raw).strip() != str(value):
                raise ValueError
            cfg.max_concurrent = value
        except (TypeError, ValueError):
            problems.append(f"scheduler.max_concurrent must be a whole number of at least 1, not {raw!r}")

    if raw_section.get("overlap") is not None:
        raw = str(raw_section["overlap"]).strip().lower()
        if raw in SCHEDULER_OVERLAP_POLICIES:
            cfg.overlap = raw
        else:
            problems.append(f"scheduler.overlap must be skip or queue, not {raw_section['overlap']!r}")

    if raw_section.get("catchup") is not None:
        value = parse_bool_setting(raw_section["catchup"])
        if value is None:
            problems.append(f"scheduler.catchup must be true or false, not {raw_section['catchup']!r}")
        else:
            cfg.catchup = value

    if raw_section.get("timezone") is not None:
        cfg.timezone = str(raw_section["timezone"]).strip() or None

    if raw_section.get("branch") is not None:
        cfg.branch = str(raw_section["branch"]).strip() or None

    if raw_section.get("history_days") is not None:
        raw = raw_section["history_days"]
        try:
            value = int(raw)
            if isinstance(raw, bool) or value < 1:
                raise ValueError
            cfg.history_days = value
        except (TypeError, ValueError):
            problems.append(f"scheduler.history_days must be a whole number of at least 1, not {raw!r}")

    cfg.problems = problems
    return cfg


class LintConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    dialect: str = "duckdb"
    rules: list[str] = Field(default_factory=list)


class AnomalyDetectionConfig(BaseModel):
    """Configuration for statistical anomaly detection on model profiles."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    lookback: int = 30  # Number of historical profiles to consider
    threshold: float = 2.0  # Z-score threshold for anomaly flagging
    notify: list[str] = Field(default_factory=list)  # ["slack", "webhook", "log"]


class QualityConfig(BaseModel):
    """Configuration for data quality features."""
    model_config = ConfigDict(extra="ignore")

    anomaly_detection: AnomalyDetectionConfig = Field(default_factory=AnomalyDetectionConfig)
    # Run a model's unit tests before it is built; one that fails holds back the model and what is
    # below it. A job, a stream and `havn transform` can each say otherwise.
    unit_tests_before_build: bool = True


class AlertsConfig(BaseModel):
    """Configuration for pipeline alerts and notifications."""
    model_config = ConfigDict(extra="ignore")

    slack_webhook_url: str | None = None
    webhook_url: str | None = None
    channels: list[str] = Field(default_factory=list)  # ["slack", "webhook", "log"]
    on_success: bool = True
    on_failure: bool = True
    on_assertion_failure: bool = True
    on_stale: bool = True
    freshness_hours: float = 24.0  # Max hours before a model is considered stale
    #: Who gets an alert by e-mail, through the mail server in ``reports.smtp``.
    email_to: list[str] = Field(default_factory=list)
    #: A scheduled run that has not started this many minutes after its time is told. 0: never.
    not_started_minutes: int = 15
    #: Called every ``heartbeat_minutes`` while the server is well, for a watcher outside of it.
    heartbeat_url: str | None = None
    heartbeat_minutes: int = 5
    #: The watcher stands in a private network. Without this only public addresses are called.
    heartbeat_internal: bool = False
    #: Set from ``reports.smtp``, so that whoever has the alerts can send them.
    smtp: Any = Field(default=None, exclude=True, repr=False)


class EnvironmentConfig(BaseModel):
    """A single environment override (e.g. dev, prod)."""
    model_config = ConfigDict(extra="ignore")

    database: dict[str, Any] = Field(default_factory=dict)  # {"path": "dev.duckdb"}
    connections: dict[str, dict[str, Any]] = Field(default_factory=dict)
    # Name of another environment whose warehouse supplies the models this one
    # has not built. Read at transform time only (see engine/defer.py); it
    # never changes what is written, which is always this environment's file.
    defer: str | None = None


DEFAULT_BRANCH_PATH = ".havn/branches/{branch}.duckdb"


class BranchesConfig(BaseModel):
    """``branches:`` in project.yml: a warehouse per git branch.

    Off unless ``enabled``. When it is on and the checked-out git branch is
    not one of ``main``, the warehouse resolves to ``path`` with ``{branch}``
    replaced by a filename-safe form of the branch name, and every model that
    warehouse has not built is read from ``base`` (see engine/branches.py).
    """
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    # Environment whose warehouse is the base. None means the top-level
    # ``database.path`` (a project without environments).
    base: str | None = None
    # Git branches that use the ordinary resolution, never a branch
    # warehouse. Empty means "main, or master when there is no main".
    main: list[str] = Field(default_factory=list)
    path: str = DEFAULT_BRANCH_PATH


class BranchState(BaseModel):
    """How the warehouse was resolved with respect to git branches.

    Always present on a loaded config. ``active`` says whether the warehouse
    was redirected to a branch file; when it was not, ``reason`` says why
    (branches off, on the main branch, detached HEAD, ``--env`` given, ...),
    which is what ``havn branch status`` and ``havn env show`` print.
    """
    model_config = ConfigDict(extra="ignore")

    active: bool = False
    reason: str = ""
    git_branch: str | None = None      # what git (or HAVN_BRANCH / --branch) says
    source: str = "git"                # "git", "HAVN_BRANCH", "--branch", "none"
    detached: bool = False
    in_repo: bool = False
    main_branches: list[str] = Field(default_factory=list)
    slug: str | None = None            # filename-safe branch name
    path: str | None = None            # branch warehouse, as configured (relative ok)
    base: str | None = None            # base environment name, None = top-level db
    base_label: str = "main"           # how the base is named in messages
    base_path: str | None = None       # base warehouse path (relative ok)
    base_overridden: bool = False      # --base PATH replaced the configured base


class SourceColumn(BaseModel):
    """A column in a source table."""
    model_config = ConfigDict(extra="ignore")

    name: str
    description: str = ""


class SourceTable(BaseModel):
    """A declared external source table."""
    model_config = ConfigDict(extra="ignore")

    name: str
    description: str = ""
    columns: list[SourceColumn] = Field(default_factory=list)
    loaded_at_column: str | None = None


class SourceConfig(BaseModel):
    """An external data source declaration."""
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    name: str
    schema_name: str = Field(default="landing", alias="schema")
    description: str = ""
    tables: list[SourceTable] = Field(default_factory=list)
    freshness_hours: float | None = None  # max age SLA
    connection: str | None = None

    @property
    def schema(self) -> str:
        return self.schema_name


class ExposureConfig(BaseModel):
    """A downstream consumer declaration."""
    model_config = ConfigDict(extra="ignore")

    name: str
    description: str = ""
    owner: str = ""
    depends_on: list[str] = Field(default_factory=list)
    type: str = ""  # "dashboard", "report", "ml_model", etc.
    url: str = ""


class RewindConfig(BaseModel):
    """Configuration for Pipeline Rewind (time-travel debugging)."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    retention: str = "7d"
    max_storage: float | None = None  # GB cap
    dedup: bool = True
    exclude: list[str] = Field(default_factory=list)


class SentinelConfig(BaseModel):
    """Configuration for Schema Sentinel (upstream schema change detection)."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    on_change: str = "pause"  # 'pause', 'warn', 'continue'
    track_ordering: bool = False
    rename_inference: bool = True
    auto_fix: bool = False
    select_star_warning: bool = True


class DenyRule(BaseModel):
    """A single column-level deny rule.

    Models in any of ``forbid_in_schemas`` may not reference ``column``: a
    name alone, or a column of one table (``silver.customers.national_id``).
    ``havn check`` reports a model that does and ``havn transform`` does not
    build it (engine/transform/deny.py). Ad-hoc queries are not checked.
    """
    model_config = ConfigDict(extra="ignore")

    column: str
    forbid_in_schemas: list[str] = Field(default_factory=list)
    reason: str = ""


class SnapshotsConfig(BaseModel):
    """Project-wide shape of the meta columns a `materialized=snapshot` model writes.

    ``meta_columns`` renames any of ``valid_from``, ``valid_to``,
    ``is_current``, ``row_hash`` and ``is_deleted`` -- the point is that a
    project migrating from dbt can keep reading ``dbt_valid_from`` without
    rewriting every downstream model. ``valid_to_current`` is a SQL literal
    written into the open row's ``valid_to`` instead of NULL, because most BI
    tools filter a sentinel date more comfortably than a NULL.
    """

    meta_columns: dict[str, str] = Field(default_factory=dict)
    valid_to_current: str | None = None


class PoliciesConfig(BaseModel):
    """Project-level policy framework, declared under ``policies:`` in ``project.yml``."""
    model_config = ConfigDict(extra="ignore")

    deny: list[DenyRule] = Field(default_factory=list)


class GovernanceConfig(BaseModel):
    """Masking, row-level security and governed Python, under ``governance:``.

    ``python``: how a script or notebook run by a user that masking or row
    policies apply to is executed. ``subprocess`` (default) runs it in a
    separate process whose ``db`` sends SQL to the server, which governs it;
    ``refuse`` does not run it at all.

    ``isolation``: ``best_effort`` (default) runs governed Python even where
    the operating system does not keep the warehouse file away from the
    child process (Linux and macOS: the child runs as the same OS user), with
    Python-level guards only and a warning in the run log; ``strict`` refuses
    to run it there.

    ``pii_schemas``: schemas where ``havn validate`` warns about a column
    that carries PII without a masking policy (exposures' tables and the
    tables export scripts read are always checked).
    """
    model_config = ConfigDict(extra="ignore")

    python: str = "subprocess"
    isolation: str = "best_effort"
    pii_schemas: list[str] = Field(default_factory=lambda: ["gold"])


GOVERNANCE_CHOICES = {
    "python": ("subprocess", "refuse"),
    "isolation": ("best_effort", "strict"),
}


def _parse_governance(raw: Any) -> GovernanceConfig:
    """Parse ``governance:``. A value that is not one of the choices is an error.

    The other optional sections fall back to their defaults on bad input. Here
    the defaults are the permissive values, so a typo in ``refuse`` would
    quietly let governed users run Python.
    """
    section = _mapping(raw or None, "governance")
    out: dict[str, Any] = {}
    for key, choices in GOVERNANCE_CHOICES.items():
        if section.get(key) is None:
            continue
        value = str(section[key]).strip().lower()
        if value not in choices:
            raise ProjectConfigError(
                f"governance.{key} is '{section[key]}'; it must be one of: {', '.join(choices)}"
            )
        out[key] = value
    schemas = section.get("pii_schemas")
    if schemas is not None:
        out["pii_schemas"] = [str(s) for s in (schemas if isinstance(schemas, list) else [schemas])]
    return GovernanceConfig(**out)


class StreamingMaintenanceConfig(BaseModel):
    """How often ``havn serve`` tidies a DuckLake warehouse (seconds, and days kept)."""
    model_config = ConfigDict(extra="ignore")

    flush_interval: int = Field(default=600, ge=1)
    merge_interval: int = Field(default=1800, ge=1)
    checkpoint_interval: int = Field(default=86400, ge=1)
    snapshot_retention_days: int = Field(default=7, ge=1)


class StreamingConfig(BaseModel):
    """Webhook events and DuckLake housekeeping, under ``streaming:``.

    ``flush_interval``: seconds between two rounds of moving staged webhook
    events to ``landing``. ``batch_size``: events per source moved in one round.
    """
    model_config = ConfigDict(extra="ignore")

    flush_interval: float = Field(default=15.0, gt=0)
    batch_size: int = Field(default=500, ge=1)
    maintenance: StreamingMaintenanceConfig = Field(default_factory=StreamingMaintenanceConfig)


class ValidationConfig(BaseModel):
    """What `havn validate` reports beyond errors, declared under ``validation:``."""
    model_config = ConfigDict(extra="ignore")

    schema_drift: str = "off"  # "warn" | "off"


class EmbedConfig(BaseModel):
    """Which sites may frame published dashboards, under ``sharing.embed:``."""
    model_config = ConfigDict(extra="ignore")

    # Origins allowed in the published page's CSP frame-ancestors, e.g.
    # "https://intranet.example.com". Empty means same-origin framing only.
    allowed_origins: list[str] = Field(default_factory=list)


class SharingConfig(BaseModel):
    """Published dashboards, declared under ``sharing:`` in ``project.yml``."""
    model_config = ConfigDict(extra="ignore")

    public_links: bool = True  # false refuses to create or serve public links
    max_public_link_days: int | None = None  # cap on a public link's expiry
    embed: EmbedConfig = Field(default_factory=EmbedConfig)


class SmtpConfig(BaseModel):
    """Outgoing mail for scheduled reports, under ``reports.smtp:``.

    Values may reference ``.env`` secrets as ``${VAR}``.
    """
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    host: str | None = None
    port: int = 587
    username: str | None = None
    password: str | None = None
    from_address: str | None = Field(default=None, alias="from")
    starttls: bool = True
    ssl: bool = False  # implicit TLS (port 465); overrides starttls
    timeout: int = 30


class ReportsConfig(BaseModel):
    """Scheduled dashboard reports, under ``reports:`` in ``project.yml``."""
    model_config = ConfigDict(extra="ignore")

    base_url: str | None = None  # e.g. https://havn.example.com, for links in reports
    smtp: SmtpConfig = Field(default_factory=SmtpConfig)
    slack_webhook_url: str | None = None  # default Slack target; falls back to alerts.slack_webhook_url
    allowed_recipient_domains: list[str] = Field(default_factory=list)  # empty = any
    max_rows_per_widget: int = 1000  # rows rendered/attached per widget
    charts: str = "auto"  # "auto" (matplotlib when installed) | "off"

    @field_validator("charts", mode="before")
    @classmethod
    def _charts_flag(cls, v: Any) -> str:
        # YAML reads a bare `off` / `on` as a boolean.
        if v is False:
            return "off"
        if v is True or v is None:
            return "auto"
        return str(v).lower()
class PackageConfig(BaseModel):
    """One entry under ``packages:`` in ``project.yml``.

    Either a git source (``git`` plus a required ``rev``) or a local directory
    (``path``). ``rev`` is required for git sources because an unpinned clone
    makes a build unreproducible; a branch name is accepted but warned about,
    since a branch moves under you.
    """

    model_config = ConfigDict(extra="ignore")

    name: str
    git: str | None = None
    rev: str | None = None
    path: str | None = None

    @model_validator(mode="after")
    def _validate_source(self) -> "PackageConfig":
        from havn.engine.utils import validate_identifier

        validate_identifier(self.name, "package name")
        if self.git and self.path:
            raise ValueError(
                f"package '{self.name}': set either 'git' or 'path', not both"
            )
        if not self.git and not self.path:
            raise ValueError(
                f"package '{self.name}': needs a 'git' URL or a local 'path'"
            )
        if self.git and not self.rev:
            raise ValueError(
                f"package '{self.name}': git packages need a 'rev' "
                "(tag, branch or commit) so installs are reproducible"
            )
        return self


class PerfAdviceConfig(BaseModel):
    """Thresholds for the performance advisor's rules (``performance.advice``).

    Every rule stays quiet below these, so a small project gets no advice
    about problems it does not have.
    """
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    big_table_rows: int = 1_000_000      # "huge" for full-refresh / DISTINCT / scan rules
    min_duration_ms: int = 1_000         # a build faster than this is never worth advice
    fanout_ratio: float = 10.0           # join output / largest input
    fanout_min_rows: int = 100_000       # ...and at least this many output rows
    scan_selectivity: float = 0.05       # rows kept / rows scanned below this = small slice
    view_consumers: int = 3              # a view read by this many models
    unused_days: int = 14                # no reads for this long = unused table
    udf_rows: int = 100_000              # rows through a Python UDF before it counts as hot
    append_growth: float = 0.10          # per-run growth at or below this = append-only


class PerformanceConfig(BaseModel):
    """``performance:`` in project.yml: what the advisor records and keeps.

    ``capture_plans`` is ``true`` (profile every build), ``sampled`` (a
    ``sample_rate`` share of builds, plus any model with too few plans) or
    ``false`` (durations and row counts only). Plans come from DuckDB's own
    profiler on the build statement, so the query is never run twice.
    """
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    capture_plans: str = "true"
    sample_rate: float = 0.25
    retention_days: int = 90
    plan_retention: int = 20             # newest builds per model that keep their plan
    regression_lookback: int = 20        # builds of history a run is compared with
    regression_min_history: int = 5
    regression_threshold: float = 3.5    # robust z-score (median / MAD)
    regression_min_ratio: float = 1.5    # and at least this much slower than the median
    regression_min_delta_ms: int = 500   # and at least this many ms slower
    alert_on_regression: bool = True
    advice: PerfAdviceConfig = Field(default_factory=PerfAdviceConfig)

    @model_validator(mode="before")
    @classmethod
    def _normalize_capture(cls, data: Any) -> Any:
        if isinstance(data, dict) and "capture_plans" in data:
            raw = data["capture_plans"]
            if isinstance(raw, bool) or raw is None:
                value = "true" if raw else "false"
            else:
                value = str(raw).strip().lower()
                value = {"yes": "true", "on": "true", "always": "true",
                         "no": "false", "off": "false", "never": "false"}.get(value, value)
            if value not in ("true", "false", "sampled"):
                raise ValueError(
                    f"performance.capture_plans must be true, false or sampled, not {raw!r}"
                )
            data = {**data, "capture_plans": value}
        return data


class PrometheusConfig(BaseModel):
    """``telemetry.prometheus``: the ``GET /metrics`` scrape endpoint."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    # Bearer token a scraper may present instead of a user token. Usually
    # ``${HAVN_METRICS_TOKEN}`` so the secret lives in .env.
    token: str | None = None
    # ``false`` (always authenticate when auth is on), ``localhost`` (a scraper
    # on 127.0.0.1 / ::1 needs no token) or ``true`` (anyone may scrape).
    allow_unauthenticated: str = "false"
    include_models: bool = True          # per-model series (one label per model)

    @model_validator(mode="before")
    @classmethod
    def _normalize_allow(cls, data: Any) -> Any:
        if isinstance(data, dict) and "allow_unauthenticated" in data:
            raw = data["allow_unauthenticated"]
            value = ("true" if raw else "false") if isinstance(raw, bool) else str(raw).strip().lower()
            if value not in ("true", "false", "localhost"):
                raise ValueError(
                    "telemetry.prometheus.allow_unauthenticated must be true, false or localhost"
                )
            data = {**data, "allow_unauthenticated": value}
        return data


class OtelConfig(BaseModel):
    """``telemetry.opentelemetry``: OTLP/HTTP traces of runs, models and API requests."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    endpoint: str = "http://localhost:4318/v1/traces"
    headers: dict[str, str] = Field(default_factory=dict)
    service_name: str = "havn"
    trace_api: bool = True               # one span per API request


class OpenLineageConfig(BaseModel):
    """``telemetry.openlineage``: RunEvents per model build, to HTTP or a file."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    transport: Literal["http", "file"] = "http"
    url: str = "http://localhost:5000"   # Marquez default; /api/v1/lineage is appended
    endpoint: str = "api/v1/lineage"
    api_key: str | None = None
    path: str = "openlineage.jsonl"      # file transport, relative to the project
    namespace: str | None = None         # job namespace; default havn://<project name>
    dataset_namespace: str | None = None  # default duckdb://<warehouse file>
    column_lineage: bool = True
    timeout_s: float = 5.0


class TelemetryConfig(BaseModel):
    """``telemetry:`` in project.yml. Every exporter is off until enabled."""
    model_config = ConfigDict(extra="ignore")

    prometheus: PrometheusConfig = Field(default_factory=PrometheusConfig)
    opentelemetry: OtelConfig = Field(default_factory=OtelConfig)
    openlineage: OpenLineageConfig = Field(default_factory=OpenLineageConfig)


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="ignore", arbitrary_types_allowed=True)

    name: str = "default"
    description: str = ""
    sample: bool = False
    #: The currency of the amounts, such as NOK. None: the one of the accounts, where they say.
    currency: str | None = None
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    connections: dict[str, ConnectionConfig] = Field(default_factory=dict)
    streams: dict[str, StreamConfig] = Field(default_factory=dict)
    scheduler: SchedulerConfig = Field(default_factory=SchedulerConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    lint: LintConfig = Field(default_factory=LintConfig)
    alerts: AlertsConfig = Field(default_factory=AlertsConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
    rewind: RewindConfig = Field(default_factory=RewindConfig)
    sentinel: SentinelConfig = Field(default_factory=SentinelConfig)
    policies: PoliciesConfig = Field(default_factory=PoliciesConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)
    sharing: SharingConfig = Field(default_factory=SharingConfig)
    reports: ReportsConfig = Field(default_factory=ReportsConfig)
    governance: GovernanceConfig = Field(default_factory=GovernanceConfig)
    snapshots: SnapshotsConfig = Field(default_factory=SnapshotsConfig)
    environments: dict[str, EnvironmentConfig] = Field(default_factory=dict)
    active_environment: str | None = None
    branches: BranchesConfig = Field(default_factory=BranchesConfig)
    branch: BranchState = Field(default_factory=BranchState)
    sources: list[SourceConfig] = Field(default_factory=list)
    exposures: list[ExposureConfig] = Field(default_factory=list)
    packages: list[PackageConfig] = Field(default_factory=list)
    resources: dict[str, dict[str, Any]] = Field(default_factory=dict)
    streaming: StreamingConfig = Field(default_factory=StreamingConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    telemetry: TelemetryConfig = Field(default_factory=TelemetryConfig)
    # Raw `live:` section; read through havn.engine.live.settings.LiveSettings.
    live: dict[str, Any] = Field(default_factory=dict)
    project_dir: Path = Field(default_factory=Path.cwd)
    _raw: dict[str, Any] = PrivateAttr(default_factory=dict)


class ProjectConfigError(ValueError):
    """project.yml cannot be read: a syntax error, or a value of the wrong shape.

    A ValueError so existing callers that guard config loading with
    ``except ValueError`` keep working.
    """


def _mapping(value: Any, name: str) -> dict[str, Any]:
    """``value`` as a dict; an empty section (None) is an empty mapping."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ProjectConfigError(
            f"project.yml: '{name}' must be a mapping, not {_yaml_kind(value)}"
        )
    return value


def _text(value: Any, default: str) -> str:
    return default if value is None or isinstance(value, (list, dict)) else str(value)


def _currency(value: Any) -> str | None:
    code = str(value or "").strip().upper()
    if not code:
        return None
    if not re.fullmatch(r"[A-Z]{3}", code):
        logging.getLogger("havn.config").warning("project.yml: currency is %r. Write three letters, such as NOK", value)
        return None
    return code


def _yaml_kind(value: Any) -> str:
    if isinstance(value, list):
        return "a list"
    if isinstance(value, dict):
        return "a mapping"
    return f"{type(value).__name__} {value!r}"


def read_raw_project(config_path: Path) -> dict[str, Any]:
    """project.yml as a plain dict, without expanding ``${VAR}`` or validating sections.

    Raises ProjectConfigError for a syntax error or a top level that is not a mapping.
    """
    try:
        raw = yaml.safe_load(read_project_text(config_path)) or {}
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        problem = getattr(e, "problem", None) or str(e).splitlines()[0]
        raise ProjectConfigError(f"project.yml is not valid YAML{where}: {problem}") from e
    if not isinstance(raw, dict):
        raise ProjectConfigError(
            f"project.yml must be a mapping of settings at the top level, not {_yaml_kind(raw)}"
        )
    return raw


def raw_environments(raw: dict[str, Any]) -> dict[str, Any]:
    """The ``environments:`` mapping of a raw project.yml; empty when absent or falsy."""
    return _mapping(raw.get("environments") or None, "environments")


def _parse_section(model: type[BaseModel], raw_section: Any, name: str) -> BaseModel:
    """Parse an optional mapping section, falling back to defaults on bad input.

    A malformed optional section (a typo in ``reports.smtp.port``) is logged
    and ignored rather than failing every command that loads the project.
    """
    if not isinstance(raw_section, dict):
        return model()
    try:
        return model.model_validate(raw_section)
    except Exception as e:  # pydantic.ValidationError
        logging.getLogger("havn.config").warning("Ignoring invalid '%s:' section: %s", name, e)
        return model()


def _parse_database(raw_section: dict[str, Any]) -> DatabaseConfig:
    """The ``database:`` section; ProjectConfigError with one line per wrong value."""
    try:
        return DatabaseConfig(**raw_section)
    except ValidationError as e:
        raise ProjectConfigError(f"project.yml: {_wrong_values(e, 'database')}") from e


def _wrong_values(e: ValidationError, section: str = "") -> str:
    """What is wrong, setting by setting, without the library's own preamble."""
    problems = []
    for error in e.errors():
        where = ".".join(part for part in (section, *(str(at) for at in error["loc"])) if part)
        what = error["msg"].removeprefix("Value error, ")
        if error["type"] == "value_error":
            problems.append(what if error["loc"] else f"{where}: {what}")
        else:
            problems.append(f"{where} is {error['input']!r}. {what}")
    return "; ".join(problems)


def _expand_env_vars(value: Any) -> Any:
    """Expand ${ENV_VAR} references in string values."""
    if isinstance(value, str):
        return re.sub(
            r"\$\{(\w+)\}",
            lambda m: os.environ.get(m.group(1), m.group(0)),
            value,
        )
    if isinstance(value, dict):
        return {k: _expand_env_vars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_env_vars(v) for v in value]
    return value


def _parse_stream_steps(raw_steps: list[dict]) -> list[StreamStep]:
    if raw_steps is not None and not isinstance(raw_steps, list):
        raise ProjectConfigError(f"project.yml: 'steps' of a stream must be a list, not {_yaml_kind(raw_steps)}")
    steps = []
    for step_dict in raw_steps or []:
        for action, targets in _mapping(step_dict, "a step of a stream").items():
            if isinstance(targets, str):
                targets = [targets]
            steps.append(StreamStep(action=action, targets=targets))
    return steps


def _parse_sources(project_dir: Path) -> list[SourceConfig]:
    """Parse sources.yml if it exists."""
    sources_path = project_dir / "sources.yml"
    if not sources_path.exists():
        return []
    raw = yaml.safe_load(read_project_text(sources_path)) or {}
    raw = _expand_env_vars(raw)
    sources = []
    for src_raw in raw.get("sources", []):
        tables = []
        for t_raw in src_raw.get("tables", []):
            columns = [
                SourceColumn(name=c.get("name", ""), description=c.get("description", ""))
                for c in t_raw.get("columns", [])
            ]
            tables.append(SourceTable(
                name=t_raw.get("name", ""),
                description=t_raw.get("description", ""),
                columns=columns,
                loaded_at_column=t_raw.get("loaded_at_column"),
            ))
        sources.append(SourceConfig(
            name=src_raw.get("name", ""),
            schema=src_raw.get("schema", "landing"),
            description=src_raw.get("description", ""),
            tables=tables,
            freshness_hours=float(src_raw["freshness_hours"]) if "freshness_hours" in src_raw else None,
            connection=src_raw.get("connection"),
        ))
    return sources


def _parse_packages(raw: dict[str, Any]) -> list[PackageConfig]:
    """Parse and validate the ``packages:`` block of ``project.yml``.

    Raises ValueError on a malformed entry or a duplicate name: two packages
    sharing a name would fight over the same ``havn_packages/<name>/``
    directory and the same schema prefix, and neither answer is right.
    """
    entries = raw.get("packages", []) or []
    if not isinstance(entries, list):
        raise ValueError("'packages' must be a list of {name, git, rev} entries")
    packages: list[PackageConfig] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"'packages' entry must be a mapping, got {entry!r}")
        pkg = PackageConfig(**entry)
        if pkg.name in seen:
            raise ValueError(f"Duplicate package name '{pkg.name}' in packages:")
        seen.add(pkg.name)
        packages.append(pkg)
    return packages


def _parse_exposures(project_dir: Path) -> list[ExposureConfig]:
    """Parse exposures.yml if it exists."""
    exposures_path = project_dir / "exposures.yml"
    if not exposures_path.exists():
        return []
    raw = yaml.safe_load(read_project_text(exposures_path)) or {}
    raw = _expand_env_vars(raw)
    exposures = []
    for exp_raw in raw.get("exposures", []):
        exposures.append(ExposureConfig(
            name=exp_raw.get("name", ""),
            description=exp_raw.get("description", ""),
            owner=exp_raw.get("owner", ""),
            # Lowercase, like model names, so `gold.Orders` names gold.orders.
            depends_on=[str(d).strip().lower() for d in exp_raw.get("depends_on", []) or []],
            type=exp_raw.get("type", ""),
            url=exp_raw.get("url", ""),
        ))
    return exposures


class UnknownEnvironmentError(ValueError):
    """An environment was requested (``--env`` or ``.havn-env``) that
    project.yml does not define."""


def resolve_active_environment(
    project_dir: Path,
    environments: dict[str, Any],
    env: str | None = None,
    strict_env_file: bool = False,
) -> tuple[str | None, str]:
    """Which environment is active, and why.

    Returns ``(name, source)`` where source is ``"--env"``, ``".havn-env"``,
    ``"default"`` (``dev`` exists and nothing else was asked for) or
    ``"none"`` (no environment applies: the top-level database is used).
    ``havn env show`` reports this, so it must stay the one resolution path.

    An explicitly requested name that is not defined raises
    UnknownEnvironmentError. Silently falling back would point a command at
    a different warehouse than the one asked for (``--env prdo`` building
    into dev). With no environments defined at all, ``--env`` stays a no-op.

    An unknown name in ``.havn-env`` raises only with ``strict_env_file``
    (the CLI, where the user can fix it on the spot). Long-running callers
    (``havn serve``, the scheduler, MCP) log a warning and fall back to the
    default resolution instead: raising there turned a stale file into a 500
    on every request, including the one that switches environment.
    """
    if not environments:
        return None, "none"
    known = ", ".join(sorted(environments))
    if env is not None:
        if env not in environments:
            raise UnknownEnvironmentError(
                f"Unknown environment '{env}'. Defined environments: {known}"
            )
        return env, "--env"
    havn_env_path = project_dir / ".havn-env"
    if havn_env_path.exists():
        file_env = read_project_text(havn_env_path).strip()
        if file_env:
            if file_env in environments:
                return file_env, ".havn-env"
            message = (
                f"Unknown environment '{file_env}' in .havn-env. "
                f"Defined environments: {known}. "
                "Run `havn env use <name>` or `havn env reset`."
            )
            if strict_env_file:
                raise UnknownEnvironmentError(message)
            logging.getLogger("havn.config").warning("%s Using the default environment.", message)
    if "dev" in environments:
        return "dev", "default"
    return None, "none"


def _parse_branches(raw: dict[str, Any], environments: dict[str, EnvironmentConfig]) -> BranchesConfig:
    """Parse and validate ``branches:``. Mistakes fail the load, like ``defer:``."""
    block = raw.get("branches")
    if block is None or block is False:
        return BranchesConfig()
    if block is True:
        return BranchesConfig(enabled=True)
    if not isinstance(block, dict):
        raise ValueError("'branches' must be a mapping, e.g. branches: {enabled: true, base: prod}")
    main = block.get("main") or []
    if isinstance(main, str):
        main = [main]
    if not isinstance(main, list):
        raise ValueError("branches.main must be a branch name or a list of them")
    cfg = BranchesConfig(
        enabled=bool(block.get("enabled", False)),
        base=str(block["base"]) if block.get("base") else None,
        main=[str(m) for m in main],
        path=str(block.get("path") or DEFAULT_BRANCH_PATH),
    )
    if "{branch}" not in cfg.path:
        raise ValueError(
            f"branches.path must contain '{{branch}}' so every branch gets its own file "
            f"(got '{cfg.path}')"
        )
    if cfg.base and cfg.base not in environments:
        known = ", ".join(sorted(environments))
        raise ValueError(
            f"branches.base: unknown environment '{cfg.base}'."
            + (f" Defined environments: {known}" if known else " No environments are defined; "
               "leave base out to use the top-level database.")
        )
    return cfg


def _readable(load: Callable[..., ProjectConfig]) -> Callable[..., ProjectConfig]:
    """Every value project.yml can hold wrongly is told as a ProjectConfigError."""

    @functools.wraps(load)
    def told(*args: Any, **kwargs: Any) -> ProjectConfig:
        try:
            return load(*args, **kwargs)
        except (ProjectConfigError, UnknownEnvironmentError):
            raise
        except ValidationError as e:
            raise ProjectConfigError(f"project.yml: {_wrong_values(e)}") from e
        except (ValueError, TypeError) as e:
            raise ProjectConfigError(f"project.yml: {e}") from e

    return told


def check_project_text(project_dir: Path, text: str) -> None:
    """ProjectConfigError when a project.yml with this content could not be read."""
    import tempfile

    from havn.engine.secrets import load_env

    load_env(project_dir)
    with tempfile.TemporaryDirectory(prefix="havn-config-") as at:
        (Path(at) / "project.yml").write_text(text, encoding="utf-8")
        load_project(Path(at), use_branches=False)


@_readable
def load_project(
    project_dir: Path | None = None,
    env: str | None = None,
    strict_env_file: bool = False,
    *,
    branch: str | None = None,
    branch_base: str | None = None,
    use_branches: bool = True,
    git_head: Any = None,
) -> ProjectConfig:
    """Load project.yml from the given directory (or cwd).

    Args:
        project_dir: Path to the project directory.
        env: Environment name to activate (e.g. "dev", "prod").
             If environments are defined and env is None, defaults to "dev".
        branch: Use this git branch's warehouse whatever is checked out
            (``havn branch ... --name``; CI on a detached checkout).
        branch_base: A warehouse file to use as the branch's base instead of
            the configured one (``--base``: a CI artifact, a backup).
        use_branches: False never resolves to a branch warehouse
            (``havn deploy``: branch warehouses are never deploy targets).
        git_head: A :class:`havn.engine.branches.GitHead` to resolve against
            instead of reading ``.git/HEAD``. ``havn serve`` pins the head it
            has switched to, so a checkout mid-request cannot move the
            warehouse under a running build.
    """
    from havn.engine.secrets import load_env

    project_dir = Path(project_dir) if project_dir else Path.cwd()
    config_path = project_dir / "project.yml"

    # Load .env secrets into environment before expanding vars
    load_env(project_dir)

    if not config_path.exists():
        return ProjectConfig(project_dir=project_dir)

    raw = _expand_env_vars(read_raw_project(config_path))

    # Database
    db_raw = _mapping(raw.get("database"), "database")
    database = _parse_database(db_raw)

    # Connections (make a deep copy of each dict to avoid mutating raw)
    connections = {}
    for name, conn_raw in _mapping(raw.get("connections"), "connections").items():
        conn_raw_copy = dict(_mapping(conn_raw, f"connections.{name}"))
        conn_type = conn_raw_copy.pop("type", "")
        connections[name] = ConnectionConfig(type=conn_type, params=conn_raw_copy)

    # Streams
    streams = {}
    for name, stream_raw in _mapping(raw.get("streams"), "streams").items():
        stream_raw = _mapping(stream_raw, f"streams.{name}")
        streams[name] = StreamConfig(
            description=stream_raw.get("description", ""),
            steps=_parse_stream_steps(stream_raw.get("steps", [])),
            schedule=stream_raw.get("schedule"),
            retries=int(stream_raw.get("retries", 0)),
            retry_delay=int(stream_raw.get("retry_delay", 5)),
            webhook_url=stream_raw.get("webhook_url"),
            overlap=stream_raw.get("overlap"),
            catchup=stream_raw.get("catchup"),
            timezone=stream_raw.get("timezone"),
            unit_tests=stream_raw.get("unit_tests"),
        )

    # Lint
    lint_raw = _mapping(raw.get("lint"), "lint")
    lint = LintConfig(
        dialect=lint_raw.get("dialect", "duckdb"),
        rules=lint_raw.get("rules", []),
    )

    # Rewind
    rewind_raw = _mapping(raw.get("rewind"), "rewind")
    rewind = RewindConfig(
        enabled=rewind_raw.get("enabled", True),
        retention=str(rewind_raw.get("retention", "7d")),
        max_storage=float(rewind_raw["max_storage"]) if "max_storage" in rewind_raw else None,
        dedup=rewind_raw.get("dedup", True),
        exclude=rewind_raw.get("exclude", []),
    )

    # Sentinel
    sentinel_raw = _mapping(raw.get("sentinel"), "sentinel")
    sentinel = SentinelConfig(
        enabled=sentinel_raw.get("enabled", True),
        on_change=sentinel_raw.get("on_change", "pause"),
        track_ordering=sentinel_raw.get("track_ordering", False),
        rename_inference=sentinel_raw.get("rename_inference", True),
        auto_fix=sentinel_raw.get("auto_fix", False),
        select_star_warning=sentinel_raw.get("select_star_warning", True),
    )

    # Policies (deny-list etc.)
    policies_raw = _mapping(raw.get("policies") or None, "policies")
    deny_rules = []
    for rule_raw in policies_raw.get("deny", []) or []:
        if not isinstance(rule_raw, dict):
            # Kept without schemas, so that `havn validate` says it does nothing.
            rule_raw = {"column": rule_raw}
        schemas = rule_raw.get("forbid_in_schemas") or []
        deny_rules.append(DenyRule(
            column=str(rule_raw.get("column") or ""),
            forbid_in_schemas=[str(s) for s in (schemas if isinstance(schemas, list) else [schemas])],
            reason=str(rule_raw.get("reason") or ""),
        ))
    policies = PoliciesConfig(deny=deny_rules)

    # Snapshot meta columns
    snapshots_raw = _mapping(raw.get("snapshots") or None, "snapshots")
    snapshots = SnapshotsConfig(
        meta_columns={
            str(k): str(v)
            for k, v in (snapshots_raw.get("meta_columns", {}) or {}).items()
        },
        valid_to_current=(
            str(snapshots_raw["valid_to_current"])
            if snapshots_raw.get("valid_to_current") is not None
            else None
        ),
    )

    # Quality (anomaly detection)
    quality_raw = _mapping(raw.get("quality"), "quality")
    anomaly_raw = _mapping(quality_raw.get("anomaly_detection"), "quality.anomaly_detection")
    quality = QualityConfig(
        anomaly_detection=AnomalyDetectionConfig(
            enabled=anomaly_raw.get("enabled", True),
            lookback=int(anomaly_raw.get("lookback", 30)),
            threshold=float(anomaly_raw.get("threshold", 2.0)),
            notify=anomaly_raw.get("notify", []),
        ),
        unit_tests_before_build=quality_raw.get("unit_tests_before_build", True),
    )

    # Alerts
    alerts_raw = _mapping(raw.get("alerts"), "alerts")
    alerts = AlertsConfig(
        slack_webhook_url=alerts_raw.get("slack_webhook_url"),
        webhook_url=alerts_raw.get("webhook_url"),
        channels=alerts_raw.get("channels", []),
        on_success=alerts_raw.get("on_success", True),
        on_failure=alerts_raw.get("on_failure", True),
        on_assertion_failure=alerts_raw.get("on_assertion_failure", True),
        on_stale=alerts_raw.get("on_stale", True),
        freshness_hours=float(alerts_raw.get("freshness_hours", 24.0)),
        **_parse_waking(alerts_raw),
    )

    # Environments. A bare `dev:` (or `environments:` with nothing under it)
    # parses as None; both mean "no overrides", not a crash.
    environments: dict[str, EnvironmentConfig] = {}
    for env_name, env_raw in _mapping(raw.get("environments") or None, "environments").items():
        env_raw = _mapping(env_raw or None, f"environments.{env_name}")
        environments[str(env_name)] = EnvironmentConfig(
            database=env_raw.get("database") or {},
            connections=env_raw.get("connections") or {},
            defer=env_raw.get("defer"),
        )

    # A defer target must name another environment. Both mistakes are caught
    # here rather than at transform time: an unknown name would otherwise
    # surface as a missing-file ATTACH error, and an environment deferring to
    # itself would attach its own warehouse a second time and fail on DuckDB's
    # unique-file-handle rule. Every environment is checked, not only the
    # active one, so a typo in a colleague's environment is reported on the
    # next config load rather than on their next run.
    for env_name, env_cfg in environments.items():
        target = env_cfg.defer
        if target is None:
            continue
        if target == env_name:
            raise ProjectConfigError(
                f"environments.{env_name}.defer points at itself; "
                "defer must name a different environment"
            )
        if target not in environments:
            known = ", ".join(sorted(n for n in environments if n != env_name))
            raise ProjectConfigError(
                f"environments.{env_name}.defer: unknown environment "
                f"'{target}'." + (f" Defined environments: {known}" if known else "")
            )

    branches = _parse_branches(raw, environments)

    # Apply environment overrides
    active_env, env_source = resolve_active_environment(
        project_dir, environments, env, strict_env_file=strict_env_file
    )

    # A branch warehouse replaces the environment resolution when one applies
    # (see engine/branches.py for the order). The branch file takes the
    # top-level database settings with its own path; the base is reached
    # through defer, never opened for writing.
    from havn.engine.branches import resolve_branch

    branch_state = resolve_branch(
        project_dir,
        branches,
        environments=environments,
        db_raw=db_raw,
        backend=database.backend,
        env_source=env_source,
        active_env=active_env,
        forced_branch=branch,
        base_override=branch_base,
        use_branches=use_branches,
        git_head=git_head,
    )
    if branch_state.active:
        database = _parse_database({**db_raw, "path": branch_state.path})
        active_env = None
    elif active_env and active_env in environments:
        env_cfg = environments[active_env]
        if env_cfg.database:
            database = _parse_database({**db_raw, **env_cfg.database})
        for conn_name, conn_overrides in env_cfg.connections.items():
            if conn_name in connections:
                connections[conn_name].params.update(conn_overrides)
            else:
                # Copy before splitting off "type": conn_overrides is the dict
                # stored on EnvironmentConfig (and referenced from the raw
                # YAML), so popping in place would corrupt the config object.
                params = dict(conn_overrides) if isinstance(conn_overrides, dict) else {}
                conn_type = params.pop("type", "")
                connections[conn_name] = ConnectionConfig(type=conn_type, params=params)

    # Sources, exposures and packages
    sources = _parse_sources(project_dir)
    exposures = _parse_exposures(project_dir)
    packages = _parse_packages(raw)

    config = ProjectConfig(
        # A project may be called 2026, which YAML reads as a number.
        name=_text(raw.get("name"), project_dir.name),
        description=_text(raw.get("description"), ""),
        sample=bool(raw.get("sample", False)),
        currency=_currency(raw.get("currency")),
        database=database,
        connections=connections,
        streams=streams,
        scheduler=_parse_scheduler(raw.get("scheduler")),
        server=_parse_server(raw.get("server")),
        backup=_parse_section(BackupConfig, raw.get("backup"), "backup"),
        lint=lint,
        alerts=alerts,
        quality=quality,
        rewind=rewind,
        sentinel=sentinel,
        policies=policies,
        validation=ValidationConfig(schema_drift=str(_mapping(raw.get("validation") or None, "validation").get("schema_drift", "off") or "off")),
        sharing=_parse_section(SharingConfig, raw.get("sharing"), "sharing"),
        reports=_parse_section(ReportsConfig, raw.get("reports"), "reports"),
        governance=_parse_governance(raw.get("governance")),
        streaming=_parse_section(StreamingConfig, raw.get("streaming"), "streaming"),
        snapshots=snapshots,
        environments=environments,
        active_environment=active_env if active_env and active_env in environments else None,
        branches=branches,
        branch=branch_state,
        sources=sources,
        exposures=exposures,
        packages=packages,
        performance=PerformanceConfig(**_mapping(raw.get("performance") or None, "performance")),
        telemetry=TelemetryConfig(**_mapping(raw.get("telemetry") or None, "telemetry")),
        live=raw.get("live") if isinstance(raw.get("live"), dict) else {},
        project_dir=project_dir,
    )
    config._raw = raw
    config.alerts.smtp = config.reports.smtp
    return config


# --- Scaffold templates (re-exported from havn.templates for backward compat) ---

from havn.templates import (  # noqa: E402, F401
    CLAUDE_MD_TEMPLATE,
    COPILOT_INSTRUCTIONS_TEMPLATE,
    CURSORRULES_TEMPLATE,
    PROJECT_YML_TEMPLATE,
    SAMPLE_BRONZE_SQL,
    SAMPLE_CONTRACTS_YML,
    SAMPLE_EXPLORE_NOTEBOOK,
    SAMPLE_EXPORT_SCRIPT,
    SAMPLE_GOLD_REGIONS_SQL,
    SAMPLE_GOLD_SUMMARY_SQL,
    SAMPLE_GOLD_TOP_SQL,
    SAMPLE_INGEST_NOTEBOOK,
    SAMPLE_SEED_CSV,
    SAMPLE_SILVER_DAILY_SQL,
    SAMPLE_SILVER_EVENTS_SQL,
    SAMPLE_UNIT_TEST_YML,
)
