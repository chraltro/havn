"""The words of a meeting report a language model drafts: what it is sent, what is let through, who saves them."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from havn.engine import meeting_store as store
from havn.engine.ai import gate
from havn.engine.semantic import load_metrics
from havn.engine.wizard import llm
from havn.engine.wizard.meetings import meeting, meeting_text
from havn.engine.wizard.meetings.meeting_text import SUMMARY
from havn.engine.wizard.numbers import periods
from havn.engine.wizard.texts import text_check
from tests.test_wizard_explain import Model, refuses
from tests.test_wizard_meeting import (  # noqa: F401 - fixtures
    ADMIN,
    _reports,
    _run,
    answer,
    scheduled,
    shop,
)
from tests.test_wizard_new_question import follows

USER = {**ADMIN, "simple_view": True}


@pytest.fixture
def sales(shop, monkeypatch):  # noqa: F811
    """Revenue per customer with the name hidden, and what is owed with it visible. The checks agree."""
    project, conn = shop
    monkeypatch.setattr(meeting, "current_checks", lambda *a: {"checks": [], "checked_at": None})
    conn.execute("UPDATE gold.sales SET customer = 'Hemmelig AS' WHERE customer = 'A'")
    gate.set_visibility(conn, "gold", "sales", {"day": True, "customer": False, "amount": True}, "kari", people=["customer"], project_dir=project)
    gate.set_visibility(conn, "gold", "owed", {"customer": True, "amount": True}, "kari", project_dir=project)
    answer(project, "rev", "revenue", dims=("customer",))
    answer(project, "owed", "owed", grain=None, dims=("customer",), models=["gold.owed"])
    return project, conn


def report_for(shop, period: str = "month:2026-11", slugs=("rev", "owed")) -> dict:  # noqa: F811
    p = periods.parse_period(period)
    return store.create_report(shop[1], title="Styrerapport", company="C", period_kind=p.kind, period_start=p.start,
                               period_end=p.end, answers=list(slugs), created_by="admin")


def prepare(shop, report: dict, boxes=None, locale="nb") -> meeting_text.Draft:  # noqa: F811
    return meeting_text.prepare(shop[1], shop[0], report, load_metrics(shop[0])[0], USER, locale, boxes)


def on_page(shop, report_id: str, user: dict = USER) -> dict[str, dict]:  # noqa: F811
    project, conn = shop
    report, metrics = store.get_report(conn, report_id), load_metrics(project)[0]
    content = meeting.content(conn, project, report, metrics, user, "nb")
    return meeting_text.shown(conn, project, report, content, metrics, user)


def keep(shop, report: dict, made: dict) -> None:  # noqa: F811
    store.change_drafts(shop[1], report["id"], lambda d: {**d, "texts": {**(d.get("texts") or {}), **made}})


def said(text: str, *uses: str) -> dict:
    return {"text": text, "figures": list(uses)}


def ids(d: meeting_text.Draft, section: str, **of) -> list[str]:
    """The figures of a section with these fields."""
    return [f.id for s in d.sections if s.id == section for f in s.figures if all(getattr(f, k) == v for k, v in of.items())]


def good(d: meeting_text.Draft) -> dict:
    now = ids(d, "s1", value="210", about=None)[:1]
    return {"summary": [said("Omsetningen steg til 210 i november 2026.", *now), said("Utestående er 10.", *ids(d, "s2", value="10")[:1])],
            "comments": [{"section": "s1", "sentences": [said("[customer 1] sto for 150 av omsetningen på 210.", *now, *ids(d, "s1", about="[customer 1]"))]},
                         {"section": "s2", "sentences": [said("A skylder 7,50.", *ids(d, "s2", about="A"))]}]}


def written(shop, report: dict) -> dict:  # noqa: F811
    d = prepare(shop, report)
    return d.write(Model(good(d)), Model(follows), "Claude")


def test_the_figures_sent_are_the_ones_on_the_page_and_no_hidden_name(sales):
    d = prepare(sales, report_for(sales))
    assert d.boxes == [SUMMARY, "rev", "owed"] and d.skipped == {}
    rev, owed = (s.facts for s in d.sections)
    assert rev["now"][0]["value"] == "210" and rev["now"][0]["period"] == "november 2026"
    assert rev["now"][0]["the_same_period_last_year"]["value"] == "110"
    assert rev["lines"][0]["name"] == "[customer 1]" and owed["lines"][0]["name"] == "A"
    assert "Hemmelig" not in json.dumps([s.payload for s in d.sections]) + repr(d)
    # Nothing after the period: December has sales too.
    assert "desember 2026" not in json.dumps(rev)
    assert d.sections[0].columns == ["gold.sales.amount", "gold.sales.day"]


@pytest.mark.parametrize("period, value, inside", [
    ("quarter:2026-04", "220", ["april 2026", "mai 2026"]), ("ytd:2026-11", "1 200", None), ("ytd:2025-12", "1 320", None)])
def test_a_longer_period(sales, period, value, inside):
    rev = prepare(sales, report_for(sales, period)).sections[0].facts
    assert rev["now"][0]["value"] == value
    if inside:
        assert [x["period"] for x in rev["inside_the_period"]] == inside
    if period == "ytd:2026-11":
        assert rev["now"][0]["the_same_months_last_year"] == {
            "period": "januar til november 2025", "value": "1 210", "change": "-10", "change_percent": "-0,83 %"}
        assert rev["now"][0]["period"] == "januar til november 2026"
        assert rev["periods"][-1]["period"] == "november 2026"


def test_what_does_not_get_a_text(sales, monkeypatch):
    project, conn = sales
    gate.set_visibility(conn, "gold", "owed", {"customer": True, "amount": False}, "kari", project_dir=project)
    assert prepare(sales, report_for(sales)).skipped == {"owed": "hidden"}
    monkeypatch.setattr(meeting, "current_checks", lambda *a: {"checks": [
        {"id": "x", "label": {"nb": "x", "en": "x"}, "status": "fail"}], "checked_at": None})
    d = prepare(sales, report_for(sales))
    assert d.skipped == {"rev": "check", "owed": "check"} and d.boxes == [], "nothing to write a summary from"


def test_a_sentence_is_held_against_the_figures_it_names(sales):
    d = prepare(sales, report_for(sales))
    ok, now = good(d), ids(d, "s1", value="210", about=None)[:1]
    # 7,50 is what A owes, and not a figure of the revenue the sentence says it is from.
    bad = {**ok, "summary": [ok["summary"][0], said("Utestående er 7,50.", *now)],
           "comments": [ok["comments"][0], {"section": "s2", "sentences": [said("A skylder 9,50.", *ids(d, "s2", about="A"))]}]}
    model = Model(bad)
    made = d.write(model, Model(follows), "Claude")
    assert len(model.asked) == 2 and model.asked[0]["write"] == ["summary", "s1", "s2"]
    assert [w["sentence"] for w in model.asked[1]["what_was_wrong_with_them"]] == ["Utestående er 7,50.", "A skylder 9,50."]
    assert made[SUMMARY]["text"] == "Omsetningen steg til 210 i november 2026." and "owed" not in made
    assert d.skipped == {"owed": "dropped"}
    # The second try is right, except that it lost a text that held the first time.
    d = prepare(sales, report_for(sales))
    made = d.write(Model({**ok, "summary": bad["summary"]}, {**ok, "comments": []}), Model(follows), "Claude")
    assert set(made) == {SUMMARY, "rev", "owed"} and made[SUMMARY]["text"].endswith("Utestående er 10.")
    assert set(made[SUMMARY]["figures"]) == {"rev", "owed"} and set(made["rev"]["figures"]) == {"rev"}
    assert "Hemmelig" not in json.dumps(made)
    # A comment uses the figures of its own section, and a second reader reads them all.
    d, reader = prepare(sales, report_for(sales)), Model(refuses("Utestående"))
    made = d.write(Model({**ok, "comments": [{"section": "s1", "sentences": [ok["summary"][1]]}, ok["comments"][1]]}), reader, "Claude")
    assert made[SUMMARY]["text"] == "Omsetningen steg til 210 i november 2026." and "rev" not in made
    assert {s["text"] for s in reader.asked[0]["sentences"]} == {x["text"] for x in (*ok["summary"], ok["comments"][1]["sentences"][0])}


def test_a_draft_is_outdated_when_a_figure_that_was_sent_has_changed(sales):
    """Who moved most is sent, and not on the page."""
    conn = sales[1]
    conn.execute("INSERT INTO gold.sales VALUES (DATE '2026-10-05', 'Kunde X', 5000), (DATE '2026-10-06', 'Kunde Y', 10), "
                 "(DATE '2026-11-06', 'Kunde Y', 10)")
    report = report_for(sales)
    keep(sales, report, written_about(sales, report, "Omsetningen falt."))
    assert on_page(sales, report["id"])["rev"]["draft"]
    before = meeting_text.digests(meeting.content(conn, sales[0], report, load_metrics(sales[0])[0], USER, "nb"))
    conn.execute("UPDATE gold.sales SET customer = 'Kunde Y' WHERE customer = 'Kunde X'")
    conn.execute("INSERT INTO gold.sales VALUES (DATE '2026-09-30', 'Kunde X', 0)")
    assert before == meeting_text.digests(meeting.content(conn, sales[0], report, load_metrics(sales[0])[0], USER, "nb"))
    page = on_page(sales, report["id"])["rev"]
    assert page["outdated"] and page["draft"] is None


def written_about(shop, report: dict, text: str) -> dict:  # noqa: F811
    d = prepare(shop, report)
    return d.write(Model({"summary": [], "comments": [{"section": "s1", "sentences": [said(text, d.sections[0].figures[0].id)]}]}),
                   Model(follows), "Claude")


def test_a_figure_without_a_period_is_about_the_last_date_it_counts_to(sales):
    """Not about the day the data was loaded."""
    project, conn = sales
    conn.execute("CREATE TABLE gold.invoices AS SELECT DATE '2026-11-30' AS invoice_date, DATE '2027-01-14' AS due_date")
    answer(project, "owed", "owed", grain=None, dims=("customer",), models=["gold.owed"], controls=[
        {"id": "c", "label": {"nb": "c", "en": "c"}, "strict": True,
         "sql": "SELECT count(*) AS value FROM gold.invoices WHERE due_date < (SELECT MAX(invoice_date) FROM gold.invoices)"}])
    gate.set_visibility(conn, "gold", "invoices", {"invoice_date": True, "due_date": True}, "kari", project_dir=project)
    owed = prepare(sales, report_for(sales)).sections[1]
    assert owed.extra == {"stands_as_of": "30. november 2026"} and owed.figures[0].period == "per 30. november 2026"
    content = meeting.content(conn, project, report_for(sales), load_metrics(project)[0], USER, "nb")
    assert content["sections"][1]["as_of"] == "2026-11-30"


def test_a_draft_waits_beside_the_words_until_somebody_saves_it(sales):
    project, conn = sales
    report = report_for(sales)
    keep(sales, report, written(sales, report))
    page = on_page(sales, report["id"])
    assert page["rev"]["draft"]["text"] == "Hemmelig AS sto for 150 av omsetningen på 210." and page["rev"]["draft"]["by"] == "Claude"
    assert store.get_report(conn, report["id"])["summary"] == ""
    # What has a draft of today's figures, or words of a person, is not written again.
    store.update_draft(conn, report["id"], comments={"owed": "Mine egne ord"})
    now = store.get_report(conn, report["id"])
    assert prepare(sales, now).boxes == []
    assert prepare(sales, now, ["owed"]).boxes == ["owed"], "unless somebody asks for that one"

    # Saved: the words are the person's, and the draft is gone.
    store.change_drafts(conn, report["id"], lambda d: meeting_text.taken_over(d, {"rev": "Hemmelig AS var størst."}, None))
    page = on_page(sales, report["id"])
    assert page["rev"] == {"draft": None, "outdated": False, "skipped": None} and page[SUMMARY]["draft"]
    assert set(store.get_report(conn, report["id"])["drafts"]["texts"]["rev"]) == {"figures", "wrote"}

    # New figures: neither the draft nor the saved text is shown as if it were about them.
    conn.execute("UPDATE gold.sales SET amount = amount + 1 WHERE day = DATE '2026-11-05'")
    page = on_page(sales, report["id"])
    assert page["rev"]["outdated"] and page[SUMMARY]["outdated"] and page[SUMMARY]["draft"] is None
    assert not page["owed"]["outdated"]
    content = meeting.content(conn, project, now, load_metrics(project)[0], USER, "nb")
    seen = meeting_text.digests(content)
    store.change_drafts(conn, report["id"], lambda d: meeting_text.taken_over(d, {"rev": "Nye ord."}, seen))
    assert not on_page(sales, report["id"])["rev"]["outdated"]
    store.change_drafts(conn, report["id"], lambda d: meeting_text.taken_over(d, {SUMMARY: ""}, seen))
    assert SUMMARY not in store.get_report(conn, report["id"])["drafts"]["texts"], "removed"


def test_someone_a_policy_limits_does_not_get_the_text(sales):
    from havn.engine.masking import create_policy

    report = report_for(sales)
    keep(sales, report, written(sales, report))
    create_policy(sales[1], schema_name="gold", table_name="owed", column_name="customer", method="redact")
    page = on_page(sales, report["id"], {"username": "ed", "role": "editor", "simple_view": True})
    assert page["owed"]["draft"] is None and page[SUMMARY]["draft"] is None and page["rev"]["draft"]
    assert not page["owed"]["outdated"]


def test_a_name_that_is_not_in_the_short_table_is_found(sales):
    project, conn = sales
    conn.execute("INSERT INTO gold.sales SELECT DATE '2026-11-05', 'Kunde ' || i, 1000 + i FROM range(10) t(i)")
    report = report_for(sales)
    d = prepare(sales, report)
    small = next(t for t, v in d.names.values().items() if v == "Kunde 3")
    line = next(x for x in d.sections[0].facts["lines"] if x["name"] == small)
    assert line["value"] == "1 003"
    keep(sales, report, d.write(Model({"summary": [], "comments": [
        {"section": "s1", "sentences": [said(f"{small} sto for 1 003.", *ids(d, "s1", about=small))]}]}), Model(follows), "Claude"))
    assert on_page(sales, report["id"])["rev"]["draft"]["text"].startswith("Kunde 3 sto for")


# ---------------------------------------------------------------------------
# A report made by a schedule
# ---------------------------------------------------------------------------


class Fake:
    name, model, last_usage = "fake", "fake-model", None

    def __init__(self, reply) -> None:
        self.reply, self.calls = reply, []

    def complete_json(self, *, system, messages, schema=None):
        self.calls.append(json.loads(messages[0]["content"]))
        if isinstance(self.reply, Exception):
            raise self.reply
        return follows(self.calls[-1]) if system == text_check.SYSTEM else self.reply


@pytest.mark.parametrize("reply", [
    {"summary": [], "comments": [{"section": "s1", "sentences": [said("Omsetningen var 5 i november 2026.", "s1.f1")]}]},
    RuntimeError("no answer"), None])
def test_a_scheduled_report_comes_with_drafts_when_there_is_a_model(scheduled, monkeypatch, reply):  # noqa: F811
    import duckdb

    from havn.engine.wizard import config

    project, made, _ = scheduled
    fake = Fake(reply)
    monkeypatch.setattr(meeting, "current_checks", lambda *a: {"checks": [], "checked_at": None})
    monkeypatch.setattr(meeting_text, "available", lambda config: reply is not None)
    monkeypatch.setattr(config, "provider_for", lambda tier, *a: fake)
    sql = (project / "ingest" / "sales.py").read_text().replace("2025-01-05", "2026-11-05")
    (project / "ingest" / "sales.py").write_text(sql)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    for schema in ("landing", "gold"):
        conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        conn.execute(f"CREATE OR REPLACE TABLE {schema}.sales AS SELECT DATE '2026-11-05' AS day, 5 AS amount")
        gate.set_visibility(conn, schema, "sales", {"day": True, "amount": True}, "admin", project_dir=project)
    conn.close()
    assert _run(project, made["job"])["status"] == "success", "a draft that was not written fails no job"
    (r,) = _reports(project)
    texts = (r["drafts"] or {}).get("texts") or {}
    assert r["period_start"] == dt.date(2026, 11, 1) and r["summary"] == "" and r["comments"] == {}
    if isinstance(reply, dict):
        assert texts["rev"]["text"] == "Omsetningen var 5 i november 2026." and SUMMARY not in texts
        assert "rev" in fake.calls[0]["sections"][0]["about"]["title"]
    else:
        assert texts == {}


def test_the_purposes_are_known():
    assert {meeting_text.PURPOSE, text_check.PURPOSE} <= set(llm.PURPOSES)


def test_a_figure_of_another_day_than_the_reports_says_its_day(sales):
    project, conn = sales
    d = prepare(sales, report_for(sales, "month:2026-10"))
    owed = next(s for s in d.sections if s.slug == "owed")
    owed.extra.clear()
    owed.extra["stands_as_of"] = "28. desember 2026"
    of = {f.id: s for s in d.sections for f in s.figures}
    figure = ids(d, owed.id, value="10")[:1]

    def wrong(text: str, box: str, first: bool) -> list[str]:
        return d._undated(text_check.Sentence(text, figure, box), first, of)

    assert "28. desember 2026" in wrong("Kundene skylder 10 i alt.", SUMMARY, False)[0]
    assert wrong("Per 28. desember skyldte kundene 10 i alt.", SUMMARY, False) == []
    assert wrong("Kundene skylder 10 i alt.", "owed", True) and not wrong("Kundene skylder 10 i alt.", "owed", False)


def test_a_report_never_takes_its_own_months_for_all_there_are(sales):
    d = prepare(sales, report_for(sales, "month:2026-10"))
    end = next(f for f in d.sections[0].figures if ", the highest of all" in f.what)
    assert "to oktober 2026" in end.what and "there are figures for" not in end.what
    d.boxes = ["rev"]
    write = lambda text: d.write(Model(*[{"summary": [], "comments": [{"section": "s1", "sentences": [said(text, end.id)]}]}] * 2), Model(follows), "Claude")  # noqa: E731
    assert write(f"Det høyeste det finnes tall for, var {end.value}.") == {}


def test_the_writer_of_the_summary_knows_which_parts_it_was_not_given(sales):
    project, conn = sales
    assert "other_parts" not in prepare(sales, report_for(sales)).report
    gate.set_visibility(conn, "gold", "owed", {"customer": True, "amount": False}, "kari", project_dir=project)
    d = prepare(sales, report_for(sales))
    assert d.skipped == {"owed": "hidden"} and len(d.report["other_parts"]) == 1
    assert "other_parts" not in prepare(sales, report_for(sales), ["rev"]).report, "a comment is about its own part"
    now = ids(d, "s1", value="210", about=None)[:1]
    ok = {"summary": [said("Omsetningen steg til 210 i november 2026.", *now)], "comments": []}
    model = Model({**ok, "summary": [*ok["summary"], said("Rapporten har ingen tall for hva kundene skylder.", *now)]}, ok)
    d.write(model, Model(follows), "Claude")
    assert [w["sentence"] for w in model.asked[1]["what_was_wrong_with_them"]] == ["Rapporten har ingen tall for hva kundene skylder."]


def test_what_is_owed_is_read_for_the_text_as_it_stood_on_the_day_of_the_report(sales, monkeypatch):
    from havn.engine.wizard.numbers import past_balances
    from havn.engine.wizard.saved import answers

    project, conn = sales
    metrics, read = load_metrics(project)[0], []
    part = on_page_part(sales, "owed")
    monkeypatch.setattr(meeting_text.facts, "facts", lambda *a, **k: read.append((past_balances.day_now(), k["today"])))
    for of in (part, {**part, "as_of": "2026-10-31", "period_end": True}):
        meeting_text._figures(conn, answers.load_answer(project, "owed"), of, metrics, USER, periods.parse_period("month:2026-10"),
                              project_dir=project, locale="nb", names=gate.StandIns())
    assert read == [(None, None), (dt.date(2026, 10, 31),) * 2]


def on_page_part(shop, slug: str) -> dict:  # noqa: F811
    content = meeting.content(shop[1], shop[0], report_for(shop), load_metrics(shop[0])[0], USER, "nb")
    return next(s for s in content["sections"] if s["slug"] == slug)
