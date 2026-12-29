"""Building a pull request's branch in a worktree, against a clone of the warehouse."""

from __future__ import annotations

import logging
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.git import (
    _run_git,
    _validate_branch_name,
    diff_files_between,
    is_git_repo,
    project_prefix,
)

from .diffing import _compute_lineage_impact, _diff_across_attached
from .lifecycle import get_pr
from .store import (
    _fetch_build_record,
    _now_iso,
    _save_build_record,
    ensure_pr_builds_table,
)

logger = logging.getLogger("havn.pr")


def mark_interrupted_builds(conn: duckdb.DuckDBPyConnection) -> int:
    """Close out PR builds a previous server process left "running".

    Builds run on a daemon thread; a restart kills them without updating the
    row, and the change's Build button then stays on "Building..." and
    disabled for good. Called at server startup. Returns how many.
    """
    try:
        n = conn.execute("SELECT COUNT(*) FROM _havn.pr_builds WHERE status = 'running'").fetchone()[0]
        if n:
            conn.execute(
                "UPDATE _havn.pr_builds SET status = 'error', "
                "error = 'Interrupted: the server stopped before this build finished', "
                "finished_at = current_timestamp WHERE status = 'running'"
            )
        return n
    except duckdb.CatalogException:
        return 0


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


# Serializes PR builds within a single process. DuckDB forbids opening the
# same file twice in one process, so every build shares the caller's main
# warehouse connection to ATTACH/DETACH the PR database. Without this lock,
# two concurrent builds would race on that single connection and could see
# each other's ``pr_db`` attachment or clone into the same worktree path.
_build_lock = threading.Lock()


def _pr_build_root(project_dir: Path) -> Path:
    return project_dir / ".havn" / "pr-build"


def _clone_warehouse_via_attach(
    source_conn: duckdb.DuckDBPyConnection,
    dest_path: Path,
) -> None:
    """Clone the source warehouse into a new DuckDB file via ATTACH.

    DuckDB forbids opening the same file through two handles in one process
    (unique-file-handle rule), so we use the caller's existing connection to
    attach the destination file in read-write mode and copy every user table
    into it. The ``_havn`` metadata schema is deliberately skipped — metadata
    tables use PRIMARY KEY constraints that ``CREATE TABLE AS SELECT`` does
    not preserve, and the PR warehouse is better served by fresh metadata
    tables created via ``ensure_meta_table`` on the next connection.

    The destination is detached after cloning so another connection can open
    the resulting file without hitting the unique-handle rule.
    """
    if dest_path.exists():
        dest_path.unlink()
    attach_path = str(dest_path).replace("'", "''")
    source_conn.execute(f"ATTACH '{attach_path}' AS pr_build (READ_WRITE)")
    try:
        source_db = source_conn.execute("SELECT current_database()").fetchone()[0]
        schemas = source_conn.execute(
            "SELECT DISTINCT schema_name FROM duckdb_tables() "
            "WHERE database_name = ? AND internal = false "
            "AND schema_name != '_havn'",
            [source_db],
        ).fetchall()
        for (schema,) in schemas:
            source_conn.execute(f'CREATE SCHEMA IF NOT EXISTS pr_build."{schema}"')

        tables = source_conn.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name = ? AND internal = false "
            "AND schema_name != '_havn'",
            [source_db],
        ).fetchall()
        for schema, name in tables:
            try:
                source_conn.execute(
                    f'CREATE TABLE pr_build."{schema}"."{name}" AS '
                    f'SELECT * FROM "{schema}"."{name}"'
                )
            except Exception as e:
                logger.debug("Skipped cloning %s.%s: %s", schema, name, e)
    finally:
        try:
            source_conn.execute("DETACH pr_build")
        except Exception:
            pass


def _checkout_commit(project_dir: Path, path: Path, commit: str) -> Path:
    """The project's folder at ``commit``, in a worktree at ``path``."""
    # Pinned to the commit, so that a branch checked out elsewhere is no conflict.
    result = _run_git(project_dir, "worktree", "add", "--detach", "--force", str(path), commit, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"git worktree add failed: {result.stderr.strip() or result.stdout.strip()}")
    checkout = path / project_prefix(project_dir)
    if not checkout.is_dir():
        raise RuntimeError(f"{commit[:7]} does not have this project's folder")
    return checkout


def _build_in(checkout: Path, warehouse: Path, dag: list, built: set[str], *, _connect, _ensure_meta_table, _run_transform) -> None:
    """Build a checkout into its copy of the warehouse, without the models in ``built`` it does not have.

    Raises:
        RuntimeError: a model did not build.
    """
    from havn.engine.deploy import _OK_STATUSES

    conn = _connect(warehouse, project_dir=checkout)
    try:
        _ensure_meta_table(conn)
        here = {m.full_name.lower() for m in dag}
        for name in sorted(built - here):
            schema, _, table = name.partition(".")
            conn.execute(f'DROP TABLE IF EXISTS "{schema}"."{table}"')
        results = _run_transform(
            conn, checkout / "transform", db_path=str(warehouse), project_dir=checkout, assertion_alerts=False,
        )
    finally:
        conn.close()
    # Anything that did not build or legitimately skip is a failed build, the
    # same rule deploy uses. Counting only error/assertion_failed let a branch
    # whose gold model a deny policy blocked (PII) -- or whose models were
    # skipped behind it -- report "every model built".
    errors = {name: status for name, status in (results or {}).items() if status not in _OK_STATUSES}
    if errors:
        raise RuntimeError("Build did not complete: " + ", ".join(f"{name} ({status})" for name, status in sorted(errors.items())))


def _built_models(conn: duckdb.DuckDBPyConnection) -> set[str]:
    """The models ``conn`` has a build of, in lower case."""
    try:
        rows = conn.execute("SELECT model_path FROM _havn.model_state WHERE materialized_as <> 'seed'").fetchall()
    except duckdb.Error:
        return set()
    return {r[0].lower() for r in rows}


def _worktree_cleanup(project_dir: Path, worktree_path: Path) -> None:
    """Best-effort cleanup of a worktree. Safe to call even if nothing exists."""
    try:
        if worktree_path.exists():
            _run_git(
                project_dir,
                "worktree",
                "remove",
                "--force",
                str(worktree_path),
                timeout=30,
            )
    except Exception as e:
        logger.debug("Worktree cleanup raised: %s", e)
    # If git still thinks the worktree exists but the path is gone, prune it
    try:
        _run_git(project_dir, "worktree", "prune", timeout=10)
    except Exception:
        pass
    # Final belt-and-braces: rm -rf the directory if git left it behind
    if worktree_path.exists():
        try:
            shutil.rmtree(worktree_path, ignore_errors=True)
        except Exception:
            pass


def build_pr(
    project_dir: Path,
    pr_id: str,
    conn: duckdb.DuckDBPyConnection,
    db_path: Path | str | None = None,
) -> dict:
    """Build a PR branch in an isolated worktree and diff against main.

    Creates ``.havn/pr-build/{pr_id}/``, clones the main warehouse into it so
    landing tables are available, runs ``havn transform`` on the PR branch's
    SQL, then ATTACHes the result and diffs every table. When the main
    warehouse holds something else than the base branch would have built, the
    base branch is built the same way and the diff is against that. The worktree is
    always removed in the ``finally`` block, even on failure or interrupt.

    Args:
        project_dir: Project root.
        pr_id: PR identifier (JSON file stem in ``.havn/prs/``).
        conn: DuckDB connection on the main warehouse. Used to write the clone
            via ATTACH and to attach the PR warehouse read-only for diffing.
        db_path: Path to the main warehouse file. If ``None``, the project
            config is loaded to resolve it (defaults to
            ``project_dir/warehouse.duckdb`` when no config is present).
    """
    from havn.engine.database import connect, ensure_meta_table
    from havn.engine.transform import run_transform
    from havn.engine.transform.discovery import build_dag, discover_models

    # Serialize builds within a single process so concurrent requests don't
    # race on the shared main-warehouse connection's ATTACH/DETACH state.
    with _build_lock:
        return _build_pr_locked(
            project_dir, pr_id, conn, db_path,
            _connect=connect,
            _ensure_meta_table=ensure_meta_table,
            _run_transform=run_transform,
            _build_dag=build_dag,
            _discover_models=discover_models,
        )


def _build_pr_locked(
    project_dir: Path,
    pr_id: str,
    conn: duckdb.DuckDBPyConnection,
    db_path: Path | str | None,
    *,
    _connect,
    _ensure_meta_table,
    _run_transform,
    _build_dag,
    _discover_models,
) -> dict:
    """Implementation of build_pr, called under ``_build_lock``."""
    if not is_git_repo(project_dir):
        raise RuntimeError("Not a git repository")

    pr = get_pr(project_dir, pr_id)
    if pr is None:
        raise ValueError(f"There is no pull request {pr_id}")
    if not _validate_branch_name(pr.head_ref):
        raise ValueError(f"Invalid head_ref: {pr.head_ref}")

    # Resolve the main warehouse path honouring project.yml's database.path.
    # Never a branch warehouse: a change is diffed against what main has.
    if db_path is None:
        try:
            from havn.config import load_project
            cfg = load_project(project_dir, use_branches=False)
            db_path = project_dir / cfg.database.path
        except Exception:
            db_path = project_dir / "warehouse.duckdb"
    main_warehouse = Path(db_path)

    ensure_pr_builds_table(conn)

    build_id = f"build-{uuid.uuid4().hex[:8]}"
    worktree_root = _pr_build_root(project_dir)
    worktree_root.mkdir(parents=True, exist_ok=True)
    worktree_path = worktree_root / pr_id
    base_path = worktree_root / f"{pr_id}.base"

    record: dict[str, Any] = {
        "id": build_id,
        "pr_id": pr_id,
        "branch_head": None,
        "status": "running",
        "started_at": _now_iso(),
        "finished_at": None,
        "duration_ms": 0,
        "data_diff": None,
        "lineage_impact": None,
        "contract_results": None,
        "error": None,
    }
    _save_build_record(conn, record)

    start = time.perf_counter()
    attached = False
    pr_branch_dag: list = []

    # The build clones from, and diffs against, the main warehouse. ``conn``
    # usually is that warehouse, but not when the server is on a branch
    # warehouse (branches.enabled): then main's file is attached read-only
    # on a connection of its own, and ``conn`` only keeps the build record.
    source = conn
    own_source: duckdb.DuckDBPyConnection | None = None

    # Defensive cleanup: remove any stale worktree from a previous interrupted
    # build, and drop any lingering pr_db attachment on the caller's connection
    # in case a prior build crashed before its finally block ran.
    _worktree_cleanup(project_dir, worktree_path)
    _worktree_cleanup(project_dir, base_path)
    try:
        conn.execute("DETACH pr_db")
    except Exception:
        pass  # not attached — fine

    try:
        head_hash_res = _run_git(project_dir, "rev-parse", pr.head_ref)
        if head_hash_res.returncode != 0:
            raise RuntimeError(
                f"Cannot resolve {pr.head_ref}: {head_hash_res.stderr.strip() or 'unknown ref'}"
            )
        branch_head = head_hash_res.stdout.strip()
        record["branch_head"] = branch_head

        checkout = _checkout_commit(project_dir, worktree_path, branch_head)

        # Clone the main warehouse into the worktree. DuckDB forbids two
        # handles to the same file within one process, so we use the caller's
        # connection to write the clone via ATTACH rather than copying bytes.
        pr_warehouse = checkout / "warehouse.duckdb"
        if main_warehouse.exists():
            from havn.engine.defer import _warehouse_key

            if _warehouse_key(conn) != str(main_warehouse.resolve()):
                own_source = duckdb.connect()
                literal = str(main_warehouse).replace("'", "''")
                own_source.execute(f"ATTACH '{literal}' AS havn_pr_main (READ_ONLY)")
                own_source.execute("USE havn_pr_main")
                source = own_source
            try:
                source.execute("CHECKPOINT")
            except Exception:
                pass
            _clone_warehouse_via_attach(source, pr_warehouse)

        # Discover the PR branch's DAG from the worktree BEFORE teardown so
        # new-on-PR models are available for the lineage impact computation.
        pr_branch_dag = _build_dag(_discover_models(checkout / "transform"))

        # Before the build, and whatever the project says about unit tests before a build: this is
        # what a reviewer is told has been checked.
        failing = failing_tests(checkout, source)
        if failing:
            raise RuntimeError("; ".join(failing))

        tools = {"_connect": _connect, "_ensure_meta_table": _ensure_meta_table, "_run_transform": _run_transform}
        built = _built_models(source)
        _build_in(checkout, pr_warehouse, pr_branch_dag, built, **tools)

        # The warehouse is what the base branch gives only when the base branch built it.
        compared = _base_side(project_dir, pr.base_ref, source, base_path, built, _build_dag, _discover_models, tools)
        base_warehouse = compared.pop("warehouse", None)
        if base_warehouse is not None:
            if own_source is not None:
                own_source.close()
            own_source = duckdb.connect()
            literal = str(base_warehouse).replace("'", "''")
            own_source.execute(f"ATTACH '{literal}' AS havn_pr_main (READ_ONLY)")
            own_source.execute("USE havn_pr_main")
            source = own_source

        # ATTACH the PR warehouse read-only and diff against main
        attach_path = str(pr_warehouse).replace("'", "''")
        source.execute(f"ATTACH '{attach_path}' AS pr_db (READ_ONLY)")
        attached = True

        # Union of main DAG + PR-branch DAG so new-on-PR models show up as
        # changed in the lineage impact result
        main_dag = compared.pop("dag", None) or _build_dag(_discover_models(project_dir / "transform"))
        dag_by_fqn = {m.full_name: m for m in main_dag}
        for m in pr_branch_dag:
            dag_by_fqn.setdefault(m.full_name, m)
        union_dag = list(dag_by_fqn.values())

        if compared["error"] is None:
            record["data_diff"] = _diff_across_attached(source, [*union_dag, *pr_branch_dag], attached_alias="pr_db", config=_settings(project_dir))

        changed_files = diff_files_between(project_dir, pr.base_ref, pr.head_ref)
        record["lineage_impact"] = _compute_lineage_impact(
            changed_files, union_dag, project_dir, extra_roots=[checkout, base_path / project_prefix(project_dir)]
        )
        record["lineage_impact"]["compared_with"] = compared
        # Semantic-layer metrics that read an affected model, on both sides.
        touched = set(record["lineage_impact"]["changed"]) | set(record["lineage_impact"]["impacted"])
        if compared["error"] is None:
            record["metric_diff"] = _metric_diff(source, checkout, "pr_db", touched)

        record["status"] = "success"
    except Exception as e:
        logger.warning("build_pr(%s) failed: %s", pr_id, e)
        record["status"] = "error"
        record["error"] = str(e)
    finally:
        if attached:
            try:
                source.execute("DETACH pr_db")
            except Exception:
                pass
        if own_source is not None:
            try:
                own_source.close()
            except Exception:
                pass
        _worktree_cleanup(project_dir, worktree_path)
        _worktree_cleanup(project_dir, base_path)

    record["duration_ms"] = int((time.perf_counter() - start) * 1000)
    record["finished_at"] = _now_iso()
    _save_build_record(conn, record)
    return record


def _settings(project_dir: Path) -> Any:
    """project.yml, which may name the keys of models, or None when it cannot be read."""
    from havn.config import load_project

    try:
        return load_project(project_dir, use_branches=False)
    except Exception:
        return None


def _base_side(project_dir: Path, base_ref: str, source: duckdb.DuckDBPyConnection, path: Path, built: set[str],
               _build_dag, _discover_models, tools: dict) -> dict:
    """What the change is compared with: ``{ref, commit, rebuilt, unlike, error}``.

    When ``source`` was built from other code than ``base_ref`` has, as it is
    after a branch has built into the same warehouse, ``base_ref`` is built in
    a worktree at ``path``: then ``warehouse`` and ``dag`` are there too.
    """
    from havn.engine.branches.origin import built_unlike, commit_of

    out: dict[str, Any] = {"ref": base_ref, "commit": commit_of(project_dir, base_ref), "rebuilt": False, "unlike": [], "error": None}
    try:
        try:
            unlike = built_unlike(source, project_dir, base_ref)
        except duckdb.Error:
            unlike = {"changed": [], "extra": [], "missing": ["?"]}
        out["unlike"] = sorted(unlike["changed"] + unlike["extra"])
        if not any(unlike.values()):
            return out
        checkout = _checkout_commit(project_dir, path, out["commit"])
        warehouse = checkout / "warehouse.duckdb"
        _clone_warehouse_via_attach(source, warehouse)
        dag = _build_dag(_discover_models(checkout / "transform"))
        _build_in(checkout, warehouse, dag, built, **tools)
        return {**out, "rebuilt": True, "warehouse": warehouse, "dag": dag}
    except Exception as e:
        logger.warning("%s could not be built to compare with: %s", base_ref, e)
        return {**out, "error": str(e)}


def failing_tests(checkout: Path, conn: duckdb.DuckDBPyConnection | None) -> list[str]:
    """What the unit tests of a checkout say against it, one sentence for each failing test or unreadable file."""
    from havn.engine.unit_tests import catalog_from_connection, run_unit_tests

    outcome = run_unit_tests(checkout, catalog=catalog_from_connection(conn) if conn is not None else None)
    return [f"Unit test '{r.name}' of {r.model} failed: {r.message}" for r in outcome.results if r.status != "pass"] + [
        f"Unit test file cannot be read: tests/unit/{e}" for e in outcome.load_errors]


def _number(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


METRIC_SERIES_BUCKETS = 12


def _metric_diff(
    conn: duckdb.DuckDBPyConnection,
    branch_root: Path,
    attached_alias: str,
    models: set[str],
) -> list[dict]:
    """Each metric over an affected model, on the base warehouse and the PR's.

    Metric definitions come from the PR branch (``branch_root/metrics``), and
    the same definition is compiled against both sides: as written for the
    base warehouse, and with its model qualified by ``attached_alias`` for the
    PR build. Returns ``[{metric, model, description, base, pr, delta,
    delta_pct, series, error}]``; ``series`` is the last 12 months of both
    sides when the metric has a time dimension.
    """
    from dataclasses import replace

    from havn.engine.semantic import compile_metric, load_metrics

    try:
        metrics, _errors = load_metrics(branch_root)
    except Exception as e:
        logger.debug("metric diff skipped: %s", e)
        return []

    def run(sql: str) -> list[tuple]:
        return conn.execute(sql).fetchall()

    out: list[dict] = []
    for metric in sorted(metrics.values(), key=lambda m: m.name):
        if metric.model not in models:
            continue
        pr_metric = replace(metric, model=f"{attached_alias}.{metric.model}")
        entry: dict[str, Any] = {
            "metric": metric.name,
            "model": metric.model,
            "description": metric.description,
            "base": None,
            "pr": None,
            "delta": None,
            "delta_pct": None,
            "series": None,
            "error": None,
        }
        errors = []
        try:
            entry["base"] = _number(run(compile_metric(metric))[0][0])
        except Exception as e:
            # A model new in this PR has no base table: not an error worth showing.
            errors.append(f"base: {e}")
        try:
            entry["pr"] = _number(run(compile_metric(pr_metric))[0][0])
        except Exception as e:
            errors.append(f"branch: {e}")
            entry["error"] = str(e)
        if entry["base"] is not None and entry["pr"] is not None:
            entry["delta"] = entry["pr"] - entry["base"]
            if entry["base"] != 0:
                entry["delta_pct"] = round(entry["delta"] / abs(entry["base"]) * 100, 2)
        if metric.time_dimension:
            try:
                base_rows = {} if entry["base"] is None else {
                    str(r[0]): _number(r[1]) for r in run(compile_metric(metric, grain="month"))
                }
                pr_rows = {str(r[0]): _number(r[1]) for r in run(compile_metric(pr_metric, grain="month"))}
                buckets = sorted(set(base_rows) | set(pr_rows))[-METRIC_SERIES_BUCKETS:]
                entry["series"] = [
                    {"bucket": b, "base": base_rows.get(b), "pr": pr_rows.get(b)} for b in buckets
                ]
            except Exception as e:
                logger.debug("metric series for %s skipped: %s", metric.name, e)
        if errors:
            logger.debug("metric diff %s: %s", metric.name, "; ".join(errors))
        out.append(entry)
    return out


def get_latest_build(conn: duckdb.DuckDBPyConnection, pr_id: str) -> dict | None:
    return _fetch_build_record(conn, pr_id)
