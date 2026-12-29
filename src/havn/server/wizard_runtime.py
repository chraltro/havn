"""The simple view's :class:`~havn.engine.wizard.runtime.Runtime` under ``havn serve``.

Warehouse work goes through the same calls the existing endpoints use: runs
start through ``_start_operation`` in ``routes/pipeline.py``, so they hold
the run gate and show up in the engineer view's run history; writes go
through cursors of the shared write connection; verification runs on a read
cursor from the pool, as ``verify_with_server_connection`` does for agents.
"""

from __future__ import annotations

import contextlib
import threading
from contextlib import contextmanager
from pathlib import Path

from havn.engine.run_origin import LANGUAGE_MODEL, Origin, started, who
from havn.engine.wizard.runtime import Runtime


class ServerRuntime(Runtime):
    def __init__(self) -> None:
        from havn.server.deps import _get_project_dir

        self.project_dir: Path = _get_project_dir()

    def config(self):
        from havn.server.deps import _get_config

        return _get_config()

    @contextmanager
    def write_cursor(self):
        from havn.engine.write_queue import cursor_for
        from havn.server.deps import _get_shared_conn

        cur = cursor_for(_get_shared_conn())
        try:
            yield cur
        finally:
            cur.close()

    @contextmanager
    def read_cursor(self):
        from havn.server.deps import _get_backend, _get_read_pool

        if not _get_backend().exists():
            yield None
            return
        with _get_read_pool().connection() as cur:
            yield cur

    def _start_and_wait(self, operation: str, label: str, body) -> dict | None:
        """Run ``body()`` as a background operation; None while the gate is busy."""
        from havn.server.routes import pipeline

        done = threading.Event()
        out: dict = {}

        def target() -> None:
            try:
                out.update(body())
            except Exception as e:  # reported to the flow, which scrubs it
                out.update({"status": "error", "error": str(e), "failed": []})
            finally:
                pipeline._finish_operation()
                done.set()

        with started(Origin(LANGUAGE_MODEL, by=who())) if operation == "transform" else contextlib.nullcontext():
            begun = pipeline._start_operation(operation, label, target, ())
        if begun.get("status") != "started":
            return None
        done.wait()
        return out

    def run_script(self, rel_path: str, user: dict) -> dict | None:
        from havn.engine.runner import run_script
        from havn.engine.secrets import mask_output
        from havn.engine.write_queue import cursor_for
        from havn.server.deps import _get_shared_conn
        from havn.server.routes import pipeline

        project_dir = self.project_dir

        def body() -> dict:
            pipeline._emit("start", {"operation": "script", "label": rel_path})
            conn = cursor_for(_get_shared_conn())
            result = run_script(conn, project_dir / rel_path, "ingest", run_as=user)
            if not result.get("orphaned"):
                conn.close()
            error = result.get("error")
            status = result.get("status", "success")
            pipeline._emit("complete", {"operation": "script", "status": status, "error": error,
                                        "script_path": rel_path})
            return {
                "status": "success" if status == "success" else "error",
                "error": mask_output(str(error), project_dir) if error else None,
                "failed": [] if status == "success" else [rel_path],
            }

        return self._start_and_wait("script", rel_path, body)

    def run_transform(self, targets: list[str]) -> dict | None:
        from havn.engine.pipeline_engine import RunSpec, Step
        from havn.server.pipeline_runner import run_pipeline
        from havn.server.routes import pipeline

        project_dir = self.project_dir
        label = "Transform (" + ", ".join(targets) + ")"

        def body() -> dict:
            events: list[tuple[str, dict]] = []

            def emit(event: str, data: dict) -> None:
                pipeline._emit(event, data)
                events.append((event, dict(data)))

            spec = RunSpec(
                operation="transform", label=label, force=True,
                steps=[Step("transform", list(targets))],
                ordered=False, gate=False, rewind_trigger="ui",
                alert="when_built", alert_target="transform",
            )
            status = run_pipeline(spec, project_dir, emit, pipeline._cancel_flag)
            failed = [d.get("name") for e, d in events if e == "model_end" and d.get("status") == "error"]
            errors = [d.get("error") for e, d in events if e in ("model_end", "complete") and d.get("error")]
            ok = not failed and status == "success"
            return {"status": "success" if ok else "error", "error": errors[0] if errors else None, "failed": failed}

        return self._start_and_wait("transform", label, body)

    def run_exclusive(self, label: str, body) -> dict | None:
        from havn.server.routes import pipeline

        def wrapped() -> dict:
            pipeline._emit("start", {"operation": "script", "label": label})
            result = {"status": "error", "error": None}
            try:
                result = body()
            finally:
                pipeline._emit("complete", {"operation": "script", "status": result["status"], "error": None})
            return result

        return self._start_and_wait("script", label, wrapped)

    def verify(self, cs_id: str, role: str):
        from havn.server.routes.agent import verify_with_server_connection

        return verify_with_server_connection(cs_id, role)

    def invalidate(self) -> None:
        from havn.server.deps import invalidate_config_cache

        invalidate_config_cache()
