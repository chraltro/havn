"""What somebody has asked before is found again, and an answer that was deleted can be had back."""

from __future__ import annotations

from tests.test_wizard_disconnect import ready_answer, start
from tests.test_wizard_new_question import connect_sample, relations, step_to
from tests.test_wizard_new_source import client_for, project, provider  # noqa: F401 - fixtures


def recent(c) -> list[dict]:
    return c.get("/api/simple/home?locale=en").json()["recent"]


def test_what_was_asked_is_there_saved_or_not_and_not_when_it_was_cancelled(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        assert recent(c) == []
        slug = ready_answer(c)
        body = step_to(c, start(c, "new_question"), "continue", {"selected": ["outstanding_per_customer"]}, expect="plan_review")
        assert [x.get("slug") for x in recent(c)] == [slug], "one that is only planned has no answer to open"
        body = step_to(c, body, "build", expect="result")
        assert [(x.get("id"), x.get("slug")) for x in recent(c)] == [(body["session"]["id"], None), (None, slug)]
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        assert [x.get("slug") for x in recent(c)] == [slug]


def test_a_deleted_answer_comes_back_with_its_table(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        before = c.get(f"/api/simple/answers/{slug}").json()
        assert c.delete(f"/api/simple/answers/{slug}?all=true&later=true").status_code == 200
        assert c.get(f"/api/simple/answers/{slug}").status_code == 404 and recent(c)[0]["deleted"] == slug
        assert "revenue_by_month" in relations("gold"), "it waits for somebody to regret it"
        assert c.post(f"/api/simple/answers/{slug}/put-back").json() == {"slug": slug}
        now = c.get(f"/api/simple/answers/{slug}").json()
        assert now["table"] == before["table"] and now["checks"] == before["checks"]
        # The rest is not taken from an answer that is there.
        assert c.delete(f"/api/simple/answers/{slug}/rest").status_code == 200 and "revenue_by_month" in relations("gold")


def test_what_only_it_used_goes_when_nobody_wants_it_back(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        c.delete(f"/api/simple/answers/{slug}?all=true&later=true")
        assert c.delete(f"/api/simple/answers/{slug}/rest").status_code == 200
        assert "revenue_by_month" not in relations("gold") and recent(c) == []
        assert c.post(f"/api/simple/answers/{slug}/put-back").status_code == 404
        assert c.delete("/api/simple/answers/..%2Fx/rest").status_code in (404, 405)


def test_a_new_answer_does_not_get_the_name_a_deleted_one_has(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        c.delete(f"/api/simple/answers/{slug}")
        assert ready_answer(c) != slug
        assert c.post(f"/api/simple/answers/{slug}/put-back").status_code == 200
        titles = [a["title"] for a in c.get("/api/simple/home").json()["answers"]]
        assert len(titles) == 2


def test_two_answers_on_one_page_have_two_names(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        ready_answer(c)
        body = step_to(c, start(c, "new_question"), "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
        step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="question_done")
        titles = sorted(a["title"] for a in c.get("/api/simple/home").json()["answers"])
        assert titles[1] == f"{titles[0]} 2"
