"""Changing a dashboard in words: what is proposed, what is carried out, and that nothing else moves."""

from __future__ import annotations

import json

import duckdb
import pytest

from havn.engine.dashboards import store
from havn.engine.wizard import prompts
from havn.engine.wizard.dashboards import dashboard_change
from tests.test_wizard_new_dashboard import (
    Planner,
    asked,
    item,
    notes,
    opened,
    proposed,
    start,
    typed,
    worked_out,
)
from tests.test_wizard_new_question import (
    FAN_OUT,
    add_orders,
    built_plan,
    connect_sample,
    step_to,
    webshop_plan,
)
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    project,
    provider,
    query,
)

SALES = ["Revenue per month", "Outstanding per customer", "Revenue per customer per month", "Overdue per customer"]


def tile(id: str, **changed) -> dict:
    return {"id": id, "question": None, "name": None, "title": None, "form": None, "step": None, "size": None, **changed}


def reply(*tiles, remove=(), title=None, period=None, note=None) -> dict:
    return {"title": title, "tiles": list(tiles), "remove": list(remove), "period": period, "note": note}


def ready_set(c) -> str:
    """A dashboard with the four tiles of the set about sales, in the order of ``SALES``."""
    done = step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
    return done["step"]["props"]["forward"].rsplit("/", 1)[1]


def seen(c, d: str) -> dict:
    return c.get(f"/api/simple/dashboards/{d}", params={"locale": "en"}).json()


def titles(c, d: str) -> list[str]:
    return [t["title"] for t in seen(c, d)["tiles"]]


def change(c, d: str, text: str = "change it", expect: str = "proposal") -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": "new_dashboard", "locale": "en", "dashboard": d})
    assert r.status_code == 200, r.text
    return step_to(c, r.json(), "continue", {"selected": []}, text=text, expect=expect)


def texts(body: dict) -> list[str]:
    return [k["value"] for k in body["step"]["props"]["children"] if k["kind"] == "text"]


def test_tiles_are_changed_removed_and_moved_and_the_rest_stays(project, provider):
    fake = provider["p"] = Planner(reply(
        tile("t4", size="wide"), tile("t1", form="line", step="quarter"), tile("t3"),
        remove=["t2"], title="Sales", period="last_year"))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        before, models = seen(c, d), sorted((project / "transform").rglob("*.sql"))
        body = change(c, d, "make overdue larger and put it first")
        assert body["step"]["title"] == "Changes to Sales and customers"
        assert proposed(body) == [
            ["Overdue per customer", "Becomes wide. Stands first"],
            ["Revenue per month", "Is shown as line. Is shown per quarter"],
            ["Outstanding per customer", "Is removed"]]
        said = texts(body)
        assert "The dashboard is named “Sales”." in said and "The dashboard opens with the numbers for last year." in said
        assert said[-1] == "The rest of the dashboard stays as it is."
        assert seen(c, d) == before, "nothing changes before it is approved"

        done = step_to(c, body, "create", expect="dashboard_done")
        assert done["step"]["props"]["forward"] == f"/simple/d/{d}"
        assert done["step"]["props"]["period"] == {"dashboard": d, "id": "last_year"}
        after = seen(c, d)
        assert after["title"] == "Sales" and after["period"]["id"] == "last_year"
        assert [(t["title"], t["form"], t["step"], t["size"]) for t in after["tiles"]] == [
            ("Overdue per customer", "bars", None, "wide"), ("Revenue per quarter", "line", "quarter", "wide"),
            ("Revenue per customer per month", "bars", "month", "small")]
        # The tiles are the ones that stood there, and nothing was built for it.
        assert {t["id"] for t in after["tiles"]} < {t["id"] for t in before["tiles"]}
        assert sorted((project / "transform").rglob("*.sql")) == models
        assert len(c.get("/api/simple/dashboards").json()["dashboards"]) == 1
    assert len(fake.sent) == 1 and fake.planned == []
    assert query("SELECT DISTINCT purpose FROM _havn.ai_calls") == [("plan_dashboard",)]


def test_the_owners_own_words_stand_on_the_dashboard(project, provider):
    fake = provider["p"] = Planner(
        {**reply(tile("t1"), tile("t2")), "texts": [{"id": None, "text": "The margin fell in October.", "before": None}]})
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        was = titles(c, d)
        body = change(c, d, 'Write "The margin fell in October." at the top')
        assert proposed(body)[0] == ["Text", "Is added: “The margin fell in October.”. Stands first"]
        step_to(c, body, "create", expect="dashboard_done")
        first, *rest = seen(c, d)["tiles"]
        assert first["text"] == "The margin fell in October." and [t["title"] for t in rest] == was
        fake.reply = {**reply(tile("t1"), tile("t2"), tile("t3")), "texts": [{"id": "t1", "text": "It rose again.", "before": None}]}
        body = change(c, d, "Let the text say: It rose again.")
        assert proposed(body) == [["Text", "Now says “It rose again.”"]]
        step_to(c, body, "create", expect="dashboard_done")
        now = seen(c, d)["tiles"]
        assert now[0]["text"] == "It rose again." and len(now) == len(was) + 1
    assert "never write in \"note\" that it has not" in prompts.CHANGE_DASHBOARD and fake.planned == []


def test_a_text_stands_above_the_tile_it_is_about():
    d, tiles = board("a", "b", "c")
    for before, want in (("t2", ["w1", "text1", "w2", "w3"]), ("last", ["w1", "w2", "w3", "text1"]), (None, ["text1", "w1", "w2", "w3"])):
        change, _, _ = dashboard_change.read_change({**reply(), "texts": [{"text": "x", "before": before}]}, d, tiles, {}, 5, "en")
        assert change["order"] == want and not dashboard_change.moved(change)


def test_a_tile_the_model_does_not_mention_stays(project, provider):
    provider["p"] = Planner(reply(tile("t1", form="line")))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        body = change(c, d)
        assert proposed(body) == [["Revenue per month", "Is shown as line"]]
        step_to(c, body, "create", expect="dashboard_done")
        assert titles(c, d) == SALES and seen(c, d)["tiles"][0]["form"] == "line"


def test_a_chart_gets_another_look(project, provider):
    provider["p"] = Planner(
        reply(tile("t1", look={"colors": [{"of": "Revenue", "color": "red"}], "grid": False, "values": True}),
              tile("t2"), tile("t3", rows=3, look={"colors": [{"of": "Nobody Ltd", "color": "blue"}]}), tile("t4", look={"max": 5})))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        body = change(c, d, "make revenue red, without grid lines")
        assert proposed(body) == [
            ["Revenue per month", "Colour: red. The numbers are written in the chart. Without grid lines"],
            ["Revenue per customer per month", "Shows 3 rows"]]
        assert notes(body, "warn") == [
            "“Nobody Ltd” was not found in “Revenue per customer per month”, so that colour is left out.",
            "“Overdue per customer” is shown as bars per name, where this cannot be changed: where the axis ends."]
        assert not seen(c, d)["tiles"][0]["look"]
        step_to(c, body, "create", expect="dashboard_done")
        first, _, third, _ = seen(c, d)["tiles"]
        assert first["look"] == {"seriesColors": {first["metric"]: "var(--hv-8)"}, "showGridlines": False, "showDataLabels": True}
        assert third["rows"] == 3 and len(third["bars"]) == 3 and not third["look"]
        # The engineer view draws the widget from the same settings.
        kept = c.get(f"/api/dashboards/{d}").json()["widgets"]
        assert any((w["config"] or {}).get("seriesColors") == {first["metric"]: "var(--hv-8)"} for w in kept)
        # Asked once more, there is nothing to do.
        again = change(c, d, expect="pick")
        assert again["step"]["error"]


def test_a_new_number_is_shown_with_how_it_is_calculated_then_made(project, provider):
    fake = provider["p"] = Planner(
        reply(tile("t1"), asked("Revenue per customer?", "wz"), tile("t2"), tile("t3"), tile("t4")),
        plans={"Revenue per customer?": built_plan()})
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        body = change(c, d, "add revenue per customer")
        assert proposed(body) == [["Revenue per customer", "Is made and added, shown as bars per name. Stands as number 2"]]
        assert worked_out(body)[0] == ("Revenue per customer", "Invoiced amount excluding VAT per customer.")
        assert titles(c, d) == SALES
        step_to(c, body, "create", expect="dashboard_done")
        assert titles(c, d) == [SALES[0], "Revenue per customer", *SALES[1:]]
        made = seen(c, d)["tiles"][1]
        assert made["value"] == pytest.approx(float(query("SELECT SUM(amount_ex_vat) FROM bronze.acc_invoice")[0][0]))
    assert len(fake.planned) == 1


def test_a_tile_that_is_worked_out_in_another_way_keeps_its_name_look_size_and_place(project, provider):
    provider["p"] = Planner(
        # Wider than the room beside the first one, it stands under it, as the third.
        reply(tile("t1"), tile("t2"), {**asked("Revenue per customer from orders?", "wz"), "form": None, "title": "Another name from the model",
                                       "instead_of": "t3"}, tile("t4")),
        plans={"Revenue per customer from orders?": built_plan()})
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        old = seen(c, d)["tiles"][1]
        style = {"title": "Best this week \U0001F497", "size": "wide", "rows": 3, "look": {"colors": [{"of": old["metric"], "color": "pink"}]}}
        r = c.patch(f"/api/simple/dashboards/{d}/tiles/{old['id']}", json=style)
        assert r.status_code == 200, r.text
        body = change(c, d, "count it from the orders")
        said = dict(proposed(body))
        # The model names what it makes. The tile is not renamed for it.
        assert said["Best this week \U0001F497"] == "Is calculated anew: Revenue per customer. Its name, colours, size and place stay as they are"
        assert not any("removed" in x for x in said.values())
        step_to(c, body, "create", expect="dashboard_done")
        tiles = seen(c, d)["tiles"]
        assert len(tiles) == 4
        now = next(t for t in tiles if t["id"] == old["id"])
        assert now["title"] == "Best this week \U0001F497"
        assert now["answer"] != old["answer"] and now["metric"] != old["metric"]
        assert now["look"] == {"seriesColors": {now["metric"]: "var(--hv-5)"}} and now["size"] == "wide" and now["chosen"]["rows"] == 3


def test_a_number_that_cannot_be_made_leaves_the_dashboard_as_it_was(project, provider):
    wrong = built_plan(controls=[{"id": "t", "label": "All invoices", "strict": True,
                                  "sql": "SELECT SUM(amount_ex_vat) + 1 AS value FROM bronze.acc_invoice"}])
    provider["p"] = Planner(reply(tile("t1", form="line"), asked("Revenue per customer?", "wz"), remove=["t2"]),
                            plans={"Revenue per customer?": wrong}, repairs={"Revenue per customer?": wrong})
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        before = seen(c, d)
        body = step_to(c, change(c, d), "create", expect="proposal")
        assert "not changed yet" in body["step"]["error"]
        assert [r[0] for r in proposed(body)] == ["Revenue per month", "Outstanding per customer"]
        assert notes(body, "warn")[0].startswith("Revenue per customer: ")
        assert seen(c, d) == before
        # The user decides whether the rest is worth doing without it.
        done = step_to(c, body, "create", expect="dashboard_done")
        assert done["step"]["props"]["tone"] == "success"
        assert titles(c, d) == [SALES[0], *SALES[2:]]


def test_two_people_at_once_lose_nothing(project, provider):
    provider["p"] = Planner(reply(tile("t4"), tile("t1", form="line"), tile("t3", form="table"), remove=["t2"]))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        body = change(c, d)
        at, tiles = f"/api/simple/dashboards/{d}", seen(c, d)["tiles"]
        # Meanwhile someone adds a tile, widens one and removes one that was to be changed.
        added = c.post(at + "/tiles", json={"answer": "revenue-per-month", "step": "year"}).json()["added"]
        assert c.patch(f"{at}/tiles/{tiles[0]['id']}", json={"size": "small", "title": "Mine"}).status_code == 200
        assert c.delete(f"{at}/tiles/{tiles[2]['id']}").status_code == 200
        done = step_to(c, body, "create", expect="dashboard_done")
        props = done["step"]["props"]
        assert "Revenue per customer per month" in props["text"] and "forward" not in props
        after = seen(c, d)["tiles"]
        assert {t["id"] for t in after} == {tiles[0]["id"], tiles[3]["id"], added}
        mine = next(t for t in after if t["id"] == tiles[0]["id"])
        assert (mine["form"], mine["size"], mine["title"]) == ("line", "small", "Mine")


def test_a_deleted_dashboard_is_said(project, provider):
    provider["p"] = Planner(reply(tile("t1", form="line")))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        body = change(c, d)
        c.delete(f"/api/simple/dashboards/{d}")
        r = step_to(c, body, "create")
        assert "has been deleted" in json.dumps(r["step"])
        gone = c.post("/api/wizard/sessions", json={"kind": "new_dashboard", "dashboard": d})
        assert gone.status_code == 404


def test_leaving_it_changes_nothing_and_leads_back(project, provider):
    provider["p"] = Planner(reply(tile("t1", form="line"), remove=["t2"]))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        before = seen(c, d)
        body = step_to(c, change(c, d), "leave", expect="cancelled")
        assert body["step"]["props"]["forward"] == f"/simple/d/{d}" and body["session"]["finished"]
        assert seen(c, d) == before


@pytest.mark.parametrize("raw,said", [
    (reply(), "Write which tile"),
    (reply(tile("t1"), tile("t2"), note="A tile cannot be red."), "A tile cannot be red."),
    # What only the engineer view has a field for is said with the way there, and never as something havn cannot do.
    ({**reply(tile("t1"), tile("t2")), "elsewhere": ["tooltip"]}, "You set this yourself in the engineer view: the text at a mark."),
    (reply(tile("t2", form="line")), "cannot be shown the way you asked"),
    (RuntimeError("no such model"), "The dashboard is as it was"),
])
def test_nothing_to_do_is_said_with_the_text_kept(project, provider, raw, said):
    provider["p"] = Planner(raw)
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        body = change(c, d, "make it red", expect="pick")
        assert said in body["step"]["error"] and body["step"]["props"]["text"] == "make it red"
        assert titles(c, d) == SALES
        # What can be done instead is about this dashboard.
        tries = body["step"]["props"]["tries"]
        assert tries[0] == "Make all the charts dark green" and "Put “Overdue per customer” first" in tries


def test_the_model_is_told_what_stands_there_and_no_values(project, provider):
    fake = provider["p"] = Planner(reply())
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        names = [r[0] for r in query("SELECT DISTINCT customer_name FROM bronze.acc_customer WHERE customer_name IS NOT NULL")]
        # What an engineer wrote may quote a value, so neither is repeated.
        query("INSERT INTO _havn.dashboard_widgets (id, dashboard_id, widget_type, source, sql_query, title, position, config) VALUES "
              f"('sql1', '{d}', 'table', 'sql', 'SELECT ''{names[0]}'' AS who', 'One customer', '{{\"x\":0,\"y\":90,\"w\":12,\"h\":4}}', '{{}}'), "
              f"('txt1', '{d}', 'text', 'sql', '{names[1]}', NULL, '{{\"x\":0,\"y\":99,\"w\":12,\"h\":2}}', '{{}}')")
        numbers = [t["value"] for t in seen(c, d)["tiles"] if t.get("value")]
        change(c, d, expect="pick")
    (sent,) = fake.sent
    assert set(sent) == {"text", "locale", "today", "tables", "items", "dashboard"}
    assert set(sent["dashboard"]) == {"title", "period", "tiles"}
    tiles = sent["dashboard"]["tiles"]
    assert [t["title"] for t in tiles] == [*SALES, "One customer", "Text"]
    assert all(set(t) == {"id", "title", "shows", "numbers", "form", "forms", "step", "steps", "size", "rows", "look"} for t in tiles)
    assert tiles[0]["shows"] and tiles[0]["step"] == "month" and "year" in tiles[0]["steps"]
    assert tiles[4]["forms"] == tiles[4]["steps"] == [] and tiles[4]["shows"] == ""
    text = json.dumps(sent, ensure_ascii=False)
    assert len(names) > 10 and not [n for n in names if n in text]
    assert not [n for n in numbers if str(round(n)) in text or f"{n:.2f}" in text]


def test_a_tile_from_the_engineer_view_is_moved_renamed_and_removed_not_rewritten(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        query("INSERT INTO _havn.dashboard_widgets (id, dashboard_id, widget_type, source, sql_query, title, position, config) VALUES "
              f"('sql1', '{d}', 'table', 'sql', 'SELECT 1 AS n', 'Own', '{{\"x\":0,\"y\":90,\"w\":12,\"h\":4}}', '{{}}')")
        provider["p"] = Planner(reply(tile("t5", title="Ours", form="line"), tile("t1")))
        body = change(c, d)
        assert proposed(body) == [["Own", "Is named “Ours”. Stands first"]]
        assert notes(body, "warn") == ["This cannot be shown the way you asked, and stays as it was: Own."]
        step_to(c, body, "create", expect="dashboard_done")
        assert titles(c, d) == ["Ours", *SALES]
        assert query("SELECT widget_type, sql_query FROM _havn.dashboard_widgets WHERE id = 'sql1'") == [("table", "SELECT 1 AS n")]
        provider["p"] = Planner(reply(tile("t2"), remove=["t1"]))
        step_to(c, change(c, d), "create", expect="dashboard_done")
        assert titles(c, d) == SALES


def test_a_suggested_question_ends_up_on_its_dashboard(project, provider):
    idea = "Revenue per customer?"
    provider["p"] = fake = Planner(reply(), plans={idea: built_plan()})
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        query("UPDATE _havn.dashboards SET settings = json_merge_patch(settings, ?)",
              [json.dumps({"suggestions": [idea, "Another?"]})])
        body = change(c, d, idea)
        assert proposed(body) == [["Revenue per customer", "Is made and added, shown as bars per name"]]
        assert fake.sent == [], "the question is known, so nothing has to read it first"
        # Cancelled, it is still suggested.
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel", json={})
        assert seen(c, d)["suggestions"] == [idea, "Another?"] and titles(c, d) == SALES
        step_to(c, change(c, d, idea), "create", expect="dashboard_done")
        assert titles(c, d) == [*SALES, "Revenue per customer"] and seen(c, d)["suggestions"] == ["Another?"]


def test_two_sources_with_the_same_money_are_asked_about_first(project, provider):
    answered = []

    def plan(payload):
        answered.append([c["answer"] for c in payload.get("clarifications") or []])
        return webshop_plan()

    provider["p"] = Planner({"title": "Webshop", "tiles": [asked("Share from the webshop?", "wz"),
                                                           item("ready:revenue_per_month", "line")]},
                            plans={"Share from the webshop?": plan})
    with client_for(project) as c:
        connect_sample(c)
        add_orders()
        body = typed(c, "the webshop", expect="clarify")
        assert "nettbutikk_ordre" in body["step"]["body"] and "Sample company" in body["step"]["body"]
        options = {o["label"]: o["id"] for o in body["step"]["props"]["options"]}
        inside = "Yes, everything in nettbutikk_ordre is also in Sample company"
        body = step_to(c, body, "continue", {"selected": [options[inside]]}, expect="proposal")
        assert answered == [[], [inside]]
        assert len(proposed(body)) == 2
        d = opened(c, step_to(c, body, "create", expect="dashboard_done"))
        assert len(d["tiles"]) == 2 and all(t["problem"] is None and t["value"] for t in d["tiles"])
        assert all({ch["status"] for ch in t["trust"]["checks"]} == {"pass"} for t in d["tiles"])


def test_a_repair_that_brings_in_another_source_asks_before_it_goes_on(project, provider):
    provider["p"] = Planner(reply(asked("Share from the webshop?", "wz"), tile("t1", form="line")),
                            plans={"Share from the webshop?": lambda p: webshop_plan() if p.get("clarifications") else FAN_OUT},
                            repairs={"Share from the webshop?": webshop_plan()})
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        add_orders()
        body = step_to(c, change(c, d), "create", expect="clarify")
        assert titles(c, d) == SALES and not list((project / "transform/gold").glob("wz_*"))
        body = step_to(c, body, "continue", {"selected": [body["step"]["props"]["options"][0]["id"]]}, expect="proposal")
        step_to(c, body, "create", expect="dashboard_done")
        assert len(titles(c, d)) == 5 and seen(c, d)["tiles"][1]["form"] == "line"


def test_a_dashboard_is_on_the_front_page_only_when_somebody_puts_it_there(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        first = ready_set(c)
        assert c.get("/api/simple/dashboards").json()["front"] is None and seen(c, first)["front"] is False
        assert c.put(f"/api/simple/dashboards/{first}/front", json={"on": True}).status_code == 200
        provider["p"] = Planner({"title": "Money", "tiles": [item("answer:outstanding-per-customer", "bars")],
                                 "period": "2026-11", "note": "It cannot be blue."})
        body = typed(c)
        assert "The dashboard opens with the numbers for November 2026." in texts(body)
        assert notes(body, "warn") == ["It cannot be blue."]
        done = step_to(c, body, "create", expect="dashboard_done")
        assert done["step"]["props"]["forward"]
        second = opened(c, done)
        assert second["period"]["id"] == "2026-11" and second["front"] is False
        assert c.get("/api/simple/dashboards").json()["front"] == first
        assert c.put(f"/api/simple/dashboards/{second['id']}/front", json={"on": True}).status_code == 200
        assert c.get("/api/simple/dashboards").json()["front"] == second["id"]
        assert seen(c, first)["front"] is False


def test_a_change_with_only_names_and_places_is_written_once_or_not_at_all(project, provider, monkeypatch):
    provider["p"] = Planner(reply(tile("t4", title="Late"), tile("t1", form="line"), remove=["t2"]))
    with client_for(project) as c:
        connect_sample(c)
        d = ready_set(c)
        before, body = seen(c, d), change(c, d)
        monkeypatch.setattr(store, "save_order", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
        step_to(c, body, "create")
        assert seen(c, d) == before


# ---------------------------------------------------------------------------
# Plain code
# ---------------------------------------------------------------------------


def board(*titles: str) -> tuple[dict, dict]:
    tiles = {f"t{n}": {"widget": f"w{n}", "title": x, "shows": "", "forms": ["figure", "line"], "steps": ["month", "year"],
                       "step": "month", "form": "figure", "size": "small", "named": True} for n, x in enumerate(titles, 1)}
    return {"name": "Board", "settings": {}, "widgets": []}, tiles


def test_a_tile_named_both_ways_stays():
    d, tiles = board("A", "B")
    got, _, _ = dashboard_change.read_change(reply(tile("t1"), tile("t2"), remove=["t2", "t9"]), d, tiles, {}, 5, "en")
    assert got["remove"] == [] and not dashboard_change.does_something(got)


def test_a_name_that_says_the_length_of_time_follows_it():
    d, tiles = board("Wages per month", "Wages")
    got, _, _ = dashboard_change.read_change(reply(tile("t1", step="year"), tile("t2", step="year")), d, tiles, {}, 5, "en")
    assert got["edits"]["w1"]["title"] == "Wages per year"


def test_what_does_not_fit_becomes_a_suggestion():
    d, tiles = board("A")
    many = [asked(f"q{n}?", f"n{n}") for n in range(prompts.MAX_NEW_TILES + 2)]
    _, added, ideas = dashboard_change.read_change(reply(tile("t1"), *many), d, tiles, {}, prompts.MAX_NEW_TILES, "en")
    assert len(added) == prompts.MAX_NEW_TILES and ideas == ["q5?", "q6?"]


def test_only_the_tile_that_is_moved_is_said_to_move():
    d, tiles = board("A", "B", "C", "D")
    got, _, _ = dashboard_change.read_change(reply(*(tile(t) for t in ("t3", "t1", "t2", "t4"))), d, tiles, {}, 5, "en")
    assert dashboard_change.said(got, {}, "en") == [["C", "Stands first"]]
    got, _, _ = dashboard_change.read_change(reply(remove=["t1"]), d, tiles, {}, 5, "en")
    assert dashboard_change.said(got, {}, "en") == [["A", "Is removed"]]


def test_a_collision_is_tried_again_and_a_failure_is_taken_back(monkeypatch):
    monkeypatch.setattr(store, "PAUSE_S", 0)
    conn, calls = duckdb.connect(), []
    conn.execute("CREATE TABLE t (n INTEGER)")

    def write(error, times):
        calls.append(1)
        conn.execute("INSERT INTO t VALUES (1)")
        if len(calls) <= times:
            raise error
        return "done"

    assert store.all_or_nothing(conn, lambda: write(duckdb.TransactionException("conflict"), 2)) == "done"
    assert len(calls) == 3 and conn.execute("SELECT count(*) FROM t").fetchone() == (1,)
    with pytest.raises(RuntimeError):
        store.all_or_nothing(conn, lambda: write(RuntimeError("no"), 99))
    assert conn.execute("SELECT count(*) FROM t").fetchone() == (1,)
