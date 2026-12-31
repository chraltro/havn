"""Wizard core: sessions, the answer protocol, jobs, model calls, the HTTP surface."""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine.ai.providers import LLMProvider, ProviderError
from havn.engine.wizard import flows, jobs, llm, sessions, warehouse
from havn.engine.wizard.copy import COPY
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State
from havn.engine.wizard.runtime import Runtime
from havn.engine.wizard.steps import MAX_COMPOSE_CHILDREN, StepError, action, check_step, make_step
from tests.people import forget

SECRET = "tok-very-secret-4471"
_release = threading.Event()


# ---------------------------------------------------------------------------
# A toy flow: a form (with a secret field), a background job, a done screen
# ---------------------------------------------------------------------------


def _ask_step(ctx: Ctx) -> dict:
    return make_step(
        "ask", "form", "Tell me",
        props={"fields": [
            {"name": "name", "label": "Name", "type": "text", "required": True},
            {"name": "mode", "label": "Mode", "type": "select", "required": True,
             "options": ["ok", "boom", "slow"]},
            {"name": "token", "label": "Token", "type": "secret", "required": False},
        ]},
        actions=[action("submit", "Continue", "primary")],
        free_text={"enabled": True, "placeholder": "Anything else"},
    )


def _ask_handle(ctx: Ctx, answer: Answer) -> Go:
    fields = answer.values["fields"]
    token = fields.pop("token", None)
    if token:
        from havn.engine.secrets import set_secret

        set_secret(ctx.rt.project_dir, "TOY_TOKEN", token)
    ctx.data.update(fields)
    ctx.data["note"] = answer.text
    return Go("work")


def _work_step(ctx: Ctx) -> dict:
    return make_step("work", "progress", "Working", props={"tasks": []})


def _work_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("t1", "running")
    mode = ctx.data.get("mode")
    if mode == "boom":
        raise RuntimeError(f"broke on '{SECRET}' near 123456789")
    if mode == "slow":
        _release.wait(10)
        handle.check()
    ctx.data["worked"] = True
    handle.task("t1", "done")
    return "done"


def _done_step(ctx: Ctx) -> dict:
    return make_step("done", "message", "Done", props={"tone": "info", "text": "All done"})


def _toy(kind: str, permissions=("write", "execute"), forbidden_key="needs_editor") -> Flow:
    return Flow(
        kind=kind, start="ask", total=3, permissions=permissions, forbidden_key=forbidden_key,
        states={
            "ask": State("ask", _ask_step, _ask_handle, index=1),
            "work": State("work", _work_step, job=_work_job, tasks=lambda ctx: [("t1", "task.setup")], index=2),
            "done": State("done", _done_step, terminal=True, index=3),
        },
    )


@pytest.fixture(autouse=True)
def toy_flows():
    flows.register_flow(_toy("toy"))
    flows.register_flow(_toy("toy_admin", ("write", "execute", "manage_secrets", "manage_users"), "needs_admin"))
    _release.clear()
    sessions.forget_scan()
    yield
    _release.set()
    flows.FLOWS.pop("toy", None)
    flows.FLOWS.pop("toy_admin", None)


class LocalRuntime(Runtime):
    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir
        self.db = project_dir / "warehouse.duckdb"

    def config(self):
        return None

    @contextmanager
    def write_cursor(self):
        conn = duckdb.connect(str(self.db))
        try:
            yield conn
        finally:
            conn.close()

    read_cursor = write_cursor


ADMIN = {"username": "ann", "role": "admin"}
EDITOR = {"username": "ed", "role": "editor"}


def _answer(rt, s, action_id="submit", **values):
    text = values.pop("text", None)
    return flows.answer(rt, s.id, {"step_id": s.step["id"], "action": action_id,
                                   "values": {"fields": values}, "text": text}, ADMIN)


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


class TestEngine:
    def test_create_answer_job_and_resume_from_disk(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        assert s.state == "ask" and s.step["component"] == "form"
        assert s.step["progress"] == {"index": 1, "total": 3}

        s = _answer(rt, s, name="Ann", mode="ok", text="  hello  ")
        assert s.state == "work" and s.step["pending"] and s.step["poll_ms"] == 800
        jobs.wait(s.id)
        again = flows.get(rt, s.id, ADMIN)
        assert again.state == "done" and again.finished
        assert again.data["worked"] and again.data["note"] == "hello"
        assert again.job["status"] == "done"
        assert again.revision > s.revision
        assert [h["state"] for h in again.history] == ["ask", "work", "done"]
        on_disk = json.loads((sessions.store_dir(tmp_path) / f"{s.id}.json").read_text())
        assert on_disk["state"] == "done"

    def test_what_is_done_stays_on_the_page_when_the_next_job_takes_over(self, tmp_path):
        """One wait is one list, however many jobs it takes. What was never begun is not in it."""
        toy = flows.FLOWS["toy"]
        seen: list[list[dict]] = []

        def first(ctx, handle):
            handle.task("t0", "running")
            return "work"

        def second(ctx, handle):
            seen.append(flows.get(ctx.rt, ctx.session.id, ADMIN).step["props"]["tasks"])
            return "done" if len(seen) == 2 else "ask"

        toy.states["ask"].handle = lambda ctx, answer: Go("before")
        toy.states["before"] = State("before", _work_step, job=first,
                                     tasks=lambda ctx: [("t0", "task.setup"), ("t9", "task.setup")])
        toy.states["work"].job = second
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        for _ in range(2):
            _answer(rt, flows.get(rt, s.id, ADMIN), name="Ann", mode="ok")
            for _ in range(2):
                jobs.wait(s.id)
        # The second wait is a list of its own.
        assert [[(x["id"], x["status"]) for x in tasks] for tasks in seen] == [[("t0", "done"), ("t1", "waiting")]] * 2

    def test_stale_step_id_is_a_conflict_with_the_current_step(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        with pytest.raises(flows.Conflict) as e:
            flows.answer(rt, s.id, {"step_id": "st_00000000", "action": "submit", "values": {}}, ADMIN)
        assert e.value.session.step["id"] == s.step["id"]

    def test_the_same_answer_twice_moves_the_session_once(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        body = {"step_id": s.step["id"], "action": "submit", "values": {"fields": {"name": "A", "mode": "ok"}}}
        flows.answer(rt, s.id, body, ADMIN)
        with pytest.raises(flows.Conflict):
            flows.answer(rt, s.id, body, ADMIN)
        jobs.wait(s.id)
        assert [h["state"] for h in flows.get(rt, s.id, ADMIN).history].count("work") == 1

    def test_answer_while_a_job_runs_is_a_conflict(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="slow")
        with pytest.raises(flows.Conflict):
            flows.answer(rt, s.id, {"step_id": s.step["id"], "action": "submit", "values": {}}, ADMIN)
        _release.set()
        jobs.wait(s.id)
        assert flows.get(rt, s.id, ADMIN).state == "done"

    def test_invalid_values_are_field_errors(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        with pytest.raises(flows.FieldErrors) as e:
            _answer(rt, s, name="", mode="nope")
        assert set(e.value.errors) == {"name", "mode"}
        with pytest.raises(flows.FieldErrors):
            _answer(rt, s, action_id="explode", name="A", mode="ok")
        assert flows.get(rt, s.id, ADMIN).state == "ask"

    def test_text_is_stripped_and_cut(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="ok", text="x" * 5000)
        jobs.wait(s.id)
        assert len(flows.get(rt, s.id, ADMIN).data["note"]) == flows.MAX_TEXT

    def test_unregistered_component_is_refused(self):
        with pytest.raises(StepError):
            make_step("x", "chat_bubble", "Hi", props={})
        step = make_step("x", "message", "Hi", props={"tone": "info", "text": "t"})
        step["actions"] = [action("a", "A", "primary"), action("b", "B", "primary")]
        with pytest.raises(StepError):
            check_step(step)
        with pytest.raises(StepError):
            make_step("x", "form", "F", props={"fields": [{"name": "p", "type": "secret", "value": "v"}]})
        with pytest.raises(StepError):
            make_step("x", "compose", "C", props={"children": [{"kind": "text"}] * (MAX_COMPOSE_CHILDREN + 1)})

    def test_failing_job_goes_to_problem_with_a_scrubbed_message(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="boom")
        jobs.wait(s.id)
        s = flows.get(rt, s.id, ADMIN)
        assert s.state == "problem" and s.job["status"] == "failed"
        details = s.step["props"]["details"]
        assert SECRET not in details and "123456789" not in details
        assert "RuntimeError" in details
        assert [a["id"] for a in s.step["actions"]] == ["retry", "back", "engineer"]
        # A user locked to the simple view is not offered a page that refuses them.
        locked = flows.get(rt, s.id, {**ADMIN, "attributes": {"simple_only": True}})
        assert [a["id"] for a in locked.step["actions"]] == ["retry", "back"]
        assert "engineer" not in locked.step["props"]["text"]
        # Back returns to the form; the user can then succeed.
        s = flows.answer(rt, s.id, {"step_id": s.step["id"], "action": "back", "values": {}}, ADMIN)
        assert s.state == "ask"

    def test_a_job_left_running_is_marked_interrupted(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="slow")
        # Simulate a restart: the job state stays on disk, the thread is gone.
        stuck = sessions.load(tmp_path, s.id)
        _release.set()
        jobs.wait(s.id)
        sessions.save(tmp_path, stuck)
        sessions.forget_scan()
        s = flows.get(rt, s.id, ADMIN)
        assert s.state == "problem" and s.job["error"] == "interrupted"
        assert s.step["props"]["details"] == COPY["problem.interrupted"]["en"]

    @pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
    def test_a_job_that_could_not_save_its_result_does_not_wait_for_ever(self, tmp_path, monkeypatch):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="slow")

        def full(*args, **kwargs):
            raise OSError(28, "No space left on device")

        with monkeypatch.context() as m:
            m.setattr(sessions, "save", full)
            _release.set()
            jobs.wait(s.id)
        # It may still be about to start.
        assert flows.get(rt, s.id, ADMIN).step["pending"]
        monkeypatch.setattr(flows, "JOB_STARTS_WITHIN_S", -1)
        s = flows.get(rt, s.id, ADMIN)
        assert s.state == "problem" and not s.step.get("pending")
        assert [a["id"] for a in s.step["actions"]][0] == "retry"
        s = flows.answer(rt, s.id, {"step_id": s.step["id"], "action": "back", "values": {}}, ADMIN)
        assert s.state == "ask"

    def test_a_job_that_runs_is_left_alone(self, tmp_path, monkeypatch):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="slow")
        monkeypatch.setattr(flows, "JOB_STARTS_WITHIN_S", -1)
        assert flows.get(rt, s.id, ADMIN).step["pending"]
        _release.set()
        jobs.wait(s.id)

    @pytest.mark.parametrize("broken", ["ending", "starting"])
    def test_a_job_that_is_gone_leaves_no_step_that_waits_for_it(self, tmp_path, monkeypatch, broken):
        """The disk is full when the job ends, or the server has no thread left to start it in: the page asked for ever."""
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")

        def refuse(*_a, **_k):
            raise RuntimeError("can't start new thread")

        with monkeypatch.context() as m:
            m.setattr(*((flows, "_end_job") if broken == "ending" else (jobs, "start")), refuse)
            s = _answer(rt, s, name="A", mode="ok")
            jobs.wait(s.id)
        s = flows.get(rt, s.id, ADMIN)
        assert s.state == "problem" and s.job["status"] == "failed" and not s.step.get("pending")
        s = flows.answer(rt, s.id, {"step_id": s.step["id"], "action": "retry", "values": {}}, ADMIN)
        jobs.wait(s.id)
        assert flows.get(rt, s.id, ADMIN).state == "done"

    def test_cancel_stops_the_job(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        s = _answer(rt, s, name="A", mode="slow")
        s = flows.cancel(rt, s.id, ADMIN)
        assert s.state == "cancelled" and s.finished
        _release.set()
        jobs.wait(s.id)
        assert flows.get(rt, s.id, ADMIN).state == "cancelled"

    def test_other_users_do_not_see_a_session(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", EDITOR, "en")
        with pytest.raises(sessions.SessionNotFound):
            flows.get(rt, s.id, {"username": "zed", "role": "editor"})
        assert flows.get(rt, s.id, ADMIN).id == s.id

    def test_permissions(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        with pytest.raises(flows.Forbidden) as e:
            flows.create(rt, "toy_admin", EDITOR, "en")
        assert e.value.message == COPY["needs_admin"]["en"]
        with pytest.raises(flows.Forbidden):
            flows.create(rt, "toy", {"username": "v", "role": "viewer"}, "nb")

    def test_sessions_started_together_right_after_a_start_all_begin(self, tmp_path, monkeypatch):
        """The first one reads the flows from disk. The others must not take a flow that is not read yet for one that is not there."""
        known, reading = dict(flows.FLOWS), threading.Event()

        def slow(name):
            reading.set()
            time.sleep(0.05)
            flows.FLOWS.update(known)

        monkeypatch.setattr(flows, "_builtin_loaded", False)
        monkeypatch.setattr("importlib.import_module", slow)
        flows.FLOWS.clear()
        try:
            with ThreadPoolExecutor(6) as pool:
                first = pool.submit(flows.create, LocalRuntime(tmp_path), "toy", ADMIN, "en")
                assert reading.wait(5)
                rest = [pool.submit(flows.create, LocalRuntime(tmp_path), "toy", ADMIN, "en") for _ in range(5)]
                assert {f.result(10).state for f in (first, *rest)} == {"ask"}
        finally:
            flows.FLOWS.update(known)

    def test_a_job_started_during_the_scan_is_not_one_a_restart_cut_off(self, tmp_path, monkeypatch):
        rt = LocalRuntime(tmp_path)
        cut_off = flows.create(rt, "toy", ADMIN, "en")
        _answer(rt, cut_off, name="A", mode="slow")
        scanning, go_on, marked = threading.Event(), threading.Event(), []
        every = sessions.all_sessions

        def slowly(project_dir):
            scanning.set()
            go_on.wait(5)
            return every(project_dir)

        sessions.forget_scan()
        monkeypatch.setattr(sessions, "all_sessions", slowly)
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(sessions.interrupted_once, tmp_path, lambda s: marked.append(s.id), lambda s: None)
            assert scanning.wait(5)
            # The second request waits, so nothing it starts is there to be found.
            second = pool.submit(sessions.interrupted_once, tmp_path, lambda s: marked.append(s.id), lambda s: None)
            time.sleep(0.05)
            assert not second.done()
            go_on.set()
            first.result(5), second.result(5)
        assert marked == [cut_off.id]
        _release.set()
        jobs.wait(cut_off.id)

    def test_prune_keeps_open_sessions(self, tmp_path):
        rt = LocalRuntime(tmp_path)
        s = flows.create(rt, "toy", ADMIN, "en")
        old = sessions.load(tmp_path, s.id)
        old.finished = True
        old.updated_at = "2020-01-01T00:00:00+00:00"
        (sessions.store_dir(tmp_path) / f"{s.id}.json").write_text(json.dumps(old.to_dict()))
        keep = flows.create(rt, "toy", ADMIN, "en")
        assert not (sessions.store_dir(tmp_path) / f"{s.id}.json").exists()
        assert [x.id for x in sessions.list_open(tmp_path, "ann")] == [keep.id]


# ---------------------------------------------------------------------------
# Model calls
# ---------------------------------------------------------------------------


class FakeProvider(LLMProvider):
    name = "fake"
    model = "fake-1"

    def __init__(self, *responses, usage=None):
        self.responses = list(responses)
        self.usage = usage
        self.calls: list[dict] = []

    def complete_json(self, *, system, messages, schema=None):
        self.calls.append({"system": system, "messages": messages})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        self.last_usage = self.usage
        return r


SCHEMA = {
    "type": "object", "required": ["decision"], "additionalProperties": False,
    "properties": {"decision": {"type": "string", "enum": ["source", "unknown"]},
                   "source_id": {"type": "string", "maxLength": 40}},
}


class _S:
    id = "ws_000000000001"
    user = "ann"
    locale = "en"


def _calls(conn):
    return conn.execute(
        "SELECT purpose, provider, model, input_tokens, output_tokens, estimated, ok, error, columns_sent "
        "FROM _havn.ai_calls ORDER BY called_at"
    ).fetchall()


class TestModelCalls:
    def test_call_records_reported_usage(self, tmp_path):
        conn = duckdb.connect(str(tmp_path / "w.duckdb"))
        prov = FakeProvider({"decision": "source", "source_id": "demo"}, usage={"input_tokens": 120, "output_tokens": 9})
        out = llm.call("route_source", system="sys", payload={"text": "hi", "tables": [{
                           "table": "bronze.t", "sample_rows": [{"a": 1}],
                           "columns": [{"name": "a", "visible": True}, {"name": "b", "visible": False}]}]},
                       schema=SCHEMA, session=_S(), conn=conn, tier="router", provider=lambda tier: prov)
        assert out == {"decision": "source", "source_id": "demo"}
        (row,) = _calls(conn)
        assert row[:7] == ("route_source", "fake", "fake-1", 120, 9, False, True)
        assert row[8] == "bronze.t.a"

    def test_call_estimates_without_usage(self, tmp_path):
        conn = duckdb.connect(str(tmp_path / "w.duckdb"))
        prov = FakeProvider({"decision": "unknown"})
        llm.call("route_source", system="s" * 400, payload={"text": "x"}, schema=SCHEMA,
                 session=_S(), conn=conn, tier="router", provider=lambda tier: prov)
        (row,) = _calls(conn)
        assert row[5] is True and row[3] >= 100

    def test_invalid_output_and_provider_errors(self, tmp_path):
        conn = duckdb.connect(str(tmp_path / "w.duckdb"))
        prov = FakeProvider({"decision": "maybe"}, ProviderError(f"upstream said '{SECRET}'"))
        with pytest.raises(llm.InvalidModelOutput):
            llm.call("route_source", system="s", payload={}, schema=SCHEMA, session=_S(), conn=conn,
                     tier="router", provider=lambda tier: prov)
        with pytest.raises(flows.WizardProblem) as e:
            llm.call("route_source", system="s", payload={}, schema=SCHEMA, session=_S(), conn=conn,
                     tier="router", provider=lambda tier: prov)
        assert SECRET not in e.value.message
        rows = _calls(conn)
        assert [r[6] for r in rows] == [True, False]
        assert SECRET not in (rows[1][7] or "")

    def test_cap(self, tmp_path):
        conn = duckdb.connect(str(tmp_path / "w.duckdb"))
        prov = FakeProvider({"decision": "unknown"}, {"decision": "unknown"},
                            usage={"input_tokens": 600, "output_tokens": 500})
        kw = dict(system="s", payload={}, schema=SCHEMA, session=_S(), conn=conn, tier="router",
                  provider=lambda tier: prov, cap=1000)
        llm.call("route_source", **kw)
        assert warehouse.month_tokens(conn) == 1100
        with pytest.raises(llm.CapReached):
            llm.call("route_source", **kw)
        assert len(prov.calls) == 1

    def test_unknown_purpose(self, tmp_path):
        with pytest.raises(ValueError):
            llm.call("write_code", system="", payload={}, schema=SCHEMA, session=_S(), conn=None,
                     tier="router", provider=lambda tier: None)

    def test_an_answer_that_did_not_parse_is_metered_as_billed(self, tmp_path):
        """Cut off at max_tokens: the provider bills the whole answer."""
        class CutOff(FakeProvider):
            def complete_json(self, *, system, messages, schema=None):
                self.last_usage = {"input_tokens": 900, "output_tokens": 12000}
                raise ProviderError("the model did not return a JSON object")

        conn = duckdb.connect(str(tmp_path / "w.duckdb"))
        with pytest.raises(flows.WizardProblem):
            llm.call("build_plan", system="s", payload={}, schema=SCHEMA, session=_S(), conn=conn,
                     tier="builder", provider=lambda tier: CutOff())
        (row,) = _calls(conn)
        assert row[3:7] == (900, 12000, False, False)
        assert warehouse.month_tokens(conn) == 12900

    def test_a_call_that_never_reached_the_model_is_estimated(self, tmp_path):
        conn = duckdb.connect(str(tmp_path / "w.duckdb"))
        prov = FakeProvider(ProviderError("could not reach it"))
        prov.last_usage = {"input_tokens": 5, "output_tokens": 5}  # of an earlier call
        with pytest.raises(flows.WizardProblem):
            llm.call("build_plan", system="s" * 40, payload={}, schema=SCHEMA, session=_S(), conn=conn,
                     tier="builder", provider=lambda tier: prov)
        (row,) = _calls(conn)
        assert row[3:7] == (10, 0, True, False)

    def test_validate_json(self):
        schema = {"type": "object", "required": ["a"], "properties": {
            "a": {"type": "array", "maxItems": 2, "items": {"type": "integer"}}}}
        assert llm.validate_json({"a": [1, 2]}, schema) == []
        assert llm.validate_json({"a": [1, 2, 3]}, schema)
        assert llm.validate_json({"a": ["x"]}, schema)
        assert llm.validate_json({}, schema)
        assert llm.validate_json({"a": [True]}, schema)


# ---------------------------------------------------------------------------
# Static rules
# ---------------------------------------------------------------------------


def test_copy_has_both_languages():
    for key, entry in COPY.items():
        assert entry.get("nb") and entry.get("en"), key
        for locale in ("nb", "en"):
            assert "!" not in entry[locale], key
            assert "AI" not in entry[locale].replace("AI-", ""), key


def test_only_the_named_modules_touch_the_warehouse_directly():
    root = Path(flows.__file__).resolve().parents[1]
    allowed = {"reconcile.py", "past_balances.py", "answers.py", "warehouse.py"}
    offenders = [
        str(p.relative_to(root)) for p in root.rglob("*.py")
        if ".execute(" in p.read_text(encoding="utf-8") and p.name not in allowed
    ]
    assert offenders == []


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _project(tmp_path: Path, enabled: bool = True) -> Path:
    (tmp_path / "project.yml").write_text(
        "name: wz\ndatabase:\n  path: warehouse.duckdb\n"
        f"simple_view:\n  enabled: {'true' if enabled else 'false'}\n  locale: en\n"
    )
    for d in ("ingest", "transform/bronze", "transform/silver", "transform/gold", "export"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).close()
    return tmp_path


@contextmanager
def _client(project: Path, auth: bool = False):
    import havn.server.app as server_app
    import havn.server.deps as deps

    deps.reset_shared_conn()
    deps.clear_config_cache()
    forget()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = auth
    try:
        yield TestClient(server_app.app)
    finally:
        server_app.AUTH_ENABLED = False
        deps.reset_shared_conn()


def _wait_done(client, sid, headers=None):
    jobs.wait(sid)
    return client.get(f"/api/wizard/sessions/{sid}", headers=headers or {}).json()


class TestHTTP:
    def test_disabled_answers_404(self, tmp_path):
        with _client(_project(tmp_path, enabled=False)) as c:
            assert c.post("/api/wizard/sessions", json={"kind": "toy"}).status_code == 404
            assert c.get("/api/wizard/sessions").status_code == 404
            assert c.get("/api/wizard/sessions/ws_000000000001").status_code == 404

    def test_full_round_trip(self, tmp_path, caplog):
        caplog.set_level(logging.DEBUG)
        project = _project(tmp_path)
        with _client(project) as c:
            r = c.post("/api/wizard/sessions", json={"kind": "toy", "locale": "en"})
            assert r.status_code == 200, r.text
            body = r.json()
            assert set(body) == {"session", "step"} and "data" not in body["session"]
            sid, step = body["session"]["id"], body["step"]

            r = c.post(f"/api/wizard/sessions/{sid}/answer",
                       json={"step_id": step["id"], "action": "submit", "values": {"fields": {"name": ""}}})
            assert r.status_code == 400 and "name" in r.json()["field_errors"]

            r = c.post(f"/api/wizard/sessions/{sid}/answer", json={
                "step_id": step["id"], "action": "submit",
                "values": {"fields": {"name": "A", "mode": "ok", "token": SECRET}}})
            assert r.status_code == 200, r.text
            pending = r.json()
            assert pending["step"]["pending"] and pending["step"]["component"] == "progress"
            texts = [r.text]

            r = c.post(f"/api/wizard/sessions/{sid}/answer",
                       json={"step_id": step["id"], "action": "submit", "values": {}})
            assert r.status_code == 409 and r.json()["step"]["state"] in ("work", "done")
            texts.append(r.text)

            done = _wait_done(c, sid)
            assert done["session"]["state"] == "done" and done["session"]["finished"]
            texts.append(json.dumps(done))
            listed = c.get("/api/wizard/sessions?open=true").json()["sessions"]
            assert sid not in [s["id"] for s in listed]

        assert f'TOY_TOKEN="{SECRET}"' in (project / ".env").read_text()
        session_file = (sessions.store_dir(project) / f"{sid}.json").read_text()
        for blob in [session_file, caplog.text, *texts]:
            assert SECRET not in blob

    def test_bad_kind_and_unknown_session(self, tmp_path):
        with _client(_project(tmp_path)) as c:
            assert c.post("/api/wizard/sessions", json={"kind": "nope"}).status_code == 400
            assert c.get("/api/wizard/sessions/ws_ffffffffffff").status_code == 404
            assert c.get("/api/wizard/sessions/..%2Fetc").status_code == 404
            assert c.post("/api/wizard/sessions/ws_ffffffffffff/cancel").status_code == 404

    def test_editor_cannot_start_an_admin_flow(self, tmp_path):
        with _client(_project(tmp_path), auth=True) as c:
            r = c.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1", "role": "admin"})
            assert r.status_code == 200, r.text
            admin = r.json()["token"]
            r = c.post("/api/users", json={"username": "ed", "password": "edpass1234", "role": "editor"},
                       headers={"Authorization": f"Bearer {admin}"})
            assert r.status_code == 200, r.text
            token = c.post("/api/auth/login", json={"username": "ed", "password": "edpass1234"}).json()["token"]
            h = {"Authorization": f"Bearer {token}"}
            r = c.post("/api/wizard/sessions", json={"kind": "toy_admin"}, headers=h)
            assert r.status_code == 403 and "administrator" in r.json()["detail"]
            r = c.post("/api/wizard/sessions", json={"kind": "toy"}, headers=h)
            assert r.status_code == 200
            sid = r.json()["session"]["id"]
            ah = {"Authorization": f"Bearer {admin}"}
            assert c.get(f"/api/wizard/sessions/{sid}", headers=ah).status_code == 200
            assert c.get("/api/wizard/sessions", headers={}).status_code == 401


class TestServerRuntime:
    def test_transform_through_the_run_gate(self, tmp_path):
        project = _project(tmp_path)
        (project / "transform/gold/one.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS n\n")
        (project / "transform/gold/bad.sql").write_text("@config materialized=table, schema=gold\n\nSELECT nope FROM gold.one\n")
        with _client(project):
            from havn.server.routes import pipeline
            from havn.server.wizard_runtime import ServerRuntime

            rt = ServerRuntime()
            assert rt.run_transform(["gold.one"]) == {"status": "success", "error": None, "failed": []}
            with rt.read_cursor() as cur:
                assert cur.execute("SELECT n FROM gold.one").fetchone() == (1,)
            out = rt.run_transform(["gold.bad"])
            assert out["status"] == "error" and out["failed"] == ["gold.bad"]

            hold = threading.Event()
            started = pipeline.start_operation("transform", "busy", lambda: (hold.wait(5), pipeline.finish_operation()), ())
            assert started["status"] == "started"
            try:
                assert rt.run_transform(["gold.one"]) is None
            finally:
                hold.set()
