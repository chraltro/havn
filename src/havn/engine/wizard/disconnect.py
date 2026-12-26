"""Undo what connecting a source did: its data, login, script, jobs and models.

Only what the wizard made and nobody has changed since is removed. A model or
metric file counts as the wizard's when its text is what a change set of the
wizard, the library or the registry put there. One that something else in the
project reads is kept, and so is everything an engineer wrote.
"""

from __future__ import annotations

import hashlib
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from havn.engine.wizard import library
from havn.engine.wizard.flows import Ctx, WizardProblem

#: Folder under the project for the files behind spreadsheet sources.
FILES_DIR = ".havn/wizard/files"


def digest(content: str) -> str:
    return hashlib.sha256(content.replace("\r\n", "\n").encode("utf-8")).hexdigest()


@dataclass
class Removal:
    """What disconnecting ``name`` takes away, and what it leaves broken."""

    name: str
    entry: dict
    #: Copy key of the reason it cannot be done here.
    blocked: str | None = None
    tables: list[str] = field(default_factory=list)
    #: ``{"slug", "title"}`` of the answers that read the source.
    answers: list[dict] = field(default_factory=list)
    #: Model and metric files to delete, and the relations they built.
    files: list[str] = field(default_factory=list)
    relations: list[str] = field(default_factory=list)
    #: Models whose files stay although they read the source.
    broken: list[str] = field(default_factory=list)
    #: Models and metrics made in the engineer view that read the source.
    left: list[str] = field(default_factory=list)


def _wizard_texts(project_dir: Path) -> dict[str, set[str]]:
    """Digests of every text the wizard has put, or would put, at a path."""
    from havn.engine.changesets.store import list_change_sets
    from havn.engine.wizard import registry

    out: dict[str, set[str]] = {}

    def add(files) -> None:
        for path, content in files:
            if content is not None:
                out.setdefault(str(path), set()).add(digest(str(content)))

    for cs in list_change_sets(project_dir, limit=10_000):
        if cs.source == "wizard":
            add((f.path, f.content) for f in cs.files)
    for src in library.sources().values():
        add((f["path"], f["content"]) for f in src.pack_files)
    for pb in registry.all_playbooks(project_dir).values():
        add((f["path"], f.get("content")) for f in pb.plan.get("files") or [])
    return out


def _behind(reads: dict[str, set[str]], start: set[str]) -> set[str]:
    """``start`` and every model that reads one of them, straight or through others."""
    behind, more = set(start), set(start)
    while more:
        more = {n for n, deps in reads.items() if n not in behind and deps & more}
        behind |= more
    return behind


def models_behind(project_dir: Path, config, table: str) -> list[str]:
    """Every model built from ``table``, by its full name."""
    from havn.engine.transform.discovery import discover_all_models

    models = {m.full_name.lower(): m for m in discover_all_models(project_dir, config)}
    behind = _behind({n: {d.lower() for d in m.depends_on} for n, m in models.items()}, {table.lower()})
    return sorted(models[n].full_name for n in behind if n in models)


def plan(project_dir: Path, config, name: str) -> Removal:
    """What :func:`remove` would do to connection ``name``. KeyError when the wizard did not make it."""
    from havn.engine.semantic import load_metrics
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard import answers
    from havn.engine.wizard.flows.new_source import connections

    recorded = connections(project_dir)
    entry = recorded[name]
    out = Removal(name=name, entry=entry)
    script = project_dir / str(entry.get("script") or "")
    if entry.get("script_sha") and script.is_file() and digest(script.read_text(encoding="utf-8")) != entry["script_sha"]:
        out.blocked = "remove.edited"
    shared = {t.lower() for n, e in recorded.items() if n != name for t in e.get("tables") or []}
    out.tables = [t for t in entry.get("tables") or [] if t.lower() not in shared]

    made = _wizard_texts(project_dir)

    def is_made(rel: str) -> bool:
        path = project_dir / rel
        return path.is_file() and digest(path.read_text(encoding="utf-8")) in made.get(rel, ())

    models = {m.full_name.lower(): m for m in discover_all_models(project_dir, config)}
    rel = {n: Path(m.path).resolve().relative_to(project_dir.resolve()).as_posix() for n, m in models.items()}
    reads = {n: {d.lower() for d in m.depends_on} for n, m in models.items()}
    behind = _behind(reads, {f"landing.{t.lower()}" for t in out.tables})

    metrics, _ = load_metrics(project_dir)
    metric_models: dict[str, set[str]] = {}
    for m in metrics.values():
        metric_models.setdefault(f"metrics/{m.source_path}", set()).add(m.model.lower())

    going = {n for n in models if n in behind and is_made(rel[n])}
    going_metrics = {p for p, on in metric_models.items() if on <= behind and is_made(p)}
    # Whatever stays keeps what it reads.
    todo = [d for n in models if n not in going for d in reads[n]]
    todo += [d for p, on in metric_models.items() if p not in going_metrics for d in on]
    while todo:
        needed = todo.pop()
        if needed in going:
            going.discard(needed)
            todo += reads[needed]

    out.files = sorted({rel[n] for n in going} | going_metrics)
    out.relations = sorted(going)
    out.broken = sorted((behind & set(models)) - going)
    out.left = sorted({models[n].full_name for n in models if n in behind and not is_made(rel[n])}
                      | {n for n, m in metrics.items() if m.model.lower() in behind and not is_made(f"metrics/{m.source_path}")})
    out.answers = [{"slug": a["slug"], "title": a.get("title")} for a in answers.list_answers(project_dir)
                   if answers.relations_behind(a) & behind]
    return out


def groups(ctx: Ctx, removal: Removal) -> list[dict]:
    """What a confirm step lists: the answers that go, and what an engineer made that stops working."""
    from havn.engine.wizard.copy import pick

    out = []
    if removal.answers:
        out.append({"title": ctx.t("remove.answers"), "items": [pick(a["title"], ctx.locale) or a["slug"] for a in removal.answers]})
    if removal.left:
        out.append({"title": ctx.t("remove.left"), "items": removal.left})
    return out


TASKS = [("remove_answers", "task.remove_answers"), ("remove_files", "task.remove_files"), ("remove_data", "task.remove_data")]


def remove(ctx: Ctx, handle, name: str) -> None:
    """Disconnect ``name``, from a job with the tasks in :data:`TASKS`. It can be run again if it stops halfway."""
    from havn.engine.ai.gate import scrub_text

    label = ctx.t("remove.running")
    done = handle.wait_for_gate(
        lambda: ctx.rt.run_exclusive(label, lambda: _remove(ctx, handle, name)), ctx.t("progress.waiting_gate"), TASKS[0][0])
    if done.get("status") != "success":
        raise WizardProblem(ctx.t("problem.run_failed", message=scrub_text(str(done.get("error") or ""), [name])))


class _Quiet:
    """For a removal inside a job with tasks of its own."""

    def task(self, *args, **kwargs) -> None:
        pass


def remove_quietly(ctx: Ctx, name: str) -> None:
    """:func:`remove` as the end of something else, which a cancelled session no longer stops."""
    from havn.engine.wizard import jobs, placing

    placing._insist(jobs, lambda: ctx.rt.run_exclusive(ctx.t("remove.running"), lambda: _remove(ctx, _Quiet(), name)))


def _remove(ctx: Ctx, handle, name: str) -> dict:
    from havn.engine.ai.gate import forget_visibility
    from havn.engine.changesets import apply_change_set, create_change_set
    from havn.engine.connector import remove_connector
    from havn.engine.secrets import delete_secret
    from havn.engine.wizard import answers, warehouse
    from havn.engine.wizard.flows import new_source

    rt, project_dir = ctx.rt, ctx.rt.project_dir
    username = str(ctx.user.get("username") or "local")
    if name not in new_source.connections(project_dir):
        return {"status": "success"}
    first = plan(project_dir, rt.config(), name)
    if first.blocked:
        raise WizardProblem(ctx.t(first.blocked, source=name))

    handle.task("remove_answers", "running")
    _cancel_builds(rt, first)
    removal = plan(project_dir, rt.config(), name)
    for a in removal.answers:
        answers.delete_answer(project_dir, a["slug"])
        answers.delete_checks(project_dir, a["slug"])
    _strip_jobs(project_dir, name, str(removal.entry.get("script") or ""), set(removal.relations))
    handle.task("remove_answers", "done")

    handle.task("remove_files", "running")
    if removal.files:
        cs = create_change_set(project_dir, [{"path": p, "content": None} for p in removal.files],
                               source="wizard", title=f"Disconnect {name}", session=ctx.session.id)
        apply_change_set(project_dir, cs.id, force=True, user=username)
    script = project_dir / str(removal.entry.get("script") or "")
    if script.is_file() and not removal.entry.get("script_sha"):
        # Loaded before digests were kept, so a change by hand cannot be told: leave a copy.
        kept = project_dir / ".havn" / "wizard" / "removed" / f"{int(time.time())}_{script.name}"
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(script, kept)
    secrets = _secrets(rt, name, str(removal.entry.get("connector") or ""))
    result = remove_connector(project_dir, name)
    if result.get("invalid_config"):
        raise WizardProblem(str(result["error"]))
    for key in secrets:
        delete_secret(project_dir, key)
    rt.invalidate()
    handle.task("remove_files", "done")

    handle.task("remove_data", "running")
    # Gold before silver before bronze, so a relation goes before the ones it reads.
    layers = {"gold": 0, "silver": 1, "bronze": 2}
    order = sorted(removal.relations, key=lambda m: (layers.get(m.split(".")[0], 0), m))
    gone = [tuple(m.split(".", 1)) for m in order] + [("landing", t) for t in removal.tables]
    with rt.write_cursor() as cur:
        for schema, table in gone:
            warehouse.drop_relation(cur, schema, table)
        for model in removal.broken:
            # A view of these holds no rows and can no longer be read, which fails the
            # comparison of every later change with it. Its next build makes it again.
            schema, table = model.split(".", 1)
            if warehouse.relation_kind(cur, schema, table) == "view":
                warehouse.drop_relation(cur, schema, table)
        forget_visibility(cur, gone, username)
    stored = str(removal.entry.get("file") or "")
    if stored.startswith(f"{FILES_DIR}/"):
        (project_dir / FILES_DIR / Path(stored).name).unlink(missing_ok=True)
    new_source.forget_connection(project_dir, name)
    handle.task("remove_data", "done")
    return {"status": "success"}


def _secrets(rt, name: str, connector: str) -> list[str]:
    """The .env keys this connection's login is under, unless another connection uses them too."""
    from havn.engine.connector import CONNECTORS, _ensure_connectors_loaded
    from havn.engine.wizard.flows.new_source import _secret_key, pending_key

    _ensure_connectors_loaded()
    if connector not in CONNECTORS:
        return []
    raw = _raw_connections(rt.project_dir)
    elsewhere = {str(v) for n, c in raw.items() if n != name and isinstance(c, dict) for v in c.values()}
    keys = []
    for p in CONNECTORS[connector].params:
        if p.secret:
            key = _secret_key(name, p.name)
            keys.append(pending_key(key))
            if f"${{{key}}}" not in elsewhere:
                keys.append(key)
    return keys


def _raw_connections(project_dir: Path) -> dict:
    """``connections:`` as written, with ``${KEY}`` references unresolved."""
    import yaml

    path = project_dir / "project.yml"
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    found = raw.get("connections") if isinstance(raw, dict) else None
    return found if isinstance(found, dict) else {}


def _cancel_builds(rt, removal: Removal) -> None:
    """Cancel question sessions whose unconfirmed build reads the source."""
    from havn.engine.wizard import flows, jobs, sessions

    ours = set(removal.files)
    for s in sessions.all_sessions(rt.project_dir):
        touched = {p for build in sessions.builds(s.data) for k in ("created_files", "adopted", "reused") for p in build.get(k) or []}
        if s.finished or not touched & ours:
            continue
        flows.cancel(rt, s.id, {"username": s.user, "role": "admin"})
        jobs.wait(s.id, 60)


def _strip_jobs(project_dir: Path, name: str, script: str, models: set[str]) -> None:
    """Take the source out of the jobs the wizard saved; a job with nothing left to do is deleted."""
    from havn.engine.orchestration import delete_job, discover_jobs, save_job
    from havn.engine.wizard.flows.new_source import connections

    import yaml

    scripts = {str(e.get("script")) for e in connections(project_dir).values()} - {script}
    for job in discover_jobs(project_dir):
        if not job.name.startswith("simple-"):
            continue
        left = [t for t in job.targets if t != script and t.lower() not in models]
        if left == job.targets:
            continue
        # A source's own job that has lost its answers would only load data nobody reads.
        if not left or (job.name == f"simple-{name}" and all(t in scripts for t in left)):
            delete_job(project_dir, job.name)
            continue
        raw = yaml.safe_load(job.file_path.read_text(encoding="utf-8")) or {}
        save_job(project_dir, {**raw, "targets": left})
