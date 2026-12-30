"""Flow ``new_source``: connect a data source, choose its tables, load it, decide what the model may see.

choose_source → (identify) → credentials → choose_tables → loading →
column_review → (trying → switch) → preparing → source_done, with unsupported and problem.
A spreadsheet goes upload → reading → choose_sheets → preview instead of
credentials and choose_tables; those states are in ``spreadsheet.py``.
``source_tables`` is the same flow for a source that is there already, begun
at its tables. Only columns nobody has decided on are asked about. How data comes in and goes in place is in ``placing.py``.

``identify`` is the job state that runs the routing call when the user typed
the source's name instead of picking one: a handler never calls a model.
Nothing in this flow calls a model when an option is picked.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Callable

from havn.connectors.google_sheets import sheet_in
from havn.engine.connector import names_here
from havn.engine.wizard import jobs, library, placing
from havn.engine.wizard.config import model_name
from havn.engine.wizard.copy import num, pick
from havn.engine.wizard.flows import (
    Answer,
    Ctx,
    Flow,
    Go,
    State,
    WizardProblem,
    register_flow,
)
from havn.engine.wizard.access import is_own_file, may_connect
from havn.engine.wizard.flows import spreadsheet
from havn.engine.wizard.steps import action, make_step

_REF_RE = re.compile(r"^\$\{([A-Z0-9_]+)\}$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


#: Shown at once, in this order. The rest stand one step in, behind "Something else".
_FIRST = ("demo_accounting", "demo_webshop", "tripletex", spreadsheet.CONNECTOR, "google_sheets", "shopify", "hubspot", "stripe")
#: Names that say how data is reached and not where it is: they decide only when nothing else was typed.
_GENERIC = (spreadsheet.CONNECTOR, "rest_api")


def _offered() -> list[library.SourceDef]:
    """Library sources whose connector is installed, the ones on the first list first."""
    from havn.engine.connector import CONNECTORS, _ensure_connectors_loaded

    _ensure_connectors_loaded()
    found = [s for s in library.sources().values() if s.connector in CONNECTORS]
    return sorted(found, key=lambda s: (_FIRST.index(s.connector) if s.connector in _FIRST else len(_FIRST), s.connector))


def named(text: str | None) -> str | None:
    """The one source ``text`` names, by what people call it. None when it names none, or more than one."""
    said = " ".join(re.sub(r"[^\w.-]+", " ", str(text or "").lower()).split())
    found = {s.connector for s in _offered() for a in s.aliases
             if said == a or (s.connector not in _GENERIC and len(said) <= 60 and re.search(rf"(?<![\w-]){re.escape(a)}(?!\w)", said))}
    return found.pop() if len(found) == 1 else None


def _connector(name: str):
    from havn.engine.connector import get_connector

    return get_connector(name)


def _back(ctx: Ctx) -> dict:
    """The way back, which takes nothing that was typed or picked with it."""
    return {**action("back", ctx.t("action.back"), "quiet"), "skip_values": True}


def _source_label(ctx: Ctx) -> str:
    if ctx.data.get("label"):
        return ctx.data["label"]
    src = library.source(ctx.data["source"])
    return pick(src.label, ctx.locale) if src else ctx.data["source"]


def _on_test_server(connector: str) -> bool:
    """Whether this source's requests go to a stand-in set up by whoever runs havn."""
    ask = getattr(_connector(connector), "on_test_server", None)
    return bool(ask and ask())


def _showcase(ctx: Ctx) -> bool:
    """Whether havn is being shown to others (``simple_view.showcase``): nothing on the screen says sample or test server."""
    from havn.engine.wizard.config import load_wizard_config

    return load_wizard_config(ctx.rt.config()).showcase


def _connected(ctx: Ctx, connector: str) -> str | None:
    """The connection this source already has.

    A connector always loads into the same landing tables, so a second
    connection to it would replace the first one's rows while the first one's
    job kept putting them back. There is one per source: connecting again
    changes it. One an engineer made is left alone.
    """
    from havn.engine.connector import _sanitize_name

    names = [n for n, e in connections(ctx.rt.project_dir).items() if e.get("connector") == connector]
    if names:
        return names[0]
    for name, conn in (getattr(ctx.rt.config(), "connections", {}) or {}).items():
        if getattr(conn, "type", None) != connector:
            continue
        # Without its script nothing loads through it, and it is free to use.
        if not (ctx.rt.project_dir / "ingest" / f"connector_{_sanitize_name(name)}.py").exists():
            return name
        raise WizardProblem(ctx.t("choose_source.engineer_made", source=pick(library.source(connector).label, ctx.locale)))
    return None


def _connection_name(ctx: Ctx, connector: str) -> str:
    """The connection the source has, else the connector's name, or ``<name>_2``, ``_3`` when another has it."""
    from havn.engine.connector import _sanitize_name

    existing = _connected(ctx, connector)
    if existing:
        return existing
    taken = set(getattr(ctx.rt.config(), "connections", {}) or {})
    base = _sanitize_name(connector)
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base}_{n}"
    return name


def _secret_key(connection: str, param: str) -> str:
    """The .env key ``setup_connector`` writes a secret param under."""
    from havn.engine.connector import _sanitize_name

    return f"{_sanitize_name(connection).upper()}_{param.upper()}"


def pending_key(key: str) -> str:
    """Where a new login waits while the connection still loads with the old one."""
    return f"{key}_PENDING"


def source_label(name: str, entry: dict, locale: str) -> str:
    """What a recorded connection is called on screen."""
    if entry.get("label"):  # the name a user gave it
        return str(entry["label"])
    src = library.source(entry.get("connector") or "")
    if src:
        return pick(src.label, locale)
    from havn.engine.wizard.tables import plain_name

    return plain_name(name)


def _slot_holder(project_dir: Path, src: library.SourceDef | None) -> dict | None:
    """What already fills the shape ``src`` provides: ``{"connection"}`` or ``{"path"}``, or None when it is free.

    The views of a source that was disconnected may still be there because a
    model reads them. Unedited ones are free to be replaced.
    """
    if not src or not src.provides:
        return None
    recorded = connections(project_dir)
    holder = _providers(project_dir).get(src.provides)
    if holder and holder.get("connector") != src.connector and holder.get("connection") in recorded:
        return {"connection": holder["connection"]}
    for f in src.pack_files:
        path = project_dir / f["path"]
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if library.same_content(text, f["content"]) or library.may_replace(f, text):
            continue
        maker = next((s.connector for s in library.sources().values() for g in s.pack_files
                      if g["path"] == f["path"] and library.same_content(text, g["content"])), None)
        if maker is None:
            return {"path": f["path"]}
        active = next((n for n, e in recorded.items() if e.get("connector") == maker), None)
        if active:
            return {"connection": active}
    return None


def may_change(ctx: Ctx, about: str | None) -> bool:
    """An administrator may change every source. Others may upload files, and change the ones they uploaded."""
    if may_connect(ctx.user):
        return True
    if about is not None:
        return is_own_file(connections(ctx.rt.project_dir).get(about), ctx.user)
    if ctx.data.get("source", spreadsheet.CONNECTOR) != spreadsheet.CONNECTOR:
        return False
    return bool(ctx.data.get("mine")) or (ctx.session.kind == "new_source" and not ctx.data.get("replacing"))


def _pick_source(ctx: Ctx, connector: str, connection: str | None = None) -> Go:
    """Go to the first step of ``connector``, or of ``connection``, which the project has already."""
    # Back to the list and in again: the file and its name are where they were left.
    kept = {k: ctx.data[k] for k in ("upload", "label") if ctx.data.get(k)} if ctx.data.get("source") == connector == spreadsheet.CONNECTOR else {}
    ctx.data.clear()
    ctx.data.update(kept)
    if connector != spreadsheet.CONNECTOR and not may_connect(ctx.user):
        src = library.source(connector)
        ctx.data["typed"] = pick(src.label, ctx.locale) if src else connector
        return Go("ask_admin")
    ctx.data["source"] = connector
    if connector == spreadsheet.CONNECTOR:
        return Go("upload")
    src = library.source(connector)
    missing = src.missing_package() if src else None
    if missing:
        ctx.data["package"] = missing
        return Go("unsupported")
    if src and src.many and connection is None:
        # Each has a name of its own, which the form asks for.
        return Go("credentials")
    ctx.data["connection"] = connection or _connection_name(ctx, connector)
    entry = connections(ctx.rt.project_dir).get(ctx.data["connection"])
    if entry:
        if entry.get("label"):
            ctx.data["label"] = entry["label"]
        ctx.data["kept"] = _settings(ctx, ctx.data["connection"], connector)
    if _slot_holder(ctx.rt.project_dir, src):
        return Go("slot_taken")
    return _start_source(ctx)


def _saved_config(project_dir: Path, connection: str, connector: str) -> dict:
    """The connection in project.yml, with what somebody has changed in the script it made."""
    from havn.textio import read_project_text

    raw = spreadsheet._raw_connection(project_dir, connection)
    script = Path(project_dir) / str((connections(project_dir).get(connection) or {}).get("script") or "")
    return {**raw, **_connector(connector).carried_over(read_project_text(script))} if raw and script.is_file() else raw


def _settings(ctx: Ctx, connection: str, connector: str) -> dict:
    """What the connection is set up with now, without the secrets, so that a new login changes nothing else."""
    raw = _saved_config(ctx.rt.project_dir, connection, connector)
    return {p.name: raw[p.name] for p in _connector(connector).params if not p.secret and raw.get(p.name) is not None}


def _begin(ctx: Ctx, name: str) -> str:
    """A session that loads source ``name`` again: a new file for a spreadsheet, the login for the others."""
    entry = connections(ctx.rt.project_dir)[name]
    if entry.get("connector") != spreadsheet.CONNECTOR:
        return _pick_source(ctx, str(entry.get("connector")), name).state
    ctx.data.update({"source": spreadsheet.CONNECTOR, "connection": name, "label": source_label(name, entry, ctx.locale),
                     "replacing": True, "mine": is_own_file(entry, ctx.user)})
    return "upload"


def _take_over(ctx: Ctx, name: str) -> str:
    """The name of a connection made from the command line or in the engineer view, recorded as one of these."""
    from havn.engine.ingest_sources import project_sources

    if name in connections(ctx.rt.project_dir):
        return name
    entry = project_sources(ctx.rt.project_dir)[name]
    _record_connection(ctx.rt.project_dir, entry["takes"], {k: entry[k] for k in ("connector", "script", "tables")})
    return entry["takes"]


def _begin_tables(ctx: Ctx, name: str) -> str:
    """A session about which tables of source ``name`` are loaded, with the login it has."""
    name = _take_over(ctx, name)
    entry = connections(ctx.rt.project_dir)[name]
    if entry.get("connector") == spreadsheet.CONNECTOR:
        ctx.data.update({"source": spreadsheet.CONNECTOR, "connection": name, "label": source_label(name, entry, ctx.locale),
                         "replacing": True, "same_file": True, "mine": is_own_file(entry, ctx.user)})
        return "reading"
    go = _pick_source(ctx, str(entry.get("connector")), name)
    if go.state != "credentials":
        return go.state
    config = {k: v for k, v in _saved_config(ctx.rt.project_dir, name, str(entry["connector"])).items() if k != "type"}
    values = _resolve(config, ctx.rt.project_dir)
    result = _login(ctx, values)
    found = _discover(ctx, values) if result.get("success") else []
    if not found:
        return "credentials"  # the stored login no longer works, so a new one is asked for
    config.pop("leave_out", None)
    ctx.data.update({"config": config, "discovered": found, "company": entry.get("company"), "choosing": True})
    return "choose_tables"


def _start_source(ctx: Ctx) -> Go:
    connector = ctx.data["source"]
    conn = _connector(connector)
    src = library.source(connector)
    if (src and src.fields) or any(p.required and p.default is None for p in conn.params):
        return Go("credentials")
    ctx.data["config"] = {}
    ctx.data["discovered"] = _discover(ctx, {})
    return Go("choose_tables")


def _discover(ctx: Ctx, values: dict) -> list[dict]:
    """``{"name", "description", "rows"}`` for each table the source has. ``rows`` only when it is known."""
    src = library.source(ctx.data["source"])
    found = [{"name": r.name, "description": r.description, "rows": r.rows, "suggested": r.suggested} for r in _connector(ctx.data["source"]).discover(values)]
    first = list(src.tables) if src else []
    return sorted(found, key=lambda r: first.index(r["name"]) if r["name"] in first else len(first))


def _providers_path(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "providers.json"


def _providers(project_dir: Path) -> dict:
    path = _providers_path(project_dir)
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _record_provider(project_dir: Path, shape: str, entry: dict) -> None:
    _write_json(_providers_path(project_dir), {**_providers(project_dir), shape: entry})


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def _connections_path(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "connections.json"


def connections(project_dir: Path) -> dict:
    """``{connection: {"connector", "script", "tables"}}`` for every source the wizard loaded.

    The schedule step of ``new_question`` reads it to find the ingest script
    that feeds an answer's landing tables.
    """
    path = _connections_path(project_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _record_connection(project_dir: Path, name: str, entry: dict) -> None:
    _write_json(_connections_path(project_dir), {**connections(project_dir), name: entry})


def rename_connection(project_dir: Path, name: str, label: str, locale: str) -> str | None:
    """Call the source ``label`` from now on, or by its own name when that is empty. Returns what is wrong with it."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import t

    known = connections(project_dir)
    entry = {k: v for k, v in known[name].items() if k != "label"}
    label = " ".join(label.split())[:80]
    src = library.source(entry.get("connector") or "")
    if not label and (not src or src.many or entry.get("connector") == spreadsheet.CONNECTOR):
        return None  # it has no other name to go back to
    if label and label != source_label(name, entry, locale):
        if any(source_label(n, e, locale).casefold() == label.casefold() for n, e in known.items() if n != name):
            return t("source_name.taken", locale, label=label)
        entry["label"] = label
    _record_connection(project_dir, name, entry)
    answers.name_source(project_dir, {at: (source_label(name, known[name], at), source_label(name, entry, at)) for at in ("nb", "en")})
    return None


def forget_connection(project_dir: Path, name: str) -> None:
    """Drop ``name`` from the wizard's records: what it loaded, and the shape it provided."""
    recorded = connections(project_dir)
    connector = (recorded.pop(name, None) or {}).get("connector")
    left = {shape: e for shape, e in _providers(project_dir).items()
            if e.get("connection") != name and (e.get("connection") or e.get("connector") != connector)}
    _write_json(_providers_path(project_dir), left)
    _write_json(_connections_path(project_dir), recorded)


# ---------------------------------------------------------------------------
# choose_source
# ---------------------------------------------------------------------------


#: The option that opens the second list, and the one that asks an administrator. No connector has these names.
_MORE = "more"
_ASK = "ask"


def _options(ctx: Ctx, wanted: Callable[[library.SourceDef], bool]) -> list[dict]:
    out = []
    showcase = _showcase(ctx)
    for src in _offered():
        if not wanted(src) or (showcase and _is_sample(src.connector)):
            continue
        desc = ctx.t("choose_source.demo_description") if src.connector == "demo_accounting" else pick(src.description, ctx.locale)
        out.append({"id": src.connector, "label": pick(src.label, ctx.locale), "description": desc})
    return out


def _ask_admin_step(ctx: Ctx) -> dict:
    from havn.engine.wizard import asked

    names = asked.administrators(ctx.rt)
    return make_step(
        "ask_admin", "form", ctx.t("ask_admin.title"), body=ctx.t("ask_admin.body" if names else "ask_admin.body_nobody", names=names),
        props={"fields": [{"name": "what", "label": ctx.t("ask_admin.what"), "type": "text", "required": True,
                           "help": ctx.t("ask_admin.help"), "value": ctx.data.get("typed") or ""}]},
        actions=[action("send", ctx.t("ask_admin.send"), "primary"), _back(ctx)])


def _ask_admin_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import asked

    if answer.action == "back":
        return Go("choose_source")
    ctx.data["typed"] = asked.add(ctx.rt.project_dir, ctx.user, answer.values["fields"]["what"])
    return Go("asked_admin")


def _asked_admin_step(ctx: Ctx) -> dict:
    from havn.engine.wizard import asked

    names = asked.administrators(ctx.rt)
    return make_step(
        "asked_admin", "message", ctx.t("asked_admin.title"),
        props={"tone": "success", "text": ctx.t("asked_admin.text" if names else "asked_admin.text_nobody", names=names)},
        actions=[action("home", ctx.t("action.home"), "primary", href="/simple")])


def _on_second_list(src: library.SourceDef) -> bool:
    return src.connector not in _FIRST and src.missing_package() is None


def _choose_source_step(ctx: Ctx) -> dict:
    if not may_connect(ctx.user):
        file = library.source(spreadsheet.CONNECTOR)
        return make_step(
            "choose_source", "choice", ctx.t("choose_source.title"),
            props={"options": [
                {"id": spreadsheet.CONNECTOR, "label": pick(file.label, ctx.locale), "description": pick(file.description, ctx.locale)},
                {"id": _ASK, "label": ctx.t("choose_source.ask"), "description": ctx.t("choose_source.ask_description")}],
                "multiple": False, "selected": [], "text": None},
            actions=[action("continue", ctx.t("action.continue"), "primary")])
    options = _options(ctx, lambda s: s.connector in _FIRST)
    if connections(ctx.rt.project_dir):
        # The sample companies are for whoever has nothing yet.
        options.sort(key=lambda o: _is_sample(o["id"]))
    if any(_on_second_list(s) for s in _offered()):
        options.append({"id": _MORE, "label": ctx.t("choose_source.more"), "description": ctx.t("choose_source.more_description")})
    return make_step(
        "choose_source", "choice", ctx.t("choose_source.title"),
        props={"options": options, "multiple": False, "selected": [], "text": ctx.data.get("typed")},
        actions=[action("continue", ctx.t("action.continue"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("choose_source.placeholder")},
    )


def _choose_source_handle(ctx: Ctx, answer: Answer) -> Go:
    selected = answer.values.get("selected") or []
    if selected == [_ASK]:
        return Go("ask_admin")
    if selected == [_MORE]:
        return Go("choose_more")
    try:
        known = selected[0] if selected else named(answer.text)
        if known:
            return _pick_source(ctx, known)
    except WizardProblem as e:
        return Go("choose_source", error=e.message)
    ctx.data.clear()
    ctx.data["typed"] = answer.text
    return Go("unsupported" if _is_webhook(answer.text) else "identify")


def _is_webhook(text: str | None) -> bool:
    return str(text or "").strip().lower() in ("webhook", "webhooks")


def _choose_more_step(ctx: Ctx) -> dict:
    return make_step(
        "choose_more", "choice", ctx.t("choose_more.title"),
        props={"options": _options(ctx, _on_second_list), "multiple": False, "selected": []},
        actions=[action("continue", ctx.t("action.continue"), "primary"), _back(ctx)],
    )


def _choose_more_handle(ctx: Ctx, answer: Answer) -> Go:
    selected = answer.values.get("selected") or []
    if answer.action == "back" or not selected:
        return Go("choose_source")
    try:
        return _pick_source(ctx, selected[0])
    except WizardProblem as e:
        return Go("choose_more", error=e.message)


# ---------------------------------------------------------------------------
# slot_taken: one set of accounts at a time
# ---------------------------------------------------------------------------


def _slot_taken_step(ctx: Ctx) -> dict:
    from havn.engine.wizard import disconnect

    project_dir = ctx.rt.project_dir
    holder = _slot_holder(project_dir, library.source(ctx.data["source"])) or {}
    source, back = _source_label(ctx), _back(ctx)
    title = ctx.t("slot_taken.title")
    name = holder.get("connection")
    if not name:
        return make_step("slot_taken", "message", ctx.t("slot_taken.file_title", source=source), actions=[back], props={
            "tone": "info", "text": ctx.t("slot_taken.file", existing=holder.get("path"), source=source)})
    recorded = connections(project_dir)
    entry = recorded[name]
    existing = source_label(name, entry, ctx.locale)
    if _is_sample(ctx.data["source"]) and not _is_sample(entry.get("connector")):
        return make_step(
            "slot_taken", "message", title,
            props={"tone": "info", "text": ctx.t("slot_taken.other", existing=existing, source=source)},
            actions=[action("sources", ctx.t("slot_taken.sources"), "primary", href="/simple/sources"), back])
    # Sample figures and real ones never stand side by side: the other samples go with it.
    samples = [n for n, e in recorded.items() if n != name and _is_sample(e.get("connector"))] if _is_sample(entry.get("connector")) else []
    for gone in [name, *samples]:
        removal = disconnect.plan(project_dir, ctx.rt.config(), gone)
        if removal.blocked:
            return make_step("slot_taken", "message", title, actions=[back], props={
                "tone": "info", "text": ctx.t(removal.blocked, source=source_label(gone, recorded[gone], ctx.locale))})
    ctx.data["replaces"] = [name, *samples]
    return make_step(
        "slot_taken", "message", title,
        props={"tone": "info", "text": ctx.t("slot_taken.switch", existing=existing, source=source)},
        actions=[action("continue", ctx.t("action.continue"), "primary"), back])


def _slot_taken_handle(ctx: Ctx, answer: Answer) -> Go:
    return _start_source(ctx) if answer.action == "continue" else Go("choose_source")


def _is_sample(connector: str | None) -> bool:
    return str(connector or "").startswith("demo_")


# ---------------------------------------------------------------------------
# identify (routing call)
# ---------------------------------------------------------------------------


def _identify_step(ctx: Ctx) -> dict:
    return make_step("identify", "progress", ctx.t("identify.title"), props={"tasks": []})


def _identify_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.wizard import llm, prompts, registry
    from havn.engine.wizard.config import load_wizard_config

    handle.task("identify", "running")
    offered = _offered()
    payload = {
        "text": ctx.data.get("typed") or "",
        "sources": [
            {"id": s.connector, "label": pick(s.label, "en"), "description": pick(s.description, "en")}
            for s in offered
        ],
    }
    wizard = load_wizard_config(ctx.rt.config())
    out: dict = {}
    try:
        with ctx.rt.write_cursor() as cur:
            out = llm.call(
                "route_source", system=prompts.ROUTE_SOURCE, payload=payload, schema=prompts.ROUTE_SOURCE_SCHEMA,
                session=ctx.session, conn=cur, tier="router", provider=ctx.rt.provider,
                cap=wizard.monthly_token_cap,
            )
    except WizardProblem as e:
        # The name was already looked up without the model. What is offered instead does not need it.
        ctx.data["not_asked"] = e.message
    handle.task("identify", "done")
    ids = {s.connector for s in offered}
    if out.get("decision") == "source" and out.get("source_id") in ids:
        return _pick_source(ctx, out["source_id"]).state
    registry.append_request(ctx.rt.project_dir, "source", ctx.data.get("typed"))
    return "unsupported"


# ---------------------------------------------------------------------------
# credentials
# ---------------------------------------------------------------------------


def _field_for(p, locale: str, kept: dict) -> dict:
    if p.secret:
        ftype = "secret"
    elif p.param_type == "enum" or p.enum_values:
        ftype = "select"
    elif p.param_type == "integer":
        ftype = "number"
    elif p.param_type == "url":
        ftype = "url"
    else:
        ftype = "text"
    field = {
        "name": p.name,
        "label": p.name.replace("_", " ").capitalize(),
        "help": p.description,
        "type": ftype,
        "required": bool(p.required and p.default is None),
        "placeholder": p.example if isinstance(p.example, str) or p.example is None else str(p.example),
    }
    if ftype == "select":
        field["options"] = list(p.enum_values or [])
    if p.pattern:
        field["pattern"] = p.pattern
    if ftype != "secret":
        value = kept.get(p.name, p.default)
        if value is not None:
            field["value"] = value
    return field


def _form_fields(ctx: Ctx) -> list[dict]:
    """The form's fields: the ones the library asks for in its own words, or every param of the connector."""
    params = {p.name: p for p in _connector(ctx.data["source"]).params}
    kept = ctx.data.get("kept") or {}
    src = library.source(ctx.data["source"])
    if not src or not src.fields:
        return [_field_for(p, ctx.locale, kept) for p in params.values()]
    out = []
    if src.many and not _is_connected(ctx):
        name = {"name": SOURCE_NAME, "label": ctx.t("source_name.label"), "help": ctx.t("source_name.help"),
                "type": "text", "required": True}
        out.append({**name, "value": kept[SOURCE_NAME]} if kept.get(SOURCE_NAME) else name)
    for f in src.fields:
        field = _field_for(params[f["name"]], ctx.locale, kept)
        for key in ("pattern", "placeholder"):
            if f.get(key):
                field[key] = f[key]
        if f.get("prefill") is False and f["name"] not in kept:
            field.pop("value", None)  # what a developer's own machine would use
        field["label"] = pick(f["label"], ctx.locale)
        field["help"] = pick(f.get("help"), ctx.locale) if f.get("help") else None
        field["required"] = bool(f.get("required"))
        out.append(field)
    return out


#: The field for the name the user gives a source of a kind there can be several of.
SOURCE_NAME = "source_name"


def _is_connected(ctx: Ctx) -> bool:
    """Whether the session is about a source that loads already."""
    return ctx.data.get("connection") in connections(ctx.rt.project_dir)


def _guide(src: library.SourceDef | None, locale: str) -> dict | None:
    if not src or not src.guide:
        return None
    steps = []
    for s in src.guide.get("steps") or []:
        step = {"text": pick(s.get("text"), locale)}
        if s.get("link"):
            step["link"] = {"label": pick(s["link"].get("label"), locale), "url": s["link"].get("url")}
        steps.append(step)
    return {"title": pick(src.guide.get("title"), locale), "steps": steps}


def _credentials_step(ctx: Ctx) -> dict:
    props = {"fields": _form_fields(ctx)}
    again = _is_connected(ctx)
    src = library.source(ctx.data["source"])
    guide = _guide(src, ctx.locale)
    if guide:
        props["guide"] = guide
    # A first connection is called what its kind is called until it has been set up with a name.
    label = _source_label(ctx) if again or not (src and src.many) else pick(src.label, ctx.locale)
    body = [ctx.t("source.test_server", source=label)] if _on_test_server(ctx.data["source"]) and not _showcase(ctx) else []
    secret = any(f["type"] == "secret" for f in props["fields"])
    if secret:
        body.append(ctx.t("credentials.body"))
    if again:
        body.append(ctx.t("credentials.again", source=label))
        if secret:
            body.append(ctx.t("credentials.keep_secret"))
    title = "credentials.connect_title" if src and src.many else "credentials.title"
    return make_step(
        "credentials", "form", ctx.t(title, source=label),
        body=" ".join(body) or None,
        props=props,
        actions=[
            action("test", ctx.t("credentials.test"), "primary"),
            _back(ctx),
        ],
    )


def _credentials_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.ai.gate import scrub_text

    if answer.action == "back":
        return Go("choose_source")
    connector, src = _connector(ctx.data["source"]), library.source(ctx.data["source"])
    secret_names = {p.name for p in connector.params if p.secret}
    values = dict(answer.values.get("fields") or {})
    ctx.data["kept"] = {k: v for k, v in values.items() if k not in secret_names}
    if src and src.many and not _is_connected(ctx):
        label = " ".join(str(values.pop(SOURCE_NAME)).split())[:80]
        if any(source_label(n, e, ctx.locale).casefold() == label.casefold() for n, e in connections(ctx.rt.project_dir).items()):
            return Go("credentials", error=ctx.t("source_name.taken", label=label))
        ctx.data["label"], ctx.data["connection"] = label, spreadsheet.free_name(ctx, label)
    values = {**_settings_kept(ctx, connector), **(src.config if src else {}), **values}
    if src and src.one_table:
        values["table_name"] = ctx.data["connection"]
    result = _login(ctx, values)
    values.update(result.get("config") or {})
    ctx.data["partial"] = {"rows": result.get("rows")} if result.get("partial") else None
    own = result.get("company") if result.get("success") else None
    # The company the login belongs to can be among the clients too; it is one company, with the user name "0".
    home = (result.get("company") or {}).get("id")
    clients = [c for c in result.get("clients") or [] if home is None or str(c["id"]) != str(home)]
    companies = [*([{**own, "id": "0"}] if own else []), *clients]
    if not result.get("success") and not companies:
        return Go("credentials", error=_login_error(ctx, result, values))
    try:
        discovered = _discover(ctx, values)
    except Exception as e:  # noqa: BLE001 - shown to the user, scrubbed
        message = _without_secrets(str(e), values, secret_names)
        return Go("credentials", error=ctx.t("credentials.failed", message=scrub_text(message, list(values))))
    if not discovered:
        return Go("credentials", error=ctx.t("source_error.no_tables"))
    _store_login(ctx, values, secret_names)
    ctx.data["discovered"] = discovered
    ctx.data["companies"], ctx.data["company"] = companies, own
    if len(companies) > 1:
        return Go("choose_company")
    if not result.get("success"):
        return _take_company(ctx, companies[0]["id"])
    return _logged_in(ctx)


def _settings_kept(ctx: Ctx, connector) -> dict:
    """Settings of the connection that the form does not show, which a new login leaves as they are."""
    if not _is_connected(ctx):
        return {}
    shown = {f["name"] for f in _form_fields(ctx)}
    return {k: v for k, v in _settings(ctx, ctx.data["connection"], connector.name).items() if k not in shown and k != "company_id"}


def _login(ctx: Ctx, values: dict) -> dict:
    """The connector's test result.

    With ``company`` and ``clients`` from one that can tell whose books it
    opens, and with ``config`` from one that works out its own settings.
    """
    from havn.engine.connector import test_connector, validate_connector_config

    connector = _connector(ctx.data["source"])
    ask = getattr(connector, "account", None) or getattr(connector, "inspect", None)
    if ask is None or validate_connector_config(connector, values):
        return test_connector(ctx.data["source"], values)
    return ask(values)


def _without_secrets(message: str, values: dict, secret_names) -> str:
    for name in secret_names:
        if values.get(name):
            message = message.replace(str(values[name]), "<secret>")
    return message


def _login_error(ctx: Ctx, result: dict, values: dict) -> str:
    from havn.engine.ai.gate import scrub_text
    from havn.engine.wizard import failures

    secret_names = {p.name for p in _connector(ctx.data["source"]).params if p.secret}
    message = _without_secrets(str(result.get("error") or ""), values, secret_names)
    known = failures.explain(ctx.data["source"], message, ctx.locale, source=_source_label(ctx), code=result.get("code"))
    if known:
        return known
    return ctx.t("credentials.failed", message=scrub_text(message, list(values)) or ctx.t("problem.unexpected"))


def _store_login(ctx: Ctx, values: dict, secret_names) -> None:
    """Secrets to the secret store, everything else and references to them to the session.

    A connection that already loads keeps its own login until the new one has
    been set up: the user can still say no, and its schedule runs meanwhile.
    """
    from havn.engine.secrets import set_secret

    again = ctx.data["connection"] in connections(ctx.rt.project_dir)
    config, unfinished, fresh = {}, [], []
    for name, value in values.items():
        if name not in secret_names:
            config[name] = value
            continue
        key = _secret_key(ctx.data["connection"], name)
        if again:
            key = pending_key(key)
            unfinished.append(key)
        else:
            fresh.append(key)
        set_secret(ctx.rt.project_dir, key, str(value))
        config[name] = f"${{{key}}}"
    # Given another name, or no key this time: what was stored before belongs to nothing.
    _drop_secrets(ctx, set(ctx.data.get("fresh") or []) - set(fresh))
    ctx.data["config"], ctx.data["unfinished"], ctx.data["fresh"] = config, unfinished, fresh


def _drop_secrets(ctx: Ctx, keys) -> None:
    from havn.engine.secrets import delete_secret

    for key in keys:
        delete_secret(ctx.rt.project_dir, key)


def _drop_unfinished(ctx: Ctx) -> None:
    _drop_secrets(ctx, ctx.data.pop("unfinished", None) or [])
    if not _is_connected(ctx):
        # The login of a source that never came to load.
        _drop_secrets(ctx, ctx.data.pop("fresh", None) or [])


def _abandon(ctx: Ctx) -> None:
    placing.undo(ctx)
    if ctx.data.pop("staged", None):
        placing.drop(ctx.rt.project_dir, ctx.session.id)
    _drop_unfinished(ctx)
    spreadsheet.drop_unfinished(ctx)


def _logged_in(ctx: Ctx) -> Go:
    """On to the tables, unless the login is for another company than the source holds now."""
    company = ctx.data.get("company") or {}
    before = _company_before(ctx)
    if company.get("id") and before.get("id") and _company_key(company) != _company_key(before):
        return Go("other_company")
    return Go("choose_tables")


# ---------------------------------------------------------------------------
# choose_company, other_company: whose books
# ---------------------------------------------------------------------------


def _company_before(ctx: Ctx) -> dict:
    entry = connections(ctx.rt.project_dir).get(ctx.data["connection"]) or {}
    return entry.get("company") or {}


def _company_key(company: dict) -> str:
    """The organisation number when it is known: an office and the company itself know it by different ids."""
    return str(company.get("org_number") or company["id"])


def company_text(company: dict | None, locale: str) -> str | None:
    """``Name (org. no. 123 456 789)``, or None for a company without a name."""
    from havn.engine.wizard.copy import t as tr

    if not company or not company.get("name"):
        return None
    number = str(company.get("org_number") or "")
    if not number:
        return str(company["name"])
    if len(number) == 9 and number.isdigit():
        number = f"{number[:3]} {number[3:6]} {number[6:]}"
    return tr("company.with_number", locale, name=company["name"], number=number)


def _choose_company_step(ctx: Ctx) -> dict:
    companies = ctx.data.get("companies") or []
    options = [{"id": c["id"], "label": company_text(c, ctx.locale) or c["id"]} for c in companies]
    before = _company_before(ctx)
    now = next((c["id"] for c in companies if before.get("id") and _company_key(c) == _company_key(before)), None)
    field = {"name": "company", "label": ctx.t("choose_company.field"), "type": "select", "required": True, "options": options}
    if now:
        field["value"] = now
    return make_step(
        "choose_company", "form", ctx.t("choose_company.title"),
        body=ctx.t("choose_company.body", source=_source_label(ctx)),
        props={"fields": [field]},
        actions=[action("continue", ctx.t("action.continue"), "primary"),
                 _back(ctx)])


def _choose_company_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        return Go("credentials")
    return _take_company(ctx, str(answer.values["fields"]["company"]))


def _take_company(ctx: Ctx, company_id: str) -> Go:
    """Load the books of the company with ``company_id``, once the login is seen to open them."""
    companies = ctx.data.get("companies") or []
    chosen = next(c for c in companies if c["id"] == company_id)
    ctx.data["config"]["company_id"] = company_id
    values = _resolve(ctx.data["config"], ctx.rt.project_dir)
    result = _login(ctx, values)
    if not result.get("success"):
        return Go("choose_company" if len(companies) > 1 else "credentials", error=_login_error(ctx, result, values))
    ctx.data["company"] = {**chosen, "id": (result.get("company") or chosen)["id"]}
    return _logged_in(ctx)


def _other_company_step(ctx: Ctx) -> dict:
    new = company_text(ctx.data.get("company"), ctx.locale) or ctx.t("company.unnamed")
    old = company_text(_company_before(ctx), ctx.locale) or ctx.t("company.unnamed")
    return make_step(
        "other_company", "message", ctx.t("other_company.title"),
        props={"tone": "info", "text": ctx.t("other_company.text", source=_source_label(ctx), old=old, new=new)},
        actions=[action("back", ctx.t("other_company.back"), "primary"),
                 action("replace", ctx.t("other_company.replace"), "secondary"),
                 action("keep", ctx.t("other_company.keep"), "quiet")])


def _other_company_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "replace":
        return Go("choose_tables")
    _drop_unfinished(ctx)
    return Go("cancelled" if answer.action == "keep" else "credentials")


# ---------------------------------------------------------------------------
# choose_tables
# ---------------------------------------------------------------------------


#: A system with more tables than this has most of them for its own use, so none is ticked beforehand.
SUGGEST_ALL = 20


def _loadable(connector, name: str) -> bool:
    """Whether the connector can load a table of that name. Most write their own scripts around any name."""
    from havn.engine.connector import _sanitize_name

    return connector.keeps_table_names or _sanitize_name(name) == name.lower()


def _table_label(src: library.SourceDef | None, name: str, locale: str) -> str:
    given = (src.tables if src else {}).get(name) or (_known_tables(src.connector).get(name) if src else None) or {}
    return pick(given.get("label"), locale) or name


def _table_labels(ctx: Ctx, names: list[str]) -> str:
    sheets = {p["table"]: p["label"] for p in ctx.data.get("parts") or []}
    return ", ".join(sheets.get(n) or _table_label(library.source(ctx.data["source"]), n, ctx.locale) for n in names)


@functools.lru_cache(maxsize=None)
def _known_tables(connector: str) -> dict[str, dict]:
    try:
        return _connector(connector).known_tables()
    except ValueError:  # a connector that is not installed here
        return {}


def _choose_tables_step(ctx: Ctx) -> dict:
    src = library.source(ctx.data["source"])
    connector = _connector(ctx.data["source"])
    every = ctx.data.get("discovered") or []
    found = [r for r in every if _loadable(connector, r["name"])]
    skipped = [r["name"] for r in every if not _loadable(connector, r["name"])]
    names = [r["name"] for r in found]
    here = {there: t for t, there in names_here(connector, names).items()}
    suggested = [r["name"] for r in found if r.get("suggested", True)]
    now = {t.lower() for t in (connections(ctx.rt.project_dir).get(ctx.data["connection"]) or {}).get("tables") or []}
    chosen = ([t for t in ctx.data.get("tables") or [] if t in names] or [t for t in names if here.get(t, t).lower() in now]
              or [t for t in (src.default_tables if src else []) if t in names]
              or (suggested if len(suggested) <= SUGGEST_ALL else []))
    beside = [s for e in connections(ctx.rt.project_dir).values() if (s := library.source(str(e.get("connector") or "")))]
    options = []
    for r in found:
        option = {"id": r["name"], "label": _table_label(src, r["name"], ctx.locale)}
        if src and src.one_table:
            option["label"] = _source_label(ctx) if len(found) == 1 else sheet_in(r["name"])
        known = _known_tables(ctx.data["source"]).get(r["name"]) or {}
        given = pick((src.tables.get(r["name"]) or {}).get("description"), ctx.locale) if src else ""
        words = ["" if src and (src.one_table or known) and not given else given or r.get("description") or ""]
        if known.get("group") and r["name"] not in src.tables:
            option["group"] = pick(known["group"], ctx.locale)
        if r.get("rows") is not None:
            words.append(ctx.t("choose_tables.rows", rows=num(r["rows"], ctx.locale)))
        option["description"] = " ".join(w for w in words if w)
        lost = [pick(t, ctx.locale) for t in library.questions_without(src, r["name"], beside)] if src else []
        if lost:
            option["without"] = ctx.t("choose_tables.without", questions=", ".join(lost))
        options.append(option)
    return make_step(
        "choose_tables", "choice", ctx.t("choose_tables.title"),
        body=ctx.t("choose_tables.skipped", tables=", ".join(skipped)) if skipped else None,
        props={"options": options, "multiple": True, "selected": chosen, "min": 1},
        actions=[action("continue", ctx.t("choose_tables.load"), "primary"), _back(ctx)],
    )


def _choose_tables_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        src = library.source(ctx.data["source"])
        return Go("credentials" if (src and src.fields) or ctx.data.get("config") else "choose_source")
    ctx.data["tables"] = list(answer.values.get("selected") or [])
    taken = _taken(ctx, list(names_here(_connector(ctx.data["source"]), ctx.data["tables"])))
    if taken:
        return Go("choose_tables", error=taken)
    if (src := library.source(ctx.data["source"])) and src.one_table:
        named = names_here(_connector(ctx.data["source"]), ctx.data["tables"])
        ctx.data["parts"] = [{"table": here, "label": sheet_in(there)} for here, there in named.items() if sheet_in(there)] or None
    return Go("loading")


def _taken(ctx: Ctx, tables: list[str]) -> str | None:
    """Why ``tables`` cannot be loaded: another source or an engineer has one of that name, and it would be replaced."""
    from havn.engine.wizard import warehouse

    recorded, mine = connections(ctx.rt.project_dir), ctx.data["connection"]
    wanted = {t.lower() for t in tables}
    for name, entry in recorded.items():
        both = sorted(wanted & {str(t).lower() for t in entry.get("tables") or []})
        if both and name != mine:
            return ctx.t("choose_tables.taken", tables=", ".join(both), source=source_label(name, entry, ctx.locale))
    own = {str(t).lower() for t in (recorded.get(mine) or {}).get("tables") or []}
    with ctx.rt.read_cursor() as cur:
        there = {t.lower() for t in warehouse.tables_in(cur, "landing")} if cur is not None else set()
    both = sorted((wanted - own) & there)
    return ctx.t("choose_tables.taken_engineer", tables=", ".join(both)) if both else None


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------


def _loading_step(ctx: Ctx) -> dict:
    return make_step("loading", "progress", ctx.t("loading.title"), props={"tasks": []})


def _resolve(config: dict, project_dir: Path) -> dict:
    """``${KEY}`` references to their values, in memory only."""
    from havn.engine.secrets import load_env

    env = load_env(project_dir)
    out = {}
    for k, v in config.items():
        m = _REF_RE.match(str(v)) if isinstance(v, str) else None
        out[k] = env.get(m.group(1), "") if m else v
    return out


def _stream_schedule(project_dir: Path, connection: str) -> str | None:
    from havn.config import read_raw_project
    from havn.engine.connector import _sanitize_name

    stream = (read_raw_project(Path(project_dir) / "project.yml").get("streams") or {}).get(f"sync-{_sanitize_name(connection)}")
    return stream.get("schedule") if isinstance(stream, dict) else None


def _only_on_request(project_dir: Path, connection: str, had: str | None = None) -> None:
    """Take the connector's own schedule off the stream ``setup_connector`` wrote.

    In the simple view a job says how often the data is loaded
    (:mod:`havn.engine.wizard.loading_times`). The stream's schedule would
    load it every night next to the job, also for "Only when I ask". One that
    an engineer has given it (``had``) stays.
    """
    from havn import yamlio
    from havn.engine.connector import _sanitize_name

    with yamlio.edit_yaml(Path(project_dir) / "project.yml") as raw:
        stream = (raw.get("streams") or {}).get(f"sync-{_sanitize_name(connection)}")
        if stream is not None and stream.get("schedule") != had:
            yamlio.set_value(stream, "schedule", had)


def _loading_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.wizard import failures

    connector = _connector(ctx.data["source"])
    handle.task("load", "running")
    handle.checkpoint(staged=True)
    ctx.data["staged"] = True
    if ctx.data["source"] == spreadsheet.CONNECTOR:
        config = spreadsheet.place(ctx, handle)
    else:
        config = ctx.data.get("config") or {}
    try:
        loaded = placing.stage(ctx, connector, config, list(ctx.data["tables"]))
    except placing.LoadFailed as e:
        message = _without_secrets(str(e), _resolve(config, ctx.rt.project_dir), {p.name for p in connector.params if p.secret})
        raise WizardProblem(failures.explain(connector.name, message, ctx.locale, source=_source_label(ctx))
                            or ctx.t("problem.run_failed", message=placing._scrub(message)))
    handle.check()
    refused = ctx.data.get("refused") or []
    if not loaded and refused:
        raise WizardProblem(ctx.t("source_done.refused", source=_source_label(ctx), tables=_table_labels(ctx, refused)))
    if not loaded:
        raise WizardProblem(ctx.t("source_error.no_rows", source=_source_label(ctx)))
    came = {t["name"].lower() for t in loaded}
    ctx.data["empty"] = [t for t in ctx.data["sources"] if t.lower() not in came and t not in refused]
    ctx.data["loaded"], ctx.data["test_server"] = loaded, _on_test_server(connector.name)
    if "leave_out" not in ctx.data:
        kept = _connections_raw(ctx).get("leave_out")
        ctx.data["leave_out"] = {str(t).lower(): list(c) for t, c in kept.items()} if isinstance(kept, dict) else {}
    ctx.data["review"] = _to_decide(ctx, loaded)
    if not ctx.data["review"]:
        _drop_left_out(ctx)
    handle.task("load", "done", ctx.t("choose_tables.rows", rows=num(sum(t["row_count"] for t in loaded), ctx.locale)))
    return "column_review" if ctx.data["review"] else _after_columns(ctx)


def _connections_raw(ctx: Ctx) -> dict:
    return spreadsheet._raw_connection(ctx.rt.project_dir, ctx.data["connection"])


def _drop_left_out(ctx: Ctx) -> None:
    """Take the columns nobody wants out of the staged file. The script never writes them again."""
    from havn.engine.database import connect
    from havn.engine.wizard import warehouse

    away = {t["name"]: ctx.data["leave_out"].get(t["name"].lower()) or [] for t in ctx.data["loaded"]}
    if not any(away.values()):
        return
    conn = connect(placing.folder(ctx.rt.project_dir, ctx.session.id) / "data.duckdb")
    try:
        for table, columns in away.items():
            warehouse.drop_columns(conn, "landing", table, columns)
    finally:
        conn.close()


def _needed_columns(ctx: Ctx, src: library.SourceDef | None, table: str) -> set[str]:
    """The columns of ``table`` that something havn makes reads, or that tell its rows apart. They cannot be left out."""
    config = ctx.data.get("config") or {}
    needed = {"id", *(str(config.get(k) or "").lower() for k in ("key", "cdc_column", "incremental_field")), *_connector(ctx.data["source"]).needs(table)}
    for f in src.pack_files if src else []:
        if re.search(rf"\blanding\.{re.escape(table.lower())}\b", f["content"].lower()):
            needed |= set(re.findall(r"\w+", f["content"].lower()))
    return needed


def _after_columns(ctx: Ctx) -> str:
    """Whether the answers there are have to be tried on the new tables before anything is put in place."""
    change = _change(ctx)
    if change.gone or change.other_books:
        built, reads = placing.behind(ctx, change)
        if reads or built - {f"bronze.{Path(p).stem}" for p in change.files}:
            return "trying"
    return "preparing"


def _change(ctx: Ctx) -> placing.Change:
    """What the staged tables do to the project when they are put in place."""
    from havn.engine.wizard.disconnect import _wizard_texts, digest

    project_dir, name = ctx.rt.project_dir, ctx.data["connection"]
    recorded, src = connections(project_dir), library.source(ctx.data["source"])
    entry, going = recorded.get(name) or {}, [n for n in ctx.data.get("replaces") or [] if n in recorded]
    tables = [t["name"] for t in ctx.data["loaded"]]
    files = spreadsheet.view_files(ctx) if ctx.data["source"] == spreadsheet.CONNECTOR else src.files_for(tables) if src else []
    out: dict[str, str | None] = {f["path"]: f["content"] for f in files}

    # A view whose tables are not loaded any more goes, unless somebody has made it theirs.
    made = _wizard_texts(project_dir)
    before = [f"transform/bronze/{str(v).split('.')[1]}.sql" for v in entry.get("views") or []]
    for other in [ctx.data["source"], *(str(recorded[n].get("connector")) for n in going[:1])]:
        before += [f["path"] for f in library.source(other).pack_files] if library.source(other) else []
    for path in before:
        file = project_dir / path
        if path not in out and file.is_file() and digest(file.read_text(encoding="utf-8")) in made.get(path, ()):
            out[path] = None

    lost = [str(t) for t in entry.get("tables") or [] if str(t).lower() not in {x.lower() for x in tables}]
    old, new = _company_before(ctx), ctx.data.get("company") or {}
    return placing.Change(
        connection=name, tables=tables, files=out, replaces=going,
        gone=lost + [str(t) for n in going for t in recorded[n].get("tables") or []],
        other_books=bool(going) or bool(old.get("id") and new.get("id") and _company_key(old) != _company_key(new)))


# ---------------------------------------------------------------------------
# trying, switch: what happens to the answers there are
# ---------------------------------------------------------------------------


def _trying_step(ctx: Ctx) -> dict:
    return make_step("trying", "progress", ctx.t("trying.title"), props={"tasks": []})


def _trying_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("try", "running")
    change = _change(ctx)
    tried = placing.try_answers(ctx, change)
    own = {f"bronze.{Path(p).stem}" for p, text in change.files.items() if text is not None} & set(tried["failed"])
    if own:
        raise WizardProblem(ctx.t("trying.failed", tables=", ".join(sorted(own))))
    ctx.data["tried"] = tried
    handle.task("try", "done")
    return "switch" if change.other_books or tried["gone"] or tried["left"] else "preparing"


def _switch_step(ctx: Ctx) -> dict:
    change, tried = _change(ctx), ctx.data["tried"]
    recorded = connections(ctx.rt.project_dir)

    def titles(kind: str) -> list[str]:
        return [pick(a["title"], ctx.locale) or a["slug"] for a in tried[kind]]

    gone = "gone" if change.other_books else "gone_tables"
    groups = [{"title": ctx.t(f"switch.{key}"), "items": titles(kind)}
              for kind, key in (("kept", "kept"), ("doubt", "doubt"), ("gone", gone)) if tried[kind]]
    if tried["left"]:
        groups.append({"title": ctx.t("remove.left"), "items": tried["left"]})
    if not change.other_books:
        return make_step(
            "switch", "message", ctx.t("switch.tables_title"),
            props={"tone": "info", "text": ctx.t("switch.tables_text"), "groups": groups},
            actions=[action("back", ctx.t("switch.tables_back"), "primary"), action("switch", ctx.t("switch.tables_confirm"), "secondary")])
    new = company_text(ctx.data.get("company"), ctx.locale) or _source_label(ctx)
    old = (source_label(change.replaces[0], recorded[change.replaces[0]], ctx.locale) if change.replaces
           else company_text(_company_before(ctx), ctx.locale) or _source_label(ctx))
    text = ctx.t("switch.text", old=old, new=new)
    if change.replaces[1:]:
        text += " " + ctx.t("switch.samples", samples=", ".join(source_label(n, recorded[n], ctx.locale) for n in change.replaces[1:]))
    return make_step(
        "switch", "message", ctx.t("switch.title", new=new), props={"tone": "info", "text": text, "groups": groups},
        actions=[action("switch", ctx.t("switch.confirm"), "primary"), action("keep", ctx.t("switch.keep", old=old), "quiet")])


def _switch_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "switch":
        return Go("preparing")
    if answer.action == "back":
        return Go("choose_sheets" if ctx.data["source"] == spreadsheet.CONNECTOR else "choose_tables")
    _abandon(ctx)
    return Go("cancelled")


# ---------------------------------------------------------------------------
# column_review
# ---------------------------------------------------------------------------


def column_review_tables(cur, loaded: list[dict], locale: str, entry: dict | None = None, *, decided: dict | None = None,
                         seen: dict[str, set[str]] | None = None) -> list[dict]:
    """The ``column_review`` tables for ``loaded``: detectors, and decisions already saved.

    ``entry`` is the recorded connection, which has the names a person gave a
    spreadsheet and its headers. ``decided`` has the decisions by table name when
    ``cur`` reads the staged file, which has none of its own, and ``seen`` the
    hidden columns that people see all the same.
    """
    from havn.engine.ai.gate import detect_columns, get_visibility, people_columns, people_may_see, treated_alike
    from havn.engine.wizard.copy import t as tr

    parts = {p["table"].lower(): p for p in spreadsheet.parts_of(entry or {})}
    src, tables = library.source(str((entry or {}).get("connector") or "")), []
    choices = {t["name"]: get_visibility(cur, t["schema"], t["name"]) if decided is None else decided.get(t["name"], {}) for t in loaded}
    detected = {t["name"]: detect_columns(cur, t["schema"], t["name"]) for t in loaded}
    treated_alike(detected, choices)
    for t in loaded:
        chosen, found = choices[t["name"]], detected[t["name"]]
        part = parts.get(t["name"].lower()) or {}
        columns = []
        people = people_columns(cur, t["schema"], t["name"]) if decided is None else (seen or {}).get(t["name"], set())
        suggested = people_may_see(t["name"], [c["column"] for c in found],
                                   {c["column"]: c["reason"] for c in found if c["suggested"] == "hide"})
        for c in found:
            col = {
                "name": c["column"],
                "type": c["type"],
                "suggested": c["suggested"],
                "visible": chosen.get(c["column"].lower(), c["suggested"] == "show"),
            }
            if c["column"].lower() not in chosen:
                # Hidden from the model until someone saves a choice, whatever is suggested.
                col["undecided"] = True
            if c["column"] in suggested if col.get("undecided") else c["column"].lower() in people:
                col["people"] = True
            if (part.get("columns") or {}).get(c["column"]):
                col["label"] = part["columns"][c["column"]]
            if c.get("reason"):
                col["reason"] = tr(f"reason.{c['reason']}", locale)
                col["reason_code"] = c["reason"]
            columns.append(col)
        tables.append({"schema": t["schema"], "name": t["name"],
                       "label": part.get("label") or (src and src.one_table and entry.get("label")) or _table_label(src, t["name"], locale),
                       "row_count": t["row_count"], "columns": columns})
    return tables


def _mark_empty(conn, tables: list[dict]) -> None:
    """``empty`` on the columns that have no value in any row. A service has many that a company never fills in."""
    from havn.engine.wizard import warehouse

    for t in tables:
        if t["row_count"] and t["columns"]:
            filled = warehouse.filled(conn, t["schema"], t["name"], [c["name"] for c in t["columns"]])
            for c in t["columns"]:
                if c["name"] not in filled:
                    c["empty"] = True


def _to_decide(ctx: Ctx, loaded: list[dict]) -> list[dict]:
    """The loaded tables that have a column nobody has decided on. Nobody is asked twice about the others."""
    from havn.engine.ai.gate import get_visibility, people_columns
    from havn.engine.database import connect

    with ctx.rt.read_cursor() as cur:
        decided = {t["name"]: get_visibility(cur, "landing", t["name"]) if cur is not None else {} for t in loaded}
        seen = {t["name"]: people_columns(cur, "landing", t["name"]) if cur is not None and decided[t["name"]] else set() for t in loaded}
    entry = {"connector": ctx.data["source"], "tables": [t["name"] for t in loaded], "parts": ctx.data.get("parts"),
             "label": ctx.data.get("label")}
    conn = connect(placing.folder(ctx.rt.project_dir, ctx.session.id) / "data.duckdb", read_only=True)
    try:
        tables = column_review_tables(conn, loaded, ctx.locale, entry, decided=decided, seen=seen)
        _mark_empty(conn, tables)
    finally:
        conn.close()
    src, again = library.source(ctx.data["source"]), False
    if _connector(ctx.data["source"]).can_leave_out:
        for t in tables:
            needed, away = _needed_columns(ctx, src, t["name"]), ctx.data["leave_out"].get(t["name"].lower()) or []
            for c in t["columns"]:
                c["optional"] = c["name"].lower() not in needed
                if c["optional"] and c["name"].lower() in {n.lower() for n in away}:
                    c["out"], again = True, True
    # Which tables are wanted is being changed: the columns that were left out can be taken back then.
    asked = again and ctx.data.get("choosing")
    return [t for t in tables if any((c.get("undecided") and not c.get("out")) or (asked and c.get("out")) for c in t["columns"])]


def _column_review_step(ctx: Ctx) -> dict:
    return make_step(
        "column_review", "column_review", spreadsheet.in_turn(ctx, ctx.t("column_review.title")),
        body=ctx.t("column_review.body", model=ctx.t("model.claude" if model_name(ctx.rt.config()) else "model.other")),
        props={"tables": ctx.data["review"], "labels": {"visible": ctx.t("visibility.visible"),
                                                        "hidden": ctx.t("visibility.hidden")}},
        actions=[action("save", ctx.t("column_review.save"), "primary")],
    )


def _column_review_handle(ctx: Ctx, answer: Answer) -> Go:
    # Written once the tables are in place, with the views built from them.
    ctx.data["decisions"], ctx.data["people"] = answer.values["decisions"], answer.values.get("people")
    ctx.data["reasons"] = {f"{t['schema']}.{t['name']}": {c["name"]: c.get("reason_code") for c in t["columns"]}
                           for t in ctx.data["review"]}
    for key, columns in (answer.values.get("leave_out") or {}).items():
        ctx.data["leave_out"][key.split(".", 1)[1].lower()] = columns
        ctx.data["decisions"][key] = {c: v for c, v in ctx.data["decisions"][key].items() if c not in columns}
        if ctx.data["people"]:
            ctx.data["people"][key] = [c for c in ctx.data["people"].get(key) or [] if c not in columns]
    _drop_left_out(ctx)
    return Go(_after_columns(ctx))


def _save_decisions(ctx: Ctx, src: library.SourceDef | None, username: str) -> None:
    """What was chosen for the loaded columns, and the same for the views made of them."""
    from havn.engine.ai.gate import set_visibility

    with ctx.rt.write_cursor() as cur:
        for key, decisions in (ctx.data.get("decisions") or {}).items():
            schema, table = key.split(".", 1)
            set_visibility(cur, schema, table, decisions, username, reasons=(ctx.data.get("reasons") or {}).get(key),
                           people=(ctx.data.get("people") or {}).get(key))
        if src and src.pack_visibility:
            apply_pack_visibility(cur, src, username)
        if ctx.data["source"] == spreadsheet.CONNECTOR:
            spreadsheet.apply_view_visibility(cur, {"views": [f"bronze.{p['table']}" for p in ctx.data["parts"]]}, username)


# ---------------------------------------------------------------------------
# preparing
# ---------------------------------------------------------------------------


def _preparing_step(ctx: Ctx) -> dict:
    return make_step("preparing", "progress", ctx.t("preparing.title"), props={"tasks": []})


def _preparing_tasks(ctx: Ctx) -> list[tuple[str, str]]:
    change = _change(ctx)
    tasks = [("place", "task.setup")]
    if change.files:
        tasks.append(("pack", "task.pack"))
    if change.files or placing.behind(ctx, change)[0]:
        tasks.append(("pack_build", "task.pack_build"))
    return [*tasks, ("finish", "task.finish")]


def _preparing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.wizard import disconnect, loading_times, warehouse

    rt, name = ctx.rt, ctx.data["connection"]
    username = str(ctx.user.get("username") or "local")
    src, before = library.source(ctx.data["source"]), connections(rt.project_dir).get(name) or {}
    _check_slot(ctx, src)
    change, tried = _change(ctx), ctx.data.get("tried") or {}
    handle.task("place", "running")

    known = {t.lower() for c in connections(rt.project_dir).values() for t in c.get("tables") or []}

    def build() -> None:
        _close(ctx, [t for t in change.tables if t.lower() not in known], username)
        _build(ctx, handle, change, tried, username)
        _save_decisions(ctx, src, username)

    try:
        placing.place(ctx, handle, change, build=build, commit=lambda: _record(ctx, handle, src, before))
    except BaseException:
        _open_again(ctx)
        raise

    # From here on the source is in place. What is left is tidying, and it is done even if the session is cancelled.
    if change.replaces:
        placing.take_over(ctx, change.replaces[0], name)
    if tried:
        placing.remove_failed(ctx, name, tried)
    for other in change.replaces:
        disconnect.remove_quietly(ctx, other)
    own = [t for t in before.get("tables") or [] if t in change.gone]
    if own:
        from havn.engine.ai.gate import forget_visibility

        views = [f"bronze.{Path(p).stem}" for p, text in change.files.items() if text is None]
        with rt.write_cursor() as cur:
            for relation in [*views, *(f"landing.{t}" for t in own)]:
                warehouse.drop_relation(cur, *relation.split(".", 1))
            forget_visibility(cur, [tuple(r.split(".", 1)) for r in [*views, *(f"landing.{t}" for t in own)]], username)
    placing.recheck(ctx, change)
    loading_times.start(rt.project_dir, rt.config(), name)
    placing.drop(rt.project_dir, ctx.session.id)
    ctx.data.pop("staged", None)
    ctx.data.pop("fresh", None)
    with rt.read_cursor() as cur:
        mine = name if ctx.data["source"] == spreadsheet.CONNECTOR else None
        ctx.data["matches"] = spreadsheet.matches(ctx, cur, mine) if mine or (src and src.provides) else []
    handle.task("finish", "done")
    if batch := ctx.data.get("batch"):
        batch["done"].append({"label": ctx.data["label"], "rows": sum(t["row_count"] for t in ctx.data["loaded"]), "connection": name,
                              "matches": ctx.data["matches"], "closed_to": ctx.data.get("closed_to") or []})
        if spreadsheet.next_file(ctx):
            return "reading"
    return "source_done"


def _check_slot(ctx: Ctx, src: library.SourceDef | None) -> None:
    """Asked again before anything is changed: another session may have connected one since the source was picked."""
    holder = _slot_holder(ctx.rt.project_dir, src)
    if not holder or holder.get("connection") in (ctx.data.get("replaces") or []):
        return
    name = holder.get("connection")
    if not name:
        raise WizardProblem(ctx.t("preparing.file_changed", path=holder["path"]))
    existing = source_label(name, connections(ctx.rt.project_dir)[name], ctx.locale)
    key = "preparing.second_accounting" if src.provides == "accounting.v1" else "preparing.second_provider"
    raise WizardProblem(ctx.t(key, existing=existing))


def _record(ctx: Ctx, handle: jobs.JobHandle, src: library.SourceDef | None, before: dict) -> None:
    """Write the connection, its script and its login, and remember what the wizard needs to know about it."""
    from havn.engine.connector import setup_connector
    from havn.engine.database import log_run
    from havn.engine.wizard.disconnect import digest

    handle.task("finish", "running")
    rt, name = ctx.rt, ctx.data["connection"]
    is_sheet = ctx.data["source"] == spreadsheet.CONNECTOR
    config = spreadsheet.config(ctx) if is_sheet else _resolve(ctx.data.get("config") or {}, rt.project_dir)
    tables = [t["name"] for t in ctx.data["loaded"]]
    secret = {p.name for p in _connector(ctx.data["source"]).params if p.secret}
    had = _stream_schedule(rt.project_dir, name)
    there = ctx.data.get("sources") or {}
    result = setup_connector(rt.project_dir, ctx.data["source"], name, config, tables=[there.get(t.lower(), t) for t in tables], schedule=None, replace=True,
                             leave_out=ctx.data.get("leave_out"))
    if result.get("status") != "success":
        message = _without_secrets(str(result.get("error") or ""), config, secret)
        raise WizardProblem(ctx.t("problem.run_failed", message=placing._scrub(message)))
    _only_on_request(rt.project_dir, name, had)
    script = str(result["script_path"])
    entry = {"connector": ctx.data["source"], "script": script, "tables": tables,
             "script_sha": digest((rt.project_dir / script).read_text(encoding="utf-8"))}
    given = ctx.data["label"] if src and src.many else (connections(rt.project_dir).get(name) or {}).get("label")
    if given:
        entry["label"] = given
    if ctx.data.get("company"):
        entry["company"] = ctx.data["company"]
    if ctx.data.get("test_server"):
        entry["test_server"] = True
    if not is_sheet and ctx.data.get("parts"):
        entry["parts"] = [p for p in ctx.data["parts"] if p["table"] in tables]
    if is_sheet:
        entry = spreadsheet.record(ctx, entry)
        spreadsheet.drop_old_file(rt.project_dir, before, entry)
    _record_connection(rt.project_dir, name, entry)
    if src and src.provides:
        _record_provider(rt.project_dir, src.provides, {
            "connector": src.connector, "connection": name, "label": pick(src.label, ctx.locale)})
    # setup_connector has put the login under the connection's own key.
    _drop_secrets(ctx, ctx.data.pop("unfinished", None) or [])
    rt.invalidate()
    with rt.write_cursor() as cur:
        # The load ran in a file of its own. This is where the history and the home page look for it.
        log_run(cur, "ingest", Path(script).name, "success", rows_affected=sum(t["row_count"] for t in ctx.data["loaded"]))


def _build(ctx: Ctx, handle: jobs.JobHandle, change: placing.Change, tried: dict, username: str) -> None:
    """Put the bronze files in place and build everything that reads the new tables.

    A source that is new is verified like any other change. For one that takes
    over, the views may read columns the old tables do not have, so there is
    nothing to compare with; the answers have been tried on it instead.
    """
    if change.files:
        first = not change.gone and not _is_connected(ctx)
        _apply_files(ctx, handle, change.files, _source_label(ctx), username, verify=first)
    built, reads = placing.behind(ctx, change)
    models = placing._models(ctx.rt.project_dir, ctx.rt.config())
    targets = [models[n].full_name for n in sorted(built - set(tried.get("failed") or []))]
    if not targets:
        return
    handle.task("pack_build", "running")
    run = handle.wait_for_gate(lambda: ctx.rt.run_transform(targets), ctx.t("progress.waiting_gate"), "pack_build")
    if run.get("status") != "success":
        failed = {str(n).lower() for n in run.get("failed") or []}
        ours = {f"bronze.{Path(p).stem}" for p in change.files} | {str(m).lower() for a in reads for m in a.get("models") or []}
        # A model an engineer has left broken is not a reason to keep the source out.
        if not failed or failed & ours:
            raise WizardProblem(ctx.t("problem.run_failed", message=placing._scrub(run.get("error") or ", ".join(sorted(failed)))))
    handle.task("pack_build", "done")


def _apply_files(ctx: Ctx, handle: jobs.JobHandle, files: dict[str, str | None], title: str, username: str, *, verify: bool) -> None:
    """Put model files in the project through a change set."""
    from havn.engine.changesets import (
        ChangeSetError,
        apply_change_set,
        create_change_set,
    )

    rt = ctx.rt
    handle.task("pack", "running")
    proposals = [
        {"path": p, "content": text} for p, text in files.items()
        if not ((rt.project_dir / p).is_file() and text is not None
                and library.same_content((rt.project_dir / p).read_text(encoding="utf-8"), text))
    ]
    if proposals:
        try:
            cs = create_change_set(rt.project_dir, proposals, source="wizard", title=title)
        except ChangeSetError as e:
            raise WizardProblem(placing._scrub(e))
        ctx.data["pack_change_set"] = cs.id
        if verify:
            cs = rt.verify(cs.id, str(ctx.user.get("role") or "admin"))
            report = cs.report or {}
            if not report.get("ok"):
                failed = "; ".join(placing._scrub(c.get("summary") or c.get("name")) for c in report.get("checks") or []
                                   if c.get("status") == "fail")
                raise WizardProblem(ctx.t("problem.run_failed", message=failed))
        apply_change_set(rt.project_dir, cs.id, force=not verify, user=username)
        rt.invalidate()
    handle.task("pack", "done")


def apply_pack_visibility(cur, src: library.SourceDef, username: str) -> None:
    """Bronze visibility from the landing decisions the pack's columns come from."""
    from havn.engine.ai.gate import get_visibility, set_visibility

    landing: dict[str, dict[str, bool]] = {}
    for cols in src.pack_visibility.values():
        for origins in cols.values():
            for origin in origins:
                schema, table, _ = str(origin).split(".")
                key = f"{schema}.{table}"
                if key not in landing:
                    landing[key] = get_visibility(cur, schema, table)
    for view, decisions in library.pack_visibility(src, landing).items():
        if not any(landing[str(o).rsplit(".", 1)[0]] for origins in src.pack_visibility[view].values() for o in origins):
            continue  # its tables are not loaded
        schema, table = view.split(".", 1)
        set_visibility(cur, schema, table, decisions, username, reasons={c: "pack" for c in decisions})


# ---------------------------------------------------------------------------
# source_done, unsupported
# ---------------------------------------------------------------------------


def _close(ctx: Ctx, tables: list[str], username: str) -> None:
    """Before anything is made from the new tables, they are closed to the people who are limited elsewhere."""
    from havn.engine.row_policies import load_row_policies
    from havn.engine.wizard import who_sees

    _open_again(ctx)
    with ctx.rt.write_cursor() as cur:
        had = {p["id"] for p in load_row_policies(cur)}
        people = who_sees.close(cur, [f"landing.{t}" for t in tables], username)
        ctx.data["closed"] = [p["id"] for p in load_row_policies(cur) if p["id"] not in had]
    ctx.data["closed_to"] = [u["display_name"] or u["username"] for u in people]


def _open_again(ctx: Ctx) -> None:
    """Takes back what :func:`_close` wrote, for tables that were not put in place after all."""
    from havn.engine.row_policies import delete_row_policy

    if made := ctx.data.pop("closed", None):
        with ctx.rt.write_cursor() as cur:
            for policy in made:
                delete_row_policy(cur, policy)


def _closed_to(ctx: Ctx) -> str | None:
    """Told on the last step: who does not see the new source, with their names to an administrator."""
    names = ctx.data.get("closed_to")
    if not names:
        return None
    if ctx.user.get("role") != "admin":
        return ctx.t("source_done.closed")
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {ctx.t('names.and')} {names[-1]}"
    return ctx.t("source_done.closed_to", names=listed)


def _files_done(ctx: Ctx, batch: dict) -> str:
    """What the last step says after several files."""
    done = batch["done"]
    ctx.data["matches"] = [m for d in done for m in d["matches"] or []]
    ctx.data["closed_to"] = list(dict.fromkeys(n for d in done for n in d["closed_to"]))
    files = [ctx.t("source_done.sheets_one", label=d["label"], rows=num(d["rows"], ctx.locale)) for d in done]
    text = ctx.t("source_done.sheets", files=files[0] if len(files) == 1 else f"{', '.join(files[:-1])} {ctx.t('names.and')} {files[-1]}")
    return text + (" " + ctx.t("source_done.sheets_skipped", files=", ".join(batch["skipped"])) if batch["skipped"] else "")


def _source_done_step(ctx: Ctx) -> dict:
    from havn.engine.wizard import answers, loading_times
    from havn.engine.wizard.meeting_schedule import scheduler_runs

    loaded = ctx.data.get("loaded") or []
    text = ctx.t("source_done.sheet" if ctx.data["source"] == spreadsheet.CONNECTOR else "source_done.text", rows=num(sum(t["row_count"] for t in loaded), ctx.locale),
                 tables=len(loaded), source=_source_label(ctx))
    if batch := ctx.data.get("batch"):
        text = _files_done(ctx, batch)
    company = company_text(ctx.data.get("company"), ctx.locale)
    if company:
        text = ctx.t("source_done.company", company=company) + " " + text
    if ctx.data.get("matches"):
        text += " " + spreadsheet.match_text(ctx)
    if ctx.data.get("test_server") and not _showcase(ctx):
        text = ctx.t("source.test_server", source=_source_label(ctx)) + " " + text
    if ctx.data.get("empty"):
        text += " " + ctx.t("source_done.empty", tables=_table_labels(ctx, ctx.data["empty"]))
    if ctx.data.get("refused"):
        text += " " + ctx.t("source_done.refused", source=_source_label(ctx), tables=_table_labels(ctx, ctx.data["refused"]))
    if ctx.data.get("partial"):
        text += " " + ctx.t("source_done.partial", rows=num(ctx.data["partial"]["rows"], ctx.locale))
    if closed_to := _closed_to(ctx):
        text += " " + closed_to
    props: dict = {"tone": "success", "text": text}
    if (loading_times.of_sources(ctx.rt.project_dir).get(str(ctx.data.get("connection"))) or {}).get("selected") == "daily":
        with ctx.rt.read_cursor() as cur:
            asleep = cur is not None and not scheduler_runs(cur)
        props.update({"asleep": True} if asleep else {"text": f"{text} {ctx.t('source_done.daily')}"})
    asked = bool(answers.list_answers(ctx.rt.project_dir))
    actions = [action("ask", ctx.t("source_done.ask_more" if asked else "source_done.ask"), "primary"),
               action("another", ctx.t("source_done.another"), "secondary"),
               action("home", ctx.t("action.home"), "quiet", href="/simple")]
    return make_step("source_done", "message", ctx.t("source_done.sheets_title" if batch else "source_done.title"), props=props, actions=actions)


def _source_done_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    kind = "new_question" if answer.action == "ask" else "new_source"
    try:
        nxt = flows.create(ctx.rt, kind, ctx.user, ctx.locale)
    except KeyError:
        return Go("source_done")
    return Go("@session", session=nxt)


def _unsupported_step(ctx: Ctx) -> dict:
    """What havn cannot load by itself, and the two ways that remain: a file, or the system's API."""
    title, api = ctx.t("unsupported.title"), True
    if ctx.data.get("package"):
        source = _source_label(ctx)
        title, api = ctx.t("unsupported.package_title", source=source), False
        text = ctx.t("unsupported.package", source=source, package=ctx.data["package"])
    elif _is_webhook(ctx.data.get("typed")):
        text, api = ctx.t("unsupported.webhook"), False
    else:
        text = ctx.t("unsupported.text", typed=str(ctx.data.get("typed") or "")[:80])
    actions = [action("upload", ctx.t("unsupported.upload"), "primary")]
    if api:
        actions.append(action("api", ctx.t("unsupported.api"), "secondary"))
    props = {"tone": "info", "text": text}
    if ctx.data.get("not_asked"):
        props["details"] = ctx.data["not_asked"]
    return make_step("unsupported", "message", title, props=props,
                     actions=[*actions, action("back", ctx.t("unsupported.back"), "quiet")])


def _unsupported_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        ctx.data.clear()
        return Go("choose_source")
    return _pick_source(ctx, spreadsheet.CONNECTOR if answer.action == "upload" else "rest_api")


def _identifiers(ctx: Ctx) -> list[str]:
    out = [ctx.data.get("source") or "", ctx.data.get("connection") or ""]
    out += list(ctx.data.get("tables") or [])
    return [x for x in out if x]


_STATES = {
    "choose_source": State("choose_source", _choose_source_step, _choose_source_handle, index=1),
    "choose_more": State("choose_more", _choose_more_step, _choose_more_handle, index=1, unused=True),
    "slot_taken": State("slot_taken", _slot_taken_step, _slot_taken_handle, index=1),
    "identify": State("identify", _identify_step, job=_identify_job,
                      tasks=lambda ctx: [("identify", "task.identify")], index=1),
    "credentials": State("credentials", _credentials_step, _credentials_handle, index=2),
    "upload": State("upload", spreadsheet.upload_step, spreadsheet.upload_handle, index=2, unused=True),
    "reading": State("reading", spreadsheet.reading_step, job=spreadsheet.reading_job,
                     tasks=lambda ctx: [("read", "task.read_file")], index=2),
    "choose_company": State("choose_company", _choose_company_step, _choose_company_handle, index=2),
    "other_company": State("other_company", _other_company_step, _other_company_handle, index=2),
    "choose_tables": State("choose_tables", _choose_tables_step, _choose_tables_handle, index=3),
    "choose_sheets": State("choose_sheets", spreadsheet.choose_sheets_step, spreadsheet.choose_sheets_handle, index=3),
    "preview": State("preview", spreadsheet.preview_step, spreadsheet.preview_handle, index=3),
    "loading": State("loading", _loading_step, job=_loading_job, tasks=lambda ctx: [("load", "task.load")], index=4),
    "column_review": State("column_review", _column_review_step, _column_review_handle, index=5),
    "trying": State("trying", _trying_step, job=_trying_job, tasks=lambda ctx: [("try", "task.try")], index=5),
    "switch": State("switch", _switch_step, _switch_handle, index=5),
    "preparing": State("preparing", _preparing_step, job=_preparing_job, tasks=_preparing_tasks, index=6),
    "source_done": State("source_done", _source_done_step, _source_done_handle, terminal=True),
    "ask_admin": State("ask_admin", _ask_admin_step, _ask_admin_handle, index=1, unused=True),
    "asked_admin": State("asked_admin", _asked_admin_step, terminal=True),
    "unsupported": State("unsupported", _unsupported_step, _unsupported_handle, index=1, unused=True),
}


def _flow(kind: str, begin: Callable[[Ctx, str], str]) -> Flow:
    return register_flow(Flow(
        kind=kind,
        start="choose_source",
        total=6,
        allowed=may_change,
        forbidden_key="needs_admin",
        identifiers=_identifiers,
        begin=begin,
        abandon=_abandon,
        states=dict(_STATES),
    ))


FLOW = _flow("new_source", _begin)
TABLES_FLOW = _flow("source_tables", _begin_tables)
