"""The meeting report: which periods, which figures, and what stays frozen."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import duckdb
import pytest
import yaml

from havn.engine import meeting_store as store
from havn.engine.database import ensure_meta_table
from havn.engine.semantic import load_metrics
from havn.engine.wizard.meetings import meeting, meeting_schedule
from havn.engine.wizard.numbers import periods
from havn.engine.wizard.saved import answers
from havn.together import report_links

ADMIN = {"username": "admin", "role": "admin", "permissions": ["read", "write", "execute"]}


# ---------------------------------------------------------------------------
# Periods
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind,today,expected,start,end", [
    ("month", "2026-12-25", "month:2026-11", "2026-11-01", "2026-12-01"),
    ("month", "2026-12-01", "month:2026-11", "2026-11-01", "2026-12-01"),
    ("month", "2026-11-30", "month:2026-10", "2026-10-01", "2026-11-01"),
    ("month", "2027-01-03", "month:2026-12", "2026-12-01", "2027-01-01"),
    ("quarter", "2026-12-31", "quarter:2026-07", "2026-07-01", "2026-10-01"),
    ("quarter", "2027-01-01", "quarter:2026-10", "2026-10-01", "2027-01-01"),
    ("quarter", "2027-03-31", "quarter:2026-10", "2026-10-01", "2027-01-01"),
    ("ytd", "2026-12-25", "ytd:2026-11", "2026-01-01", "2026-12-01"),
    ("ytd", "2027-01-15", "ytd:2026-12", "2026-01-01", "2027-01-01"),
    ("ytd", "2027-02-01", "ytd:2027-01", "2027-01-01", "2027-02-01"),
])
def test_last_closed_period(kind, today, expected, start, end):
    p = periods.last_closed(kind, dt.date.fromisoformat(today))
    assert (p.id, p.start.isoformat(), p.end.isoformat()) == (expected, start, end)
    assert periods.parse_period(p.id) == p


def test_compared_periods_cross_the_year_end():
    def ids(text):
        return {k: v.id for k, v in periods.compared_with(periods.parse_period(text)).items()}

    assert ids("month:2026-01") == {"previous": "month:2025-12", "year_ago": "month:2025-01"}
    assert ids("quarter:2026-01") == {"previous": "quarter:2025-10", "year_ago": "quarter:2025-01"}
    # The year so far has one thing to be compared with: the same months last year.
    assert ids("ytd:2026-11") == {"year_ago": "ytd:2025-11"}


@pytest.mark.parametrize("text", ["", "month", "month:2026-13", "month:2026-00", "quarter:2026-02", "week:2026-01",
                                  "month:2026-11; DROP", "ytd:26-01"])
def test_not_a_period(text):
    with pytest.raises(ValueError):
        periods.parse_period(text)


def test_every_period_offered_is_closed_and_can_be_sent_back():
    today = dt.date(2027, 1, 1)
    offered = periods.period_choices(today)
    assert len({p.id for p in offered}) == len(offered)
    assert all(p.end <= today and periods.parse_period(p.id) == p for p in offered)


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


METRICS = {"metrics": [
    {"name": "revenue", "model": "gold.sales", "measure": "SUM(amount)", "time_dimension": "day", "dimensions": ["customer"]},
    {"name": "average", "model": "gold.sales", "measure": "AVG(amount)", "time_dimension": "day"},
    {"name": "owed", "model": "gold.owed", "measure": "SUM(amount)", "dimensions": ["customer"]},
    {"name": "per_quarter", "model": "gold.quarters", "measure": "SUM(amount)", "time_dimension": "quarter"},
]}


def answer(project: Path, slug: str, metric: str, *, grain: str | None = "month", dims: tuple[str, ...] = (), **more) -> None:
    more.setdefault("drill", {"sql": "SELECT amount FROM gold.sales WHERE date_trunc('month', day) = $period",
                              "params": ["period"], "measure_column": "amount", "aggregate": "sum"})
    data = {"title": {"nb": f"{slug} nb", "en": f"{slug} en"}, "models": more.pop("models", ["gold.sales"]),
            "spec": {"metrics": [metric], "dimensions": list(dims), "grain": grain, "filters": [], **more.pop("spec", {})}, **more}
    path = answers.answers_dir(project) / f"{slug}.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data))


@pytest.fixture
def shop(tmp_path):
    """Sales from January 2025 to 10 December 2026: 100 a month to A and 10 to B; nothing in June 2026."""
    (tmp_path / "project.yml").write_text("name: shop\ndatabase:\n  path: warehouse.duckdb\n")
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text(yaml.safe_dump(METRICS))
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute(
        "CREATE TABLE gold.sales AS SELECT CAST(d AS DATE) + 4 AS day, c.customer, "
        "c.amount + CASE WHEN d = DATE '2026-11-01' THEN 50 ELSE 0 END AS amount "
        "FROM generate_series(DATE '2025-01-01', DATE '2026-12-01', INTERVAL 1 MONTH) t(d), "
        "(VALUES ('A', 100), ('B', 10)) c(customer, amount) WHERE d <> DATE '2026-06-01'")
    conn.execute("CREATE TABLE gold.owed AS SELECT * FROM (VALUES ('A', 7.5), ('B', 2.5)) t(customer, amount)")
    conn.execute("CREATE TABLE gold.quarters AS SELECT CAST(date_trunc('quarter', day) AS DATE) AS quarter, "
                 "sum(amount) AS amount FROM gold.sales GROUP BY 1")
    yield tmp_path, conn
    conn.close()


def one(shop, slug: str, period: str, user: dict = ADMIN) -> dict:
    project, conn = shop
    return meeting.section(conn, project, answers.load_answer(project, slug), load_metrics(project)[0], user,
                           periods.parse_period(period), "en")


def test_a_month_with_both_comparisons(shop):
    answer(shop[0], "rev", "revenue")
    s = one(shop, "rev", "month:2026-11")
    assert s["value"] == 210 and s["kind"] == "period" and s["problem"] is None
    changes = {c["kind"]: c for c in s["changes"]}
    assert changes["previous"]["value"] == 110 and changes["previous"]["difference"] == 100
    assert changes["previous"]["percent"] == pytest.approx(100 / 110 * 100)
    assert changes["year_ago"]["period"]["id"] == "month:2025-11"
    assert s["table"] is None, "one number has no table"


def test_the_month_that_is_not_over_is_not_in_the_chart(shop):
    answer(shop[0], "rev", "revenue")
    chart = one(shop, "rev", "month:2026-11")["chart"]
    points = chart["points"]
    assert (chart["form"], chart["grain"]) == ("columns", "month")
    assert points[-1] == ["2026-11-01", 210] and points[0][0] == "2025-01-01"
    assert dict(map(tuple, points))["2026-06-01"] is None, "a month without rows is a gap, not a zero"


def test_comparisons_the_data_does_not_hold_are_left_out(shop):
    answer(shop[0], "rev", "revenue")
    assert [c["kind"] for c in one(shop, "rev", "month:2025-03")["changes"]] == ["previous"]
    assert one(shop, "rev", "month:2025-01")["changes"] == []
    # June 2026 has no rows: nothing to compare July with but last July.
    assert [c["kind"] for c in one(shop, "rev", "month:2026-07")["changes"]] == ["year_ago"]
    # The fourth quarter of 2024 is before the first row.
    assert one(shop, "rev", "quarter:2025-01")["changes"] == []
    empty = one(shop, "rev", "month:2026-06")
    assert empty["value"] is None and empty["changes"] == [] and empty["problem"] is None


def test_quarter_and_year_so_far(shop):
    answer(shop[0], "rev", "revenue")
    q = one(shop, "rev", "quarter:2026-07")
    assert q["value"] == 330
    assert {c["kind"]: c["value"] for c in q["changes"]} == {"previous": 220, "year_ago": 330}
    y = one(shop, "rev", "ytd:2026-11")
    assert y["value"] == 10 * 110 + 100
    assert [(c["kind"], c["value"]) for c in y["changes"]] == [("year_ago", 11 * 110)]


def test_a_section_named_after_a_time_is_of_that_time(shop):
    answer(shop[0], "october", "revenue", title={"nb": "Resultat oktober 2026", "en": "Result October 2026"})
    answer(shop[0], "costs", "owed", grain=None, title={"nb": "Kostnader oktober 2026", "en": "Costs October 2026"}, models=["gold.owed"])
    answer(shop[0], "owed", "owed", grain=None, title={"nb": "Utest\u00e5ende 31. oktober 2026", "en": "Owed 31 October 2026"}, models=["gold.owed"])
    s = one(shop, "october", "month:2026-11")
    assert s["value"] == 110 and s["period"]["id"] == "month:2026-10"
    assert one(shop, "october", "month:2026-10")["period"] is None
    s = one(shop, "costs", "month:2026-11")
    assert s["as_of"] is None and s["period"]["id"] == "month:2026-10"
    s = one(shop, "owed", "month:2026-11")
    assert s["as_of"] == "2026-10-31" and s["period"] is None


def test_what_a_number_leaves_out_goes_with_it(shop):
    answer(shop[0], "rev", "revenue", caveat={"nb": "Bare nettbutikken.", "en": "Only the web shop."})
    assert one(shop, "rev", "month:2026-10")["caveat"] == "Only the web shop."


def test_a_balance_is_not_added_up_over_the_months(shop):
    from havn.engine.dashboards.reader import Reader
    from havn.engine.dashboards.windows import Range

    answer(shop[0], "due", "revenue", dims=("customer",), balance=True)
    y = one(shop, "due", "ytd:2026-11")
    assert y["value"] == 110 + 100, "what stands at the end of November, not eleven months of it"
    assert [(c["kind"], c["value"]) for c in y["changes"]] == [("year_ago", 110)]
    assert sorted(row[-1] for row in y["table"]["rows"]) == [60, 150]
    assert one(shop, "due", "quarter:2026-07")["value"] == 110

    reader = Reader(shop[1], answers.load_answer(shop[0], "due"), load_metrics(shop[0])[0], ADMIN)
    assert reader.total(Range(dt.date(2026, 1, 1), dt.date(2026, 12, 1))) == 210
    assert reader.parts(Range(dt.date(2026, 7, 1), dt.date(2026, 10, 1))) == [("A", 100), ("B", 10)]


def test_an_average_is_computed_again_over_the_period(shop):
    project, conn = shop
    conn.execute("INSERT INTO gold.sales VALUES (DATE '2026-09-09', 'A', 1000)")
    answer(project, "avg", "average")
    # Not the mean of three monthly averages.
    assert one(shop, "avg", "quarter:2026-07")["value"] == pytest.approx(1330 / 7)


def test_the_table_holds_the_period_only_largest_first(shop):
    answer(shop[0], "by", "revenue", dims=("customer",), labels={"nb": {"customer": "Kunde"}, "en": {"customer": "Customer"}})
    s = one(shop, "by", "quarter:2026-07")
    assert s["value"] == 330
    assert s["table"]["rows"] == [["A", 300], ["B", 30]] and s["table"]["columns"][0]["label"] == "Customer"
    assert s["table"]["row_count"] == 2


def test_an_answer_with_the_lowest_first_opens_with_the_names(shop):
    project, conn = shop
    conn.execute("CREATE TABLE gold.products AS SELECT * FROM (VALUES ('Drill', 300, 400), ('Lamp', 200, 150)) t(product, kept, shared)")
    metrics = yaml.safe_load((project / "metrics" / "m.yml").read_text())["metrics"]
    metrics += [{"name": n, "model": "gold.products", "measure": m, "dimensions": ["product"]}
                for n, m in (("kept", "SUM(kept)"), ("shared", "SUM(shared)"), ("loss", "SUM(shared) - SUM(kept)"))]
    (project / "metrics" / "m.yml").write_text(yaml.safe_dump({"metrics": metrics}))
    answer(project, "kept", "kept", grain=None, dims=("product",), spec={"metrics": ["kept", "shared"], "order_by": ["kept asc"]}, opens="names")
    answer(project, "loss", "loss", grain=None, dims=("product",), spec={"metrics": ["loss", "kept", "shared"], "order_by": ["loss asc"]}, opens="names")
    kept, loss = one(shop, "kept", "month:2026-11"), one(shop, "loss", "month:2026-11")
    assert [(r["label"], r["value"]) for r in kept["opening"]["rows"]] == [("Lamp", 200), ("Drill", 300)]
    assert [(r["label"], r["value"]) for r in loss["opening"]["rows"]] == [("Lamp", -50), ("Drill", 100)]
    assert loss["table"]["rows"][0][:2] == ["Lamp", -50]


@pytest.mark.parametrize("window", ["now", "yesterday", "last_year"])
def test_a_number_added_up_over_a_time_is_of_the_reports_period(shop, window):
    """And not of every date there is, whichever time the answer's own page shows."""
    project, conn = shop
    answer(project, "sold", "revenue", grain=None, dims=("customer",), window=window,
           drill={"sql": "SELECT day, customer, amount FROM gold.sales", "params": [], "measure_column": "amount", "aggregate": "sum"})
    s = one(shop, "sold", "month:2026-11")
    assert (s["value"], s["period"]["id"]) == (210, "month:2026-11") and sorted(s["table"]["rows"]) == [["A", 150], ["B", 60]]
    # The rows a reader opens are of that time too.
    p, metrics = periods.parse_period("month:2026-11"), load_metrics(project)[0]
    opened = meeting.over_the_period(answers.load_answer(project, "sold"), metrics, p, "en")
    assert conn.execute(f"SELECT SUM(amount) FROM ({opened['drill']['sql']})").fetchone() == (210,)
    assert meeting.over_the_period({"spec": {"metrics": ["owed"]}}, metrics, p, "en") is None


def test_the_table_is_cut_and_says_how_many_rows_there_are(shop):
    project, conn = shop
    conn.execute("INSERT INTO gold.sales SELECT DATE '2026-11-02', 'C' || i, i FROM range(20) t(i)")
    answer(project, "by", "revenue", dims=("customer",))
    table = one(shop, "by", "month:2026-11")["table"]
    assert table["ends"] == [meeting.TABLE_ROWS, 0] and table["row_count"] == 22


def test_a_number_the_question_named_is_the_length_of_the_table(shop):
    project, conn = shop
    conn.execute("INSERT INTO gold.sales SELECT DATE '2026-11-02', 'C' || i, i FROM range(20) t(i)")
    answer(project, "by", "revenue", dims=("customer",), chart={"type": "bar", "x": "customer", "y": "revenue", "top": 15})
    table = one(shop, "by", "month:2026-11")["table"]
    assert table["ends"] == [15, 0] and table["row_count"] == 22


def test_several_numbers_and_splits_are_drawn(shop):
    project, _ = shop
    answer(project, "both", "revenue", spec={"metrics": ["revenue", "average"]})
    p = one(shop, "both", "month:2026-11")["picture"]
    assert [s["name"] for s in p["series"]] == ["revenue", "average"] and p["rows"][-1][1] == 210
    answer(project, "by", "revenue", dims=("customer",),
           chart={"type": "stacked", "x": "month", "y": "revenue", "series": "customer"})
    p = one(shop, "by", "month:2026-11")["picture"]
    assert (p["form"], [s["name"] for s in p["series"]]) == ("stacked", ["A", "B"]) and p["rows"][-1][1:] == [150, 60]


def test_an_answer_without_time_is_as_of_a_date(shop):
    answer(shop[0], "owed", "owed", grain=None, dims=("customer",), models=["gold.owed"])
    s = one(shop, "owed", "month:2026-11")
    assert (s["kind"], s["value"], s["changes"], s["chart"]) == ("as_of", 10, [], None)
    assert s["table"]["rows"] == [["A", 7.5], ["B", 2.5]]


def test_what_is_counted_to_the_newest_date_in_its_model_says_that_date(shop):
    """An age is counted to the newest invoice, which can be older than the day the data was loaded."""
    project, conn = shop
    file = project / "transform" / "gold" / "owed.sql"
    file.parent.mkdir(parents=True)
    file.write_text("@config materialized=table\nWITH newest AS (SELECT MAX(day) AS as_of FROM gold.sales)\n"
                    "SELECT customer, SUM(amount) AS amount FROM gold.sales, newest WHERE day < as_of GROUP BY customer\n")
    answer(project, "owed", "owed", grain=None, dims=("customer",), models=["gold.owed"])
    owed = answers.load_answer(project, "owed")
    assert str(answers.standing(conn, project, owed, ADMIN)["as_of"]) == "2026-12-05"
    # The newest date per customer is not one date for the number.
    file.write_text("SELECT o.customer, o.amount FROM gold.owed o JOIN (SELECT MAX(day) FROM gold.sales GROUP BY customer) ON true\n")
    assert answers.as_of(conn, owed, ADMIN, project) is None


def test_a_quarterly_table_has_no_figure_for_a_month(shop):
    answer(shop[0], "q", "per_quarter", grain="quarter", models=["gold.quarters"])
    s = one(shop, "q", "month:2026-11")
    assert s["problem"] == "coarser" and s["grain"] == "quarter" and s["value"] is None
    assert one(shop, "q", "quarter:2026-07")["value"] == 330


def test_the_answers_own_dates_stay(shop):
    answer(shop[0], "rev", "revenue", spec={"start": "2026-01-01"})
    s = one(shop, "rev", "month:2026-02")
    assert s["value"] == 110 and [c["kind"] for c in s["changes"]] == ["previous"]


def test_data_that_ends_before_the_period_does(shop):
    project, conn = shop
    conn.execute("DELETE FROM gold.sales WHERE day >= DATE '2026-09-01'")
    answer(project, "rev", "revenue")
    s = one(shop, "rev", "quarter:2026-07")
    assert s["value"] == 220 and s["data_until"] == "2026-08-01"


def test_checks_are_there_and_are_made_again_after_a_build(shop):
    project, conn = shop
    answer(project, "rev", "revenue")
    first = one(shop, "rev", "month:2026-11")
    assert first["checks"] and first["checked_at"]
    old = {"id": "old", "label": {"en": "Old"}, "status": "pass"}
    answers.save_checks(project, "rev", [old], built=answers.built_at(conn, ["gold.sales"]))
    assert [c["id"] for c in one(shop, "rev", "month:2026-11")["checks"]] == ["old"]
    conn.execute("INSERT INTO _havn.model_state (model_path, content_hash, upstream_hash, materialized_as, last_run_at) "
                 "VALUES ('gold.sales', 'x', 'y', 'table', TIMESTAMP '2026-12-02 05:00:00')")
    assert [c["id"] for c in one(shop, "rev", "month:2026-11")["checks"]] == [c["id"] for c in first["checks"]]


def test_checks_made_again_for_a_report_know_the_sources_by_name(shop, monkeypatch):
    """The report saves them as the answer's own: they are the ones the answer had, not fewer."""
    from havn.engine.wizard.flows import new_source

    project, conn = shop
    conn.execute("CREATE SCHEMA landing")
    for table in ("sheet_budget", "shop_order", "shop_line"):
        conn.execute(f"CREATE TABLE landing.{table} AS SELECT 'A' AS customer")
    monkeypatch.setattr(new_source, "connections", lambda _: {
        "sheet_budget": {"connector": "spreadsheet", "label": "Budget 2026", "tables": ["sheet_budget"]},
        "shop": {"connector": "x", "label": "The shop", "tables": ["shop_order", "shop_line"]}})
    link = {"left_column": "customer", "right": "landing.shop_order", "right_column": "customer",
            "rows": {"en": "lines", "nb": "linjer"}, "finds": {"en": "an order", "nb": "en ordre"}}
    answer(project, "rev", "revenue", links=[{"left": "landing.sheet_budget", **link}, {"left": "landing.shop_line", **link}])
    found = {c["id"]: c["label"] for c in one(shop, "rev", "month:2026-11")["checks"] if c["id"].startswith("link")}
    assert found == {"link_1": "Link between Budget 2026 and The shop"}, "two tables of one source are no link to check"
    assert [c["id"] for c in answers.load_checks(project, "rev")["checks"] if c["id"].startswith("link")] == ["link_1"]


def test_one_broken_answer_does_not_take_the_report_down(shop):
    project, conn = shop
    answer(project, "rev", "revenue")
    answer(project, "gone", "no_such_metric")
    p = periods.parse_period("month:2026-11")
    r = store.create_report(conn, title="T", company="C", period_kind=p.kind, period_start=p.start, period_end=p.end,
                            answers=["gone", "rev", "deleted"], created_by="admin")
    got = meeting.content(conn, project, r, load_metrics(project)[0], ADMIN, "en")["sections"]
    assert [(s["slug"], s["problem"]) for s in got] == [("gone", "failed"), ("rev", None), ("deleted", "deleted")]


def test_policies_and_masks_follow_the_reader(shop):
    from havn.engine.masking import create_policy
    from havn.engine.row_policies import create_row_policy

    project, conn = shop
    viewer = {"username": "kari", "role": "viewer", "permissions": ["read"]}
    answer(project, "by", "revenue", dims=("customer",))
    assert one(shop, "by", "month:2026-11", viewer)["limited"] is False
    create_row_policy(conn, schema_name="gold", table_name="sales", filter_sql="customer = 'B'", exempted_roles=["admin"])
    s = one(shop, "by", "month:2026-11", viewer)
    assert s["limited"] and s["value"] == 60 and s["table"]["row_count"] == 1
    assert all("summary" not in c for c in s["checks"]), "the checks hold totals over every row"
    assert one(shop, "by", "month:2026-11")["value"] == 210
    create_policy(conn, schema_name="gold", table_name="sales", column_name="amount", method="redact")
    s = one(shop, "by", "month:2026-11", viewer)
    assert s["problem"] == "hidden" and s["value"] is None and s["table"] is None and s["chart"] is None


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


@pytest.fixture
def report(shop):
    project, conn = shop
    answer(project, "rev", "revenue")
    p = periods.parse_period("month:2026-11")
    return store.create_report(conn, title="T", company="C", period_kind=p.kind, period_start=p.start, period_end=p.end,
                               answers=["rev"], created_by="admin")


def _shown(shop, report):
    project, conn = shop
    return meeting.content(conn, project, store.get_report(conn, report["id"]), load_metrics(project)[0], ADMIN, "en")


def test_a_prepared_report_does_not_change_with_the_data(shop, report):
    conn = shop[1]
    store.update_draft(conn, report["id"], summary="S", comments={"rev": "one"})
    seen = _shown(shop, report)
    assert store.freeze(conn, report["id"], seen, "admin")
    conn.execute("UPDATE gold.sales SET amount = 0")
    kept = store.get_report(conn, report["id"])
    assert kept["state"] == "ready" and kept["content"]["sections"][0]["value"] == 210
    assert kept["content"]["sections"][0]["comment"] == "one"
    assert not store.update_draft(conn, report["id"], summary="later")
    assert not store.freeze(conn, report["id"], {}, "admin")

    # Opened again it is a draft with new figures; the content waits until it is prepared.
    assert store.reopen(conn, report["id"])
    assert store.update_draft(conn, report["id"], summary="later", comments={"rev": "two"})
    assert _shown(shop, report)["sections"][0]["value"] == 0
    assert store.get_report(conn, report["id"])["content"]["sections"][0]["value"] == 210
    assert store.restore(conn, store.get_report(conn, report["id"]))
    back = store.get_report(conn, report["id"])
    assert (back["state"], back["summary"], back["comments"]) == ("ready", "S", {"rev": "one"})
    assert back["period_end"] == dt.date(2026, 12, 1)


def test_the_digest_follows_figures_and_not_words(shop, report):
    conn = shop[1]
    before = meeting.digest(_shown(shop, report))
    store.update_draft(conn, report["id"], summary="words", comments={"rev": "more"})
    assert meeting.digest(_shown(shop, report)) == before
    conn.execute("UPDATE gold.sales SET amount = amount + 1 WHERE day = DATE '2026-11-05'")
    assert meeting.digest(_shown(shop, report)) != before


def test_comments_on_different_answers_do_not_overwrite_each_other(shop, report):
    conn = shop[1]
    store.update_draft(conn, report["id"], comments={"a": "one"})
    store.update_draft(conn, report["id"], comments={"b": "<b>\"æøå\"</b>\n'); --"})
    store.update_draft(conn, report["id"], comments={"a": ""})
    assert store.get_report(conn, report["id"])["comments"] == {"a": "", "b": "<b>\"æøå\"</b>\n'); --"}


def test_links_hold_a_hash_expire_and_can_be_revoked(shop, report):
    conn = shop[1]
    store.freeze(conn, report["id"], _shown(shop, report), "admin")
    link, key = report_links.create_link(conn, report["id"], days=30, created_by="admin")
    assert len(key) >= 43 and link["token_hint"] == key[-4:] and "token_hash" not in link
    stored = conn.execute("SELECT * FROM _havn.meeting_report_links").fetchall()
    assert key not in repr(stored)
    left = dt.datetime.fromisoformat(link["expires_at"]) - dt.datetime.now(dt.timezone.utc)
    assert dt.timedelta(days=29, hours=23) < left <= dt.timedelta(days=30)
    assert report_links.open_link(conn, key)[1]["id"] == report["id"]
    for wrong in ("", key[:-1], link["id"], "x" * 500):
        with pytest.raises(report_links.LinkError) as e:
            report_links.open_link(conn, wrong)
        assert e.value.status_code == 404
    conn.execute("UPDATE _havn.meeting_report_links SET expires_at = expires_at - INTERVAL 31 DAY")
    with pytest.raises(report_links.LinkError) as e:
        report_links.open_link(conn, key)
    assert e.value.status_code == 410 and report_links.list_links(conn, report["id"])[0]["status"] == "expired"

    link, key = report_links.create_link(conn, report["id"], days=7, created_by="admin")
    assert report_links.revoke_link(conn, "another", link["id"], "admin") is None
    assert report_links.revoke_link(conn, report["id"], link["id"], "admin")["status"] == "revoked"
    with pytest.raises(report_links.LinkError) as e:
        report_links.open_link(conn, key)
    assert e.value.status_code == 410

    _, key = report_links.create_link(conn, report["id"], days=7, created_by="admin")
    store.delete_report(conn, report["id"])
    with pytest.raises(report_links.LinkError) as e:
        report_links.open_link(conn, key)
    assert e.value.status_code == 404 and report_links.list_links(conn, report["id"]) == []


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


def test_cron():
    assert meeting_schedule.cron("month", 10, 6) == "0 6 10 * *"
    assert meeting_schedule.cron("quarter", 5, 7) == "0 7 5 1,4,7,10 *"
    assert meeting_schedule.cron("ytd", 1, 0) == "0 0 1 * *"


INGEST = """
import pathlib
if pathlib.Path({flag!r}).exists():
    raise RuntimeError("the source is down")
db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute("CREATE OR REPLACE TABLE landing.sales AS SELECT DATE '2025-01-05' AS day, 5 AS amount")
"""


@pytest.fixture
def scheduled(tmp_path, monkeypatch):
    """A project whose one source can be made to fail, with a schedule and today set to 10 December 2026."""
    from havn.config import load_project
    from havn.engine.wizard.flows import new_source

    flag = tmp_path / "down"
    for path, text in {
        "project.yml": "name: shop\ndatabase:\n  path: warehouse.duckdb\n",
        "ingest/sales.py": INGEST.format(flag=str(flag)),
        "transform/gold/sales.sql": "@config materialized=table, schema=gold\n\nSELECT day, amount FROM landing.sales\n",
        "metrics/m.yml": yaml.safe_dump({"metrics": [{"name": "revenue", "model": "gold.sales", "measure": "SUM(amount)",
                                                      "time_dimension": "day"}]}),
    }.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    answer(tmp_path, "rev", "revenue", sources=["landing.sales"])
    monkeypatch.setattr(new_source, "connections",
                        lambda project_dir: {"shop": {"script": "ingest/sales.py", "tables": ["sales"]}})
    monkeypatch.setattr(meeting, "workspace_today", lambda config: dt.date(2026, 12, 10))
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    ensure_meta_table(conn)
    made = meeting_schedule.create(conn, tmp_path, load_project(tmp_path), title="T", company="C", period_kind="month",
                                   chosen=["rev"], day=10, hour=6, user="admin")
    conn.close()
    return tmp_path, made, flag


def _run(project: Path, name: str) -> dict:
    from havn.engine.scheduler import _run_job_task

    run = getattr(_run_job_task, "call_local", _run_job_task)
    return run(str(project), name)


def _reports(project: Path) -> list[dict]:
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        return [{**r, "failed": meeting.refresh_failed(conn, project, r)} for r in store.list_reports(conn)]
    finally:
        conn.close()


def test_the_job_loads_the_source_builds_and_drafts_the_closed_period(scheduled):
    project, made, _ = scheduled
    job = yaml.safe_load((project / "orchestration" / f"{made['job']}.yml").read_text())
    assert job["targets"] == ["ingest/sales.py", "gold.sales"] and job["schedules"] == ["0 6 10 * *"]
    assert job["timezone"] == "Europe/Oslo" and job["after"] == [f"meeting_report:{made['id']}"]
    assert _run(project, made["job"])["status"] == "success"
    (r,) = _reports(project)
    assert (r["period_start"], r["state"], r["refresh_status"]) == (dt.date(2026, 11, 1), "draft", "success")
    assert r["failed"] is None and r["schedule_id"] == made["id"]
    # Run again by hand the same morning: still one draft.
    _run(project, made["job"])
    assert len(_reports(project)) == 1


def test_a_failed_load_still_drafts_and_says_so_until_it_works(scheduled):
    project, made, flag = scheduled
    assert _run(project, made["job"])["status"] == "success"
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    store.delete_report(conn, store.list_reports(conn)[0]["id"])
    # The load that worked was the day before.
    conn.execute("UPDATE _havn.run_log SET started_at = started_at - INTERVAL 1 DAY, finished_at = finished_at - INTERVAL 1 DAY")
    conn.close()
    flag.touch()
    assert _run(project, made["job"])["status"] == "failure"
    (r,) = _reports(project)
    assert r["refresh_status"] == "failure" and r["failed"]["loaded_at"]
    flag.unlink()
    assert _run(project, made["job"])["status"] == "success"
    (r,) = _reports(project)
    assert r["refresh_status"] == "success" and r["failed"] is None


def test_a_job_that_cannot_be_planned_still_drafts(scheduled):
    project, made, _ = scheduled
    for a, b in (("one", "two"), ("two", "one")):
        (project / f"transform/gold/{a}.sql").write_text(f"@config materialized=table, schema=gold\n\nSELECT * FROM gold.{b}\n")
    with pytest.raises(Exception, match="(?i)cycle"):
        _run(project, made["job"])
    (r,) = _reports(project)
    assert r["refresh_status"] == "failure"


def test_an_unknown_after_entry_fails_the_job_and_names_itself(scheduled):
    project, made, _ = scheduled
    path = project / "orchestration" / f"{made['job']}.yml"
    path.write_text(path.read_text().replace("meeting_report:", "os.system:"))
    got = _run(project, made["job"])
    assert got["status"] == "failure" and "os.system" in got["error"]
    assert _reports(project) == []


def test_a_section_has_every_row_and_says_how_many_come_first(shop):
    """The names a chart leaves out are there for paper, and for the one who asks for them."""
    project, conn = shop
    conn.execute("INSERT INTO gold.sales SELECT DATE '2026-11-05', 'C' || i, i FROM range(20) t(i)")
    answer(project, "by", "revenue", dims=("customer",))
    table = one(shop, "by", "month:2026-11")["table"]
    assert (table["row_count"], len(table["rows"]), table["ends"]) == (22, 22, [10, 0])
    adding = [c["name"] for c in table["columns"] if c.get("adds")]
    assert adding == ["revenue"] and sum(r[-1] for r in table["rows"]) == one(shop, "by", "month:2026-11")["value"]
    answer(project, "few", "revenue", dims=("customer",), spec={"filters": [{"dimension": "customer", "op": "in", "value": ["A", "B"]}]})
    assert "ends" not in one(shop, "few", "month:2026-11")["table"]
