"""Every ready-made answer in the library on the sample company, for the sentences the browser writes about them.

``frontend/src/simple/test/sentences.json`` holds what the browser is sent about each one, beside what the tables say
of the same names and periods, read here by plain SQL. ``sentences.test.tsx`` writes every sentence from the first and
looks up every amount in the second. This test keeps the file true: run it with ``HAVN_WRITE_FIXTURES=1`` to make it again.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from havn.engine.account_names import ENGLISH, _key
from havn.engine.wizard import library
from tests.test_wizard_library import _scaffold, apply_files, run_ingest

FIXTURE = Path(__file__).resolve().parents[1] / "frontend/src/simple/test/sentences.json"
USER = {"username": "ada", "role": "admin", "simple_view": True, "on_page": True}
OCTOBER = "month:2026-10"

#: Orders for the shop: two lines each, and every fifth one is invoiced in the month after it was placed.
SHOP = """
CREATE TABLE bronze.shop_order AS
    SELECT CAST(invoice_id AS VARCHAR) AS order_id, 'N' || invoice_number AS order_number, invoice_number,
           CAST(invoice_date - INTERVAL (CASE WHEN CAST(invoice_number AS INTEGER) % 5 = 0 THEN 31 ELSE 0 END) DAY AS DATE) AS order_date
    FROM bronze.acc_invoice WHERE amount_ex_vat > 0;
CREATE TABLE bronze.shop_order_line AS
    SELECT CAST(invoice_id AS VARCHAR) AS order_id, n AS line_number, 'P' || n AS product,
           ['Tools', 'Clothing', 'Fasteners'][1 + (CAST(invoice_number AS INTEGER) + n) % 3] AS product_group, 1 AS quantity,
           CAST(amount AS DECIMAL(18, 2)) AS list_price, CAST(0 AS DECIMAL(18, 2)) AS discount_amount,
           CAST(amount AS DECIMAL(18, 2)) AS line_amount, CAST(round(amount * (0.5 + 0.1 * n), 2) AS DECIMAL(18, 2)) AS unit_cost
    FROM (SELECT invoice_id, invoice_number, 1 AS n, round(amount_ex_vat * 0.6, 2) AS amount FROM bronze.acc_invoice WHERE amount_ex_vat > 0
          UNION ALL
          SELECT invoice_id, invoice_number, 2, amount_ex_vat - round(amount_ex_vat * 0.6, 2) FROM bronze.acc_invoice WHERE amount_ex_vat > 0);
"""


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    """The sample company with a shop, and every ready-made answer saved."""
    from havn.engine.wizard.plans import plan as plans
    from havn.engine.wizard.saved import answers

    os.environ["HAVN_DEMO_END_MONTH"] = "2026-11"
    root = _scaffold(tmp_path_factory.mktemp("sentences"))
    run_ingest(root)
    apply_files(root, library.source("demo_accounting").pack_files, "Sample company")
    with duckdb.connect(str(root / "warehouse.duckdb")) as conn:
        conn.execute(SHOP)
    for pb in library.playbooks().values():
        plan = library.plan_of(library.playbook(pb.id))
        apply_files(root, plan["files"], plan["title"]["en"])
        models = [str(m) for m in plans.plan_models(plan)]
        answers.write_answer(root, plan, origin=f"playbook:{pb.id}", user="ada", session_id="s", change_set_id=None, models=models,
                             sources=[r["table"] for r in pb.requires])
    return root


def _plain(value):
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()[:10]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    return [_plain(v) for v in value] if isinstance(value, (list, tuple)) else value


def _facts(conn, answer: dict, metrics: dict, months: list[dt.date], names: set[str]) -> list[dict]:
    """What the tables say: ``{metric, name, period, value}``, name None for all of them and period None for all of the time."""
    out = []
    spec = answer["spec"]
    name = (spec.get("dimensions") or [None])[0]
    for metric in spec["metrics"]:
        m = metrics[metric]
        for month in ([None] if not spec.get("grain") else months):
            where = f"WHERE date_trunc('month', {m.time_dimension}) = DATE '{month}'" if month else ""
            for by in (None, name) if name else (None,):
                rows = conn.execute(f"SELECT {by or 'NULL'}, {m.measure} FROM {m.model} {where} {f'GROUP BY {by}' if by else ''} ORDER BY 1").fetchall()
                out += [{"metric": metric, "name": n, "period": month, "value": v,
                         **({"named": ENGLISH[_key(n.split(" ", 1)[1])]} if n and n[:4].isdigit() else {})} for n, v in rows
                        if v is not None and (n is None or n in names)]
        if name:
            out.append({"metric": metric, "names": conn.execute(f"SELECT COUNT(DISTINCT {name}) FROM {m.model}").fetchone()[0]})
    return out


def _strings(value) -> set[str]:
    if isinstance(value, dict):
        return set().union(*map(_strings, value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*map(_strings, value)) if value else set()
    return {value} if isinstance(value, str) else set()


def made(root: Path, monkeypatch) -> dict:
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.flows.question.result import headline_payload
    from havn.engine.wizard.meetings import meeting
    from havn.engine.wizard.numbers import money, periods
    from havn.engine.wizard.plans.plan import column_labels
    from havn.engine.wizard.saved import answers

    monkeypatch.setattr(meeting, "loaded_at", lambda *_: dt.datetime(2026, 12, 1, 6, tzinfo=dt.timezone.utc))
    metrics, errors = load_metrics(root)
    assert not errors
    out = {}
    with duckdb.connect(str(root / "warehouse.duckdb")) as conn:
        for answer in answers.list_answers(root):
            answer = answers.load_answer(root, answer["slug"])
            page, section = {}, {}
            for locale in ("nb", "en"):
                got = answers.read_answer(conn, answer, metrics, USER, locale)
                page[locale] = headline_payload(answers.headline(conn, answer, metrics, USER, got, locale, project_dir=root),
                                                money.first(answer, metrics, locale, root), locale, column_labels(answer, locale))
                found = meeting.section(conn, root, answer, metrics, USER, periods.parse_period(OCTOBER), locale)
                section[locale] = {k: _plain(found.get(k)) for k in ("slug", "title", "kind", "metric", "label", "called", "unit", "value", "changes", "as_of",
                                                                    "held", "held_before", "period", "period_end", "stands", "budget", "problem", "said")}
            seen = _strings(_plain(page)) | _strings(section)
            months = {dt.date.fromisoformat(s[:10]) for s in seen if len(s) >= 10 and s[4:5] == "-" and s[8:10] == "01"}
            columns = list(got["columns"])
            out[answer["slug"]] = {"title": answer["title"], "columns": columns, "headline": _plain(page), "section": section,
                                   "facts": _plain(_facts(conn, answer, metrics, sorted(months), seen))}
    return out


def test_the_browser_tests_its_sentences_on_what_the_library_answers(shop, monkeypatch):
    found = json.loads(json.dumps(made(shop, monkeypatch), ensure_ascii=False, default=str))
    if os.environ.get("HAVN_WRITE_FIXTURES"):
        FIXTURE.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    kept = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert set(found) == set(kept) and len(kept) == len(library.playbooks())
    for slug in found:
        assert found[slug] == kept[slug], f"{slug}: run this with HAVN_WRITE_FIXTURES=1 and look at what changed"


# ---------------------------------------------------------------------------
# What was owed on a day that is past
# ---------------------------------------------------------------------------

DAY = dt.date(2026, 10, 31)


def _section(root, conn, slug: str, period: str = OCTOBER) -> dict:
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.meetings import meeting
    from havn.engine.wizard.numbers import periods
    from havn.engine.wizard.saved import answers

    return meeting.section(conn, root, answers.load_answer(root, slug), load_metrics(root)[0], USER, periods.parse_period(period), "en")


@pytest.fixture
def books(shop):
    with duckdb.connect(str(shop / "warehouse.duckdb")) as conn:
        yield shop, conn


def test_a_report_for_october_has_what_was_owed_in_october(books):
    root, conn = books
    owed = _section(root, conn, "outstanding-per-customer")
    assert owed["as_of"] == "2026-10-31" and owed["period_end"]
    ledger = dict(conn.execute("SELECT c.customer_name, SUM(p.amount) FROM bronze.acc_ledger_posting p JOIN bronze.acc_customer c USING (customer_id) "
                               "WHERE p.account_number = 1500 AND p.posting_date <= ? GROUP BY 1 HAVING SUM(p.amount) <> 0", [DAY]).fetchall())
    assert {r[0]: round(r[1], 2) for r in owed["table"]["rows"]} == {n: float(v) for n, v in ledger.items()}
    assert owed["value"] == float(sum(ledger.values()))
    # Every check is of that day too, and one is against the ledger.
    assert {c["status"] for c in owed["checks"]} == {"pass"} and all("31 October 2026" in c["label"] for c in owed["checks"])
    assert owed["checks"][-1]["id"] == "ledger_owed"
    # An invoice that is due on the day itself is not overdue.
    late = _section(root, conn, "overdue-per-customer")
    (sure,) = conn.execute("SELECT SUM(amount_inc_vat) FROM bronze.acc_invoice WHERE invoice_date <= $d AND due_date < $d AND NOT is_credit_note "
                           "AND (paid_date IS NULL OR paid_date > $d)", {"d": DAY}).fetchone()
    assert late["value"] == pytest.approx(float(sure), rel=0.02) and 0 < late["value"] < owed["value"]
    days = _section(root, conn, "days-late-per-customer")
    (snitt,) = conn.execute("SELECT AVG(paid_date - due_date) FROM bronze.acc_invoice WHERE paid_date <= $d AND NOT is_credit_note", {"d": DAY}).fetchone()
    assert days["value"] == pytest.approx(snitt)


def test_a_hidden_name_is_hidden_on_a_past_day_too(books):
    from havn.engine.masking import create_policy, delete_policy
    from havn.engine.wizard.numbers import past_balances
    from havn.engine.wizard.saved import answers

    root, conn = books
    reader = {"username": "vera", "role": "viewer", "simple_view": True}
    kept = create_policy(conn, schema_name="gold", table_name="outstanding_by_customer", column_name="customer_name", method="redact")
    try:
        with past_balances.on(root, DAY):
            got = answers.read_rows(conn, "SELECT customer_name, outstanding FROM gold.outstanding_by_customer", reader)["rows"]
        assert len(got) > 5 and len({r[0] for r in got}) == 1
    finally:
        delete_policy(conn, kept["id"])


def test_what_is_owed_now_is_what_the_accounting_system_says(books):
    from havn.engine.wizard.numbers import past_balances
    from havn.engine.wizard.saved import answers

    root, conn = books
    sql = "SELECT SUM(outstanding), SUM(overdue) FROM gold.outstanding_by_customer"
    (now,) = answers.read_rows(conn, sql, USER)["rows"]
    assert now[0] == conn.execute("SELECT SUM(amount_outstanding) FROM bronze.acc_invoice").fetchone()[0]
    with past_balances.on(root, dt.date(2026, 11, 30)):
        assert answers.read_rows(conn, sql, USER)["rows"] == [now]
    assert answers.read_rows(conn, sql, USER)["rows"] == [now]
    # A period that is not over has what is owed now.
    assert _section(root, conn, "outstanding-per-customer", "ytd:2099-12").get("period_end") is None


def test_the_company_can_count_a_payment_against_the_oldest_invoice(books):
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard import house, rules
    from havn.engine.wizard.numbers import past_balances
    from havn.engine.wizard.plans.plan import caveat_now
    from havn.engine.wizard.plans.reconcile import reconcile
    from havn.engine.wizard.saved import answers

    root, conn = books
    metrics, sql = load_metrics(root)[0], "SELECT SUM(outstanding), SUM(overdue) FROM gold.outstanding_by_customer"
    before = _section(root, conn, "overdue-per-customer")["value"]
    (now,) = answers.read_rows(conn, sql, USER)["rows"]
    answer = answers.load_answer(root, "overdue-per-customer")
    built = answers.built_at(conn, answer["models"])
    assert caveat_now(conn, answer, metrics, USER, "en") is None
    assert "the invoice they were posted on" in rules.on_overdue(root, {past_balances.INVOICES}) and rules.on_overdue(root, ()) == rules.for_model(root) == ""
    house.save(root, {"payments": "oldest", "payments_changed": {"at": "2026-12-01T08:00:00+00:00", "by": "Ada", "before": "invoice"}})
    try:
        (then,) = answers.read_rows(conn, sql, USER)["rows"]
        assert then[0] == now[0] and then[1] < now[1]
        # Every answer about it follows, its checks too, and the page says that the rule is another one than before.
        checks = reconcile(conn, answers.as_plan(answer), metrics, seed="s", locale="en")
        assert {c["status"] for c in checks} == {"pass"}
        assert answers.built_at(conn, answer["models"]) != built
        assert "oldest invoice first" in caveat_now(conn, answer, metrics, USER, "en") and "1 December 2026 by Ada" in caveat_now(conn, answer, metrics, USER, "en")
        assert caveat_now(conn, answers.load_answer(root, "revenue-per-month"), metrics, USER, "en") is None
        assert "oldest invoice first" in rules.on_overdue(root, {past_balances.INVOICES})
        there = _section(root, conn, "overdue-per-customer")
        assert there["value"] <= before and {c["status"] for c in there["checks"]} == {"pass"}
    finally:
        house.save(root, {"payments": "invoice", "payments_changed": None})


def test_an_answer_with_a_day_of_its_own_stays_at_it(books):
    from havn.engine.wizard.numbers import past_balances
    from havn.engine.wizard.saved import answers

    root, conn = books
    answer = answers.load_answer(root, "outstanding-per-customer")
    assert past_balances.follows(conn, root, answer)
    assert not past_balances.follows(conn, root, {**answer, "title": {"nb": "Utestående per 30. september 2026"}})
    assert not past_balances.follows(conn, root, answers.load_answer(root, "revenue-per-month"))
    # Invoices that do not add up to the ledger cannot be taken back in time.
    conn.execute("BEGIN")
    conn.execute("CREATE OR REPLACE VIEW bronze.acc_invoice AS SELECT * REPLACE (amount_outstanding + 1 AS amount_outstanding) FROM ("
                 + conn.execute("SELECT sql FROM duckdb_views() WHERE view_name = 'acc_invoice'").fetchone()[0].split(" AS ", 1)[1].rstrip(";") + ")")
    try:
        assert not past_balances.follows(conn, root, answer)
    finally:
        conn.execute("ROLLBACK")


def test_two_ways_to_date_a_sale_are_told_apart(books):
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.plans.plan import caveat_now, summary_of
    from havn.engine.wizard.saved import answers

    root, conn = books
    answer = answers.load_answer(root, "margin-per-product-group-month")
    assert caveat_now(conn, answer, load_metrics(root)[0], USER, "en") is None
    (root / "transform/gold/ordered_by_month.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT date_trunc('month', o.order_date) AS sales_month, l.product_group, SUM(l.line_amount) AS sales\n"
        "FROM bronze.shop_order_line AS l JOIN bronze.shop_order AS o USING (order_id) GROUP BY 1, 2\n")
    (root / "metrics/ordered.yml").write_text(json.dumps({"metrics": [
        {"name": "ordered", "model": "gold.ordered_by_month", "measure": "SUM(sales)", "time_dimension": "sales_month", "dimensions": ["product_group"]}]}))
    from havn.engine.transform import run_transform

    run_transform(conn, root / "transform", targets=["gold.ordered_by_month"], project_dir=root)
    other = {**answer, "title": {"en": "Orders", "nb": "Ordrer"}, "answer": {}, "slug": "orders", "models": ["gold.ordered_by_month"],
             "spec": {**answer["spec"], "metrics": ["ordered"], "order_by": []}}
    file = answers._path(root, "orders")
    answers._write(file, other)
    try:
        metrics = load_metrics(root)[0]
        assert "By invoice date." in caveat_now(conn, answer, metrics, USER, "en")
        assert "By order date." in caveat_now(conn, other, metrics, USER, "en")
    finally:
        for f in (file, root / "transform/gold/ordered_by_month.sql", root / "metrics/ordered.yml"):
            f.unlink()
    claimed = {"summary": {"nb": "Bygger på sammenstillingen av salg og budsjett, så de er de samme som i andre svar. Uten mva."}}
    assert summary_of(claimed, "nb") == "Bygger på sammenstillingen av salg og budsjett. Uten mva."


# ---------------------------------------------------------------------------
# One number, and the time it is of
# ---------------------------------------------------------------------------


def test_a_number_put_together_by_hand_is_of_the_day_its_answer_is(books):
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.plans import by_hand
    from havn.engine.wizard.saved import answers

    root, conn = books
    metrics = load_metrics(root)[0]
    for slug, name in (("overdue-per-customer", "overdue"), ("outstanding-per-customer", "outstanding"), ("cost-growth", "cost_increase_percent")):
        whole = answers.standing(conn, root, answers.load_answer(root, slug), USER, metrics=metrics)
        alone = by_hand.draft(conn, root, metrics, USER, metric=name)
        assert answers.standing(conn, root, {"slug": "", **alone}, USER, metrics=metrics) == whole
        assert whole["as_of"] or whole["held"]


@pytest.mark.parametrize("days, column, said", [
    ([dt.date(2026, 10, 1)], "sales_month", "month"), ([dt.date(2026, 1, 1)] * 3, "month", "month"), ([dt.date(2026, 10, 1)], "quarter", "quarter"),
    ([dt.date(2026, 1, 1)], "sales_year", "year"), ([dt.date(2026, 7, 1), dt.date(2026, 10, 1)], "at", "quarter"),
    ([dt.date(2025, 1, 1), dt.date(2026, 1, 1)], "at", "year"), ([dt.date(2026, 10, 1), dt.date(2026, 11, 1)], "at", "month"),
    ([dt.date(2026, 10, 1), dt.date(2026, 10, 2)], "at", "day"), ([dt.date(2026, 10, 5)], "at", "day"), ([], "at", "day"),
])
def test_one_month_alone_is_not_taken_for_a_quarter(days, column, said):
    from havn.engine.wizard.numbers.periods import stands_for

    assert stands_for(days, column) == said


def test_what_a_report_and_a_dashboard_say_of_a_number_without_a_period(books, monkeypatch):
    from havn.engine.dashboards import store
    from havn.engine.wizard.meetings import meeting, report_tiles
    from havn.engine.wizard.numbers import past_balances
    from havn.engine.wizard.saved import answers

    root, conn = books
    offered = {a["slug"]: a.get("stands") for a in meeting.offered_answers(root, "en", conn)}
    assert (offered["outstanding-per-customer"], offered["overdue-per-customer"], offered["cost-growth"], offered["revenue-per-month"]) == ("end", "end", "end", None)

    def tile(slug: str, period: str) -> dict:
        board = {"id": "d", "name": "Board", "widgets": [{"id": "w", **store.answer_widget(answers.load_answer(root, slug))}]}
        return report_tiles._run(conn, root, board, USER, period, "en").tile(board["widgets"][0])

    october = tile("outstanding-per-customer", "2026-10")
    assert october["followed"] and str(october["as_of"]) == "2026-10-31" and october["value"] == _section(root, conn, "outstanding-per-customer")["value"]
    # One that cannot be taken at another day than today says so on itself, where a period is chosen.
    monkeypatch.setattr(past_balances, "follows", lambda *_: False)
    assert {a["slug"]: a.get("stands") for a in meeting.offered_answers(root, "en", conn)}["outstanding-per-customer"] == "now"
    late = tile("outstanding-per-customer", "2026-10")
    assert late["apart"] and not late.get("followed") and late["value"] != october["value"]
    assert not tile("outstanding-per-customer", "last12").get("apart")
