"""What is made of invented data says so, and a source has the name its owner gives it."""

from __future__ import annotations

from havn.engine.wizard import library
from havn.engine.wizard.flows import new_source
from havn.engine.wizard.numbers import sample_data
from havn.engine.wizard.sources import tables

ANSWERS = [{"sources": ["landing.demo_shop_order", "landing.books"]}, {}]


def _project(path, showcase=False):
    (path / "project.yml").write_text("name: x\ndatabase:\n  path: w.duckdb\n" + ("simple_view:\n  showcase: true\n" if showcase else ""))
    for name, entry in {"demo_webshop": {"connector": "demo_webshop", "tables": ["demo_shop_order"]},
                        "tripletex": {"connector": "tripletex", "tables": ["books"]},
                        "demo_accounting": {"connector": "demo_accounting", "tables": ["other"]}}.items():
        new_source._record_connection(path, name, entry)
    return path


def test_invented_data_is_named_where_it_is_used(tmp_path):
    p = _project(tmp_path)
    assert sample_data.behind(p, ANSWERS, "nb") == ["Eksempelnettbutikk"]
    new_source._record_connection(p, "tripletex", {"connector": "tripletex", "tables": ["books"], "test_server": True})
    assert sample_data.behind(p, ANSWERS, "en") == ["Sample webshop", "Tripletex (test server)"]
    assert sample_data.behind(p, [{"sources": ["landing.mine"]}], "nb") == []
    assert sample_data.behind(_project(tmp_path, showcase=True), ANSWERS, "nb") == [], "havn is being shown to others"
    assert {n for n, s in library.sources().items() if s.sample} == {"demo_webshop", "demo_accounting"}


def test_a_source_has_the_name_it_is_given(tmp_path):
    p = _project(tmp_path)
    called = lambda: new_source.source_label("demo_webshop", new_source.connections(p)["demo_webshop"], "nb")  # noqa: E731
    from havn.engine.wizard.saved import answers

    answers.save_checks(p, "sales", [{"id": "sources", "status": "pass", "label": {"nb": "Alle kildene", "en": "All sources"},
                                      "detail": {"nb": "stemmer med Eksempelnettbutikk, Budsjett", "en": "agrees with Sample webshop, Budget"}}])
    assert new_source.rename_connection(p, "demo_webshop", "  Nordlys   nettbutikk ", "nb") is None
    # What the checks said was written with the name it had.
    assert answers.load_checks(p, "sales")["checks"][0]["detail"] == {"nb": "stemmer med Nordlys nettbutikk, Budsjett", "en": "agrees with Nordlys nettbutikk, Budget"}
    assert called() == "Nordlys nettbutikk" and sample_data.behind(p, ANSWERS, "nb") == ["Nordlys nettbutikk"]
    assert "tripletex" in new_source.rename_connection(p, "demo_webshop", "tripletex", "nb").lower(), "another source has it"
    assert called() == "Nordlys nettbutikk"
    assert new_source.rename_connection(p, "demo_webshop", "", "nb") is None and called() == "Eksempelnettbutikk"
    assert "label" not in new_source.connections(p)["demo_webshop"]
    new_source._record_connection(p, "sheet", {"connector": "spreadsheet", "label": "Budsjett", "tables": ["b"]})
    assert new_source.rename_connection(p, "sheet", "", "nb") is None
    assert new_source.connections(p)["sheet"]["label"] == "Budsjett", "a file has no other name to go back to"


def test_a_table_is_told_in_words(tmp_path):
    p = tmp_path
    for name, made in {"demo_webshop": "demo_shop_order", "tripletex": "books"}.items():
        new_source._record_connection(p, name, {"connector": name, "tables": [made]})
    names = ["bronze.acc_ledger_posting", "landing.books", "silver.margin_line", "gold.margin", "landing.mine", "bronze.shop_order_line"]
    described = {"silver.margin_line": "One row per posting", "gold.margin": "Margin per month"}
    assert tables.in_words(p, names, "nb", described) == [
        "Posteringene i regnskapet fra Tripletex", "Tripletex", "Regnet ut underveis", "Tallene svaret viser", "Mine",
        "Ordrelinjene fra Eksempelnettbutikk"]
    # A description is written in one language, and is used where it is the reader's.
    assert tables.in_words(p, names[:4], "en", described, tidied=True)[0].endswith("from Tripletex, tidied and made ready")
    assert tables.in_words(p, names[2:4], "en", described) == list(described.values())
    assert tables.in_words(p, names[2:3], "nb", {"silver.margin_line": "Én rad per postering, med konto fra kontoplanen"}) == [
        "Én rad per postering, med konto fra kontoplanen"]
