"""Nothing the server noted about a protected table reaches a reader the rules apply to, whichever address they ask.

The rules are applied route by route, so a new route can forget them. Here one
value and one row count are written in every bookkeeping table, about a table
a row policy applies to, and every address a reader can ask with GET is asked.
"""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
from test_counts_withheld import env  # noqa: F401

TABLE = "gold.v_people"
SAID = "Kanari Nordmann"
ROWS = 48213

#: Accounts, keys and the rules themselves, which have tests of their own.
NOT_PLANTED = ("users", "tokens", "secrets", "audit_log", "schema_migrations")
#: They stay open, and are tested where they are defined.
STAY_OPEN = ("/api/resources/stream", "/api/stream/events", "/api/stream/{stream_name}/events", "/api/live/events")
#: What may be told: how long a build took, why an alert was not delivered, and what a dashboard's author wrote.
TOLD = {
    ("/api/perf/summary", str(ROWS)), ("/api/perf/regressions", str(ROWS)), ("/api/alerts", SAID),
    ("/api/dashboards/{dashboard_id}", SAID), ("/api/dashboards/{dashboard_id}", str(ROWS)),
    ("/api/dashboards/{dashboard_id}/export", SAID), ("/api/dashboards/{dashboard_id}/export", str(ROWS)),
}
NUMBERS = ("BIGINT", "INTEGER", "DOUBLE", "HUGEINT")


def planted(table: str, column: str, kind: str):
    if column == "id" or column.endswith("_id"):
        return "planted"
    if kind == "BOOLEAN":
        return False
    if "TIMESTAMP" in kind or kind == "DATE":
        # Several pages show the last week alone.
        return f"{dt.date.today() - dt.timedelta(days=2)} 10:00:00"
    if column.startswith("steps_") or column in ("lineage_impact", "contract_results"):
        return None if kind == "JSON" else 1  # how many steps there were, names of models, and never written
    if kind in NUMBERS or kind.startswith("DECIMAL"):
        return ROWS if re.search("row|count|value|size|affected|before|after|synced|total|stated", column) else 1
    if table == "deploys" and kind == "JSON":
        return json.dumps({"models": [TABLE], "results": {TABLE: "error"},
                           "failed": {TABLE: {"status": "error", "error": SAID}}})
    if column == "tables_snapshot":
        return json.dumps({TABLE: {"row_count": ROWS, "columns": []}})
    if column == "data_diff":
        return json.dumps({TABLE: {"status": "modified", "main_rows": ROWS, "pr_rows": ROWS, "added_rows": ROWS}})
    if column == "metric_diff":
        return json.dumps([{"metric": "m", "model": TABLE, "base": ROWS, "pr": ROWS, "error": SAID}])
    if table == "dashboard_steps" and column == "step":
        return json.dumps({"about": {"title": ["a", SAID]}, "settings": {}, "widgets": {}, "view": "simple", "what": ["renamed", SAID, None]})
    if column == "step_details":
        return json.dumps([{"step": 1, "type": "transform", "target": TABLE, "status": "error", "rows_affected": ROWS,
                            "error": SAID, "log_output": SAID}])
    if column == "detail" and kind == "JSON":
        return json.dumps([{"expression": "x", "passed": False, "detail": SAID}])
    if kind == "JSON":
        return json.dumps({TABLE: {"error": SAID, "row_count": ROWS}})
    if re.search("error|message|detail|log|output|text|reason|sample|watermark", column):
        return SAID
    if re.search("model|target|table|relation|node|path|source", column):
        return TABLE
    return {"status": "error", "severity": "error", "run_type": "transform"}.get(column, "planted")


def plant(conn) -> set[str]:
    columns: dict[str, list[tuple[str, str]]] = {}
    for table, column, kind in conn.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = '_havn' "
        "AND table_catalog = current_database() ORDER BY table_name, ordinal_position"
    ).fetchall():
        columns.setdefault(table, []).append((column, kind))
    done = set()
    for table, cols in columns.items():
        if table in NOT_PLANTED or "polic" in table:
            continue
        if table in ("model_state", "model_profiles"):
            conn.execute(f"UPDATE _havn.{table} SET row_count = {ROWS} WHERE model_path = '{TABLE}'")
        else:
            conn.execute(f"INSERT INTO _havn.{table} ({', '.join(c for c, _ in cols)}) "
                         f"VALUES ({', '.join('?' for _ in cols)})", [planted(table, c, k) for c, k in cols])
        done.add(table)
    return done


def make_what_the_rows_are_about(project) -> None:
    """A branch and a job, so the pages about them answer."""
    import subprocess

    (project / "orchestration").mkdir()
    (project / "orchestration" / "planted.yml").write_text("name: planted\ntarget: gold.plain\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q", "-b", "main"], ["add", "transform", "project.yml"], ["commit", "-q", "-m", "one"],
                 ["branch", "change"]):
        subprocess.run([*git, *args], cwd=project, check=True, capture_output=True)


def nothing_kept_back_is_told(people, *, answer: tuple[str, ...], noted: tuple[str, ...]) -> None:
    """Ask every address as a reader.

    ``answer`` opens for them, and most of ``noted`` tell an administrator what was planted.
    """
    import havn.server.app as server_app
    from havn.server.deps import get_write_queue

    people["admin"].get("/api/overview")
    done = plant(get_write_queue().conn)
    assert {"job_runs", "alert_log", "deploys", "pr_builds", "schedule_history", "cdc_state", "live_sources",
            "perf_regressions", "contract_results", "version_history", "run_log"} <= done

    fill = {"schema": "gold", "schema_name": "gold", "table": "v_people", "table_name": "v_people",
            "model": TABLE, "model_name": TABLE}
    routes = [path for path, ways in server_app.app.openapi()["paths"].items()
              if "get" in ways and path.startswith("/api") and path not in STAY_OPEN]
    assert len(routes) > 120

    def asked(who, route, other):
        whole = {} if "{schema" in route else {"table_name": TABLE}
        path = re.sub(r"\{([^}:]+)[^}]*\}", lambda m: {**fill, **whole}.get(m.group(1), other), route)
        return people[who].get(path, follow_redirects=False)

    told, answered, seen_by_admin = set(), 0, set()
    for route in routes:
        for other in ("planted", TABLE) if "{" in route else ("planted",):
            got = asked("viewer", route, other)
            assert got.status_code < 500, (route, got.text[:300])
            answered += got.status_code == 200
            text = got.text.replace(f"{ROWS:,}", str(ROWS))
            told |= {(route, mark) for mark in (SAID, str(ROWS)) if mark in text}
    assert answered > 80
    assert told - TOLD == set()
    for route in answer:
        assert asked("viewer", route, "planted").status_code == 200, route

    # The same words are there for somebody no rule applies to, or the check above proves nothing.
    for route in noted:
        if SAID in asked("admin", route, "planted").text:
            seen_by_admin.add(route)
    assert len(seen_by_admin) >= len(noted) - 1, seen_by_admin


#: Where what was planted is told to somebody no rule applies to.
NOTED = ("/api/job-runs", "/api/schedule/history", "/api/scheduler/history", "/api/perf/regressions", "/api/deploys",
         "/api/contracts/history", "/api/cdc")


def test_no_address_tells_a_filtered_reader_what_is_kept_back(env):  # noqa: F811
    from havn.server.deps import get_project_dir

    make_what_the_rows_are_about(get_project_dir())
    nothing_kept_back_is_told(env, answer=("/api/jobs/{name}", "/api/home"), noted=NOTED)


@pytest.mark.parametrize("who, rows, error", [("viewer", None, False), ("admin", 5, True)])
def test_the_live_page_and_its_events_agree(env, who, rows, error):  # noqa: F811
    from havn.server.routes.live import _events_shown_to

    batch = [
        {"id": 1, "type": "advance", "data": {"source": "landing.people", "rows": 5, "watermark": 5, "kind": "landing"}},
        {"id": 2, "type": "refresh", "data": {"model": TABLE, "status": "error", "events": 5, "error": SAID,
                                              "reason": None}},
        {"id": 3, "type": "runner", "data": {"running": True}},
    ]
    before = json.dumps(batch)
    advance, refresh, runner = _events_shown_to({"username": who, "role": who}, batch)
    assert advance["data"]["rows"] == advance["data"]["watermark"] == refresh["data"]["events"] == rows
    assert (refresh["data"]["error"] == SAID) is error and refresh["data"]["status"] == "error"
    assert runner["data"] == {"running": True}
    assert json.dumps(batch) == before


def test_a_diff_says_that_the_counts_are_kept_back(env):  # noqa: F811
    def diffs(who):
        return {r["model"]: r for r in env[who].post("/api/diff", json={}).json()}

    seen, whole = diffs("viewer"), diffs("admin")
    if TABLE in seen:
        assert seen[TABLE]["counts_withheld"] and seen[TABLE]["total_after"] is None and seen[TABLE]["added"] is None
        assert whole[TABLE]["total_after"] == 3 and not whole[TABLE]["counts_withheld"]
    assert seen["gold.plain"]["total_after"] == 7 and not seen["gold.plain"]["counts_withheld"]


def test_a_branch_diff_in_words_has_a_dash_for_a_count_that_is_kept_back():
    from havn.engine.branches.markdown import format_markdown

    entry = {"model": TABLE, "status": "changed", "before": None, "after": None, "added": None, "removed": None,
             "modified": None, "schema_changes": []}
    text = format_markdown({"branch": "b", "base": "main", "summary": {"changed": 1}, "models": [entry]})
    assert "| – → – | – | – | – |" in text
