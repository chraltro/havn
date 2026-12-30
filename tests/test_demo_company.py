"""The sample company and its webshop: the books hold together, and every ready question passes on them."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from havn.connectors import demo_accounting, demo_webshop
from havn.connectors import demo_accounting_data as data
from havn.engine.connector import get_connector
from havn.engine.wizard import library
from tests.test_wizard_library import _scaffold, apply_files

END = "2026-11"
#: SHA-256 of the customers, and of every invoice up to its amount outstanding,
#: that version 0.5.0 gave for END. A sample company that changes under a
#: person's saved answers would look like havn getting them wrong.
CUSTOMERS_BEFORE = "33cdee744d491f2efc41af8678c700858e5e3df9a8e6cde95be183c5b87857f5"
INVOICES_BEFORE = "000e54744e6e720873b98e8b37c055a8c80b57b343a9739c50dfc18d8657f316"


@pytest.fixture(autouse=True)
def _end_month(monkeypatch):
    monkeypatch.setenv("HAVN_DEMO_END_MONTH", END)


def month_of(day) -> str:
    return day.isoformat()[:7]


class Company:
    """The generated rows as dicts, for one end month."""

    def __init__(self, end: str):
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("HAVN_DEMO_END_MONTH", end)
            built = {"demo_": (demo_accounting.TABLES, data.build()),
                     "demo_shop_": (demo_webshop.SHOP_TABLES, data.build_shop())}
        self.end = end
        self.rows = {
            name: [dict(zip([c for c, _ in columns], row, strict=True)) for row in rows[name.removeprefix(prefix)]]
            for prefix, (tables, rows) in built.items() for name, columns in tables.items()
        }
        self.postings = self.rows["demo_ledger_posting"]
        self.invoices = self.rows["demo_invoice"]
        self.months = sorted({month_of(p["date"]) for p in self.postings})
        self.october = max(m for m in self.months if m.endswith("-10"))
        self.september = self.october[:-2] + "09"

    def total(self, low: int, high: int, *months: str) -> Decimal:
        return sum((p["amount"] for p in self.postings
                    if low <= p["account_number"] <= high and (not months or month_of(p["date"]) in months)), Decimal(0))

    def margin(self, month: str) -> float:
        sales, goods = -self.total(3000, 3999, month), self.total(4000, 4999, month)
        return float(100 * (sales - goods) / sales)

    def groups(self, month: str) -> dict[str, dict]:
        """Webshop sales, cost and discount per product group, by the month of the invoice."""
        invoiced = {i["invoice_number"]: month_of(i["invoice_date"]) for i in self.invoices}
        orders = {o["id"] for o in self.rows["demo_shop_order"] if invoiced[o["invoice_number"]] == month}
        out: dict = defaultdict(lambda: {"sales": Decimal(0), "cost": Decimal(0), "discount": Decimal(0)})
        for line in self.rows["demo_shop_order_line"]:
            if line["order_id"] in orders:
                g = out[line["product_group"]]
                g["sales"] += line["line_amount"]
                g["cost"] += line["quantity"] * line["unit_cost"]
                g["discount"] += line["discount_amount"]
        for g in out.values():
            g["margin"] = float(100 * (g["sales"] - g["cost"]) / g["sales"])
        return out


@pytest.fixture(scope="module", params=[END, "2026-12", "2025-06"])
def company(request):
    return Company(request.param)


class TestBooks:
    def test_every_voucher_balances(self, company):
        amounts: dict = defaultdict(Decimal)
        dates: dict = defaultdict(set)
        for p in company.postings:
            amounts[p["voucher_number"]] += p["amount"]
            dates[p["voucher_number"]].add(p["date"])
        assert not [v for v, total in amounts.items() if total]
        assert all(len(d) == 1 for d in dates.values())

    def test_every_account_has_a_name(self, company):
        named = {a["number"] for a in company.rows["demo_ledger_account"]}
        assert {p["account_number"] for p in company.postings} == named

    def test_receivables_are_the_unpaid_invoices(self, company):
        assert company.total(1500, 1500) == sum(i["amount_outstanding"] for i in company.invoices)

    def test_the_bank_never_runs_dry(self, company):
        moved: dict = defaultdict(Decimal)
        for p in company.postings:
            if 1900 <= p["account_number"] <= 1999:
                moved[p["date"]] += p["amount"]
        balance, lowest = Decimal(0), None
        for day in sorted(moved):
            balance += moved[day]
            lowest = balance if lowest is None else min(lowest, balance)
        assert 0 < lowest < 400_000, "never negative, and tight at its lowest"

    def test_suppliers_payroll_and_vat_are_paid(self, company):
        for account in (2400, 2600, 2740, 2770):
            balance, highest = Decimal(0), Decimal(0)
            for m in company.months:
                balance += company.total(account, account, m)
                highest = max(highest, balance)
            assert highest <= 0, f"{account} is a debt, never a claim"
            booked = -sum(p["amount"] for p in company.postings if p["account_number"] == account and p["amount"] < 0)
            assert -balance < booked / 4, f"{account} is never paid"

    def test_the_margin(self, company):
        others = [company.margin(m) for m in company.months if not m.endswith("-10")]
        assert len(others) == 22 and all(35 <= x <= 45 for x in others), others

    def test_october(self, company):
        """The margin falls, and the webshop shows why: one group on sale, and more freight."""
        october, september = company.october, company.september
        assert 4 <= company.margin(september) - company.margin(october) <= 8
        now, before = company.groups(october), company.groups(september)
        campaign = data.CAMPAIGN_GROUP
        assert now[campaign]["margin"] < before[campaign]["margin"] - 15
        assert now[campaign]["discount"] > 5 * before[campaign]["discount"]
        for g in now:
            if g != campaign:
                assert abs(now[g]["margin"] - before[g]["margin"]) < 10, g

    def test_a_few_customers_pay_late(self, company):
        days: dict = defaultdict(list)
        for i in company.invoices:
            assert (i["paid_date"] is None) == (i["amount_outstanding"] != 0)
            if i["paid_date"]:
                assert i["invoice_date"] <= i["paid_date"]
                assert month_of(i["paid_date"]) <= company.end
                if not i["is_credit_note"]:
                    days[i["customer_id"]].append((i["paid_date"] - i["due_date"]).days)
        averages = sorted((sum(d) / len(d) for d in days.values() if len(d) >= 5), reverse=True)
        assert sum(1 for a in averages if a > 15) in (2, 3)
        assert averages[3] < 12

    def test_some_costs_grow_and_others_do_not(self, company):
        recent, before = company.months[-6:], company.months[-18:-12]
        growth = {a: float(company.total(a, a, *recent) / company.total(a, a, *before) - 1)
                  for a in (6300, 6340, 7320)}
        assert growth[6340] > 0.15 and growth[7320] > 0.3
        assert abs(growth[6300]) < 0.06

    def test_the_webshop_ties_to_the_books(self, company):
        lines: dict = defaultdict(Decimal)
        goods: dict = defaultdict(Decimal)
        for line in company.rows["demo_shop_order_line"]:
            assert line["line_amount"] == line["quantity"] * line["list_price"] - line["discount_amount"]
            lines[line["order_id"]] += line["line_amount"]
            goods[line["order_id"]] += line["quantity"] * line["unit_cost"]
        invoices = {i["invoice_number"]: i for i in company.invoices}
        customers = {c["id"]: c for c in company.rows["demo_customer"]}
        booked: dict = defaultdict(Decimal)
        for p in company.postings:
            if 4000 <= p["account_number"] <= 4999:
                booked[p["description"].split()[-1]] += p["amount"]
        orders = company.rows["demo_shop_order"]
        assert len({o["invoice_number"] for o in orders}) == len(orders)
        for o in orders:
            invoice = invoices[o["invoice_number"]]
            customer = customers[invoice["customer_id"]]
            assert o["amount_excl_vat"] == invoice["amount_excl_vat"] == lines[o["id"]]
            assert (o["customer_name"], o["organization_number"]) == (customer["name"], customer["organization_number"])
            assert not invoice["is_credit_note"] and o["order_date"] <= invoice["invoice_date"]
            assert goods[o["id"]] == booked[str(o["invoice_number"])]
        without = sum(1 for i in company.invoices if not i["is_credit_note"]) - len(orders)
        assert 0.2 < without / len(company.invoices) < 0.45


def test_october_in_the_demo_month():
    """For END the story holds in kroner too: revenue holds up while the cost of goods jumps."""
    c = Company(END)
    assert c.october == "2026-10"
    assert -c.total(3000, 3999, c.october) > -c.total(3000, 3999, c.september)
    assert c.total(4000, 4999, c.october) > Decimal("1.4") * c.total(4000, 4999, c.september)
    assert c.total(6100, 6100, c.october) > Decimal("1.5") * c.total(6100, 6100, c.september)


def test_customers_invoices_and_revenue_are_what_they_were():
    def digest(rows) -> str:
        return hashlib.sha256(repr(rows).encode()).hexdigest()

    rows = data.build()
    assert digest(rows["customer"]) == CUSTOMERS_BEFORE
    assert digest([i[:11] for i in rows["invoice"]]) == INVOICES_BEFORE
    assert sum(i[7] for i in rows["invoice"]) == -sum(p[5] for p in rows["ledger_posting"] if p[3] == 3000)


# --- through the connectors, the packs and the ready questions --------------


def load(root: Path, connector: str) -> None:
    from havn.engine.runner import run_script

    path = root / "ingest" / f"connector_{connector}.py"
    path.write_text(get_connector(connector).generate_script({}, [], "landing"), encoding="utf-8")
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    try:
        result = run_script(conn, path, "ingest", force=True)
    finally:
        conn.close()
    assert result["status"] == "success", result.get("error")
    apply_files(root, library.source(connector).pack_files, connector)


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HAVN_DEMO_END_MONTH", END)
        root = _scaffold(tmp_path_factory.mktemp("both"))
        load(root, "demo_accounting")
        load(root, "demo_webshop")
    return root


def columns_of(root: Path) -> dict[str, set[str]]:
    conn = duckdb.connect(str(root / "warehouse.duckdb"), read_only=True)
    try:
        out: dict = defaultdict(set)
        for schema, table, column in conn.execute(
                "SELECT table_schema, table_name, column_name FROM information_schema.columns "
                "WHERE table_schema IN ('bronze', 'landing')").fetchall():
            out[f"{schema}.{table}"].add(column)
        return dict(out)
    finally:
        conn.close()


def test_the_webshop_shape(both):
    conn = duckdb.connect(str(both / "warehouse.duckdb"), read_only=True)
    try:
        for view, expected in library.WEBSHOP_V1.items():
            assert [r[:2] for r in conn.execute(f"DESCRIBE {view}").fetchall()] == expected, view
    finally:
        conn.close()


def test_every_ready_question_is_offered_with_both_sources(both):
    assert [pb.id for pb in library.eligible_playbooks(columns_of(both))] == list(library.playbooks())


@pytest.mark.parametrize("pb_id", list(library.playbooks()))
def test_ready_question_passes_every_check(both, pb_id):
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.plans.plan import PlanContext
    from havn.engine.wizard.plans.plan_check import check_plan
    from havn.engine.wizard.plans.reconcile import reconcile

    plan = library.plan_of(library.playbook(pb_id))
    source_tables = set(columns_of(both))
    context = PlanContext(project_dir=both, source_tables=source_tables, existing_models=set(), existing_metrics=set(),
                          playbook=True)
    assert check_plan(plan, context) == []
    build_once(both, pb_id)
    metrics, errors = load_metrics(both)
    assert not errors
    conn = duckdb.connect(str(both / "warehouse.duckdb"), read_only=True)
    try:
        checks = reconcile(conn, plan, metrics, seed=pb_id)
        shown = {d[0].lower() for d in conn.execute(plan["drill"]["sql"], {p: None for p in plan["drill"]["params"]}).description}
    finally:
        conn.close()
    status = {c["id"]: c["status"] for c in checks}
    assert set(status.values()) == {"pass"}, checks
    # Rows, the rows behind them, each control, and each further number.
    assert len(status) == 2 + len(plan["controls"]) + len(plan["answer"]["spec"]["metrics"]) - 1
    # Every column a person sees has a name in both languages.
    labels = plan["answer"].get("labels")
    if labels:
        seen = shown | {m.lower() for m in plan["answer"]["spec"]["metrics"]} | set(plan["answer"]["spec"]["dimensions"])
        for locale in ("nb", "en"):
            assert seen <= set(labels[locale]), locale


def build_once(root: Path, pb_id: str) -> dict:
    """The plan of a ready question, built unless another test has done it: they run in any order, in several processes."""
    plan = library.plan_of(library.playbook(pb_id))
    if not all((root / f["path"]).exists() for f in plan["files"]):
        apply_files(root, plan["files"], pb_id)
    return plan


def rechecked(root: Path, pb_id: str, change: str) -> dict:
    """The checks of a built ready question after ``change`` was made to what it built, by id."""
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.plans.reconcile import reconcile

    plan = build_once(root, pb_id)
    metrics, _ = load_metrics(root)
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    try:
        conn.execute("BEGIN")
        conn.execute(change)
        checks = reconcile(conn, plan, metrics, seed=pb_id, locale="en")
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    return {c["id"]: c for c in checks}


@pytest.mark.parametrize("pb_id,change,differs", [
    # Sales are wrong and the profit is right: only the margin can tell.
    ("gross_margin_per_month", "UPDATE gold.gross_margin_by_month SET sales = sales * 1.2", "metric_gross_margin_percent"),
    ("margin_per_product_group_month", "UPDATE gold.product_group_margin_by_month SET sales = sales * 1.2",
     "metric_product_group_margin_percent"),
    ("cost_growth", "UPDATE gold.cost_growth_by_account SET cost_year_before = cost_year_before * 1.2",
     "metric_cost_increase_percent"),
    ("overdue_per_customer", "UPDATE gold.overdue_by_customer SET days_overdue = days_overdue + 1", "metric_days_overdue"),
    ("overdue_per_customer", "UPDATE gold.overdue_by_customer SET overdue_31_60 = overdue_31_60 + 1", "metric_overdue_31_60"),
    ("outstanding_per_customer", "UPDATE gold.outstanding_by_customer SET overdue = overdue * 0.9", "metric_outstanding_overdue"),
    ("bank_balance_per_month", "UPDATE gold.bank_balance_by_month SET months_left = months_left + 1", "metric_months_left"),
])
def test_a_wrong_second_number_is_not_green(both, pb_id, change, differs):
    got = rechecked(both, pb_id, change)
    assert got[differs]["status"] != "pass", got[differs]
    assert "fail" in {c["status"] for c in got.values()}


def test_one_wrong_row_of_a_second_number_is_found(both):
    """The whole is right when one month has too much and another as much too little."""
    got = rechecked(both, "gross_margin_per_month",
                    "UPDATE gold.gross_margin_by_month SET sales = sales + CASE posting_month "
                    "WHEN (SELECT MAX(posting_month) FROM gold.gross_margin_by_month) THEN 300000 "
                    "WHEN (SELECT MIN(posting_month) FROM gold.gross_margin_by_month) THEN -300000 ELSE 0 END")
    # The total agrees with the ledger and the months do not, which the control says itself.
    assert got["control_ledger_sales"]["status"] == "warn"
    assert got["metric_gross_margin_percent"]["status"] == "fail"
    assert "the rows behind it give" in got["metric_gross_margin_percent"]["detail"]


def test_questions_wait_for_their_source(both):
    columns = columns_of(both)
    without_shop = {t: c for t, c in columns.items() if "shop_" not in t}
    assert {pb.id for pb in library.eligible_playbooks(without_shop)} == set(library.playbooks()) - {
        "margin_per_product_group_month"}
    assert library.eligible_playbooks({t: c for t, c in columns.items() if "shop_" in t}) == []
    # A provider without paid dates and opening balances cannot answer the two that need them.
    plain = {view: {c for c, _ in cols} for view, cols in library.ACCOUNTING_V1.items()}
    assert set(library.playbooks()) - {pb.id for pb in library.eligible_playbooks(plain)} == {
        "margin_per_product_group_month", "days_late_per_customer", "how_customers_pay", "bank_balance_per_month"}


def test_the_ages_of_the_overdue_bills_add_up_to_what_is_overdue(both):
    build_once(both, "overdue_per_customer")
    conn = duckdb.connect(str(both / "warehouse.duckdb"), read_only=True)
    try:
        (overdue, ages, oldest), = conn.execute(
            "SELECT SUM(overdue), SUM(overdue_1_30 + overdue_31_60 + overdue_61_90 + overdue_over_90), SUM(overdue_over_90) "
            "FROM gold.overdue_by_customer").fetchall()
    finally:
        conn.close()
    assert overdue == ages and overdue > oldest > 0
