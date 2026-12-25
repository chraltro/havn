"""Flow ``new_source``: connect a data source, load it, decide what the model may see.

choose_source → (identify) → credentials → choose_tables → loading →
column_review → preparing → source_done, with unsupported and problem.
A spreadsheet goes upload → reading → preview instead of credentials; those
states are in ``spreadsheet.py``.

``identify`` is the job state that runs the routing call when the user typed
the source's name instead of picking one: a handler never calls a model.
Nothing in this flow calls a model when an option is picked.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from havn.engine.wizard import jobs, library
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
from havn.engine.wizard.flows import spreadsheet
from havn.engine.wizard.steps import action, make_step

_REF_RE = re.compile(r"^\$\{([A-Z0-9_]+)\}$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _offered() -> list[library.SourceDef]:
    """Library sources whose connector is installed: the samples, Tripletex, spreadsheets, the rest."""
    from havn.engine.connector import CONNECTORS, _ensure_connectors_loaded

    _ensure_connectors_loaded()
    found = [s for s in library.sources().values() if s.connector in CONNECTORS]
    first = ("demo_accounting", "demo_webshop", "tripletex", spreadsheet.CONNECTOR)
    return sorted(found, key=lambda s: (first.index(s.connector) if s.connector in first else len(first), s.connector))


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
    return pick(src.label, locale) if src else name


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


def _pick_source(ctx: Ctx, connector: str) -> Go:
    ctx.data.clear()
    ctx.data["source"] = connector
    if connector == spreadsheet.CONNECTOR:
        return Go("upload")
    ctx.data["connection"] = _connection_name(ctx, connector)
    if _slot_holder(ctx.rt.project_dir, library.source(connector)):
        return Go("slot_taken")
    return _start_source(ctx)


def _begin(ctx: Ctx, name: str) -> str:
    """A session that loads source ``name`` again: a new file for a spreadsheet, the login for the others."""
    entry = connections(ctx.rt.project_dir)[name]
    if entry.get("connector") != spreadsheet.CONNECTOR:
        return _pick_source(ctx, str(entry.get("connector"))).state
    ctx.data.update({"source": spreadsheet.CONNECTOR, "connection": name, "label": source_label(name, entry, ctx.locale),
                     "replacing": True})
    return "upload"


def _start_source(ctx: Ctx) -> Go:
    connector = ctx.data["source"]
    conn = _connector(connector)
    src = library.source(connector)
    if (src and src.fields) or any(p.required and p.default is None for p in conn.params):
        return Go("credentials")
    discovered = [r.name for r in conn.discover({})]
    defaults = [t for t in (src.default_tables if src else []) if t in discovered]
    ctx.data["config"] = {}
    ctx.data["tables"] = defaults or discovered
    return Go("loading")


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


def _choose_source_step(ctx: Ctx) -> dict:
    options = []
    for src in _offered():
        desc = ctx.t("choose_source.demo_description") if src.connector == "demo_accounting" else pick(src.description, ctx.locale)
        options.append({"id": src.connector, "label": pick(src.label, ctx.locale), "description": desc})
    return make_step(
        "choose_source", "choice", ctx.t("choose_source.title"),
        props={"options": options, "multiple": False, "selected": [], "text": ctx.data.get("typed")},
        actions=[action("continue", ctx.t("action.continue"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("choose_source.placeholder")},
    )


def _choose_source_handle(ctx: Ctx, answer: Answer) -> Go:
    selected = answer.values.get("selected") or []
    if selected:
        try:
            return _pick_source(ctx, selected[0])
        except WizardProblem as e:
            return Go("choose_source", error=e.message)
    ctx.data.clear()
    ctx.data["typed"] = answer.text
    return Go("identify")


# ---------------------------------------------------------------------------
# slot_taken, clearing: one set of accounts at a time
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
    entry = connections(project_dir)[name]
    existing = source_label(name, entry, ctx.locale)
    ctx.data["clear"], ctx.data["clear_label"] = name, existing
    if not str(entry.get("connector")).startswith("demo_"):
        return make_step(
            "slot_taken", "message", title,
            props={"tone": "info", "text": ctx.t("slot_taken.other", existing=existing, source=source)},
            actions=[action("sources", ctx.t("slot_taken.sources"), "primary", href="/simple/sources"), back])
    removal = disconnect.plan(project_dir, ctx.rt.config(), name)
    if removal.blocked:
        return make_step("slot_taken", "message", title, actions=[back],
                         props={"tone": "info", "text": ctx.t(removal.blocked, source=existing)})
    return make_step(
        "slot_taken", "message", title,
        props={"tone": "info", "text": ctx.t("slot_taken.sample", existing=existing, source=source),
               "groups": disconnect.groups(ctx, removal)},
        actions=[action("clear", ctx.t("slot_taken.clear", existing=existing), "primary"), back])


def _slot_taken_handle(ctx: Ctx, answer: Answer) -> Go:
    return Go("clearing" if answer.action == "clear" else "choose_source")


def _clearing_step(ctx: Ctx) -> dict:
    return make_step("clearing", "progress", ctx.t("clearing.title", existing=ctx.data["clear_label"]), props={"tasks": []})


def _clearing_tasks(ctx: Ctx) -> list[tuple[str, str]]:
    from havn.engine.wizard.disconnect import TASKS

    return TASKS


def _clearing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.wizard import disconnect

    disconnect.remove(ctx, handle, ctx.data["clear"])
    return _start_source(ctx).state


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
    with ctx.rt.write_cursor() as cur:
        out = llm.call(
            "route_source", system=prompts.ROUTE_SOURCE, payload=payload, schema=prompts.ROUTE_SOURCE_SCHEMA,
            session=ctx.session, conn=cur, tier="router", provider=ctx.rt.provider,
            cap=wizard.monthly_token_cap,
        )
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
        "placeholder": p.example,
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
    for f in src.fields:
        field = _field_for(params[f["name"]], ctx.locale, kept)
        field["label"] = pick(f["label"], ctx.locale)
        field["help"] = pick(f.get("help"), ctx.locale) if f.get("help") else None
        field["required"] = bool(f.get("required"))
        out.append(field)
    return out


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
    again = ctx.data["connection"] in connections(ctx.rt.project_dir)
    guide = _guide(library.source(ctx.data["source"]), ctx.locale)
    if guide:
        props["guide"] = guide
    label = _source_label(ctx)
    body = [ctx.t("source.test_server", source=label)] if _on_test_server(ctx.data["source"]) else []
    body.append(ctx.t("credentials.body"))
    if again:
        body.append(ctx.t("credentials.again", source=label))
    return make_step(
        "credentials", "form", ctx.t("credentials.title", source=label),
        body=" ".join(body),
        props=props,
        actions=[
            action("test", ctx.t("credentials.test"), "primary"),
            _back(ctx),
        ],
    )


def _credentials_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.ai.gate import scrub_text
    from havn.engine.connector import discover_connector

    if answer.action == "back":
        return Go("choose_source")
    connector = _connector(ctx.data["source"])
    secret_names = {p.name for p in connector.params if p.secret}
    values = dict(answer.values.get("fields") or {})
    ctx.data["kept"] = {k: v for k, v in values.items() if k not in secret_names}
    result = _login(ctx, values)
    own = result.get("company") if result.get("success") else None
    # The company the login belongs to can be among the clients too; it is one company, with the user name "0".
    home = (result.get("company") or {}).get("id")
    clients = [c for c in result.get("clients") or [] if home is None or str(c["id"]) != str(home)]
    companies = [*([{**own, "id": "0"}] if own else []), *clients]
    if not result.get("success") and not companies:
        return Go("credentials", error=_login_error(ctx, result, values))
    try:
        discovered = discover_connector(ctx.data["source"], values)
    except Exception as e:  # noqa: BLE001 - shown to the user, scrubbed
        message = _without_secrets(str(e), values, secret_names)
        return Go("credentials", error=ctx.t("credentials.failed", message=scrub_text(message, list(values))))
    _store_login(ctx, values, secret_names)
    ctx.data["discovered"] = discovered
    ctx.data["companies"], ctx.data["company"] = companies, own
    if len(companies) > 1:
        return Go("choose_company")
    if not result.get("success"):
        return _take_company(ctx, companies[0]["id"])
    return _logged_in(ctx)


def _login(ctx: Ctx, values: dict) -> dict:
    """The connector's test result, with ``company`` and ``clients`` from one that can tell whose books it opens."""
    from havn.engine.connector import test_connector, validate_connector_config

    connector = _connector(ctx.data["source"])
    if not hasattr(connector, "account") or validate_connector_config(connector, values):
        return test_connector(ctx.data["source"], values)
    return connector.account(values)


def _without_secrets(message: str, values: dict, secret_names) -> str:
    for name in secret_names:
        if values.get(name):
            message = message.replace(str(values[name]), "<secret>")
    return message


def _login_error(ctx: Ctx, result: dict, values: dict) -> str:
    from havn.engine.ai.gate import scrub_text

    src = library.source(ctx.data["source"])
    known = src.errors.get(str(result.get("code"))) if src else None
    if known:
        return pick(known, ctx.locale)
    secret_names = {p.name for p in _connector(ctx.data["source"]).params if p.secret}
    message = _without_secrets(str(result.get("error") or ""), values, secret_names)
    return ctx.t("credentials.failed", message=scrub_text(message, list(values)) or ctx.t("problem.unexpected"))


def _store_login(ctx: Ctx, values: dict, secret_names) -> None:
    """Secrets to the secret store, everything else and references to them to the session.

    A connection that already loads keeps its own login until the new one has
    been set up: the user can still say no, and its schedule runs meanwhile.
    """
    from havn.engine.secrets import set_secret

    again = ctx.data["connection"] in connections(ctx.rt.project_dir)
    config, unfinished = {}, []
    for name, value in values.items():
        if name not in secret_names:
            config[name] = value
            continue
        key = _secret_key(ctx.data["connection"], name)
        if again:
            key = pending_key(key)
            unfinished.append(key)
        set_secret(ctx.rt.project_dir, key, str(value))
        config[name] = f"${{{key}}}"
    ctx.data["config"], ctx.data["unfinished"] = config, unfinished


def _drop_unfinished(ctx: Ctx) -> None:
    from havn.engine.secrets import delete_secret

    for key in ctx.data.pop("unfinished", None) or []:
        delete_secret(ctx.rt.project_dir, key)


def _abandon(ctx: Ctx) -> None:
    _drop_unfinished(ctx)
    spreadsheet.drop_unfinished(ctx)


def _logged_in(ctx: Ctx) -> Go:
    """On to the tables, unless the login is for another company than the source holds now."""
    company = ctx.data.get("company") or {}
    before = _company_before(ctx)
    if company.get("id") and before.get("id") and _company_key(company) != _company_key(before):
        return Go("other_company")
    return _to_tables(ctx)


def _to_tables(ctx: Ctx) -> Go:
    src = library.source(ctx.data["source"])
    found = [r["name"] for r in ctx.data.get("discovered") or []]
    if src and set(found) <= src.pack_reads():
        # Without any one of them the pack cannot be built: there is nothing to choose.
        ctx.data["tables"] = found
        return Go("loading")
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
        return _to_tables(ctx)
    _drop_unfinished(ctx)
    return Go("cancelled" if answer.action == "keep" else "credentials")


# ---------------------------------------------------------------------------
# choose_tables
# ---------------------------------------------------------------------------


def _choose_tables_step(ctx: Ctx) -> dict:
    src = library.source(ctx.data["source"])
    found = ctx.data.get("discovered") or []
    names = [r["name"] for r in found]
    defaults = [t for t in (src.default_tables if src else []) if t in names] or names
    options = [{"id": r["name"], "label": r["name"], "description": r.get("description") or None} for r in found]
    return make_step(
        "choose_tables", "choice", ctx.t("choose_tables.title"),
        props={"options": options, "multiple": True, "min": 1, "max": max(len(options), 1),
               "selected": defaults},
        actions=[action("continue", ctx.t("action.continue"), "primary"), _back(ctx)],
    )


def _choose_tables_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "back":
        return Go("credentials")
    ctx.data["tables"] = list(answer.values.get("selected") or [])
    return Go("loading")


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


def _only_on_request(project_dir: Path, connection: str) -> None:
    """Take the connector's own schedule off the stream ``setup_connector`` wrote.

    In the simple view the user picks how often the data is loaded when an
    answer is saved, and that choice becomes a job. The stream's schedule
    would load it every night next to the job, also for "Only when I ask".
    """
    from havn import yamlio
    from havn.engine.connector import _sanitize_name

    with yamlio.edit_yaml(Path(project_dir) / "project.yml") as raw:
        stream = (raw.get("streams") or {}).get(f"sync-{_sanitize_name(connection)}")
        if stream is not None and stream.get("schedule") is not None:
            yamlio.set_value(stream, "schedule", None)


def _loading_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.ai.gate import scrub_text
    from havn.engine.connector import _sanitize_name, setup_connector
    from havn.engine.wizard import warehouse
    from havn.engine.wizard.disconnect import digest

    rt = ctx.rt
    handle.task("setup", "running")
    if ctx.data["source"] == spreadsheet.CONNECTOR:
        config = spreadsheet.place(ctx, handle)
    else:
        config = _resolve(ctx.data.get("config") or {}, rt.project_dir)
    test_server = _on_test_server(ctx.data["source"])
    result = setup_connector(
        rt.project_dir, ctx.data["source"], ctx.data["connection"], config,
        tables=list(ctx.data.get("tables") or []) or None, schedule=None,
    )
    if result.get("status") != "success":
        secret = {p.name for p in _connector(ctx.data["source"]).params if p.secret}
        message = _without_secrets(str(result.get("error") or ""), config, secret)
        raise WizardProblem(ctx.t("problem.run_failed", message=scrub_text(message, list(config))))
    _only_on_request(rt.project_dir, ctx.data["connection"])
    if ctx.data.get("unfinished"):
        # setup_connector has put the login under the connection's own key.
        secret = {p.name for p in _connector(ctx.data["source"]).params if p.secret}
        ctx.data["config"] = {k: f"${{{_secret_key(ctx.data['connection'], k)}}}" if k in secret else v
                              for k, v in ctx.data["config"].items()}
        handle.checkpoint(config=ctx.data["config"])
        _drop_unfinished(ctx)
    rt.invalidate()
    ctx.data["tables"] = list(result.get("tables") or ctx.data.get("tables") or [])
    ctx.data["script"] = Path(result.get("script_path") or f"ingest/connector_{_sanitize_name(ctx.data['connection'])}.py").name
    handle.task("setup", "done")

    handle.task("load", "running")
    rel = f"ingest/{ctx.data['script']}"
    script_sha = digest((rt.project_dir / rel).read_text(encoding="utf-8"))
    run = handle.wait_for_gate(lambda: rt.run_script(rel, ctx.user), ctx.t("progress.waiting_gate"), "load")
    if run.get("status") != "success":
        raise WizardProblem(ctx.t("problem.run_failed", message=scrub_text(str(run.get("error") or ""), [])))
    handle.task("load", "done")

    handle.task("count", "running")
    loaded = []
    with rt.read_cursor() as cur:
        for name in ctx.data["tables"]:
            if warehouse.table_exists(cur, "landing", name):
                loaded.append({"schema": "landing", "name": name, "row_count": warehouse.row_count(cur, "landing", name)})
    if not loaded:
        raise WizardProblem(ctx.t("problem.run_failed", message="no tables were loaded"))
    ctx.data["loaded"] = loaded
    entry = {"connector": ctx.data["source"], "script": rel, "tables": [t["name"] for t in loaded],
             "script_sha": script_sha}
    if ctx.data.get("company"):
        entry["company"] = ctx.data["company"]
    if test_server:
        entry["test_server"] = True
    ctx.data["test_server"] = test_server
    if ctx.data["source"] == spreadsheet.CONNECTOR:
        entry = spreadsheet.record(ctx, entry)
        spreadsheet.drop_old_file(rt.project_dir, connections(rt.project_dir).get(ctx.data["connection"]) or {}, entry)
    _record_connection(rt.project_dir, ctx.data["connection"], entry)
    handle.task("count", "done", num(sum(t["row_count"] for t in loaded), ctx.locale))
    return "column_review"


# ---------------------------------------------------------------------------
# column_review
# ---------------------------------------------------------------------------


def column_review_tables(cur, loaded: list[dict], locale: str, entry: dict | None = None) -> list[dict]:
    """The ``column_review`` tables for ``loaded``: detectors, and decisions already saved.

    ``entry`` is the recorded connection; a spreadsheet's has the user's name for it and its headers.
    """
    from havn.engine.ai.gate import detect_columns, get_visibility
    from havn.engine.wizard.copy import t as tr

    tables, headers = [], (entry or {}).get("columns") or {}
    for t in loaded:
        decided = get_visibility(cur, t["schema"], t["name"])
        columns = []
        for c in detect_columns(cur, t["schema"], t["name"]):
            col = {
                "name": c["column"],
                "type": c["type"],
                "suggested": c["suggested"],
                "visible": decided.get(c["column"].lower(), c["suggested"] == "show"),
            }
            if headers.get(c["column"]):
                col["label"] = headers[c["column"]]
            if c.get("reason"):
                col["reason"] = tr(f"reason.{c['reason']}", locale)
                col["reason_code"] = c["reason"]
            columns.append(col)
        tables.append({"schema": t["schema"], "name": t["name"],
                       "label": (entry or {}).get("label") or t["name"],
                       "row_count": t["row_count"], "columns": columns})
    return tables


def _column_review_step(ctx: Ctx) -> dict:
    with ctx.rt.read_cursor() as cur:
        tables = column_review_tables(cur, ctx.data.get("loaded") or [], ctx.locale,
                                      connections(ctx.rt.project_dir).get(ctx.data["connection"]))
    return make_step(
        "column_review", "column_review", ctx.t("column_review.title"),
        body=ctx.t("column_review.body"),
        props={"tables": tables, "labels": {"visible": ctx.t("visibility.visible"),
                                            "hidden": ctx.t("visibility.hidden")}},
        actions=[action("save", ctx.t("column_review.save"), "primary")],
    )


def _column_review_handle(ctx: Ctx, answer: Answer) -> Go:
    reasons = {}
    for t in ctx.session.step["props"]["tables"]:
        key = f"{t['schema']}.{t['name']}"
        reasons[key] = {c["name"]: c.get("reason_code") for c in t["columns"]}
    ctx.data["decisions"] = answer.values["decisions"]
    ctx.data["reasons"] = reasons
    return Go("preparing")


# ---------------------------------------------------------------------------
# preparing
# ---------------------------------------------------------------------------


def _preparing_step(ctx: Ctx) -> dict:
    return make_step("preparing", "progress", ctx.t("preparing.title"), props={"tasks": []})


def _preparing_tasks(ctx: Ctx) -> list[tuple[str, str]]:
    tasks = [("visibility", "task.save_visibility")]
    src = library.source(ctx.data["source"])
    if src and (src.pack_files or src.connector == spreadsheet.CONNECTOR):
        tasks += [("pack", "task.pack"), ("pack_build", "task.pack_build"), ("pack_visibility", "task.pack_visibility")]
    return tasks


def _preparing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    from havn.engine.ai.gate import set_visibility

    rt = ctx.rt
    username = str(ctx.user.get("username") or "local")
    handle.task("visibility", "running")
    with rt.write_cursor() as cur:
        for key, decisions in (ctx.data.get("decisions") or {}).items():
            schema, table = key.split(".", 1)
            set_visibility(cur, schema, table, decisions, username, reasons=(ctx.data.get("reasons") or {}).get(key))
    handle.task("visibility", "done")

    src = library.source(ctx.data["source"])
    if src and src.pack_files:
        _apply_pack(ctx, handle, src, username)
    elif ctx.data["source"] == spreadsheet.CONNECTOR:
        _apply_view(ctx, handle, username)
    with rt.read_cursor() as cur:
        mine = ctx.data["connection"] if ctx.data["source"] == spreadsheet.CONNECTOR else None
        ctx.data["matches"] = spreadsheet.matches(ctx, cur, mine) if mine or (src and src.provides) else []
    return "source_done"


def _apply_view(ctx: Ctx, handle: jobs.JobHandle, username: str) -> None:
    """A spreadsheet's bronze view, the way a pack's are made.

    When the file replaces another, what is built on the old rows is built
    again too. That comes instead of the verification: until then the views
    may read columns or types the landing table no longer has, so there is
    nothing to compare with, and the preview has refused a file that lacks a
    column somebody reads.
    """
    from havn.engine.wizard.disconnect import models_behind

    handle.task("pack", "running")
    file = spreadsheet.view_file(ctx)
    files = [] if spreadsheet.view_is_edited(ctx, file["path"]) else [file]
    view = f"bronze.{ctx.data['connection']}"
    _apply_files(ctx, handle, files, [view], ctx.data["label"], username, verify=not ctx.data.get("replacing"),
                 also=lambda: models_behind(ctx.rt.project_dir, ctx.rt.config(), view))
    handle.task("pack_visibility", "running")
    with ctx.rt.write_cursor() as cur:
        spreadsheet.apply_view_visibility(cur, connections(ctx.rt.project_dir)[ctx.data["connection"]], username)
    handle.task("pack_visibility", "done")


def _apply_pack(ctx: Ctx, handle: jobs.JobHandle, src: library.SourceDef, username: str) -> None:
    rt = ctx.rt
    handle.task("pack", "running")
    # Asked again: another session may have connected one since the source was picked.
    holder = _slot_holder(rt.project_dir, src)
    if holder:
        name = holder.get("connection")
        if not name:
            raise WizardProblem(ctx.t("preparing.file_changed", path=holder["path"]))
        existing = source_label(name, connections(rt.project_dir)[name], ctx.locale)
        key = "preparing.second_accounting" if src.provides == "accounting.v1" else "preparing.second_provider"
        raise WizardProblem(ctx.t(key, existing=existing))
    _apply_files(ctx, handle, src.pack_files, [f"bronze.{Path(f['path']).stem}" for f in src.pack_files],
                 pick(src.label, ctx.locale), username)
    handle.task("pack_visibility", "running")
    with rt.write_cursor() as cur:
        apply_pack_visibility(cur, src, username)
    if src.provides:
        _record_provider(rt.project_dir, src.provides, {
            "connector": src.connector, "connection": ctx.data.get("connection"),
            "label": pick(src.label, ctx.locale),
        })
    handle.task("pack_visibility", "done")


def _apply_files(ctx: Ctx, handle: jobs.JobHandle, files: list[dict], models: list[str], title: str, username: str,
                 *, verify: bool = True, also: Callable[[], list[str]] = list) -> None:
    """Put model files in the project through a change set, and build them, or ``models``, with ``also``."""
    from havn.engine.ai.gate import scrub_text
    from havn.engine.changesets import (
        ChangeSetError,
        apply_change_set,
        create_change_set,
    )

    rt = ctx.rt
    proposals = [
        {"path": f["path"], "content": f["content"]} for f in files
        if not ((rt.project_dir / f["path"]).is_file()
                and library.same_content((rt.project_dir / f["path"]).read_text(encoding="utf-8"), f["content"]))
    ]
    affected: list[str] = []
    if proposals:
        try:
            cs = create_change_set(rt.project_dir, proposals, source="wizard", title=title)
        except ChangeSetError as e:
            raise WizardProblem(scrub_text(str(e), []))
        ctx.data["pack_change_set"] = cs.id
        if verify:
            cs = rt.verify(cs.id, str(ctx.user.get("role") or "admin"))
            report = cs.report or {}
            if not report.get("ok"):
                failed = "; ".join(scrub_text(str(c.get("summary") or c.get("name")), []) for c in report.get("checks") or []
                                   if c.get("status") == "fail")
                raise WizardProblem(ctx.t("problem.run_failed", message=failed))
            affected = list(report.get("affected_models") or [])
        apply_change_set(rt.project_dir, cs.id, force=not verify, user=username)
    handle.task("pack", "done")

    handle.task("pack_build", "running")
    targets = list(dict.fromkeys([*(affected or models), *([] if verify else also())]))
    run = handle.wait_for_gate(lambda: rt.run_transform(targets), ctx.t("progress.waiting_gate"), "pack_build")
    if run.get("status") != "success":
        message = scrub_text(str(run.get("error") or ", ".join(run.get("failed") or [])), [])
        raise WizardProblem(ctx.t("problem.run_failed", message=message))
    handle.task("pack_build", "done")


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
        schema, table = view.split(".", 1)
        set_visibility(cur, schema, table, decisions, username, reasons={c: "pack" for c in decisions})


# ---------------------------------------------------------------------------
# source_done, unsupported
# ---------------------------------------------------------------------------


def _source_done_step(ctx: Ctx) -> dict:
    loaded = ctx.data.get("loaded") or []
    text = ctx.t("source_done.sheet" if ctx.data["source"] == spreadsheet.CONNECTOR else "source_done.text", rows=num(sum(t["row_count"] for t in loaded), ctx.locale),
                 tables=len(loaded), source=_source_label(ctx))
    company = company_text(ctx.data.get("company"), ctx.locale)
    if company:
        text = ctx.t("source_done.company", company=company) + " " + text
    if ctx.data.get("matches"):
        text += " " + spreadsheet.match_text(ctx)
    if ctx.data.get("test_server"):
        text = ctx.t("source.test_server", source=_source_label(ctx)) + " " + text
    return make_step(
        "source_done", "message", ctx.t("source_done.title"),
        props={"tone": "success", "text": text},
        actions=[
            action("ask", ctx.t("source_done.ask"), "primary"),
            action("another", ctx.t("source_done.another"), "secondary"),
            action("home", ctx.t("action.home"), "quiet", href="/simple"),
        ],
    )


def _source_done_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    kind = "new_question" if answer.action == "ask" else "new_source"
    try:
        nxt = flows.create(ctx.rt, kind, ctx.user, ctx.locale)
    except KeyError:
        return Go("source_done")
    return Go("@session", session=nxt)


def _unsupported_step(ctx: Ctx) -> dict:
    return make_step(
        "unsupported", "message", ctx.t("unsupported.title"),
        props={"tone": "info", "text": ctx.t("unsupported.text")},
        actions=[
            action("sample", pick(library.source("demo_accounting").label, ctx.locale), "primary"),
            action("home", ctx.t("action.home"), "quiet", href="/simple"),
        ],
    )


def _unsupported_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    nxt = flows.create(ctx.rt, "new_source", ctx.user, ctx.locale)
    return Go("@session", session=nxt)


def _identifiers(ctx: Ctx) -> list[str]:
    out = [ctx.data.get("source") or "", ctx.data.get("connection") or ""]
    out += list(ctx.data.get("tables") or [])
    return [x for x in out if x]


FLOW = register_flow(Flow(
    kind="new_source",
    start="choose_source",
    total=6,
    permissions=("write", "execute", "manage_secrets", "manage_users"),
    forbidden_key="needs_admin",
    identifiers=_identifiers,
    begin=_begin,
    abandon=_abandon,
    states={
        "choose_source": State("choose_source", _choose_source_step, _choose_source_handle, index=1),
        "slot_taken": State("slot_taken", _slot_taken_step, _slot_taken_handle, index=1),
        "clearing": State("clearing", _clearing_step, job=_clearing_job, tasks=_clearing_tasks, index=1),
        "identify": State("identify", _identify_step, job=_identify_job,
                          tasks=lambda ctx: [("identify", "task.identify")], index=1),
        "credentials": State("credentials", _credentials_step, _credentials_handle, index=2),
        "upload": State("upload", spreadsheet.upload_step, spreadsheet.upload_handle, index=2, unused=True),
        "reading": State("reading", spreadsheet.reading_step, job=spreadsheet.reading_job,
                         tasks=lambda ctx: [("read", "task.read_file")], index=2),
        "preview": State("preview", spreadsheet.preview_step, spreadsheet.preview_handle, index=3),
        "choose_company": State("choose_company", _choose_company_step, _choose_company_handle, index=2),
        "other_company": State("other_company", _other_company_step, _other_company_handle, index=2),
        "choose_tables": State("choose_tables", _choose_tables_step, _choose_tables_handle, index=3),
        "loading": State("loading", _loading_step, job=_loading_job,
                         tasks=lambda ctx: [("setup", "task.setup"), ("load", "task.load"), ("count", "task.count")],
                         index=4),
        "column_review": State("column_review", _column_review_step, _column_review_handle, index=5),
        "preparing": State("preparing", _preparing_step, job=_preparing_job, tasks=_preparing_tasks, index=6),
        "source_done": State("source_done", _source_done_step, _source_done_handle, terminal=True),
        "unsupported": State("unsupported", _unsupported_step, _unsupported_handle, terminal=True),
    },
))
