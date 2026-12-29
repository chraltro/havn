"""Python script runner for ingest and export scripts.

Scripts can be:
- .py files with top-level code (db connection is pre-injected)
- .py files with a legacy run(db) function (backward compatible)
- .dpnb notebooks (executed cell-by-cell)
"""

from __future__ import annotations

import ast
import importlib.util
import io
import logging
import os
import re
import threading
import traceback
from collections.abc import Callable
from pathlib import Path

import duckdb
from rich.markup import escape

from havn.console import HavnConsole

from havn.engine import script_supervisor
from havn.engine.database import ensure_meta_table, log_run
from havn.engine.secrets import redact, redact_result
from havn.engine.script_supervisor import (
    SCRIPT_TIMEOUT_SECONDS,
    _capture_thread_output,
    _run_supervised,
    _timeout_message,
    orphaned_script,
)
from havn.textio import read_project_text

logger = logging.getLogger("havn.runner")
console = HavnConsole()

# Lazy import to avoid circular deps; actual instance lives in circuit_breaker module
_circuit_breaker = None


def _get_circuit_breaker():
    """Return the default CircuitBreaker instance (lazy import)."""
    global _circuit_breaker
    if _circuit_breaker is None:
        from havn.engine.circuit_breaker import default_breaker
        _circuit_breaker = default_breaker
    return _circuit_breaker


_PRAGMA_RE = None  # lazily compiled in _parse_pragma


def _parse_pragma(source: str) -> dict[str, str]:
    """Parse `# @havn: key=value [key=value ...]` directives from the top of a
    script. Only the first 30 non-blank lines are scanned, and scanning stops
    at the first non-comment, non-docstring line.

    Returns a dict like ``{"schedule": "once"}``. Unknown keys are kept so the
    caller can decide how to handle them (and so we don't error on typos).
    """
    global _PRAGMA_RE
    if _PRAGMA_RE is None:
        import re
        # Match: optional leading whitespace, '#', whitespace, '@havn:', then
        # the directive body. Body is "key=value" pairs separated by whitespace
        # or commas.
        _PRAGMA_RE = re.compile(r"^\s*#\s*@havn\s*:\s*(.+?)\s*$")

    pragmas: dict[str, str] = {}
    inside_docstring = False
    docstring_quote: str | None = None

    for i, line in enumerate(source.splitlines()):
        if i > 30:
            break
        stripped = line.strip()

        # Track triple-quoted module docstring so we don't try to parse pragmas
        # from inside it (and so it doesn't end our scan early).
        if not inside_docstring:
            handled_docstring = False
            for q in ('"""', "'''"):
                if stripped.startswith(q):
                    rest = stripped[3:]
                    if q in rest:
                        # Single-line docstring like '"""hello"""'
                        handled_docstring = True
                    else:
                        inside_docstring = True
                        docstring_quote = q
                        handled_docstring = True
                    break
            if handled_docstring:
                continue
        else:
            if docstring_quote and docstring_quote in stripped:
                inside_docstring = False
                docstring_quote = None
            continue

        if not stripped:
            continue
        if stripped.startswith("#"):
            m = _PRAGMA_RE.match(line)
            if m:
                body = m.group(1)
                # Split on commas or whitespace
                import re as _re
                for part in _re.split(r"[,\s]+", body):
                    if "=" not in part:
                        continue
                    k, _, v = part.partition("=")
                    k = k.strip().lower()
                    v = v.strip()
                    if k:
                        pragmas[k] = v
            continue

        # First non-comment, non-blank, non-docstring line: stop scanning.
        # Pragmas only live at the top of the file.
        break

    return pragmas


def _notebook_pragma_source(raw: str) -> str:
    """Source of a notebook's first code cell, where its pragmas live.

    The .dpnb file is JSON, so ``_parse_pragma`` on the file itself never
    found anything and a notebook could not raise its idle timeout.
    """
    import json

    try:
        cells = json.loads(raw).get("cells", [])
    except Exception:
        return ""
    for cell in cells:
        if isinstance(cell, dict) and cell.get("type") == "code":
            src = cell.get("source", "")
            return "".join(src) if isinstance(src, list) else str(src)
    return ""


def _idle_timeout_pragma(pragmas: dict[str, str], name: str) -> float | None:
    """``# @havn: idle_timeout=<seconds>`` (0 = off), or None for the default."""
    raw = pragmas.get("idle_timeout")
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Script %s: ignoring idle_timeout=%r (not a number)", name, raw)
        return None
    return max(0.0, value)


def _has_prior_success(conn: duckdb.DuckDBPyConnection, target: str) -> bool:
    """True if `_havn.run_log` has a prior successful run for this target."""
    try:
        row = conn.execute(
            "SELECT 1 FROM _havn.run_log WHERE target = ? AND status = 'success' LIMIT 1",
            [target],
        ).fetchone()
        return row is not None
    except Exception:
        # Table may not exist yet on first run, or backend may not support it.
        return False


def _has_run_function(source: str) -> bool:
    """Check if Python source defines a top-level run() function."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    return any(
        isinstance(node, ast.FunctionDef) and node.name == "run"
        for node in tree.body
    )


def _load_module(script_path: Path):
    """Dynamically load a Python module from a file path."""
    spec = importlib.util.spec_from_file_location(script_path.stem, script_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {script_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_notebook_as_script(
    conn: duckdb.DuckDBPyConnection,
    notebook_path: Path,
    on_cell_start: Callable | None = None,
    should_stop: Callable[[], bool] | None = None,
    viewer=None,
) -> dict:
    """Run a .dpnb notebook as a pipeline script.

    Captures per-cell timing and output, detects output tables for DAG
    integration, and returns detailed execution results. With a governed
    ``viewer`` the code cells run in a governed child process and SQL and
    ingest cells run governed on the server (see ``havn.engine.governance``).
    """
    from havn.engine.notebook import extract_notebook_outputs, load_notebook, run_notebook

    notebook = load_notebook(notebook_path)

    # Resolve project dir from notebook path for ingest cell support
    project_dir = None
    for parent in notebook_path.parents:
        if (parent / "project.yml").exists():
            project_dir = parent
            break

    # A pipeline step stops at the first failing cell: later cells would run
    # against whatever the failed one left half-built.
    if viewer is not None:
        from havn.engine.governance.python_host import run_notebook_governed

        result_nb = run_notebook_governed(
            conn, notebook, viewer, project_dir=project_dir,
            stop_on_error=True, on_cell_start=on_cell_start, should_stop=should_stop,
        )
    else:
        result_nb = run_notebook(
            conn, notebook, project_dir=project_dir,
            stop_on_error=True, on_cell_start=on_cell_start, should_stop=should_stop,
        )

    # Collect per-cell results
    cell_results = result_nb.get("cell_results", [])

    # Errors from the cells this run executed (not outputs saved in the file)
    errors = []
    for cr in cell_results:
        for output in cr.get("outputs", []):
            if output.get("type") == "error":
                errors.append(output.get("text", ""))

    duration_ms = result_nb.get("last_run_ms", 0)

    # Extract output table declarations
    output_tables = extract_notebook_outputs(notebook)

    # Count rows from output tables
    rows_affected = 0
    for table in output_tables:
        try:
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            rows_affected += count
        except Exception as e:
            logger.debug("Could not get result metadata: %s", e)

    # Build log_output from cell results so Job Results can show it
    log_lines: list[str] = []
    for cr in cell_results:
        cell_type = cr.get("type", "")
        cell_id = cr.get("cell_id", "")
        cell_dur = cr.get("duration_ms", 0)
        cell_label = f"[{cell_type}] {cell_id}" if cell_id else f"[{cell_type}]"
        for out in cr.get("outputs", []):
            text = out.get("text", "").strip()
            if text:
                log_lines.append(f"{cell_label}: {text}")
        if not any(out.get("text", "").strip() for out in cr.get("outputs", [])):
            if cr.get("has_error"):
                log_lines.append(f"{cell_label}: (error, {cell_dur}ms)")
            elif cell_dur:
                log_lines.append(f"{cell_label}: ok ({cell_dur}ms)")
    log_output = "\n".join(log_lines)

    if errors:
        error_msg = "\n".join(errors)
        return {
            "script": notebook_path.name,
            "status": "error",
            "duration_ms": duration_ms,
            "log_output": error_msg + ("\n" + log_output if log_output else ""),
            "error": error_msg,
            "cell_results": cell_results,
            "skipped_cells": result_nb.get("skipped_cells", []),
            "output_tables": output_tables,
        }

    return {
        "script": notebook_path.name,
        "status": "success",
        "duration_ms": duration_ms,
        "log_output": log_output,
        "error": None,
        "rows_affected": rows_affected,
        "cell_results": cell_results,
        "output_tables": output_tables,
    }


def said(e: BaseException) -> str:
    """What an exception says. ``assert`` and a bare ``raise`` say nothing and ``sys.exit(1)`` only a number,
    and a failure without a reason was taken for no failure."""
    text = str(e)
    if isinstance(e, SystemExit) and (not text or text.lstrip("-").isdigit()):
        return f"The script ended with exit code {text or 0}"
    return text if text.strip() else type(e).__name__


def _traceback_of(e: BaseException, script_path: Path) -> str:
    """The traceback from the script's own code on, with the project's files named from the project folder.

    What havn did to start the script says nothing about what is wrong in it,
    and a path from the project folder can be opened in the editor.
    """
    own = e.__traceback__
    while own is not None and own.tb_frame.f_code.co_filename != str(script_path):
        own = own.tb_next
    if own is None and isinstance(e, SyntaxError):
        lines = traceback.format_exception_only(type(e), e)
    else:
        lines = traceback.format_exception(type(e), e, own or e.__traceback__)
    root = next((d for d in script_path.parents if (d / "project.yml").is_file()), None)
    text = "".join(lines)
    return text.replace(f'File "{root}{os.sep}', 'File "') if root else text


def run_script(
    conn: duckdb.DuckDBPyConnection,
    script_path: Path,
    script_type: str = "ingest",
    timeout: int = SCRIPT_TIMEOUT_SECONDS,
    use_circuit_breaker: bool = True,
    pipeline_run_id: str | None = None,
    force: bool = False,
    run_as=None,
    cancel: threading.Event | None = None,
) -> dict:
    """Run a single script (.py or .dpnb).

    Every script execution is acquired against the ResourceManager so it
    shows up in the UI's Active Tasks list and can be cancelled. The
    category is picked from ``script_type``:

    - ``ingest`` → ``streaming`` (bringing data in)
    - ``export`` → ``system``    (writing data out / side-effects)
    - anything else → ``system``

    Scripts may declare a top-of-file pragma to control re-run behavior::

        # @havn: schedule=once

    With ``schedule=once`` the script is skipped on subsequent runs unless
    ``force=True`` is passed (e.g. via the ``--force`` CLI flag or the
    "Force run" UI button). The check looks for any prior ``success`` row
    in ``_havn.run_log`` for the same target filename.

    Args:
        conn: DuckDB connection
        script_path: Path to the .py or .dpnb file
        script_type: "ingest" or "export" (for logging)
        timeout: Maximum execution time in seconds
        use_circuit_breaker: If True, wrap execution with the default circuit breaker
        pipeline_run_id: Shared ID grouping all executions in a pipeline run
        force: If True, bypass the ``schedule=once`` skip check.
        run_as: The user the script runs for (a ``Viewer`` or the user dict
            the server's auth returns), when a person started it from the web
            UI or API. If masking or row policies apply to that user, the
            script runs in a governed child process whose ``db`` applies
            them (see ``havn.engine.governance``). None -- CLI runs,
            scheduled jobs, the file watcher -- runs in-process as the
            system, which owns the warehouse file.
        cancel: Set to stop the script (a cancelled pipeline run); the
            operation it is part of has one of its own (``run_origin``). The
            result's status is then ``"cancelled"``; see ``_run_supervised``.
            A governed child process is not stopped by it and runs to its end.

    Returns:
        Dict with keys: script, status, duration_ms, log_output, error,
        and ``held`` with the new columns an ingest script brought that were
        masked, when there are any; see ``havn.engine.holding``
    """
    from havn.engine.holding import columns_before, hold_new, told
    from havn.engine.resource_manager import current_task, get_resource_manager
    from havn.engine.run_origin import current

    if cancel is None and (origin := current()) is not None:
        cancel = origin.cancel

    # Never start a script on a connection a timed-out script still holds:
    # DuckDB connections are not thread-safe, so the two would race. Checked
    # before anything else touches `conn` (the resource manager's SETs,
    # ensure_meta_table, the schedule=once lookup).
    orphan = orphaned_script(conn)
    if orphan is not None:
        msg = (
            f"Not starting {script_path.name}: {orphan} timed out earlier and is "
            "still running on this connection"
        )
        console.print(f"  [red]blocked[/red] [bold]{script_path.name}[/bold]: {msg}")
        logger.error(msg)
        return {
            "script": script_path.name, "status": "error", "duration_ms": 0,
            "log_output": msg, "error": msg, "orphaned": True,
        }

    category = "streaming" if script_type == "ingest" else "system"
    manager = get_resource_manager()
    label = f"{script_type}:{script_path.name}"
    with manager.acquire_sync(category, label, conn=conn):
        task = current_task()
        if task is not None:
            manager.register_cancel(task.task_id, conn.interrupt)
        before = columns_before(conn) if script_type == "ingest" else None
        result = _run_script_body(
            conn,
            script_path,
            script_type=script_type,
            timeout=timeout,
            use_circuit_breaker=use_circuit_breaker,
            pipeline_run_id=pipeline_run_id,
            force=force,
            run_as=run_as,
            cancel=cancel,
        )
        # A script that failed can have loaded some tables first; one still running holds the connection.
        held = [] if orphaned_script(conn) else hold_new(conn, before)
        if held:
            console.print(f"  [yellow]{escape(told(held))}[/yellow]")
            result = {**result, "held": held, "log_output": f"{result.get('log_output') or ''}\n{told(held)}".lstrip()}
        # Whoever may see the run may not be allowed to see the secrets it used.
        return redact_result(result)


def _project_dir_of(script_path: Path) -> Path | None:
    for parent in script_path.resolve().parents:
        if (parent / "project.yml").exists():
            return parent
    return None


def output_dir(script_path: Path, project_dir: Path | None) -> Path:
    """The folder an export script is given as ``out``: ``output/<script name>`` in the project."""
    from havn.engine.main_code import home_of

    out = home_of(project_dir or script_path.parent.parent) / "output" / script_path.stem
    out.mkdir(parents=True, exist_ok=True)
    return out


def apart_viewer(run_as, script_type: str = "export"):
    """Who a script that asks to be kept apart (``# @havn: isolate=true``) reads as when nothing governs
    the run: the person who started it, or the pipeline.

    An export sees what the simple view's own pages show, so what is hidden from everybody there is in no file.
    """
    page = script_type == "export"
    from dataclasses import replace

    from havn.engine.governance import Viewer, viewer_from_user

    if run_as is None:
        return Viewer(username="pipeline", role="admin", simple_view=True, on_page=page)
    return replace(viewer_from_user(run_as), simple_view=True, on_page=page)


def governed_viewer(conn, run_as, project_dir: Path | None, *, page: bool = False):
    """The Viewer to govern a run for, or None for the in-process path.

    ``page`` is for an export that is kept apart: see :func:`apart_viewer`.

    An administrator's own run is not governed for a mask made in the simple
    view, also on a server without accounts, where such a mask exempts nobody:
    a source loads the same after one of its columns is hidden from the
    language model. A run an agent starts is.
    """
    if run_as is None:
        return None
    from dataclasses import replace

    from havn.engine.governance import is_governed, viewer_from_user

    viewer = viewer_from_user(run_as)
    viewer = replace(viewer, on_page=False)
    if viewer.is_admin and not viewer.agent:
        viewer = replace(viewer, simple_view=True)
    if not is_governed(conn, viewer, project_dir):
        return None
    return replace(viewer, on_page=page and viewer.simple_view)


def _run_script_body(
    conn: duckdb.DuckDBPyConnection,
    script_path: Path,
    script_type: str = "ingest",
    timeout: int = SCRIPT_TIMEOUT_SECONDS,
    use_circuit_breaker: bool = True,
    pipeline_run_id: str | None = None,
    force: bool = False,
    run_as=None,
    cancel: threading.Event | None = None,
) -> dict:
    """Inner implementation — unchanged script-execution logic."""
    ensure_meta_table(conn)

    from havn.engine.no_python import is_no_python

    if is_no_python(run_as):
        msg = "This account cannot run Python. Somebody else can run the script, or a schedule."
        console.print(f"  [red]fail[/red] [bold]{script_path.name}[/bold]: {msg}")
        return {"script": script_path.name, "status": "error", "duration_ms": 0, "log_output": "", "error": msg}

    # --- Circuit breaker guard ---
    if use_circuit_breaker:
        breaker = _get_circuit_breaker()
        circuit_name = script_path.name
        try:
            state = breaker.get_state(circuit_name)
        except Exception:
            state = None

        if state is not None:
            from havn.engine.circuit_breaker import CircuitState
            if state == CircuitState.OPEN:
                msg = f"Circuit breaker OPEN for '{circuit_name}' — skipping execution"
                console.print(f"  [yellow]circuit open[/yellow] [bold]{circuit_name}[/bold] — skipped")
                logger.warning(msg)
                return {
                    "script": script_path.name,
                    "status": "skipped",
                    "duration_ms": 0,
                    "log_output": msg,
                    "error": msg,
                }

    if not script_path.exists():
        raise FileNotFoundError(f"Script not found: {script_path}")

    # --- Schedule pragma (e.g. `# @havn: schedule=once`) ---
    # Read the file once and stash it so we can reuse it as the script body
    # below (avoids a second disk read).
    try:
        _source_cache = read_project_text(script_path)
    except Exception:
        _source_cache = ""

    pragmas = _parse_pragma(
        _notebook_pragma_source(_source_cache) if script_path.suffix == ".dpnb" else _source_cache
    )
    idle_timeout = _idle_timeout_pragma(pragmas, script_path.name)
    schedule = pragmas.get("schedule", "always").lower()
    if schedule == "once" and not force and _has_prior_success(conn, script_path.name):
        msg = (
            f"schedule=once and {script_path.name} has already succeeded. "
            "Pass force=True (CLI: --force, UI: Force run) to re-run."
        )
        console.print(
            f"  [yellow]skip[/yellow] [bold]{script_path.name}[/bold] "
            "(schedule=once, already loaded)"
        )
        logger.info("Skipping %s: schedule=once and prior success exists", script_path.name)
        return {
            "script": script_path.name,
            "status": "skipped",
            "duration_ms": 0,
            "log_output": msg,
            "error": None,
        }

    label = f"[bold]{script_path.name}[/bold]"
    console.print(f"  [blue]run [/blue] {label}")

    project_dir = _project_dir_of(script_path)
    apart = pragmas.get("isolate", "").lower() in ("true", "1", "yes")
    viewer = governed_viewer(conn, run_as, project_dir, page=apart and script_type == "export")
    # Only a script that uses the folder gets one made for it.
    uses_out = script_type == "export" and re.search(r"\bout\b", _source_cache or "") is not None
    out = output_dir(script_path, project_dir) if uses_out else None
    if viewer is None and apart:
        viewer = apart_viewer(run_as, script_type)
    before = _tables(conn) if cancel is not None else {}
    if viewer is not None and script_path.suffix != ".dpnb":
        return _run_governed_py(
            conn, script_path, _source_cache or read_project_text(script_path), viewer,
            script_type=script_type, timeout=timeout, idle_timeout=idle_timeout,
            use_circuit_breaker=use_circuit_breaker, pipeline_run_id=pipeline_run_id,
            project_dir=project_dir, out=out, cancel=cancel, before=before,
        )

    # Dispatch .dpnb notebooks. They run under the same hard/idle timeout
    # as .py scripts; each started cell counts as activity.
    if script_path.suffix == ".dpnb":
        cells_started = [0]

        def _on_cell(_cell) -> None:
            cells_started[0] += 1

        stop = threading.Event()
        sup = _run_supervised(
            conn, script_path.name,
            lambda: _run_notebook_as_script(
                conn, script_path, on_cell_start=_on_cell, should_stop=stop.is_set,
                viewer=viewer,
            ),
            timeout=timeout,
            activity=lambda: cells_started[0],
            stop_event=stop,
            idle_timeout=idle_timeout,
            track_child_threads=True,
            cancel=cancel,
        )
        duration_ms = int(sup["elapsed"] * 1000)
        if sup["reason"] == "cancelled":
            return _cancelled_result(conn, script_path, script_type, sup, "", pipeline_run_id, before)
        if sup["reason"] is not None:
            error_msg = _timeout_message(sup, timeout, notebook=True)
            logger.warning("Script %s: %s", script_path.name, error_msg)
            log_conn = conn.cursor() if sup["orphaned"] else conn
            log_run(log_conn, script_type, script_path.name, "error", duration_ms,
                    error=error_msg, pipeline_run_id=pipeline_run_id)
            console.print(f"  [red]timeout[/red] {label}: {error_msg}")
            if use_circuit_breaker:
                _get_circuit_breaker()._record_failure(script_path.name)
            return {
                "script": script_path.name, "status": "error", "duration_ms": duration_ms,
                "log_output": error_msg, "error": error_msg,
                "timed_out": True, "timeout_reason": sup["reason"], "orphaned": sup["orphaned"],
            }
        if sup["error"] is not None:
            e = sup["error"]
            error_msg = _traceback_of(e, script_path)
            log_run(conn, script_type, script_path.name, "error", duration_ms, error=said(e), log_output=error_msg, pipeline_run_id=pipeline_run_id)
            console.print(f"  [red]fail[/red] {label}: {redact(said(e))}")
            if use_circuit_breaker:
                _get_circuit_breaker()._record_failure(script_path.name)
            return {"script": script_path.name, "status": "error", "duration_ms": duration_ms, "log_output": error_msg, "error": said(e)}
        result = sup["value"]
        duration_ms = result["duration_ms"]
        log_run(
            conn, script_type, script_path.name,
            result["status"], duration_ms,
            error=result["error"],
            log_output=result["log_output"] or None,
            pipeline_run_id=pipeline_run_id,
        )
        if result["status"] == "success":
            console.print(f"  [green]done[/green] {label} ({duration_ms}ms)")
            if use_circuit_breaker:
                _get_circuit_breaker()._record_success(script_path.name)
        else:
            console.print(f"  [red]fail[/red] {label}: {redact(result['error'] or '')}")
            if use_circuit_breaker:
                _get_circuit_breaker()._record_failure(script_path.name)
        return result

    # .py scripts (reuse the source we already read for pragma parsing)
    source = _source_cache or read_project_text(script_path)
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()

    def _execute():
        if _has_run_function(source):
            # Legacy mode: import module and call run(db)
            module = _load_module(script_path)
            with _capture_thread_output(stdout_capture, stderr_capture):
                module.run(conn)
        else:
            # New mode: exec top-level code with db pre-injected
            namespace = {
                "db": conn,
                "__file__": str(script_path),
                "__name__": script_path.stem,
                "__builtins__": __builtins__,
            }
            if script_type == "export":
                from havn.engine.exports import company_name

                namespace["preview"] = False
                namespace["company"] = company_name(_project_dir_of(script_path))
                if out is not None:
                    namespace["out"] = out
            try:
                import pandas as pd
                namespace["pd"] = pd
            except ImportError:
                pass
            with _capture_thread_output(stdout_capture, stderr_capture):
                exec(compile(source, str(script_path), "exec"), namespace)

    # Run in a thread under the hard timeout and an idle timeout: no DuckDB
    # query in flight and no new stdout/stderr for SCRIPT_IDLE_TIMEOUT_SECONDS
    # means stuck.
    sup = _run_supervised(
        conn, script_path.name, _execute,
        timeout=timeout,
        activity=lambda: (len(stdout_capture.getvalue()), len(stderr_capture.getvalue())),
        idle_timeout=idle_timeout,
        cancel=cancel,
    )

    if sup["reason"] == "cancelled":
        return _cancelled_result(conn, script_path, script_type, sup,
                                 stdout_capture.getvalue() + stderr_capture.getvalue(), pipeline_run_id, before)

    if sup["reason"] is not None:
        duration_ms = int(sup["elapsed"] * 1000)
        error_msg = _timeout_message(sup, timeout)
        log_output = stdout_capture.getvalue() + stderr_capture.getvalue()
        logger.warning("Script %s: %s", script_path.name, error_msg)
        # An orphaned script still owns `conn`; log through a cursor (its own
        # connection to the same database) instead of racing it.
        log_conn = conn.cursor() if sup["orphaned"] else conn
        log_run(log_conn, script_type, script_path.name, "error", duration_ms, error=error_msg, log_output=log_output or None, pipeline_run_id=pipeline_run_id)
        console.print(f"  [red]timeout[/red] {label}: {error_msg}")
        if use_circuit_breaker:
            _get_circuit_breaker()._record_failure(script_path.name)
        return {
            "script": script_path.name, "status": "error", "duration_ms": duration_ms,
            "log_output": log_output, "error": error_msg,
            "timed_out": True, "timeout_reason": sup["reason"], "orphaned": sup["orphaned"],
        }

    if sup["error"] is not None:
        e = sup["error"]
        duration_ms = int(sup["elapsed"] * 1000)
        log_output = (stdout_capture.getvalue() + stderr_capture.getvalue()).rstrip("\n")
        log_output += ("\n\n" if log_output else "") + _traceback_of(e, script_path)

        from havn.engine.deps import augment_import_error
        log_output = augment_import_error(log_output, e)
        error_summary = augment_import_error(said(e), e)

        log_run(conn, script_type, script_path.name, "error", duration_ms, error=error_summary, log_output=log_output, pipeline_run_id=pipeline_run_id)
        console.print(f"  [red]fail[/red] {label}: {redact(error_summary)}")

        if use_circuit_breaker:
            _get_circuit_breaker()._record_failure(script_path.name)
        return {"script": script_path.name, "status": "error", "duration_ms": duration_ms, "log_output": log_output, "error": said(e)}

    duration_ms = int(sup["elapsed"] * 1000)
    log_output = stdout_capture.getvalue() + stderr_capture.getvalue()

    # Try to extract row count from log output (e.g., "Loaded 42 rows" or "42 rows")
    rows_affected = _extract_row_count(log_output)

    log_run(conn, script_type, script_path.name, "success", duration_ms, rows_affected=rows_affected, log_output=log_output or None, pipeline_run_id=pipeline_run_id)
    rows_msg = f", {rows_affected} rows" if rows_affected else ""
    console.print(f"  [green]done[/green] {label} ({duration_ms}ms{rows_msg})")

    if use_circuit_breaker:
        _get_circuit_breaker()._record_success(script_path.name)
    return {"script": script_path.name, "status": "success", "duration_ms": duration_ms, "log_output": log_output, "error": None, "rows_affected": rows_affected}


def _tables(conn) -> dict[str, tuple[int, int]]:
    """``{table: (its number, rows)}``. The number is another one when the table was made again."""
    try:
        return {
            f"{schema}.{name}": (oid, rows) for schema, name, oid, rows in conn.execute(
                "SELECT schema_name, table_name, table_oid, estimated_size FROM duckdb_tables() "
                "WHERE database_name = current_database() AND NOT internal AND schema_name <> '_havn'"
            ).fetchall()
        }
    except Exception:
        logger.debug("The tables could not be listed", exc_info=True)
        return {}


def _what_changed(before: dict, after: dict) -> str:
    """Which tables changed while a script that was stopped ran. They are left as they are."""
    changed = [f"{t} ({after[t][1]:,} row{'' if after[t][1] == 1 else 's'} now)" for t in after if after[t] != before.get(t)]
    gone = [f"{t} (dropped)" for t in before if t not in after]
    if not changed and not gone:
        return "No table had got more or fewer rows."
    return f"What it had written is kept: {', '.join(changed + gone)}."


def _cancelled_result(conn, script_path: Path, script_type: str, sup: dict, log_output: str,
                      pipeline_run_id: str | None, before: dict) -> dict:
    """The result (and run_log row) of a script stopped by a cancelled run.

    Not a failure: the circuit breaker is not told, and the run reports it
    as cancelled rather than failed.
    """
    from havn.engine.run_origin import current

    origin = current()
    duration_ms = int(sup["elapsed"] * 1000)
    log_conn = conn.cursor() if sup["orphaned"] else conn
    if not sup["orphaned"]:
        try:
            conn.rollback()   # a transaction the script had open
        except Exception:
            logger.debug("Nothing to roll back after %s", script_path.name)
    by = f" by {origin.stopped_by}" if origin is not None and origin.stopped_by else ""
    msg = f"Stopped{by} after {max(1, round(sup['elapsed']))}s. {_what_changed(before, _tables(log_conn))}"
    if sup["orphaned"]:
        msg += " It did not stop, and is still running."
    try:
        log_run(log_conn, script_type, script_path.name, "cancelled", duration_ms, error=msg,
                log_output=log_output or None, pipeline_run_id=pipeline_run_id)
    except Exception:
        logger.debug("Could not log the cancelled script %s", script_path.name, exc_info=True)
    console.print(f"  [yellow]stopped[/yellow] [bold]{script_path.name}[/bold]: {msg}")
    return {
        "script": script_path.name, "status": "cancelled", "duration_ms": duration_ms,
        "log_output": log_output, "error": msg, "orphaned": sup["orphaned"],
    }


def _run_governed_py(
    conn: duckdb.DuckDBPyConnection,
    script_path: Path,
    source: str,
    viewer,
    *,
    script_type: str,
    timeout: float,
    idle_timeout: float | None,
    use_circuit_breaker: bool,
    pipeline_run_id: str | None,
    project_dir: Path | None,
    out: Path | None = None,
    cancel: threading.Event | None = None,
    before: dict | None = None,
) -> dict:
    """A .py script for a governed user: a child process with a governed ``db``."""
    from havn.engine.governance.python_host import GovernedPythonError, run_governed_script
    from havn.engine.main_code import home_of

    label = f"[bold]{script_path.name}[/bold]"
    if idle_timeout is None:
        idle_timeout = script_supervisor.SCRIPT_IDLE_TIMEOUT_SECONDS
    try:
        outcome = run_governed_script(
            conn, script_path, source, viewer, project_dir=home_of(project_dir) if project_dir else None,
            timeout=timeout, idle_timeout=idle_timeout,
            out_dir=out, preview=False if script_type == "export" else None, cancel=cancel,
        )
    except GovernedPythonError as e:
        msg = str(e)
        log_run(conn, script_type, script_path.name, "error", 0, error=msg,
                pipeline_run_id=pipeline_run_id)
        console.print(f"  [red]refused[/red] {label}: {msg}")
        return {"script": script_path.name, "status": "error", "duration_ms": 0,
                "log_output": msg, "error": msg, "governed": True}
    duration_ms = int(outcome.elapsed * 1000)
    base = {"script": script_path.name, "duration_ms": duration_ms, "governed": True}
    if outcome.reason == "cancelled":
        return {**_cancelled_result(conn, script_path, script_type, {"elapsed": outcome.elapsed, "orphaned": False},
                                    outcome.log_output, pipeline_run_id, before or {}), "governed": True}
    if outcome.status == "timeout":
        sup = {"elapsed": outcome.elapsed, "reason": outcome.reason, "orphaned": False,
               "idle_timeout": idle_timeout}
        error_msg = _timeout_message(sup, timeout)
        log_run(conn, script_type, script_path.name, "error", duration_ms, error=error_msg,
                log_output=outcome.log_output or None, pipeline_run_id=pipeline_run_id)
        console.print(f"  [red]timeout[/red] {label}: {error_msg}")
        if use_circuit_breaker:
            _get_circuit_breaker()._record_failure(script_path.name)
        return {**base, "status": "error", "log_output": outcome.log_output, "error": error_msg,
                "timed_out": True, "timeout_reason": outcome.reason, "orphaned": False}
    if outcome.status == "error":
        log_run(conn, script_type, script_path.name, "error", duration_ms, error=outcome.error,
                log_output=outcome.log_output or None, pipeline_run_id=pipeline_run_id)
        console.print(f"  [red]fail[/red] {label}: {outcome.error}")
        if use_circuit_breaker:
            _get_circuit_breaker()._record_failure(script_path.name)
        return {**base, "status": "error", "log_output": outcome.log_output, "error": outcome.error}
    rows_affected = _extract_row_count(outcome.log_output)
    log_run(conn, script_type, script_path.name, "success", duration_ms, rows_affected=rows_affected,
            log_output=outcome.log_output or None, pipeline_run_id=pipeline_run_id)
    rows_msg = f", {rows_affected} rows" if rows_affected else ""
    console.print(f"  [green]done[/green] {label} ({duration_ms}ms{rows_msg}, governed)")
    if use_circuit_breaker:
        _get_circuit_breaker()._record_success(script_path.name)
    return {**base, "status": "success", "log_output": outcome.log_output, "error": None,
            "rows_affected": rows_affected}


def _extract_row_count(output: str) -> int:
    """Extract row count from script output by matching common patterns.

    Matches patterns like:
    - "Loaded 42 rows"
    - "Loaded 1,234 rows"      (comma thousand-separators tolerated)
    - "Loaded 1_234 rows"      (underscore thousand-separators tolerated)
    - "Exported 100 rows"
    - "42 rows"
    - "Got 15 earthquakes"

    Excludes byte counts (e.g. "Downloaded 1048576 bytes").
    """
    import re
    # Number pattern: leading digit, then any mix of digits / commas / underscores.
    # Lets us match "2,616,838" or "1_234_567" without splitting at the separator.
    NUM = r"\d[\d,_]*"
    patterns = [
        rf"(?<!\w)(?:loaded|exported|inserted|imported|fetched|got|wrote)\s+({NUM})",
        rf"({NUM})\s+(?:rows?|records?|entries|earthquakes|items?)\b",
    ]
    total = 0
    for pattern in patterns:
        for match in re.finditer(pattern, output, re.IGNORECASE):
            raw = match.group(1).replace(",", "").replace("_", "")
            try:
                n = int(raw)
            except ValueError:
                continue
            if n > total:
                total = n
    return total


def scripts_in(folder: Path) -> list[Path]:
    """The scripts a run of ``folder`` starts, in that order. One that begins with ``_`` is for the others to share."""
    found = [*folder.glob("*.py"), *folder.glob("*.dpnb")]
    return sorted((p for p in found if not p.name.startswith("_")), key=lambda p: p.name)


def run_scripts_in_dir(
    conn: duckdb.DuckDBPyConnection,
    scripts_dir: Path,
    script_type: str = "ingest",
    targets: list[str] | None = None,
    pipeline_run_id: str | None = None,
    force: bool = False,
    run_as=None,
) -> list[dict]:
    """Run all scripts in a directory (or specific targets).

    Args:
        conn: DuckDB connection
        scripts_dir: Directory containing .py/.dpnb scripts
        script_type: "ingest" or "export"
        targets: Specific script names (without extension), or None for all
        pipeline_run_id: Shared ID grouping all executions in a pipeline run
        force: Bypass `schedule=once` skip in individual scripts.

    Returns:
        List of result dicts from run_script
    """
    if not scripts_dir.exists():
        console.print(f"[yellow]No {script_type}/ directory found[/yellow]")
        return []

    scripts = scripts_in(scripts_dir)

    if targets and targets != ["all"]:
        target_set = {t.removesuffix(".py").removesuffix(".dpnb") for t in targets}
        scripts = [s for s in scripts if s.stem in target_set]

    if not scripts:
        console.print(f"[yellow]No {script_type} scripts found[/yellow]")
        return []

    results = []
    for script in scripts:
        result = run_script(conn, script, script_type, pipeline_run_id=pipeline_run_id, force=force,
                            run_as=run_as)
        results.append(result)
        # A script that timed out and is still running owns the connection;
        # every later script would be refused anyway, so stop here.
        if result.get("orphaned"):
            console.print(f"[red]Stopping: {script.name} is still running after its timeout[/red]")
            break
        if result["status"] == "cancelled":
            break
        # Stop on error for ingest (data integrity)
        if script_type == "ingest" and result["status"] == "error":
            console.print("[red]Stopping: ingest script failed[/red]")
            break

    return results
