"""What the addresses of the simple view have in common: who asks, in which language, and how a number is read for them."""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Iterable

import duckdb
from fastapi import HTTPException, Request

from havn.engine import meeting_store
from havn.engine.ai.config import AIConfigError
from havn.engine.ai.spec import spec_of
from havn.engine.dashboards import store
from havn.engine.database import ensure_meta_table
from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.orchestration import execute_job, find_job, resolve_execution_plan
from havn.engine.people import has_permission
from havn.engine.semantic import load_metrics
from havn.engine.transform.discovery import discover_all_models
from havn.engine.wizard import warehouse
from havn.engine.wizard.access import is_simple_only, may_open_dashboard
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows.new_report import report_company
from havn.engine.wizard.flows.question.result import headline_payload, table_payload
from havn.engine.wizard.flows.question.shared import json_value
from havn.engine.wizard.library import same_content
from havn.engine.wizard.meetings import morning_mail
from havn.engine.wizard.numbers import money, shown_period, similar_names, small_groups, vouchers
from havn.engine.wizard.plans import definitions
from havn.engine.wizard.plans.by_fields import query_of
from havn.engine.wizard.plans.plan import column_labels, table_refs
from havn.engine.wizard.saved import answers, asked_before, written_for
from havn.engine.wizard.sources import loading_times
from havn.engine.wizard.texts.explain import TIER
from havn.engine.write_queue import cursor_for
from havn.server.deps import get_config, get_project_dir, get_shared_conn
from havn.server.routes.jobs import get_dag
from havn.server.routes.pipeline import pipeline_state
from havn.server.wizard_runtime import ServerRuntime

logger = logging.getLogger("havn.server.simple")

PREVIEW_ROWS = 5
#: The first rows a saved answer without a time in it shows as bars on the first page.
TILE_BARS = 3
#: Periods a card has room for: a year, and the month it is held against.
TILE_PERIODS = 13
MAX_TITLE = 120


def wizard_config():
    return load_wizard_config(get_config())


def require_enabled() -> None:
    if not wizard_config().enabled:
        raise HTTPException(404, "Not found")


def locale_of(request: Request) -> str:
    asked = request.query_params.get("locale")
    return asked if asked in ("nb", "en") else wizard_config().locale


def as_json(value: Any) -> Any:
    return json_value(value)


def name_of_person(user: dict) -> str:
    """The name a person goes by on the pages of others."""
    return str(user.get("display_name") or user.get("username") or "local").strip()


def stamp_of(value: Any) -> str | None:
    """A run or build time with its offset. The warehouse stores these in the
    server's local time without one, and a browser would read that as its own."""
    if isinstance(value, datetime):
        return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="seconds")
    return as_json(value)


def table_of(got: dict, a: dict, locale: str, adds: Iterable[str] = (), words: dict[str, str] | None = None,
             units: dict[str, str] | None = None) -> dict:
    return table_payload(got, {**(words or {}), **column_labels(a, locale)}, a.get("numbered"), locale, adds,
                         {**(units or {}), **money.columns(a, metrics_here(), locale, get_project_dir())})


def read_for(conn, sql: str, user: dict, locale: str, **kw) -> dict:
    """``answers.read_rows`` with the masked columns named, and a governance
    refusal answered as 403 in plain words."""
    from havn.engine.wizard.copy import t

    try:
        got = answers.read_rows(conn, sql, user, **kw)
    except MaskedColumnAccessError as e:
        logger.info("Not shown on the simple view: %s", e)
        raise HTTPException(403, t("refused.hidden", locale))
    got["masked"] = answers.masked_columns(conn, get_project_dir(), sql, got["columns"], user, got["rows"])
    return got


def on_a_card(headline: dict | None) -> tuple[dict | None, list[list]]:
    """``headline`` with no more in it than a card on the first page draws, and the card's bars as [name, number]."""
    from havn.engine.dashboards.forms import few

    if not headline:
        return headline, []
    periods, drawn, bars = headline["periods"], headline.get("picture"), []
    # Newest first, and as far back as the month the figure is about and the one before it.
    own = next((i for i, p in enumerate(periods) if p[0] == headline["period"]), 0)
    room = max(TILE_PERIODS, own + 2)
    if drawn:
        drawn = {k: v for k, v in drawn.items() if k not in ("left", "all", "beside")}
    if drawn and drawn["grain"]:
        drawn = {**drawn, "rows": drawn["rows"][-room:]}
    elif drawn and drawn["form"] == "bars":
        # One bar alone has nothing to be held against.
        rows = few(drawn["rows"], TILE_BARS, drawn["order"], drawn.get("ends")) if len(drawn["rows"]) > 1 else []
        both = [len(rows) - len(rows) // 2, len(rows) // 2] if drawn.get("ends") and len(rows) < len(drawn["rows"]) else drawn.get("ends")
        bars = [[None if r[0] is None else str(r[0]), r[1]] for r in rows]
        drawn = {**drawn, "rows": rows, "shown": len(rows), "ends": both}
    return {**headline, "periods": periods[:room], "picture": drawn}, bars


def headline_of(conn, a: dict, metrics: dict, user: dict, got: dict, locale: str) -> dict | None:
    """The answer's figure, or None when this user may not read it on its own."""
    try:
        return headline_payload(
            answers.headline(conn, a, metrics, user, got, locale, project_dir=get_project_dir()),
            money.first(a, metrics, locale, get_project_dir()), locale, column_labels(a, locale))
    except Exception:  # noqa: BLE001 - the rows still show; the reason is logged for the engineer
        logger.warning("No headline for answer %s", a.get("slug"), exc_info=True)
        return None


def over_time_of(conn, a: dict, metrics: dict, user: dict, locale: str, time: str | None = None) -> dict:
    """``a`` over the stretch of time it is shown for: its own, or the one the reader has picked."""
    from havn.engine.dashboards.windows import workspace_today

    if time and time not in (*shown_period.CHOICES, *shown_period.WINDOWS):
        raise HTTPException(400, "Not a time")
    return shown_period.put_on(conn, a, metrics, user, locale, today=workspace_today(get_config()), chosen=time)


def answer_or_404(slug: str) -> dict:
    if not answers.valid_slug(slug):
        raise HTTPException(404, "Answer not found")
    try:
        return answers.load_answer(get_project_dir(), slug)
    except KeyError:
        raise HTTPException(404, "Answer not found")


def metrics_here() -> dict:
    metrics, _ = load_metrics(get_project_dir())
    return metrics


def sources_here(conn) -> Any:
    from havn.engine.wizard.plans.parts import sources_now

    return sources_now(conn, get_project_dir(), get_config())


def books_kept_back(conn, user: dict) -> bool:
    """The ledger can be a table about people.

    Then its rows are opened from a figure or not at all, as groups are counted there.
    """
    schema, _, table = vouchers.POSTINGS.partition(".")
    return small_groups.kept_in(conn, get_project_dir(), user)((schema, table))


def has_all(user: dict, *permissions: str) -> bool:
    return all(has_permission(user.get("role", ""), p) for p in permissions)


def last_built_of(conn, models: list[str]) -> Any:
    stamps = [s for s in (warehouse.last_built(conn, m) for m in models) if s is not None]
    return max(stamps) if stamps else None


def last_sync_of(conn, script: str) -> tuple[Any, Any, str | None]:
    return warehouse.last_sync(conn, script)


def what_exists(conn, user: dict) -> dict:
    edit, project_dir = has_all(user, "write"), get_project_dir()
    kept = asked_before.any_kept(project_dir, str(user.get("username")))
    return {"answers": bool(kept or answers.list_answers(project_dir)),
            "dashboards": any(may_open_dashboard(d, user) for d in store.list_dashboards(conn)),
            "reports": any(edit or r["prepared_at"] for r in meeting_store.list_reports(conn)) or (edit and bool(meeting_store.list_schedules(conn)))}


def with_times(conn, sources: list[dict]) -> list[dict]:
    """The sources with when each of them is loaded by itself."""
    from havn.engine.wizard.meetings.meeting_schedule import scheduler_runs

    try:
        times = loading_times.of_sources(get_project_dir())
        asleep = not scheduler_runs(conn)
    except Exception:  # noqa: BLE001 - the numbers are what the page is for
        logger.warning("When the sources are loaded could not be told", exc_info=True)
        return sources
    labels = {s["name"]: s["label"] for s in sources}
    return [{**s, "often": {**when, "asleep": asleep, "next": None if asleep else when["next"], "with": [labels[n] for n in when["with"] if n in labels]}} if (when := times.get(s["name"])) else s for s in sources]


def would_overwrite(project_dir, plan: dict) -> bool:
    """Whether the plan writes a file that exists with other content, which its check would refuse."""
    files = [(project_dir / str(f["path"]), str(f.get("content") or "")) for f in plan.get("files") or []]
    return any(p.is_file() and not same_content(p.read_text(encoding="utf-8"), content) for p, content in files)


def names_alike(got: dict, a: dict, locale: str) -> dict | None:
    """The names in the answer that may be one and the same: what to say of them, and what to ask to have them counted together."""
    from havn.engine.wizard.copy import t

    found = similar_names.in_table(got["columns"], got["rows"], spec_of(a).dimensions)
    return {"text": similar_names.text(found, locale),
            "ask": "; ".join(t("alike.ask", locale, names=similar_names.listed(f["names"], locale)) for f in found[:similar_names.NAMED])} if found else None


def may_send_mail(user: dict) -> bool:
    return morning_mail.is_set_up(get_config()) or has_all(user, "manage_users")


def company_name() -> str:
    return report_company(get_project_dir(), getattr(get_config(), "name", None) or get_project_dir().name)


def other_uses_of_name(conn, a: dict, metrics: dict, user: dict, locale: str, head: dict | None) -> list[dict]:
    """Where else the name of the answer's number is used for something else."""
    try:
        return definitions.elsewhere(conn, get_project_dir(), a, metrics, user, locale, definitions.period_of(head))
    except Exception:  # noqa: BLE001 - the answer is what the page is for
        logger.warning("The numbers with one name were not compared", exc_info=True)
        return []


def changed_since(a: dict, metrics: dict, locale: str, conn, user: dict, head: dict | None) -> dict | None:
    """That the calculation is another than the one the page describes, and what it counts now. Or that the years in the text have passed."""
    from havn.engine.wizard.copy import t

    models = written_for.changed(get_project_dir(), a)
    if not models:
        texts = [pick(a.get(k), locale) for k in ("title", "summary", "steps", "assumptions")]
        newest = definitions.period_of(head).start or answers.as_of(conn, a, user, get_project_dir())
        if year := written_for.aged(get_project_dir(), a, texts, newest):
            written = str(a.get("changed_at") or a.get("created_at"))[:4]
            return {"models": [], "now": None, "year": year, "ask": t("changed.ask_aged", locale, written=written, year=year)}
        return None
    return {"models": models, "now": definitions.counted(conn, get_project_dir(), a, metrics, locale),
            "ask": t("changed.ask", locale)}


def outside_this_view(a: dict, metrics: dict, user: dict) -> dict | None:
    """Where the answer is found outside this view: its table in Excel, Power BI and Tableau, and the file an engineer changes."""
    names = spec_of(a).metrics
    metric = metrics.get(names[0]) if names else None
    table = getattr(metric, "model", None) or next(iter(reversed(a.get("models") or [])), None)
    if not table:
        return None
    file = None
    if has_all(user, "write") and not is_simple_only(user):
        project_dir = get_project_dir()
        model = next((m for m in discover_all_models(project_dir,
                                                     get_config()) if m.full_name.lower() == str(table).lower()), None)
        if model is not None and model.path.is_relative_to(project_dir):
            file = model.path.relative_to(project_dir).as_posix()
    return {"table": str(table), "file": file}


def can_explain(conn, a: dict, user: dict) -> bool:
    """Whether ``user`` can have a text about the figures written: the setting, a model, tokens left, and the whole of the figures."""
    from havn.engine.wizard.config import load_wizard_config, provider_for

    wizard = load_wizard_config(get_config())
    if not wizard.share_results or answers.is_limited(conn, get_project_dir(), answers.relations_behind(a), user):
        return False
    try:
        provider_for(TIER, get_config(), wizard)
    except (AIConfigError, ValueError):
        return False
    return not wizard.monthly_token_cap or warehouse.month_tokens(conn) < wizard.monthly_token_cap


def jobs_of(a: dict) -> list[str]:
    job = a.get("job")
    return [job] if isinstance(job, str) else list(job or [])


def job_is_running(a: dict) -> bool:
    """Whether the run going on now is one of this answer's jobs (the label ``run_job`` gives it)."""
    return not set(jobs_of(a)).isdisjoint(running_jobs())


def anything_running() -> bool:
    return bool(pipeline_state["running"])


def _label(names: list[str]) -> str:
    return f"Job: {', '.join(names)}"


def running_jobs() -> list[str]:
    """The jobs of the operation going on now, in the order they run."""
    label = str(pipeline_state["operation_label"] or "")
    if not pipeline_state["running"] or not label.startswith(_label([])):
        return []
    names = label.removeprefix(_label([]))
    # A job started by itself may have a comma in its name.
    return list(dict.fromkeys([*names.split(", "), names]))


def job_failed(conn, a: dict) -> bool:
    """Whether the newest run of any of the answer's jobs ended without success."""
    names = jobs_of(a)
    if not names:
        return False
    try:
        return bool(conn.execute(
            "SELECT count(*) FROM (SELECT arg_max(status, started_at) AS last FROM _havn.job_runs "
            f"WHERE job_name IN ({', '.join('?' for _ in names)}) AND status <> 'running' GROUP BY job_name) "
            "WHERE last <> 'success'", names).fetchone()[0])
    except duckdb.Error:  # noqa: BLE001 - no job has run yet
        return False


def run_jobs(names: list[str], user: dict, *, all_of_them: bool = False) -> dict:
    """Run the jobs one after another as one operation. ``all_of_them``: also those after one that fails."""
    from havn.server.routes.pipeline import emit_event, finish_operation, start_operation

    project_dir = get_project_dir()
    found = [find_job(project_dir, name) for name in names]
    if None in found:
        raise HTTPException(404, f"Job '{names[found.index(None)]}' not found")

    def work() -> None:
        try:
            cursor = cursor_for(get_shared_conn())
            try:
                ensure_meta_table(cursor)
                for job in found:
                    plan = resolve_execution_plan(job.targets or [job.target], get_dag(project_dir), project_dir,
                                                  conn=cursor, resolve=job.resolve, exclude=job.exclude or None)
                    if execute_job(job, plan, cursor, project_dir, trigger="manual", emit=emit_event,
                                   run_as=user).status != "success" and not all_of_them:
                        break
            finally:
                cursor.close()
        except Exception:  # noqa: BLE001 - the run log has the job's own error
            logger.exception("Updating the sources behind an answer or a dashboard failed")
        finally:
            finish_operation()

    started = start_operation("job", _label(names), work, ())
    if started.get("status") == "already_running":
        raise HTTPException(409, started.get("message") or "An operation is already running.")
    return {"status": "started", "job": names[0] if len(names) == 1 else names}


def build_view(model: str, locale: str) -> str | None:
    """Build one view that a figure needs now. What went wrong, in words, or None."""

    from havn.engine.wizard.copy import t

    runtime = ServerRuntime()
    for _ in range(30):
        if (run := runtime.run_transform([model])) is not None:
            return None if run["status"] == "success" else t("figure.not_built", locale)
        # Something else is loading or being built.
        time.sleep(1)
    return t("figure.busy", locale)


def loaded_tables_behind(model: str) -> set[str]:
    """The loaded tables a model is made from in the end."""
    out, seen, left = set(), set(), [model.lower()]
    while left:
        name = left.pop()
        if name in seen:
            continue
        seen.add(name)
        file = get_project_dir() / "transform" / f"{name.replace('.', '/', 1)}.sql"
        if name.startswith("landing."):
            out.add(name)
        elif file.is_file():
            left += table_refs(query_of(file))[0]
    return out
