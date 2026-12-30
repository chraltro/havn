"""Deploy a commit to an environment, and roll it back if any model fails.

A deploy builds the code at a git ref (usually the base branch after a merge)
against one environment's warehouse:

1. Check the ref out into a throwaway worktree, so the code that runs is the
   commit being deployed, not whatever the working tree has checked out.
2. Plan: ``state:modified+`` against the target warehouse, i.e. every model
   whose SQL or upstream differs from what that warehouse last built, plus
   everything downstream of those.
3. Snapshot exactly those models: table data (Parquet, via ``create_version``),
   view definitions, which objects did not exist yet, and their
   ``_havn.model_state`` / ``_havn.model_columns`` rows.
4. Build them with the ref's code and macros.
5. If any planned model did not build (an error, a failed error-level check,
   a blocked upstream, a stale source), put every planned model back as it
   was. Build state is restored too, so the next deploy plans the same
   models again instead of believing they shipped.

Records go to ``_havn.deploys`` in the warehouse the server runs against, so
the history is readable whichever environment was deployed to.
"""

from __future__ import annotations

import datetime
import json
import logging
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import duckdb

from havn.engine import run_origin
from havn.engine.parquet_copy import select_copy
from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.deploy")

DEPLOY_ROOT = (".havn", "deploy")
# Statuses run_transform reports for a model that is in place afterwards.
_OK_STATUSES = {"built", "skipped", "inlined"}

# Per-model bookkeeping a rollback must put back along with the tables.
# batch_state matters most: a failed deploy that processed new microbatch
# windows leaves them marked done, so after the tables are restored the next
# run would resume after windows whose rows were rolled away -- silent data
# loss until someone forces a backfill. model_blocked likewise: a deploy that
# cleared a block and then rolled back must not leave the rejected data
# looking accepted.
_ROLLBACK_META_TABLES = ("model_state", "model_columns", "batch_state", "model_blocked")


_deploy_lock = threading.Lock()


class DeployError(RuntimeError):
    pass


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


def ensure_deploys_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Kept for compatibility; the table is defined in :mod:`havn.engine.migrations`."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def mark_interrupted_deploys(conn: duckdb.DuckDBPyConnection) -> int:
    """Close out deploys a previous server process left "running".

    A deploy runs on a daemon thread of the server, so a restart or crash
    kills it mid-way and nothing updates its record: the page would show
    "Deploying..." forever. Only one server holds a warehouse at a time, so
    at startup nothing can really still be running. Returns how many.

    The target is not rolled back here. Deploy targets are usually
    production, and a server restart quietly rewriting production is worse
    than leaving it visibly flagged; the run may also have stopped while it
    was still taking the snapshot. When the snapshot was taken, the record
    keeps it and ``restore_interrupted_deploy`` puts the target back on
    request (Home lists it under "Needs attention").
    """
    try:
        rows = conn.execute("SELECT id, detail FROM _havn.deploys WHERE status = 'running'").fetchall()
    except duckdb.CatalogException:
        return 0  # no deploy has ever run here
    for deploy_id, detail in rows:
        restorable = bool(_detail(detail).get("rollback"))
        message = (
            "Interrupted: the server stopped before this deploy finished, so the target may be "
            "partly deployed. "
            + ("Restore it to how it was before this deploy, or deploy again."
               if restorable else "Deploy again to bring it to a known state.")
        )
        # Same timestamp format as every other record (_now(): ISO 8601 UTC).
        conn.execute(
            "UPDATE _havn.deploys SET status = 'error', error = ?, finished_at = ? WHERE id = ?",
            [message, _now(), deploy_id],
        )
    return len(rows)


def _detail(raw: Any) -> dict:
    if isinstance(raw, str):
        try:
            return json.loads(raw) or {}
        except ValueError:
            return {}
    return raw or {}


_RECORD_KEYS = ("models", "results", "failed", "version_id", "restored")


def _save(conn: duckdb.DuckDBPyConnection, rec: dict) -> None:
    """Insert or update in one statement, so a reader polling the record while
    a deploy runs never catches it missing (a delete-then-insert would)."""
    ensure_deploys_table(conn)
    detail = {k: rec.get(k) for k in _RECORD_KEYS}
    if rec.get("rollback"):
        # What a restore needs while the deploy is in flight; dropped once it
        # finishes (see run_deploy), so it only outlives an interrupted run.
        detail["rollback"] = rec["rollback"]
    values = [
        rec["env"], rec["ref"], rec.get("commit"), rec.get("pr_id"),
        rec.get("deployed_by"), rec["status"], rec["started_at"], rec.get("finished_at"),
        rec.get("duration_ms"), json.dumps(detail, default=str), rec.get("error"),
    ]
    exists = conn.execute("SELECT 1 FROM _havn.deploys WHERE id = ?", [rec["id"]]).fetchone()
    if exists:
        conn.execute(
            "UPDATE _havn.deploys SET env = ?, ref = ?, commit_sha = ?, pr_id = ?, deployed_by = ?, "
            "status = ?, started_at = ?, finished_at = ?, duration_ms = ?, detail = ?, error = ? "
            "WHERE id = ?",
            [*values, rec["id"]],
        )
    else:
        conn.execute("INSERT INTO _havn.deploys VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [rec["id"], *values])


def list_deploys(
    conn: duckdb.DuckDBPyConnection, *, limit: int = 20, pr_id: str | None = None,
    deploy_id: str | None = None,
) -> list[dict]:
    try:
        where, params = [], []
        if pr_id:
            where.append("pr_id = ?")
            params.append(pr_id)
        if deploy_id:
            where.append("id = ?")
            params.append(deploy_id)
        sql = (
            "SELECT id, env, ref, commit_sha, pr_id, deployed_by, status, started_at, "
            "finished_at, duration_ms, detail, error FROM _havn.deploys"
            + (f" WHERE {' AND '.join(where)}" if where else "")
            + " ORDER BY started_at DESC LIMIT ?"
        )
        rows = conn.execute(sql, [*params, limit]).fetchall()
    except duckdb.Error:
        return []  # no deploys yet (or a read-only connection before the first)
    restorable = _restorable_ids(conn)
    out = []
    for r in rows:
        detail = _detail(r[10])
        out.append({
            "id": r[0], "env": r[1], "ref": r[2], "commit": r[3], "pr_id": r[4],
            "deployed_by": r[5], "status": r[6], "started_at": r[7], "finished_at": r[8],
            "duration_ms": r[9], "error": r[11], **{k: detail.get(k) for k in _RECORD_KEYS},
            "restorable": r[0] in restorable,
        })
    return out


# A later deploy in one of these states changed (or confirmed) the target, so an
# older interrupted deploy's snapshot no longer describes "before the last change".
_SETTLED = ("success", "up_to_date", "rolled_back")


def _restorable_ids(conn: duckdb.DuckDBPyConnection) -> set[str]:
    """Interrupted deploys whose pre-deploy snapshot can still be applied.

    Only while nothing later has touched the same environment: after a
    successful redeploy (or a later deploy that got as far as its own
    snapshot), restoring the older snapshot would silently undo that work.
    """
    try:
        rows = conn.execute("SELECT id, env, status, started_at, detail FROM _havn.deploys").fetchall()
    except duckdb.Error:
        return set()
    latest_touch: dict[str, str] = {}
    candidates = []
    for deploy_id, env, status, started_at, raw in rows:
        detail = _detail(raw)
        if status in _SETTLED or detail.get("version_id") or detail.get("rollback"):
            if (started_at or "") > latest_touch.get(env, ""):
                latest_touch[env] = started_at or ""
        if status == "error" and detail.get("rollback"):
            candidates.append((deploy_id, env, started_at or ""))
    return {d for d, env, started in candidates if latest_touch.get(env, "") <= started}


# ---------------------------------------------------------------------------
# Worktree
# ---------------------------------------------------------------------------


class _Checkout:
    """The ref checked out into ``.havn/deploy/<id>``, removed on exit."""

    def __init__(self, project_dir: Path, ref: str, name: str):
        from havn.engine.git import project_prefix

        self.project_dir = project_dir
        self.ref = ref
        self.root = project_dir.joinpath(*DEPLOY_ROOT, name)
        #: The project in it, which may be a folder in its repository.
        self.path = self.root / project_prefix(project_dir)
        self.sha: str | None = None

    def __enter__(self) -> _Checkout:
        from havn.engine.git import _run_git, _validate_branch_name, is_git_repo

        if not is_git_repo(self.project_dir):
            raise DeployError("Deploying needs the project to be a git repository")
        if not _validate_branch_name(self.ref):
            raise DeployError(f"Invalid ref: {self.ref!r}")
        res = _run_git(self.project_dir, "rev-parse", "--verify", f"{self.ref}^{{commit}}")
        if res.returncode != 0:
            # A freshly initialised repository has no commits, so even the
            # default branch does not resolve yet: say what to do about it.
            head = _run_git(self.project_dir, "rev-parse", "--verify", "HEAD")
            if head.returncode != 0:
                raise DeployError(
                    "Nothing is committed yet. Commit the project (Build → Git) "
                    "and deploy from there."
                )
            raise DeployError(f"Unknown ref {self.ref!r}: {res.stderr.strip()}")
        self.sha = res.stdout.strip()
        self.root.parent.mkdir(parents=True, exist_ok=True)
        add = _run_git(
            self.project_dir, "worktree", "add", "--detach", "--force",
            str(self.root), self.sha, timeout=60,
        )
        if add.returncode != 0:
            raise DeployError(f"git worktree add failed: {add.stderr.strip() or add.stdout.strip()}")
        if not self.path.is_dir():
            self.__exit__()
            raise DeployError(f"{self.ref!r} does not have this project's folder")
        return self

    def __exit__(self, *exc) -> None:
        from havn.engine.pr import _worktree_cleanup

        _worktree_cleanup(self.project_dir, self.root)


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def _plan(conn: duckdb.DuckDBPyConnection | None, checkout_dir: Path) -> list[str]:
    """Models at the checked-out ref that differ from the target warehouse, plus downstream.

    ``conn`` None means the target warehouse does not exist yet: everything.
    """
    from havn.engine.database import ensure_meta_table
    from havn.engine.selectors import select_models
    from havn.engine.transform.discovery import build_dag, discover_all_models

    models = discover_all_models(checkout_dir)
    ordered = [m.full_name for m in build_dag(models)]
    if conn is None:
        return ordered
    try:
        ensure_meta_table(conn)
    except duckdb.Error:
        pass  # read-only plan against a warehouse that has never been built
    # A model whose last build an error assertion rejected is not "modified",
    # but the deploy's transform will rebuild it (see _needs_build), so the
    # plan has to list it and everything below it too.
    try:
        blocked = [r[0] for r in conn.execute("SELECT model_path FROM _havn.model_blocked").fetchall()]
    except duckdb.Error:
        blocked = []
    known = set(ordered)
    selectors = ["state:modified+", *(f"{name}+" for name in blocked if name in known)]
    chosen = set(select_models(selectors, models, conn=conn, project_dir=checkout_dir).selected)
    return [name for name in ordered if name in chosen]


def plan_deploy(
    project_dir: Path, ref: str, conn: duckdb.DuckDBPyConnection | None,
) -> dict:
    """What deploying ``ref`` to the warehouse behind ``conn`` would rebuild."""
    with _Checkout(project_dir, ref, f"plan-{uuid.uuid4().hex[:8]}") as co:
        return {"ref": ref, "commit": co.sha, "models": _plan(conn, co.path)}


# ---------------------------------------------------------------------------
# Snapshot / restore
# ---------------------------------------------------------------------------


def _object_kind(conn, schema: str, name: str) -> str | None:
    row = conn.execute(
        "SELECT table_type FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = ? AND table_name = ?",
        [schema, name],
    ).fetchone()
    return row[0] if row else None


def _meta_rows(conn, table: str, names: list[str]) -> tuple[list[str], list[tuple]]:
    try:
        cur = conn.execute(f"SELECT * FROM _havn.{table} WHERE model_path IN (SELECT unnest(?))", [names])
        return [d[0] for d in cur.description], cur.fetchall()
    except duckdb.Error:
        return [], []


def _snapshot(conn, project_dir: Path, names: list[str], label: str) -> dict:
    from havn.engine.versioning import create_version, get_version

    objects: dict[str, dict] = {}
    base_tables: list[str] = []
    for full in names:
        schema, name = full.split(".", 1)
        kind = _object_kind(conn, schema, name)
        entry: dict[str, Any] = {"kind": kind}
        if kind == "VIEW":
            row = conn.execute(
                "SELECT sql FROM duckdb_views() "
                "WHERE database_name = current_database() AND schema_name = ? AND view_name = ?",
                [schema, name],
            ).fetchone()
            entry["sql"] = row[0] if row else None
        elif kind == "BASE TABLE":
            base_tables.append(full)
        objects[full] = entry

    version_id, tables_info = None, {}
    if base_tables:
        created = create_version(
            conn, project_dir, description=f"Pre-deploy snapshot: {label}",
            tables=base_tables, trigger="deploy",
        )
        version_id = created.get("version_id")
        # create_version returns table names; the per-table result (Parquet
        # path or error) is in the stored manifest.
        stored = get_version(conn, version_id) if version_id and not created.get("error") else None
        tables_info = (stored or {}).get("tables") or {}
        broken = [t for t in base_tables if not (tables_info.get(t) or {}).get("parquet_file")]
        if created.get("error") or broken:
            raise DeployError(
                "Could not snapshot " + (", ".join(broken) or "the warehouse")
                + f" before deploying ({created.get('error') or 'see the server log'}). Nothing was changed."
            )
    return {
        "objects": objects,
        "version_id": version_id,
        "parquet": {t: info.get("parquet_file") for t, info in tables_info.items()},
        **{table: _meta_rows(conn, table, names) for table in _ROLLBACK_META_TABLES},
    }


def _restore(conn, project_dir: Path, snap: dict) -> list[str]:
    # Check every snapshot file first: dropping a table and then failing to
    # read its Parquet (cleaned up by `havn version cleanup`, say) would leave
    # it gone.
    missing = [
        full for full, before in snap["objects"].items()
        if before["kind"] == "BASE TABLE"
        and not (snap["parquet"].get(full) and (project_dir / snap["parquet"][full]).exists())
    ]
    if missing:
        raise DeployError(
            "The pre-deploy snapshot is incomplete (missing files for " + ", ".join(missing)
            + "); nothing was restored. Deploy again to bring the target to a known state."
        )
    # One transaction where the connection allows it, so a failure part way
    # leaves the target as it was rather than half restored.
    try:
        conn.execute("BEGIN TRANSACTION")
        own_txn = True
    except duckdb.Error:
        own_txn = False  # already inside one
    try:
        restored = _restore_objects(conn, project_dir, snap)
        if own_txn:
            conn.execute("COMMIT")
    except Exception:
        if own_txn:
            try:
                conn.execute("ROLLBACK")
            except duckdb.Error:
                pass
        raise
    return restored


def _restore_objects(conn, project_dir: Path, snap: dict) -> list[str]:
    restored = []
    for full, before in snap["objects"].items():
        schema, name = full.split(".", 1)
        q = f"{quote_identifier(schema)}.{quote_identifier(name)}"
        now = _object_kind(conn, schema, name)
        if now == "VIEW":
            conn.execute(f"DROP VIEW IF EXISTS {q}")
        elif now is not None:
            conn.execute(f"DROP TABLE IF EXISTS {q}")
        if before["kind"] == "BASE TABLE":
            select = select_copy(conn, (project_dir / snap["parquet"][full]).resolve())
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            conn.execute(f"CREATE TABLE {q} AS {select}")
        elif before["kind"] == "VIEW" and before.get("sql"):
            conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            conn.execute(before["sql"])
        restored.append(full)

    names = list(snap["objects"])
    for table in _ROLLBACK_META_TABLES:
        cols, rows = snap.get(table) or ([], [])
        try:
            conn.execute(f"DELETE FROM _havn.{table} WHERE model_path IN (SELECT unnest(?))", [names])
        except duckdb.Error:
            continue
        if cols and rows:
            placeholders = ", ".join("?" for _ in cols)
            conn.executemany(
                f"INSERT INTO _havn.{table} ({', '.join(quote_identifier(c) for c in cols)}) VALUES ({placeholders})",
                [list(r) for r in rows],
            )
    return restored


def _rollback_payload(snap: dict, db_path: str | None = None, taken_at: str | None = None) -> dict:
    """The parts of a snapshot a later restore needs, in JSON-safe form."""
    return {
        # On the target's own clock, as run_log.started_at is stored.
        "taken_at": taken_at,
        # Which warehouse file it belongs to, so a restore never lands in a
        # different one if the environment's database.path has changed since.
        "database": str(Path(db_path).resolve()) if db_path else None,
        "objects": snap["objects"],
        "parquet": snap["parquet"],
        "meta": {
            table: [list(cols), [list(r) for r in rows]]
            for table in _ROLLBACK_META_TABLES
            for cols, rows in [snap.get(table) or ([], [])]
        },
    }


def _snap_from_payload(payload: dict) -> dict:
    meta = payload.get("meta") or {}
    return {
        "objects": payload.get("objects") or {},
        "parquet": payload.get("parquet") or {},
        **{table: tuple(meta.get(table) or ([], [])) for table in _ROLLBACK_META_TABLES},
    }


def restore_interrupted_deploy(
    record_conn: duckdb.DuckDBPyConnection,
    target_conn: duckdb.DuckDBPyConnection,
    project_dir: Path,
    deploy_id: str,
    *,
    restored_by: str | None = None,
    target_path: str | None = None,
) -> dict:
    """Put the target back as it was before an interrupted deploy; returns the record.

    Only a deploy that ``mark_interrupted_deploys`` closed out with its
    snapshot still on the record qualifies. ``record_conn`` holds the record,
    ``target_conn`` the deployed warehouse (the same connection when the
    deploy targeted the server's own warehouse).
    """
    try:
        row = record_conn.execute(
            "SELECT status, detail, error FROM _havn.deploys WHERE id = ?", [deploy_id]
        ).fetchone()
    except duckdb.CatalogException:
        row = None
    if row is None:
        raise DeployError(f"Deploy '{deploy_id}' not found")
    if not _deploy_lock.acquire(blocking=False):
        raise DeployError("Another deploy is running; try again when it has finished")
    try:
        # Decided under the lock, so a deploy finishing in between is seen.
        _status, raw_detail, error = record_conn.execute(
            "SELECT status, detail, error FROM _havn.deploys WHERE id = ?", [deploy_id]
        ).fetchone()
        payload = _detail(raw_detail).get("rollback")
        if deploy_id not in _restorable_ids(record_conn) or not payload:
            raise DeployError(
                f"Deploy '{deploy_id}' has nothing to restore"
                + (" (a later deploy to the same environment has run since)" if payload else "")
            )
        saved_db = payload.get("database")
        if saved_db and target_path and Path(saved_db) != Path(target_path).resolve():
            raise DeployError(
                f"This deploy went to {saved_db}, but the environment now points at "
                f"{Path(target_path).resolve()}; restore refused."
            )
        # The deploy records alone can't rule out a later deploy: the CLI keeps
        # its record in the target, the server in its own warehouse. Every
        # build logs to the target's run_log, though, so anything built there
        # since this snapshot (other than this deploy's own builds) means a
        # restore would undo newer work.
        if payload.get("taken_at"):
            try:
                later = target_conn.execute(
                    "SELECT target FROM _havn.run_log WHERE run_type = 'transform' "
                    "AND status <> 'skipped' AND NOT starts_with(coalesce(error, ''), 'pre-build validation') "
                    "AND started_at > CAST(? AS TIMESTAMP) "
                    "AND coalesce(pipeline_run_id, '') <> ? LIMIT 1",
                    [payload["taken_at"], deploy_id],
                ).fetchone()
            except duckdb.CatalogException:
                later = None
            if later:
                raise DeployError(
                    f"{later[0]} has been built in this environment since the interrupted deploy; "
                    "restoring would undo that. Deploy again instead."
                )
        restored = _restore(target_conn, project_dir, _snap_from_payload(payload))
        record = list_deploys(record_conn, limit=1, deploy_id=deploy_id)[0]
        record.pop("restorable", None)
        record.update(
            status="rolled_back",
            restored=restored,
            error=(error or "").rstrip()
            + f" Restored to the pre-deploy snapshot{f' by {restored_by}' if restored_by else ''}.",
        )
        _save(record_conn, record)  # no "rollback" key: the snapshot is spent
        return list_deploys(record_conn, limit=1, deploy_id=deploy_id)[0]
    finally:
        _deploy_lock.release()


# ---------------------------------------------------------------------------
# Deploy
# ---------------------------------------------------------------------------


def new_record(env: str, ref: str, *, pr_id: str | None = None, deployed_by: str | None = None) -> dict:
    return {
        "id": f"deploy-{uuid.uuid4().hex[:8]}", "env": env, "ref": ref, "commit": None,
        "pr_id": pr_id, "deployed_by": deployed_by, "status": "running", "started_at": _now(),
        "finished_at": None, "duration_ms": None, "models": None, "results": None,
        "failed": None, "version_id": None, "restored": None, "error": None,
    }


def _as_deploy(record: dict) -> run_origin.Origin:
    """What the list of runs says of a deploy: "Deploy 71159d0", and who did it."""
    now = run_origin.current()
    by = record["deployed_by"]
    if now is None:
        now = run_origin.Origin(trigger=run_origin.COMMAND_LINE) if by == "cli" else run_origin.Origin(by=by)
    commit = record["commit"][:7]
    return replace(now, name=f"Deploy {commit}", code=f"{record['ref']} at {commit}", noted=set())


def _close_quietly(conn: duckdb.DuckDBPyConnection, deploy_id: str) -> None:
    try:
        conn.close()
    except Exception as e:
        logger.warning("deploy %s: closing the target failed: %s", deploy_id, e)


def _keep_in_rewind(conn, project_dir: Path, db_path: str | None, record: dict) -> None:
    """Show a deploy to the project's own warehouse in Rewind. Rewind knows no other warehouse."""
    from havn.config import load_project
    from havn.engine.snapshots import rewind_run

    try:
        config = load_project(project_dir)
        own = config.database.backend == "duckdb" and (project_dir / config.database.path).resolve()
        if not db_path or Path(db_path).resolve() != own:
            return
        with rewind_run(project_dir, config.rewind, f"deploy:{record['ref']}") as rewind:
            rewind.results.update(record["results"])
            rewind.capture(conn, [n for n, status in record["results"].items() if status == "built"])
    except Exception as e:  # the deploy itself is done
        logger.warning("deploy %s is not in Rewind: %s", record["id"], e)


def run_deploy(
    project_dir: Path,
    record: dict,
    conn: duckdb.DuckDBPyConnection,
    *,
    record_conn: duckdb.DuckDBPyConnection | None = None,
    db_path: str | None = None,
    restore_macros_from: Path | None = None,
    close_target: bool = False,
) -> dict:
    """Deploy ``record["ref"]`` to the warehouse behind ``conn``; returns the record.

    ``record_conn`` is where the record is kept (default: ``conn``).
    ``restore_macros_from`` re-registers that directory's macros on ``conn``
    afterwards, for a long-lived connection (the server's) that must go back
    to serving the working tree's macros.
    ``close_target`` hands ownership of ``conn`` to the deploy: it is closed
    before the final status is saved. A reader polling the record can act on
    "success" straight away -- query the target, deploy again -- and on
    Windows that fails if the file is still open, so the release has to
    happen first, not after the record already says done.
    """
    from havn.engine.database import ensure_meta_table
    from havn.engine.macros import register_macros
    from havn.engine.transform import run_transform

    if close_target and (record_conn is None or record_conn is conn):
        raise ValueError("close_target needs a separate record_conn to save the result on")
    record_conn = record_conn or conn
    start = time.perf_counter()
    if not _deploy_lock.acquire(blocking=False):
        if close_target:
            _close_quietly(conn, record["id"])
        record.update(status="error", error="Another deploy is running", finished_at=_now())
        _save(record_conn, record)
        return record
    snap = None
    try:
        _save(record_conn, record)
        with _Checkout(project_dir, record["ref"], record["id"]) as co:
            record["commit"] = co.sha
            ensure_meta_table(conn)
            try:
                register_macros(conn, co.path, force_reload=True)
            except Exception as e:
                logger.warning("deploy %s: macro registration failed: %s", record["id"], e)

            planned = _plan(conn, co.path)
            record["models"] = planned
            if not planned:
                record["status"] = "up_to_date"
                return record

            label = f"{record['ref']} {co.sha[:7]} to {record['env']}"
            snap = _snapshot(conn, project_dir, planned, label)
            record["version_id"] = snap["version_id"]
            # Persist the snapshot before touching the target: if the server
            # dies mid-build, this is what lets the deploy be undone later.
            taken_at = str(conn.execute("SELECT CAST(current_timestamp AS TIMESTAMP)").fetchone()[0])
            record["rollback"] = _rollback_payload(snap, db_path, taken_at)
            _save(record_conn, record)

            with run_origin.started(_as_deploy(record)):
                results = run_transform(
                    conn, co.path / "transform", targets=planned,
                    db_path=db_path, project_dir=co.path, pipeline_run_id=record["id"],
                    assertion_alerts=False,
                ) or {}
            record["results"] = {n: results.get(n) for n in planned}
            not_built = {n: s for n, s in record["results"].items() if s not in _OK_STATUSES}
            if not not_built:
                record["status"] = "success"
                _keep_in_rewind(conn, project_dir, db_path, record)
                return record

            errors = {
                r[0]: r[1] for r in conn.execute(
                    "SELECT target, error FROM _havn.run_log "
                    "WHERE pipeline_run_id = ? AND error IS NOT NULL",
                    [record["id"]],
                ).fetchall()
            }
            record["failed"] = {
                n: {"status": s, "error": (errors.get(n) or "").splitlines()[0][:500] if errors.get(n) else None}
                for n, s in not_built.items()
            }
            record["restored"] = _restore(conn, project_dir, snap)
            record["status"] = "rolled_back"
            return record
    except Exception as e:
        logger.warning("deploy %s failed: %s", record["id"], e)
        record["error"] = str(e)
        record["status"] = "error"
        if snap is not None:
            try:
                record["restored"] = _restore(conn, project_dir, snap)
                record["status"] = "rolled_back"
            except Exception as re:
                record["error"] += f" | rollback failed: {re}"
        return record
    finally:
        if restore_macros_from is not None:
            try:
                register_macros(conn, restore_macros_from, force_reload=True)
            except Exception as e:
                logger.warning("deploy %s: restoring macros failed: %s", record["id"], e)
        if close_target:
            _close_quietly(conn, record["id"])
        if record["status"] not in ("running", "error"):
            # It finished cleanly (built, up to date, or rolled back): nothing
            # is left to undo later. "running" means it was cut short (Ctrl+C
            # in the CLI) and "error" that its own rollback failed; in both
            # the snapshot stays so the target can still be restored.
            record.pop("rollback", None)
        record["finished_at"] = _now()
        record["duration_ms"] = int((time.perf_counter() - start) * 1000)
        try:
            _save(record_conn, record)
        except Exception as e:
            logger.error("deploy %s: could not save record: %s", record["id"], e)
        _deploy_lock.release()
