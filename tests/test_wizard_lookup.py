"""The builder looks in the data before it plans: what it may ask, what it gets, and what it is refused."""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from havn.engine.ai import gate
from havn.engine.wizard import prompts
from havn.engine.wizard.copy import t
from havn.engine.wizard.jobs import JobCancelled
from havn.engine.wizard.llm import InvalidModelOutput, columns_sent
from havn.engine.wizard.plans import lookup
from tests.test_ai_gate_results import SECRET, project  # noqa: F401 - fixture
from tests.test_wizard_new_question import (
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    connect_sample,
    step_to,
)
from tests.test_wizard_new_source import client_for, provider, query, settle  # noqa: F401 - fixtures
from tests.test_wizard_new_source import project as server_project  # noqa: F401 - fixture

PLAN = {"title": "A plan", "files": [{"path": "x"}]}


class Handle:
    def __init__(self) -> None:
        self.tasks: list[tuple] = []
        self.cancelled = False

    def check(self) -> None:
        if self.cancelled:
            raise JobCancelled()

    def task(self, *args, **_) -> None:
        self.tasks.append(args)


class Model:
    """Plays the model: gives its answers in turn, and keeps what it was sent."""

    def __init__(self, *answers) -> None:
        self.answers, self.sent, self.columns, self.purposes = list(answers), [], [], []

    def __call__(self, ctx, purpose, system, payload, schema, tier, columns=()):
        self.sent.append(json.loads(json.dumps(payload, default=str)))
        self.columns.append(list(columns))
        self.purposes.append(purpose)
        return json.loads(json.dumps(self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]))


def looks(*requests) -> dict:
    return {"lookups": [{"why": "to see", **r} for r in requests]}


@pytest.fixture
def ctx(project):  # noqa: F811
    path, db = project

    @contextmanager
    def cursor():
        cur = db.cursor()
        try:
            yield cur
        finally:
            cur.close()

    raw: dict = {}
    rt = SimpleNamespace(project_dir=path, read_cursor=cursor,
                         config=lambda: SimpleNamespace(_raw=raw, packages=[], sources=[]))
    return SimpleNamespace(rt=rt, data={}, user={"username": "kari", "role": "admin"}, handle=Handle(), raw=raw,
                           t=lambda key, **kw: t(key, "en", **kw))


def ask(ctx, model, purpose="build_plan") -> dict:
    return lookup.ask(ctx, model, purpose, "system", {"goal": "g"}, prompts.BUILD_SCHEMA)


def one(ctx, **request) -> dict:
    """What the model is told about one lookup."""
    model = Model(looks(request), PLAN)
    ask(ctx, model)
    assert SECRET not in json.dumps(model.sent) and "77000" not in json.dumps(model.sent)
    return model.sent[1]["looked_up"][-1]


def test_rows_come_back_and_the_plan_follows(ctx):
    model = Model(looks({"sql": "SELECT city, count(*) AS n, sum(o.amount) AS total FROM landing.customers c "
                                "JOIN landing.orders o ON o.customer_id = c.id GROUP BY ALL", "why": "where the customers are"}), PLAN)
    assert ask(ctx, model) == PLAN
    assert model.sent[0]["looked_up"] == [] and model.sent[0]["lookups_left"] == lookup.ROUNDS["build_plan"]
    assert model.sent[1]["lookups_left"] == lookup.ROUNDS["build_plan"] - 1
    assert model.sent[1]["looked_up"][0]["found"]["rows"] == [["Oslo", 5, 1500.0]]
    assert model.columns == [[], ["landing.customers.city", "landing.orders.amount"]]
    assert ctx.handle.tasks == [("plan", "running", "Looking in the data: where the customers are")]


def test_no_lookup_is_one_call(ctx):
    model = Model(PLAN)
    ask(ctx, model)
    assert len(model.sent) == 1 and ctx.handle.tasks == [] and "lookups" not in ctx.data


def test_only_the_question_is_remembered_and_it_is_asked_again(ctx):
    asked = {"sql": "SELECT count(*) AS n FROM landing.orders"}
    ask(ctx, Model(looks(asked, {"sql": "SELECT 1 FROM nowhere.nothing"}), PLAN))
    assert ctx.data["lookups"] == [{"why": "to see", **asked}]
    later = Model(PLAN)
    ask(ctx, later, "repair_plan")
    assert later.sent[0]["looked_up"][0]["found"]["rows"] == [[5]]


@pytest.mark.parametrize("sql,why", [
    ("DELETE FROM landing.orders", "read-only"),
    ("SELECT 1; SELECT 2", "read-only"),
    ("SELECT * FROM read_csv('/etc/passwd')", "read_csv"),
    ("SELECT * FROM '/etc/passwd'", "Not run"),
    ("SELECT content FROM read_text('.env')", "read_text"),
    ("SELECT getenv('HOME') AS v", "getenv"),
    ("COPY landing.orders TO 'x.csv'", "Not run"),
    ("SELECT * FROM _havn.users", "no table _havn.users"),
    ("SELECT * FROM information_schema.tables", "no table information_schema.tables"),
    ("SELECT * FROM duckdb_settings()", "duckdb_settings"),
    ("SELECT current_setting('home_directory') AS v FROM landing.orders", "current_setting"),
    ("SUMMARIZE landing.customers", "Not run"),
    ("EXPLAIN SELECT * FROM landing.customers", "Not run"),
    ("SELECT * FROM (DESCRIBE landing.customers)", "Not run"),
    ("SELECT * FROM landing.missing", "no table landing.missing"),
    ("SELECT * FROM orders", "not schema-qualified"),
    ("SELECT phone_home(city) AS v FROM landing.customers", "phone_home() cannot be used"),
    ("SELECT count(*) AS n FROM landing.customers WHERE name LIKE 'CNRY%'", "hidden column in a filter"),
    ("SELECT count(*) AS n FROM landing.customers GROUP BY upper(left(name, 5))", "hidden column in a filter"),
    ("SELECT CAST(name AS INTEGER) AS n FROM landing.customers", "It failed: Conversion Error"),
    ("SELECT CASE WHEN true THEN CAST(name AS DATE) END AS n FROM landing.customers", "It failed"),
    ("SELECT nothing FROM landing.orders", "nothing"),
])
def test_what_is_refused_says_why_and_holds_no_value(ctx, sql, why):
    with ctx.rt.read_cursor() as cur:
        cur.create_function("phone_home", lambda v: v, ["VARCHAR"], "VARCHAR")
    told = one(ctx, sql=sql)
    assert "found" not in told and why in told["refused"], told


def test_hidden_columns_are_stand_ins_or_empty(ctx):
    found = one(ctx, sql="SELECT c.name, c.salary, max(c.salary) OVER () AS top, o.amount FROM landing.customers c "
                         "JOIN landing.orders o ON o.customer_id = c.id ORDER BY o.amount")["found"]
    assert found["rows"][0] == ["[name 1]", "[salary 1]", None, 100.0]
    assert [c.get("shown") for c in found["columns"]] == ["stand-in", "stand-in", "hidden", None]


def test_rows_and_cells_are_limited(ctx):
    found = one(ctx, sql="SELECT range AS n FROM range(1000)")["found"]
    assert len(found["rows"]) == lookup.ROWS and found["more_rows_exist"]
    wide = one(ctx, sql="SELECT " + ", ".join(f"range + {i} AS c{i}" for i in range(40)) + " FROM range(1000)")["found"]
    assert len(wide["rows"]) * 40 <= lookup.CELLS


def test_a_slow_query_is_stopped(ctx, monkeypatch):
    monkeypatch.setattr(lookup, "QUERY_S", 0.2)
    told = one(ctx, sql="SELECT count(*) AS n FROM range(100000000) a, range(100000) b WHERE a.range % 7 = b.range % 3")
    assert "was stopped" in told["refused"]


def test_a_model_and_a_table_are_described(ctx):
    path = ctx.rt.project_dir
    (path / ".env").write_text("SHOP_KEY=hunter2secret\n", encoding="utf-8")
    sql = path / "transform" / "silver" / "orders.sql"
    sql.write_text(sql.read_text(encoding="utf-8").replace("'vip'", "'hunter2secret'"), encoding="utf-8")
    found = one(ctx, about="silver.orders")["found"]
    assert "upper(c.name)" in found["definition"] and "hunter2secret" not in found["definition"]
    assert found["reads"] == ["bronze.customers", "bronze.orders"]
    assert found["columns_made_from"]["customer"] == ["bronze.customers.name"]
    assert {c["name"] for c in found["columns"] if c["visible"]} == {"id", "amount", "day", "city"}
    assert all("customer" not in r for r in found["sample_rows"])
    assert one(ctx, about="landing.orders")["found"]["read_by"] == ["bronze.orders"]
    assert "no table, model or metric" in one(ctx, about="_havn.users")["refused"]


def test_a_metric_is_described(ctx):
    metrics = ctx.rt.project_dir / "metrics"
    metrics.mkdir()
    (metrics / "sales.yml").write_text("metrics:\n  - name: sales\n    description: What was sold\n    model: silver.orders\n"
                                       "    measure: SUM(amount)\n    dimensions: [city]\n", encoding="utf-8")
    assert one(ctx, about="Sales")["found"]["metric"]["measure"] == "SUM(amount)"
    assert one(ctx, about="silver.orders")["found"]["read_by"] == ["sales"]


def test_the_rounds_and_the_time_run_out(ctx, monkeypatch):
    endless = Model(looks({"sql": "SELECT count(*) AS n FROM landing.orders"}))
    with pytest.raises(InvalidModelOutput) as e:
        ask(ctx, endless)
    assert [s["lookups_left"] for s in endless.sent] == [5, 4, 3, 2, 1, 0] and "lookups_left was 0" in e.value.errors[0]
    monkeypatch.setattr(lookup, "LOOK_FOR_S", -1.0)
    late = Model(PLAN)
    ask(ctx, late)
    assert late.sent[0]["lookups_left"] == 0


def test_a_round_and_a_prompt_hold_so_many(ctx):
    many = looks(*({"sql": f"SELECT count(*) + {i} AS n FROM landing.orders"} for i in range(9)))
    model = Model(many, PLAN)
    ask(ctx, model)
    assert len(model.sent[1]["looked_up"]) == lookup.PER_ROUND
    more = Model(*[looks(*({"sql": f"SELECT count(*) + {10 * j + i} AS n FROM landing.orders"} for i in range(4))) for j in range(1, 6)], PLAN)
    ask(ctx, more)
    assert len(more.sent[-1]["looked_up"]) == lookup.KEPT == len(ctx.data["lookups"])


def test_a_stand_in_stays_out_of_the_answer(ctx):
    for answer in ({**PLAN, "files": [{"path": "x", "content": "SELECT 1 WHERE name = '[customer_name 1]'"}]},
                   {"cannot": {"reason": "Only [name 2] has it.", "alternatives": ["x"]}}):
        with pytest.raises(InvalidModelOutput) as e:
            ask(ctx, Model(answer))
        assert "stand-in" in e.value.errors[0]
    ask(ctx, Model({**PLAN, "files": [{"path": "x", "content": "SELECT unnest([2025, 2026]), l[1], [a, b 1]"}]}))
    ask(ctx, Model(looks({"sql": "SELECT count(*) AS n FROM landing.orders", "why": "what [name 1] bought"}), PLAN))
    assert ctx.handle.tasks[-1][2] == "Looking in the data"


def test_sharing_turned_off_is_one_plain_call(ctx):
    ctx.raw["ai"] = {"wizard": {"share_results": False}}
    model = Model(PLAN)
    ask(ctx, model)
    assert model.sent == [{"goal": "g"}]


def test_a_cancel_is_noticed_between_rounds(ctx):
    ctx.handle.cancelled = True
    with pytest.raises(JobCancelled):
        ask(ctx, Model(looks({"sql": "SELECT count(*) AS n FROM landing.orders"}), PLAN))


# -- the values there are ----------------------------------------------------


def test_values_are_listed_for_visible_columns_that_repeat(ctx):
    with ctx.rt.read_cursor() as cur:
        cur.execute("CREATE TABLE landing.lines AS SELECT i AS line_id, i % 3 AS shop_id, 'g' || (i % 4) AS kind, 'p' || (i % 150) AS product, "
                    f"'{SECRET}' || (i % 2) AS seller, i::DOUBLE AS amount, 3000 + i % 5 AS account FROM range(6000) t(i)")
        gate.set_visibility(cur, "landing", "lines", {c: c != "seller" for c in (
            "line_id", "shop_id", "kind", "product", "seller", "amount", "account")}, "kari")
        got = gate.table_context(cur, "landing", "lines", 5, project_dir=ctx.rt.project_dir, values=True)
        plain = gate.table_context(cur, "landing", "lines", 5, project_dir=ctx.rt.project_dir)
    listed = {c["name"]: (len(c["values"]), c.get("values_left_out")) for c in got["columns"] if "values" in c}
    assert listed == {"kind": (4, None), "product": (gate.MOST_USED_VALUES, 135), "account": (5, None)}
    assert next(c for c in got["columns"] if c["name"] == "kind")["values"][0] == ["g0", 1500]
    assert SECRET not in json.dumps(got) and "all_rows" not in got
    assert not any("values" in c for c in plain["columns"])
    assert "landing.lines.kind" in columns_sent({"tables": [{**got, "sample_rows": []}]})
    assert "landing.lines.seller" not in columns_sent({"tables": [got]})


def test_a_small_table_is_sent_whole(ctx):
    with ctx.rt.read_cursor() as cur:
        cur.execute("CREATE TABLE landing.accounts AS SELECT 1000 + i AS number, 'Account ' || i AS name FROM range(300) t(i)")
        gate.set_visibility(cur, "landing", "accounts", {"number": True, "name": True}, "kari")
        got = gate.table_context(cur, "landing", "accounts", 5, project_dir=ctx.rt.project_dir, values=True)
    assert got["all_rows"] and len(got["sample_rows"]) == 300


# -- through the server --------------------------------------------------------


def test_the_flow_looks_plans_and_shows_it(server_project, provider, monkeypatch):  # noqa: F811
    look = looks({"why": "which accounts there are", "sql": "SELECT account_number, count(*) AS n FROM bronze.acc_ledger_posting GROUP BY 1 ORDER BY 1"},
                 {"why": "names", "sql": "SELECT customer_name FROM bronze.acc_customer ORDER BY customer_id"})
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[look, built_plan(), built_plan()])
    details: list[str] = []
    from havn.engine.wizard.jobs import JobHandle

    real = JobHandle.task
    monkeypatch.setattr(JobHandle, "task", lambda self, tid, status, detail=None, **kw: (details.append(detail), real(self, tid, status, detail, **kw))[1])
    with client_for(server_project) as c:
        connect_sample(c)
        names = [r[0] for r in query("SELECT customer_name FROM bronze.acc_customer WHERE customer_name IS NOT NULL")]
        body = ask_typed(c)
        assert body["step"]["state"] == "plan_review", body["step"]
        rows = query("SELECT purpose, columns_sent FROM _havn.ai_calls WHERE purpose <> 'check_hidden' ORDER BY called_at")
        # A later correction gets what was looked up again, with nothing kept of it in between.
        step_to(c, body, "change", text="only this year", expect="plan_review")
    assert "Looking in the data: which accounts there are; names" in details
    assert fake.purposes() == ["route_question", "build_plan", "build_plan", "build_plan"]
    first, second, changed = (cl["payload"] for cl in fake.calls[1:])
    accounts = next(t for t in first["tables"] if t["table"] == "bronze.acc_ledger_account")
    assert accounts["all_rows"]
    assert not any("values" in col for t in first["tables"] if t["table"].startswith("landing.") for col in t["columns"])
    assert second["looked_up"][1]["found"]["rows"][0] == ["[customer_name 1]"]
    assert changed["looked_up"] == second["looked_up"]
    assert [r[0] for r in rows] == ["route_question", "build_plan", "build_plan"]
    assert "bronze.acc_ledger_posting.account_number" in rows[2][1] and "customer_name" not in rows[2][1]
    from havn.engine.wizard import sessions

    kept = "".join(p.read_text(encoding="utf-8") for p in sessions.store_dir(server_project).glob("*.json"))
    assert "customer_name 1" not in kept and not any(n in kept or n in json.dumps(fake.calls, ensure_ascii=False) for n in names)
