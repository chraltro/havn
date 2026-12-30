"""The files a question writes: which are its own, committing them, and taking them back."""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

from havn.engine import git, locked_months
from havn.engine.ai.spec import spec_of
from havn.engine.semantic import load_metrics
from havn.engine.wizard import house, jobs, library, sessions, warehouse
from havn.engine.wizard.access import is_simple_only
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Ctx
from havn.engine.wizard.flows.question.shared import files_lock, in_full, models_here, user_of
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard")


def same_on_disk(project_dir: Path, f: dict) -> bool:
    path = Path(project_dir) / str(f.get("path") or "")
    return path.is_file() and library.same_content(path.read_text(encoding="utf-8"), str(f.get("content") or ""))


def digest_of_file(content: str) -> str:
    return hashlib.sha256(content.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def files_of_build(build: dict) -> set[str]:
    """The files ``build`` answers for: those it wrote, and those it took over from another session's build."""
    return set(build.get("created_files") or []) | set(build.get("adopted") or [])


def used_elsewhere(ctx: Ctx, build: dict) -> set[str]:
    """Which files of ``build`` something else needs by now: a saved answer, another
    session's build, or a model or metric that is not part of the build. A file needed by
    one of those is needed too."""
    owned = files_of_build(build)
    if not owned:
        return set()
    project_dir = ctx.rt.project_dir
    models = {plans.model_name(p): p for p in owned if plans.model_name(p)}
    metrics, _ = load_metrics(project_dir)
    metric_file = {n: f"metrics/{m.source_path}" for n, m in metrics.items()}
    used: set[str] = set()
    for a in answers.list_answers(project_dir):
        used |= {models[m] for m in answers.relations_behind(a) if m in models}
        used |= {metric_file.get(m, "") for m in spec_of(a).metrics}
    for other, plan in other_builds(ctx, build):
        used |= files_of_build(other) | set(other.get("reused") or [])
        used |= {models[m] for m in answers.relations_behind(plan) if m in models}
    reads = {m.full_name.lower(): {d.lower() for d in m.depends_on} for m in models_here(ctx)}
    for name, deps in reads.items():
        if name not in models:
            used |= {models[d] for d in deps if d in models}
    for n, m in metrics.items():
        if metric_file[n] not in owned and m.model.lower() in models:
            used.add(models[m.model.lower()])
    used &= owned
    queue = list(used)
    while queue:
        path = queue.pop()
        needs = set(reads.get(plans.model_name(path) or "", ()))
        needs |= {m.model.lower() for n, m in metrics.items() if metric_file[n] == path}
        for p in {models[d] for d in needs if d in models} - used:
            used.add(p)
            queue.append(p)
    return used


def other_builds(ctx: Ctx, but: dict | None = None) -> list[tuple[dict, dict]]:
    """The builds that stand besides ``but``, each with its plan: those of every other session, and this one's own."""
    out = []
    for s in sessions.all_sessions(ctx.rt.project_dir):
        own = s.id == ctx.session.id
        data = ctx.data if own else s.data
        for version in (data, data.get("before") or {}):
            build = version.get("build")
            if build and not (own and but is not None and build.get("id") == but.get("id")):
                out.append((build, version.get("plan") or {}))
    return out


def undo_build(ctx: Ctx) -> None:
    """Remove everything this session built and nobody confirmed: files, then relations.

    The files go through a change set applied with force; the tables and views
    of the models whose files it removes are dropped through the server's
    write path. A model that existed before the session is never touched,
    because only ``create`` entries of the session's change set are recorded.
    A file something else uses by now, or that someone has edited since,
    stays, and so does its table.
    """
    undo_current(ctx)
    before = ctx.data.get("before") or {}
    if before.get("build"):
        with files_lock:
            undo_files(ctx, before["build"])
    ctx.data["before"] = None


def undo_current(ctx: Ctx) -> None:
    """The same for the version being worked on. An answer that stands is left alone."""
    if ctx.data.get("build"):
        with files_lock:
            undo_files(ctx, ctx.data["build"])
        ctx.data["build"] = None
    ctx.data["built"] = False


def unconfirmed_files(ctx: Ctx) -> set[str]:
    """The files of builds nobody has said are right, but for those a saved answer uses too.

    Their names are taken. What they calculate is nothing the company has decided on, and it goes
    when its session does, so no other plan is told of it.
    """
    return _not_saved(ctx.rt.project_dir, {p for build, _ in other_builds(ctx) for p in files_of_build(build)})


def _not_saved(project_dir: Path, files: set[str]) -> set[str]:
    if files:
        file_of = {n: f"metrics/{m.source_path}" for n, m in load_metrics(project_dir)[0].items()}
        for a in answers.list_answers(project_dir):
            files -= {f"transform/{m.replace('.', '/', 1)}.sql" for m in answers.relations_behind(a)}
            files -= {file_of.get(m) for m in spec_of(a).metrics}
    return files


def without_drafts(project_dir: Path, metrics: dict) -> dict:
    """``metrics`` without those of answers that are shown to somebody and not saved: they can be gone tomorrow."""
    files = {p for s in sessions.all_sessions(project_dir) for version in (s.data, s.data.get("before") or {})
             for p in files_of_build(version.get("build") or {})}
    drafts = _not_saved(project_dir, files)
    return {n: m for n, m in metrics.items() if f"metrics/{m.source_path}" not in drafts}


def undo_later(ctx: Ctx, build: dict | None) -> None:
    """Remove ``build`` in the background: a handler must not wait for the warehouse."""
    if not build:
        return
    rt, user, session_id = ctx.rt, ctx.user, ctx.session.id

    def work() -> None:
        # The handler saves what it did before it lets go of the lock.
        with sessions.lock_for(session_id):
            session = sessions.load(rt.project_dir, session_id)
        try:
            with files_lock:
                undo_files(Ctx(rt, session, user), build)
        except Exception:  # noqa: BLE001 - what is left does no harm, and the user is done with it
            logger.exception("Could not remove what wizard session %s replaced", session_id)

    jobs.start(session_id, work, after=True)


def undo_files(ctx: Ctx, build: dict) -> None:
    from havn.engine.changesets import ChangeSetError, apply_change_set, create_change_set, discard_change_set

    rt = ctx.rt
    if build.get("applied"):
        kept = used_elsewhere(ctx, build)
        written = build.get("digests") or {}
        # A model of the same name in another file is somebody else's, and so is its table.
        elsewhere = {m.full_name.lower() for m in models_here(ctx)}
        present, gone = [], []
        for p in sorted(files_of_build(build) - kept):
            path, name = rt.project_dir / p, plans.model_name(p)
            if path.is_file():
                if digest_of_file(path.read_text(encoding="utf-8")) != written.get(p):
                    continue
                present.append(p)
            elif name in elsewhere:
                continue
            if name:
                gone.append(name)
        if present:
            cs = create_change_set(rt.project_dir, [{"path": p, "content": None} for p in present],
                                   source="wizard", title="Undo", session=ctx.session.id)
            apply_change_set(rt.project_dir, cs.id, force=True, user=user_of(ctx))
        # Gold before silver, so a relation goes before the ones it reads.
        order = sorted(gone, key=lambda m: (not m.startswith("gold."), m))
        with rt.write_cursor() as cur:
            for model in order:
                schema, name = model.split(".", 1)
                warehouse.drop_relation(cur, schema, name)
        rt.invalidate()
    if build.get("cs"):
        # Refused for one that was applied, which is what it should be.
        try:
            discard_change_set(rt.project_dir, build["cs"])
        except ChangeSetError:
            pass


def back_to_what_stands(ctx: Ctx) -> None:
    """Back to the answer that stands. What was asked of it waits as ``change``, to be asked again or put differently."""
    before = ctx.data.get("before")
    if not before:
        return
    asked = ctx.data.get("feedback") or []
    if len(asked) > len(before.get("feedback") or []):
        ctx.data["change"] = asked[-1]
    ctx.data.update(before, built=True, before=None)


def has_one_to_go_back_to(ctx: Ctx) -> bool:
    """Whether there is an answer to go back to."""
    return bool(ctx.data.get("built") or ctx.data.get("before"))


def saved_answer_changed(ctx: Ctx) -> dict | None:
    """The saved answer this session changes, as long as it is there."""
    try:
        return answers.load_answer(ctx.rt.project_dir, ctx.data.get("replaces") or "")
    except KeyError:
        return None


def keep_locked_months(ctx: Ctx) -> None:
    """An answer that is new has its figures for the locked months kept from now on."""
    try:
        with ctx.rt.write_cursor() as cur:
            locked_months.after_change(cur, ctx.rt.project_dir, load_metrics(ctx.rt.project_dir)[0])
    except Exception:  # noqa: BLE001 - the answer is saved, and reads the model for every month
        logger.warning("The locked months of the new answer were not kept", exc_info=True)


def note_uncommitted(ctx: Ctx) -> None:
    """Which of the files that saving an answer adds to somebody has changed already. Those are theirs to commit."""
    on = house.load(ctx.rt.project_dir)["commit_answers"] and git.is_git_repo(ctx.rt.project_dir)
    ctx.data["uncommitted"] = [f for f in git.changed_files(ctx.rt.project_dir) if f.startswith(("orchestration/", "simple/"))] if on else None


def commit_answer(ctx: Ctx, about: str) -> None:
    """Commit what saving the answer wrote, in the name of the person, and nothing else that lies in the project."""
    if (theirs := ctx.data.pop("uncommitted", None)) is None:
        return
    files = [f for f in _files_kept(ctx) if f not in theirs]
    title = pick(answers.load_answer(ctx.rt.project_dir, ctx.data["answer_slug"]).get("title"), ctx.locale) or ctx.data["answer_slug"]
    author = None if ctx.user.get("username") in (None, "local", "anonymous") else ctx.user.get("display_name") or ctx.user["username"]
    try:
        with files_lock:
            made = git.commit_files(ctx.rt.project_dir, files, f"{about}: {title}\n\n{in_full(ctx) or title}\n", author)
    except OSError:
        made = None
        logger.warning("Answer %s was not committed", ctx.data["answer_slug"], exc_info=True)
    ctx.data["commit"] = made or ctx.data.get("commit")


def job_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "job"


def _files_kept(ctx: Ctx) -> list[str]:
    """What keeping the answer left in the project."""
    files = [*(ctx.data.get("files") or []), *(f"orchestration/{job_slug(name)}.yml" for name in ctx.data.get("jobs") or [])]
    return [f for f in dict.fromkeys(files) if (ctx.rt.project_dir / f).is_file()]


def files_written(ctx: Ctx) -> dict | None:
    """The files of the answer, and whether they are committed, for those who may open the project."""
    if is_simple_only(ctx.user) or not ctx.data.get("files") or not (files := _files_kept(ctx)):
        return None
    commit = ctx.data.get("commit")
    if not git.is_git_repo(ctx.rt.project_dir):
        text = ctx.t("question_done.files", count=len(files))
    elif commit and not set(files) & set(git.changed_files(ctx.rt.project_dir)):
        text = ctx.t("question_done.files_commit", count=len(files))
    else:
        text = ctx.t("question_done.files_left", count=len(files))
    return {"text": text, "paths": files}
