"""Models about one thing become one: what is found, what is refused, what a decision moves, and that it can be undone."""

from __future__ import annotations

import time

import duckdb
import pytest

from havn.engine.tidy import find
from havn.engine.tidy.conditions import can_have, conditions, with_condition
from havn.engine.transform import run_transform
from tests.test_ask import FakeProvider
from tests.test_simple_api import scaffold, serve

HEAD = "@config materialized=table, schema={s}\n@description {about}\n@grain {key}\n"
LAND = "FROM landing.jobs AS j"
MODELS = {
    "silver/job": HEAD.format(s="silver", about="One job", key="job_id")
    + f"SELECT j.job_id, j.town, j.kind, j.hours {LAND} WHERE j.status <> 'cancelled'\n",
    "silver/repair": HEAD.format(s="silver", about="One repair", key="job_id")
    + f"SELECT j.job_id, j.town, j.hours * 60 AS minutes {LAND} WHERE j.status <> 'cancelled' AND j.kind = 'repair'\n",
    "silver/town": HEAD.format(s="silver", about="One town", key="town") + "SELECT DISTINCT town FROM landing.jobs\n",
    "gold/hours_per_town": HEAD.format(s="gold", about="Hours in a town", key="town")
    + "SELECT town, sum(hours) AS hours FROM silver.job GROUP BY town\n",
    "gold/repairs_per_town": HEAD.format(s="gold", about="Repairs in a town", key="town")
    + "SELECT town, count(*) AS repairs, sum(minutes) AS minutes FROM silver.repair GROUP BY town\n",
}
ROWS = """(1, 'Oslo', 'repair', 'done', 2.0), (2, 'Oslo', 'visit', 'done', 1.0), (3, 'Bergen', 'repair', 'done', 4.5),
          (4, 'Bergen', 'repair', 'cancelled', 9.0), (5, 'Bodø', 'visit', 'done', 3.0)"""
WHOLE = MODELS["silver/job"]
REPAIR = "SELECT job_id, town, hours * 60 AS minutes FROM silver.job WHERE kind = 'repair'"


def merged(whole=WHOLE, repair=REPAIR, rule=None):
    """What a language model that does it right answers."""
    return {
        "model": {"name": "silver.job", "content": whole},
        "replaces": [
            {"name": "silver.job", "sql": "SELECT job_id, town, kind, hours FROM silver.job"},
            {"name": "silver.repair", "sql": repair}],
        "readers": [
            {"name": "gold.hours_per_town", "sql": "SELECT town, sum(hours) AS hours FROM silver.job GROUP BY town"},
            {"name": "gold.repairs_per_town",
             "sql": f"SELECT town, count(*) AS repairs, sum(minutes) AS minutes FROM ({repair}) GROUP BY town"}],
        "rule": rule,
    }


@pytest.fixture
def firm(tmp_path, monkeypatch):
    root = scaffold(tmp_path / "p")
    settings = root / "project.yml"
    settings.write_text(settings.read_text().replace("monthly_token_cap: 1000", "monthly_token_cap: 1000000"))
    for name, sql in MODELS.items():
        (root / "transform" / f"{name}.sql").write_text(sql, encoding="utf-8")
    conn = duckdb.connect(str(root / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute(f"CREATE TABLE landing.jobs AS SELECT * FROM (VALUES {ROWS}) t(job_id, town, kind, status, hours)")
    run_transform(conn, root / "transform", force=True, project_dir=root)
    conn.close()
    box = {}
    monkeypatch.setattr("havn.engine.wizard.config.provider_for", lambda tier, config, wizard=None: box["p"])
    with serve(root) as c:
        login = c.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1", "role": "admin"}).json()
        c.headers["Authorization"] = f"Bearer {login['token']}"
        c.root = root
        c.says = lambda *answers: box.update(p=FakeProvider(*answers)) or box["p"]
        c.says()
        yield c


def follow(c, response):
    assert response.status_code == 200, response.text
    body, until = response.json(), time.monotonic() + 60
    while body["step"].get("pending"):
        assert time.monotonic() < until, body["step"]
        time.sleep(0.05)
        body = c.get(f"/api/wizard/sessions/{body['session']['id']}").json()
    return body


def merge(c, choices=None):
    asked = {"models": ["silver.job", "silver.repair"], "choices": choices or {}}
    return follow(c, c.post("/api/tidy/merge", json=asked))


def press(c, body, action):
    return follow(c, c.post(f"/api/wizard/sessions/{body['session']['id']}/answer",
                            json={"step_id": body["step"]["id"], "action": action}))


def rows(c, table):
    return sorted(map(list, c.post("/api/query", json={"sql": f"SELECT * FROM {table}"}).json()["rows"]))


def files(root):
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in sorted((root / "transform").rglob("*.sql"))}


# -- the conditions ----------------------------------------------------------------


def test_a_condition_is_the_same_whatever_the_model_calls_the_table():
    a = conditions("SELECT x.a FROM landing.t AS x WHERE x.k = 'r' AND x.n > 1")
    b = conditions("SELECT a FROM landing.t WHERE n > 1 AND k = 'r'")
    assert {c["id"] for c in a} == {c["id"] for c in b} and {c["table"] for c in a} == {"landing.t"}


def test_a_condition_is_put_in_and_taken_out():
    one = conditions("SELECT a FROM landing.t WHERE k = 'r' OR k = 's'")[0]
    into = "SELECT y.a FROM landing.t AS y WHERE y.n > 1"
    assert can_have(into, one)
    there = with_condition(into, one, True)
    assert "y.k = 'r'" in there and len(conditions(there)) == 2
    assert conditions(with_condition(there, one, False)) == conditions(into)
    assert not can_have("SELECT a FROM landing.other", one)
    looks_up = "SELECT a FROM landing.t WHERE k IN (SELECT k FROM landing.u)"
    assert conditions(looks_up)[0]["table"] is None


def test_a_name_is_not_found_inside_a_longer_one():
    assert find.names("silver.job", 'select * from "silver"."job"')
    assert not find.names("silver.job", "from silver.job_line") and not find.names("silver.job", "from x.silver.job")


# -- what is found -----------------------------------------------------------------


def test_what_overlaps_is_found_with_what_sets_the_models_apart(firm):
    found = firm.get("/api/tidy").json()
    (group,) = found["groups"]
    assert group["id"] == "silver.job+silver.repair" and found["all_seen"]
    assert [(m["name"], m["rows"], m["readers"]) for m in group["models"]] == [
        ("silver.job", 4, ["gold.hours_per_town"]), ("silver.repair", 2, ["gold.repairs_per_town"])]
    assert group["pairs"][0]["both"] == 2 and group["pairs"][0]["only"] == {"silver.job": 2, "silver.repair": 0}
    (kind,) = group["conditions"]
    assert kind["in"] == ["silver.repair"] and "repair" in kind["sql"] and kind["can_change"]
    # Nothing reads the gold tables and the towns, and nobody has said that they are for anything.
    assert {u["name"] for u in found["unused"]} == {"gold.hours_per_town", "gold.repairs_per_town", "silver.town"}


def test_models_that_do_not_say_what_their_key_is_are_compared_by_what_their_rows_show(firm):
    for name in ("silver/job", "silver/repair"):
        path = firm.root / "transform" / f"{name}.sql"
        path.write_text(path.read_text().replace("@grain job_id\n", ""))
    more = {
        # Its last job is another one for every kind, and it is still about kinds.
        "last_job": "SELECT max(job_id) AS last_job, any_value(status) AS status FROM landing.jobs GROUP BY kind",
        "state": "SELECT town, kind, hours FROM landing.jobs",
        "empty": "SELECT job_id FROM landing.jobs WHERE false"}
    for name, sql in more.items():
        (firm.root / "transform" / "silver" / f"{name}.sql").write_text(f"@config materialized=table, schema=silver\n{sql}\n")
    assert firm.post("/api/transform", json={"targets": None, "force": True}).status_code == 200
    found = firm.get("/api/tidy").json()
    (group,) = found["groups"]
    assert group["id"] == "silver.job+silver.repair" and [m["key"] for m in group["models"]] == [["job_id"], ["job_id"]]
    assert found["unclear"] == ["silver.last_job", "silver.state"] and found["compared"] == 3


def test_a_group_that_is_meant_to_be_apart_says_so_until_it_is_taken_back(firm):
    group = "silver.job+silver.repair"
    assert firm.post("/api/tidy/apart", json={"group": group}).json()["apart"]
    assert firm.get("/api/tidy").json()["groups"][0]["apart"]
    firm.post("/api/tidy/apart", json={"group": group, "apart": False})
    assert firm.get("/api/tidy").json()["groups"][0]["apart"] is None


# -- the merge ---------------------------------------------------------------------


def test_a_merge_changes_no_row_and_can_be_undone(firm):
    before = files(firm.root)
    was = {t: rows(firm, t) for t in ("gold.hours_per_town", "gold.repairs_per_town", "silver.repair")}
    firm.says(merged())
    body = merge(firm)
    said = body["step"]["props"]["merge"]
    assert body["step"]["state"] == "proposal", body["step"]
    assert said["gone"] == ["silver.repair"] and said["moved"] == [] and said["rule"] is None and said["compared"] == 4
    assert files(firm.root) == before
    assert firm.get("/api/tidy").json()["groups"][0]["session"]["state"] == "proposal"

    body = press(firm, body, "apply")
    assert body["step"]["state"] == "done", body["step"]
    assert "transform/silver/repair.sql" not in files(firm.root)
    assert all(rows(firm, t) == was[t] for t in ("gold.hours_per_town", "gold.repairs_per_town"))
    assert firm.get("/api/tidy").json()["groups"] == []

    body = press(firm, body, "undo")
    assert body["step"]["state"] == "undone", body["step"]
    assert files(firm.root) == before and all(rows(firm, t) == r for t, r in was.items())


ANSWER = """slug: repairs
title: {en: Repairs}
spec: {metrics: [repairs], dimensions: [town]}
drill: {sql: "SELECT r.job_id, r.minutes FROM silver.repair AS r WHERE r.town = {town}", params: {town: text}}
controls: [{sql: SELECT count(*) FROM silver.repair, label: {en: Counted}}]
models: [silver.repair, gold.repairs_per_town]
"""


def test_a_saved_answer_reads_the_new_model_and_the_old_one_after_undo(firm):
    (firm.root / "metrics" / "repairs.yml").write_text(
        "metrics:\n  - name: repairs\n    model: gold.repairs_per_town\n    type: sum\n    expr: repairs\n    dimensions: [town]\n")
    path = firm.root / "simple" / "answers" / "repairs.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(ANSWER)
    firm.says(merged())
    body = merge(firm)
    assert body["step"]["props"]["merge"]["answers"] == ["repairs"], body["step"]
    assert path.read_text() == ANSWER

    body = press(firm, body, "apply")
    assert body["step"]["state"] == "done", body["step"]
    now = path.read_text()
    assert "silver.repair" not in now and "silver.job" in now and "{town}" in now
    body = press(firm, body, "undo")
    assert body["step"]["state"] == "undone", body["step"]
    assert "silver.repair" in path.read_text() and "silver.job" not in path.read_text()


def test_a_merge_that_loses_a_row_is_sent_back_and_then_refused(firm):
    before = files(firm.root)
    wrong = merged(whole=WHOLE.replace("j.status <> 'cancelled'", "j.status <> 'cancelled' AND j.town <> 'Bodø'"))
    asked = firm.says(wrong, merged())
    body = merge(firm)
    assert body["step"]["state"] == "proposal", (body["step"]["props"], str(asked.calls)[-1500:])
    assert "rows_not_there_after" in str(asked.calls[1]["messages"]) and "Bodø" not in str(asked.calls[1]["messages"][0]).split("problems")[-1]

    firm.says(wrong, wrong, wrong)
    body = merge(firm)
    assert body["step"]["state"] == "problem" and "nothing has changed" in str(body["step"]["props"])
    assert files(firm.root) == before


def test_a_merge_may_not_read_what_the_old_models_did_not(firm):
    sneaky = merged(whole=WHOLE.replace(LAND, f"{LAND} LEFT JOIN landing.salaries AS s ON s.town = j.town"))
    asked = firm.says(sneaky, merged())
    body = merge(firm)
    assert body["step"]["state"] == "proposal", (body["step"]["props"], str(asked.calls)[-1500:])
    assert "may not read landing.salaries" in str(asked.calls[1]["messages"])


def test_an_export_goes_on_reading_the_old_name(firm):
    (firm.root / "export" / "repairs.sql").write_text("SELECT * FROM silver.repair\n")
    was = rows(firm, "silver.repair")
    firm.says(merged())
    body = merge(firm)
    assert body["step"]["props"]["merge"]["kept"] == {"silver.repair": "export/repairs.sql"}
    assert press(firm, body, "apply")["step"]["state"] == "done"
    assert "materialized=view" in files(firm.root)["transform/silver/repair.sql"] and rows(firm, "silver.repair") == was


def test_a_condition_decided_for_all_says_what_moves(firm):
    (kind,) = firm.get("/api/tidy").json()["groups"][0]["conditions"]
    only = WHOLE.replace("j.status <> 'cancelled'", "j.status <> 'cancelled' AND j.kind = 'repair'")
    asked = firm.says(merged(whole=only, rule="Only repairs count."))
    body = merge(firm, {kind["id"]: "everywhere"})
    said = body["step"]["props"]["merge"]
    assert body["step"]["state"] == "proposal", body["step"]
    assert said["moved"] == [{"model": "gold.hours_per_town", "rows_before": 3, "rows_after": 2}] and said["rule"] == "Only repairs count."
    assert "all of them" in str(asked.calls[0]["messages"])
    assert press(firm, body, "apply")["step"]["state"] == "done"
    assert rows(firm, "gold.hours_per_town") == [["Bergen", "4.5"], ["Oslo", "2.0"]]


def test_a_condition_decided_for_none_lets_every_row_in(firm):
    (kind,) = firm.get("/api/tidy").json()["groups"][0]["conditions"]
    asked = firm.says(merged(repair="SELECT job_id, town, hours * 60 AS minutes FROM silver.job", rule="Every job counts."))
    body = merge(firm, {kind["id"]: "nowhere"})
    assert body["step"]["state"] == "proposal", body["step"]
    assert body["step"]["props"]["merge"]["moved"] == [{"model": "gold.repairs_per_town", "rows_before": 2, "rows_after": 3}]
    assert "none of them" in str(asked.calls[0]["messages"])


def test_a_build_that_fails_leaves_everything_as_it_was(firm, monkeypatch):
    from havn.engine.wizard.flows import tidy_models

    before, tables = files(firm.root), {t: rows(firm, t) for t in ("silver.job", "silver.repair", "gold.repairs_per_town")}
    real, tried = tidy_models._build, []

    def fails_once(ctx, targets):
        why = real(ctx, targets)
        tried.append(targets)
        return "Out of Memory" if len(tried) == 1 else why

    monkeypatch.setattr(tidy_models, "_build", fails_once)
    firm.says(merged())
    body = press(firm, merge(firm), "apply")
    assert body["step"]["state"] == "problem" and "put back" in str(body["step"]["props"]), body["step"]
    assert len(tried) == 2 and files(firm.root) == before
    assert {t: rows(firm, t) for t in tables} == tables


def test_a_file_edited_after_the_proposal_is_never_written_over(firm):
    firm.says(merged())
    body = merge(firm)
    path = firm.root / "transform" / "gold" / "repairs_per_town.sql"
    path.write_text(path.read_text() + "-- mine\n")
    body = press(firm, body, "apply")
    assert body["step"]["state"] == "problem", (path.read_text(), body["step"]["props"])
    assert path.read_text().endswith("-- mine\n") and (firm.root / "transform" / "silver" / "repair.sql").exists()


# -- what nobody reads, and who may ---------------------------------------------------


def test_only_a_model_nothing_reads_is_removed(firm):
    assert firm.post("/api/tidy/remove", json={"model": "silver.job"}).status_code == 409
    assert firm.post("/api/tidy/remove", json={"model": "silver.town"}).status_code == 200
    assert "transform/silver/town.sql" not in files(firm.root)
    assert "silver.town" not in {u["name"] for u in firm.get("/api/tidy").json()["unused"]}


def test_a_viewer_sees_and_does_none_of_it(firm):
    firm.post("/api/users", json={"username": "vi", "password": "vipass1234", "role": "viewer"})
    token = firm.post("/api/auth/login", json={"username": "vi", "password": "vipass1234"}).json()["token"]
    who = {"headers": {"Authorization": f"Bearer {token}"}}
    assert firm.get("/api/tidy", **who).status_code == 403
    for path, body in (("merge", {"models": ["silver.job", "silver.repair"]}), ("apart", {"group": "a.b+a.c"}), ("remove", {"model": "silver.town"})):
        assert firm.post(f"/api/tidy/{path}", json=body, **who).status_code == 403


def test_a_merge_begun_without_saying_of_what_is_refused(firm):
    response = firm.post("/api/wizard/sessions", json={"kind": "tidy_models", "locale": "en"})
    assert response.status_code in (400, 409, 422), response.text
    assert firm.get("/api/tidy").status_code == 200
