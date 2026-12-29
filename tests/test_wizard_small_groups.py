"""Numbers about so few people that they say something about each of them."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.ai import gate
from havn.engine.ai.spec import QuerySpec
from havn.engine.governance.viewer import on_page, unmasked
from havn.engine.semantic import MetricDef
from havn.engine.wizard import answers, house, small_groups

ADMIN = {"username": "kari", "role": "admin", "attributes": {}}
PAGE = on_page(ADMIN)
METRICS = {"overtime": MetricDef(name="overtime", model="gold.overtime", measure="SUM(overtime)", time_dimension="month",
                                 dimensions=["department"]),
           "owed": MetricDef(name="owed", model="gold.owed", measure="SUM(owed)", dimensions=["customer"])}
ANSWER = {"slug": "overtid", "title": {"nb": "Overtid"}, "spec": {"metrics": ["overtime"], "dimensions": ["department"]},
          "models": ["gold.overtime"], "sources": ["landing.shift"], "chart": {"type": "bar"},
          "drill": {"sql": "SELECT day, department, hours FROM landing.shift WHERE department IS NOT DISTINCT FROM $department ORDER BY day",
                    "params": ["department"], "measure_column": "hours", "aggregate": "sum"}}
OWED = {"slug": "skyldig", "spec": {"metrics": ["owed"], "dimensions": ["customer"]}, "models": ["gold.owed"], "sources": ["landing.invoice"]}
#: Department: how many people, with two shifts each.
STAFF = {"Lager": 7, "Butikk": 6, "Truck": 2}


@pytest.fixture
def db(tmp_path):
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    for schema in ("landing", "gold"):
        conn.execute(f"CREATE SCHEMA {schema}")
    conn.execute("CREATE TABLE landing.shift (day DATE, ansatt VARCHAR, department VARCHAR, hours DOUBLE)")
    for name, people in STAFF.items():
        for n in range(people):
            conn.executemany("INSERT INTO landing.shift VALUES (?, ?, ?, 1.5)",
                             [(f"2026-{m}-05", f"{name} {n}", name) for m in ("10", "11")])
    conn.execute("CREATE TABLE landing.invoice (customer VARCHAR, owed DOUBLE)")
    conn.execute("INSERT INTO landing.invoice VALUES ('Nes Bygg', 100)")
    conn.execute("CREATE VIEW gold.overtime AS SELECT date_trunc('month', day) AS month, department, sum(hours) AS overtime "
                 "FROM landing.shift GROUP BY ALL")
    conn.execute("CREATE VIEW gold.owed AS SELECT customer, owed FROM landing.invoice")
    gate.set_visibility(conn, "landing", "shift", {"day": True, "ansatt": False, "department": True, "hours": True}, "kari",
                        reasons={"ansatt": "name_person"})
    gate.set_visibility(conn, "landing", "invoice", {"customer": False, "owed": True}, "kari", reasons={"customer": "name_person"})
    yield conn
    conn.close()


def table(db, project, answer=ANSWER, user=PAGE):
    guarded = small_groups.guard(db, project, answer, user)
    return dict(answers.read_answer(db, guarded, METRICS, user, "nb")["rows"])


def test_a_department_of_two_is_not_shown_and_cannot_be_worked_out(db, tmp_path):
    # With one department missing the total would tell it, so the next smallest goes with it.
    assert table(db, tmp_path) == {"Lager": 21.0, "Butikk": None, "Truck": None}


def test_only_what_is_about_people_is_held_back(db, tmp_path):
    assert table(db, tmp_path, OWED) == {"Nes Bygg": 100.0}
    assert small_groups.RULE not in small_groups.guard(db, tmp_path, OWED, PAGE)


def test_the_workspace_chooses_the_number(db, tmp_path):
    house.save(tmp_path, {"smallest_group": 2})
    assert table(db, tmp_path)["Truck"] == 6.0
    house.save(tmp_path, {"smallest_group": 0})
    assert small_groups.RULE not in small_groups.guard(db, tmp_path, ANSWER, PAGE)
    for wrong in (-1, 101, True, "5"):
        with pytest.raises(house.HouseError):
            house.save(tmp_path, {"smallest_group": wrong})
    (tmp_path / "simple" / "settings.yml").write_text("smallest_group: mange\n")
    assert house.load(tmp_path)["smallest_group"] == 5


def test_an_administrator_who_asked_for_the_hidden_values_sees_them(db, tmp_path):
    assert table(db, tmp_path, user=unmasked(ADMIN))["Truck"] == 6.0


def test_it_holds_for_every_way_a_number_is_read(db, tmp_path):
    from havn.engine.dashboards.tiles import Reader

    guarded = small_groups.guard(db, tmp_path, ANSWER, PAGE)
    reader = Reader(db, guarded, METRICS, PAGE, locale="nb")
    assert dict(reader.parts()) == {"Lager": 21.0} and reader.few
    assert reader.total() == 45.0
    cells = {row[0]: row[1] for row in reader.table(None, tmp_path, "nb")["rows"]}
    assert cells["Truck"] == "For få til å vises" and cells["Lager"] == 21.0
    got = answers.read_answer(db, guarded, METRICS, PAGE, "nb")
    head = answers.headline(db, guarded, METRICS, PAGE, got, "nb", project_dir=tmp_path)
    assert head["value"] == 45.0 and head["count"] == 3 and head["of"]["count"] == 3 and head["covers"] == "Grupper på færre enn 5 personer vises ikke."
    monthly = {**guarded, "spec": {**ANSWER["spec"], "grain": "month"}}
    rows = answers.read_answer(db, monthly, METRICS, PAGE, "nb")["rows"]
    assert {r[1] for r in rows if r[2] is not None} == {"Lager"} and len(rows) == 6


def test_the_rows_behind_such_a_number_are_not_opened(db, tmp_path):
    guarded = small_groups.guard(db, tmp_path, ANSWER, PAGE)
    assert small_groups.few_behind(db, guarded, {"department": "Truck"}) == 5
    assert small_groups.few_behind(db, guarded, {"department": "Lager"}) is None
    assert small_groups.few_behind(db, OWED, {}) is None


def test_the_text_about_an_answer_is_not_given_them_either(db, tmp_path):
    spec = QuerySpec.from_dict(ANSWER["spec"])
    guarded = small_groups.guard(db, tmp_path, {**ANSWER, "comparison": {"by": "department", "period": "2026-11-01"}}, PAGE)
    assert guarded["comparison"] == {"period": "2026-11-01"}
    got = small_groups.hide(db, guarded, METRICS, spec, {"columns": ["department", "overtime"], "rows": [["Truck", 6.0], ["Lager", 21.0]]})
    assert got["rows"] == [["Truck", None], ["Lager", 21.0]]
