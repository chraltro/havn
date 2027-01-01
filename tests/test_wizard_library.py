"""Sample company connector, the source library, accounting.v1 and the playbooks."""

from __future__ import annotations

import hashlib
import zipfile
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
import yaml

from havn.engine.wizard import library


@pytest.fixture(autouse=True)
def _end_month(monkeypatch):
    monkeypatch.setenv("HAVN_DEMO_END_MONTH", "2026-11")


def _scaffold(root: Path) -> Path:
    (root / "project.yml").write_text("name: demo\ndatabase:\n  path: warehouse.duckdb\n")
    for d in ("ingest", "transform/bronze", "transform/silver", "transform/gold", "metrics", "export"):
        (root / d).mkdir(parents=True, exist_ok=True)
    return root


def write_ingest(root: Path) -> Path:
    from havn.engine.connector import get_connector

    script = get_connector("demo_accounting").generate_script({}, [], "landing")
    path = root / "ingest" / "connector_sample.py"
    path.write_text(script, encoding="utf-8")
    return path


def test_the_dag_finds_the_tables_the_script_creates(tmp_path):
    from havn.connectors.demo_accounting import TABLES
    from havn.server.routes.dag import _scan_ingest_targets

    write_ingest(_scaffold(tmp_path))
    assert _scan_ingest_targets(tmp_path) == {f"landing.{t}": ["ingest/connector_sample.py"] for t in TABLES}


def run_ingest(root: Path) -> dict:
    from havn.engine.runner import run_script

    path = write_ingest(root)
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    try:
        result = run_script(conn, path, "ingest", force=True)
    finally:
        conn.close()
    assert result["status"] == "success", result.get("error")
    return result


def apply_files(root: Path, files: list[dict], title: str) -> list[str]:
    """Change set, verify, apply, transform the affected models: the wizard's path, minus the server."""
    from havn.engine.changesets import apply_change_set, create_change_set
    from havn.engine.changesets.service import verify_and_store
    from havn.engine.transform import run_transform

    proposals = [
        f for f in files
        if not ((root / f["path"]).is_file() and library.same_content((root / f["path"]).read_text(), f["content"]))
    ]
    cs = create_change_set(root, proposals, source="wizard", title=title)
    conn = duckdb.connect(str(root / "warehouse.duckdb"), read_only=True)
    try:
        cs = verify_and_store(root, cs.id, conn=conn)
    finally:
        conn.close()
    assert cs.report["ok"], [c for c in cs.report["checks"] if c["status"] == "fail"]
    apply_change_set(root, cs.id)
    affected = list(cs.report.get("affected_models") or [])
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    try:
        results = run_transform(conn, root / "transform", targets=affected, project_dir=root)
    finally:
        conn.close()
    failed = {k: v for k, v in (results or {}).items() if v not in ("built", "skipped", "success", "fresh")}
    assert not failed, failed
    return affected


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """A project with the sample company loaded and the accounting.v1 pack built."""
    import os

    os.environ["HAVN_DEMO_END_MONTH"] = "2026-11"
    root = _scaffold(tmp_path_factory.mktemp("demo"))
    run_ingest(root)
    apply_files(root, library.source("demo_accounting").pack_files, "Sample company")
    return root


def _table_hash(conn, name: str) -> str:
    rows = conn.execute(f"SELECT * FROM landing.{name} ORDER BY ALL").fetchall()
    return hashlib.sha256(repr(rows).encode()).hexdigest()


class TestConnector:
    def test_registered_without_params(self):
        from havn.engine.connector import get_connector

        c = get_connector("demo_accounting")
        assert c.display_name == "Sample company" and c.params == []
        assert c.test_connection({}) == {"success": True}
        assert [r.name for r in c.discover({})] == [
            "demo_customer", "demo_invoice", "demo_ledger_account", "demo_ledger_posting"]

    def test_script_loads_the_same_tables_twice(self, tmp_path):
        root = _scaffold(tmp_path)
        run_ingest(root)
        conn = duckdb.connect(str(root / "warehouse.duckdb"))
        first = {t: _table_hash(conn, t) for t in library.source("demo_accounting").default_tables}
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM landing.{t}").fetchone()[0] for t in first}
        invoices = counts["demo_invoice"]
        conn.close()
        run_ingest(root)
        conn = duckdb.connect(str(root / "warehouse.duckdb"))
        try:
            assert {t: _table_hash(conn, t) for t in first} == first
        finally:
            conn.close()
        assert counts["demo_customer"] == 40 and counts["demo_ledger_account"] == 28
        assert 1350 <= invoices <= 1650
        # Five postings for the sale and two for the payment, before anything else in the books.
        assert 6 * invoices <= counts["demo_ledger_posting"] <= 9 * invoices

    def test_data_rules(self, demo):
        conn = duckdb.connect(str(demo / "warehouse.duckdb"), read_only=True)
        q = lambda sql: conn.execute(sql).fetchall()  # noqa: E731
        try:
            (months,) = q("SELECT COUNT(DISTINCT date_trunc('month', invoice_date)) FROM landing.demo_invoice")[0]
            assert months == 24
            assert q("SELECT MAX(invoice_date) FROM landing.demo_invoice")[0][0].isoformat() <= "2026-11-30"
            # Ledger revenue equals invoiced revenue to the øre.
            ledger = q("SELECT -SUM(amount) FROM landing.demo_ledger_posting WHERE account_number BETWEEN 3000 AND 3999")[0][0]
            invoiced = q("SELECT SUM(amount_excl_vat) FROM landing.demo_invoice")[0][0]
            assert ledger == invoiced
            # VAT is 25 percent rounded per invoice; credit notes are negative.
            assert q("SELECT COUNT(*) FROM landing.demo_invoice WHERE amount_incl_vat - amount_excl_vat "
                     "<> ROUND(amount_excl_vat * 0.25, 2)")[0][0] == 0
            share, neg = q("SELECT AVG(is_credit_note::INT), BOOL_AND(amount_excl_vat < 0) FILTER (WHERE is_credit_note) "
                           "FROM landing.demo_invoice")[0]
            assert 0.015 <= share <= 0.045 and neg
            # Three inactive customers, quiet for the last 12 months.
            assert q("SELECT COUNT(*) FROM landing.demo_customer WHERE is_inactive")[0][0] == 3
            assert q("SELECT COUNT(*) FROM landing.demo_invoice i JOIN landing.demo_customer c ON c.id = i.customer_id "
                     "WHERE c.is_inactive AND i.invoice_date >= DATE '2025-12-01'")[0][0] == 0
            # Skewed: the top 5 customers carry more than half the revenue.
            top = q("SELECT SUM(s) FROM (SELECT SUM(amount_excl_vat) s FROM landing.demo_invoice "
                    "GROUP BY customer_id ORDER BY s DESC LIMIT 5)")[0][0]
            assert top > invoiced / 2
            # Comments on about 40 percent, and they name the contact person.
            filled = q("SELECT AVG((comment IS NOT NULL)::INT) FROM landing.demo_invoice")[0][0]
            assert 0.3 <= filled <= 0.5
            assert q("SELECT BOOL_AND(i.comment LIKE '%' || c.contact_person || '%') FROM landing.demo_invoice i "
                     "JOIN landing.demo_customer c ON c.id = i.customer_id WHERE i.comment IS NOT NULL "
                     "AND NOT i.is_credit_note")[0][0]
            # Postings outside invoices never touch class 3.
            assert q("SELECT COUNT(*) FROM landing.demo_ledger_posting WHERE customer_id IS NULL "
                     "AND account_number BETWEEN 3000 AND 3999")[0][0] == 0
            assert q("SELECT SUM(amount) FROM landing.demo_ledger_posting")[0][0] == 0
            # Outstanding: about half of the last two months, a little before that.
            recent, older = q("SELECT AVG((amount_outstanding <> 0)::INT) FILTER (WHERE invoice_date >= DATE '2026-10-01' "
                              "AND NOT is_credit_note), AVG((amount_outstanding <> 0)::INT) FILTER "
                              "(WHERE invoice_date < DATE '2026-10-01') FROM landing.demo_invoice")[0]
            assert 0.35 <= recent <= 0.65 and older <= 0.05
            assert q("SELECT COUNT(*) FROM landing.demo_customer WHERE email NOT LIKE '%@example.com'")[0][0] == 0
        finally:
            conn.close()

    def test_org_numbers_fail_the_control_digit(self, demo):
        conn = duckdb.connect(str(demo / "warehouse.duckdb"), read_only=True)
        numbers = [r[0] for r in conn.execute("SELECT organization_number FROM landing.demo_customer").fetchall()]
        conn.close()
        weights = [3, 2, 7, 6, 5, 4, 3, 2]
        for n in numbers:
            assert len(n) == 9 and n.isdigit()
            rest = sum(int(d) * w for d, w in zip(n[:8], weights)) % 11
            control = 0 if rest == 0 else 11 - rest
            assert control == 10 or int(n[8]) != control, n

    def test_detectors(self, demo):
        from havn.engine.ai.gate import detect_columns

        conn = duckdb.connect(str(demo / "warehouse.duckdb"), read_only=True)
        try:
            customer = detect_columns(conn, "landing", "demo_customer")
            invoice = detect_columns(conn, "landing", "demo_invoice")
        finally:
            conn.close()
        flagged = {c["column"] for c in customer + invoice if c["reason"]}
        # A customer's name can be a person's (a private customer, or a sole
        # proprietorship named after its owner), so it is hidden by default.
        assert {"name", "contact_person", "email", "phone", "postal_address", "comment"} <= flagged
        assert not ({"organization_number", "city"} & flagged)


class TestPack:
    def test_accounting_v1_shape(self, demo):
        conn = duckdb.connect(str(demo / "warehouse.duckdb"), read_only=True)
        try:
            for view, expected in library.ACCOUNTING_V1.items():
                schema, table = view.split(".")
                got = conn.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_schema = ? AND table_name = ? ORDER BY ordinal_position", [schema, table]
                ).fetchall()
                assert got == expected + library.OPTIONAL.get(view, []), view
                kind = conn.execute("SELECT table_type FROM information_schema.tables WHERE table_schema = ? "
                                    "AND table_name = ?", [schema, table]).fetchone()[0]
                assert kind == "VIEW"
        finally:
            conn.close()

    def test_every_builtin_pack_covers_its_shape(self):
        for src in library.sources().values():
            if src.provides is None:
                continue
            shape = library.PROVIDES[src.provides]
            paths = {f["path"] for f in src.pack_files}
            for view, cols in shape.items():
                assert f"transform/bronze/{view.split('.')[1]}.sql" in paths
                optional = {c for c, _ in library.OPTIONAL.get(view, [])}
                assert {c for c, _ in cols} <= set(src.pack_visibility[view]) <= {c for c, _ in cols} | optional

    def test_pack_visibility_follows_landing(self):
        src = library.source("demo_accounting")
        landing = {"landing.demo_customer": {"id": True, "name": True, "email": False, "city": True}}
        vis = library.pack_visibility(src, landing)
        assert vis["bronze.acc_customer"]["customer_name"] is True
        assert vis["bronze.acc_customer"]["email"] is False
        assert vis["bronze.acc_customer"]["phone"] is False
        assert vis["bronze.acc_invoice"]["amount_ex_vat"] is False


    def test_a_pack_file_replaces_only_what_havn_wrote(self):
        entry = next(f for f in library.source("demo_accounting").pack_files if f["path"].endswith("acc_invoice.sql"))
        # The file 0.5.0 wrote: the same, without the paid date and the trimmed invoice number.
        text = entry["content"].replace("            CAST", "    CAST")
        old = "".join(ln for ln in text.splitlines(keepends=True) if "paid_date" not in ln and "last_payment_date" not in ln)
        old = old.replace("AS amount_outstanding,\n", "AS amount_outstanding\n")
        old = old.replace("NULLIF(trim(CAST(invoice_number AS VARCHAR)), '')", "CAST(invoice_number AS VARCHAR)")
        assert library.may_replace(entry, old) and library.may_replace(entry, old.replace("\n", "\r\n"))
        assert not library.may_replace(entry, old + "-- mine\n")
        assert not library.may_replace({"path": "x", "content": ""}, old)


class TestPlaybooks:
    def test_playbooks_load_in_the_order_an_owner_asks(self):
        assert list(library.playbooks()) == [
            "income_statement", "revenue_per_month", "gross_margin_per_month", "bank_balance_per_month", "overdue_per_customer", "cost_growth",
            "revenue_per_customer_month", "margin_per_product_group_month", "outstanding_per_customer",
            "days_late_per_customer", "how_customers_pay"]
        for pb in library.playbooks().values():
            assert pb.plan["title"]["nb"] and pb.plan["title"]["en"]
            assert pb.examples["nb"] and pb.examples["en"]
            assert any(c["strict"] for c in pb.plan["controls"])
            assert all(c["strict"] or c["means"]["nb"] and c["means"]["en"] for c in pb.plan["controls"]), "it says what the difference is"

    @pytest.mark.parametrize("pb_id", ["revenue_per_customer_month", "revenue_per_month", "outstanding_per_customer"])
    def test_builds_and_the_control_matches(self, demo, pb_id):
        from havn.engine.ai.spec import QuerySpec, compile_spec
        from havn.engine.semantic import compile_metric, load_metrics

        plan = library.plan_of(library.playbook(pb_id))
        apply_files(demo, plan["files"], plan["title"]["en"])
        metrics, errors = load_metrics(demo)
        assert not errors
        spec = QuerySpec.from_dict(plan["answer"]["spec"])
        conn = duckdb.connect(str(demo / "warehouse.duckdb"), read_only=True)
        try:
            rows = conn.execute(compile_spec(spec, metrics)).fetchall()
            assert rows
            for control in plan["controls"]:
                (total,) = conn.execute(compile_metric(metrics[control.get("metric") or spec.metrics[0]])).fetchone()
                (value,) = conn.execute(control["sql"]).fetchone()
                assert Decimal(str(value)) == Decimal(str(total)), control["id"]
        finally:
            conn.close()

    def test_playbooks_share_no_name_unless_the_file_is_the_same(self):
        seen: dict[str, str] = {}
        for pb in library.playbooks().values():
            for f in pb.plan["files"]:
                assert library.same_content(seen.setdefault(f["path"], f["content"]), f["content"]), f["path"]
        metrics = [m["name"] for path, text in seen.items() if path.startswith("metrics/")
                   for m in yaml.safe_load(text)["metrics"]]
        assert len(metrics) == len(set(metrics))

    def test_shared_silver_file_is_identical(self):
        a = {f["path"]: f["content"] for f in library.playbook("revenue_per_customer_month").plan["files"]}
        b = {f["path"]: f["content"] for f in library.playbook("revenue_per_month").plan["files"]}
        assert library.same_content(a["transform/silver/sales_invoices.sql"], b["transform/silver/sales_invoices.sql"])
        assert library.same_content("a\r\nb\n", "a\nb\n") and not library.same_content("a\n", "a \n")

    def test_eligibility(self):
        columns = {view: {c for c, _ in cols} for view, cols in library.ACCOUNTING_V1.items()}
        full = {pb.id for pb in library.eligible_playbooks(columns)}
        assert {"revenue_per_month", "gross_margin_per_month", "overdue_per_customer", "outstanding_per_customer"} <= full
        columns["bronze.acc_invoice"].discard("amount_outstanding")
        assert full - {pb.id for pb in library.eligible_playbooks(columns)} == {"overdue_per_customer", "outstanding_per_customer"}
        del columns["bronze.acc_ledger_posting"]
        assert library.eligible_playbooks(columns) == []

    def test_router_description(self):
        desc = library.describe_for_router([library.playbook("revenue_per_month")], "nb")
        assert desc[0]["id"] == "revenue_per_month" and desc[0]["title"] == "Omsetning per måned"
        assert "Omsetning per måned" in desc[0]["description"]


def test_library_ships_in_the_wheel(tmp_path):
    builders = pytest.importorskip("hatchling.builders.wheel")
    root = Path(__file__).resolve().parents[1]
    if not (root / "frontend" / "dist").is_dir():
        pytest.skip("the wheel build includes frontend/dist; run npm run build first")
    builder = builders.WheelBuilder(str(root))
    (wheel,) = list(builder.build(directory=str(tmp_path), versions=["standard"]))
    names = set(zipfile.ZipFile(wheel).namelist())
    for kind in ("sources", "playbooks"):
        folder = root / "src/havn/engine/wizard/library" / kind
        for f in folder.glob("*.yml"):
            assert f"havn/engine/wizard/library/{kind}/{f.name}" in names
            yaml.safe_load(f.read_text())
