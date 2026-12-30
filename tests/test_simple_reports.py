"""Meeting reports over HTTP: who may do what, what a link shows, and what stays frozen."""

from __future__ import annotations

import datetime as dt
import json
import time

import pytest

from havn.engine.masking import create_policy
from havn.together import sharing
from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401 - fixture

MONTH = "month:2026-11"
KEYS_SHARED = {"look", "logo", "title", "company", "period", "summary", "locale", "later", "ore", "revised", "refresh_failed", "sections", "prepared_at", "expires_at", "kind", "starred",
               "appendix", "author", "wrote", "samples", "newer_data"}


@pytest.fixture(scope="module")
def team(world):  # noqa: F811
    """``world`` plus an admin, Kari, who may only use the simple view."""
    with serve(world["project"]) as c:
        login = {"username": "kari", "password": "karipass1234"}
        c.post("/api/users", json={**login, "role": "admin"}, headers=h(world, "admin"))
        c.put("/api/users/kari/attributes", json={"attributes": {"simple_only": True}}, headers=h(world, "admin"))
        world["tokens"]["kari"] = c.post("/api/auth/login", json=login).json()["token"]
    return world


@pytest.fixture
def c(team):
    sharing.reset_rate_limits()
    with serve(team["project"]) as client:
        yield client
    sharing.reset_rate_limits()


def make(c, who: dict, **body) -> str:
    r = c.post("/api/simple/reports", json={"period": MONTH, "answers": [SLUG], **body}, headers=who)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def read(c, who: dict, rid: str) -> dict:
    r = c.get(f"/api/simple/reports/{rid}", headers=who)
    assert r.status_code == 200, r.text
    return r.json()


def prepare(c, who: dict, rid: str) -> dict:
    r = c.post(f"/api/simple/reports/{rid}/prepare", json={"digest": read(c, who, rid)["digest"]}, headers=who)
    assert r.status_code == 200, r.text
    return r.json()


def share(c, who: dict, rid: str, days: int = 30) -> tuple[dict, str]:
    r = c.post(f"/api/simple/reports/{rid}/links", json={"days": days}, headers=who)
    assert r.status_code == 200, r.text
    return r.json()["link"], r.json()["path"].removeprefix("/r/")


def test_a_new_report_is_in_the_name_of_the_company_the_books_belong_to(c, team):
    folder = team["project"] / ".havn" / "wizard"
    folder.mkdir(parents=True, exist_ok=True)
    known = json.loads((folder / "connections.json").read_text()) if (folder / "connections.json").exists() else {}
    books = {"connector": "tripletex", "company": {"id": "1", "name": "Nordlys  Arbeidsklær AS", "org_number": "915273846"}}
    (folder / "connections.json").write_text(json.dumps({**known, "books": books}))
    assert c.get("/api/simple/reports/new", headers=h(team, "ed")).json()["company"] == "Nordlys Arbeidsklær AS"
    # Two companies connected: neither is the obvious one, so the workspace's name stands.
    other = {"connector": "fiken", "company": {"id": "2", "name": "Fjell Data AS"}}
    (folder / "connections.json").write_text(json.dumps({**known, "books": books, "other": other}))
    assert c.get("/api/simple/reports/new", headers=h(team, "ed")).json()["company"] == "shop"


def test_a_new_report_starts_from_the_last_closed_month(c, team):
    from havn.engine.wizard.meetings import meeting
    from havn.engine.wizard.numbers import periods

    body = c.get("/api/simple/reports/new", headers=h(team, "ed")).json()
    assert body["title"] == "Meeting report" and body["company"] == "shop"
    assert body["period"] == periods.last_closed("month", meeting.workspace_today(None)).id
    assert body["period"] in [p["id"] for p in body["periods"]]
    assert body["answers"] == [{"slug": SLUG, "title": "Revenue per customer per month", "kind": "period", "split": True,
                                "failed": False, "selected": True}]


def test_a_draft_shows_the_figures_of_the_answer(c, team):
    ed = h(team, "ed")
    rid = make(c, ed, title="  November  review ")
    body = read(c, ed, rid)
    assert (body["title"], body["company"], body["state"]) == ("November review", "shop", "draft")
    (s,) = body["sections"]
    assert s["value"] == pytest.approx(1230111.78)
    assert {ch["kind"] for ch in s["changes"]} == {"previous", "year_ago"}
    assert s["table"]["ends"] == [10, 0] and len(s["table"]["rows"]) == s["table"]["row_count"] == 17
    assert len(s["chart"]["points"]) == 24 and s["checks"] and s["checked_at"]
    assert "relations" not in s
    assert body["can"] == {"edit": True, "schedule": True, "draft": False} and body["sharing"] == {"enabled": True, "days": [7, 30, 90]}


def test_a_report_says_which_later_months_there_are_figures_for(c, team):
    ed = h(team, "ed")
    newest = read(c, ed, make(c, ed))
    assert newest["later"] is None or newest["later"]["start"] > "2026-11-30"
    rid = make(c, ed, period="month:2026-08")
    seen = read(c, ed, rid)
    assert seen["later"]["start"] == "2026-09-01" and seen["later"]["end"] >= "2026-12-01"
    assert all("later" not in s for s in seen["sections"])
    assert seen["sections"][0]["chart"]["points"][-1][0] == "2026-08-01"
    ready = prepare(c, ed, rid)
    _, token = share(c, ed, rid)
    shared = c.get(f"/api/simple/shared/{token}").json()
    assert ready["later"] == seen["later"] and shared["later"] == seen["later"]


def test_what_cannot_be_asked_for(c, team):
    ed = h(team, "ed")
    for body in ({"period": "month:2199-01"}, {"period": "week:2026-01"}, {"answers": ["../x"]},
                 {"answers": ["nope"]}, {"title": "x" * 121}):
        r = c.post("/api/simple/reports", json={"period": MONTH, "answers": [SLUG], **body}, headers=ed)
        assert r.status_code in (400, 422), body
    assert c.get("/api/simple/reports/m0", headers=ed).status_code == 404


def test_comments_are_kept_as_typed_and_only_on_a_draft(c, team):
    ed = h(team, "ed")
    rid = make(c, ed)
    url = f"/api/simple/reports/{rid}"
    text = "<script>alert(1)</script>\r\n{{x}} 'quoted' & æøå\u0000"
    assert c.patch(url, json={"comments": {SLUG: text}, "summary": "<b>Sum</b>"}, headers=ed).status_code == 200
    body = read(c, ed, rid)
    assert body["sections"][0]["comment"] == "<script>alert(1)</script>\n{{x}} 'quoted' & æøå"
    assert body["summary"] == "<b>Sum</b>"
    assert c.patch(url, json={"comments": {"other": "x"}}, headers=ed).status_code == 400
    assert c.patch(url, json={"comments": {SLUG: "x" * 5001}}, headers=ed).status_code == 400
    prepare(c, ed, rid)
    assert c.patch(url, json={"summary": "later"}, headers=ed).status_code == 409
    assert read(c, ed, rid)["summary"] == "<b>Sum</b>"


def test_prepare_freezes_what_was_seen(c, team):
    from havn.server.deps import get_shared_conn

    ed = h(team, "ed")
    rid = make(c, ed)
    seen = read(c, ed, rid)
    cur = get_shared_conn().cursor()
    cur.execute("BEGIN")
    cur.execute("UPDATE gold.revenue_by_customer_month SET revenue = revenue + 1000 WHERE invoice_month = DATE '2026-11-01'")
    cur.execute("COMMIT")
    try:
        r = c.post(f"/api/simple/reports/{rid}/prepare", json={"digest": seen["digest"]}, headers=ed)
        assert r.status_code == 409, "the person has not seen these figures"
        ready = prepare(c, ed, rid)
        value = ready["sections"][0]["value"]
        assert value == pytest.approx(1230111.78 + 17000) and ready["state"] == "ready" and ready["prepared_by"] == "ed"
    finally:
        cur.execute("UPDATE gold.revenue_by_customer_month SET revenue = revenue - 1000 WHERE invoice_month = DATE '2026-11-01'")
    assert read(c, ed, rid)["sections"][0]["value"] == value
    assert c.post(f"/api/simple/reports/{rid}/prepare", json={"digest": seen["digest"]}, headers=ed).status_code == 409

    again = c.post(f"/api/simple/reports/{rid}/reopen", headers=ed).json()
    assert again["state"] == "draft" and again["sections"][0]["value"] == pytest.approx(1230111.78)
    # A reader keeps the prepared one until the next is ready.
    assert read(c, h(team, "vi"), rid)["sections"][0]["value"] == value
    back = c.post(f"/api/simple/reports/{rid}/restore", headers=ed).json()
    assert back["state"] == "ready" and back["sections"][0]["value"] == value


def test_a_reader_opens_prepared_reports_and_changes_nothing(c, team):
    ed, vi = h(team, "ed"), h(team, "vi")
    rid = make(c, ed)
    assert c.get(f"/api/simple/reports/{rid}", headers=vi).status_code == 404
    assert rid not in [r["id"] for r in c.get("/api/simple/reports", headers=vi).json()["reports"]]
    prepare(c, ed, rid)
    share(c, ed, rid)
    body = read(c, vi, rid)
    assert body["can"] == {"edit": False, "schedule": False, "draft": False} and body["links"] == [] and body["digest"] is None
    assert rid in [r["id"] for r in c.get("/api/simple/reports", headers=vi).json()["reports"]]
    refused = [
        ("GET", "/new", None), ("POST", "", {"period": MONTH, "answers": [SLUG]}), ("PATCH", f"/{rid}", {"summary": "x"}),
        ("POST", f"/{rid}/prepare", {"digest": "x"}), ("POST", f"/{rid}/reopen", None), ("POST", f"/{rid}/restore", None),
        ("POST", f"/{rid}/links", {"days": 7}), ("DELETE", f"/{rid}/links/x", None),
        ("POST", f"/{rid}/schedule", {"day": 1, "hour": 6}), ("DELETE", f"/{rid}", None),
    ]
    for method, path, body in refused:
        assert c.request(method, f"/api/simple/reports{path}", json=body, headers=vi).status_code == 403, (method, path)
        assert c.request(method, f"/api/simple/reports{path}", json=body).status_code == 401, (method, path)
    assert c.delete("/api/simple/report-schedules/x", headers=vi).status_code == 403
    assert c.get("/api/simple/reports").status_code == 401
    assert c.get(f"/api/simple/reports/{rid}").status_code == 401


def test_a_link_shows_the_frozen_report_without_a_login(c, team):
    ed = h(team, "ed")
    rid = make(c, ed)
    assert c.post(f"/api/simple/reports/{rid}/links", json={"days": 30}, headers=ed).status_code == 409
    ready = prepare(c, ed, rid)
    assert c.post(f"/api/simple/reports/{rid}/links", json={"days": 365}, headers=ed).status_code == 400
    link, key = share(c, ed, rid)
    r = c.get(f"/api/simple/shared/{key}")
    assert r.status_code == 200, r.text
    assert set(r.json()) == KEYS_SHARED
    (shown,), (own,) = r.json()["sections"], ready["sections"]
    # The names were turned off for the model, and are masked outside the simple view.
    changed = ("table", "picture", "look", "numbers")
    # Whoever has the link has no login to read the rows behind a number with.
    assert own.pop("drill") and "drill" not in shown
    assert {k: v for k, v in shown.items() if k not in changed} == {k: v for k, v in own.items() if k not in changed}
    names = [row[0] for row in own["table"]["rows"]]
    assert names[0] in json.dumps(own["picture"], ensure_ascii=False), "the chart has the names too"
    assert not [n for n in names if n in r.text]
    assert [c["name"] for c in shown["table"]["columns"] if c.get("hidden")] == ["customer_name"]
    assert [[v for v in row if v != "***"] for row in shown["table"]["rows"]] == [row[1:] for row in own["table"]["rows"]]
    assert r.headers["cache-control"] == "no-store" and "noindex" in r.headers["x-robots-tag"]
    for secret in (rid, '"ed"', "gold.", "prepared_by", link["id"]):
        assert secret not in r.text, secret
    links = read(c, ed, rid)["links"]
    assert [(x["status"], x["view_count"], x["token_hint"]) for x in links] == [("active", 1, key[-4:])]
    assert key not in json.dumps(links)


def test_an_ordinary_mask_does_not_lift_the_one_for_links(c, team):
    """The person who prepares the report is exempt from it, and froze the names in the figures."""
    from havn.server.deps import get_shared_conn

    ed = h(team, "ed")
    cur = get_shared_conn().cursor()
    before = make(c, ed)
    names = [row[0] for row in prepare(c, ed, before)["sections"][0]["table"]["rows"]]
    create_policy(cur, schema_name="bronze", table_name="acc_customer", column_name="customer_name", method="redact",
                  exempted_roles=["admin", "editor"])
    try:
        after = make(c, ed)
        assert prepare(c, ed, after)["sections"][0]["table"]["rows"][0][0] == names[0]
        for rid in (before, after):
            _, key = share(c, ed, rid)
            text = c.get(f"/api/simple/shared/{key}").text
            assert not [n for n in names if n in text] and "***" in text
    finally:
        cur.execute("DELETE FROM _havn.masking_policies WHERE table_name = 'acc_customer' AND origin <> 'simple_view'")


def test_a_draft_is_nobodys_words_until_it_is_saved(c, team, monkeypatch):
    from havn.engine import meeting_store as store
    from havn.engine.wizard.meetings import meeting_text
    from havn.engine.wizard.texts import explain
    from havn.server.deps import get_shared_conn

    ed = h(team, "ed")
    rid = make(c, ed)
    figures = read(c, ed, rid)["figures"]
    assert set(figures) == {SLUG}

    def write(report, metrics, user, *, write_to, locale, boxes, **_):
        entry = {"version": explain.VERSION, "sent": {}, "salt": "", "names": {}, "by": "Claude", "period": MONTH, "written_at": "2026-12-01T00:00:00+00:00",
                 "figures": figures}
        texts = {b: {**entry, "text": f"{b} {locale}"} for b in boxes or ["@summary", SLUG]}
        with write_to() as cur:
            store.change_drafts(cur, report["id"], lambda d: {**d, "texts": {**d.get("texts", {}), **texts}})
        return True

    monkeypatch.setattr(meeting_text, "write", write)
    start = {"kind": "draft_report", "locale": "nb"}
    for wrong in ("nope", f"{rid}/other", f"{rid}/summary"):
        assert c.post("/api/wizard/sessions", json={**start, "source": wrong}, headers=ed).status_code == 404, wrong
    assert c.post("/api/wizard/sessions", json={**start, "source": rid}, headers=h(team, "vi")).status_code == 403
    r = c.post("/api/wizard/sessions", json={**start, "source": rid}, headers=ed)
    assert r.status_code == 200, r.text
    session = f"/api/wizard/sessions/{r.json()['session']['id']}"
    for _ in range(100):
        step = c.get(session, headers=ed).json()["step"]
        if not step["pending"]:
            break
        time.sleep(0.05)
    assert step["state"] == "written" and step["actions"][0]["href"] == f"/simple/reports/{rid}"
    assert "draft_report" not in json.dumps(c.get("/api/simple/home", headers=ed).json())

    body = read(c, ed, rid)
    assert body["summary"] == "" and body["summary_text"]["draft"] == {
        "text": "@summary nb", "by": "Claude", "written_at": "2026-12-01T00:00:00+00:00"}
    assert body["sections"][0]["comment"] == "" and body["sections"][0]["draft"]["text"] == f"{SLUG} nb"
    # The summary is saved, with the largest customer named; nobody takes over the comment.
    top = body["sections"][0]["table"]["rows"][0][0]
    saved = {"summary": f"{top} var størst.", "figures": body["figures"]}
    assert c.patch(f"/api/simple/reports/{rid}", json=saved, headers=ed).status_code == 200
    assert read(c, ed, rid)["summary_text"] == {"draft": None, "outdated": False, "skipped": None}
    ready = prepare(c, ed, rid)
    assert ready["summary"] == saved["summary"] and ready["sections"][0]["comment"] == ""
    assert SLUG + " nb" not in json.dumps(ready) and "named" not in ready["sections"][0]
    _, key = share(c, ed, rid)
    # The name is masked in the figures. What a person wrote stands, and whoever sends it is told beforehand.
    assert c.get(f"/api/simple/shared/{key}").json()["summary"] == saved["summary"]
    before = c.get(f"/api/simple/share/report/{rid}", headers=ed).json()
    assert before["written"] == [{"text": saved["summary"], "names": [top]}] and top in before["hidden"]
    assert top not in json.dumps(before["copy"]["sections"], ensure_ascii=False)
    # A link made before there was a choice goes on masking the words too.
    cur = get_shared_conn().cursor()
    cur.execute("UPDATE _havn.meeting_report_links SET names = NULL")
    assert c.get(f"/api/simple/shared/{key}").json()["summary"] == "*** var størst."

    cur = get_shared_conn().cursor()
    create_policy(cur, schema_name="gold", table_name="revenue_by_customer_month", column_name="revenue", method="redact",
                  exempted_roles=["admin", "editor"])
    try:
        reader = read(c, h(team, "vi"), rid)
        assert reader["sections"][0]["problem"] == "withheld" and reader["summary"] == "", "written from what they may not see"
    finally:
        cur.execute("DELETE FROM _havn.masking_policies WHERE column_name = 'revenue'")


def test_a_link_runs_no_query_on_the_data(c, team):
    from havn.server.deps import get_shared_conn

    ed = h(team, "ed")
    rid = make(c, ed)
    prepare(c, ed, rid)
    _, key = share(c, ed, rid)
    cur = get_shared_conn().cursor()
    cur.execute("ALTER TABLE gold.revenue_by_customer_month RENAME TO away")
    try:
        assert c.get(f"/api/simple/shared/{key}").json()["sections"][0]["value"] == pytest.approx(1230111.78)
    finally:
        cur.execute("ALTER TABLE gold.away RENAME TO revenue_by_customer_month")


def test_links_expire_and_are_revoked(c, team):
    from havn.server.deps import get_shared_conn

    ed = h(team, "ed")
    rid = make(c, ed)
    prepare(c, ed, rid)
    link, key = share(c, ed, rid, 7)
    _, other = share(c, ed, rid, 90)
    assert c.delete(f"/api/simple/reports/m0/links/{link['id']}", headers=ed).status_code == 404
    r = c.delete(f"/api/simple/reports/{rid}/links/{link['id']}", headers=ed)
    assert r.json()["link"]["status"] == "revoked"
    gone = c.get(f"/api/simple/shared/{key}")
    title = c.get(f"/api/simple/shared/{other}").json()["title"]
    assert gone.status_code == 410 and title not in gone.text and gone.headers["cache-control"] == "no-store"
    assert c.get(f"/api/simple/shared/{other}").status_code == 200
    get_shared_conn().cursor().execute(
        "UPDATE _havn.meeting_report_links SET expires_at = ? WHERE token_hint = ?",
        [dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(seconds=1), other[-4:]])
    assert c.get(f"/api/simple/shared/{other}").status_code == 410
    missing = c.get("/api/simple/shared/nope")
    assert missing.status_code == 404 and "shop" not in missing.text

    _, key = share(c, ed, rid)
    assert c.delete(f"/api/simple/reports/{rid}", headers=ed).status_code == 200
    assert c.get(f"/api/simple/shared/{key}").status_code == 404


def test_an_open_link_keeps_the_prepared_version_while_the_report_is_changed(c, team):
    ed = h(team, "ed")
    rid = make(c, ed)
    c.patch(f"/api/simple/reports/{rid}", json={"summary": "first"}, headers=ed)
    prepare(c, ed, rid)
    _, key = share(c, ed, rid)
    c.post(f"/api/simple/reports/{rid}/reopen", headers=ed)
    c.patch(f"/api/simple/reports/{rid}", json={"summary": "second"}, headers=ed)
    assert c.get(f"/api/simple/shared/{key}").json()["summary"] == "first"
    prepare(c, ed, rid)
    assert c.get(f"/api/simple/shared/{key}").json()["summary"] == "second"


def test_links_are_rate_limited(c, team, monkeypatch):
    monkeypatch.setattr(sharing, "_RATE_MAX", 3)
    codes = [c.get(f"/api/simple/shared/nope{i}").status_code for i in range(5)]
    assert codes == [404, 404, 404, 429, 429]


def test_links_follow_the_project_settings(c, team):
    from havn.server.deps import clear_config_cache

    ed = h(team, "ed")
    rid = make(c, ed)
    prepare(c, ed, rid)
    _, key = share(c, ed, rid)
    path = team["project"] / "project.yml"
    was = path.read_text()
    try:
        path.write_text(was + "sharing:\n  max_public_link_days: 14\n")
        clear_config_cache()
        assert read(c, ed, rid)["sharing"] == {"enabled": True, "days": [7]}
        assert c.post(f"/api/simple/reports/{rid}/links", json={"days": 30}, headers=ed).status_code == 400
        path.write_text(was + "sharing:\n  public_links: false\n")
        clear_config_cache()
        assert read(c, ed, rid)["sharing"]["enabled"] is False
        assert c.post(f"/api/simple/reports/{rid}/links", json={"days": 7}, headers=ed).status_code == 403
        assert c.get(f"/api/simple/shared/{key}").status_code == 403
    finally:
        path.write_text(was)
        clear_config_cache()


def test_someone_a_policy_limits(c, team):
    """They do not read past the policy in a report someone else prepared, and cannot share it."""
    from havn.engine.row_policies import create_row_policy, delete_row_policy
    from havn.server.deps import get_shared_conn

    ed, vi, admin = h(team, "ed"), h(team, "vi"), h(team, "admin")
    rid = make(c, admin)
    c.patch(f"/api/simple/reports/{rid}", json={"comments": {SLUG: "Nordlys is the largest"}}, headers=admin)
    assert prepare(c, admin, rid)["sections"][0]["limited"] is False
    cur = get_shared_conn().cursor()
    policy = create_row_policy(cur, schema_name="gold", table_name="revenue_by_customer_month", filter_sql="revenue < 50000",
                               exempted_roles=["admin"])
    try:
        (s,) = read(c, vi, rid)["sections"]
        assert s["problem"] is None and s["yours"] is True and 0 < s["value"] < 1230111 and s["comment"] == "", "their own part, and no words about the whole"
        assert "yours" not in read(c, admin, rid)["sections"][0]
        drilled = c.get(f"/api/simple/reports/{rid}/drill/{SLUG}", headers=vi)
        assert drilled.status_code == 400, "it asks which number, as for everybody else"
        nothing = create_row_policy(cur, schema_name="gold", table_name="revenue_by_customer_month", filter_sql="false", exempted_roles=["admin"])
        (s,) = read(c, vi, rid)["sections"]
        assert s["problem"] == "withheld" and "value" not in s and s["comment"] == ""
        delete_row_policy(cur, nothing["id"])
        assert c.post(f"/api/simple/reports/{rid}/links", json={"days": 7}, headers=ed).status_code == 403
        assert read(c, admin, rid)["sections"][0]["value"] == pytest.approx(1230111.78)
        # Prepared by someone who is limited: it says so, on the shared page too.
        own = make(c, ed)
        (s,) = prepare(c, ed, own)["sections"]
        assert s["limited"] is True and s["value"] < 1230111
        _, key = share(c, ed, own)
        assert c.get(f"/api/simple/shared/{key}").json()["sections"][0]["limited"] is True
    finally:
        delete_row_policy(cur, policy["id"])


def test_simple_only_users_open_links_and_nothing_more(c, team):
    admin, kari = h(team, "admin"), h(team, "kari")
    rid = make(c, kari)
    prepare(c, kari, rid)
    _, key = share(c, kari, rid)
    assert c.get(f"/api/simple/shared/{key}", headers=kari).status_code == 200

    did = c.post("/api/dashboards", json={"name": "Board"}, headers=admin).json()["id"]
    public = c.post(f"/api/dashboards/{did}/shares", json={"mode": "public", "view_as_role": "viewer"}, headers=admin).json()
    signed = c.post(f"/api/dashboards/{did}/shares", json={"mode": "signed_in"}, headers=admin).json()
    token, sid = public["token"], signed.get("id") or signed["share"]["id"]
    assert c.get(f"/api/published/{token}", headers=kari).status_code == 200
    assert c.get(f"/api/published/{sid}", headers=admin).status_code == 200
    r = c.get(f"/api/published/{sid}", headers=kari)
    assert r.status_code == 403 and "simple view" in r.json()["detail"]
    for path in ("/api/dashboards", f"/api/dashboards/{did}", "/api/publishedx", "/api/published"):
        assert c.get(path, headers=kari).status_code == 403, path


def test_the_shared_page_allows_nothing_from_elsewhere(c, team):
    r = c.get("/r/some-key")
    policy = r.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "script-src 'self';" in policy and "frame-ancestors 'none'" in policy
    assert "http" not in policy
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in r.headers["x-robots-tag"]
    assert "shop" not in r.text


def test_a_schedule_writes_a_job_and_its_draft_is_on_the_first_page(c, team):
    from havn.engine.orchestration import execute_job, find_job, resolve_execution_plan
    from havn.engine.transform.discovery import build_dag, discover_all_models
    from havn.server.deps import get_config, get_shared_conn

    ed = h(team, "ed")
    project = team["project"]
    rid = make(c, ed, title="Monthly")
    assert c.post(f"/api/simple/reports/{rid}/schedule", json={"day": 31, "hour": 6}, headers=ed).status_code == 422
    r = c.post(f"/api/simple/reports/{rid}/schedule", json={"day": 10, "hour": 6}, headers=ed)
    assert r.status_code == 200, r.text
    made = r.json()
    assert (made["day"], made["hour"], made["period_kind"]) == (10, 6, "month") and made["next_run_at"]
    assert c.post(f"/api/simple/reports/{rid}/schedule", json={"day": 1, "hour": 6}, headers=ed).status_code == 409
    job = find_job(project, f"simple-report-{made['id']}")
    assert job.targets[0].startswith("ingest/") and job.targets[-1] == "gold.revenue_by_customer_month"
    assert c.get("/api/simple/home", headers=ed).json()["review"] == []

    cur = get_shared_conn().cursor()
    plan = resolve_execution_plan(job.targets, build_dag(discover_all_models(project, get_config())), project, conn=cur,
                                  resolve=job.resolve)
    assert plan.steps[0].type == "ingest"
    assert execute_job(job, plan, cur, project).status == "success"
    (card,) = c.get("/api/simple/home", headers=ed).json()["review"]
    # The draft someone had started for the same month is the one to review.
    assert card["id"] == rid and card["title"] == "Monthly" and card["review"] and card["refresh_failed"] is False
    assert c.get("/api/simple/home", headers=h(team, "vi")).json()["review"] == []
    draft = read(c, ed, card["id"])
    assert draft["schedule"]["id"] == made["id"] and draft["state"] == "draft"
    prepare(c, ed, card["id"])
    assert c.get("/api/simple/home", headers=ed).json()["review"] == []

    assert [s["id"] for s in c.get("/api/simple/reports", headers=ed).json()["schedules"]] == [made["id"]]
    assert c.delete(f"/api/simple/report-schedules/{made['id']}", headers=ed).status_code == 200
    assert find_job(project, f"simple-report-{made['id']}") is None
    assert read(c, ed, card["id"])["state"] == "ready"
