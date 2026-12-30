"""Names that may be one and the same are pointed out, and what other answers say of a name stands where it is pressed."""

from __future__ import annotations

import pytest

from havn.engine.wizard.numbers import similar_names
from tests.test_simple_api import SLUG, h, serve, world  # noqa: F401 - fixture


@pytest.mark.parametrize("names,same", [
    (["Bergli Bygg AS", "BERGLI BYGG"], True), (["Borettslaget Fjellro", "Fjellro borettslag"], True), (["Puls & Pust AS", "Puls og Pust"], True),
    (["Nordvang Eiendom AS", "Nordvang Eiendomsdrift AS"], False), (["Berg AS", "Berg ENK"], False), (["Berg AS", "Berg Holding AS"], False),
    (["Butikk 1", "Butikk 2"], False), (["***", "***"], False), (["AS", "ASA"], False), (["Kari", "Kåre"], False),
])
def test_which_names_look_alike(names, same):
    assert similar_names.groups(names) == ([names] if same else [])


def test_what_is_said_of_them():
    found = similar_names.in_table(["n", "x"], [["Bergli Bygg AS", 1], ["BERGLI BYGG", 2], ["Ås AS", 3]], ["n"])
    assert found == [{"column": "n", "names": ["Bergli Bygg AS", "BERGLI BYGG"]}]
    assert similar_names.text(found, "nb") == "Bergli Bygg AS og BERGLI BYGG ligner på hverandre, og kan være den samme."
    assert "and 1 more" in similar_names.text(found * 4, "en") and similar_names.text([], "nb") is None


def test_the_page_and_the_panel_tell_of_them(world):  # noqa: F811
    from havn.engine.wizard.saved import answers

    ed, vi = h(world, "ed"), h(world, "vi")
    other = {**answers.load_answer(world["project"], SLUG), "title": {"nb": "Et annet tall", "en": "Another number"}}
    other.pop("slug")
    other["spec"] = {**other["spec"], "grain": None}
    with serve(world["project"]) as c:
        page = c.get(f"/api/simple/answers/{SLUG}?locale=en", headers=ed).json()
        assert page["alike"] is None
        period, name = page["table"]["rows"][0][:2]
        from havn.server.deps import get_shared_conn

        cur = get_shared_conn().cursor()
        model = next(m for m in answers.load_answer(world["project"], SLUG)["models"] if m.startswith("gold."))
        twin = page["table"]["rows"][1][1]
        cur.execute(f"UPDATE {model} SET customer_name = ? WHERE customer_name = ?", [name.removesuffix(" AS").upper(), twin])
        answers.write_file(world["project"], "another-number", other)
        try:
            page = c.get(f"/api/simple/answers/{SLUG}?locale=en", headers=ed).json()
            assert name in page["alike"]["text"] and page["alike"]["ask"].startswith("Count ")
            for who in (ed, vi):
                got = c.get(f"/api/simple/answers/{SLUG}/drill", params={"customer_name": name, "period": period[:10], "locale": "en"}, headers=who)
                assert got.status_code == 200, got.text
                about = got.json()["about"]
                assert about["name"] == name and [x["name"] for x in about["like"]] == [name.removesuffix(" AS").upper()]
                (number,) = about["numbers"]
                assert (number["slug"], number["title"]) == ("another-number", "Another number")
                assert len(number["columns"]) == len(number["row"]) and "customer_name" not in [x["name"] for x in number["columns"]]
        finally:
            answers.delete_answer(world["project"], "another-number")
            cur.execute(f"UPDATE {model} SET customer_name = ? WHERE customer_name = ?", [twin, name.removesuffix(" AS").upper()])
            cur.close()
