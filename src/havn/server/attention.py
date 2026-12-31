"""What needs somebody's attention, for the front page: what failed, is late, looks strange or was left half done."""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

from havn.clock import stamp
from havn.engine import control_totals, dismissals, judgements
from havn.engine.anomaly import back_to_usual
from havn.engine.contracts import discover_contracts
from havn.engine.dashboards.store import list_dashboards
from havn.engine.dashboards.tiles import models_behind
from havn.engine.deploy import list_deploys
from havn.engine.holds import held_models
from havn.engine.schedule_cover import standing_still
from havn.engine.semantic import load_metrics
from havn.engine.transform import failing_rows_sql
from havn.engine.transform.discovery import blocked_models
from havn.engine.transform.presence import tables_in
from havn.engine.transform.quality import checks_not_run, current_assertion_results, waits_for_checks
from havn.engine.wizard.copy import pick
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources import own_totals
from havn.server.deps import DETAILS_KEPT_BACK, details_withheld_from

logger = logging.getLogger("havn.server")

#: The line a failed build named, as in "pre-build validation (line 26): ...".
_NAMED_LINE = re.compile(r"\(line (\d+)\)")
#: Errors first, then by kind, newest first.
_KIND_ORDER = {
    "config": -1,
    "deploy": 0,
    "answer": 0,
    "build": 1,
    "assertion": 2,
    "contract": 3,
    "freshness": 4,
    "control": 4,
    "anomaly": 5,
    "held": 6,
    "unscheduled": 7,
}
#: Kinds whose details come from rows, which a policy may keep from the reader.
_FROM_ROWS = ("assertion", "build", "contract", "anomaly")


def metadata_rows(conn, sql: str, params: list | None = None) -> list[tuple]:
    """Run a metadata query; a missing table (older warehouse) reads as empty."""
    try:
        return conn.execute(sql, params or []).fetchall()
    except duckdb.Error as e:
        logger.debug("home: query skipped: %s", e)
        return []


def relative_path(model: Any, project_dir: Path) -> str | None:
    try:
        # as_posix: the editor addresses files with forward slashes on
        # every platform, and these paths are matched against those.
        return model.path.relative_to(project_dir).as_posix()
    except ValueError:
        return None


def unreadable_config(problem: str) -> dict:
    return _entry("config", "error", "project.yml cannot be read", "project.yml",
                  f"{problem.rstrip('.')}. The settings from before the change are in use, "
                  "and havn does not start again until it is corrected.", path="project.yml") | {"key": None}


def _entry(kind: str, severity: str, title: str, subject: str, detail: str, *, at: str | None = None,
           path: str | None = None, sql: str | None = None, **more: Any) -> dict:
    return {"kind": kind, "severity": severity, "title": title, "subject": subject, "detail": detail,
            "at": at, "path": path, "sql": sql, **more}


def _severity(stored: str | None) -> str:
    return "warn" if stored == "warn" else "error"


class Attention:
    """The queue for one reader. Collecting it also counts the checks and finds the models that fail."""

    def __init__(self, conn, project_dir: Path, models: list, user: dict, config) -> None:
        self.conn, self.project_dir, self.models, self.user, self.config = conn, project_dir, list(models), user, config
        self.by_name = {m.full_name: m for m in models}
        self.withheld = details_withheld_from(user, conn)
        self.entries: list[dict] = []
        self.failing_models: set[str] = set()
        self.checks: Counter[str] = Counter()

    def collect(self, backup_problem: str | None) -> None:
        self._assertions()
        self._builds()
        self._contracts()
        self._late_sources()
        self._or_log(self._not_all_loaded, "what the sources say themselves could not be read")
        self._anomalies()
        self._or_log(self._answers, "the checks of the saved answers could not be read")
        self._held()
        self._interrupted_deploys()
        self._or_log(self._unscheduled, "what no schedule refreshes could not be found")
        if backup_problem:
            self.add("backup", "warn", "The nightly backup was skipped", "backup", backup_problem)

    def add(self, *args: Any, **more: Any) -> None:
        self.entries.append(_entry(*args, **more))

    def _or_log(self, collect, problem: str) -> None:
        so_far = len(self.entries)
        try:
            collect()
        except Exception:
            del self.entries[so_far:]
            logger.exception("home: %s", problem)

    def _path(self, name: str | None) -> str | None:
        model = self.by_name.get(name)
        return relative_path(model, self.project_dir) if model is not None else None

    # -- what each kind is found by -----------------------------------------

    def _assertions(self) -> None:
        """The latest result of each check a model has now."""
        try:
            current = current_assertion_results(self.conn, self.models)
        except duckdb.Error:
            current = []  # no metadata yet
        try:
            not_run = checks_not_run(self.conn, self.models)
        except duckdb.Error:
            not_run = {}
        rejected = blocked_models(self.conn)
        there = tables_in(self.conn) if rejected else set()
        self.checks["not_run"] = len(not_run)
        for model_path, expr, passed, detail, severity, checked_at in current:
            if passed:
                # One that passed before a build that failed says nothing about today's model.
                self.checks["passed"] += (model_path, expr) not in not_run
                continue
            sev = _severity(severity)
            self.checks["warned" if sev == "warn" else "failed"] += 1
            if sev == "error":
                self.failing_models.add(model_path)
            if judgements.columns_of(expr):
                # Rows that wait for somebody. Why they cannot be counted is said as for any other check.
                waits = detail and detail.endswith(judgements.WAITING)
                self.add("judge" if waits else "assertion", sev, f"Rows to go through in {model_path}", model_path,
                         detail or expr, at=stamp(checked_at), path=self._path(model_path))
                continue
            stopped = sev == "error" and model_path in rejected and waits_for_checks(self.by_name[model_path])
            self.add("assertion", sev, f"Check failed in {model_path}", model_path,
                     f"{expr} · {detail}" if detail else expr, at=stamp(checked_at), path=self._path(model_path),
                     sql=failing_rows_sql(
                         self.by_name[model_path], expr, rejected=model_path in rejected, model_map=self.by_name),
                     **({"earlier_rows": model_path.lower() in there} if stopped else {}))

    def _builds(self) -> None:
        """Builds and scripts whose latest run failed."""
        for target, run_type, error, started_at in metadata_rows(
            self.conn,
            """
            SELECT target, run_type, error, started_at FROM (
                SELECT target, run_type, status, error, started_at,
                       row_number() OVER (PARTITION BY target ORDER BY started_at DESC) AS rn
                FROM _havn.run_log
            ) WHERE rn = 1 AND status IN ('error', 'failed')
            """,
        ):
            # A failed check already has its own, more specific entry.
            if (error or "").startswith("assertion failed:"):
                continue
            is_model = target in self.by_name
            if is_model:
                self.failing_models.add(target)
            file = self._path(target) if is_model else _source_file(self.project_dir, target, run_type)
            if file is None and run_type in ("transform", "ingest", "export"):
                continue  # it was deleted or renamed, so there is nothing left to put right
            first_line = error.splitlines()[0] if error else ""
            at_line = _NAMED_LINE.search(first_line)
            what = "Build" if run_type == "transform" else (run_type or "Run").capitalize()
            self.add("build", "error", f"{what} failed: {target}", target, first_line[:300], at=stamp(started_at),
                     path=file or (target if "/" in (target or "") else None),
                     line=int(at_line.group(1)) if at_line else None)

    def _contracts(self) -> None:
        known = {c.name for c in discover_contracts(self.project_dir / "contracts")}
        for name, model_name, passed, severity, detail, checked_at in metadata_rows(
            self.conn,
            """
            SELECT contract_name, model, passed, severity, detail, checked_at
            FROM _havn.contract_results
            QUALIFY row_number() OVER (PARTITION BY contract_name ORDER BY checked_at DESC) = 1
            """,
        ):
            if passed or name not in known:
                continue
            self.checks["contracts_failed"] += 1
            self.add("contract", _severity(severity), f"Contract broken: {name}", model_name, _contract_detail(detail),
                     at=stamp(checked_at), path=self._path(model_name))

    def _late_sources(self) -> None:
        for model_path, table, age, max_age, severity, error, checked_at in metadata_rows(
            self.conn,
            """
            SELECT model_path, source_table, age_seconds, max_age_seconds, severity, error, checked_at FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY model_path, source_table ORDER BY checked_at DESC
                ) AS rn
                FROM _havn.source_freshness
            ) WHERE rn = 1 AND is_stale
            """,
        ):
            model = self.by_name.get(model_path)
            if model is None or table not in {f["table"] for f in model.source_freshness}:
                continue
            if error:
                detail = error
            elif age is not None and max_age:
                detail = f"last load {_hours(age)} ago, expected within {_hours(max_age)} · read by {model_path}"
            else:
                detail = f"read by {model_path}"
            self.add("freshness", _severity(severity), f"Source late: {table}", table, detail,
                     at=stamp(checked_at), path=self._path(model_path))

    def _not_all_loaded(self) -> None:
        """A table that does not add up to what its source says itself."""
        for table in control_totals.compared(self.conn):
            found = control_totals.standing(self.conn, table)
            if found is None or not found.differences:
                continue
            most, keys, told = (
                found.differences[0],
                len({d.key for d in found.differences}),
                own_totals.may_see(self.conn, self.project_dir, found, self.user),
            )
            self.add(
                "control",
                "error",
                f"{table} differs from {found.source}",
                table,
                f"{keys} account(s) do not agree with the trial balance. "
                f"Largest: {most.key} {most.name or ''} in {most.period:%Y-%m}, "
                f"{most.stated:,} in {found.source} and {most.loaded:,} here"
                if told
                else DETAILS_KEPT_BACK,
                at=found.at,
                sql=control_totals.differences_sql(table) if told else None,
                # Another load with the same differences is no news.
                since=[[d.period.isoformat(), d.key, str(d.stated - d.loaded)] for d in found.differences],
            )

    def _anomalies(self) -> None:
        """What was unusual in the last seven days and has not gone back to normal."""
        tables = tables_in(self.conn)
        strange = metadata_rows(
            self.conn,
            """
            SELECT model_name, metric, message, z_score, detected_at, mean_value, stddev_value FROM (
                SELECT *, row_number() OVER (
                    PARTITION BY model_name, metric ORDER BY detected_at DESC
                ) AS rn
                FROM _havn.anomaly_log
                WHERE detected_at >= now() - INTERVAL 7 DAY
            ) WHERE rn = 1
            """,
        )
        settled = back_to_usual(self.conn, [(r[0], r[1], r[5], r[6], r[4]) for r in strange],
                                self.config.quality.anomaly_detection.threshold)
        for (model_name, metric, message, z, detected_at, *_), over in zip(strange, settled):
            if over is not None or (model_name not in self.by_name and (model_name or "").lower() not in tables):
                continue
            if metric.startswith("empty(") and not self.withheld(model_name):
                title = f"{metric[len('empty('):-1]} lost its values in {model_name}"
            else:
                title = f"Unusual {metric.replace('_', ' ')} in {model_name}"
            self.add("anomaly", "warn", title, model_name, f"{message} (z={z:.1f})" if z is not None else message,
                     at=stamp(detected_at), path=self._path(model_name))

    def _answers(self) -> None:
        """What the simple view says with a warning beside a saved answer."""
        for a in answers.list_answers(self.project_dir):
            stored = answers.load_checks(self.project_dir, a["slug"])
            checks = answers.shown_checks(self.conn, self.project_dir, stored.get("checks") or [], a, self.user, "en")
            # What a source has more of is said once, and not of every answer that reads it.
            off = [
                c
                for c in checks
                if c.get("status") in ("fail", "warn") and not str(c.get("id")).startswith("all_loaded_")
            ]
            off.sort(key=lambda c: c["status"] != "fail")
            if off:
                self.add("answer", "error" if off[0]["status"] == "fail" else "warn",
                         f"Answer: {pick(a.get('title'), 'en')}", a["slug"],
                         " · ".join(_off(c) for c in off), at=stamp(stored.get("checked_at")),
                         # Not the text: it is shorter for those a policy limits.
                         since=sorted([str(c.get("id")), c["status"]] for c in off))

    def _held(self) -> None:
        """Tables that were restored and are held as they are."""
        for model_path, h in held_models(self.conn).items():
            why = h["reason"]
            if self.withheld(model_path):
                why = DETAILS_KEPT_BACK.rstrip(".")
            by = f" by {h['held_by']}" if h["held_by"] and why == h["reason"] else ""
            self.add("held", "warn", f"{model_path} is held", model_path,
                     f"{why}{by}. Builds leave it alone until it is released.",
                     at=h["held_at"], path=self._path(model_path))

    def _interrupted_deploys(self) -> None:
        """Deploys a server restart cut short, with a snapshot to go back to."""
        for d in list_deploys(self.conn, limit=50):
            if d.get("restorable"):
                self.add("deploy", "error", f"Deploy of {d['ref']} to {d['env']} was interrupted", d["env"],
                         f"{len(d.get('models') or [])} model(s) may be half deployed. "
                         "Restore puts them back as they were before this deploy.",
                         at=d.get("finished_at") or d.get("started_at"), deploy_id=d["id"])

    def _unscheduled(self) -> None:
        """One entry for the tables behind the dashboards that no schedule refreshes, as the dashboards say it."""
        widgets = [w for d in list_dashboards(self.conn) for w in d.get("widgets") or []]
        if not widgets:
            return
        behind = models_behind(widgets, self.project_dir, load_metrics(self.project_dir)[0])
        names = [t["name"] for t in standing_still(self.project_dir, self.config, self.conn, behind)]
        if names:
            tables, more = ("table", "has") if len(names) == 1 else ("tables", "have"), len(names) - 3
            self.add("unscheduled", "warn", f"{len(names)} {tables[0]} behind the dashboards {tables[1]} no schedule",
                     ", ".join(names),
                     f"{', '.join(names[:3])}{f' and {more} more' if more > 0 else ''}. "
                     "Their numbers change only when somebody runs it.")

    # -- for the page -------------------------------------------------------

    def shown(self, before: list[dict], limit: int | None) -> dict[str, Any]:
        """The queue, after the entries in ``before``: what is on it, what was put away, and all that fails."""
        entries = [*before, *self.entries]
        entries.sort(key=lambda a: a["at"] or "", reverse=True)
        entries.sort(key=lambda a: (a["severity"] != "error", _KIND_ORDER.get(a["kind"], 9)))
        for entry in entries:
            if entry["kind"] in _FROM_ROWS and self.withheld(entry["subject"]):
                entry["detail"] = DETAILS_KEPT_BACK
                entry["sql"] = None
        away = dismissals.dismissed(self.project_dir)
        for entry in entries:
            entry["key"] = dismissals.key(entry, entry.pop("since", entry["at"]))
        left = [a for a in entries if a["key"] not in away]
        return {
            "failing": _failing(entries),
            "dismissed": [{**a, "dismissed_by": away[a["key"]].get("by")} for a in entries if a["key"] in away],
            "attention": left[:limit],
            "attention_total": len(left),
        }


def _failing(entries: list[dict]) -> list[str]:
    """What fails now, by the name a run gives it: put away or not, and never cut short."""
    return sorted({str(a["title"]).removeprefix("Contract broken: ") if a["kind"] == "contract" else a["subject"]
                   for a in entries if a["severity"] == "error" and a["kind"] in ("assertion", "build", "contract")})


def _source_file(project_dir: Path, target: str, run_type: str | None) -> str | None:
    """The file behind a run of a script or a model, or None when it is no longer there."""
    if run_type not in ("transform", "ingest", "export") or not target:
        return None
    if run_type == "transform":
        schema, _, name = target.rpartition(".")
        found = [p for p in (project_dir / run_type).rglob("*")
                 if p.stem.lower() == name.lower() and p.suffix in (".sql", ".py")]
        found = [p for p in found if p.parent.name.lower() == schema.lower()] or found
    else:
        found = [p for p in (project_dir / run_type / target,) if p.is_file()]
    return found[0].relative_to(project_dir).as_posix() if found else None


def _off(check: dict) -> str:
    """A check that does not hold. Its label says what should be, so that is not what to begin with."""
    label, detail = str(check.get("label") or ""), str(check.get("detail") or "")
    if check["status"] == "warn" and detail:
        return detail[0].upper() + detail[1:]
    return f"Does not hold: {label}" + (f" ({detail})" if detail else "")


def _hours(seconds: float) -> str:
    h = seconds / 3600
    if h < 1:
        return f"{max(1, round(seconds / 60))}m"
    if h < 48:
        return f"{h:.0f}h"
    return f"{h / 24:.0f}d"


def _contract_detail(detail: Any) -> str:
    """One line from a contract result's JSON detail."""
    if detail is None:
        return ""
    try:
        parsed = json.loads(detail) if isinstance(detail, str) else detail
    except Exception:
        return str(detail)[:300]
    if isinstance(parsed, list):
        failed = [d for d in parsed if isinstance(d, dict) and d.get("passed") is False]
        if failed:
            return "; ".join(
                f"{d.get('assertion') or d.get('expression') or d.get('name', '')} {d.get('detail', '')}".strip()
                for d in failed[:3]
            )[:300]
    if isinstance(parsed, dict):
        return str(parsed.get("detail") or parsed.get("message") or "")[:300]
    return str(parsed)[:300]
