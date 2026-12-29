"""Run a verification and record its outcome on the change set."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Iterable

from havn.engine.changesets.store import ChangeSet, get_change_set, set_status
from havn.engine.diff_words import say_changed

logger = logging.getLogger("havn.changesets")

_SAMPLES = ("sample_added", "sample_removed", "sample_modified", "sample_before")


def _kept_from(role: str, conn: Any, project_dir: Path | None, files: Iterable[Any]) -> Callable[[str], bool]:
    """Whether a model's rows may hold values a policy keeps from ``role``, beside those in columns with a mask of their own.

    What a changed model makes of a masked column has no lineage yet, so
    reading a table with a policy is enough.
    """
    from havn.engine.governance import viewer_policies
    from havn.engine.governance.lineage import relations_named

    vp = viewer_policies(conn, {"username": "", "role": role}, project_dir)
    governed = vp.masked | set(vp.rows) | set(vp.opaque)
    changed = "\n".join(str(f.content or "") for f in files)
    named = {tuple(n.split(".", 1)) for n in relations_named(changed, [".".join(k) for k in governed])}

    def kept(model: str) -> bool:
        key = tuple(model.lower().split(".", 1))
        behind = vp.snapshot.behind(key) - {key}
        return key in vp.rows or key in vp.opaque or bool((behind | named - {key}) & governed)

    return kept


def mask_report(report: dict, role: str, conn: Any, project_dir: Path | None = None, files: Iterable[Any] = ()) -> dict:
    """Apply masking policies to the warehouse rows a report carries.

    Data diff samples are rows of real (or scratch-built) models, so they get
    the same masking a query by ``role`` would. The rows are left out where a
    policy may apply to values in other columns.
    """
    if conn is None or not report:
        return report
    from havn.engine.masking import apply_masking

    try:
        kept = _kept_from(role, conn, project_dir, files)
    except Exception as e:
        logger.warning("Could not see which rows of a report to leave out: %s", e)

        def kept(_model: str) -> bool:
            return True

    for d in report.get("diffs", []):
        withheld = any(d.get(k) for k in _SAMPLES) and kept(str(d.get("model", "")))
        if withheld:
            d.update({k: [] for k in _SAMPLES}, samples_withheld=True)
        schema, _, table = str(d.get("model", "")).partition(".")
        for key in _SAMPLES:
            rows = d.get(key) or []
            if not rows:
                continue
            columns = list(rows[0].keys())
            values = [[r.get(c) for c in columns] for r in rows]
            try:
                masked = apply_masking(columns, values, role, conn, schema=schema, table=table)
            except Exception as e:
                logger.debug("Masking diff samples failed: %s", e)
                d[key] = []
                continue
            d[key] = [dict(zip(columns, row)) for row in masked]
    return report


def _check_masks(report: dict, role: str, conn: Any, project_dir: Path, cs: ChangeSet) -> None:
    """A change that would tell ``role`` of a masked column fails, whoever or whatever wrote it."""
    from havn.engine.changesets.store import proposed_files
    from havn.engine.governance import GovernanceError
    from havn.engine.governance.authoring import check_models

    if role == "admin" or conn is None:
        return
    # What the simple view keeps from a language model is no secret from the person.
    viewer = {"username": "", "role": role, "simple_view": True}
    try:
        check_models(conn, viewer, project_dir, {Path(project_dir) / p: text for p, text in proposed_files(cs).items()})
    except GovernanceError as e:
        report.update(ok=False, status="failed")
        report.setdefault("checks", []).append({"name": "masking", "status": "fail", "summary": str(e), "details": []})


def verify_and_store(
    project_dir: Path,
    cs_id: str,
    *,
    conn: Any,
    config: Any = None,
    timeout: float | None = None,
    role: str = "admin",
) -> ChangeSet:
    """Verify change set ``cs_id`` on ``conn`` and save the report on it.

    ``role`` is the requesting user's: data diff samples are masked for it.
    """
    from havn.engine.changesets.verify import DEFAULT_TIMEOUT, verify_change_set

    cs = set_status(project_dir, cs_id, "verifying")
    if cs.status != "verifying":
        return cs  # applied or discarded meanwhile
    try:
        report = verify_change_set(
            project_dir, cs, conn=conn, config=config,
            timeout=timeout or DEFAULT_TIMEOUT,
        )
    except Exception as e:  # never leave a change set stuck in "verifying"
        logger.exception("Verification of change set %s crashed", cs_id)
        report = {
            "ok": False,
            "status": "failed",
            "error": f"verification crashed: {e}",
            "checks": [{"name": "verify", "status": "fail", "summary": str(e), "details": []}],
        }
    _check_masks(report, role, conn, project_dir, cs)
    report = mask_report(report, role, conn, project_dir, cs.files)
    # A revision submitted while this one ran must not get this report.
    current = get_change_set(project_dir, cs_id)
    if current.revision != cs.revision:
        return current
    return set_status(project_dir, cs_id, "ready" if report.get("ok") else "failed", report)


def verify_locally(project_dir: Path, cs_id: str, *, env: str | None = None) -> ChangeSet:
    """Verify without a server: open the warehouse read-only in this process."""
    from havn.config import load_project
    from havn.engine.backends import create_backend
    from havn.engine.database import open_warehouse

    project_dir = Path(project_dir)
    config = load_project(project_dir, env=env)
    conn = None
    backend = create_backend(config.database, project_dir=project_dir)
    if backend.exists():
        try:
            conn = open_warehouse(config, project_dir, read_only=True)
        except Exception as e:
            logger.warning("Could not open the warehouse for verification: %s", e)
    try:
        return verify_and_store(project_dir, cs_id, conn=conn, config=config)
    finally:
        if conn is not None:
            conn.close()


def report_text(cs: ChangeSet) -> str:
    """A short plain-text rendering of a change set's report (CLI, MCP)."""
    lines = [f"change set {cs.id} (revision {cs.revision}): {cs.status}"]
    for f in cs.files:
        lines.append(f"  {f.action:<6} {f.path}")
    for p in cs.ignored:
        lines.append(f"  ignored {p} (outside what a change set may touch)")
    report = cs.report or {}
    for check in report.get("checks", []):
        lines.append(f"  [{check['status']:>4}] {check['name']}: {check['summary']}")
    for d in report.get("diffs", []):
        if d.get("removed_model"):
            lines.append(f"    diff {d['model']}: model removed")
        elif d.get("error"):
            lines.append(f"    diff {d['model']}: error {d['error']}")
        else:
            lines.append(
                f"    diff {d['model']}: {d['total_before']} -> {d['total_after']} rows "
                f"(+{d['added']} -{d['removed']} ~{d['modified']})"
                + (f", changed: {say_changed(d['changed_columns'])}" if d.get("changed_columns") else "")
            )
    return "\n".join(lines)
