"""The spreadsheet part of ``new_source``: upload → reading → preview, then the shared states.

Each spreadsheet is a connection of its own: one stored file, one ingest
script, one landing table and one bronze view with the same name. Uploading
again to the same one replaces its rows and nothing else.

The browser's file goes to a path the server makes from the session's id. The
name the file had is shown back to the user and never used for a path.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

from havn.engine.wizard import jobs, sessions
from havn.engine.wizard.disconnect import FILES_DIR
from havn.engine.wizard.flows import Answer, Conflict, Ctx, Go
from havn.engine.wizard.steps import FieldErrors, action, make_step

CONNECTOR = "spreadsheet"
UPLOADS_DIR = ".havn/wizard/uploads"
PREVIEW_ROWS = 8
HEADER_CHOICES = 10


def _sources():
    from havn.engine.wizard.flows import new_source

    return new_source


# ---------------------------------------------------------------------------
# The uploaded file
# ---------------------------------------------------------------------------


def upload_path(project_dir: Path, session_id: str) -> Path:
    if not sessions.valid_id(session_id):
        raise sessions.SessionNotFound(session_id)
    return Path(project_dir) / UPLOADS_DIR / session_id


def check_can_upload(rt, session_id: str, user: dict) -> None:
    """Raises unless ``user`` may answer this session and it is waiting for a file. Asked before the body is read."""
    from havn.engine.wizard import flows

    flow = flows.flow_for("new_source")
    s = flows.get(rt, session_id, user)
    if s.kind != flow.kind:
        raise Conflict(s)
    flows._check_permissions(flow, user, s.locale)
    if s.state != "upload" or s.finished:
        raise Conflict(s)


def attach(rt, session_id: str, user: dict, received: Path, filename: str) -> dict:
    """Make ``received`` the file of the session. Returns what the step shows: its name and size."""
    check_can_upload(rt, session_id, user)
    sweep(rt.project_dir)
    size = received.stat().st_size
    with sessions.lock_for(session_id):
        s = sessions.load(rt.project_dir, session_id)
        if s.state != "upload":
            raise Conflict(s)
        os.replace(received, upload_path(rt.project_dir, session_id))
        s.data["upload"] = {"name": _shown_name(filename), "size": size}
        s.data.pop("pick", None)
        sessions.save(rt.project_dir, s)
    return s.data["upload"]


def _shown_name(filename: str) -> str:
    plain = re.sub(r"[\x00-\x1f\x7f<>]", "", re.split(r"[\\/]", str(filename or ""))[-1]).strip()
    return plain[:200] or "file"


def sweep(project_dir: Path) -> None:
    """Delete uploads whose session is over or gone."""
    folder = Path(project_dir) / UPLOADS_DIR
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        if path.name == ".gitignore":
            continue
        try:
            if sessions.valid_id(path.name):
                if not sessions.load(project_dir, path.name).finished:
                    continue
            elif time.time() - path.stat().st_mtime < 3600:
                continue  # one that is being received
        except sessions.SessionNotFound:
            pass
        except (OSError, ValueError):
            continue
        path.unlink(missing_ok=True)


def drop_unfinished(ctx: Ctx) -> None:
    """Take back what a session that was cancelled had put in place."""
    project_dir = ctx.rt.project_dir
    if ctx.data.pop("upload", None):
        upload_path(project_dir, ctx.session.id).unlink(missing_ok=True)
    placed, name = ctx.data.pop("placed", None), ctx.data.get("connection")
    if not placed or not name:
        return
    new_source = _sources()
    entry = new_source.connections(project_dir).get(name)
    if entry and entry.get("file") == placed:
        return  # it was recorded, so it is the source's file now
    if entry is None:
        from havn.engine.connector import remove_connector

        remove_connector(project_dir, name)
    elif ctx.data.get("before"):
        from havn import yamlio

        before = ctx.data["before"]
        (project_dir / entry["script"]).write_text(before["script"], encoding="utf-8")
        with yamlio.edit_yaml(project_dir / "project.yml") as raw:
            for key in ("file", "sheet", "header"):
                if key in before["params"]:
                    yamlio.set_value(raw["connections"][name], key, before["params"][key])
                else:
                    raw["connections"][name].pop(key, None)
    ctx.rt.invalidate()
    (project_dir / FILES_DIR / Path(placed).name).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# upload
# ---------------------------------------------------------------------------


def upload_step(ctx: Ctx) -> dict:
    from havn.connectors.spreadsheet_reader import MAX_BYTES

    replacing, refused = ctx.data.get("replacing"), ctx.data.pop("refused", None)
    megabytes = MAX_BYTES // 1024 // 1024
    fields = [{"name": "file", "label": ctx.t("upload.file"), "type": "file", "required": True,
               "help": ctx.t("upload.file_help", megabytes=megabytes), "accept": ".csv,.xlsx,.xlsm,.txt,.tsv", "max_bytes": MAX_BYTES,
               "value": (ctx.data.get("upload") or {}).get("name") or ""}]
    actions = [action("continue", ctx.t("action.continue"), "primary")]
    if replacing:
        title, body = ctx.t("upload.title_again", source=ctx.data["label"]), ctx.t("upload.body_again")
        actions.append(action("sources", ctx.t("upload.keep"), "quiet", href="/simple/sources"))
    else:
        title, body = ctx.t("upload.title"), None
        fields.append({"name": "name", "label": ctx.t("upload.name"), "type": "text", "required": True,
                       "help": ctx.t("upload.name_help"), "value": ctx.data.get("label") or "", "from_file": "file"})
        actions.append(_sources()._back(ctx))
    return make_step("upload", "form", title, body=body, props={"fields": fields}, actions=actions,
                     error=ctx.t(f"sheet.{refused}", megabytes=megabytes) if refused else None)


def upload_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        return Go("choose_source")
    if not ctx.data.get("upload") or not upload_path(ctx.rt.project_dir, ctx.session.id).is_file():
        raise FieldErrors({"file": ctx.t("upload.missing")})
    if not ctx.data.get("replacing"):
        label = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(answer.values["fields"]["name"]))).strip()[:80]
        taken = [e.get("label") for e in _sources().connections(ctx.rt.project_dir).values()]
        if any(str(t).lower() == label.lower() for t in taken if t):
            raise FieldErrors({"name": ctx.t("upload.name_taken")})
        ctx.data["label"] = label
    return Go("reading")


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


def reading_step(ctx: Ctx) -> dict:
    return make_step("reading", "progress", ctx.t("reading.title"), props={"tasks": []})


def column_key(column: dict) -> str:
    """How a choice for a column is remembered: by its header, or by its place when it has none."""
    return column["header"] or f"#{column['at']}"


def reading_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.connectors import spreadsheet_reader as reader

    handle.task("read", "running")
    path = upload_path(ctx.rt.project_dir, ctx.session.id)
    pick = ctx.data.get("pick") or {}
    try:
        sheet = reader.read_sheet(path, pick.get("sheet"))
        header = pick["header"] if pick.get("header") is not None else reader.find_header(sheet)
        rows, total_left_out = reader.body(sheet, header)
        if not rows:
            raise reader.SheetError("no_rows", "no rows under the headers")
        # A file that replaces another is read the way the other one was confirmed.
        kinds = _entry(ctx).get("kinds") or {}
        columns = reader.find_columns(sheet, header, kinds, misfits=True)
    except FileNotFoundError:
        ctx.data.pop("upload", None)
        ctx.data["refused"] = "gone"
        return "upload"
    except reader.SheetError as e:
        ctx.data.pop("pick", None)
        ctx.data["refused"] = e.reason
        return "upload"
    handle.check()
    shown = [[_plain(reader.convert(r[c["at"]] if c["at"] < len(r) else None, c)) for c in columns]
             for r in rows[:PREVIEW_ROWS]]
    ctx.data["found"] = {
        "sheets": sheet.sheets, "sheet": sheet.sheet, "header": header, "columns": columns, "rows": shown,
        "row_count": len(rows), "total_left_out": total_left_out,
        "heads": [{"row": n, "text": ", ".join(reader.as_text(v) for v in r if v is not None)[:80]}
                  for n, r in zip(sheet.numbers[:HEADER_CHOICES], sheet.rows)],
        "missing": [k for k, v in kinds.items() if v != "skip" and k not in {column_key(c) for c in columns}],
    }
    handle.task("read", "done")
    return "preview"


def _plain(value: Any) -> Any:
    """A cell for the step's JSON."""
    from decimal import Decimal

    from havn.connectors.spreadsheet_reader import as_text

    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return None if value is None else as_text(value)[:200]


def _entry(ctx: Ctx) -> dict:
    """What is recorded about the spreadsheet a new file replaces."""
    if not ctx.data.get("replacing"):
        return {}
    return _sources().connections(ctx.rt.project_dir).get(ctx.data["connection"]) or {}


# ---------------------------------------------------------------------------
# preview
# ---------------------------------------------------------------------------


def _label(ctx: Ctx, column: dict) -> str:
    return column["header"] or ctx.t("preview.no_header", number=column["at"] + 1)


def preview_step(ctx: Ctx) -> dict:
    from havn.engine.wizard.copy import num

    found = ctx.data["found"]
    notes, blocked = [], False
    if found["missing"]:
        names = ", ".join(found["missing"][:10])
        blocked = _somebody_reads(ctx)
        notes.append({"tone": "problem" if blocked else "warn",
                      "text": ctx.t("preview.missing_used" if blocked else "preview.missing", columns=names)})
    if found["total_left_out"]:
        notes.append({"tone": "info", "text": ctx.t("preview.total_left_out")})
    props = {
        "columns": [{"name": _label(ctx, c), "type": c["sql"], "label": _label(ctx, c)} for c in found["columns"]],
        "rows": found["rows"], "row_count": found["row_count"], "truncated": False,
        "choices": [{"key": column_key(c), "label": _label(ctx, c), "kind": c["kind"], "misfits": c["misfits"]}
                    for c in found["columns"]],
        "kinds": [{"id": k, "label": ctx.t(f"preview.kind_{k}")} for k in ("text", "number", "date", "skip")],
        "header": {"value": str(found["header"]), "options": [
            *({"id": str(h["row"]), "label": ctx.t("preview.header_row", row=h["row"], text=h["text"])} for h in found["heads"]),
            {"id": "0", "label": ctx.t("preview.header_none")}]},
        "notes": notes,
    }
    if len(found["sheets"]) > 1:
        props["sheet"] = {"value": found["sheet"], "options": [{"id": s, "label": s} for s in found["sheets"]]}
    actions = [action("back", ctx.t("preview.other_file"), "quiet"), action("reread", ctx.t("preview.reread"), "secondary")]
    if not blocked:
        actions.append(action("load", ctx.t("preview.load"), "primary"))
    actions[0]["skip_values"] = True
    return make_step("preview", "table_preview", ctx.t("preview.title"),
                     body=ctx.t("preview.body", rows=num(found["row_count"], ctx.locale)), props=props, actions=actions)


def _somebody_reads(ctx: Ctx) -> bool:
    """Whether an answer or a model beyond the spreadsheet's own view is built on it."""
    from havn.engine.wizard import disconnect

    removal = disconnect.plan(ctx.rt.project_dir, ctx.rt.config(), ctx.data["connection"])
    own = {v.lower() for v in removal.entry.get("views") or []}
    return bool(removal.answers or removal.left or set(removal.relations) - own)


def preview_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        return Go("upload")
    if answer.action == "reread":
        sheet = answer.values.get("sheet")
        # Another sheet has its headers somewhere else.
        same = sheet == ctx.data["found"]["sheet"] or sheet is None
        ctx.data["pick"] = {"sheet": sheet, "header": int(answer.values["header"]) if same else None}
        return Go("reading")
    ctx.data["kinds"] = answer.values["kinds"]
    return Go("loading")


# ---------------------------------------------------------------------------
# Into the shared states: loading, preparing
# ---------------------------------------------------------------------------


def place(ctx: Ctx, handle: jobs.JobHandle) -> dict:
    """Move the file to where the ingest script finds it. Returns the connector's config."""
    from havn.connectors import spreadsheet_reader as reader
    from havn.connectors.spreadsheet import named

    project_dir, found = ctx.rt.project_dir, ctx.data["found"]
    if not ctx.data.get("replacing") and not ctx.data.get("placed"):
        ctx.data["connection"] = _free_name(ctx, ctx.data["label"])
    name = ctx.data["connection"]
    if not ctx.data.get("placed"):
        source = upload_path(project_dir, ctx.session.id)
        with open(source, "rb") as f:
            suffix = "xlsx" if f.read(4) == b"PK\x03\x04" else "csv"
        placed = f"{FILES_DIR}/{name}_{secrets.token_hex(4)}.{suffix}"
        entry = _entry(ctx)
        if entry:
            script = project_dir / entry["script"]
            params = _raw_connection(project_dir, name)
            ctx.data["before"] = {"script": script.read_text(encoding="utf-8"),
                                  "params": {k: params[k] for k in ("file", "sheet", "header") if k in params}}
        sessions.private_dir(project_dir / FILES_DIR)
        # Saved before the move, so a restart in between leaves a file that is known about.
        handle.checkpoint(placed=placed, connection=name, before=ctx.data.get("before"))
        ctx.data["placed"] = placed
        os.replace(source, project_dir / placed)
        ctx.data.pop("upload", None)
    sheet = reader.read_sheet(project_dir / ctx.data["placed"], found["sheet"])
    columns = named([c for c in reader.find_columns(sheet, found["header"], ctx.data["kinds"]) if c["kind"] != "skip"])
    ctx.data["tables"] = [name]
    ctx.data["columns"] = {c["name"]: _label(ctx, c) for c in columns}
    return {"file": ctx.data["placed"], "sheet": found["sheet"], "header": found["header"], "columns": columns,
            "root": str(project_dir)}


def _raw_connection(project_dir: Path, name: str) -> dict:
    from havn.engine.wizard.disconnect import _raw_connections

    return dict(_raw_connections(project_dir).get(name) or {})


def _free_name(ctx: Ctx, label: str) -> str:
    """A connection, table and view name nothing in the project has."""
    from havn.connectors.spreadsheet_reader import identifier
    from havn.engine.transform.discovery import discover_all_models
    from havn.engine.wizard import warehouse

    config = ctx.rt.config()
    taken = {str(n).lower() for n in getattr(config, "connections", None) or {}}
    taken |= {m.name.lower() for m in discover_all_models(ctx.rt.project_dir, config)}
    with ctx.rt.read_cursor() as cur:
        if cur is not None:
            taken |= {t.lower() for schema in ("landing", "bronze") for t in warehouse.tables_in(cur, schema)}
    base = "sheet_" + identifier(label, "file")
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base}_{n}"
    return name


def record(ctx: Ctx, entry: dict) -> dict:
    """What the wizard remembers about this spreadsheet beside what every source has."""
    found, name = ctx.data["found"], ctx.data["connection"]
    return {**entry, "label": ctx.data["label"], "file": ctx.data["placed"], "views": [f"bronze.{name}"],
            "columns": ctx.data["columns"], "kinds": ctx.data["kinds"], "sheet": found["sheet"], "header": found["header"]}


def drop_old_file(project_dir: Path, before: dict, now: dict) -> None:
    old = str(before.get("file") or "")
    if old.startswith(f"{FILES_DIR}/") and old != now.get("file"):
        (project_dir / FILES_DIR / Path(old).name).unlink(missing_ok=True)


def view_file(ctx: Ctx) -> dict:
    """The bronze view: the landing table's columns, each described by its header in the file."""
    name, columns = ctx.data["connection"], ctx.data["columns"]
    lines = ["@config materialized=view, schema=bronze", f"@description {_one_line(ctx.data['label'])} (spreadsheet)",
             *(f"@col {c}: {_one_line(header)}" for c, header in columns.items()), "",
             "SELECT", ",\n".join(f"    {c}" for c in columns), f"FROM landing.{name}"]
    return {"path": f"transform/bronze/{name}.sql", "content": "\n".join(lines) + "\n"}


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def view_is_edited(ctx: Ctx, path: str) -> bool:
    """Whether someone changed the view by hand. It is theirs then, and a new file leaves it alone."""
    from havn.engine.wizard.disconnect import _wizard_texts, digest

    file = ctx.rt.project_dir / path
    return file.is_file() and digest(file.read_text(encoding="utf-8")) not in _wizard_texts(ctx.rt.project_dir).get(path, ())


def apply_view_visibility(cur, entry: dict, username: str) -> None:
    """The bronze view shows the model what its landing table does."""
    from havn.engine.ai.gate import get_visibility, set_visibility

    for view in entry.get("views") or []:
        schema, table = str(view).split(".", 1)
        set_visibility(cur, schema, table, get_visibility(cur, "landing", entry["tables"][0]), username)


# ---------------------------------------------------------------------------
# Join keys
# ---------------------------------------------------------------------------

_CUSTOMER = {"kunde", "kunder", "kundenavn", "firma", "firmanavn", "customer", "customername", "company", "companyname", "client", "clientname"}
_ORG_NUMBER = re.compile(r"(org|organisasjons|organisations?|organizations?)(nr|no|nummer|number)$")


def _join_key(header: str) -> str | None:
    from havn.connectors.spreadsheet_reader import words

    joined = "".join(words(header))
    if _ORG_NUMBER.search(joined):
        return "org_number"
    return "customer_name" if joined in _CUSTOMER else None


def matches(ctx: Ctx, cur, connection: str | None = None) -> list[dict]:
    """How many customers of each spreadsheet (or of ``connection``) the accounts know. Counts only, for the user.

    Plain code: the counts say something about the rows, so no model is told.
    """
    from havn.engine.wizard import warehouse

    if not warehouse.table_exists(cur, "bronze", "acc_customer"):
        return []
    out = []
    for name, entry in _sources().connections(ctx.rt.project_dir).items():
        if entry.get("connector") != CONNECTOR or (connection and name != connection):
            continue
        if not warehouse.table_exists(cur, "landing", name):
            continue
        for column, header in (entry.get("columns") or {}).items():
            key = _join_key(header)
            if not key:
                continue
            found, total = warehouse.match_counts(cur, ("landing", name, column), ("bronze", "acc_customer", key),
                                                  digits=key == "org_number")
            if total:
                out.append({"key": key, "sheet": entry.get("label") or name, "found": found, "total": total})
    return out


def match_text(ctx: Ctx) -> str:
    from havn.engine.wizard.copy import num

    return " ".join(ctx.t(f"match.{m['key']}", found=num(m["found"], ctx.locale), total=num(m["total"], ctx.locale), sheet=m["sheet"])
                    for m in ctx.data.get("matches") or [])

