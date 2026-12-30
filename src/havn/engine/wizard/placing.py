"""Loading a source beside the warehouse, trying the answers on it, and putting it in place.

A source is loaded into a database file of the session's own. The warehouse,
the project's files and the stored login are touched only by :func:`place`,
once everything has loaded and, where answers are at stake, somebody has said
yes to what happens to them. A load that fails has then changed nothing, and
:func:`undo` takes back a placing that stopped halfway, also after a restart.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from havn.engine.wizard import sessions
from havn.engine.wizard.flows import Ctx, WizardProblem

logger = logging.getLogger("havn.wizard")

STAGED_DIR = ".havn/wizard/staged"
#: Checks that say an answer has no number, and not only that one of its controls disagrees.
NO_NUMBER = ("answer_runs", "empty_part")


class LoadFailed(Exception):
    """The source could not be loaded. The message is what its script failed with, without secrets."""


@dataclass
class Change:
    """What putting a source in place does to the project."""

    connection: str
    #: Landing tables that come from the staged file.
    tables: list[str]
    #: Bronze files to write, or with None to delete.
    files: dict[str, str | None] = field(default_factory=dict)
    #: Landing tables the source had, or another one that goes, and that are not loaded any more.
    gone: list[str] = field(default_factory=list)
    #: The tables hold somebody else's figures from now on, so nothing built on the old ones may stay.
    other_books: bool = False
    #: Connections that go: the one this takes over from, and the samples beside it.
    replaces: list[str] = field(default_factory=list)


def folder(project_dir: Path, session_id: str) -> Path:
    if not sessions.valid_id(session_id):
        raise sessions.SessionNotFound(session_id)
    return Path(project_dir) / STAGED_DIR / session_id


def _script(project_dir: Path, session_id: str) -> Path:
    # Straight under .havn: a generated script finds the project's files from the folder above its own.
    return Path(project_dir) / ".havn" / f"staged_{session_id}.py"


def sweep(project_dir: Path) -> None:
    """Delete what sessions that are over have left behind."""
    root = Path(project_dir) / STAGED_DIR
    for path in root.iterdir() if root.is_dir() else []:
        if not path.is_dir() or not sessions.valid_id(path.name):
            continue
        try:
            if not sessions.load(project_dir, path.name).finished:
                continue
        except sessions.SessionNotFound:
            pass
        if not (path / "undo.json").exists():
            drop(project_dir, path.name)


def drop(project_dir: Path, session_id: str) -> None:
    shutil.rmtree(folder(project_dir, session_id), ignore_errors=True)
    _script(project_dir, session_id).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def stage(ctx: Ctx, connector, config: dict, tables: list[str]) -> list[dict]:
    """Load ``tables`` into the session's own file. Returns ``{"schema", "name", "row_count"}`` for each that came.

    ``config`` names its secrets as ``${KEY}``, as the script a schedule runs does.
    """
    from havn.engine.connector import names_here
    from havn.engine.database import connect
    from havn.engine.runner import run_script
    from havn.engine.secrets import mask_output
    from havn.engine.wizard import warehouse

    project_dir, sid = ctx.rt.project_dir, ctx.session.id
    sweep(project_dir)
    drop(project_dir, sid)
    sessions.private_dir(folder(project_dir, sid))
    script = _script(project_dir, sid)
    names = ctx.data["sources"] = names_here(connector, tables)
    script.write_text(connector.generate_script(config, list(names.values()), "landing"), encoding="utf-8")
    conn = connect(folder(project_dir, sid) / "data.duckdb")
    keep = False
    try:
        # It has no policies and nothing of anybody's in it, so there is nobody to run it as.
        result = run_script(conn, script, "ingest", use_circuit_breaker=False)
        keep = bool(result.get("orphaned"))
        if result.get("status") != "success":
            raise LoadFailed(mask_output(str(result.get("error") or ""), project_dir))
        there = {t.lower(): t for t in warehouse.tables_in(conn, "landing")}
        told = re.findall(r"^Not loaded: (\w+)\.", str(result.get("log_output") or ""), re.M)
        ctx.data["refused"] = [n for n in names if n in told]
        return [{"schema": "landing", "name": there[n], "row_count": warehouse.row_count(conn, "landing", there[n])}
                for n in names if n in there]
    finally:
        script.unlink(missing_ok=True)
        if not keep:
            conn.close()


# ---------------------------------------------------------------------------
# What reads it
# ---------------------------------------------------------------------------


def _models(project_dir: Path, config) -> dict[str, Any]:
    from havn.engine.transform.discovery import discover_all_models

    return {m.full_name.lower(): m for m in discover_all_models(project_dir, config)}


def _start(change: Change) -> set[str]:
    return {f"landing.{t.lower()}" for t in [*change.tables, *change.gone]}


def behind(ctx: Ctx, change: Change) -> tuple[set[str], list[dict]]:
    """The models built on what changes, and the answers that read them."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.disconnect import _behind

    models = _models(ctx.rt.project_dir, ctx.rt.config())
    of_files = {n for n, m in models.items() if _rel(ctx.rt.project_dir, m) in change.files}
    found = _behind({n: {d.lower() for d in m.depends_on} for n, m in models.items()}, _start(change) | of_files)
    reads = [a for a in answers.list_answers(ctx.rt.project_dir) if answers.relations_behind(a) & found]
    return found & set(models), reads


def _rel(project_dir: Path, model) -> str:
    try:
        return Path(model.path).resolve().relative_to(Path(project_dir).resolve()).as_posix()
    except ValueError:
        return ""


def try_answers(ctx: Ctx, change: Change) -> dict:
    """Build everything on the staged data in a file of its own, and check each answer on it.

    ``{"kept", "doubt", "gone"}`` are answers as ``{"slug", "title"}``: with a
    number, with a number one of its controls disagrees with, and without one.
    ``failed`` are the models that cannot be built, ``left`` those of them an engineer made.
    """
    from havn.engine.changesets.overlay import overlay_project
    from havn.engine.database import connect
    from havn.engine.semantic import load_metrics
    from havn.engine.transform import run_transform
    from havn.engine.wizard import answers, parts, warehouse
    from havn.engine.wizard.disconnect import _behind
    from havn.engine.wizard.reconcile import failures, reconcile

    rt = ctx.rt
    built, reads = behind(ctx, change)
    is_made = _made_by_wizard(rt.project_dir)
    path = folder(rt.project_dir, ctx.session.id) / "trial.duckdb"
    path.unlink(missing_ok=True)
    shutil.copyfile(path.with_name("data.duckdb"), path)
    try:
        with overlay_project(rt.project_dir, change.files) as overlay:
            models = _models(overlay, rt.config())
            on = {n: {d.lower() for d in m.depends_on} for n, m in models.items()}
            of_files = {n for n, m in models.items() if _rel(overlay, m) in change.files}
            affected = _behind(on, _start(change) | of_files) & set(models)
            needed = set().union(*(on[n] for n in affected), *(answers.relations_behind(a) for a in reads))
            needed -= affected | built | _start(change)
            with rt.read_cursor() as cur:
                if cur is not None:
                    warehouse.copy_out(cur, path, sorted(needed))
            conn = connect(path, project_dir=overlay)
            try:
                status = run_transform(conn, overlay / "transform", [models[n].full_name for n in sorted(affected)], force=True,
                                       project_dir=overlay, assertion_alerts=False) if affected else {}
                metrics, _ = load_metrics(overlay)
                known = parts.source_map(rt.project_dir, list(models.values()), warehouse.source_columns(conn))
                out: dict = {"kept": [], "doubt": [], "gone": [],
                             "left": [], "failed": sorted({n.lower() for n, s in status.items() if s not in ("built", "inlined")}
                                              | (built - affected))}
                for a in reads:
                    checks = reconcile(conn, answers.as_plan(a), metrics, seed=str(a.get("session_id") or a["slug"]), sources=known)
                    bad = {c["check"] for c in failures(checks)}
                    lost = bad & set(NO_NUMBER) or {str(m).lower() for m in a.get("models") or []} & set(out["failed"])
                    out["gone" if lost else "doubt" if bad else "kept"].append({"slug": a["slug"], "title": a.get("title")})
                files = {n: _rel(rt.project_dir, m) for n, m in _models(rt.project_dir, rt.config()).items()}
                out["left"] = [n for n in out["failed"] if n in files and not is_made(files[n])]
                return out
            finally:
                conn.close()
    finally:
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Putting it in place
# ---------------------------------------------------------------------------


def place(ctx: Ctx, handle, change: Change, *, build: Callable[[], None], commit: Callable[[], None]) -> None:
    """Swap the staged tables in and call ``build``, then ``commit``, which records the source.

    A failure in either puts everything back.
    """
    from havn.engine.wizard import warehouse

    rt, sid = ctx.rt, ctx.session.id
    undo(ctx)  # what an earlier attempt left
    home = folder(rt.project_dir, sid)
    built, _ = behind(ctx, change)
    models = _models(rt.project_dir, rt.config())
    # A plain build adds to these, and what they hold came from the figures that go.
    grown = sorted(n for n in built if models[n].materialized in ("incremental", "snapshot")) if change.other_books else []
    note = {
        "files": {p: _text(rt.project_dir / p) for p in [*change.files, f"ingest/connector_{change.connection}.py"]},
        "landing": change.tables, "grown": grown, "built": sorted(built), "connection": change.connection,
    }

    def swap() -> dict:
        backup = home / "backup.duckdb"
        backup.unlink(missing_ok=True)
        with rt.write_cursor() as cur:
            old = [f"landing.{t}" for t in change.tables] + grown
            note["kept"] = warehouse.copy_out(cur, backup, old)
            note["visibility"], note["people"] = _visibility(cur, change), _people(cur, change)
            (home / "undo.json").write_text(json.dumps(note), encoding="utf-8")
            warehouse.copy_in(cur, home / "data.duckdb", [f"landing.{t}" for t in change.tables])
            for name in grown:
                warehouse.start_over(cur, name)
        return {"status": "success"}

    try:
        done = handle.wait_for_gate(lambda: rt.run_exclusive(ctx.t("place.running"), swap), ctx.t("progress.waiting_gate"), "place")
        if done.get("status") != "success":
            raise WizardProblem(ctx.t("problem.run_failed", message=_scrub(done.get("error"))))
        handle.task("place", "done")
        build()
        handle.check()
        commit()
    except BaseException:
        undo(ctx)
        raise
    (home / "undo.json").unlink(missing_ok=True)


def undo(ctx: Ctx) -> bool:
    """Put back what a placing that did not finish had changed. True when there was something to put back."""
    from havn.engine.connector import remove_connector
    from havn.engine.wizard import jobs, warehouse
    from havn.engine.wizard.flows.new_source import connections

    rt = ctx.rt
    path = folder(rt.project_dir, ctx.session.id) / "undo.json"
    if not path.is_file():
        return False
    note = json.loads(path.read_text(encoding="utf-8"))
    if note["connection"] not in connections(rt.project_dir):
        remove_connector(rt.project_dir, note["connection"])
    for rel, text in note["files"].items():
        target = rt.project_dir / rel
        if text is None:
            target.unlink(missing_ok=True)
        elif _text(target) != text:
            target.write_text(text, encoding="utf-8")
    rt.invalidate()

    def back() -> dict:
        kept = set(note["kept"])
        with rt.write_cursor() as cur:
            warehouse.copy_in(cur, path.with_name("backup.duckdb"), note["kept"])
            for name in [f"landing.{t}" for t in note["landing"]] + note["built"]:
                if name not in kept and (name.startswith("landing.") or name not in models):
                    warehouse.drop_relation(cur, *name.split(".", 1))
            _restore_visibility(cur, note["visibility"], str(ctx.user.get("username") or "local"), note.get("people"))
        return {"status": "success"}

    models = _models(rt.project_dir, rt.config())
    # Not through the job's own wait, which stops for a cancelled session: this is what cancelling calls.
    _insist(jobs, lambda: rt.run_exclusive(ctx.t("place.undoing"), back))
    targets = [models[n].full_name for n in note["built"] if n in models]
    if targets:
        _insist(jobs, lambda: rt.run_transform(targets))
    path.unlink(missing_ok=True)
    return True


def _insist(jobs, attempt: Callable[[], dict | None]) -> dict:
    """Call ``attempt`` until the run gate lets it through."""
    import time

    deadline = time.monotonic() + jobs.GATE_WAIT_S
    while (result := attempt()) is None:
        if time.monotonic() >= deadline:
            raise RuntimeError("the run gate stayed busy")
        time.sleep(jobs.GATE_RETRY_S)
    if result.get("status") != "success":
        logger.warning("Putting a source back: %s", _scrub(result.get("error")))
    return result


def recheck(ctx: Ctx, change: Change) -> None:
    """Run the checks of every answer that reads the source, and keep the results."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers, parts
    from havn.engine.wizard.reconcile import reconcile

    rt = ctx.rt
    _, reads = behind(ctx, change)
    if not reads:
        return
    metrics, _ = load_metrics(rt.project_dir)
    with rt.read_cursor() as cur:
        known = parts.sources_now(cur, rt.project_dir, rt.config())
        for a in reads:
            checks = reconcile(cur, answers.as_plan(a), metrics, seed=str(a.get("session_id") or a["slug"]), sources=known)
            answers.save_checks(rt.project_dir, a["slug"], checks, built=answers.built_at(cur, list(a.get("models") or [])))


def remove_failed(ctx: Ctx, connection: str, tried: dict) -> None:
    """Take away the answers without a number, and the models that cannot be built.

    A model an engineer made keeps its file. What it held is dropped either
    way, because it came from figures that are gone.
    """
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import answers, warehouse
    from havn.engine.wizard.disconnect import _strip_jobs

    rt, project_dir = ctx.rt, ctx.rt.project_dir
    for a in tried.get("gone") or []:
        answers.delete_answer(project_dir, a["slug"])
        answers.delete_checks(project_dir, a["slug"])
    failed = set(tried.get("failed") or [])
    if not failed:
        return
    is_made = _made_by_wizard(project_dir)
    models = _models(project_dir, rt.config())
    stays = {n for n, m in models.items() if n not in failed or not is_made(_rel(project_dir, m))}
    needed = {d.lower() for n in stays for d in models[n].depends_on}
    metrics, _ = load_metrics(project_dir)
    for m in metrics.values():
        if m.model.lower() in failed and is_made(f"metrics/{m.source_path}"):
            (project_dir / "metrics" / m.source_path).unlink(missing_ok=True)
    for name in failed & set(models):
        rel = _rel(project_dir, models[name])
        if is_made(rel) and name not in needed:
            (project_dir / rel).unlink(missing_ok=True)
    _strip_jobs(project_dir, connection, "", failed)
    rt.invalidate()
    with rt.write_cursor() as cur:
        for name in sorted(failed, key=lambda n: ({"gold": 0, "silver": 1}.get(n.split(".")[0], 2), n)):
            warehouse.drop_relation(cur, *name.split(".", 1))


def take_over(ctx: Ctx, old: str, new: str) -> None:
    """Point the jobs and answers of connection ``old`` at ``new``, which has taken its place."""
    import yaml

    from havn.engine.orchestration import delete_job, discover_jobs, point_after_at, save_job
    from havn.engine.ai.catalog import lineage_for
    from havn.engine.wizard import answers
    from havn.engine.wizard.flows.new_source import connections

    project_dir = ctx.rt.project_dir
    recorded = connections(project_dir)
    scripts = {str(recorded.get(old, {}).get("script")): str(recorded[new]["script"])}
    names = {f"simple-{old}": f"simple-{new}"}
    for job in discover_jobs(project_dir):
        if not job.name.startswith("simple-") or not set(job.targets) & set(scripts):
            continue
        raw = yaml.safe_load(job.file_path.read_text(encoding="utf-8")) or {}
        name = names.get(job.name, job.name)
        save_job(project_dir, {**raw, "name": name, "targets": [scripts.get(t, t) for t in job.targets]})
        if name != job.name:
            delete_job(project_dir, job.name)
            point_after_at(project_dir, job.name, name)
    models = list(_models(project_dir, ctx.rt.config()).values())
    before = {f"landing.{t}".lower() for t in recorded.get(old, {}).get("tables") or []}
    for a in answers.list_answers(project_dir):
        if not before & {str(s).lower() for s in a.get("sources") or []}:
            continue
        sources: set[str] = set()
        for m in a.get("models") or []:
            sources |= set(lineage_for(m, models)["sources"])
        job = a.get("job")
        moved = [names.get(j, j) for j in job] if isinstance(job, list) else names.get(job, job)
        answers.update_answer(project_dir, a["slug"], sources=sorted(sources), job=moved)


# ---------------------------------------------------------------------------
# Small things
# ---------------------------------------------------------------------------


def _made_by_wizard(project_dir: Path) -> Callable[[str], bool]:
    """Whether the file at a path is as the wizard wrote it."""
    from havn.engine.wizard.disconnect import _wizard_texts, digest

    made = _wizard_texts(project_dir)

    def is_made(rel: str) -> bool:
        path = project_dir / rel
        return path.is_file() and digest(path.read_text(encoding="utf-8")) in made.get(rel, ())

    return is_made


def _text(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def _scrub(error: Any) -> str:
    from havn.engine.ai.gate import scrub_text

    return scrub_text(str(error or ""), [])


def _views(change: Change) -> list[str]:
    return [f"bronze.{Path(p).stem}" for p in change.files if p.startswith("transform/bronze/")]


def _touched(change: Change) -> list[str]:
    return [f"landing.{t}" for t in [*change.tables, *change.gone]] + _views(change)


def _visibility(cur, change: Change) -> dict[str, dict[str, bool]]:
    from havn.engine.ai.gate import get_visibility

    return {n: get_visibility(cur, *n.split(".", 1)) for n in _touched(change)}


def _people(cur, change: Change) -> dict[str, list[str]]:
    """The hidden columns people may see, by table."""
    from havn.engine.ai.gate import people_columns

    return {n: sorted(people_columns(cur, *n.split(".", 1))) for n in _touched(change)}


def _restore_visibility(cur, before: dict[str, dict[str, bool]], username: str, people: dict[str, list[str]] | None = None) -> None:
    from havn.engine.ai.gate import (
        forget_visibility,
        get_visibility,
        set_visibility,
    )

    for name, decisions in before.items():
        schema, table = name.split(".", 1)
        if get_visibility(cur, schema, table) == decisions:
            continue
        forget_visibility(cur, [(schema, table)], username)
        if decisions:
            set_visibility(cur, schema, table, decisions, username, people=None if people is None else people.get(name, []))
