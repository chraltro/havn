"""Numbers about so few people that they say something about each of them."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.ai import gate
from havn.engine.ai.spec import QuerySpec
from havn.engine.governance.viewer import on_page, unmasked
from havn.engine.semantic import MetricDef
from havn.engine.wizard import house
from havn.engine.wizard.numbers import small_groups
from havn.engine.wizard.saved import answers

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
    from havn.engine.dashboards.reader import Reader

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
    # Seven people are enough for the number, and each shift behind it is still one person's.
    assert small_groups.few_behind(db, guarded, {"department": "Lager"}) == 5
    of_departments = small_groups.guard(db, tmp_path, PER_DEPARTMENT, PAGE)
    assert small_groups.few_behind(db, of_departments, {"department": "Lager"}) is None
    assert small_groups.few_behind(db, OWED, {}) is None


def test_the_text_about_an_answer_is_not_given_them_either(db, tmp_path):
    spec = QuerySpec.from_dict(ANSWER["spec"])
    guarded = small_groups.guard(db, tmp_path, {**ANSWER, "comparison": {"by": "department", "period": "2026-11-01"}}, PAGE)
    assert guarded["comparison"] == {"period": "2026-11-01"}
    got = small_groups.hide(db, guarded, METRICS, spec, {"columns": ["department", "overtime"], "rows": [["Truck", 6.0], ["Lager", 21.0]]})
    assert got["rows"] == [["Truck", None], ["Lager", 21.0]]


#: The same number, with the rows behind it read from a table with one row for each department and month.
PER_DEPARTMENT = {**ANSWER, "drill": {**ANSWER["drill"], "measure_column": "overtime",
                                      "sql": "SELECT month, department, overtime FROM gold.overtime WHERE department IS NOT DISTINCT FROM $department"}}


def test_a_table_with_one_row_per_department_is_counted_by_the_persons_it_is_made_of(db, tmp_path):
    assert table(db, tmp_path, PER_DEPARTMENT) == {"Lager": 21.0, "Butikk": None, "Truck": None}
    guarded = small_groups.guard(db, tmp_path, PER_DEPARTMENT, PAGE)
    assert small_groups.few_behind(db, guarded, {"department": "Lager"}) is None
    assert small_groups.few_behind(db, guarded, {"department": "Truck"}) == 5


def test_nothing_is_shown_when_it_cannot_be_told_who_a_person_is(db, tmp_path):
    db.execute("ALTER TABLE landing.shift RENAME COLUMN ansatt TO merke")
    gate.set_visibility(db, "landing", "shift", {"day": True, "merke": False, "department": True, "hours": True}, "kari", reasons={"merke": "name_health"})
    assert table(db, tmp_path) == {"Lager": None, "Butikk": None, "Truck": None}
    assert small_groups.few_behind(db, small_groups.guard(db, tmp_path, ANSWER, PAGE), {"department": "Lager"}) == 5


def test_rows_that_do_not_say_who_they_are_about_are_one_person_at_most(db, tmp_path):
    db.execute("UPDATE landing.shift SET ansatt = NULL WHERE department = 'Lager'")
    assert table(db, tmp_path)["Lager"] is None


def test_the_rows_a_number_is_added_up_from_decide_when_they_are_fewer_than_the_group(db, tmp_path):
    ill = {**ANSWER, "drill": {**ANSWER["drill"], "sql": ANSWER["drill"]["sql"].replace(" ORDER", " AND ansatt IN ('Lager 1', 'Lager 2') ORDER")}}
    assert table(db, tmp_path, ill)["Lager"] is None


COUNTED = {
    "a share of the total has not everybody behind it": (
        "SELECT s.department, SUM(s.hours) / MAX(t.h) AS share FROM landing.shift AS s CROSS JOIN (SELECT SUM(hours) AS h FROM landing.shift) AS t GROUP BY 1",
        {"Lager": 7, "Butikk": 6, "Truck": 2}),
    "through steps, a union and a list without copies": (
        "WITH a AS (SELECT * FROM landing.shift WHERE department <> 'Truck'), b AS (SELECT DISTINCT ansatt, department FROM landing.shift) "
        "SELECT department, COUNT(*) AS n FROM (SELECT department FROM a UNION ALL SELECT department FROM b) AS u GROUP BY ALL",
        {"Lager": 7, "Butikk": 6, "Truck": 2}),
    "a department with nobody in it": (
        "SELECT d.department, COUNT(s.ansatt) AS n FROM (VALUES ('Lager'), ('Kontor')) AS d(department) LEFT JOIN landing.shift AS s USING (department) GROUP BY 1",
        {"Lager": 7, "Kontor": 0}),
    "a table that is about nobody": ("SELECT customer AS department, owed FROM landing.other", None),
    "the newest day of all of them inside a column": (
        "SELECT department, SUM(CASE WHEN day = (SELECT MAX(x.day) FROM landing.shift AS x) THEN hours END) AS n FROM landing.shift GROUP BY 1",
        {"Lager": 7, "Butikk": 6, "Truck": 2}),
    "a figure of some of them inside a column": (
        "SELECT department, (SELECT SUM(x.hours) FROM landing.shift AS x WHERE x.department = 'Truck') AS n FROM landing.shift", "unknown"),
    "a figure of one of them inside a column": (
        "SELECT department, (SELECT SUM(x.hours) FILTER (WHERE x.ansatt = 'Truck 1') FROM landing.shift AS x) AS n FROM landing.shift", "unknown"),
    "persons in a query inside a column": (
        "SELECT o.customer AS department, (SELECT COUNT(*) FROM landing.shift AS s WHERE s.department = o.customer) AS n FROM landing.other AS o", "unknown"),
    "a list the rows are chosen from": (
        "SELECT o.customer AS department, SUM(o.owed) AS n FROM landing.other AS o WHERE o.owed > 0 AND o.customer IN "
        "(SELECT s.department FROM landing.shift AS s WHERE s.hours > 1) GROUP BY 1",
        {"Lager": 7, "Truck": 2}),
    "a list in a step, and every column": (
        "WITH who AS (SELECT DISTINCT department FROM landing.shift), o AS (SELECT * FROM landing.other WHERE customer IN (SELECT department FROM who)) "
        "SELECT customer AS department FROM o",
        {"Lager": 7, "Truck": 2}),
    "persons in a list the rows are not in": (
        "SELECT customer AS department FROM landing.other WHERE customer NOT IN (SELECT department FROM landing.shift)", "unknown"),
    "persons in one of two ways to be chosen": (
        "SELECT customer AS department FROM landing.other WHERE owed > 5 OR customer IN (SELECT department FROM landing.shift)", "unknown"),
    "a join on whatever is alike": ("SELECT department FROM landing.shift NATURAL JOIN landing.other", "unknown"),
    "two sets against each other": ("SELECT department FROM landing.shift EXCEPT SELECT customer FROM landing.other", "unknown"),
    "persons through a function": ("SELECT s.department FROM landing.other, LATERAL (SELECT * FROM landing.shift) AS s", "unknown"),
}


@pytest.mark.parametrize("sql, expected", COUNTED.values(), ids=COUNTED)
def test_persons_are_followed_through_a_query(db, sql, expected):
    from havn.engine.wizard.numbers import persons

    db.execute("CREATE TABLE landing.other (customer VARCHAR, owed DOUBLE)")
    db.execute("INSERT INTO landing.other VALUES ('Lager', 1), ('Truck', 1), ('Nes Bygg', 1)")
    known = persons.Behind(who={"landing.shift": "ansatt"})
    if expected == "unknown":
        with pytest.raises(persons.Unknown):
            persons.followed(sql, known)
        return
    tree, anybody = persons.followed(sql, known)
    assert anybody is (expected is not None)
    if expected:
        got = db.execute(f"SELECT department, {persons.count(known, 'g')} FROM ({tree.sql(dialect='duckdb')}) AS g").fetchall()
        assert dict(got) == expected


def test_a_control_says_only_that_it_agrees_when_a_group_is_too_small(db, tmp_path):
    (tmp_path / "metrics").mkdir()
    (tmp_path / "metrics" / "m.yml").write_text("metrics:\n  - {name: overtime, model: gold.overtime, measure: SUM(overtime), time_dimension: month, dimensions: [department]}\n")
    checks = [{"id": "control_shifts", "label": "Vakter i Truck", "status": "pass", "detail": "Begge gir 4"}]

    def shown(answer, user=PAGE):
        return answers.shown_checks(db, tmp_path, checks, answer, user, "nb")

    assert shown(ANSWER) == [{"id": "control_shifts", "label": "Vakter i Truck", "status": "pass"}]
    truck = {**ANSWER, "spec": {"metrics": ["overtime"], "filters": [{"dimension": "department", "op": "=", "value": "Truck"}]}}
    assert "detail" not in shown(truck)[0] and small_groups.keeps_back(db, tmp_path, truck, PAGE)
    house.save(tmp_path, {"smallest_group": 2})
    assert shown(ANSWER)[0]["detail"] == "Begge gir 4"


def test_a_number_put_together_by_hand_is_held_back_too(db, tmp_path):
    """From a table with a row for each month of one small department: many rows, and two persons."""
    from havn.engine.wizard.plans import by_hand

    db.execute("CREATE VIEW gold.truck AS SELECT month, sum(overtime) AS overtime FROM gold.overtime WHERE department = 'Truck' GROUP BY 1")
    metrics = {"truck": MetricDef(name="truck", model="gold.truck", measure="SUM(overtime)", time_dimension="month", dimensions=[])}
    for step in (None, "month"):
        drafted = {"slug": "", **by_hand.draft(db, tmp_path, metrics, PAGE, metric="truck", step=step, title="Truck", locale="nb")}
        guarded = small_groups.guard(db, tmp_path, drafted, PAGE)
        got = answers.read_answer(db, guarded, metrics, PAGE, "nb")
        assert got["rows"] and all(row[-1] is None for row in got["rows"])
        assert answers.headline(db, guarded, metrics, PAGE, got, "nb", project_dir=tmp_path)["value"] is None
        assert small_groups.keeps_back(db, tmp_path, drafted, PAGE, metrics)


def test_a_text_is_told_that_lines_are_kept_back_and_not_that_there_are_none(db, tmp_path):
    from havn.engine.wizard.texts import explain, facts

    db.execute("DELETE FROM landing.shift WHERE ansatt NOT LIKE '% 0' AND ansatt NOT LIKE '% 1'")
    given, _ = facts.facts(db, ANSWER, METRICS, PAGE, project_dir=tmp_path, locale="en", stand_ins=None)
    assert given["lines"] == [] and given["number_of_lines"] == given["lines_not_shown"] == 3
    assert given["now"][0]["value"] == "18"
    assert any(f.value == "3" and "kept back" in f.what for f in explain.listed(given, {}, "en"))


def test_a_group_is_as_small_as_it_is_for_whoever_reads(db, tmp_path):
    from havn.engine.row_policies import create_row_policy

    lise = on_page({"username": "lise", "role": "viewer", "attributes": {}})
    assert table(db, tmp_path, user=lise)["Lager"] == 21.0
    # Lise sees two of the seven in the warehouse, and the others are not said to be there.
    create_row_policy(db, schema_name="landing", table_name="shift", filter_sql="ansatt IN ('Lager 0', 'Lager 1')", applies_to_users=["lise"])
    guarded = small_groups.guard(db, tmp_path, ANSWER, lise)
    assert table(db, tmp_path, user=lise) == {"Lager": None} and small_groups.few_behind(db, guarded, {"department": "Lager"}) == 5
    assert table(db, tmp_path)["Lager"] == 21.0


PAY = [("Jonny", "Rørlegger", 612000, 11), ("Siv", "Rørlegger", 587000, 3), ("Ole", "Lærling", 318000, 24),
       ("Mia", "Kontor", 541000, 0), ("Per", "Rørlegger", 633000, 7), ("Eva", "Prosjektleder", 702000, 2)]
DAYS = {"days": MetricDef(name="days", model="landing.pay", measure="SUM(sykedager)", dimensions=["stilling", "navn"]),
        "most": MetricDef(name="most", model="landing.pay", measure="MAX(sykedager)", dimensions=["stilling"])}


def of_days(**spec):
    return {"slug": "sykedager", "spec": {"metrics": ["days"], "dimensions": [], **spec}, "models": ["landing.pay"], "sources": ["landing.pay"],
            "drill": {"sql": "SELECT stilling, sykedager FROM landing.pay", "params": [], "measure_column": "sykedager", "aggregate": "sum"}}


@pytest.fixture
def pay(tmp_path):
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.pay (navn VARCHAR, stilling VARCHAR, arslonn INTEGER, sykedager INTEGER)")
    conn.executemany("INSERT INTO landing.pay VALUES (?, ?, ?, ?)", PAY)
    gate.set_visibility(conn, "landing", "pay", {"navn": False, "stilling": True, "arslonn": False, "sykedager": True}, "geir",
                        reasons={"navn": "name_person", "arslonn": "name_pay"})
    yield conn
    conn.close()


def days(conn, project, **spec):
    guarded = small_groups.guard(conn, project, of_days(**spec), PAGE)
    return [r[-1] for r in answers.read_answer(conn, guarded, DAYS, PAGE, "nb")["rows"]]


def test_a_total_of_enough_people_is_shown_and_its_rows_are_not(pay, tmp_path):
    guarded = small_groups.guard(pay, tmp_path, of_days(), PAGE)
    assert days(pay, tmp_path) == [47]
    assert small_groups.few_behind(pay, guarded, {}) == 5
    assert small_groups.few_behind(pay, small_groups.guard(pay, tmp_path, of_days(), unmasked(ADMIN)), {}) is None


@pytest.mark.parametrize("stillinger, shown", [
    (["Rørlegger", "Kontor", "Prosjektleder"], False),  # 47 - 23 is the apprentice
    (["Lærling"], False),
    (["Rørlegger", "Kontor", "Prosjektleder", "Lærling"], True)])
def test_a_filter_does_not_tell_what_was_left_out(pay, tmp_path, stillinger, shown):
    got = days(pay, tmp_path, filters=[{"dimension": "stilling", "op": "in", "value": stillinger}])
    assert got == ([47] if shown else [None])


def test_a_filter_between_large_groups_is_fine(pay, tmp_path):
    pay.executemany("INSERT INTO landing.pay VALUES (?, 'Lager', 500000, 1)", [(f"L{n}",) for n in range(6)])
    assert days(pay, tmp_path, filters=[{"dimension": "stilling", "op": "in", "value": ["Lager"]}]) == [6]
    assert days(pay, tmp_path, filters=[{"dimension": "stilling", "op": "in", "value": ["Lager", "Lærling"]}]) == [None]


def test_lines_told_apart_by_stars_are_one_person_each(pay, tmp_path):
    assert set(days(pay, tmp_path, dimensions=["navn"])) == {None}


def test_the_most_days_anybody_was_ill_is_somebodys_own(pay, tmp_path):
    assert days(pay, tmp_path, metrics=["most"]) == [None]


def test_absence_is_suggested_hidden_wherever_people_and_their_pay_are_listed(pay):
    got = {c["column"]: c["reason"] for c in gate.detect_columns(pay, "landing", "pay")}
    assert got == {"navn": "name_person", "stilling": None, "arslonn": "name_pay", "sykedager": "name_health"}


WORK = {
    "silver/time.sql": "SELECT t.ansatt AS employee, t.oppdragsnr AS job, t.timer AS hours, a.stilling AS position, "
                       "t.timer * a.timekost AS cost, t.timer * a.timelonn AS pay FROM landing.timeliste AS t INNER JOIN landing.ansatte AS a ON a.ansatt = t.ansatt",
    "gold/job.sql": "SELECT i.oppdragsnr AS job, t.position AS position, SUM(t.hours) AS hours, SUM(t.cost) AS cost, SUM(t.pay) AS pay, "
                    "ANY_VALUE(i.belop) AS sold FROM landing.oppdrag AS i INNER JOIN silver.time AS t ON t.job = i.oppdragsnr GROUP BY 1, 2",
}


@pytest.fixture
def work(tmp_path):
    """A firm of four, where one or two have been on each job."""
    (tmp_path / "project.yml").write_text("name: rør\n", encoding="utf-8")
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    for schema in ("landing", "silver", "gold"):
        conn.execute(f"CREATE SCHEMA {schema}")
    conn.execute("CREATE TABLE landing.timeliste (ansatt VARCHAR, oppdragsnr VARCHAR, timer DOUBLE)")
    conn.execute("INSERT INTO landing.timeliste VALUES ('Siv', 'A', 10), ('Per', 'A', 5), ('Siv', 'B', 8)")
    conn.execute("CREATE TABLE landing.ansatte (ansatt VARCHAR, stilling VARCHAR, timekost DOUBLE, timelonn DOUBLE)")
    conn.execute("INSERT INTO landing.ansatte VALUES ('Siv', 'Rørlegger', 500, 300), ('Per', 'Lærling', 300, 200)")
    conn.execute("CREATE TABLE landing.oppdrag (oppdragsnr VARCHAR, belop DOUBLE)")
    conn.execute("INSERT INTO landing.oppdrag VALUES ('A', 9000), ('B', 3000)")
    for path, sql in WORK.items():
        folder, name = path.split("/")
        (tmp_path / "transform" / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / "transform" / path).write_text(f"@config materialized=table, schema={folder}\n\n{sql}\n", encoding="utf-8")
        conn.execute(f"CREATE VIEW {folder}.{name[:-4]} AS {sql}")
    gate.set_visibility(conn, "landing", "timeliste", {"ansatt": False, "oppdragsnr": True, "timer": True}, "kari", reasons={"ansatt": "name_person"})
    gate.set_visibility(conn, "landing", "ansatte", {"ansatt": False, "stilling": True, "timekost": True, "timelonn": True}, "kari",
                        reasons={"ansatt": "name_person"})
    yield conn
    conn.close()


def of_job(measure: str, by: str, **spec) -> tuple[dict, dict]:
    metric = MetricDef(name="n", model="gold.job", measure=measure, dimensions=["job", "position"])
    return {"slug": "n", "spec": {"metrics": ["n"], "dimensions": [by], **spec}, "models": ["gold.job", "silver.time"],
            "sources": ["landing.timeliste", "landing.ansatte", "landing.oppdrag"]}, {"n": metric}


@pytest.mark.parametrize("measure, by, shown", [
    ("SUM(sold) - SUM(cost)", "job", True),
    ("SUM(hours)", "job", True),
    # What is said of a person, what each is paid, and the most of anybody are theirs.
    ("SUM(hours)", "position", False),
    ("SUM(pay)", "job", False),
    ("MAX(hours)", "job", False),
])
def test_what_was_earned_on_a_job_is_not_about_the_two_who_did_it(work, tmp_path, measure, by, shown):
    answer, metrics = of_job(measure, by)
    rows = answers.read_answer(work, small_groups.guard(work, tmp_path, answer, PAGE), metrics, PAGE, "nb")["rows"]
    assert len(rows) == 2 and all((v is not None) == shown for _, v in rows)


def test_a_filter_on_what_is_said_of_a_person_counts_them_again(work, tmp_path):
    answer, metrics = of_job("SUM(hours)", "job", filters=[{"dimension": "position", "op": "=", "value": "Lærling"}])
    rows = answers.read_answer(work, small_groups.guard(work, tmp_path, answer, PAGE), metrics, PAGE, "nb")["rows"]
    assert rows == [["A", None]] or rows == [("A", None)]


def test_a_list_of_work_that_has_absence_too_is_about_persons(work, tmp_path):
    work.execute("ALTER TABLE landing.timeliste ADD COLUMN sykdom DOUBLE")
    answer, metrics = of_job("SUM(hours)", "job")
    rows = answers.read_answer(work, small_groups.guard(work, tmp_path, answer, PAGE), metrics, PAGE, "nb")["rows"]
    assert all(v is None for _, v in rows)
