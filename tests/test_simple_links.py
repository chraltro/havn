"""Links to answers, dashboards and reports: what the reader gets, and who may make one."""

from __future__ import annotations

import json
import re

import pytest

from havn.together import link_pages
from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401 - fixture
from tests.test_simple_reports import make, prepare


@pytest.fixture
def c(world):  # noqa: F811
    with serve(world["project"]) as client:
        yield client


@pytest.fixture
def board(c, world):  # noqa: F811
    admin = h(world, "admin")
    r = c.post("/api/simple/dashboards", json={"title": "Sales"}, headers=admin)
    assert r.status_code == 200, r.text
    made = r.json()["id"]
    assert c.post(f"/api/simple/dashboards/{made}/tiles", json={"answer": SLUG}, headers=admin).status_code == 200
    return made


def names_of(c, who: dict) -> list[str]:
    table = c.get(f"/api/simple/answers/{SLUG}", headers=who).json()["table"]
    at = [x["name"] for x in table["columns"]].index("customer_name")
    return sorted({row[at] for row in table["rows"]})


def share(c, who: dict, kind: str, about: str, **body) -> str:
    r = c.post(f"/api/simple/share/{kind}/{about}", json=body, headers=who)
    assert r.status_code == 200, r.text
    assert r.json()["path"].startswith("/r/")
    return r.json()["path"][3:]


@pytest.mark.parametrize("kind", ["answer", "dashboard", "report"])
def test_the_sender_sees_the_copy_and_chooses_the_names(c, world, board, kind):  # noqa: F811
    admin = h(world, "admin")
    names = names_of(c, admin)
    about = {"answer": SLUG, "dashboard": board}.get(kind) or make(c, admin)
    if kind == "report":
        prepare(c, admin, about)
    at = f"/api/simple/share/{kind}/{about}"

    before = c.get(at, headers=admin).json()
    assert before["hidden"] and set(before["hidden"]) <= set(names) and before["links"] == []
    copy = json.dumps(before["copy"], ensure_ascii=False)
    assert not [n for n in names if n in copy] and "***" in copy
    key = share(c, admin, kind, about)
    page = c.get(f"/api/simple/shared/{key}")
    assert page.status_code == 200 and page.json()["kind"] == kind and page.json()["starred"]
    assert not [n for n in names if n in page.text]
    for secret in ('"gold.', "SELECT", key):
        assert secret not in page.text, secret

    shown = c.get(at, params={"names": True}, headers=admin).json()
    assert shown["hidden"] == [] and before["hidden"][0] in json.dumps(shown["copy"], ensure_ascii=False)
    named = share(c, admin, kind, about, names=True, days=7)
    page = c.get(f"/api/simple/shared/{named}")
    assert before["hidden"][0] in page.text and not page.json()["starred"]

    listed = [x for x in c.get("/api/simple/links", headers=admin).json()["links"] if x["about"] == about]
    listed.sort(key=lambda x: x["names"])
    assert [(x["kind"], x["names"], x["view_count"], x["can_revoke"]) for x in listed] == [
        (kind, False, 1, True), (kind, True, 1, True)]
    assert key not in json.dumps(listed)
    assert c.delete(f"/api/simple/links/{kind}/{listed[0]['id']}", headers=admin).status_code == 200
    assert c.get(f"/api/simple/shared/{key}").status_code == 410
    assert c.get(f"/api/simple/shared/{named}").status_code == 200
    assert len(c.get(at, headers=admin).json()["links"]) == 1


def test_a_column_hidden_from_people_is_stars_in_every_link(c, world):  # noqa: F811
    from havn.engine.masking import create_policy, delete_policy, list_policies
    from havn.server.deps import get_shared_conn

    admin = h(world, "admin")
    names = names_of(c, admin)
    cur = get_shared_conn().cursor()
    create_policy(cur, schema_name="bronze", table_name="acc_customer", column_name="customer_name", method="redact",
                  exempted_roles=["admin"])
    try:
        text = c.get(f"/api/simple/shared/{share(c, admin, 'answer', SLUG, names=True)}").text
        assert not [n for n in names if n in text]
    finally:
        for p in list_policies(cur):
            if p["table_name"] == "acc_customer" and p["exempted_roles"] == ["admin"]:
                delete_policy(cur, p["id"])


def test_only_those_who_may_make_public_links(c, world, board):  # noqa: F811
    admin = h(world, "admin")
    for kind, about in (("answer", SLUG), ("dashboard", board)):
        assert c.get(f"/api/simple/share/{kind}/{about}", headers=h(world, "vi")).status_code == 403
        seen = c.get(f"/api/simple/share/{kind}/{about}", headers=h(world, "ed")).json()
        assert seen["may"] is False and "admin" in seen["administrators"]
        for who in ("ed", "vi"):
            assert c.post(f"/api/simple/share/{kind}/{about}", json={}, headers=h(world, who)).status_code == 403
    assert c.post(f"/api/simple/share/dashboard/{board}/ask", headers=h(world, "ed")).status_code == 200
    (ask,) = c.get("/api/simple/home", headers=admin).json()["asked"]
    assert (ask["name"], ask["share"]) == ("ed", {"kind": "dashboard", "about": board}) and ask["what"].startswith("Sales")
    assert c.get("/api/simple/links", headers=h(world, "vi")).status_code == 403
    assert not any(x["can_revoke"] for x in c.get("/api/simple/links", headers=h(world, "ed")).json()["links"]
                   if x["kind"] != "report")
    assert c.post(f"/api/simple/share/answer/{SLUG}", json={"days": 365}, headers=admin).status_code == 400
    assert c.post("/api/simple/share/answer/nope", json={}, headers=admin).status_code == 404
    assert c.get("/api/simple/shared/nope").status_code == 404


def test_a_link_opens_nothing_that_took_the_answers_place(c, world):  # noqa: F811
    from havn.engine.wizard.saved import answers

    admin = h(world, "admin")
    key = share(c, admin, "answer", SLUG)
    path = world["project"] / "simple" / "answers" / f"{SLUG}.yml"
    was = path.read_text()
    try:
        path.write_text(was.replace(str(answers.load_answer(world["project"], SLUG)["created_at"]), "2999-01-01T00:00:00+00:00"))
        assert c.get(f"/api/simple/shared/{key}").status_code == 404
    finally:
        path.write_text(was)
    assert c.get(f"/api/simple/shared/{key}").status_code == 200


def test_whoever_opens_a_dead_link_is_told_who_took_it_back(c, world):  # noqa: F811
    admin = h(world, "admin")
    plain, named = share(c, admin, "answer", SLUG), share(c, admin, "answer", SLUG, names=True)
    assert c.get(f"/api/simple/shared/{plain}").status_code == 200
    uses = c.get(f"/api/simple/answers/{SLUG}/uses", headers=admin).json()
    assert uses["links"] >= 2 and uses["views"] >= 1
    assert c.delete(f"/api/simple/answers/{SLUG}", headers=admin).status_code == 200
    try:
        told = [c.get(f"/api/simple/shared/{key}") for key in (plain, named)]
        assert [r.status_code for r in told] == [410, 410]
        assert told[0].json()["detail"]["by"] and "admin" not in told[0].json()["detail"]["by"].lower(), "no person's name where the link had none"
    finally:
        assert c.post(f"/api/simple/answers/{SLUG}/put-back", headers=admin).status_code == 200
    assert c.get(f"/api/simple/shared/{plain}").status_code == 200, "and it works again when the answer is back"


@pytest.mark.parametrize("kind", ["answer", "dashboard"])
def test_a_link_says_who_it_is_for_and_can_keep_its_numbers(c, world, board, kind):  # noqa: F811
    admin = h(world, "admin")
    about = {"answer": SLUG, "dashboard": board}[kind]
    key = share(c, admin, kind, about, names=True, sent_to=" Kona ", frozen=True)
    follows = share(c, admin, kind, about, names=True, sent_to="Styret")
    path = world["project"] / "simple" / "answers" / f"{SLUG}.yml"
    was = path.read_text()
    first = c.get(f"/api/simple/shared/{key}").json()
    try:
        path.write_text(was.replace("spec:\n", "spec:\n  limit: 2\n", 1) if "limit:" not in was else re.sub(r"limit: \d+", "limit: 2", was, count=1))
        kept, now = c.get(f"/api/simple/shared/{key}").json(), c.get(f"/api/simple/shared/{follows}").json()
        # The numbers are the same, and the reader is told that they are others now.
        assert kept == {**first, "moved": kind == "answer" or kept["moved"]} and kept["kept_from"]
        assert first["moved"] is False
        assert now["kept_from"] is None
        if kind == "answer":
            assert len(now["table"]["rows"]) == 2 < len(kept["table"]["rows"])
    finally:
        path.write_text(was)
    listed = {x["sent_to"]: x for x in c.get("/api/simple/links", headers=admin).json()["links"] if x["about"] == about}
    assert listed["Kona"]["frozen"] and not listed["Styret"]["frozen"]
    assert (listed["Kona"]["view_count"], listed["Styret"]["view_count"]) == (2, 1)
    assert listed["Kona"]["last_viewed_at"]
    # The sender's own look is not one of theirs.
    assert c.get(f"/api/simple/shared/{key}", params={"own": True}).status_code == 200
    again = next(x for x in c.get("/api/simple/links", headers=admin).json()["links"] if x["id"] == listed["Kona"]["id"])
    assert (again["view_count"], again["last_viewed_at"]) == (2, listed["Kona"]["last_viewed_at"])
    # What was kept goes with the link.
    assert c.delete(f"/api/simple/links/{kind}/{again['id']}", headers=admin).status_code == 200
    from havn.server.deps import get_shared_conn

    assert get_shared_conn().cursor().execute("SELECT frozen_page FROM _havn.dashboard_shares WHERE id = ?", [again["id"]]).fetchone() == (None,)


def test_names_are_found_where_the_two_copies_differ():
    own = {"title": "Nord AS best", "rows": [["Nord AS", 3], ["Øst", 2]], "caveat": "Nord AS is counted twice."}
    theirs = {"title": "Nord AS best", "rows": [["***", 3], ["***", 2]], "caveat": "Nord AS is counted twice."}
    names = link_pages.left_out(own, theirs)
    assert names == ["Nord AS", "Øst"]
    page = link_pages.without(theirs, names)
    assert page["caveat"] == "*** is counted twice." and page["title"] == "Nord AS best"
    assert link_pages.written_with(page, names) == [{"text": "Nord AS best", "names": ["Nord AS"]}]


def test_nothing_beside_a_hidden_name_gives_it_away():
    from havn.engine.ai.gate import give_away
    from havn.engine.wizard.flows.question.result import table_payload

    columns = ["customer_name", "org_number", "Kundenr", "invoice_number", "e_mail", "account_number", "product_name", "due_date", "amount"]
    assert give_away(columns, ["customer_name"]) == {"org_number", "Kundenr", "invoice_number", "e_mail"}
    # A hidden amount says nothing about who, so the number stands beside it.
    assert give_away(["org_number", "salary"], ["salary"]) == set()

    got = {"columns": ["customer_name", "org_number", "amount"], "column_types": ["VARCHAR", "VARCHAR", "DOUBLE"],
           "rows": [["*** 3f9a1c2e", "915273846", 10.0], [None, None, 2.0]], "row_count": 2, "truncated": False}
    table = table_payload({**got, "masked": ["customer_name"]})
    assert table["rows"] == [["*** 3f9a1c2e", "***", 10.0], [None, None, 2.0]]
    assert [c.get("hidden") for c in table["columns"]] == [True, True, None]
    assert table_payload(got)["rows"][0][1] == "915273846"


def test_a_link_to_a_report_stars_what_stands_beside_the_name(c, world, monkeypatch):  # noqa: F811
    from havn.engine.wizard.saved import answers

    class Policies:
        masks = [{"schema_name": "gold", "table_name": "due", "column_name": "customer_name"}]

    monkeypatch.setattr(answers, "policies_for", lambda *a: Policies)
    section = {"slug": "due", "relations": ["gold.due"], "metric": None, "value": None, "problem": None,
               "table": {"columns": [{"name": "customer_name"}, {"name": "org_number"}, {"name": "due"}],
                         "rows": [["Fjell AS", "915273846", 12.0]]}}
    got = link_pages.masked_for_link(None, world["project"], section, {})
    assert got["table"]["rows"] == [["***", "***", 12.0]]
    assert all(col["hidden"] for col in got["table"]["columns"][:2])


def test_what_is_hidden_from_the_sender_is_not_in_the_copy_shown_beforehand(c, world):  # noqa: F811
    admin, ed = h(world, "admin"), h(world, "ed")
    names = names_of(c, admin)

    def shown(who):
        text = c.get(f"/api/simple/share/answer/{SLUG}?names=true", headers=who).text
        return [n for n in names if n in text]

    assert shown(ed) == names
    tables = [t["table"] for t in c.get("/api/simple/people/ed/sees", headers=admin).json()["tables"]]
    assert tables and c.get("/api/simple/people/ed/sees", headers=ed).status_code == 403
    try:
        for t in tables:
            assert c.put("/api/simple/people/ed/sees", json={"table": t, "rows": "none"}, headers=admin).status_code == 200
        assert shown(ed) == [] and shown(admin) == names
        said = c.get(f"/api/simple/answers/{SLUG}?locale=en", headers=ed).json()["headline"]["yours"]
        assert said.startswith("You do not have access to these numbers")
    finally:
        for t in tables:
            c.put("/api/simple/people/ed/sees", json={"table": t, "rows": "all"}, headers=admin)
    assert shown(ed) == names


def test_an_administrator_sees_who_has_opened_what_this_week(c, world):  # noqa: F811
    from havn.engine.wizard.saved import last_opened

    admin, slug = h(world, "admin"), SLUG
    for who in ("vi", "ed", "vi"):
        assert c.get(f"/api/simple/answers/{slug}", headers=h(world, who)).status_code == 200
    page = next(p for p in c.get("/api/simple/links", headers=admin).json()["opened"] if p["about"] == slug)
    assert page["kind"] == "answer" and page["title"] and [p["name"] for p in page["people"]].count("vi") == 1 and {"ed", "vi"} <= {p["name"] for p in page["people"]}
    # Nobody else is told, one who looks as somebody else is nobody, and it is gone after a week.
    assert c.get("/api/simple/links", headers=h(world, "ed")).json()["opened"] is None
    root = world["project"]
    last_opened.note(root, {"username": "seen_as", "viewed_by": "ad"}, "answer", slug)
    assert all(p["username"] != "seen_as" for x in last_opened.lately(root) for p in x["people"])
    path = last_opened._file(root)
    path.write_text(json.dumps({k: "2026-01-01T00:00:00+00:00" for k in json.loads(path.read_text())}))
    assert last_opened.lately(root) == []
    last_opened.note(root, {"username": "vi"}, "answer", slug)
    assert len(json.loads(path.read_text())) == 1  # what is older is not kept
