"""One phase of a pipeline run: its nodes, started as soon as what they read is done.

:mod:`havn.engine.pipeline_engine` runs the phases one after another. Inside
one, the thread that called it plans, submits and reports, and each node runs
on a worker of a thread pool with its own cursor. The workers only ever talk
to the coordinating thread through a queue, so everything else here is
touched by that thread alone.
"""

from __future__ import annotations

import logging
import queue
import re
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from graphlib import TopologicalSorter
from typing import TYPE_CHECKING, Any

import duckdb

from havn.engine.database import log_run
from havn.engine.pipeline_plan import Phase, PlanNode
from havn.engine.prebuild_gate import run_prebuild_gate
from havn.engine.run_origin import interrupting
from havn.engine.write_queue import cursor_for

if TYPE_CHECKING:
    from havn.engine.pipeline_engine import PipelineRun

logger = logging.getLogger("havn.pipeline")

# Node statuses (as build_one_model, run_script and load_seed return them)
# that fail the run: what `havn transform` exits 1 for, plus a policy
# denial, which run_log records as an error and the run history therefore
# shows as failed.
FAILED = frozenset({"error", "assertion_failed", "policy_denied"})
# "cancelled": a script or a build that was stopped mid-way.
SKIPPED = frozenset({"skipped", "skipped_upstream_blocked", "source_stale", "cancelled"})

GATE_REFUSED = "pre-build validation failed"
_FOLLOWS_A_FAILED_PARENT = re.compile(r"upstream (\S+) failed to bind")


class PhaseRun:
    """``carry`` names the failures of an earlier step, which hold back every node of this one."""

    def __init__(self, run: PipelineRun, phase: Phase, main: Any, carry: str) -> None:
        self.run, self.phase, self.main, self.carry = run, phase, main, carry
        self.spec, self.tally, self.nodes = run.spec, run.tally, phase.nodes
        self.step = run.result.steps[phase.index] if run.spec.ordered else None
        self.workers = 1 if phase.sequential else run.max_workers

        # Pre-build validation. With ingest scripts or seeds in this phase,
        # the tables they load may not exist yet, so the gate waits until
        # every one of them has finished and runs just before the first
        # transform is submitted; no transform starts before that.
        self.loaders_left = sum(1 for n in phase.nodes.values() if n.kind in ("ingest", "seed"))
        self.gate_pending = run.spec.gate and bool(phase.models) and not carry
        self.gate_findings: dict[str, tuple[str, int | None]] = {}

        # State shared by the workers' build_one_model calls (see its
        # docstring for why no lock is needed).
        self.results: dict[str, str] = {}
        self.blocked: set[str] = set()
        self.refused: dict[str, tuple[str, str]] = {}

        self.reports: queue.Queue = queue.Queue()
        self.active = 0
        self.pending: list[str] = []
        self.outcomes: dict[str, dict] = {}
        self.failures: list[str] = []
        self.attempts = 1
        # A node that failed in this run, or that is held back because
        # something above it failed, maps to the failures it carries
        # ("ingest/orders.py"). Nothing that depends on it runs. Exports
        # are leaves, so a failed export blocks nothing in its phase.
        self.poisoned: dict[str, str] = {}
        # A model that was not built because something above it was held
        # back without failing (a stale error-severity source, a parent
        # rejected on an earlier run) maps to its own name. Models below it
        # are held back too, also through models this run does not select,
        # which build_one_model cannot see (it checks direct parents only).
        # That does not fail the run, and exports are not held back by it.
        self.held: dict[str, str] = {}

    def execute(self) -> tuple[list[str], str | None]:
        """Run the phase. Returns the labels of its failed nodes and its step error."""
        phase, step = self.phase, self.step
        if step is not None and not self.carry:
            step.ran = True
        if not self.nodes:
            if step is not None and step.ran:
                step.results = {} if phase.action in ("transform", "seed") else []
            return [], None
        if step is not None and step.ran:
            self.run.emit("step_start", index=phase.index, action=phase.action, targets=list(phase.targets))
        if not self.loaders_left and not self._passes_gate():
            self.tally.has_error = True
            self._end_step(GATE_REFUSED)
            return [], GATE_REFUSED

        self._refuse_models()
        self.sorter = TopologicalSorter(phase.deps)
        self.sorter.prepare()
        self.executor = ThreadPoolExecutor(max_workers=self.workers)
        try:
            self._coordinate()
        finally:
            try:
                # Every submitted node has reported its end by now (or the
                # loop itself broke); wait for the threads to be gone too.
                self.executor.shutdown(wait=True, cancel_futures=True)
            except Exception:
                pass

        error = GATE_REFUSED if self.tally.gate_failed else self._failed_nodes() if self.failures else None
        self._end_step(error)
        for nid, res in self.outcomes.items():
            n = self.nodes[nid]
            self.run.result.nodes.append({"phase": phase.index, "kind": n.kind, "name": n.name,
                                          "status": res.get("status"), "error": res.get("error")})
        return self.failures, error

    # -- the coordinating thread --------------------------------------------

    def _coordinate(self) -> None:
        if not self._stopping():
            self._admit_ready()
            self._submit_pending()
        while self.sorter.is_active() or self.active > 0:
            if self.tally.gate_failed and self.active == 0:
                self.tally.has_error = True
                return
            # On cancel, drain: running nodes break off (run_script and
            # build_one_model interrupt them) and report normally,
            # and the run ends only when none is left, so the caller
            # never frees the warehouse while a node still writes.
            if self._stopping() and self.active == 0:
                return
            try:
                what, nid, report = self.reports.get(timeout=2)
            except queue.Empty:
                continue
            node = self.nodes[nid]
            if what == "start":
                self.run.emit("node_start", **self._described(node))
            elif what == "retry":
                self.attempts = max(self.attempts, report + 1)
                self.run.emit("retry", kind=node.kind, name=node.name, action=node.kind,
                              attempt=report, retries=self.spec.retries, delay=self.spec.retry_delay)
            else:
                self.active -= 1
                self._record(node, report)
                self.sorter.done(nid)
                if not self._stopping():
                    self._admit_ready()
                    self._submit_pending()

    def _stopping(self) -> bool:
        """Cancelled: start nothing new, and wait until what runs has broken off."""
        if self.run.cancel.is_set() and not self.tally.cancelled:
            self.tally.cancelled = True
            if self.active:
                logger.info("Pipeline run %s cancelled; waiting for %d running node(s)",
                            self.run.run_id, self.active)
                self.run.emit("cancelling", run_id=self.run.run_id, running=self.active)
        return self.tally.cancelled

    def _admit_ready(self) -> None:
        """Queue the nodes that became ready, holding back the poisoned ones."""
        todo = list(self.sorter.get_ready())
        while todo:
            nid = todo.pop(0)
            waits = self.phase.deps.get(nid, ())
            failed = [self.poisoned[d] for d in waits if d in self.poisoned]
            if self.carry:
                failed.append(self.carry)
            soft = [self.held[d] for d in waits if d in self.held] if self.nodes[nid].kind == "transform" else []
            if failed or soft:
                self._hold_back(nid, failed or soft, failed=bool(failed))
                todo.extend(self.sorter.get_ready())
            else:
                self.pending.append(nid)

    def _submit_pending(self) -> None:
        i = 0
        while i < len(self.pending) and self.active < self.workers:
            if self.nodes[self.pending[i]].kind == "transform":
                if self.gate_pending and self.loaders_left:
                    i += 1  # held back until the loaders are done
                    continue
                if not self._passes_gate():
                    return  # the coordinating loop sees gate_failed and stops
            nid = self.pending.pop(i)
            self.run.number(nid)
            try:
                self.executor.submit(self._work, nid)
            except RuntimeError:
                return  # interpreter shutting down
            self.active += 1

    def _hold_back(self, nid: str, reasons: list[str], *, failed: bool) -> None:
        """Report ``nid`` as not run because of ``reasons`` above it."""
        node = self.nodes[nid]
        reason = ", ".join(sorted({r for rs in reasons for r in rs.split(", ")}))
        error = f"upstream {'failed' if failed else 'blocked'}: {reason}"
        if failed:
            self.poisoned[nid] = reason
        else:
            self.held[nid] = node.name
        if node.kind == "transform":
            # As build_one_model does for a blocked parent: a run_log skip
            # and the blocked set, no model state.
            self.results[node.name] = "skipped_upstream_blocked"
            self.blocked.add(node.name)
            self.tally.models_run.append(node.name)
            self._log_model(self.main, node.name, "skipped", error)
        self.outcomes[nid] = res = {"status": "skipped_upstream_blocked", "error": error}
        self._emit_end(node, res, held_back=True)
        self.tally.skipped += 1
        self.sorter.done(nid)

    def _record(self, node: PlanNode, res: dict) -> None:
        """What a node that has ended means for the run and for the nodes below it."""
        tally, status = self.tally, res.get("status", "error")
        self.outcomes[node.id] = res
        self._emit_end(node, res)
        if node.kind in ("ingest", "seed"):
            self.loaders_left -= 1
        if node.kind == "transform":
            tally.models_run.append(node.name)
            if status == "assertion_failed":
                tally.assertion_failed += 1
            elif status == "built":
                tally.built += 1
            elif status in ("source_stale", "skipped_upstream_blocked"):
                self.held[node.id] = node.name
        if status in FAILED:
            tally.has_error = True
            tally.failed += 1
            self.failures.append(node.label)
            if node.kind != "export":
                self.poisoned[node.id] = node.label
        elif status in SKIPPED:
            tally.skipped += 1
            tally.stopped = tally.stopped or status == "cancelled"
        else:
            tally.completed += 1

    # -- models that may not be built ---------------------------------------

    def _refuse_models(self) -> None:
        from havn.engine.transform.discovery import blocked_models
        from havn.engine.transform.orchestration import refused_models

        models = self.phase.models
        if not models:
            return
        # A rejected parent outside this selection still blocks its children, as in `havn transform`.
        self.blocked = blocked_models(self.main) - {m.full_name for m in models}
        if self.carry:
            return
        self.refused = refused_models(self.main, models, self.run.project_dir, unit_tests=self.spec.unit_tests)
        for name, (status, reason) in self.refused.items():
            self.results[name] = status
            self.blocked.add(name)
            self._log_model(self.main, name, "error", reason)

    def _passes_gate(self) -> bool:
        """Validate what can still be built, the first time this is asked."""
        if self.gate_pending:
            self.gate_pending = False
            # A model whose loader failed has nothing to validate against and will not run.
            doomed = self._doomed_models()
            live = [m for m in self.phase.models if m.full_name not in doomed]
            run = self.run
            if live and not run_prebuild_gate(run.conn, live, self._note_finding, project_dir=run.project_dir):
                self.tally.gate_failed = True
                self._log_findings()
        return not self.tally.gate_failed

    def _doomed_models(self) -> set[str]:
        """Models below a failure in this phase, held back or about to be."""
        dependents: dict[str, set[str]] = {}
        for nid, waits in self.phase.deps.items():
            for dep in waits:
                dependents.setdefault(dep, set()).add(nid)
        doomed: set[str] = set()
        stack = list(self.poisoned)
        while stack:
            for nxt in dependents.get(stack.pop(), ()):
                if nxt not in doomed:
                    doomed.add(nxt)
                    stack.append(nxt)
        return {self.nodes[n].name for n in doomed if self.nodes[n].kind == "transform"}

    def _note_finding(self, event: str, data: dict) -> None:
        if data.get("severity") == "error" and data.get("model"):
            # The first finding says what is wrong; a later one may add where.
            message, line = self.gate_findings.get(data["model"], (str(data.get("message") or ""), None))
            self.gate_findings[data["model"]] = (message, line if line is not None else data.get("line"))
        self.run.emit(event, **data)

    def _log_findings(self) -> None:
        """Write what the pre-build check refused to the run history.

        Nothing is built when the check fails, so without this the run leaves
        no trace of why it stopped: Runs and Home showed the scripts before it
        and nothing else.
        """
        for name, (message, line) in self.gate_findings.items():
            # A model that only failed because one above it did is held back,
            # as it would have been had the build got that far.
            above = _FOLLOWS_A_FAILED_PARENT.search(message)
            if above:
                self._log_model(self.main, name, "skipped",
                                f"upstream blocked: {above.group(1)} failed pre-build validation")
            else:
                at = f" (line {line})" if line is not None else ""
                self._log_model(self.main, name, "error", f"pre-build validation{at}: {message}")

    # -- on a worker ---------------------------------------------------------

    def _work(self, nid: str) -> None:
        cur = cursor_for(self.run.conn)
        self.reports.put(("start", nid, None))
        res: dict = {}
        try:
            res = self._try(self.nodes[nid], cur)
        finally:
            # A script still running after its timeout owns the cursor;
            # closing it under a running query is not safe.
            if not res.get("orphaned"):
                try:
                    cur.close()
                except Exception:
                    pass
            # Reported only once the cursor is closed: the run (and the
            # server's run gate) must not end while a node still holds it.
            self.reports.put(("end", nid, res or {"status": "error", "error": "node crashed"}))

    def _try(self, node: PlanNode, cur: Any) -> dict:
        """Run the node, and again as often as the run says when it fails."""
        cancel, spec = self.run.cancel, self.spec
        if cancel.is_set():
            # Submitted, but the run was cancelled before it started.
            return {"status": "cancelled", "error": "Cancelled before it started", "attempts": 1}
        attempt = 0
        while True:
            try:
                res = self._run_once(node, cur)
            except Exception as e:
                logger.error("Node %s failed: %s", node.id, e, exc_info=True)
                if node.kind == "transform":
                    self._log_model(cur, node.name, "error", str(e))
                res = {"status": "error", "error": str(e)}
            if attempt >= spec.retries or not _retryable(res) or cancel.is_set():
                break
            attempt += 1
            logger.warning("Pipeline node %s failed; retry %d/%d after %ss",
                           node.name, attempt, spec.retries, spec.retry_delay)
            self.reports.put(("retry", node.id, attempt))
            if self.run.wait(spec.retry_delay):
                break
            if node.kind == "transform":
                # Let build_one_model take the model again.
                self.results.pop(node.name, None)
                self.blocked.discard(node.name)
        return {**res, "attempts": attempt + 1}

    def _run_once(self, node: PlanNode, cur: Any) -> dict:
        if node.kind == "transform":
            return self._build(node.model, cur)
        return self._load_seed(node, cur) if node.kind == "seed" else self._run_script(node, cur)

    def _run_script(self, node: PlanNode, cur: Any) -> dict:
        from havn.engine.runner import run_script

        res = run_script(cur, node.path, node.kind, pipeline_run_id=self.run.run_id,
                         force=self.spec.force, run_as=self.spec.user or None, cancel=self.run.cancel)
        out = {"status": res["status"], "duration_ms": res.get("duration_ms", 0),
               "error": res.get("error"), "orphaned": bool(res.get("orphaned"))}
        if node.kind == "ingest":
            out["rows_affected"] = res.get("rows_affected", 0)
        return out

    def _load_seed(self, node: PlanNode, cur: Any) -> dict:
        from havn.engine.seeds import load_seed

        try:
            with interrupting(cur, self.run.cancel):
                res = load_seed(cur, node.path, "seeds", self.spec.force)
        except duckdb.InterruptException:
            log_run(cur, "seed", node.name, "cancelled", pipeline_run_id=self.run.run_id)
            return {"status": "cancelled"}
        except Exception as e:
            log_run(cur, "seed", node.name, "error", error=str(e), pipeline_run_id=self.run.run_id)
            return {"status": "error", "error": str(e)}
        return {"status": res["status"], "duration_ms": res["duration_ms"], "row_count": res["row_count"]}

    def _build(self, model: Any, cur: Any) -> dict:
        from havn.engine.transform.orchestration import build_one_model

        run = self.run
        outcome = build_one_model(
            cur, model, self.phase.model_map, self.results, self.blocked,
            force=self.spec.force, project_dir=run.project_dir,
            rewind_config=run.config.rewind if run.rewind_id else None, run_id=run.rewind_id,
            pipeline_run_id=run.run_id, run_profiles=run.run_profiles, echo=self.spec.echo, cancel=run.cancel,
        )
        refused = self.refused.get(model.full_name)
        return {"status": outcome.status, "duration_ms": outcome.duration_ms, "row_count": outcome.row_count,
                "error": refused[1] if refused else outcome.error, "checks": outcome.checks(), "refused": bool(refused)}

    def _log_model(self, conn: Any, name: str, status: str, error: str) -> None:
        try:
            log_run(conn, "transform", name, status, error=error, pipeline_run_id=self.run.run_id)
        except Exception:
            logger.debug("Could not record %s of %s", status, name, exc_info=True)

    # -- what is said about it ----------------------------------------------

    def _described(self, node: PlanNode) -> dict:
        return {"id": node.id, "kind": node.kind, "name": node.name, "num": self.run.number(node.id),
                "materialized": node.model.materialized if node.kind == "transform" else None}

    def _emit_end(self, node: PlanNode, res: dict, *, held_back: bool = False) -> None:
        self.run.emit(
            "node_end", **self._described(node),
            status=res.get("status", "error"), duration_ms=res.get("duration_ms", 0),
            row_count=res.get("row_count", 0), rows_affected=res.get("rows_affected", 0),
            error=res.get("error"), held=held_back, checks=res.get("checks"),
        )

    def _end_step(self, error: str | None) -> None:
        step, tally = self.step, self.tally
        if step is None or not step.ran:
            return
        step.attempts = self.attempts
        step.results = self._statuses()
        step.ok = not self.failures and not tally.gate_failed and not tally.cancelled
        step.error = error
        self.run.emit("step_end", index=self.phase.index, action=self.phase.action, ok=step.ok,
                      error=step.error, attempts=step.attempts)

    def _statuses(self) -> list | dict:
        ended = [(node, self.outcomes[nid].get("status")) for nid, node in self.nodes.items() if nid in self.outcomes]
        if self.phase.action in ("ingest", "export"):
            return [status for _, status in ended]
        return {node.name: status for node, status in ended}

    def _failed_nodes(self) -> str:
        action = self.phase.action
        failed = [(self.nodes[nid], res["status"]) for nid, res in self.outcomes.items() if res.get("status") in FAILED]
        if action == "transform" or (action is None and all(n.kind == "transform" for n, _ in failed)):
            count = [status for _, status in failed].count
            said = f"transform failed: {count('error')} errors, {count('assertion_failed')} assertion failures"
            return said + (f", {count('policy_denied')} policy denials" if count("policy_denied") else "")
        return f"{action or 'pipeline'} failed: {_names(n for n, _ in failed)}"


def _names(nodes: Iterable[PlanNode]) -> str:
    return ", ".join(n.name for n in nodes)


def _retryable(res: dict) -> bool:
    # A script still running after its timeout owns its cursor;
    # running it again would race it. Assertion failures, stale
    # sources and denials come out the same on a second try.
    return res.get("status") == "error" and not res.get("orphaned") and not res.get("refused")
