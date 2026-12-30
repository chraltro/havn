"""Flow ``new_export``: an export someone describes in a sentence.

describe → writing (→ clarify) → preview (→ writing) → keys → saving → export_done.

The model writes one ordinary script for ``export/``. Before anybody sees it, it is tried as a
preview (:func:`havn.engine.exports.preview`): in a process of its own with the network closed,
with its files kept in a scratch folder and what it does to the warehouse rolled back. A script
that stops there goes back to the model with the class of the error, twice at most. The user then
sees what the export would make, file by file with the first rows, and what it would send. The
script itself is not shown here: it is an ordinary file in the engineer view. They change the
export in words or save it. Only then is the file written and run for real, and its page
opens with the file on its way down. How often it is made is chosen there; the step ``schedule`` is for
conversations that were on it already.

The model is given names only: tables, columns, the names of the stored keys. A key the script
needs is asked for in a form and goes straight to the project's secrets.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
from pathlib import Path

from havn.engine import exports
from havn.engine.wizard import jobs
from havn.engine.wizard.flows import (
    Answer,
    Ctx,
    Flow,
    Go,
    State,
    WizardProblem,
    new_question,
    register_flow,
)
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")

ATTEMPTS = 3
#: When an export runs: after the sources have loaded at six.
SCHEDULES = (
    ("daily", "export.daily", "0 7 * * *"),
    ("weekly", "export.weekly", "0 7 * * 1"),
    ("monthly", "export.monthly", "0 7 1 * *"),
    ("manual", "schedule.manual", None),
)
_SECRET = re.compile(r"[A-Z][A-Z0-9_]{1,59}")
_PRAGMA = "# @havn: isolate=true"


def job_name(name: str) -> str:
    return f"export-{name.replace('_', '-')}"


# ---------------------------------------------------------------------------
# describe
# ---------------------------------------------------------------------------


def _tables(ctx: Ctx, text: str) -> list[dict]:
    columns = new_question._workspace(ctx)
    known = new_question._sources(ctx, columns)
    new_question._remember_names(ctx, columns, None)
    raw = [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
           for t in sorted(columns)]
    made = new_question._model_columns(ctx, text)
    ctx.data["idents"] = sorted(set(ctx.data.get("idents") or []) | {m["table"] for m in made}
                                | {c for m in made for c in m["columns"]})
    return made + raw


def _describe_step(ctx: Ctx) -> dict:
    if not new_question._workspace(ctx) and not new_question._model_columns(ctx, ""):
        return make_step(
            "describe", "message", ctx.t("export.describe"), props={"tone": "info", "text": ctx.t("export.nothing")},
            actions=[action("connect", ctx.t("goal.connect"), "primary"),
                     action("home", ctx.t("action.home"), "quiet", href="/simple")])
    return make_step(
        "describe", "choice", ctx.t("export.describe"),
        body=ctx.t("export.describe_body"),
        props={"options": [], "multiple": False, "selected": [], "text": ctx.data.get("typed")},
        actions=[action("list", ctx.t("export.all"), "quiet", href="/simple/exports"),
                 action("continue", ctx.t("export.write"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("export.describe_placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _describe_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "connect":
        return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale))
    if not (answer.text or "").strip():
        return Go("describe", error=ctx.t("export.say_what"))
    ctx.data.clear()
    ctx.data["typed"] = answer.text.strip()
    return Go("writing")


def _begin(ctx: Ctx, name: str) -> str:
    """A session about an export that exists: its script is what gets changed."""
    from havn.textio import read_project_text

    path = exports.script_path(ctx.rt.project_dir, name)
    if not path.is_file():
        raise KeyError(name)
    source = read_project_text(path)
    told = exports.about(source)
    ctx.data.update({"name": name, "existing": True, "script": source, "was": source,
                     "title": told["title"] or name.replace("_", " ").capitalize(), "summary": told["description"]})
    return "change"


def _change_step(ctx: Ctx) -> dict:
    return make_step(
        "change", "choice", ctx.t("export.change_title", title=ctx.data["title"]),
        body=ctx.data.get("summary") or None,
        props={"options": [], "multiple": False, "selected": [], "text": ctx.data.get("change")},
        actions=[action("back", ctx.t("export.all"), "quiet", href="/simple/exports"),
                 action("continue", ctx.t("export.rewrite"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("export.change_placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _change_handle(ctx: Ctx, answer: Answer) -> Go:
    if not (answer.text or "").strip():
        return Go("change", error=ctx.t("export.say_change"))
    ctx.data["change"] = answer.text.strip()
    return Go("writing")


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------


def _writing_step(ctx: Ctx) -> dict:
    return make_step("writing", "progress", ctx.t("export.writing"), props={"tasks": []})


def _stored_secrets(ctx: Ctx) -> list[str]:
    from havn.engine.secrets import list_secrets

    return sorted(s["key"] for s in list_secrets(ctx.rt.project_dir))


def _libraries() -> list[str]:
    """What an export may import besides the standard library, on this machine."""
    from importlib.util import find_spec

    return [name for name in ("matplotlib", "reportlab", "openpyxl", "PIL", "pandas", "requests") if find_spec(name)]


def _free_name(ctx: Ctx, wanted: str) -> str:
    """``wanted`` as a file name nothing else in ``export/`` has."""
    base = re.sub(r"[^a-z0-9_]+", "_", wanted.lower()).strip("_")[:50]
    if not base or not base[0].isalpha():
        base = f"export_{base}".strip("_")
    name, n = base, 2
    while exports.script_path(ctx.rt.project_dir, name).exists():
        name, n = f"{base}_{n}", n + 1
    return name


def _checked(ctx: Ctx, raw: dict) -> str | None:
    """Take the model's script into ``ctx.data``. Returns what is wrong with it, for the model, or None."""
    script = str(raw.get("script") or "").strip() + "\n"
    try:
        exports.check_script(script)
    except exports.ExportError as e:
        return str(e)
    if _PRAGMA not in script:
        return f'The line "{_PRAGMA}" is missing after the docstring'
    asked = [s for s in raw.get("secrets") or [] if isinstance(s, dict) and _SECRET.fullmatch(str(s.get("name") or ""))]
    if len(asked) != len(raw.get("secrets") or []):
        return 'A name in "secrets" is not capitals, digits and underscores'
    if not ctx.data.get("existing") and not ctx.data.get("name"):
        ctx.data["name"] = _free_name(ctx, str(raw.get("name") or raw.get("title") or "export"))
    stored = set(_stored_secrets(ctx))
    ctx.data.update({
        "script": script,
        "title": " ".join(str(raw.get("title") or "").split())[:120] or ctx.data.get("title") or ctx.t("export.untitled"),
        "summary": " ".join(str(raw.get("summary") or "").split())[:600],
        "secrets": [{"name": s["name"], "label": " ".join(str(s.get("label") or s["name"]).split())[:120]}
                    for s in asked if s["name"] not in stored],
    })
    return None


def _writing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.wizard import prompts
    from havn.engine.wizard.llm import CapReached

    back = "change" if ctx.data.get("existing") and not ctx.data.get("shown") else "preview" if ctx.data.get("shown") else "describe"
    text = " ".join(x for x in (ctx.data.get("typed"), *(ctx.data.get("answers") or [])) if x)
    payload: dict = {
        "text": text or ctx.data.get("title") or "",
        "locale": ctx.locale,
        "today": _dt.date.today().isoformat(),
        "tables": _tables(ctx, " ".join([text, str(ctx.data.get("change") or "")])),
        "secrets": _stored_secrets(ctx),
        "libraries": _libraries(),
    }
    if ctx.data.get("change"):
        payload.update({"script": ctx.data["script"], "change": ctx.data["change"]})
    failed: dict | None = None
    for attempt in range(ATTEMPTS):
        handle.check()
        handle.task("write", "running")
        handle.task("try", "waiting")
        if failed:
            payload.update({"script": ctx.data.get("tried") or ctx.data.get("script") or "", "failed": failed})
        try:
            raw = new_question._call(ctx, "write_export", prompts.WRITE_EXPORT, payload, prompts.WRITE_EXPORT_SCHEMA, "builder")
        except WizardProblem as e:
            ctx.data["notice"] = ctx.t("report.cap" if isinstance(e, CapReached) else "export.no_model")
            return back
        if raw.get("question") and not str(raw.get("script") or "").strip():
            ctx.data["pending_question"] = " ".join(str(raw["question"]).split())
            return "clarify"
        ctx.data["tried"] = str(raw.get("script") or "")
        if wrong := _checked(ctx, raw):
            failed = {"error": wrong, "output": ""}
            handle.task("write", "failed")
            continue
        handle.task("write", "done")
        handle.task("try", "running")
        shown = _preview(ctx)
        if shown["ok"]:
            handle.task("try", "done")
            ctx.data.update({"shown": shown, "change": None, "failed": None})
            return "preview"
        handle.task("try", "failed")
        failed = {"error": new_question._scrub(ctx, shown["error"]), "output": new_question._scrub(ctx, shown["output"][-1500:])}
        logger.info("An export written for the wizard stopped in its preview (attempt %d)", attempt + 1)
    raise WizardProblem(ctx.t("export.would_not_run", error=(failed or {}).get("error") or ""))


def _preview(ctx: Ctx) -> dict:
    path = exports.script_path(ctx.rt.project_dir, ctx.data["name"])
    with ctx.rt.write_cursor() as cur:
        return exports.preview(cur, path, ctx.data["script"], run_as=ctx.user, project_dir=ctx.rt.project_dir)


def _clarify_step(ctx: Ctx) -> dict:
    return make_step(
        "clarify", "choice", ctx.data.get("pending_question") or ctx.t("export.describe"),
        props={"options": [], "multiple": False, "selected": []},
        actions=[action("home", ctx.t("action.cancel"), "quiet", href="/simple/exports"),
                 action("continue", ctx.t("action.continue"), "primary")],
        free_text={"enabled": True, "placeholder": None},
    )


def _clarify_handle(ctx: Ctx, answer: Answer) -> Go:
    if not (answer.text or "").strip():
        return Go("clarify", error=ctx.t("export.say_what"))
    ctx.data.setdefault("answers", []).append(f"{ctx.data.get('pending_question')} {answer.text.strip()}")
    return Go("writing")


# ---------------------------------------------------------------------------
# preview
# ---------------------------------------------------------------------------


def shown_children(locale: str, shown: dict, export: str, *, trial: bool = False) -> list[dict]:
    """What a preview found, as it stands on a page: each file by name with its first rows, then what would be sent.

    A file in the export's own folder goes by its name alone, one somewhere else by where it is.
    """
    from havn.engine.wizard.copy import t

    out: list[dict] = []
    if not shown["files"]:
        out.append({"kind": "note", "tone": "warn", "value": t("export.no_files", locale)})
    for f in shown["files"]:
        name = f["name"].removeprefix(f"output/{export}/")
        if "columns" in f:
            more = f["row_count"] - len(f["rows"])
            caption = t("export.rows", locale, n=f["row_count"])
            if f.get("above"):
                caption = f"{'. '.join(line.rstrip('.') for line in f['above'])}. {caption}"
            if more > 0:
                caption += " " + t("export.first", locale, n=len(f["rows"]))
            out.append({"kind": "table", "title": name, "caption": caption, "columns": f["columns"], "rows": f["rows"]})
            for sheet in (f.get("sheets") or [])[1:]:
                out.append({"kind": "note", "tone": "info", "value": t("export.sheet", locale, name=sheet["name"], n=sheet["row_count"])})
        elif "view" in f:
            view = f["view"]
            out.append({"kind": "view", "title": name, "caption": _view_caption(locale, f), "view": view["kind"],
                        "token": view["token"], "file": view["file"], "pages": view.get("pages") or []})
        elif "text" in f:
            out.append({"kind": "code", "label": name, "value": f["text"]})
        else:
            out.append({"kind": "note", "tone": "info", "value": t("export.other_file", locale, name=name, size=_size(f["size"]))})
    said = [line for line in shown["output"].splitlines() if line.strip() and not line.startswith(("Traceback", "  File ", "    "))][-8:]
    if trial and said:
        # "Saved costs.xlsx" is not so yet: it is what the trial run wrote.
        said[0] = t("export.trial_said", locale, line=said[0])
    out += [{"kind": "note", "tone": "info", "value": line[:300]} for line in [*shown["notes"], *said]]
    return out


def _view_caption(locale: str, f: dict) -> str:
    from havn.engine.wizard.copy import t

    view = f["view"]
    if view["kind"] == "image":
        return t("export.picture", locale, size=_size(f["size"]))
    if view["kind"] == "page":
        return t("export.web_page", locale, size=_size(f["size"]))
    pages = f.get("page_count")
    said = t("export.pdf_plain", locale, size=_size(f["size"])) if not pages else (
        t("export.pdf_one", locale) if pages == 1 else t("export.pdf", locale, n=pages))
    if pages and view.get("pages") and pages > len(view["pages"]):
        said += " " + t("export.first_pages", locale, n=len(view["pages"]))
    return said


def _size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} kB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def _part_of(ctx: Ctx) -> str | None:
    """That the file holds only what the one who asks may see, where that is less than all of it."""
    from havn.engine.wizard import who_sees

    named = sorted(set(re.findall(r"(?<![\w.])[a-z_]\w*\.[a-z_]\w*(?![\w.(])", ctx.data["script"].lower())))
    counted = [f["row_count"] for f in ctx.data["shown"]["files"] if "row_count" in f]
    with ctx.rt.read_cursor() as cur:
        return who_sees.said(cur, ctx.rt.project_dir, {"models": named}, ctx.user, ctx.locale, bool(counted) and not any(counted))


def _preview_step(ctx: Ctx) -> dict:
    children: list[dict] = [{"kind": "text", "value": ctx.data.get("summary") or ctx.t("export.preview_lead")}]
    children += shown_children(ctx.locale, ctx.data["shown"], ctx.data["name"], trial=True)
    if part := _part_of(ctx):
        children.insert(1, {"kind": "note", "tone": "warn", "value": part})
    for s in ctx.data.get("secrets") or []:
        children.append({"kind": "note", "tone": "warn", "value": ctx.t("export.needs_key", label=s["label"])})
    children.append({"kind": "note", "tone": "success", "value": ctx.t("export.nothing_done")})
    return make_step(
        "preview", "compose", ctx.data["title"], props={"children": children[:30]},
        actions=[action("save", ctx.t("export.save_run"), "primary"),
                 action("change", ctx.t("export.change"), "secondary"),
                 action("home", ctx.t("action.cancel"), "quiet", href="/simple/exports")],
        free_text={"enabled": True, "placeholder": ctx.t("export.change_placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _preview_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "change":
        if not (answer.text or "").strip():
            return Go("preview", error=ctx.t("export.say_change"))
        ctx.data["change"] = answer.text.strip()
        return Go("writing")
    return Go("keys" if ctx.data.get("secrets") else "saving")


def _keys_step(ctx: Ctx) -> dict:
    return make_step(
        "keys", "form", ctx.t("export.keys"), body=ctx.t("export.keys_body"),
        props={"fields": [{"name": s["name"], "label": s["label"], "type": "secret", "required": True}
                          for s in ctx.data["secrets"]]},
        actions=[action("back", ctx.t("action.back"), "secondary"), action("save", ctx.t("export.save_run"), "primary")],
    )


def _keys_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.secrets import set_secret

    if answer.action == "back":
        return Go("preview")
    for name, value in (answer.values.get("fields") or {}).items():
        set_secret(ctx.rt.project_dir, name, value)
    ctx.data["secrets"] = []
    return Go("saving")


# ---------------------------------------------------------------------------
# saving
# ---------------------------------------------------------------------------


def _saving_step(ctx: Ctx) -> dict:
    return make_step("saving", "progress", ctx.data["title"], props={"tasks": []})


def _write_file(ctx: Ctx) -> None:
    try:
        with ctx.rt.write_cursor() as cur:
            exports.save_script(cur, ctx.rt.project_dir, ctx.data["name"], ctx.data["script"],
                                user=new_question._username(ctx), detail=f"wizard session {ctx.session.id}")
    except (OSError, exports.ExportError) as e:
        raise WizardProblem(ctx.t("export.not_saved", message=new_question._scrub(ctx, e))) from e


def _saving_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.runner import run_script
    from havn.engine.secrets import mask_output

    handle.task("save", "running")
    _write_file(ctx)
    ctx.data["saved"] = True
    handle.checkpoint(saved=True)
    handle.task("save", "done")
    handle.task("run", "running")
    path = exports.script_path(ctx.rt.project_dir, ctx.data["name"])
    with ctx.rt.write_cursor() as cur:
        result = run_script(cur, path, "export", force=True, run_as=ctx.user)
    ok = result.get("status") == "success"
    why = mask_output(str(result.get("error") or ""), ctx.rt.project_dir)[:400] if not ok else None
    handle.task("run", "done" if ok else "failed", why)
    ctx.data["ran"] = {"ok": ok, "error": why}
    return "export_done"


def _cron_now(ctx: Ctx) -> str | None:
    from havn.engine.orchestration import _find_job

    job = _find_job(ctx.rt.project_dir, job_name(ctx.data["name"]))
    if job is None:
        return None
    return next(iter(getattr(job, "schedules", None) or ([job.cron] if getattr(job, "cron", None) else [])), None)


def _schedule_step(ctx: Ctx) -> dict:
    cron = _cron_now(ctx)
    selected = next((sid for sid, _, c in SCHEDULES if c == cron), "manual")
    ran = ctx.data.get("ran") or {}
    return make_step(
        "schedule", "schedule", ctx.t("export.schedule"),
        body=None if ran.get("ok", True) else ctx.t("export.first_failed", error=ran.get("error") or ""),
        props={"options": [{"id": sid, "label": ctx.t(key)} for sid, key, _ in SCHEDULES], "selected": selected,
               "timezone": new_question.schedule_timezone(ctx.rt.config())},
        actions=[action("save", ctx.t("schedule.save"), "primary")],
    )


def put_on_schedule(project_dir: Path, name: str, cron: str | None, config) -> None:
    """A job that runs the export at ``cron``, or none."""
    from havn.engine.orchestration import delete_job, save_job

    if cron is None:
        delete_job(project_dir, job_name(name))
        return
    job = {"name": job_name(name), "targets": [f"export/{name}.py"], "resolve": "none", "schedules": [cron]}
    if new_question.workspace_timezone(config) is None:
        job["timezone"] = new_question.DEFAULT_TIMEZONE
    save_job(project_dir, job)


def _schedule_handle(ctx: Ctx, answer: Answer) -> Go:
    cron = next((c for sid, _, c in SCHEDULES if sid == answer.values["selected"]), None)
    put_on_schedule(ctx.rt.project_dir, ctx.data["name"], cron, ctx.rt.config())
    return Go("export_done")


def _done_step(ctx: Ctx) -> dict:
    ran = ctx.data.get("ran") or {}
    href = f"/simple/exports/{ctx.data['name']}"
    props = {"tone": "success", "text": ctx.t("export.done"), "forward": f"{href}?made=1"}
    if not ran.get("ok", True):
        props = {"tone": "problem", "text": ctx.t("export.done_failed"), "details": ran.get("error")}
    return make_step("export_done", "message", ctx.data["title"], props=props,
                     actions=[action("home", ctx.t("action.home"), "quiet", href="/simple"),
                              action("open", ctx.t("export.open"), "primary", href=href)])


def _abandon(ctx: Ctx) -> None:
    """Nothing is written before the user saves, and what they saved stays."""


FLOW = register_flow(Flow(
    kind="new_export",
    start="describe",
    total=3,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=new_question._identifiers,
    begin=_begin,
    abandon=_abandon,
    states={
        "describe": State("describe", _describe_step, _describe_handle, index=1),
        "change": State("change", _change_step, _change_handle, index=1),
        "writing": State("writing", _writing_step, job=_writing_job,
                         tasks=lambda ctx: [("write", "task.write_export"), ("try", "task.try_export")], index=2),
        "clarify": State("clarify", _clarify_step, _clarify_handle, index=2),
        "preview": State("preview", _preview_step, _preview_handle, index=2),
        "keys": State("keys", _keys_step, _keys_handle, index=3),
        "saving": State("saving", _saving_step, job=_saving_job,
                        tasks=lambda ctx: [("save", "task.save_export"), ("run", "task.run_export")], index=3),
        "schedule": State("schedule", _schedule_step, _schedule_handle, index=3),
        "export_done": State("export_done", _done_step, terminal=True),
    },
))
