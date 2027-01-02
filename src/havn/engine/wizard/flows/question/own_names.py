"""The names a changed answer ends up with.

While a change is looked at, the answer it changes keeps its files, so the new ones are written beside them:
``revenue_2``. Once the change is kept in the place of the old answer it takes the old one's names as well. The model
that was there is then the one that is changed, and what goes by its name (what is hidden in it, its schedule) still
does.

It is written, verified, built and checked under those names as any plan is. Nothing that was built beside is gone until
it holds. When it does not, the old files are put back and the change is kept under the names it had.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from havn.engine import why
from havn.engine.ai.spec import spec_of
from havn.engine.changesets import apply_change_set, create_change_set
from havn.engine.wizard import jobs, warehouse
from havn.engine.wizard.flows import Ctx
from havn.engine.wizard.flows.question.files import (
    files_of_build,
    other_builds,
    saved_answer_changed,
    undo_build,
    undo_files,
)
from havn.engine.wizard.flows.question.planning import reserved_files
from havn.engine.wizard.flows.question.shared import files_lock, user_of
from havn.engine.wizard.flows.question.stays import same_name
from havn.engine.wizard.plans import changes
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.saved import answers, leftovers

_BESIDE = re.compile(r"(.+)_2")


def _first(name: str) -> str | None:
    """``revenue`` of ``revenue_2``, for a plan from before its first names were remembered."""
    found = _BESIDE.fullmatch(name)
    return found[1] if found else None


def _plain(path: str) -> str | None:
    folder, _, file = path.rpartition("/")
    stem, dot, ext = file.partition(".")
    first = _first(stem)
    return f"{folder}/{first}{dot}{ext}" if first else None


def _wanted(ctx: Ctx, path: str, built: set[str], ready: dict[str, str]) -> str | None:
    """The name ``path`` is to have: what it was called before it got a name that was free.

    One that got its number before this was done goes back to the plain name, when nothing has that.
    """
    asked = (ctx.data.get("named") or {}).get("files", {}).get(path)
    plain = _plain(asked or path)
    free = plain and plain not in ready and plans.model_name(plain) not in built
    if free and not (ctx.rt.project_dir / plain).exists():
        return plain
    return asked or plain


def _going(ctx: Ctx, replace: bool) -> dict[str, str]:
    """The files of what this change takes the place of, with their text."""
    out: dict[str, str] = {}
    before = ctx.data.get("before") or {}
    if before.get("build") and same_name(before, ctx.data, ctx.locale):
        own = files_of_build(before["build"])
        out = {f["path"]: str(f["content"]) for f in before["plan"].get("files") or [] if f["path"] in own}
    saved = saved_answer_changed(ctx) if replace else None
    plan = changes.saved_plan(ctx.rt.project_dir, saved) if saved else None
    return {**out, **{f["path"]: f["content"] for f in (plan or {}).get("files") or []}}


def _read_by(ctx: Ctx, path: str, without: set[str], tiles: str, texts: dict[str, str]) -> str | None:
    """What else uses the file ``path``, apart from the files in ``without``."""
    if path in _files_of_others(ctx):
        return "an answer that is not saved yet"
    names = _names_in(path, texts.get(path, ""))
    if any(leftovers.named(n, tiles) for n in names):
        return "a dashboard"
    others = [p for p in texts if p != path and p not in without and not p.startswith("orchestration/simple-")]
    if not plans.model_name(path):
        # What a metric is called is a word like any other, so where it says what is asked for is where it is looked up.
        if asks := _asks_for(ctx, names, without):
            return f"the answer {asks}"
        others = [p for p in others if not p.startswith(("transform/", "metrics/", "simple/answers/"))]
    return next((p for p in others if any(leftovers.named(n, texts[p]) for n in names)), None)


def _files_of_others(ctx: Ctx) -> set[str]:
    """What the answers somebody else is looking at wrote, or found written."""
    mine = {(version.get("build") or {}).get("id") for version in (ctx.data, ctx.data.get("before") or {})}
    builds = [b for b, _ in other_builds(ctx) if b.get("id") not in mine]
    return {p for b in builds for p in (*files_of_build(b), *(b.get("reused") or []))}


def _asks_for(ctx: Ctx, metrics: list[str], without: set[str]) -> str | None:
    """A saved answer that shows one of ``metrics``."""
    for a in answers.list_answers(ctx.rt.project_dir):
        if f"simple/answers/{a['slug']}.yml" not in without and {m.lower() for m in spec_of(a).metrics} & {*metrics}:
            return a["slug"]
    return None


def _names_in(path: str, content: str) -> list[str]:
    """What the file ``path`` gives others to use: its model, or its metrics."""
    model = plans.model_name(path)
    entries = [] if model else changes.metric_entries({"path": path, "content": content})
    return [model] if model else [str(e.get("name")).lower() for e in entries]


def to_take(ctx: Ctx, replace: bool) -> dict[str, str]:
    """``{path now: path it gets}`` of the files of this change that take the name of what was there."""
    build, going = ctx.data.get("build") or {}, _going(ctx, replace)
    with ctx.rt.read_cursor() as cur:
        built = {f"{s}.{t}".lower() for s in ("silver", "gold") for t in warehouse.tables_in(cur, s)}
        tiles = _tiles(cur)
    root, ready = ctx.rt.project_dir, reserved_files(ctx)
    wanted = {p: to for p in sorted(files_of_build(build)) if (to := _wanted(ctx, p, built, ready))}
    kept = {now: reason for now, to in wanted.items() if (reason := _not_free(root / to, to, going, ready, built))}
    over = {n: to for n, to in wanted.items() if n not in kept and (root / to).is_file()}
    own = files_of_build(build)
    if replace:
        own.add(f"simple/answers/{ctx.data.get('replaces')}.yml")
    kept |= _read_elsewhere(ctx, over, own, tiles)
    for now, reason in kept.items():
        why.note(why.DECIDED, f"{now} keeps its name", reason)
    return {n: to for n, to in wanted.items() if n not in kept}


def _tiles(conn) -> str:
    """What the tiles of every dashboard ask for. One that shows a saved answer asks for what the answer does."""
    tiles = [json.loads(r[0]) for r in warehouse.widgets_as_text(conn)]
    asked = [{**w, "title": None} for w in tiles if w.get("source") != "answer"]
    return json.dumps(asked, ensure_ascii=False).lower()


def _not_free(there: Path, to: str, going: dict[str, str], ready: dict[str, str], built: set[str]) -> str | None:
    """Why the name of the file ``to`` cannot be taken, before asking who reads it."""
    if to in ready and to.startswith("transform/silver/"):
        return "several ready questions read the table of that name"
    if there.is_file():
        goes = to in going and changes.same(there.read_text(encoding="utf-8"), going[to])
        return None if goes else "something else has that name"
    return "there is a table with that name" if plans.model_name(to) in built else None


def _read_elsewhere(ctx: Ctx, over: dict[str, str], own: set[str], tiles: str) -> dict[str, str]:
    """Which of ``over``, files that would be written over, something uses that stays as it is, and what does.

    What is written over itself does not count as a user. When one of them stays, what it reads stays as well.
    """
    texts, kept = leftovers.texts_of(ctx.rt.project_dir), {}
    while True:
        without = own | {to for n, to in over.items() if n not in kept}
        readers = {n: _read_by(ctx, to, without, tiles, texts) for n, to in over.items() if n not in kept}
        found = {n: f"{reader} uses {over[n]}" for n, reader in readers.items() if reader}
        if not found:
            return kept
        kept |= found


def clear(ctx: Ctx) -> None:
    """What was built beside goes, once the answer is saved."""
    if taking := ctx.data.pop("taking", None):
        with files_lock:
            undo_files(ctx, taking["beside"]["build"])


def put_back(ctx: Ctx) -> dict:
    """The files and tables as they were before the change was put in its place.

    Returns what the session held of it then.
    """
    if not (taking := ctx.data.pop("taking", None)):
        return {}
    root, were = ctx.rt.project_dir, taking["were"]
    with files_lock:
        now = {p: (root / p).read_text(encoding="utf-8") if (root / p).is_file() else None for p in were}
        if back := [{"path": p, "content": text} for p, text in were.items() if text != now[p]]:
            cs = create_change_set(root, back, source="wizard", title="Undo", session=ctx.session.id)
            apply_change_set(root, cs.id, force=True, user=user_of(ctx))
            ctx.rt.invalidate()
    models = {m: text for p, text in were.items() if (m := plans.model_name(p))}
    with ctx.rt.write_cursor() as cur:
        for model in sorted(m for m, text in models.items() if text is None):
            warehouse.drop_relation(cur, *model.split(".", 1))
    if again := [m for m, text in models.items() if text is not None]:
        until = time.monotonic() + jobs.GATE_WAIT_S
        while ctx.rt.run_transform(again) is None and time.monotonic() < until:
            time.sleep(1)  # something else is being built
    return {**taking["beside"], "built": True}


def metrics_back(ctx: Ctx, plan: dict, moved: dict[str, str]) -> dict[str, str]:
    """``{name now: name it gets}`` of the metrics in the files that are moved, where nothing else has the name."""
    known = (ctx.data.get("named") or {}).get("metrics", {})
    taken = changes.metric_names(ctx.rt.project_dir, but=set(moved.values()))
    names = [str(e.get("name")) for f in plan["files"] if f["path"] in moved for e in changes.metric_entries(f)]
    out: dict[str, str] = {}
    for name in names:
        options = [_first(known.get(name, name)), known.get(name)]
        if to := next((o for o in options if o and o not in taken and o not in names and o not in out.values()), None):
            out[name] = to
    return out


def abandon(ctx: Ctx) -> None:
    """For a session somebody leaves: what was there is there again, and what was built goes."""
    ctx.data.update(put_back(ctx))
    undo_build(ctx)
