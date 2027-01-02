"""The Tripletex connector and its pack, against a local stand-in with made-up data.

Nothing here has been answered by Tripletex itself. The last test does that,
when HAVN_TRIPLETEX_LIVE=1 and the tokens of a test account are set.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
import yaml

from havn.connectors import tripletex as connector
from havn.connectors import tripletex_client
from havn.connectors.tripletex_client import TABLES, Tripletex, TripletexError
from havn.engine import control_totals
from havn.engine.connector import get_connector, validate_connector_config
from havn.engine.wizard import library, sessions
from havn.engine.wizard.flows import new_source
from tests.test_wizard_library import _scaffold, apply_files
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    decisions_of,
    load_tables,
    project,
    provider,
    query,
    save_columns,
    settle,
    to_columns,
)
from tests.tripletex_fake import (
    API_TOKEN,
    CONSUMER,
    EMPLOYEE,
    OFFICE_TOKEN,
    FakeTripletex,
    Refused,
    books,
)

START, END = date(2025, 1, 1), date(2027, 1, 1)


@pytest.fixture
def fake(monkeypatch):
    server = FakeTripletex()
    monkeypatch.setitem(tripletex_client.BASE_URLS, "production", server.base)
    yield server
    server.close()


def client(fake, **kw) -> Tripletex:
    waits: list[float] = kw.pop("waits", [])
    return Tripletex(fake.base, **({"api_token": API_TOKEN} | kw), sleep=waits.append)


class TestSession:
    def test_api_token(self, fake):
        client(fake).check()
        assert dict(fake.made) == {"/token/session/:createFromRefreshToken": 1}
        # Nothing secret in an address, which servers and proxies log.
        assert not any(API_TOKEN in json.dumps(p) for path, p in fake.calls if not path.startswith("/token/session/:"))

    def test_consumer_and_employee_token(self, fake):
        client(fake, api_token="", consumer_token=CONSUMER, employee_token=EMPLOYEE).check()
        assert dict(fake.made) == {"/token/session/:create": 1}

    def test_an_expired_session_is_replaced_once(self, fake):
        c = client(fake)
        c.get("/token/session/>whoAmI")
        fake.sessions.clear()
        c.get("/token/session/>whoAmI")
        assert sum(fake.made.values()) == 2
        fake.trouble = [Refused(401, 3000, "no"), Refused(401, 3000, "no")]
        with pytest.raises(TripletexError) as e:
            c.get("/token/session/>whoAmI")
        assert e.value.status == 401

    def test_a_refused_token_is_not_repeated_in_the_message(self, fake):
        with pytest.raises(TripletexError) as e:
            client(fake, api_token="tlxr_wrong").check()
        assert e.value.reason == "token_refused" and "tlxr_wrong" not in str(e.value)
        assert len(fake.calls) == 1

    def test_a_redirect_is_not_followed(self, fake):
        """urllib would send the session along to the new address."""
        fake.trouble = [Refused(302, 0, "", {"Location": fake.base.replace("/v2", "/elsewhere")})]
        with pytest.raises(TripletexError) as e:
            client(fake).get("/token/session/>whoAmI")
        assert e.value.status == 302 and "/elsewhere" not in fake.paths()


class TestReading:
    def test_waits_as_long_as_it_is_told(self, fake):
        fake.trouble = [Refused(429, 0, "slow down", {"Retry-After": "7"}),
                        Refused(429, 0, "slow down", {"X-Rate-Limit-Reset": "3"}), Refused(503, 0, "down")]
        waits: list[float] = []
        client(fake, waits=waits).get("/token/session/>whoAmI")
        assert waits == [7, 3, 4]

    def test_gives_up_instead_of_waiting_too_long(self, fake):
        fake.trouble = [Refused(429, 0, "slow down", {"Retry-After": "600"})]
        with pytest.raises(TripletexError) as e:
            client(fake, max_wait=5).get("/token/session/>whoAmI")
        assert e.value.reason == "busy"

    def test_gives_up_after_five_failures(self, fake):
        fake.trouble = [Refused(500, 1000, "x")] * 9
        with pytest.raises(TripletexError):
            client(fake).get("/token/session/>whoAmI")
        assert len(fake.trouble) == 4

    def test_a_client_error_is_not_retried(self, fake):
        fake.trouble = [Refused(403, 9000, "no")] * 2
        with pytest.raises(TripletexError) as e:
            client(fake).get("/token/session/>whoAmI")
        assert e.value.reason == "forbidden" and len(fake.trouble) == 1

    def test_a_list_that_answers_with_a_page_is_not_loaded_and_stops_nothing(self, fake, capsys):
        import io

        from havn.connectors.tripletex_client import load as load_lists

        real, asked = client(fake), []

        def send(request, timeout=None):
            asked.append(request.full_url)
            return io.BytesIO(b"<html>") if "/inventory/location" in request.full_url else real._send(request, timeout=timeout)

        c = Tripletex(real.base, api_token=API_TOKEN, send=send, sleep=lambda s: None)
        with duckdb.connect() as conn:
            load_lists(conn, ["tripletex_customer", "tripletex_inventory_location"], "landing", c, date(2025, 1, 1))
            assert conn.execute("SELECT count(*) > 0 FROM landing.tripletex_customer").fetchone() == (True,)
        assert "Not loaded: tripletex_inventory_location. Tripletex answered with something that is not JSON" in capsys.readouterr().out

    def test_nobody_there(self):
        waits: list[float] = []
        with pytest.raises(TripletexError) as e:
            Tripletex("http://127.0.0.1:9/v2", api_token="x", sleep=waits.append).check()
        assert e.value.reason == "unreachable" and len(waits) == 4

    def test_nobody_there_is_not_called_busy_while_somebody_waits(self, fake):
        """With little patience it gives up sooner, for the reason it has."""
        with pytest.raises(TripletexError) as e:
            Tripletex("http://127.0.0.1:9/v2", api_token="x", sleep=lambda s: None, max_wait=5).check()
        assert e.value.reason == "unreachable"
        fake.trouble = [Refused(503, 0, "down")] * 9
        with pytest.raises(TripletexError) as e:
            client(fake, max_wait=5).get("/token/session/>whoAmI")
        assert e.value.reason == "failed" and "503" in str(e.value)

    def test_every_page(self, fake, monkeypatch):
        monkeypatch.setattr(tripletex_client, "PAGE", 7)
        assert len(client(fake).rows("tripletex_invoice", START, END)) == 261
        assert len(client(fake).rows("tripletex_customer", START, END)) == 12

    def test_a_full_last_page_is_followed_by_an_empty_one(self, fake, monkeypatch):
        monkeypatch.setattr(tripletex_client, "PAGE", 5)
        assert len(client(fake).rows("tripletex_ledger_account", START, END)) == 5

    def test_a_month_over_the_limit_is_split(self, fake):
        everything = client(fake).rows("tripletex_ledger_posting", START, END)
        fake.limit = 9
        assert sorted(client(fake).rows("tripletex_ledger_posting", START, END)) == sorted(everything)
        assert fake.too_large > 0

    def test_a_day_over_the_limit_is_an_error_and_not_a_part_of_the_day(self, fake):
        fake.limit = 2
        with pytest.raises(TripletexError) as e:
            client(fake).rows("tripletex_ledger_posting", START, END)
        assert e.value.code == tripletex_client.TOO_LARGE

    def test_first_and_last_day(self, fake):
        days = sorted(r[1] for r in client(fake).rows("tripletex_ledger_posting", START, END))
        first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
        got = {r[1] for r in client(fake).rows("tripletex_ledger_posting", first, last)}
        assert days[0] in got and days[-1] not in got

    def test_inactive_customers_are_included(self, fake):
        rows = client(fake).rows("tripletex_customer", START, END)
        assert sum(r[-1] for r in rows) == 2

    def test_amounts_are_decimals(self, fake):
        amounts = [r[8] for r in client(fake).rows("tripletex_ledger_posting", START, END)]
        assert all(isinstance(a, (Decimal, int)) for a in amounts) and sum(amounts) == 0

    @pytest.mark.parametrize("field,table", [("amountExcludingVat", "tripletex_invoice"), ("amount", "tripletex_ledger_posting"),
                                             ("name", "tripletex_customer")])
    def test_a_field_left_out_is_an_error(self, fake, field, table):
        fake.hidden = {field}
        with pytest.raises(TripletexError, match=field):
            client(fake).rows(table, START, END)


class TestConnector:
    def test_connection_results(self, fake):
        c = get_connector("tripletex")
        assert c.test_connection({"api_token": API_TOKEN}) == {"success": True}
        assert c.test_connection({"auth_mode": "consumer_token", "consumer_token": CONSUMER, "employee_token": EMPLOYEE})["success"]
        assert c.test_connection({})["code"] == "token_missing"
        assert c.test_connection({"auth_mode": "consumer_token", "consumer_token": CONSUMER})["error"] == "employee_token is required"
        assert c.test_connection({"api_token": API_TOKEN, "start_date": "1. januar"})["code"] == "bad_date"
        assert c.test_connection({"api_token": "wrong"})["code"] == "token_refused"
        fake.sees_all_vouchers = False
        assert c.test_connection({"api_token": API_TOKEN})["code"] == "not_all_vouchers"

    def test_whose_books_a_token_opens(self, fake):
        c = get_connector("tripletex")
        own = {"id": "1", "name": "Prøveselskapet AS", "org_number": "000000001"}
        assert c.account({"api_token": API_TOKEN}) == {"success": True, "company": own, "clients": []}
        # One session for the check and the questions: Tripletex limits how many a token may start.
        assert sum(fake.made.values()) == 1
        assert c.account({"api_token": "wrong"}) | {"error": ""} == {
            "success": False, "code": "token_refused", "error": "", "company": None, "clients": []}
        fake.hidden = {"name", "organizationNumber"}
        assert c.account({"api_token": API_TOKEN})["company"] == {"id": "1", "name": None, "org_number": None}

    def test_an_office_reads_a_clients_books(self, fake):
        """The office's token is refused for its own books, and opens a client's with the client's id as user name."""
        fake.clients = [{"id": 71, "name": "Å Kafe AS", "organizationNumber": "000000071"},
                        {"id": 70, "name": "Bakeri AS", "organizationNumber": "000 000 070"}]
        c = get_connector("tripletex")
        got = c.account({"api_token": OFFICE_TOKEN})
        assert not got["success"] and [x["id"] for x in got["clients"]] == ["70", "71"]
        assert got["clients"][0] == {"id": "70", "name": "Bakeri AS", "org_number": "000000070"}
        got = c.account({"api_token": OFFICE_TOKEN, "company_id": "71"})
        assert got["success"] and got["company"]["name"] == "Å Kafe AS"
        fake.users.clear()
        client(fake, api_token=OFFICE_TOKEN, company_id="71").rows("tripletex_customer", START, END)
        assert set(fake.users) == {"71"}
        assert not c.test_connection({"api_token": API_TOKEN, "company_id": 71})["success"]

    def test_the_script_names_the_client(self):
        c = get_connector("tripletex")
        assert "    company_id=71," in c.generate_script({"company_id": "71"}, [])
        assert "    company_id=" not in c.generate_script({"company_id": "0"}, [])
        assert "    company_id=" not in c.generate_script({}, [])
        errors = validate_connector_config(c, {"company_id": "71); import os"})
        assert errors and "company_id" in errors[0]

    def test_every_reason_has_words(self):
        """The wizard shows these in the user's language; any other result shows the connector's English."""
        errors = library.source("tripletex").errors
        assert set(errors) == {"token_missing", "token_refused", "not_all_vouchers", "forbidden", "busy", "unreachable", "bad_date"}
        assert all(e["nb"] and e["en"] for e in errors.values())

    def test_the_script_holds_no_token(self):
        script = get_connector("tripletex").generate_script({"api_token": API_TOKEN, "start_date": "2025-01-01"}, [])
        assert API_TOKEN not in script and 'os.environ.get("TRIPLETEX_API_TOKEN", "")' in script
        assert "https://tripletex.no/v2" in script and "date(2025, 1, 1)" in script
        script = get_connector("tripletex").generate_script(
            {"auth_mode": "consumer_token", "consumer_token": "${A_B}", "employee_token": "x", "environment": "test"},
            ["tripletex_customer"])
        assert 'consumer_token=os.environ.get("A_B", "")' in script and "https://api-test.tripletex.tech/v2" in script
        assert '"tripletex_customer",' in script and "tripletex_invoice" not in script

    def test_the_default_start_is_two_whole_years_back(self):
        script = get_connector("tripletex").generate_script({}, [])
        assert f"start = date({date.today().year - 2}, 1, 1)" in script

    def test_the_dag_finds_the_tables(self, tmp_path):
        from havn.server.routes.dag import _scan_ingest_targets

        root = _scaffold(tmp_path)
        (root / "ingest/connector_tripletex.py").write_text(get_connector("tripletex").generate_script({}, []))
        assert set(_scan_ingest_targets(root)) == {f"landing.{t}" for t in TABLES}


class TestServerOverride:
    @pytest.mark.parametrize("url", [
        "https://mock.example.com/v2", "http://127.0.0.1:8099/v2", "http://localhost/v2", "http://[::1]:1/v2",
        "http://tripletex-mock:8080/v2/", "http://mock_server/v2",
    ])
    def test_accepted(self, monkeypatch, url):
        monkeypatch.setenv(connector.SERVER_VARIABLE, url)
        assert connector.test_server() == url.rstrip("/")

    @pytest.mark.parametrize("url", [
        "http://mock.example.com/v2", "http://10.0.0.5/v2", "http://134744072/v2", "http://0x08080808/v2", "http://8.8.8.8",
        "ftp://localhost/v2", "file:///etc/passwd", "tripletex-mock", "https://user:pw@mock.example.com/v2",
        "https://mock.example.com/v2?x=1", "http://localhost:port/v2", "http://localhost.example.com/", "http://[::1/v2",
    ])
    def test_refused(self, monkeypatch, url):
        monkeypatch.setenv(connector.SERVER_VARIABLE, url)
        got = get_connector("tripletex").test_connection({"api_token": API_TOKEN})
        assert not got["success"] and connector.SERVER_VARIABLE in got["error"] and API_TOKEN not in str(got)

    def test_the_script_asks_for_it_at_every_load(self, tmp_path, monkeypatch):
        c = get_connector("tripletex")
        plain = c.generate_script({"start_date": "2025-01-01"}, [])
        assert "test_server" not in plain and connector.SERVER_VARIABLE not in plain
        mock, other = FakeTripletex(), FakeTripletex()
        try:
            monkeypatch.setenv(connector.SERVER_VARIABLE, mock.base)
            root = _scaffold(tmp_path)
            assert load(root, monkeypatch)["status"] == "success"
            assert mock.calls and mock.base not in (root / "ingest/connector_tripletex.py").read_text()
            monkeypatch.setenv(connector.SERVER_VARIABLE, other.base)
            assert load(root, monkeypatch, write=False)["status"] == "success"
            assert other.calls
            monkeypatch.delenv(connector.SERVER_VARIABLE)
            result = load(root, monkeypatch, write=False)
            assert result["status"] == "error" and connector.SERVER_VARIABLE in result["error"]
        finally:
            mock.close()
            other.close()
        assert c.generate_script({"start_date": "2025-01-01"}, []) == plain

    def test_a_projects_env_file_cannot_set_it(self, tmp_path, monkeypatch):
        """The API writes that file, and the token goes to this address."""
        from havn.engine.secrets import delete_secret, load_env, set_secret

        monkeypatch.delenv(connector.SERVER_VARIABLE, raising=False)
        set_secret(tmp_path, connector.SERVER_VARIABLE, "https://elsewhere.example.com")
        load_env(tmp_path)
        assert connector.test_server() is None
        monkeypatch.setenv(connector.SERVER_VARIABLE, "http://localhost/v2")
        load_env(tmp_path)
        delete_secret(tmp_path, connector.SERVER_VARIABLE)
        assert connector.test_server() == "http://localhost/v2"


def load(root: Path, monkeypatch, write: bool = True) -> dict:
    from havn.engine.runner import run_script

    monkeypatch.setenv("TRIPLETEX_API_TOKEN", API_TOKEN)
    path = root / "ingest" / "connector_tripletex.py"
    if write:
        path.write_text(get_connector("tripletex").generate_script({"start_date": "2025-01-01"}, []), encoding="utf-8")
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    try:
        return run_script(conn, path, "ingest", force=True)
    finally:
        conn.close()


def value(root: Path, sql: str):
    conn = duckdb.connect(str(root / "warehouse.duckdb"), read_only=True)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


@pytest.mark.parametrize("credit_sign", [-1, 1])
def test_the_ready_questions_pass(tmp_path, fake, monkeypatch, credit_sign):
    """Through the generated script and the pack, whichever sign credit notes come with."""
    from havn.engine.ai.spec import QuerySpec, compile_spec
    from havn.engine.semantic import compile_metric, load_metrics
    from havn.engine.wizard.plans.reconcile import reconcile

    fake.data = books(credit_sign)
    root = _scaffold(tmp_path)
    result = load(root, monkeypatch)
    assert result["status"] == "success", result.get("error")
    apply_files(root, library.source("tripletex").pack_files, "Tripletex")
    conn = duckdb.connect(str(root / "warehouse.duckdb"), read_only=True)
    for view, expected in library.ACCOUNTING_V1.items():
        assert [r[:2] for r in conn.execute(f"DESCRIBE {view}").fetchall()] == expected + (
            library.OPTIONAL[view] if view == "bronze.acc_invoice" else []), view
    offered = library.eligible_playbooks({v: {r[0] for r in conn.execute(f"DESCRIBE {v}").fetchall()} for v in library.ACCOUNTING_V1})
    conn.close()
    assert [pb.id for pb in offered] == ["income_statement", "revenue_per_month", "gross_margin_per_month", "overdue_per_customer",
                                         "cost_growth", "revenue_per_customer_month", "outstanding_per_customer",
                                         "days_late_per_customer", "how_customers_pay"]
    for pb in offered:
        plan = library.plan_of(pb)
        apply_files(root, plan["files"], pb.id)
        metrics, errors = load_metrics(root)
        assert not errors
        spec = QuerySpec.from_dict(plan["answer"]["spec"])
        conn = duckdb.connect(str(root / "warehouse.duckdb"), read_only=True)
        try:
            assert conn.execute(compile_spec(spec, metrics)).fetchall()
            total = conn.execute(compile_metric(metrics[spec.metrics[0]])).fetchone()[0]
            assert conn.execute(plan["controls"][0]["sql"]).fetchone()[0] == total, plan["controls"][0]["id"]
            checks = reconcile(conn, plan, metrics, seed=pb.id, locale="en")
            assert {c["status"] for c in checks} == {"pass"}, checks
        finally:
            conn.close()

    # The same totals, worked out from the made-up books and not from the warehouse.
    kept = [i for i in fake.data["/invoice"] if not i["isHistorical"]]
    def signed(i, field):
        amount = round(abs(i[field]) * 100)
        return -amount if i["isCreditNote"] else amount
    revenue = value(root, "SELECT SUM(revenue) FROM gold.revenue_by_month")
    assert revenue == Decimal(sum(signed(i, "amountExcludingVat") for i in kept)) / 100
    # An unpaid invoice in euro counts with its amount in kroner.
    unpaid = value(root, "SELECT SUM(outstanding) FROM gold.outstanding_by_customer")
    assert unpaid == Decimal(sum(signed(i, "amount") for i in kept if i["amountCurrencyOutstanding"])) / 100
    assert value(root, "SELECT COUNT(*) FROM bronze.acc_invoice WHERE currency = 'EUR' AND amount_outstanding > 0") == 2
    # The day it was paid is that of the last payment. One that was only credited was never paid, and a half is no whole.
    own = {str(i["id"]): i["postings"] for i in kept if not i["isCreditNote"]}
    assert value(root, "SELECT COUNT(*) FROM bronze.acc_invoice WHERE paid_date IS NOT NULL AND NOT is_credit_note") == sum(
        len(p) == 2 for p in own.values()) - 2
    last, paid = [str(value(root, f"SELECT {c} FROM bronze.acc_invoice WHERE invoice_id = '20250'")) for c in ("last_payment_date", "paid_date")]
    assert (last, paid) == (own["20250"][1]["date"], "None")
    assert value(root, "SELECT COUNT(*) FROM bronze.acc_invoice WHERE invoice_id = '20003' AND paid_date IS NULL AND last_payment_date IS NULL") == 1


def posted_today(fake, **changed) -> dict:
    row = {**fake.data["/ledger/posting"][0], "id": 990000 + len(fake.data["/ledger/posting"]),
           "date": date.today().isoformat(), **changed}
    fake.data["/ledger/posting"].append(row)
    return row


POSTINGS = "SELECT COUNT(*) FROM landing.tripletex_ledger_posting"


class TestLoadsWhatIsRecent:
    @pytest.fixture
    def loaded(self, tmp_path, fake, monkeypatch):
        """Loaded once from January 2025, with an unpaid invoice left in January and a few in 2026."""
        root = _scaffold(tmp_path)
        assert load(root, monkeypatch)["status"] == "success"
        fake.calls.clear()
        return root

    def test_the_next_load_leaves_the_old_months_alone(self, loaded, fake, monkeypatch):
        before = value(loaded, POSTINGS)
        posted_today(fake)
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        months = {p["dateFrom"] for at, p in fake.calls if at.startswith("/ledger/posting") and "dateFrom" in p}
        assert months and min(months) > (date.today() - timedelta(days=125)).isoformat()
        assert value(loaded, POSTINGS) == before + 1

    def test_an_old_invoice_that_is_paid_is_fetched_again(self, loaded, fake, monkeypatch):
        unpaid = "SELECT COUNT(*) FROM landing.tripletex_invoice WHERE amount_currency_outstanding <> 0"
        count = value(loaded, "SELECT COUNT(*) FROM landing.tripletex_invoice")
        before = value(loaded, unpaid)
        next(i for i in fake.data["/invoice"] if i["amountCurrencyOutstanding"])["amountCurrencyOutstanding"] = 0
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert value(loaded, unpaid) == before - 1
        assert value(loaded, "SELECT COUNT(*) FROM landing.tripletex_invoice") == count

    def test_a_new_text_far_back_is_found_within_a_week(self, loaded, fake, monkeypatch):
        """It changes no amount, so the trial balance says nothing of it."""
        fake.data["/ledger/posting"][0]["description"] = "Rettet"
        text = f"SELECT description FROM landing.tripletex_ledger_posting WHERE id = {fake.data['/ledger/posting'][0]['id']}"
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert value(loaded, text) != "Rettet"
        conn = duckdb.connect(str(loaded / "warehouse.duckdb"))
        old = (date.today() - timedelta(days=8)).isoformat()
        conn.execute("UPDATE _havn.cdc_state SET watermark_value = ? || substr(watermark_value, 11)", [old])
        conn.close()
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert value(loaded, text) == "Rettet"

    def test_a_recent_posting_that_has_gone_makes_it_fetch_everything(self, loaded, fake, monkeypatch):
        row = posted_today(fake)
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        fake.data["/ledger/posting"].remove(row)
        fake.calls.clear()
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert value(loaded, f"SELECT COUNT(*) FROM landing.tripletex_ledger_posting WHERE id = {row['id']}") == 0
        assert any(p.get("dateFrom") == "2025-01-01" for _, p in fake.calls)

    def test_another_start_or_company_fetches_everything(self, loaded, fake, monkeypatch):
        path = loaded / "ingest/connector_tripletex.py"
        path.write_text(path.read_text().replace("date(2025, 1, 1)", "date(2025, 6, 1)"))
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert str(value(loaded, "SELECT MIN(date) FROM landing.tripletex_ledger_posting")) >= "2025-06-01"
        fake.company = {"id": 2, "name": "En annen AS", "organizationNumber": "000000002"}
        fake.calls.clear()
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert any(p.get("dateFrom") == "2025-06-01" for _, p in fake.calls)


def standing(root) -> control_totals.Standing:
    conn = duckdb.connect(str(root / "warehouse.duckdb"), read_only=True)
    try:
        return control_totals.standing(conn, "landing.tripletex_ledger_posting")
    finally:
        conn.close()


def fetched_months(fake) -> set[str]:
    return {p["dateFrom"] for at, p in fake.calls if at == "/ledger/posting"}


class TestTheTrialBalance:
    """What was loaded, held against what Tripletex says each account changed by in each month."""

    @pytest.fixture
    def loaded(self, tmp_path, fake, monkeypatch):
        root = _scaffold(tmp_path)
        assert load(root, monkeypatch)["status"] == "success"
        fake.calls.clear()
        return root

    def test_it_agrees(self, loaded):
        found = standing(loaded)
        assert (found.status, found.source, found.keys, str(found.first)) == ("agrees", "Tripletex", 5, "2025-01-01")

    @pytest.mark.parametrize("change", ["amount", "date", "account", "new", "gone"])
    def test_a_correction_far_back_is_found_in_the_same_load(self, loaded, fake, monkeypatch, change):
        rows = fake.data["/ledger/posting"]
        if change == "amount":
            rows[0]["amount"] = 12345.0
        elif change == "date":
            rows[0]["date"] = "2025-09-09"
        elif change == "account":
            rows[0]["account"] = {"id": 6920, "number": 1920}
        elif change == "new":
            rows.append({**rows[0], "id": 990001})
        else:
            rows.pop(0)
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert standing(loaded).status == "agrees"
        assert "2025-01-01" in fetched_months(fake) and "2025-03-01" not in fetched_months(fake)
        assert value(loaded, POSTINGS) == len(rows)
        assert value(loaded, "SELECT SUM(amount) FROM landing.tripletex_ledger_posting") == sum(Decimal(str(r["amount"])) for r in rows)

    def test_postings_that_never_come_are_named_by_account_and_month(self, loaded, fake, monkeypatch):
        fake.unlisted = [{"date": "2025-04-07", "amount": 900.5, "account": {"number": 5000}},
                         {"date": "2025-04-07", "amount": -900.5, "account": {"number": 1920}}]
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        found = standing(loaded)
        assert found.status == "differs"
        assert [(str(d.period), d.key, d.name, d.stated - d.loaded) for d in found.differences] == [
            ("2025-04-01", "1920", "Bankinnskudd", Decimal("-900.50")), ("2025-04-01", "5000", "Lønn", Decimal("900.50"))]
        assert "2025-04-01" in fetched_months(fake)
        # Fetching April again did not help, and is not tried at every load.
        fake.calls.clear()
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert standing(loaded).status == "differs" and "2025-04-01" not in fetched_months(fake)
        # Until the difference is another than it was.
        fake.unlisted[0]["amount"] = 1000
        fake.calls.clear()
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert standing(loaded).status == "differs" and "2025-04-01" in fetched_months(fake)

    def test_what_is_posted_during_the_load_is_no_difference(self, loaded, fake, monkeypatch):
        ask, posted = Tripletex.trial_balance, []

        def slow(self, start, end):
            if not posted:
                posted.append(posted_today(fake))
            return ask(self, start, end)

        monkeypatch.setattr(Tripletex, "trial_balance", slow)
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert standing(loaded).status == "agrees"
        assert value(loaded, f"SELECT COUNT(*) FROM landing.tripletex_ledger_posting WHERE id = {posted[0]['id']}") == 1

    def test_a_load_stands_when_the_trial_balance_is_refused(self, loaded, fake, monkeypatch):
        fake.has_trial_balance = False
        posted_today(fake)
        before = value(loaded, POSTINGS)
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert value(loaded, POSTINGS) == before + 1
        found = standing(loaded)
        assert (found.status, found.problem, found.differences) == ("unknown", "forbidden", [])
        fake.has_trial_balance = True
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert standing(loaded).status == "agrees"

    def test_a_load_stands_when_the_comparison_may_not_be_written_down(self, loaded, fake, monkeypatch):
        def refuse(*args, **kwargs):
            raise RuntimeError("_havn is havn's own")

        monkeypatch.setattr(control_totals, "keep", refuse)
        posted_today(fake)
        before = value(loaded, POSTINGS)
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert value(loaded, POSTINGS) == before + 1
        assert (standing(loaded).status, standing(loaded).problem) == ("unknown", "changed")

    def test_rows_loaded_without_a_comparison_are_not_said_to_agree(self, loaded):
        conn = duckdb.connect(str(loaded / "warehouse.duckdb"))
        conn.execute("UPDATE landing.tripletex_ledger_posting SET amount = amount + 1 WHERE id = 700000")
        conn.close()
        assert (standing(loaded).status, standing(loaded).problem) == ("unknown", "changed")

    def test_an_answer_made_of_the_ledger_says_it_and_another_does_not(self, loaded, fake, monkeypatch):
        from havn.engine.wizard.saved import answers

        def said(model: str, locale: str = "nb") -> list[tuple]:
            conn = duckdb.connect(str(loaded / "warehouse.duckdb"), read_only=True)
            try:
                got = answers.shown_checks(conn, loaded, [], {"slug": "a", "models": [model]}, {"username": "a", "role": "admin", "permissions": ["read"]}, locale)
                return [(c["status"], c["label"], c["detail"]) for c in got]
            finally:
                conn.close()

        apply_files(loaded, library.source("tripletex").pack_files, "Tripletex")
        assert said("bronze.acc_ledger_posting") == [
            ("pass", "Alt som er bokført i Tripletex, er hentet", "hver konto stemmer med saldobalansen i Tripletex, måned for måned")]
        assert said("bronze.acc_invoice") == []
        fake.unlisted = [{"date": "2025-04-07", "amount": 900.5, "account": {"number": 5000}},
                         {"date": "2025-04-07", "amount": -900.5, "account": {"number": 1920}}]
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert said("gold.odd_postings", "en") == [
            ("warn", "Everything posted in Tripletex has been loaded",
             "2 accounts do not agree with the trial balance in Tripletex. The largest difference: 1920 Bank deposits in April 2025, -900.50")]
        fake.has_trial_balance = False
        assert load(loaded, monkeypatch, write=False)["status"] == "success"
        assert said("bronze.acc_ledger_posting") == []

    def test_a_start_in_the_middle_of_a_month(self, tmp_path, fake, monkeypatch):
        root = _scaffold(tmp_path)
        assert load(root, monkeypatch)["status"] == "success"
        path = root / "ingest/connector_tripletex.py"
        path.write_text(path.read_text().replace("date(2025, 1, 1)", "date(2025, 6, 17)"))
        assert load(root, monkeypatch, write=False)["status"] == "success"
        assert (standing(root).status, str(standing(root).first)) == ("agrees", "2025-06-17")


def test_a_script_with_its_own_copy_is_pointed_out_and_made_anew_on_request(tmp_path):
    from havn.engine.connector import list_configured_connectors, regenerate_connector

    root = _scaffold(tmp_path)
    with open(root / "project.yml", "a", encoding="utf-8") as f:
        f.write("connections:\n  tripletex:\n    type: tripletex\n    api_token: ${TRIPLETEX_API_TOKEN}\n")
    path = root / "ingest/connector_tripletex.py"
    old = ('class TripletexError(Exception): ...\nstart = date(2023, 5, 1)\n'
           'db.execute("""CREATE OR REPLACE TABLE landing.tripletex_customer (id BIGINT)""")\n')
    path.write_text(old, encoding="utf-8")
    assert [c["own_copy"] for c in list_configured_connectors(root)] == [True]
    assert path.read_text(encoding="utf-8") == old
    assert regenerate_connector(root, "tripletex")["tables"] == ["tripletex_customer"]
    new = path.read_text(encoding="utf-8")
    assert "start = date(2023, 5, 1)" in new and "class TripletexError(" not in new
    assert [c["own_copy"] for c in list_configured_connectors(root)] == [False]


def test_a_failed_load_leaves_the_last_one(tmp_path, fake, monkeypatch):
    root = _scaffold(tmp_path)
    assert load(root, monkeypatch)["status"] == "success"
    before = value(root, "SELECT COUNT(*) FROM landing.tripletex_ledger_posting")
    fake.hidden = {"account"}  # met last, after the other tables have been read
    posted_today(fake)
    fake.data["/customer"] = fake.data["/customer"][:1]
    result = load(root, monkeypatch)
    assert result["status"] != "success" and "account" in str(result.get("error"))
    assert API_TOKEN not in json.dumps(result, default=str)
    assert value(root, "SELECT COUNT(*) FROM landing.tripletex_ledger_posting") == before
    assert value(root, "SELECT COUNT(*) FROM landing.tripletex_customer") == 12


def test_a_customer_with_an_account_manager_is_still_a_customer():
    """Every column of the list is offered, and among them are an employee's number and ``fnr``, which is a plot and not a birth number."""
    from havn.connectors.tripletex_tables import tables
    from havn.engine.ai import gate

    def shown(name: str) -> set[str]:
        with duckdb.connect() as conn:
            conn.execute("CREATE SCHEMA landing")
            conn.execute(f"CREATE TABLE landing.{name} ({', '.join(f'{c} {k}' for c, k, _ in tables()[name].columns)})")
            why = {s["column"]: s["reason"] for s in gate.detect_columns(conn, "landing", name) if s.get("reason")}
        return gate.people_may_see(name, [c for c, _, _ in tables()[name].columns], why)

    assert {"account_manager_id", "postal_address_fnr"} <= {c for c, _, _ in tables()["tripletex_customer"].columns}
    assert {"name", "email"} <= shown("tripletex_customer")
    assert "description" in shown("tripletex_ledger_posting")
    # A list of who works there, who is away and what they are paid shows nobody.
    for name in ("tripletex_employee", "tripletex_leave_of_absence", "tripletex_payslip", "tripletex_employment_details"):
        assert shown(name) == set(), name


def test_through_the_wizard(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        assert [o["id"] for o in body["step"]["props"]["options"]][:4] == ["demo_accounting", "demo_webshop", "tripletex", "spreadsheet"]
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        step = body["step"]
        assert step["state"] == "credentials"
        # Two questions in the user's language, not the connector's seven parameters.
        assert [(f["name"], f["label"], f["required"]) for f in step["props"]["fields"]] == [
            ("api_token", "API-nøkkel", True), ("start_date", "Hent data fra og med", False)]
        assert "Selskap, API-nøkler" in step["props"]["guide"]["steps"][2]["text"]

        r = answer(c, body, "test", {"fields": {"api_token": "", "start_date": ""}})
        assert r.status_code == 400 and "api_token" in r.json()["field_errors"]
        body = answer(c, body, "test", {"fields": {"api_token": "tlxr_wrong", "start_date": "2025-01-01"}}).json()
        assert body["step"]["error"].startswith("Tripletex godtok ikke nøkkelen")
        assert "tlxr_wrong" not in json.dumps(body) and not (project / ".env").exists()

        body = answer(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}}).json()
        sid = body["session"]["id"]
        assert body["step"]["state"] == "choose_tables", body["step"]
        options = {o["id"]: o for o in body["step"]["props"]["options"]}
        assert set(body["step"]["props"]["selected"]) == set(TABLES) == {i for i, o in options.items() if "group" not in o}
        # Everything else Tripletex has is offered too, under a name and a heading people know.
        assert len(options) > 120
        assert (options["tripletex_department"]["label"], options["tripletex_order_line"]["label"]) == ("Avdelinger", "Ordrelinjer")
        assert all(o.get("group") and not o["label"].startswith("tripletex_") for i, o in options.items() if i not in TABLES)
        more = [*TABLES, "tripletex_department", "tripletex_order_line", "tripletex_asset"]
        body = settle(c, answer(c, body, "continue", {"selected": more}).json())
        assert body["step"]["state"] == "column_review", body["step"]
        assert {t["name"] for t in body["step"]["props"]["tables"]} == {*TABLES, "tripletex_department", "tripletex_order_line"}
        asked = {t["name"]: {c["name"]: c for c in t["columns"]} for t in body["step"]["props"]["tables"]}
        assert len(asked["tripletex_customer"]) > 80
        # What the ready calculations read, and what tells rows apart, cannot be left out.
        assert asked["tripletex_customer"]["website"]["empty"] and "empty" not in asked["tripletex_customer"]["name"]
        assert not asked["tripletex_customer"]["id"]["optional"] and not asked["tripletex_invoice"]["amount"]["optional"]
        assert asked["tripletex_customer"]["display_name"]["optional"]
        hidden = {c["name"] for t in body["step"]["props"]["tables"] for c in t["columns"] if not c["visible"]}
        assert {"name", "email", "phone_number"} <= hidden
        decisions = {f"landing.{t}": {n: col["visible"] for n, col in cols.items()} for t, cols in asked.items()}
        body = settle(c, answer(c, body, "save", {"decisions": decisions, "leave_out": {
            "landing.tripletex_customer": ["display_name", "id"]}}).json())
        assert body["step"]["state"] == "source_done", body["step"]
        assert "Tripletex ga ikke tilgang til: Eiendeler." in body["step"]["props"]["text"]
        have = {n for n, in query("SELECT column_name FROM information_schema.columns WHERE table_name = 'tripletex_customer'")}
        assert "id" in have and "display_name" not in have
        assert query("SELECT count(*) FROM landing.tripletex_order_line") == [(6,)]
        assert query("SELECT count(*) FROM landing.tripletex_department") == [(2,)]
        assert yaml.safe_load((project / "project.yml").read_text(encoding="utf-8"))["connections"]["tripletex"]["leave_out"] == {
            "tripletex_customer": ["display_name"]}
        for path in (sessions.store_dir(project) / f"{sid}.json", project / "project.yml",
                     project / "ingest/connector_tripletex.py"):
            assert API_TOKEN not in path.read_text(encoding="utf-8"), path.name
        assert API_TOKEN in (project / ".env").read_text()
        assert query("SELECT COUNT(*) FROM bronze.acc_invoice") == [(260,)]
        shown = dict(query("SELECT column_name, visible FROM _havn.ai_column_visibility "
                           "WHERE schema_name = 'bronze' AND table_name = 'acc_customer'"))
        assert shown["customer_name"] is False and shown["customer_id"] is True


def test_the_pages_say_whether_it_agrees(project, provider, fake):  # noqa: F811
    fake.unlisted = [{"date": "2025-04-07", "amount": 900.5, "account": {"number": 5000}},
                     {"date": "2025-04-07", "amount": -900.5, "account": {"number": 1920}}]
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        body = answer(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}}).json()
        body = settle(c, answer(c, body, "continue", {"selected": [*TABLES]}).json())
        body = settle(c, answer(c, body, "save", {"decisions": decisions_of(body["step"])}).json())
        assert body["step"]["state"] == "source_done", body["step"]

        def books_now() -> dict:
            (source,) = c.get("/api/simple/home").json()["sources"]
            return {k: source["books"][k] for k in ("status", "with", "accounts", "problem")}

        assert books_now() == {"status": "differs", "with": "Tripletex", "accounts": 2, "problem": None}
        ledger = next(t for t in c.get("/api/simple/sources/tripletex/contents?locale=nb").json()["tables"] if t["name"] == "tripletex_ledger_posting")
        assert ledger["apart"]["count"] == 2 and ledger["apart"]["rows"][0] == {
            "account": "1920 Bankinnskudd", "month": "2025-04-01", "stated": -40900.5, "loaded": -40000.0, "difference": -900.5}
        (entry,) = [a for a in c.get("/api/home").json()["attention"] if a["kind"] == "control"]
        assert (entry["title"], entry["severity"]) == ("landing.tripletex_ledger_posting differs from Tripletex", "error")
        ran = c.post("/api/query", json={"sql": entry["sql"]})
        assert ran.status_code == 200 and len(ran.json()["rows"]) == 2, ran.text
        assert c.post("/api/home/dismiss", json={"key": entry["key"]}).status_code == 200
        assert not [a for a in c.get("/api/home").json()["attention"] if a["kind"] == "control"]

        fake.unlisted, fake.has_trial_balance = [], False
        settle(c, c.post("/api/wizard/sessions", json={"kind": "load_source", "locale": "nb", "source": "tripletex"}).json())
        assert books_now()["status"] == "unknown"
        fake.has_trial_balance = True
        settle(c, c.post("/api/wizard/sessions", json={"kind": "load_source", "locale": "nb", "source": "tripletex"}).json())
        assert books_now()["status"] == "agrees"


def test_a_number_among_the_rows_opens_its_whole_voucher(project, provider, fake, caplog):  # noqa: F811
    from havn.engine.wizard.flows import new_source
    from havn.engine.wizard.numbers import vouchers

    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        body = answer(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}}).json()
        body = settle(c, answer(c, body, "continue", {"selected": [*TABLES]}).json())
        body = settle(c, answer(c, body, "save", {"decisions": decisions_of(body["step"])}).json())
        assert body["step"]["state"] == "source_done", body["step"]

        def opened(by, value):
            r = c.get("/api/simple/vouchers", params={"by": by, "value": value, "locale": "nb"})
            assert r.status_code == 200, r.text
            return r.json()

        ((number, at, invoice),) = query(
            "SELECT voucher_number || '-' || voucher_year, voucher_id, invoice_number FROM landing.tripletex_ledger_posting "
            "WHERE customer_id IS NOT NULL AND invoice_number IS NOT NULL AND amount > 0 ORDER BY id LIMIT 1")
        found = opened("voucher_number", number)
        (voucher,) = found["vouchers"]
        assert (voucher["number"], found["source"], found["more"]) == (number, "Tripletex", False)
        names = [col["name"] for col in voucher["table"]["columns"]]
        rows = [dict(zip(names, r)) for r in voucher["table"]["rows"]]
        assert len(rows) > 1 and abs(sum(r["amount"] for r in rows)) < 0.005, "both sides of it are there"
        assert all(r["account_name"] for r in rows)
        assert voucher["address"] == f"https://tripletex.no/execute/voucher?act=view&id={at}"

        by_invoice = opened("invoice_number", invoice)["vouchers"]
        assert by_invoice[0]["number"] == number, "its own voucher first, and then what was paid"
        assert opened("invoice_number", "no such")["vouchers"] == [] == opened("voucher_number", "x' OR '1'='1")["vouchers"]
        assert c.get("/api/simple/vouchers", params={"by": "description", "value": "x"}).status_code == 400

        def beside(*flags, voucher):
            r = c.get("/api/simple/vouchers/beside", params={"flag": flags, "voucher": voucher, "locale": "en"})
            assert r.status_code == 200, r.text
            return r.json()

        # Each of the source's own expressions is read: who it is about, the number on the bill and the VAT.
        known = beside("customer_credit:1", voucher=number)
        assert known["lines"] == [[1500, 1500]] and known["others"]["about"] == "customer"
        assert number in [r[1] for r in known["others"]["table"]["rows"]]
        for flag in ("unusual_vat:1-3000", "paid_otherwise:1-1", "not_invoiced:1500-1-2025-02", "far_above_normal:3000-2025-02"):
            beside(flag, voucher=number)
        assert "What a voucher is odd beside could not be read" not in caplog.text
        assert c.get("/api/simple/vouchers/beside", params={"flag": "x" * 300}).status_code == 400

        own, posting = vouchers.of_source(project), {vouchers.POSTINGS: {"voucher_number"}, "landing.tripletex_ledger_posting": {"invoice_number"}}
        some, none = (lambda sql, params: {"rows": [[1]]}), (lambda sql, params: {"rows": []})
        assert vouchers.leads(["day", "Invoice_Number"], posting, own, some) == ["Invoice_Number"]
        assert vouchers.leads(["invoice_number"], posting, own, none) == [], "books without the number lead nowhere"
        assert vouchers.leads(["invoice_number", "voucher_number"], posting, own, some) == ["voucher_number"]
        assert vouchers.leads(["voucher_number"], {}, own, some) == [] == vouchers.leads(["invoice_number"], posting, None, some)

        entry = new_source.connections(project)["tripletex"]
        new_source._record_connection(project, "tripletex", {**entry, "test_server": True})
        assert opened("voucher_number", number)["vouchers"][0]["address"] is None, "what a stand-in has is not in Tripletex"
        new_source._record_connection(project, "tripletex", entry)
        settings = project / "project.yml"
        raw = yaml.safe_load(settings.read_text(encoding="utf-8"))
        raw["connections"]["tripletex"]["environment"] = "test"
        settings.write_text(yaml.safe_dump(raw), encoding="utf-8")
        assert opened("voucher_number", number)["vouchers"][0]["address"] is None, "a test company is not on tripletex.no"


def book(fake, number: int, name: str, amount: float, day: str) -> None:
    """``amount`` on an account of the company's own, paid from the bank."""
    accounts, postings = fake.data["/ledger/account"], fake.data["/ledger/posting"]
    if not any(a["number"] == number for a in accounts):
        accounts.append({"id": 5000 + number, "number": number, "name": name, "type": "OPERATING_EXPENSES", "isInactive": False})
    voucher = 90000 + len(postings)
    for n, kr in ((number, amount), (1920, -amount)):
        postings.append({"id": 900000 + len(postings), "date": day, "amount": kr, "voucher": {"id": voucher, "number": voucher, "year": int(day[:4])},
                         "account": {"id": 5000 + n, "number": n}, "customer": None, "description": name, "invoiceNumber": ""})


def test_an_account_with_no_line_is_asked_about_before_and_after(project, provider, fake):  # noqa: F811
    book(fake, 9100, "Interne timer", 15000, "2026-03-05")
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        body = answer(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}}).json()
        body = settle(c, answer(c, body, "continue", {"selected": [*TABLES]}).json())
        body = settle(c, answer(c, body, "save", {"decisions": decisions_of(body["step"])}).json())
        assert body["step"]["state"] == "source_done", body["step"]

        def asked() -> dict:
            now = settle(c, c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "nb"}).json())
            return settle(c, answer(c, now, "continue", {"selected": ["income_statement"]}).json())

        def shown() -> dict:
            return c.get("/api/simple/answers/income-statement?locale=nb").json()

        body = asked()
        assert body["step"]["state"] == "accounts", body["step"]
        (field,) = body["step"]["props"]["fields"]
        assert (field["name"], field["label"]) == ("9100-9100", "9100 Interne timer") and "−15 000 kr" in field["help"].replace("\xa0", " ")
        assert [field["options"][0]["label"], field["options"][-1]["label"]] == ["Salgsinntekt", "Ikke med i resultatet"]
        assert answer(c, body, "continue", {"fields": {}}).status_code == 400
        body = settle(c, answer(c, body, "continue", {"fields": {"9100-9100": "0 Ikke med i resultatet"}}).json())
        for state, press in (("plan_review", "build"), ("result", "confirm")):
            if body["step"]["state"] == state:
                body = settle(c, answer(c, body, press).json())
        assert body["step"]["state"] == "question_done", body["step"]
        before = shown()
        assert before["unplaced"] is False and [r[0] for r in before["table"]["rows"]] == ["1 Salgsinntekt", "4 Lønnskostnad"]
        assert not [k for k in before["checks"] if k["status"] == "fail"], before["checks"]

        # Another account comes into use. It is in the result, on a line that says nobody has placed it.
        book(fake, 9200, "Konserninterne tjenester", 2000, "2026-04-05")
        settle(c, c.post("/api/wizard/sessions", json={"kind": "load_source", "locale": "nb", "source": "tripletex"}).json())
        now = shown()
        assert now["unplaced"] is True and now["table"]["rows"][-1][:2] == ["99 Ikke plassert", -2000]
        assert now["table"]["stops"][-1]["name"] == "Resultat med det som ikke er plassert"
        assert not [k for k in now["checks"] if k["status"] == "fail"], now["checks"]

        body = c.post("/api/wizard/sessions", json={"kind": "place_accounts", "locale": "nb", "source": "income-statement"}).json()
        assert [f["name"] for f in body["step"]["props"]["fields"]] == ["9200-9200"], body["step"]
        body = settle(c, answer(c, body, "continue", {"fields": {"9200-9200": "6 Annen driftskostnad"}}).json())
        assert body["step"]["state"] == "placed" and body["step"]["props"]["forward"] == "/simple/a/income-statement", body["step"]
        after = shown()
        assert after["unplaced"] is False and after["table"]["rows"][-1][:2] == ["6 Annen driftskostnad", -2000]
        assert not [k for k in after["checks"] if k["status"] == "fail"], after["checks"]

        # Both choices are in the one list, and a new report does not ask about them again.
        assert "(9100, 9100, '0 Ikke med i resultatet')" in (text := (project / "transform/silver/result_lines.sql").read_text(encoding="utf-8"))
        assert "(9200, 9200, '6 Annen driftskostnad')" in text
        assert asked()["step"]["state"] != "accounts"
        assert not list((project / "transform/silver").glob("result_lines_*"))


def test_one_connected_from_the_command_line_gets_the_wizards_steps(project, provider, fake):  # noqa: F811
    from havn.engine.connector import is_as_made, setup_connector
    from havn.engine.ingest_sources import project_sources

    two = ["tripletex_customer", "tripletex_invoice"]
    made = setup_connector(project, "tripletex", "books", {"api_token": API_TOKEN, "start_date": "2025-01-01"}, two, schedule="0 5 * * 1")
    assert made["status"] == "success", made
    streams = lambda: yaml.safe_load((project / "project.yml").read_text(encoding="utf-8"))["streams"]  # noqa: E731
    script = project / "ingest/connector_books.py"
    with client_for(project) as c:
        start = lambda kind: c.post("/api/wizard/sessions", json={"kind": kind, "source": "books", "locale": "nb"})  # noqa: E731
        settle(c, start("load_source").json())
        assert query("SELECT count(*) > 0 FROM landing.tripletex_customer") == [(True,)]
        assert start("remove_source").status_code == 404

        # A script somebody has written in is theirs.
        text = script.read_text(encoding="utf-8")
        script.write_text(text + "\nprint('mine')\n", encoding="utf-8")
        assert not is_as_made(project, "books") and start("source_tables").status_code == 404
        script.write_text(text.replace("2025, 1, 1", "2024, 6, 1"), encoding="utf-8")
        assert is_as_made(project, "books") and project_sources(project)["books"]["takes"] == "books"

        body = settle(c, start("source_tables").json())
        assert body["step"]["state"] == "choose_tables", body["step"]
        assert set(body["step"]["props"]["selected"]) == set(two)
        body = settle(c, answer(c, body, "continue", {"selected": list(TABLES)}).json())
        assert body["step"]["state"] == "column_review", body["step"]
        body = settle(c, answer(c, body, "save", {"decisions": decisions_of(body["step"]),
                                                 "people": {"landing.tripletex_customer": ["name"]}}).json())
        assert body["step"]["state"] == "source_done", body["step"]
        # The ready calculations are there, and the engineer's schedule and start date too.
        assert query("SELECT count(*) FROM bronze.acc_invoice") == [(260,)]
        assert streams()["sync-books"]["schedule"] == "0 5 * * 1"
        assert "date(2024, 6, 1)" in script.read_text(encoding="utf-8")
        assert "outside" not in project_sources(project)["books"]
        assert query("SELECT count(*) FROM information_schema.tables WHERE table_name = 'tripletex_customer'") == [(1,)]

        # Asked about the table again, it remembers who sees the names.
        from havn.server.deps import get_shared_conn

        get_shared_conn().cursor().execute("DELETE FROM _havn.ai_column_visibility WHERE table_name = 'tripletex_customer' AND column_name = 'website'")
        body = settle(c, start("source_tables").json())
        body = settle(c, answer(c, body, "continue", {"selected": list(TABLES)}).json())
        assert body["step"]["state"] == "column_review", body["step"]
        cols = {col["name"]: col for t in body["step"]["props"]["tables"] if t["name"] == "tripletex_customer" for col in t["columns"]}
        assert cols["name"].get("people") and not cols["name"]["visible"] and not cols["email"].get("people")


def test_the_wizard_says_it_is_a_test_server(project, provider, fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv(connector.SERVER_VARIABLE, fake.base)
    monkeypatch.setitem(tripletex_client.BASE_URLS, "production", "https://not-used.example.com/v2")
    said = "Testserver, ikke Tripletex."
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        assert body["step"]["body"].startswith(said) and fake.base not in json.dumps(body)
        body = settle(c, answer(c, body, "test", {"fields": {"api_token": API_TOKEN}}).json())
        body = load_tables(c, body)
        assert body["step"]["state"] == "source_done" and body["step"]["props"]["text"].startswith(said)
        assert c.get("/api/simple/home").json()["sources"][0]["test_server"] is True


def test_a_company_in_tripletexs_test_environment_is_signed_in_to_with_two_tokens(project, provider, fake, monkeypatch):  # noqa: F811
    """Also where a stand-in is set up, which this login is not for."""
    monkeypatch.setenv(connector.SERVER_VARIABLE, "http://127.0.0.1:9/v2")
    monkeypatch.setitem(tripletex_client.BASE_URLS, "test", fake.base)
    two = {"consumer_token": CONSUMER, "employee_token": EMPLOYEE}
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        names = lambda b: [f["name"] for f in b["step"]["props"]["fields"]]  # noqa: E731
        assert names(body) == ["api_token", "start_date"] and body["step"]["props"]["guide"]
        body = answer(c, body, "other_login", {}).json()
        assert names(body) == [*two, "start_date"] and "guide" not in body["step"]["props"]
        assert not body["step"].get("body") or "Testserver" not in body["step"]["body"]
        body = answer(c, body, "other_login", {}).json()
        assert names(body) == ["api_token", "start_date"]
        body = answer(c, body, "other_login", {}).json()
        assert answer(c, body, "test", {"fields": {"consumer_token": CONSUMER}}).status_code == 400
        body = settle(c, answer(c, body, "test", {"fields": two}).json())
        body = load_tables(c, body)
        assert body["step"]["state"] == "source_done", body["step"]
        assert c.get("/api/simple/home").json()["sources"][0]["test_server"] is False
        script = (project / "ingest/connector_tripletex.py").read_text(encoding="utf-8")
        assert fake.base in script and not any(token in script for token in two.values())

        # Signing in again opens the form that fits the login it has, and an ordinary token leaves the test environment.
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "source": "tripletex", "locale": "nb"}).json()
        assert names(body) == [*two, "start_date"]
        body = answer(c, body, "other_login", {}).json()
        assert names(body) == ["api_token", "start_date"]
        monkeypatch.setenv(connector.SERVER_VARIABLE, fake.base)
        load_tables(c, settle(c, answer(c, body, "test", {"fields": {"api_token": API_TOKEN}}).json()))
        made = yaml.safe_load((project / "project.yml").read_text(encoding="utf-8"))["connections"]["tripletex"]
        assert "environment" not in made and "consumer_token" not in made


def test_a_showcase_does_not_say_it_is_a_test_server(project, provider, fake, monkeypatch):  # noqa: F811
    monkeypatch.setenv(connector.SERVER_VARIABLE, fake.base)
    monkeypatch.setitem(tripletex_client.BASE_URLS, "production", "https://not-used.example.com/v2")
    settings = project / "project.yml"
    settings.write_text(settings.read_text(encoding="utf-8").replace("simple_view:\n", "simple_view:\n  showcase: true\n"), encoding="utf-8")
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "nb"}).json()
        assert not [o["id"] for o in body["step"]["props"]["options"] if o["id"].startswith("demo_")]
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        assert "Testserver" not in json.dumps(body, ensure_ascii=False)
        body = settle(c, answer(c, body, "test", {"fields": {"api_token": API_TOKEN}}).json())
        body = load_tables(c, body)
        assert body["step"]["state"] == "source_done" and "Testserver" not in json.dumps(body, ensure_ascii=False)
        assert c.get("/api/simple/home").json()["sources"][0]["test_server"] is False
    # What was connected to is still on record.
    assert new_source.connections(project)["tripletex"]["test_server"] is True


@pytest.mark.skipif(os.environ.get("HAVN_TRIPLETEX_LIVE") != "1", reason="set HAVN_TRIPLETEX_LIVE=1 and the test account's tokens")
def test_live():
    """Against Tripletex's test environment: the parts of the format its document leaves open."""
    env = os.environ
    config = {"environment": "test", "auth_mode": "api_token" if env.get("TRIPLETEX_API_TOKEN") else "consumer_token",
              **{k: env.get(f"TRIPLETEX_{k.upper()}", "") for k in ("api_token", "consumer_token", "employee_token")}}
    assert get_connector("tripletex").test_connection(config) == {"success": True}
    c = Tripletex(tripletex_client.BASE_URLS["test"], config["api_token"], config["consumer_token"], config["employee_token"])
    rows = {t: c.rows(t, date(date.today().year - 1, 1, 1), date.today()) for t in TABLES}
    assert rows["tripletex_ledger_account"]
    per_voucher: dict = {}
    for r in rows["tripletex_ledger_posting"]:
        per_voucher[r[2]] = per_voucher.get(r[2], 0) + r[8]
    assert not any(per_voucher.values()), "postings do not sum to zero per voucher"
