"""What every part of a question needs: the workspace as the plan sees it, and the call to the language model."""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Iterable

from havn.engine.ai.gate import scrub_text
from havn.engine import descriptions
from havn.engine.wizard import library, llm, notes, registry, warehouse
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.flows import Ctx, WizardProblem
from havn.engine.wizard.flows.question import writing
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans.parts import source_map
from havn.engine.wizard.saved import answers

if TYPE_CHECKING:
    from havn.engine.wizard.plans.parts import SourceMap

logger = logging.getLogger("havn.wizard")

#: Held while a session decides which files it may write, reuse or remove, and
#: does it: two sessions can build the same question at the same moment.
files_lock = threading.RLock()
MAX_PLAYBOOK_OPTIONS = 12
MAX_CLARIFY_ROUNDS = 2
#: Existing silver and gold models described to the builder with their columns; any more are named only.
MAX_MODELS_DESCRIBED = 30
#: So many of the figures a change moves are shown before it is used, and so many sentences on what it does.
MOST_ROWS = 3
MOST_STEPS = 2
#: What makes up one version of the answer: its plan, and what was built and checked from it.
VERSION = ("plan", "plan_source", "playbook_id", "checks", "build", "feedback", "saved", "twice",
           "explanation")
#: ``(id, copy key, cron)``; ``None`` means the job only runs when asked.
SCHEDULES = (
    ("daily", "schedule.daily", "0 6 * * *"),
    ("weekly", "schedule.weekly", "0 6 * * 1"),
    ("hourly", "schedule.hourly", "0 * * * *"),
    ("manual", "schedule.manual", None),
)
BUILD_TASKS = (("write", "task.write"), ("check", "task.check"), ("build", "task.build"),
               ("reconcile", "task.reconcile"))


class CannotAnswer(Exception):
    """The builder says that the data lacks something the question needs, and what can be asked instead."""

    def __init__(self, reason: str, alternatives: list[str]):
        super().__init__(reason)
        self.reason = reason
        self.alternatives = alternatives


class PlanFailed(WizardProblem):
    """No plan passed its checks. ``failures`` are the last ones, for a model to read."""

    def __init__(self, message: str, failures: list[dict], *, final: bool = False):
        super().__init__(message, final=final)
        self.failures = failures


def user_of(ctx: Ctx) -> str:
    return str(ctx.user.get("username") or "local")


def columns_by_relation(ctx: Ctx) -> dict[str, set[str]]:
    """``schema.table`` → column names, for every bronze and landing relation."""
    with ctx.rt.read_cursor() as cur:
        return warehouse.source_columns(cur) if cur is not None else {}


def sources_behind(ctx: Ctx, columns: dict[str, set[str]]) -> SourceMap:
    return source_map(ctx.rt.project_dir, models_here(ctx), columns)


def playbooks_here(ctx: Ctx) -> dict:
    return registry.all_playbooks(ctx.rt.project_dir)


def eligible_playbooks(ctx: Ctx, columns: dict[str, set[str]]) -> list:
    return [pb for pb in playbooks_here(ctx).values() if library.is_eligible(pb, columns)]


def models_here(ctx: Ctx) -> list:
    from havn.engine.transform.discovery import discover_all_models

    return discover_all_models(ctx.rt.project_dir, ctx.rt.config())


def described(ctx: Ctx, models: list | None = None) -> dict[str, descriptions.Described]:
    """What is written of the tables and columns here, of those that are loaded too."""
    return descriptions.known(models_here(ctx) if models is None else models, ctx.rt.config().sources)


def built_relations(ctx: Ctx) -> set[str]:
    """``schema.name`` of every silver and gold table and view in the warehouse."""
    with ctx.rt.read_cursor() as cur:
        return {f"{schema}.{t.lower()}" for schema in ("silver", "gold")
                for t in warehouse.tables_in(cur, schema)} if cur is not None else set()


def known_identifiers(ctx: Ctx) -> list[str]:
    return list(ctx.data.get("idents") or [])


def remember_names(ctx: Ctx, columns: dict[str, set[str]], plan: dict | None) -> None:
    """Names ``scrub_text`` may leave in a message: tables, columns, models and metrics."""
    names: set[str] = set()
    for key, cols in columns.items():
        names.add(key)
        names |= cols
    if plan:
        names |= set(plans.plan_models(plan))
        names |= set((plan.get("answer") or {}).get("spec", {}).get("metrics") or [])
        names |= set((plan.get("answer") or {}).get("spec", {}).get("dimensions") or [])
    ctx.data["idents"] = sorted(names)


def scrub_for(ctx: Ctx, text: Any) -> str:
    return scrub_text(str(text or ""), known_identifiers(ctx))


#: The calls that follow what people have asked havn to keep in mind. The others hold a text against its numbers.
_GUIDED = ("route_question", "build_plan", "repair_plan", "plan_dashboard", "find_findings", "look_through_rows",
           "plan_report", "write_export")


def call_model(ctx: Ctx, purpose: str, system: str, payload: dict, schema: dict, tier: str, columns: Iterable[str] = (),
          effort: str | None = None) -> dict:
    wizard = load_wizard_config(ctx.rt.config())
    with ctx.rt.write_cursor() as cur:
        if purpose in _GUIDED:
            # What is written of a list of rows is read by everybody.
            reader = ctx.user if purpose != "look_through_rows" else None
            system, payload = notes.told(system, payload, cur, ctx.rt.project_dir, reader,
                                         purpose=purpose, which="notes_followed" in schema["properties"])
        return llm.call(purpose, system=system, payload=payload, schema=schema, session=ctx.session,
                        conn=cur, tier=tier, provider=ctx.rt.provider, cap=wizard.monthly_token_cap, columns=columns,
                        effort=effort, heard=writing.follow(ctx, purpose))


def json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return None
    return value


def fail_message(ctx: Ctx, key: str, failures: list[dict]) -> str:
    """The problem text: what failed, in the user's own words where there are any. The rest is for the log."""
    logger.warning("Wizard session %s: %s", ctx.session.id, "; ".join(f"{f.get('check')}: {f.get('summary')}" for f in failures))
    shown = " ".join(as_sentence(str(f["detail"])) for f in failures[:3] if f.get("detail"))
    return " ".join(x for x in (ctx.t(key), shown) if x)


def answer_with_its_question(ctx: Ctx, plan: dict) -> dict:
    """The answer of a plan with what it is an answer to, as the answer file will have it."""
    return {**answers.from_plan(plan), "title": plan.get("title"), "goal": in_full(ctx), "models": plans.plan_models(plan),
            "sources": plans.source_tables_read(plan), "origin": origin(ctx)}


def origin(ctx: Ctx) -> str:
    """Where the answer's plan is from, as the answer file says it."""
    return f"playbook:{ctx.data.get('playbook_id')}" if ctx.data.get("plan_source") == "playbook" else "model"


def in_full(ctx: Ctx) -> str:
    """The question with the changes made to it since: what the answer is an answer to."""
    asked, goal = list(ctx.data.get("feedback") or []), str(ctx.data.get("goal") or "")
    if ctx.data.get("apart") and (own := ctx.data.get("own_question")):
        # What was asked on is a question of its own, and not a change to the one before it.
        asked, goal = asked[asked.index(own) + 1:] if own in asked else [], own
    changes = "; ".join(asked)
    return f"{goal} ({changes})" if changes and goal else goal or changes


def how_to_plan_again(ctx: Ctx) -> str:
    """How to plan again once a question is answered: a change stays a change."""
    return "change" if ctx.data.get("mode") == "change" else "build"


def as_sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def as_answer(plan: dict) -> dict:
    """A plan that is built, in the answer file's shape."""
    return {**{k: plan.get(k) for k in ("title", "summary", "assumptions")}, **answers.from_plan(plan),
            "models": plans.plan_models(plan), "sources": plans.source_tables_read(plan)}


def joined_with_and(ctx: Ctx, names: list[str]) -> str:
    """The names as a sentence has them: "a, b og c"."""
    return ", ".join(names[:-1]) + (" og " if ctx.locale == "nb" else " and ") + names[-1] if len(names) > 1 else "".join(names)
