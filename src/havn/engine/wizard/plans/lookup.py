"""Looking in the data before a plan is written.

The builder gets the tables' names, types, statistics and values
(:func:`havn.engine.ai.gate.table_context`). When that does not settle which
accounts, categories or periods a question is about, it answers with
``lookups`` in place of a plan: read-only queries, or the name of a table, a
model or a metric it wants described. :func:`ask` runs them, sends what came
back, and asks again, a few rounds at most.

A query runs as the person who asked, through the governed read path, and what
the model gets of the result is up to :func:`havn.engine.ai.gate.result_rows`.
Nothing that came back is kept: the session remembers what was looked up, and
a later call for the same question looks it up again.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Callable

from havn.engine import descriptions
from havn.engine.ai.gate import StandIns, built_in_functions, result_rows, scrub_text, table_context
from havn.engine.governance.catalog import get_snapshot
from havn.engine.read_path import QueryTimeoutError
from havn.engine.secrets import mask_output
from havn.engine.semantic import load_metrics
from havn.engine.wizard import warehouse
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.flows import Ctx
from havn.engine.wizard.llm import InvalidModelOutput
from havn.engine.wizard.plans import plan as plans

logger = logging.getLogger("havn.wizard")

#: Times the model may look before it has to answer, by purpose, and what it may ask for each time.
ROUNDS = {"build_plan": 5, "repair_plan": 2, "find_findings": 4, "look_through_rows": 5}
PER_ROUND = 4
#: The task in the progress list that says what is looked at.
_TASK = {"build_plan": "plan", "find_findings": "look", "look_through_rows": "rows"}
#: Lookups in one prompt. Beyond it the oldest give way.
KEPT = 12
#: After this many seconds nothing more is looked up: the user is waiting.
LOOK_FOR_S = 150.0
QUERY_S = 10.0
ROWS = 60
CELLS = 480
DEFINITION_CHARS = 6000

LOOKUPS_SCHEMA = {
    "type": ["array", "null"],
    "items": {"type": "object", "required": ["why"],
              "properties": {"why": {"type": "string", "maxLength": 300},
                             "sql": {"type": ["string", "null"], "maxLength": 4000},
                             "about": {"type": ["string", "null"], "maxLength": 200}}},
}

#: What a withheld result says instead of rows. The model reads these.
_WITHHELD = {
    "not_followed": "Not run: the query reads a table with a hidden column, and it cannot be told what its result is made "
                    "of. Name the columns you need one by one and leave the hidden ones out.",
    "hidden_filter": "Not run: it asks something of a hidden column in a filter, a join or a grouping. A hidden column may be "
                     "selected, grouped by and joined with another hidden column as it is, nothing else. In a plan you may "
                     "filter on it and join it with any column.",
    "row_policy": "Not run: some rows of a table it reads are kept from you. Use the table's columns by name in the plan.",
    "not_data": "Not run: only the company's own tables can be read, never settings, files or havn's own tables.",
}
#: Narrower than the gate's own: ``[2025, 2026]`` in a plan is a list.
_STAND_IN_RE = re.compile(r"\[[^\W\d][^\[\],'\"]* \d+\]")
_NO_STAND_INS = ("a stand-in such as [customer_name 1] is only a label for a value you may not see: it cannot stand in SQL, in a "
                 "text or in an alternative")


class Seen:
    """What was looked up for one text, with the names that are hidden in it. The text may then use both.

    Every result has an id that the model can name it by.
    """

    def __init__(self) -> None:
        self.names, self.found, self._count = StandIns(), [], 0

    def add(self, result: dict) -> None:
        self._count += 1
        result["told"] = {"id": f"l{self._count}", **result["told"]}
        self.found = [*self.found, result][-KEPT:]

    def results(self) -> dict[str, dict]:
        """``{id: what was told}`` of the queries that gave rows."""
        return {f["told"]["id"]: f["told"] for f in self.found if f["ok"] and f["told"].get("sql")}


def ask(ctx: Ctx, call: Callable[..., dict], purpose: str, system: str, payload: dict, schema: dict,
        seen: Seen | None = None) -> dict:
    """The builder's answer to ``payload``, after it has looked in the data as often as it needed and may.

    ``seen`` is for a text about what was found: it keeps the results, also from one call to the next.

    ``call(ctx, purpose, system, payload, schema, tier, columns=)`` makes one model call. With
    ``share_results`` off this is that call and nothing more.
    """
    if not load_wizard_config(ctx.rt.config()).share_results:
        return call(ctx, purpose, system, payload, schema, "builder")
    schema = {**schema, "properties": {**schema["properties"], "lookups": LOOKUPS_SCHEMA}}
    # One set of names for everything in one prompt, so that a customer has the same name in all of it.
    text, seen = seen is not None, seen or Seen()
    left, until = ROUNDS.get(purpose, 0), time.monotonic() + LOOK_FOR_S
    if not seen.found:
        for request in ctx.data.get("lookups") or []:
            seen.add(_look(ctx, request, seen.names))
    while True:
        may = left if time.monotonic() < until else 0
        columns = sorted({c for f in seen.found for c in f["sent"]})
        known = {**payload, "looked_up": [f["told"] for f in seen.found], "lookups_left": may}
        out = call(ctx, purpose, system, known, schema, "builder", columns=columns)
        wanted = [w for w in out.pop("lookups", None) or [] if w.get("sql") or w.get("about")]
        if not wanted or any(out.get(k) for k in ("files", "findings", "rows")):
            if not text and _STAND_IN_RE.search(json.dumps(out, ensure_ascii=False)):
                raise InvalidModelOutput("", [_NO_STAND_INS])
            return out
        if not may:
            raise InvalidModelOutput("", ["lookups_left was 0: answer with a plan, or with cannot"])
        wanted = wanted[:PER_ROUND]
        _tell(ctx, purpose, wanted)
        for request in wanted:
            request = {k: str(request[k]) for k in ("why", "sql", "about") if request.get(k)}
            result = _look(ctx, request, seen.names)
            seen.add(result)
            if result["ok"] and request not in (kept := ctx.data.setdefault("lookups", [])):
                kept.append(request)
        ctx.data["lookups"] = (ctx.data.get("lookups") or [])[-KEPT:]
        left -= 1


def _tell(ctx: Ctx, purpose: str, wanted: list[dict]) -> None:
    """Say in the progress list what is being looked at, in the model's words."""
    if ctx.handle is None:
        return
    ctx.handle.check()
    what = "; ".join(dict.fromkeys(str(w["why"]).strip().rstrip(".") for w in wanted))
    text = ctx.t("lookup.now") if _STAND_IN_RE.search(what) or len(what) > 240 else ctx.t("lookup.now_for", what=what)
    ctx.handle.task(_TASK.get(purpose, "repair"), "running", text)


def _look(ctx: Ctx, request: dict, names: Any) -> dict:
    """``told``: what the model gets, ``sent``: the columns whose values are in it, ``ok``: whether there was an answer."""
    asked = {k: request[k] for k in ("sql", "about") if request.get(k)}
    try:
        with ctx.rt.read_cursor() as cur:
            if cur is None:
                return {"ok": False, "sent": [], "told": {**asked, "refused": "There is no data yet."}}
            told, sent = _query(ctx, cur, asked["sql"], names) if "sql" in asked else (_about(ctx, cur, asked["about"]), [])
    except Refused as e:
        return {"ok": False, "sent": [], "told": {**asked, "refused": str(e)}}
    return {"ok": True, "sent": sent, "told": {**asked, "found": told}}


class Refused(Exception):
    """Why a lookup gave nothing, for the model. Never holds a value."""


def _query(ctx: Ctx, cur: Any, sql: str, names: Any) -> tuple[dict, list[str]]:
    known = _refuse_unsafe(cur, sql)
    try:
        got = result_rows(cur, sql, ctx.user, project_dir=ctx.rt.project_dir, stand_ins=names, limit=ROWS * 10, timeout=QUERY_S)
    except QueryTimeoutError:
        raise Refused(f"It took more than {QUERY_S:.0f} seconds and was stopped. Ask for less, or for totals.") from None
    except Exception as e:  # noqa: BLE001 - the message can hold a value, so it is scrubbed as one from a build is
        raise Refused("It failed: " + scrub_text(str(e), known | set(re.findall(r"\w+", sql)))) from None
    if got.withheld:
        raise Refused(_WITHHELD[got.withheld])
    return got.payload(min(ROWS, max(CELLS // max(len(got.columns), 1), 5))), got.sent


def _refuse_unsafe(cur: Any, sql: str) -> set[str]:
    """Refused for anything but one SELECT on the workspace's tables. Returns the names that may stand in an error."""
    if problem := plans.is_read_only(sql):
        raise Refused(f"Not run: the query {problem}.")
    reads, problems = plans.table_refs(sql)
    tables = warehouse.relations(cur)
    problems += [f"there is no table {name} to read" for name in sorted(reads - tables)]
    # A function somebody defined here may do anything, a call to another machine included.
    called = warehouse.parser_reads(sql)
    problems += [f"{name}() cannot be used in a lookup" for name in sorted(called.functions - built_in_functions())] if called else []
    if problems:
        raise Refused("Not run: " + "; ".join(problems) + ".")
    return tables | {c for t in reads for c, _ in warehouse.columns_of(cur, *t.split(".", 1))}


def _about(ctx: Ctx, cur: Any, name: str) -> dict:
    """A table, model or metric: what it holds, how it is made, and what it is made from and used for."""
    from havn.engine.transform.discovery import discover_all_models

    asked, project_dir = name.strip().lower(), ctx.rt.project_dir
    metrics, _ = load_metrics(project_dir)
    if metric := next((m for n, m in metrics.items() if n.lower() == asked), None):
        return {"metric": {k: v for k, v in metric.to_dict().items() if k != "source_path"}}
    models = {m.full_name.lower(): m for m in discover_all_models(project_dir, ctx.rt.config())}
    out: dict[str, Any] = {}
    if asked in warehouse.relations(cur):
        out = table_context(cur, *asked.split(".", 1), load_wizard_config(ctx.rt.config()).sample_rows, project_dir=project_dir, values=True, user=ctx.user)
        out["columns_made_from"] = _made_from(cur, asked, project_dir)
        out = descriptions.on_table(out, descriptions.known(models.values(), ctx.rt.config().sources))
    if model := models.get(asked):
        out.update(description=model.description, column_docs=model.column_docs, reads=sorted(model.depends_on),
                   definition=file_text(model.sql, project_dir))
    if not out:
        raise Refused("There is no table, model or metric of that name.")
    out["read_by"] = sorted([n for n, m in models.items() if asked in {d.lower() for d in m.depends_on}]
                            + [n for n, m in metrics.items() if m.model.lower() == asked])
    return out


def _made_from(cur: Any, relation: str, project_dir: Any) -> dict[str, list[str]]:
    """``{column: [schema.table.column]}`` one step back, as recorded when the table was built."""
    record = get_snapshot(cur, project_dir).lineage.get(tuple(relation.split(".", 1))) or {}
    return {c: [f"{t}.{col}" for t, col in made["sources"]] for c, made in (record.get("columns") or {}).items() if made.get("sources")}


def file_text(text: str, project_dir: Any) -> str:
    text = mask_output(text, project_dir)
    return text if len(text) <= DEFINITION_CHARS else text[:DEFINITION_CHARS] + "\n... (cut)"
