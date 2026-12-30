"""The spreadsheet part of ``new_source``: upload → reading → (choose_sheets) → preview, then the shared states.

Each file is a connection of its own: one stored file and one ingest script,
with a landing table and a bronze view for each sheet that was chosen, or for
several with the same headers. Uploading again to the same one replaces its
rows and nothing else. What becomes a table is a *part*:
``{"sheets", "headers", "table", "label", "kinds", "columns", "sheet_column"}``.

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
from havn.engine.wizard.flows import Answer, Conflict, Ctx, Go, WizardProblem
from havn.engine.wizard.steps import FieldErrors, action, make_step

CONNECTOR = "spreadsheet"
UPLOADS_DIR = ".havn/wizard/uploads"
PREVIEW_ROWS = 8
HEADER_CHOICES = 10
COVER = "•••••"
_ELEVEN = re.compile(r"\d{6}[ .-]?\d{5}")
#: How many files are taken in one go.
MOST_FILES = 20
#: How many column names a line of text holds.
MAX_NAMES = 16


def _sources():
    from havn.engine.wizard.flows import new_source

    return new_source


class TooManyFiles(Exception):
    """More files at once than :data:`MOST_FILES`."""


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
    if not flow.allowed(Ctx(rt, s, user), None):
        raise flows.Forbidden(flows.t(flow.forbidden_key, s.locale))
    if s.state != "upload" or s.finished:
        raise Conflict(s)


def attach(rt, session_id: str, user: dict, received: Path, filename: str, *, more: bool = False) -> dict:
    """Make ``received`` the file of the session, or with ``more`` one that waits for its turn after it.

    Returns what the step shows: its name and size.
    """
    check_can_upload(rt, session_id, user)
    sweep(rt.project_dir)
    size = received.stat().st_size
    with sessions.lock_for(session_id):
        s = sessions.load(rt.project_dir, session_id)
        if s.state != "upload":
            raise Conflict(s)
        given = {"name": _shown_name(filename), "size": size}
        if more and s.data.get("upload") and not s.data.get("replacing") and not s.data.get("batch"):
            waiting = s.data.setdefault("waiting", [])
            if len(waiting) >= MOST_FILES - 1:
                raise TooManyFiles
            os.replace(received, _waiting_path(rt.project_dir, session_id, len(waiting)))
            waiting.append({**given, "at": len(waiting)})
        else:
            if not s.data.get("batch"):
                _drop_waiting(rt.project_dir, session_id, s.data)
            os.replace(received, upload_path(rt.project_dir, session_id))
            s.data["upload"], s.data["parts"] = given, None
        sessions.save(rt.project_dir, s)
    return given


def _waiting_path(project_dir: Path, session_id: str, at: int) -> Path:
    path = upload_path(project_dir, session_id)
    return path.with_name(f"{path.name}.{int(at)}")


def _drop_waiting(project_dir: Path, session_id: str, data: dict) -> None:
    for w in data.pop("waiting", None) or []:
        _waiting_path(project_dir, session_id, w["at"]).unlink(missing_ok=True)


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
            if sessions.valid_id(owner := path.name.split(".")[0]):
                if not sessions.load(project_dir, owner).finished:
                    continue
            elif time.time() - path.stat().st_mtime < 3600:
                continue  # one that is being received
        except sessions.SessionNotFound:
            pass
        except (OSError, ValueError):
            continue
        path.unlink(missing_ok=True)


def drop_unfinished(ctx: Ctx) -> None:
    """Take back the file of a session that was cancelled."""
    project_dir = ctx.rt.project_dir
    _drop_waiting(project_dir, ctx.session.id, ctx.data)
    if ctx.data.pop("upload", None):
        upload_path(project_dir, ctx.session.id).unlink(missing_ok=True)
    placed, name = ctx.data.pop("placed", None), ctx.data.get("connection")
    if not placed or (_sources().connections(project_dir).get(name) or {}).get("file") == placed:
        return  # it was recorded, so it is the source's file now
    (project_dir / FILES_DIR / Path(placed).name).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# upload
# ---------------------------------------------------------------------------


def upload_step(ctx: Ctx) -> dict:
    from havn.connectors.spreadsheet_reader import MAX_BYTES

    replacing, refused, batch = ctx.data.get("replacing"), ctx.data.pop("refused", None), ctx.data.get("batch")
    megabytes = MAX_BYTES // 1024 // 1024
    fields = [{"name": "file", "label": ctx.t("upload.file"), "type": "file", "required": True,
               "help": ctx.t("upload.file_help", megabytes=megabytes), "accept": ".csv,.xlsx,.xlsm,.txt,.tsv", "max_bytes": MAX_BYTES,
               "value": (ctx.data.get("upload") or {}).get("name") or "",
               **({} if replacing or batch else {"multiple": True, "more": [w["name"] for w in ctx.data.get("waiting") or []]})}]
    actions = [action("continue", ctx.t("action.continue"), "primary")]
    if replacing:
        title, body = ctx.t("upload.title_again", source=ctx.data["label"]), ctx.t("upload.body_again")
        actions.append(action("sources", ctx.t("upload.keep"), "quiet", href="/simple/sources"))
    else:
        title, body = in_turn(ctx, ctx.t("upload.title")), None
        fields.append({"name": "name", "label": ctx.t("upload.name"), "type": "text", "required": True,
                       "help": ctx.t("upload.name_help"), "value": ctx.data.get("label") or "", "from_file": "file"})
        if batch:
            actions.append({**action("skip", ctx.t("upload.skip"), "quiet"), "skip_values": True})
        else:
            actions.append(_sources()._back(ctx))
    return make_step("upload", "form", title, body=body, props={"fields": fields}, actions=actions,
                     error=ctx.t(f"sheet.{refused}", megabytes=megabytes) if refused else None)


def upload_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        return Go("choose_source")
    if answer.action == "skip":
        ctx.data["batch"]["skipped"].append(ctx.data["label"])
        if next_file(ctx):
            return Go("reading")
        return Go("source_done" if ctx.data["batch"]["done"] else "cancelled")
    if not ctx.data.get("upload") or not upload_path(ctx.rt.project_dir, ctx.session.id).is_file():
        raise FieldErrors({"file": ctx.t("upload.missing")})
    if not ctx.data.get("replacing"):
        label = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(answer.values["fields"]["name"]))).strip()[:80]
        taken = [e.get("label") for e in _sources().connections(ctx.rt.project_dir).values()]
        if any(str(t).lower() == label.lower() for t in taken if t):
            raise FieldErrors({"name": ctx.t("upload.name_taken")})
        ctx.data["label"] = label
        if (waiting := ctx.data.get("waiting")) and not ctx.data.get("batch"):
            names = {str(t).lower() for t in taken if t} | {label.lower()}
            for w in waiting:
                w["label"] = plain = re.sub(r"[_\s]+", " ", Path(w["name"]).stem).strip()[:70] or label
                w["label"] = plain = plain[0].upper() + plain[1:]
                n = 1
                while w["label"].lower() in names:
                    n += 1
                    w["label"] = f"{plain} {n}"
                names.add(w["label"].lower())
            ctx.data["batch"] = {"at": 1, "of": len(waiting) + 1, "done": [], "skipped": []}
    return Go("reading")


def in_turn(ctx: Ctx, title: str) -> str:
    """``title`` with which of several files the step is about."""
    batch = ctx.data.get("batch")
    return ctx.t("upload.in_turn", at=batch["at"], of=batch["of"], label=ctx.data["label"], title=title) if batch else title


def next_file(ctx: Ctx) -> bool:
    """Makes the next of several files the one the session is about. False when there is none left."""
    waiting = ctx.data.get("waiting") or []
    if not waiting:
        return False
    first, rest = waiting[0], waiting[1:]
    path = _waiting_path(ctx.rt.project_dir, ctx.session.id, first["at"])
    if path.is_file():
        os.replace(path, upload_path(ctx.rt.project_dir, ctx.session.id))
    batch = ctx.data["batch"]
    kept = {k: ctx.data[k] for k in ("source", "mine") if k in ctx.data}
    ctx.data.clear()
    ctx.data.update({**kept, "batch": {**batch, "at": batch["at"] + 1}, "waiting": rest, "label": first["label"],
                     "upload": {"name": first["name"], "size": first["size"]}})
    return True


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


def reading_step(ctx: Ctx) -> dict:
    return make_step("reading", "progress", ctx.t("reading.title"), props={"tasks": []})


def column_key(column: dict) -> str:
    """How a choice for a column is remembered: by its header, or by its place when it has none."""
    return column["header"] or f"#{column['at']}"


def _file(ctx: Ctx) -> Path:
    """The file the session is about: the one uploaded, or the one the source has."""
    placed = ctx.data.get("placed") or (_entry(ctx).get("file") if ctx.data.get("same_file") else None)
    return ctx.rt.project_dir / placed if placed else upload_path(ctx.rt.project_dir, ctx.session.id)


def reading_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.connectors import spreadsheet_reader as reader

    handle.task("read", "running")
    refused = "upload" if not ctx.data.get("same_file") else None
    try:
        if ctx.data.get("parts") is None:
            ctx.data["book"], ctx.data["left_out"] = _book(_file(ctx))
            if not ctx.data["book"]:
                raise reader.SheetError("no_rows", "no rows under the headers")
            if len(ctx.data["book"]) > 1:
                handle.task("read", "done")
                return "choose_sheets"
            ctx.data["parts"], ctx.data["at"] = _parts(ctx, [ctx.data["book"][0]["sheet"]], False), 0
        ctx.data["found"] = _read_part(ctx, ctx.data["parts"][ctx.data["at"]])
    except FileNotFoundError:
        ctx.data.pop("upload", None)
        ctx.data["refused"] = "gone"
        ctx.data.pop("same_file", None)
        return "upload"
    except reader.SheetError as e:
        ctx.data["parts"] = None
        if refused is None:
            raise WizardProblem(ctx.t(f"sheet.{e.reason}", megabytes=reader.MAX_BYTES // 1024 // 1024))
        ctx.data["refused"] = e.reason
        return refused
    handle.check()
    handle.task("read", "done")
    return "preview"


def _book(path: Path) -> tuple[list[dict], list[str]]:
    """``{"sheet", "header", "rows", "columns"}`` for each sheet with a table in it, and the names of the others."""
    from havn.connectors import spreadsheet_reader as reader

    sheets = reader.read_sheets(path)
    found, names = [], sheets[0].sheets
    for sheet in sheets:
        header = reader.find_header(sheet)
        rows, _ = reader.body(sheet, header)
        if rows:
            columns = reader.find_columns(sheet, header)
            found.append({"sheet": sheet.sheet, "header": header, "rows": len(rows), "left_out": _left_out(sheet, header),
                          "columns": [c["header"] for c in columns], "found": [[c["at"], c["found"]] for c in columns]})
    there = {b["sheet"] for b in found}
    return found, [n for n in names if n not in there]


def _left_out(sheet, header: int) -> dict:
    """What of a sheet does not become rows: lines over the headers, empty rows, and a line of totals."""
    from havn.connectors import spreadsheet_reader as reader

    return {**reader.left_out(sheet, header), "totals": sheet.totals + int(reader.body(sheet, header)[1])}


def _left_out_text(ctx: Ctx, counts: dict | None) -> str:
    """``Utelatt: 1 tittellinje, 7 tomme rader og 1 sumrad.`` Empty when every row came along."""
    said = [ctx.t(f"left_out.{k}", count=counts[k]) for k in ("above", "empty", "totals") if (counts or {}).get(k)]
    if not said:
        return ""
    return " " + ctx.t("left_out.text", what=f" {ctx.t('left_out.and')} ".join([", ".join(said[:-1]), said[-1]] if said[:-1] else said))


def _sheet_of(ctx: Ctx, part: dict):
    """The rows of a part as one sheet, and the number of its header row."""
    from havn.connectors import spreadsheet_reader as reader

    sheets = [reader.read_sheet(_file(ctx), name) for name in part["sheets"]]
    if len(sheets) == 1:
        return sheets[0], part["headers"][0]
    return reader.joined(sheets, part["headers"]), 1


def _read_part(ctx: Ctx, part: dict) -> dict:
    """What the preview shows of a part."""
    from havn.connectors import spreadsheet_reader as reader

    sheet, header = _sheet_of(ctx, part)
    rows, _ = reader.body(sheet, header)
    if not rows:
        raise reader.SheetError("no_rows", "no rows under the headers")
    columns, private = _columns(ctx, part, sheet, header, misfits=True)
    for c in columns:
        c.update(reader.remarks(sheet, header, c))
        if column_key(c) in private:
            # What is covered in the table is not written out beside it either.
            c["unread"] = {k: [{**u, "text": None} for u in v] for k, v in c["unread"].items()}
    shown = [[_plain(reader.convert(r[c["at"]] if c["at"] < len(r) else None, c)) for c in columns]
             for r in rows[:PREVIEW_ROWS]]
    # A file that replaces another is read the way the other one was confirmed.
    before = next((p for p in parts_of(_entry(ctx)) if p["table"] == part["table"]), {}).get("kinds") or {}
    return {
        "header": header, "columns": columns, "rows": shown, "row_count": len(rows),
        "private": private, "left_out": _left_out_of(ctx, part, sheet, header),
        "merged": sheet.merged, "merged_numbers": sheet.merged_numbers,
        "heads": [{"row": n, "text": _line(r, {c["at"] for c in columns if column_key(c) in private} if n > header else set())}
                  for n, r in zip(sheet.numbers[:HEADER_CHOICES], sheet.rows)],
        "missing": [k for k, v in before.items() if v != "skip" and k not in {column_key(c) for c in columns}],
    }


def _line(row: list, covered: set[int]) -> str:
    """A row of the file as a choice of header row, with what the preview covers covered here too."""
    from havn.connectors import spreadsheet_reader as reader

    texts = [COVER if at in covered else reader.as_text(v) for at, v in enumerate(row) if v is not None]
    return ", ".join(COVER if _ELEVEN.fullmatch(t) else t for t in texts)[:80]


def _left_out_of(ctx: Ctx, part: dict, sheet, header: int) -> dict:
    """:func:`_left_out` of a part, of every sheet in it when they are several."""
    if len(part["sheets"]) == 1:
        return _left_out(sheet, header)
    counts = [b.get("left_out") or {} for b in ctx.data.get("book") or [] if b["sheet"] in part["sheets"]]
    return {k: sum(c.get(k, 0) for c in counts) for k in ("above", "empty", "totals")}


def _columns(ctx: Ctx, part: dict, sheet, header: int, *, misfits: bool = False) -> tuple[list[dict], dict[str, str]]:
    """The columns of a part, and the private ones among them with the reason, by :func:`column_key`.

    Private is what neither the language model nor people see unless somebody says so. Numbers that say who a person is
    are left out until somebody asks for them.
    """
    from havn.connectors import spreadsheet_reader as reader
    from havn.connectors.spreadsheet import named
    from havn.engine.ai.gate import birth_numbers

    kinds = part.get("kinds") or {}
    columns = reader.find_columns(sheet, header, kinds, misfits=misfits)
    rows, _ = reader.body(sheet, header)
    for c in columns:
        c["birth"] = birth_numbers(c["header"] or "", [reader.as_text(r[c["at"]]) for r in rows[:500] if c["at"] < len(r) and r[c["at"]] is not None])
        if c["birth"] and column_key(c) not in kinds:
            c.update(kind="skip", sql="VARCHAR", style=None)
    names = {c["name"]: column_key(c) for c in named(columns)}
    told = ctx.data.setdefault("told", {})
    told["\n".join(str(s) for s in part["sheets"])] = _detected(part["table"] or _table_word(ctx, part), named(columns), rows)
    return columns, _private_among(told, "\n".join(str(s) for s in part["sheets"]), names)


def _table_word(ctx: Ctx, part: dict) -> str:
    from havn.connectors.spreadsheet_reader import identifier

    return identifier(f"{ctx.data.get('label') or ''} {part['sheets'][0] or ''}", "file")


def _detected(table: str, columns: list[dict], rows: list) -> dict:
    """What the detectors that read a loaded table say of these rows, before anything is loaded."""
    from havn.connectors import spreadsheet_reader as reader
    from havn.engine.ai.gate import DETECT_VALUES, detect_columns
    from havn.engine.wizard import warehouse

    texts = [{**c, "kind": "text", "sql": "VARCHAR"} if c["kind"] == "skip" else c for c in columns]
    with warehouse.aside(table, texts) as db:
        reader.insert(db, f'main."{table}"', texts,
                      [[reader.convert(r[c["at"]] if c["at"] < len(r) else None, c) for c in texts] for r in rows[:DETECT_VALUES]])
        return {"table": table, "columns": detect_columns(db, "main", table)}


def _private_among(told: dict, which: str, names: dict[str, str]) -> dict[str, str]:
    from havn.engine.ai.gate import people_may_see, treated_alike

    found = {k: [dict(c) for c in v["columns"]] for k, v in told.items()}
    treated_alike(found)
    reasons = {c["column"]: c["reason"] for c in found[which] if c["suggested"] == "hide"}
    people = people_may_see(told[which]["table"], [c["column"] for c in found[which]], reasons)
    return {names[c]: reason for c, reason in reasons.items() if c in names and c not in people}


# ---------------------------------------------------------------------------
# choose_sheets, and the parts a choice makes
# ---------------------------------------------------------------------------


def parts_of(entry: dict) -> list[dict]:
    """The recorded parts of a spreadsheet. Before a file could have several, the entry itself was the only one."""
    if entry.get("connector") != CONNECTOR:
        return []
    if entry.get("parts"):
        return entry["parts"]
    return [{"table": entry["tables"][0], "label": entry.get("label"), "columns": entry.get("columns") or {},
             "kinds": entry.get("kinds") or {}, "sheets": [entry.get("sheet")], "headers": [entry.get("header")]}]


def _alike(book: list[dict]) -> list[list[dict]]:
    """Groups of two or more sheets that hold the same list: the same headers, or nearly, over the same kinds of values."""
    groups: list[list[dict]] = []
    for b in book:
        if not b["header"] or not all(b["columns"]):
            continue
        mates = next((g for g in groups if _same_list(g[0], b)), None)
        if mates:
            mates.append(b)
        else:
            groups.append([b])
    return [g for g in groups if len(g) > 1]


def _same_list(one: dict, other: dict) -> bool:
    if one["columns"] == other["columns"]:
        return True
    if len(one["columns"]) < 2 or [f[0] for f in one.get("found") or []] != [f[0] for f in other.get("found") or [()]]:
        return False
    return all(_same_header(a, b) and x[1] == y[1] for a, b, x, y in zip(one["columns"], other["columns"], one["found"], other["found"]))


def _same_header(one: str, other: str) -> bool:
    """``Avdeling`` and ``Avd.``, ``Fravær`` and ``Fravær?``, ``Navn`` and ``Ansatt navn``."""
    from havn.connectors.spreadsheet_reader import words

    a, b = ([re.sub(r"nr$", "nummer", w) for w in words(h) if not w.isdigit()] for h in (one, other))
    if {w for w in words(one) if w.isdigit()} != {w for w in words(other) if w.isdigit()}:
        return False
    return a == b or any(len(min(x, y, key=len)) >= 3 and (x.startswith(y) or y.startswith(x)) for x in a for y in b)


def _differ(group: list[dict]) -> list[tuple[str, str]]:
    """The headers of a group that are not written the same on every sheet, each with another way it is written."""
    out = []
    for at, header in enumerate(group[0]["columns"]):
        other = next((b["columns"][at] for b in group[1:] if b["columns"][at] != header), None)
        if other:
            out.append((header, other))
    return out


def choose_sheets_step(ctx: Ctx) -> dict:
    from havn.engine.wizard.copy import num

    book, before = ctx.data["book"], parts_of(_entry(ctx))
    recorded = {s for p in before for s in p["sheets"]}
    names = [b["sheet"] for b in book]
    selected = [n for n in ctx.data.get("sheets") or [] if n in names] or [n for n in names if n in recorded] or names
    options = [{"id": b["sheet"], "label": b["sheet"],
                "description": ctx.t("choose_tables.rows", rows=num(b["rows"], ctx.locale)) + _left_out_text(ctx, b.get("left_out"))
                + " " + ctx.t("choose_sheets.columns", columns=_headers(ctx, b))} for b in book]
    props: dict = {"options": options, "multiple": True, "selected": selected, "min": 1}
    alike = _alike(book)
    if alike:
        together = ctx.data.get("together", any(len(p["sheets"]) > 1 for p in before) if before else True)
        sheets, differ = "; ".join(_few([b["sheet"] for b in g]) for g in alike), [d for g in alike for d in _differ(g)]
        written = "; ".join(f"{one} {ctx.t('left_out.and')} {other}" for one, other in differ[:3])
        props["toggle"] = {"name": "together", "label": ctx.t("choose_sheets.alike" if differ else "choose_sheets.together"),
                           "help": ctx.t("choose_sheets.alike_help", sheets=sheets, columns=written) if differ
                           else ctx.t("choose_sheets.together_help", sheets=sheets), "value": together}
    return make_step(
        "choose_sheets", "choice", in_turn(ctx, ctx.t("choose_sheets.title")),
        body=ctx.t("choose_sheets.left_out", sheets=", ".join(ctx.data["left_out"])) if ctx.data.get("left_out") else None,
        props=props, actions=[action("continue", ctx.t("action.continue"), "primary"), _sources()._back(ctx)])


def _headers(ctx: Ctx, b: dict) -> str:
    names = [c or ctx.t("preview.no_header", number=i + 1) for i, c in enumerate(b["columns"])]
    more = len(names) - MAX_NAMES
    return ", ".join(names[:MAX_NAMES]) + (" " + ctx.t("choose_sheets.more", count=more) if more > 0 else "")


def _few(names: list[str]) -> str:
    return ", ".join(names) if len(names) <= 4 else f"{names[0]}, {names[1]} … {names[-1]}"


def choose_sheets_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        ctx.data["parts"] = None
        return Go("cancelled" if ctx.data.get("same_file") else "upload")
    ctx.data["sheets"], ctx.data["together"] = answer.values["selected"], bool(answer.values.get("together"))
    ctx.data["parts"], ctx.data["at"] = _parts(ctx, ctx.data["sheets"], ctx.data["together"]), 0
    return Go("reading")


def _parts(ctx: Ctx, chosen: list[str], together: bool) -> list[dict]:
    """The tables the chosen sheets become. One that was there before keeps its table and its choices."""
    book = {b["sheet"]: b for b in ctx.data["book"]}
    ctx.data["told"] = {}
    groups: list[list[str]] = []
    alike = {b["sheet"]: i for i, g in enumerate(_alike(ctx.data["book"])) for b in g} if together else {}
    for name in [n for n in book if n in chosen]:
        mates = next((g for g in groups if name in alike and alike.get(g[0]) == alike[name]), None)
        if mates:
            mates.append(name)
        else:
            groups.append([name])
    parts = [{"sheets": g, "headers": [book[s]["header"] for s in g], "table": None, "kinds": {},
              "label": _few(g) if len(groups) > 1 else ctx.data["label"]} for g in groups]
    left = list(parts_of(_entry(ctx)))
    for part in parts:
        same = next((p for p in left if set(p["sheets"]) & set(part["sheets"]) and (len(p["sheets"]) > 1) == (len(part["sheets"]) > 1)), None)
        if same is None and len(parts) == len(parts_of(_entry(ctx))) == 1:
            same = left[0]  # next year's file, whose only sheet is called something else
        if same:
            left.remove(same)
            part.update(table=same["table"], kinds=dict(same.get("kinds") or {}), label=same.get("label") or part["label"],
                        sheet_column=same.get("sheet_column"))
    return parts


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

    found, parts, at = ctx.data["found"], ctx.data["parts"], ctx.data["at"]
    part, last = parts[at], at == len(parts) - 1
    notes, blocked = [], False
    if found["missing"]:
        names = ", ".join(found["missing"][:10])
        blocked = _somebody_reads(ctx, part["table"])
        notes.append({"tone": "problem" if blocked else "warn",
                      "text": ctx.t("preview.missing_used" if blocked else "preview.missing", columns=names)})
    if (found.get("left_out") or {}).get("totals"):
        notes.append({"tone": "info", "text": ctx.t("preview.total_left_out")})
    if found.get("merged"):
        notes.append({"tone": "info", "text": ctx.t("preview.merged", rows=found["merged"])})
    if found.get("merged_numbers"):
        notes.append({"tone": "info", "text": ctx.t("preview.merged_numbers", count=found["merged_numbers"])})
    if len(part["sheets"]) > 1:
        notes.append({"tone": "info", "text": ctx.t("preview.together", sheets=_few(part["sheets"]))})
    props = {
        "columns": [{"name": _label(ctx, c), "type": c["sql"], "label": _label(ctx, c),
                     **({"private": True} if column_key(c) in (found.get("private") or {}) else {})} for c in found["columns"]],
        "rows": found["rows"], "row_count": found["row_count"], "truncated": False,
        "choices": [{"key": column_key(c), "label": _label(ctx, c), "kind": c["kind"], "misfits": c["misfits"],
                     **{k: c[k] for k in ("birth", "filled", "unread", "ways", "hours", "without", "spellings") if c.get(k)}}
                    for c in found["columns"]],
        "kinds": [{"id": k, "label": ctx.t(f"preview.kind_{k}")} for k in ("text", "number", "date", "skip")],
        "notes": notes,
    }
    if len(part["sheets"]) == 1:
        props["header"] = {"value": str(found["header"]), "options": [
            *({"id": str(h["row"]), "label": ctx.t("preview.header_row", row=h["row"], text=h["text"])} for h in found["heads"]),
            {"id": "0", "label": ctx.t("preview.header_none")}]}
    alone = len(ctx.data["book"]) == 1
    actions = [{**action("back", ctx.t("preview.other_file" if alone and not ctx.data.get("same_file") else "action.back"), "quiet"), "skip_values": True}]
    if len(part["sheets"]) == 1:
        actions.append(action("reread", ctx.t("preview.reread"), "secondary"))
    if not blocked and not last:
        actions += [action("load", ctx.t("preview.load_rest"), "secondary"), action("next", ctx.t("preview.next"), "primary")]
    elif not blocked:
        actions.append(action("load", ctx.t("preview.load"), "primary"))
    title = in_turn(ctx, ctx.t("preview.title") if len(parts) == 1 else ctx.t("preview.title_one_of", label=part["label"], at=at + 1, total=len(parts)))
    return {**make_step("preview", "table_preview", title,
                        body=ctx.t("preview.found", rows=num(found["row_count"], ctx.locale)) + _left_out_text(ctx, found.get("left_out"))
                        + " " + ctx.t("preview.look"), props=props, actions=actions),
            "own_count": len(parts) > 1}


def _somebody_reads(ctx: Ctx, table: str) -> bool:
    """Whether an answer or a model beyond the table's own view is built on it."""
    from havn.engine.wizard import placing

    built, reads = placing.behind(ctx, placing.Change(connection=ctx.data["connection"], tables=[table]))
    return bool(reads or built - {f"bronze.{table}".lower()})


def preview_handle(ctx: Ctx, answer: Answer) -> Go:
    part = ctx.data["parts"][ctx.data["at"]]
    if answer.action == "back":
        if ctx.data["at"]:
            ctx.data["at"] -= 1
            return Go("reading")
        ctx.data["parts"] = None
        if len(ctx.data["book"]) > 1:
            return Go("choose_sheets")
        return Go("cancelled" if ctx.data.get("same_file") else "upload")
    if answer.action == "reread":
        part["headers"] = [int(answer.values["header"])]
        return Go("reading")
    part["kinds"] = answer.values["kinds"]
    if answer.action == "next":
        ctx.data["at"] += 1
        return Go("reading")
    return Go("loading")


# ---------------------------------------------------------------------------
# Into the shared states: loading, preparing
# ---------------------------------------------------------------------------


def place(ctx: Ctx, handle: jobs.JobHandle) -> dict:
    """Move the file to where the ingest script finds it, and settle the tables. Returns the connector's config."""
    from havn.connectors import spreadsheet_reader as reader
    from havn.connectors.spreadsheet import named

    project_dir = ctx.rt.project_dir
    if not ctx.data.get("connection"):
        ctx.data["connection"] = free_name(ctx, ctx.data["label"], "sheet_")
    name = ctx.data["connection"]
    if ctx.data.get("same_file"):
        ctx.data["file"] = _entry(ctx)["file"]
    elif not ctx.data.get("placed"):
        source = upload_path(project_dir, ctx.session.id)
        with open(source, "rb") as f:
            suffix = "xlsx" if f.read(4) == b"PK\x03\x04" else "csv"
        placed = f"{FILES_DIR}/{name}_{secrets.token_hex(4)}.{suffix}"
        sessions.private_dir(project_dir / FILES_DIR)
        # Saved before the move, so a restart in between leaves a file that is known about.
        handle.checkpoint(placed=placed, connection=name)
        ctx.data["placed"] = ctx.data["file"] = placed
        os.replace(source, project_dir / placed)
        ctx.data.pop("upload", None)
    parts = ctx.data["parts"]
    for part in parts:
        if not part["table"]:
            taken = {p["table"] for p in parts}
            first = len(parts) == 1 and not ctx.data.get("replacing")
            part["table"] = name if first else free_name(ctx, part["sheets"][0], f"{name[:60]}_", taken)
        sheet, header = _sheet_of(ctx, part)
        every, _ = _columns(ctx, part, sheet, header)
        columns = _also(ctx, part, named([c for c in every if c["kind"] != "skip"]))
        part["found"] = columns
        part["columns"] = {c["name"]: _label(ctx, c) for c in columns}
        if len(part["sheets"]) > 1:
            words = ctx.t("choose_sheets.column")
            column = part.get("sheet_column") or reader.identifier(words, "sheet")
            while column in {c["name"] for c in columns}:
                column += "_2"
            part["sheet_column"], part["columns"][column] = column, words
        else:
            part["sheet_column"] = None
        # A column nobody was asked about is remembered too, so that a file without it is noticed.
        part["kinds"] = {**{column_key(c): c["kind"] for c in every}, **part["kinds"]}
    ctx.data["tables"] = [p["table"] for p in parts]
    # The rows of the preview are not kept with the session once the file is in.
    ctx.data.pop("found", None)
    return config(ctx)


def _also(ctx: Ctx, part: dict, columns: list[dict]) -> list[dict]:
    """``columns`` with what each is called on the other sheets of the part, where that is something else."""
    sheets = [b for b in ctx.data.get("book") or [] if b["sheet"] in part["sheets"]]
    if len(sheets) > 1:
        for c in columns:
            at = [f[0] for f in sheets[0].get("found") or []].index(c["at"]) if c["header"] and sheets[0].get("found") else None
            also = list(dict.fromkeys(b["columns"][at] for b in sheets[1:] if b["columns"][at] != c["header"])) if at is not None else []
            if also:
                c["also"] = also
    return columns


def config(ctx: Ctx) -> dict:
    """What the connector is set up with, once :func:`place` has settled it."""
    parts = ctx.data["parts"]
    return {"file": ctx.data["file"], "sheet": parts[0]["sheets"][0], "header": parts[0]["headers"][0], "root": str(ctx.rt.project_dir),
            "parts": [{"table": p["table"], "sheets": list(zip(p["sheets"], p["headers"])), "columns": p["found"],
                       "sheet_column": p["sheet_column"]} for p in parts]}


def _raw_connection(project_dir: Path, name: str) -> dict:
    from havn.engine.wizard.disconnect import _raw_connections

    return dict(_raw_connections(project_dir).get(name) or {})


def free_name(ctx: Ctx, label: str, prefix: str = "", also: set | None = None) -> str:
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
    taken |= {str(t).lower() for t in also or ()}
    base = prefix + identifier(label, "file")
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base}_{n}"
    return name


def record(ctx: Ctx, entry: dict) -> dict:
    """What the wizard remembers about this spreadsheet beside what every source has."""
    before = _sources().connections(ctx.rt.project_dir).get(ctx.data["connection"]) or {}
    owner = before.get("added_by") if ctx.data.get("replacing") else str(ctx.user.get("username") or "")
    if owner:
        entry = {**entry, "added_by": owner}
    keep = ("table", "label", "sheets", "headers", "sheet_column", "columns", "kinds")
    return {**entry, "label": ctx.data["label"], "file": ctx.data["file"],
            "views": [f"bronze.{p['table']}" for p in ctx.data["parts"]],
            "parts": [{k: p.get(k) for k in keep} for p in ctx.data["parts"]]}


def drop_old_file(project_dir: Path, before: dict, now: dict) -> None:
    old = str(before.get("file") or "")
    if old.startswith(f"{FILES_DIR}/") and old != now.get("file"):
        (project_dir / FILES_DIR / Path(old).name).unlink(missing_ok=True)


def view_files(ctx: Ctx) -> list[dict]:
    """A bronze view for each table, except where somebody has made the view theirs."""
    files = [_view_file(ctx, p) for p in ctx.data["parts"]]
    return [f for f in files if not view_is_edited(ctx, f["path"])]


def _view_file(ctx: Ctx, part: dict) -> dict:
    """The bronze view: the landing table's columns, each described by its header in the file."""
    name, columns = part["table"], part["columns"]
    about = ctx.data["label"] if len(ctx.data["parts"]) == 1 else f"{ctx.data['label']}, {part['label']}"
    lines = ["@config materialized=view, schema=bronze", f"@description {_one_line(about)} (spreadsheet)",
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
    """The bronze views show the model what their landing tables do."""
    from havn.engine.ai.gate import get_visibility, set_visibility

    for view in entry.get("views") or []:
        schema, table = str(view).split(".", 1)
        decided = get_visibility(cur, "landing", table)
        if decided:
            set_visibility(cur, schema, table, decided, username)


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
        for part in parts_of(entry):
            if not warehouse.table_exists(cur, "landing", part["table"]):
                continue
            for column, header in part["columns"].items():
                key = _join_key(header)
                if not key:
                    continue
                found, total = warehouse.match_counts(cur, ("landing", part["table"], column), ("bronze", "acc_customer", key),
                                                      digits=key == "org_number")
                if total:
                    out.append({"key": key, "sheet": part.get("label") or name, "found": found, "total": total})
    return out


def match_text(ctx: Ctx) -> str:
    from havn.engine.wizard.copy import num

    return " ".join(ctx.t(f"match.{m['key']}", found=num(m["found"], ctx.locale), total=num(m["total"], ctx.locale), sheet=m["sheet"])
                    for m in ctx.data.get("matches") or [])

