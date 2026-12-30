"""What is shown in each part of a meeting report, every version of it, its Excel file, and a report made from a dashboard."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from havn.engine import meeting_store as store
from havn.engine.dashboards import store as dashboards
from havn.engine.wizard.meetings import meeting, meeting_text, report_layout, report_tiles
from havn.engine.wizard.numbers import periods
from tests.test_simple_api import SLUG, h, world  # noqa: F401 - fixture
from tests.test_simple_reports import c, make, prepare, read, share, team  # noqa: F401 - fixtures
from tests.test_wizard_meeting import METRICS, answer, one, shop  # noqa: F401 - fixture

NOVEMBER = "month:2026-11"


def choose(c, who, rid, **choices):  # noqa: F811
    r = c.patch(f"/api/simple/reports/{rid}", json={"choices": choices}, headers=who)
    assert r.status_code == 200, r.text
    return read(c, who, rid)


def section_with(c, who, rid, **choice) -> dict:  # noqa: F811
    return choose(c, who, rid, sections={SLUG: choice})["sections"][0]


def test_each_section_shows_what_was_chosen_and_the_usual_comes_back(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    usual = read(c, ed, rid)["sections"][0]
    assert usual["about"].startswith("The invoiced amount") and usual["numbers"]["rows"]
    assert usual["choices"] == {**report_layout.SECTION, "ore": False} and all(usual["can"][k] for k in ("about", "chart", "table", "checks", "all_rows", "lines"))
    s = section_with(c, ed, rid, title=" Sales  by customer ", about="", chart=False, checks=False)
    assert (s["title"], s["about"], s["chart"], s["picture"], s["checks"], s["checks_off"]) == ("Sales by customer", None, None, None, [], True)
    assert "numbers" not in s and s["usual"]["title"] == usual["title"]
    assert "table" not in section_with(c, ed, rid, table=False)
    back = section_with(c, ed, rid, title=None, about=None, chart=None, checks=None, table=None)
    assert back == usual
    rows = section_with(c, ed, rid, all_rows=True)["table"]["rows"]
    assert sum(row[1] is not None for row in rows) == 17 and len(rows) > 17, "with those who only bought before"


def test_a_check_that_fails_is_shown_whatever_was_chosen():
    s = {"slug": "a", "title": "A", "checks": [{"id": "x", "label": "X", "status": "fail"}]}
    content = {"locale": "en", "sections": [s]}
    choices = {"sections": {"a": {"checks": False}}}
    assert report_layout.laid_out(content, choices, draft=False)["sections"][0]["checks"] == s["checks"]
    s["checks"][0]["status"] = "warn"
    assert report_layout.laid_out(content, choices, draft=False)["sections"][0]["checks"] == []


def test_a_choice_that_is_not_one_is_refused(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    for choices in ({"sections": {"other": {"chart": False}}}, {"sections": {SLUG: {"title": "x" * 121}}}, {"colour": "red"},
                    {"sections": {SLUG: {"notes": {"not a key": "x"}}}}, {"sections": {SLUG: {"notes": {"0" * 12: "x" * 301}}}}):
        assert c.patch(f"/api/simple/reports/{rid}", json={"choices": choices}, headers=ed).status_code in (400, 422), choices
    assert c.patch(f"/api/simple/reports/{rid}", json={"choices": {"author": "x"}}, headers=h(team, "vi")).status_code == 403


def test_a_choice_does_not_make_the_words_out_of_date(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    before = read(c, ed, rid)
    after = choose(c, ed, rid, sections={SLUG: {"chart": False, "all_rows": True}})
    assert (after["digest"], after["figures"]) == (before["digest"], before["figures"])


def test_a_comment_stands_beside_its_line_and_is_frozen_with_it(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    s = section_with(c, ed, rid, lines=True)
    assert len(s["keys"]) == len(s["table"]["rows"]) == len(s["notes"])
    s = section_with(c, ed, rid, notes={s["keys"][1]: "Paid\u0000 late"})
    assert s["notes"][:3] == ["", "Paid late", ""]
    ready = prepare(c, ed, rid)["sections"][0]
    assert ready["notes"][1] == "Paid late" and "keys" not in ready and "choices" not in ready and "can" not in ready
    _, key = share(c, ed, rid)
    assert c.get(f"/api/simple/shared/{key}").json()["sections"][0]["notes"][1] == "Paid late"


def test_every_part_can_be_left_out(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    s = read(c, ed, rid)["sections"][0]
    assert s["can"]["figure"] and s["can"]["compared"] and s["changes"]
    names, width = [col["name"] for col in s["columns"]], len(s["table"]["columns"])
    assert len(names) == width - 1, "the first says what each line is"
    s = section_with(c, ed, rid, compared=False)
    assert s["changes"] == [] and not [col for col in s["table"]["columns"] if col["name"].startswith("was")]
    assert all(len(row) == len(s["table"]["columns"]) for row in s["table"]["rows"])
    s = section_with(c, ed, rid, compared=True, without=[names[0]], ore=True)
    assert names[0] not in [col["name"] for col in s["table"]["columns"]] and names[0] in [col["name"] for col in s["columns"]]
    assert s["look"]["amounts"] == "ore" and all(len(row) == width - 1 for row in s["table"]["rows"])
    s = section_with(c, ed, rid, figure=False, paper_rows=False, compared=False)
    assert s["figure_off"] and s["value"] is None and s["paper_rows"] is False
    # The words of the draft are about the same figures whatever is shown of them.
    ready = prepare(c, ed, rid)["sections"][0]
    assert ready["value"] is None and names[0] not in [col["name"] for col in ready["table"]["columns"]]
    url = f"/api/simple/reports/{rid}"
    assert names[0] not in _text(c.get(f"{url}/excel", headers=ed).content)


def test_the_whole_report_can_have_every_amount_in_full(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    body = choose(c, ed, rid, ore=True)
    assert body["ore"] is True and body["sections"][0]["look"]["amounts"] == "ore" and body["sections"][0]["choices"]["ore"]
    assert (section_with(c, ed, rid, ore=False).get("look") or {}).get("amounts") is None
    assert prepare(c, ed, rid)["ore"] is True


def test_names_hidden_from_a_link_are_not_in_a_chart_whose_table_was_turned_off(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    names = [row[0] for row in read(c, ed, rid)["sections"][0]["table"]["rows"]]
    s = section_with(c, ed, rid, table=False)
    assert "table" not in s and names[0] in json.dumps(s["picture"], ensure_ascii=False)
    prepare(c, ed, rid)
    _, key = share(c, ed, rid)
    r = c.get(f"/api/simple/shared/{key}")
    assert not [n for n in names if n in r.text] and "table" not in r.json()["sections"][0]
    book = c.get(f"/api/simple/shared/{key}/excel")
    assert book.status_code == 200 and not [n for n in names if n in _text(book.content)]


def test_every_time_it_was_prepared_can_be_read_again(c, team):  # noqa: F811
    ed = h(team, "ed")
    url = f"/api/simple/reports/{make(c, ed)}"
    rid = url.rsplit("/", 1)[1]
    c.patch(url, json={"summary": "First"}, headers=ed)
    prepare(c, ed, rid)
    c.post(f"{url}/reopen", headers=ed)
    choose(c, ed, rid, sections={SLUG: {"title": "Renamed"}})
    c.patch(url, json={"summary": "Second"}, headers=ed)
    body = prepare(c, ed, rid)
    assert [v["version"] for v in body["versions"]] == [2, 1]
    old = c.get(f"{url}?version=1", headers=ed).json()
    assert (old["summary"], old["state"], old["version"]) == ("First", "ready", 1) and old["sections"][0]["title"] != "Renamed"
    assert old["prepared_at"] == body["versions"][1]["prepared_at"] < body["prepared_at"]
    assert c.get(f"{url}?version=3", headers=ed).status_code == 404
    assert c.get(f"{url}?version=1", headers=h(team, "vi")).status_code == 200
    # Dropping changes brings back what was chosen as well.
    c.post(f"{url}/reopen", headers=ed)
    choose(c, ed, rid, sections={SLUG: {"title": "Third"}})
    assert c.post(f"{url}/restore", headers=ed).json()["sections"][0]["title"] == "Renamed"
    c.post(f"{url}/reopen", headers=ed)
    assert read(c, ed, rid)["sections"][0]["title"] == "Renamed"
    c.delete(url, headers=ed)
    from havn.server.deps import get_shared_conn

    assert store.list_versions(get_shared_conn().cursor(), rid) == []


def test_whose_name_stands_on_it(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    assert read(c, ed, rid)["author"] is None, "a user name is no name"
    assert choose(c, ed, rid, author="Ingrid Berg")["author"] == "Ingrid Berg"
    assert prepare(c, ed, rid)["author"] == "Ingrid Berg"
    _, key = share(c, ed, rid)
    assert c.get(f"/api/simple/shared/{key}").json()["author"] == "Ingrid Berg"


def test_a_draft_is_by_whoever_made_it_and_not_by_whoever_reads_it(c, team):  # noqa: F811
    from havn.server.deps import get_shared_conn
    from havn.together.auth import update_user

    cur = get_shared_conn().cursor()
    update_user(cur, "ed", display_name="Edel Dahl")
    try:
        rid = make(c, h(team, "ed"))
        assert {read(c, h(team, who), rid)["author"] for who in ("ed", "admin")} == {"Edel Dahl"}
        assert prepare(c, h(team, "admin"), rid)["author"] == "Edel Dahl"
    finally:
        update_user(cur, "ed", display_name="ed")


@pytest.mark.parametrize("said, whose", [
    ("Revenue was 5 kr. Nordlys AS was largest.", "model"), ("Revenue was 5 kr. Nordlys AS was largest in May.", "both"),
    ("We are happy with this month.", "person"),
])
def test_who_wrote_the_words(said, whose):
    drafts = {"texts": {"a": {"text": "Revenue was 5 kr. [customer 1] was largest.", "figures": {"a": "1"}}}}
    kept = meeting_text.taken_over(drafts, {"a": said}, None)
    content = {"summary": "", "sections": [{"slug": "a", "comment": said}, {"slug": "b", "comment": ""}]}
    assert meeting_text.who_wrote(content, kept) == whose
    content["sections"][1]["comment"] = "Mine."
    assert meeting_text.who_wrote(content, kept) == ("person" if whose == "person" else "both")
    assert "Nordlys" not in json.dumps(kept)


def _text(book: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(book)) as z:
        return "".join(z.read(n).decode() for n in z.namelist())


def test_the_report_in_excel_has_a_sheet_for_each_part(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed, title="Møterapport", company="Nordlys & Co")
    choose(c, ed, rid, author="Ingrid Berg", appendix={"checks": True})
    prepare(c, ed, rid)
    r = c.get(f"/api/simple/reports/{rid}/excel", headers=ed)
    assert r.status_code == 200 and "M%C3%B8terapport%2C%20november%202026%2C%20Nordlys%20%26%20Co.xlsx" in r.headers["content-disposition"]
    said = _text(r.content)
    for text in ("Overview", "1. Revenue per customer per mont", "Nordlys &amp; Co. Møterapport, November 2026", "Ingrid Berg", "<v>1230111.78", "Checks"):
        assert text in said, text
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert len([n for n in z.namelist() if n.startswith("xl/worksheets/sheet")]) == 3
    assert c.get(f"/api/simple/reports/{rid}/excel").status_code == 401


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def test_the_table_says_what_each_line_was_before(shop):  # noqa: F811
    project, conn = shop
    conn.execute("INSERT INTO gold.sales VALUES (DATE '2026-10-05', 'Gone', 70)")
    answer(project, "rev", "revenue", dims=("customer",))
    s = one(shop, "rev", NOVEMBER)
    assert s["table"]["rows"] == [["A", 150.0], ["B", 60.0]], "the figures and their digest stay as they were"
    shown = report_layout.laid_out({"locale": "en", "sections": [s]}, None, draft=False)["sections"][0]["table"]
    assert [col.get("label") for col in shown["columns"][2:]] == ["October 2026", "November 2025"]
    # A name that is gone moved the most.
    assert shown["rows"] == [["A", 150.0, 100.0, 100.0], ["B", 60.0, 10.0, 10.0], ["Gone", None, 70.0, None]]


def test_the_budget_stands_among_the_comparisons(shop):  # noqa: F811
    import yaml

    project, conn = shop
    conn.execute("CREATE TABLE gold.plan AS SELECT day, customer, amount, amount * 2 AS budget FROM gold.sales")
    more = [{"name": n, "model": "gold.plan", "measure": f"SUM({col})", "time_dimension": "day", "dimensions": ["customer"]}
            for n, col in (("sold", "amount"), ("budget", "budget"))]
    (project / "metrics" / "m.yml").write_text(yaml.safe_dump({"metrics": [*METRICS["metrics"], *more]}))
    answer(project, "plan", "sold", dims=("customer",), models=["gold.plan"], spec={"metrics": ["sold", "budget"]})
    held = {"value": 420.0, "difference": -210.0, "percent": -50.0, "actual": 210.0, "label": None, "budget_label": None}
    found = one(shop, "plan", NOVEMBER)
    assert found["budget"] == {**held, "deviates": False} and found["changes"]
    # A budget for some of the months only is not held against all of them.
    conn.execute("UPDATE gold.plan SET budget = NULL WHERE day < DATE '2026-07-01'")
    assert one(shop, "plan", "ytd:2026-11")["budget"] is None
    answer(project, "rev", "revenue")
    assert one(shop, "rev", NOVEMBER)["budget"] is None


def test_the_month_before_is_not_there_twice(shop):  # noqa: F811
    import yaml

    project, conn = shop
    conn.execute("CREATE TABLE gold.beside AS SELECT day, customer, amount, lag(amount) OVER (PARTITION BY customer ORDER BY day) AS before FROM gold.sales "
                 "WHERE day >= DATE '2026-01-01'")
    more = [{"name": n, "model": "gold.beside", "measure": f"SUM({n})", "time_dimension": "day", "dimensions": ["customer"]} for n in ("amount", "before")]
    (project / "metrics" / "m.yml").write_text(yaml.safe_dump({"metrics": [*METRICS["metrics"], *more]}))
    answer(project, "beside", "amount", dims=("customer",), models=["gold.beside"], spec={"metrics": ["amount", "before"]})
    s = one(shop, "beside", NOVEMBER)
    assert s["changes"][0]["kind"] == "previous" and [r[1:] for r in s["table"]["rows"]] == [[150.0, 100.0], [60.0, 10.0]]
    columns = report_layout.laid_out({"locale": "en", "sections": [s]}, None, draft=False)["sections"][0]["table"]["columns"]
    assert "was_previous" not in [col["name"] for col in columns]


@pytest.mark.parametrize("apart", ["amount - budget", "budget - amount"])
def test_a_deviation_is_not_held_against_the_budget_once_more(shop, apart):  # noqa: F811
    import yaml

    project, conn = shop
    conn.execute("CREATE TABLE gold.plan AS SELECT day, customer, amount, amount * 2 AS budget FROM gold.sales")
    more = [{"name": n, "model": "gold.plan", "measure": f"SUM({col})", "time_dimension": "day", "dimensions": ["customer"]}
            for n, col in (("sold", "amount"), ("budget", "budget"), ("deviation", apart))]
    (project / "metrics" / "m.yml").write_text(yaml.safe_dump({"metrics": [*METRICS["metrics"], *more]}))
    answer(project, "gap", "deviation", dims=("customer",), models=["gold.plan"], spec={"metrics": ["deviation", "sold", "budget"]},
           labels={"en": {"deviation": "Deviation", "sold": "Sold", "budget": "Budget"}})
    found = one(shop, "gap", NOVEMBER)
    assert abs(found["value"]) == 210.0
    assert found["budget"] == {"value": 420.0, "difference": -210.0, "percent": -50.0, "actual": 210.0, "label": "Sold",
                               "budget_label": "Budget", "deviates": True}
    # The page of the answer has the same amounts, and neither holds one month's deviation against another's.
    from havn.engine.semantic import load_metrics
    from havn.engine.wizard.saved import answers

    metrics, saved = load_metrics(project)[0], answers.load_answer(project, "gap")
    user = {"username": "a", "role": "admin"}
    head = answers.headline(conn, saved, metrics, user, answers.read_answer(conn, saved, metrics, user, "en"), "en")
    assert head["budget"]["deviates"] and head["budget"]["actual"] == abs(head["value"]) == head["budget"]["value"] / 2 and (head["previous"], head["previous_period"]) == (None, None)
    assert found["changes"] == [] and not any(col["name"].startswith("was") for col in found["table"]["columns"])


def test_what_was_prepared_before_versions_were_kept_is_the_first(shop):  # noqa: F811
    from havn.engine.migrations import _0015_report_choices

    _, conn = shop
    p = periods.parse_period(NOVEMBER)
    made = [store.create_report(conn, title=t, company="C", period_kind=p.kind, period_start=p.start, period_end=p.end, answers=["rev"],
                                created_by="a")["id"] for t in ("Ready", "Draft")]
    store.freeze(conn, made[0], {"title": "Ready"}, "a")
    conn.execute("DROP TABLE _havn.meeting_report_versions")
    for _ in range(2):
        _0015_report_choices.up(conn, None)
        assert [v["version"] for v in store.list_versions(conn, made[0])] == [1] and store.list_versions(conn, made[1]) == []
    assert store.get_version(conn, made[0], 1)["content"] == {"title": "Ready"}


# ---------------------------------------------------------------------------
# From a dashboard
# ---------------------------------------------------------------------------


@pytest.fixture
def board(c, team):  # noqa: F811
    """A dashboard with a chart of its own, an answer with a name of its own, and the same answer again."""
    from havn.server.deps import get_shared_conn

    cur = get_shared_conn().cursor()
    place = {"w": 6, "h": 5}
    sql = "SELECT date_trunc('month', invoice_date) AS month, sum(amount_ex_vat) AS revenue FROM bronze.acc_invoice GROUP BY 1 ORDER BY 1"
    named = "SELECT customer_name, count(*) AS n FROM bronze.acc_customer GROUP BY 1 ORDER BY 1"
    did = dashboards.create(cur, "Board pack", user="ed", settings={"simple": True, "period": "2026-10"}, widgets=[
        {"widget_type": "chart", "chart_type": "bar", "title": "My own chart", "sql_query": sql, "config": {}, "position": {"x": 0, "y": 0, **place}},
        {"widget_type": "chart", "chart_type": "bar", "title": "Customers", "source": "answer", "source_ref": SLUG, "config": {}, "position": {"x": 0, "y": 9, **place}},
        {"widget_type": "table", "title": "Names", "sql_query": named, "config": {}, "position": {"x": 0, "y": 18, **place}},
        {"widget_type": "chart", "chart_type": "bar", "source": "answer", "source_ref": SLUG, "config": {}, "position": {"x": 0, "y": 27, **place}},
        {"widget_type": "text", "title": "", "config": {"content": "Hello"}, "position": {"x": 0, "y": 36, **place}},
    ])
    yield did
    dashboards.delete(cur, did)


def test_a_report_can_start_from_a_dashboard(c, team, board):  # noqa: F811
    ed = h(team, "ed")
    first = c.get(f"/api/simple/reports/new?board={board}", headers=ed).json()
    assert (first["title"], first["period"]) == ("Board pack", "month:2026-10")
    assert {"id": board, "title": "Board pack"} in first["boards"]
    chosen = [a for a in first["answers"] if a["selected"]]
    assert [a["title"] for a in chosen] == ["My own chart", "Customers", "Names"] and chosen[1]["slug"] == SLUG
    assert c.get(f"/api/simple/reports/new?board={board}&period=2026-09", headers=ed).json()["period"] == "month:2026-09"
    rid = make(c, ed, period=first["period"], answers=[a["slug"] for a in chosen], choices={"sections": {SLUG: {"title": "Customers"}}})
    own, answered, names = read(c, ed, rid)["sections"]
    assert (own["title"], own["kind"], own["checks"], own["tile"]["form"]) == ("My own chart", "tile", [], "chart")
    assert own["tile"]["result"]["rows"] and own["numbers"]["rows"] == own["tile"]["result"]["rows"]
    assert answered["title"] == "Customers" and "relations" not in own and "columns_read" not in own
    ready = prepare(c, ed, rid)
    assert ready["sections"][0]["tile"] == own["tile"]
    # The names are hidden from links, and what a query does with them cannot be told: that part is left out.
    _, key = share(c, ed, rid)
    page = c.get(f"/api/simple/shared/{key}").json()
    assert [s.get("problem") for s in page["sections"]] == [None, None, "withheld"]
    assert names["tile"]["result"]["rows"][0][0] not in json.dumps(page, ensure_ascii=False)


def test_a_part_that_is_on_no_dashboard_the_person_may_open_is_refused(c, team, board):  # noqa: F811
    ed = h(team, "ed")
    for ref in ("@tile:x/y", f"@tile:{board}/x", "@tile:", f"@tile:{board}"):
        r = c.post("/api/simple/reports", json={"period": NOVEMBER, "answers": [ref]}, headers=ed)
        assert r.status_code == 400, ref


@pytest.mark.parametrize("period, today, expected", [
    ("2026-10", "2026-12-10", "month:2026-10"), ("2026-12", "2026-12-10", None), ("2026-Q3", "2026-12-10", "quarter:2026-07"),
    ("2026", "2026-12-10", "ytd:2026-11"), ("2025", "2026-12-10", "ytd:2025-12"), ("this_year", "2026-12-10", "ytd:2026-11"),
    ("last_year", "2026-12-10", "ytd:2025-12"), ("last12", "2026-12-10", None), (None, "2026-12-10", None),
    ("2026-01-01_2026-10-31", "2026-12-10", "ytd:2026-10"), ("2026-03-05_2026-04-02", "2026-12-10", None),
])
def test_the_period_of_the_dashboard_becomes_the_reports(period, today, expected):
    import datetime as dt

    found = report_tiles.closed_period(period, dt.date.fromisoformat(today))
    assert (found.id if found else None) == expected
    if found:
        assert periods.parse_period(found.id) == found


def test_the_next_report_of_a_schedule_looks_like_the_last(shop):  # noqa: F811
    choices = {"author": "A", "sections": {"rev": {"chart": False, "notes": {"0" * 12: "x"}}, "b": {"notes": {}}}}
    assert report_layout.lasting(choices) == {"author": "A", "sections": {"rev": {"chart": False}}}
    p = meeting.Period("month", *[__import__("datetime").date(2026, m, 1) for m in (10, 11)])
    store.create_report(shop[1], title="T", company="C", period_kind=p.kind, period_start=p.start, period_end=p.end, answers=["rev"],
                        created_by="a", schedule_id="p1", choices=choices)
    assert store.newest_choices(shop[1], "p1") == choices and store.newest_choices(shop[1], "p2") is None


def test_a_long_table_from_a_dashboard_shows_as_many_lines_as_the_others():
    def shown(rows, **choice):
        tile = {"form": "table", "result": {"columns": ["n"], "column_types": ["INTEGER"], "rows": [[i] for i in range(rows)], "truncated": False}}
        content = {"locale": "en", "sections": [{"slug": "@tile:d/w", "title": "T", "kind": "tile", "problem": None, "tile": tile, "checks": []}]}
        s = report_layout.laid_out(content, {"sections": {"@tile:d/w": choice}}, draft=True)["sections"][0]
        got = s["tile"]["result"]
        return len(got["rows"]), got.get("row_count"), s["can"]["all_rows"]

    assert shown(770) == (10, 770, True)
    assert shown(770, all_rows=True) == (770, None, True)
    assert shown(12) == (12, None, False)


def test_a_number_in_a_report_opens_its_rows_for_who_may_read_it(c, team):  # noqa: F811
    ed = h(team, "ed")
    rid = make(c, ed)
    section = read(c, ed, rid)["sections"][0]
    params = section["drill"]["params"]
    assert section["metric"] in section["drill"]["opens"] and params
    columns = [x["name"] for x in section["table"]["columns"]]
    row = next(r for r in section["table"]["rows"] if r[columns.index(section["metric"])])
    asked = {p: section["drill"]["period"] if p == "period" else row[columns.index(p)] for p in params}
    got = c.get(f"/api/simple/reports/{rid}/drill/{SLUG}", params=asked, headers=ed)
    assert got.status_code == 200, got.text
    assert got.json()["aggregate_value"] == pytest.approx(row[columns.index(section["metric"])]) and got.json()["row_count"] > 0
    assert c.get(f"/api/simple/reports/{rid}/drill/not-in-it", params=asked, headers=ed).status_code == 404
    assert c.get(f"/api/simple/reports/{rid}/drill/{SLUG}", params=asked).status_code in (401, 403)
    # Who has the link has the report and not the books behind it.
    prepare(c, ed, rid)
    shared = share(c, ed, rid)
    assert "drill" not in json.dumps(shared if isinstance(shared, dict) else {})


def test_a_column_with_an_earlier_period_opens_that_one():
    section = {"slug": "a", "kind": "period", "problem": None, "period": None,
               "changes": [{"kind": "previous", "period": {"start": "2026-10-01", "end": "2026-11-01"}}, {"kind": "year_ago", "period": {"start": "2025-11-01", "end": "2025-12-01"}}]}
    monthly = {"spec": {"grain": "month", "metrics": ["m"]}, "drill": {"sql": "SELECT 1 AS m", "params": ["period"], "measure_column": "m"}}
    got = meeting.opens(monthly, section, periods.parse_period(NOVEMBER))
    assert (got["period"], got["was"]) == ("2026-11-01", {"was_previous": "2026-10-01", "was_year_ago": "2025-11-01"})
    # Three months are no one month, so their sum has no one step to open.
    quarter = periods.parse_period("quarter:2026-10")
    assert meeting.opens(monthly, {**section, "changes": []}, quarter)["period"] is None
    assert meeting.opens({**monthly, "drill": {}}, section, quarter) is None
    assert meeting.opens(monthly, {**section, "problem": "hidden"}, quarter) is None


def _of_board(tile: dict, **choice) -> dict:
    content = {"locale": "en", "sections": [{"slug": "@tile:d/w", "title": "T", "kind": "tile", "problem": None, "tile": tile, "checks": []}]}
    return report_layout.numbered(report_layout.laid_out(content, {"sections": {"@tile:d/w": choice}}, draft=False)["sections"][0], "en")


def test_the_end_of_the_report_has_the_whole_table_and_its_totals():
    result = {"columns": ["city", "sold", "share_pct"], "column_types": ["VARCHAR", "DECIMAL(18,2)", "DOUBLE"],
              "rows": [[f"C{i}", "10.50", 5.0] for i in range(55)], "truncated": False}
    s = _of_board({"form": "table", "config": {"showSummary": True}, "result": result})
    # The part shows the first lines, with what all of them add up to.
    assert len(s["tile"]["result"]["rows"]) == 10 and s["tile"]["result"]["sums"] == [None, 577.5, None]
    assert len(s["numbers"]["rows"]) == 55
    assert [col.get("adds") for col in s["numbers"]["columns"]] == [None, True, None]
    assert not {"cut_short", "figures_at_end", "sums"} & set(s)
    # One that shows every line is not there twice, and one nobody asked for a total has none.
    assert "numbers" not in _of_board({"form": "table", "config": {}, "result": {**result, "rows": result["rows"][:12]}})
    assert "sums" not in _of_board({"form": "table", "config": {}, "result": result})["tile"]["result"]


def test_the_numbers_behind_a_chart_are_written_as_the_chart_writes_them():
    result = {"columns": ["step", "amount"], "column_types": ["VARCHAR", "DOUBLE"], "rows": [["a", 1000.0], ["b", 2000.0]], "truncated": False, "adds": ["amount"]}
    s = _of_board({"form": "chart", "chart_type": "bar", "config": {"numberFormat": "#,##0,", "bgColor": "#fff"}, "result": result})
    assert s["numbers"]["written"] == {"numberFormat": "#,##0,"} and s["numbers"]["columns"][1]["adds"]
    # The bars of a waterfall lead to its last one.
    s = _of_board({"form": "chart", "chart_type": "waterfall", "config": {}, "result": result})
    assert not any(col.get("adds") for col in s["numbers"]["columns"])
