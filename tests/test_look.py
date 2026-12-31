"""How a chart is to look: from the words of a plan to settings, what is not possible, and the way back to words."""

from __future__ import annotations

import pytest
from jsonschema import validate

from havn.engine.dashboards import look, store
from havn.engine.dashboards.reader import Reader
from havn.engine.report_charts.colors import colors_of
from havn.engine.wizard import registry
from havn.engine.wizard.copy import COPY
from tests.test_pictures import USER, shop  # noqa: F401 - fixture

BOTH = {"slug": "a", "spec": {"metrics": ["income", "cost"], "dimensions": [], "grain": "month"},
        "chart": {"type": "grouped"}, "labels": {"nb": {"income": "Inntekter", "cost": "Kostnader"}}}
SPLIT = {"slug": "b", "spec": {"metrics": ["income"], "dimensions": ["grp"], "grain": "month"}, "chart": {"type": "stacked"}}


def settle(raw, shape=BOTH, form="grouped", reader=None):
    validate(raw, look.SCHEMA)
    return look.settle(raw, shape, form, "Salg", "nb", reader)


def test_a_colour_is_kept_by_the_name_of_the_number_whatever_it_was_called():
    for name in ("Kostnader", "kostnader", "cost"):
        assert settle({"colors": [{"of": name, "color": "red"}]}) == ({"seriesColors": {"cost": "var(--hv-8)"}}, [])


def test_words_become_settings_and_settings_the_same_words():
    raw = {"colors": [{"of": "cost", "color": "red"}, {"of": "income", "color": "#8b5a2b"}], "values": True, "grid": False,
           "legend": False, "lines": [{"value": 100000, "label": "Mål", "color": "green"}], "x_title": "Måned",
           "y_title": "Kroner", "min": 0, "max": 5}
    settings, why = settle(raw)
    assert why == [] and settings["yMin"] == 0 and settings["referenceLines"][0]["style"] == "dashed"
    assert look.told(settings) == raw
    assert look.said(settings, BOTH, "nb") == [
        "Farge på Kostnader: rød", "Farge på Inntekter: #8b5a2b", "Tallene skrives i diagrammet", "Uten rutenett",
        "Uten forklaring av fargene", "Strek ved 100\u00a0000: «Mål» (grønn)", "Tekst under diagrammet: «Måned»",
        "Tekst over tallene: «Kroner»", "Aksen begynner på 0", "Aksen slutter på 5"]


def test_the_key_to_the_colours_can_be_moved_and_is_then_there():
    settings, why = settle({"legend_at": "right"})
    assert why == [] and settings == {"showLegend": None, "legendPosition": "right"}
    assert look.merged({"showLegend": False}, settings) == {"legendPosition": "right"}
    assert look.said(look.news(settings, {}), BOTH, "nb") == ["Forklaringen av fargene står til høyre"]
    assert look.told({"legendPosition": "right"}) == {"legend_at": "right"}


def test_what_a_model_has_no_field_for_is_named_with_the_place_it_is_set():
    assert look.elsewhere(["axis", "axis", "nonsense"], "en") == (
        "You set this yourself in the engineer view: the axes. Open the dashboard there, press Edit, and choose Edit in the menu of the card.")
    assert look.elsewhere(None, "en") == ""
    assert all("look.elsewhere_" not in look.elsewhere([w], x) for w in look.ELSEWHERE for x in ("nb", "en"))


def test_a_colour_that_cannot_be_seen_has_another_there_and_says_so():
    assert look.colour("#1f77b4") == "#1f77b4" and look.colour("#ABC") == "#aabbcc"
    settings, _ = settle({"colors": [{"of": "cost", "color": "#ffffff"}]})
    light, dark = settings["seriesColors"]["cost"].removeprefix("light-dark(").removesuffix(")").split(", ")
    assert dark == "#ffffff" and look.contrast(light, "#ffffff") >= look.SEEN
    assert look.unseen(settings, "nb") == [f"#ffffff synes ikke på lys side, så der brukes {light}"]
    assert look.told(settings) == {"colors": [{"of": "cost", "color": "#ffffff"}]}
    # A name is one of havn's own, which can be read on both.
    assert all(look.unseen({"palette": [look.colour(n)]}, "nb") == [] for n in look.COLOURS)


def test_what_is_not_a_colour_is_named():
    assert settle({"colors": [{"of": "cost", "color": "ugle"}]})[1] == [
        "Fargen «ugle» er ukjent. Skriv et vanlig fargenavn, eller en kode som #1f77b4."]
    assert look.colour("red; background: url(x)") is None and look.colour("var(--x)") is None


@pytest.mark.parametrize("form,raw,kept", [
    ("figure", {"grid": False, "values": True}, {}),
    ("pie", {"lines": [{"value": 1}], "values": True}, {"showDataLabels": True}),
    ("bars", {"max": 3, "colors": [{"of": None, "color": "blue"}]}, {"seriesColors": {"income": "var(--hv-3)"}}),
])
def test_what_a_form_has_no_place_for_is_said(form, raw, kept):
    settings, why = settle(raw, form=form)
    assert settings == kept and len(why) == 1 and why[0].startswith("«Salg» vises som ")


def test_what_a_form_does_by_itself_is_nothing_to_say():
    assert settle({"grid": False, "values": True}, form="bars") == ({}, [])


def test_colours_listed_for_fewer_than_there_are_come_again_as_shades_and_the_plan_says_so():
    listed = ["#800020", "#e07090"]
    paper = colors_of({"palette": listed}, list("abcdef"))
    assert paper[:2] == listed and len(set(paper)) == 6 and not set(paper) & set(colors_of({}, list("abcdef")))
    said = " ".join(look.said({"palette": listed}, SPLIT, "en"))
    assert "If there are more than 2, the rest get darker and lighter shades of them" in said


def test_one_colour_for_every_piece_of_a_split_is_shades_of_it():
    """ "Make all the product group columns purple": the promise is kept, and the groups can still be told apart."""
    settings, why = settle({"colors": [{"of": None, "color": "purple"}]}, SPLIT, "stacked")
    # All of it: names that had a colour before get theirs from it too.
    assert (settings, why) == ({"palette": [look.colour("purple")], "seriesColors": {look.ALL: None}}, [])
    assert look.said(settings, SPLIT, "nb") and look.told(settings) == {"palette": ["purple"]}
    paper = colors_of(settings, ["a", "b", "c"])
    assert len(set(paper)) == 3


def test_a_colour_finds_its_number_by_what_it_means():
    years = {**BOTH, "spec": {**BOTH["spec"], "metrics": ["sales_this_year", "sales_last_year"]},
             "labels": {"nb": {"sales_this_year": "Omsetning i år", "sales_last_year": "Året før"}}}
    for name in ("last year", "i fjor", "Fjoråret", "omsetning i fjor"):
        assert settle({"colors": [{"of": name, "color": "gray"}]}, years) == ({"seriesColors": {"sales_last_year": look.colour("gray")}}, []), name
    assert settle({"colors": [{"of": "this year", "color": "orange"}]}, years)[0] == {"seriesColors": {"sales_this_year": look.colour("orange")}}
    # One that is not there is said and not dropped.
    settings, why = settle({"colors": [{"of": "budsjett", "color": "red"}]}, years)
    assert settings == {} and len(why) == 1 and "budsjett" in why[0]


def test_an_answer_that_holds_a_year_against_the_one_before():
    def shape(**labels):
        return {"spec": {"metrics": list(labels)}, "labels": {"nb": labels}}
    assert look.has_year_before(shape(a="Omsetning i år", b="I fjor")) and look.has_year_before(shape(a="Resultat", result_last_year="Året før"))
    assert not look.has_year_before(shape(a="Omsetning", b="Kostnader")) and not look.has_year_before(shape(a="Omsetning i fjor"))


def test_one_chart_for_two_kinds_of_numbers_only_where_it_was_asked_for():
    settings, why = settle({"one_chart": True}, form="combo")
    assert (settings, why) == ({"oneChart": True}, []) and look.told(settings) == {"one_chart": True}
    assert settle({"one_chart": True}, form="bars")[0] == {}


def test_two_series_on_paper_never_share_a_colour():
    paper = colors_of({"seriesColors": {"I år": "var(--hv-2)"}}, ["I år", "I fjor", "Budsjett"])
    assert paper[0] == "#d95a1a" and len(set(paper)) == 3
    first = colors_of({}, ["I år", "I fjor"])
    assert len(set(colors_of({"seriesColors": {"I år": first[1]}}, ["I år", "I fjor"]))) == 2


def test_a_name_that_is_not_in_the_data_is_said(shop):  # noqa: F811
    conn, defined = shop
    reader = Reader(conn, SPLIT, defined, USER)
    raw = {"colors": [{"of": "g3", "color": "red"}, {"of": "Hobby", "color": "blue"}, {"of": "Andre", "color": "grey"}]}
    settings, why = settle(raw, SPLIT, "stacked", reader)
    assert set(settings["seriesColors"]) == {"g3", "Andre"}
    assert why == ["Fant ikke «Hobby» i «Salg», så den fargen er ikke tatt med."]


def test_the_usual_colours_again_but_for_one():
    config = {"step": "year", "seriesColors": {"income": "#123456", "cost": "#654321"}, "showGridlines": False}
    settings, _ = settle({"auto": ["colors"], "colors": [{"of": "cost", "color": "red"}]})
    assert look.merged(config, settings) == {**config, "seriesColors": {"cost": "var(--hv-8)"}}
    assert look.said(settings, BOTH, "nb") == ["Vanlige farger igjen", "Farge på Kostnader: rød"]
    assert look.merged(config, settle({"auto": ["colors", "grid"]})[0]) == {"step": "year"}
    # One that is there already is no news, and the others keep theirs.
    settings, _ = settle({"colors": [{"of": "cost", "color": "#654321"}], "grid": False})
    assert look.news(settings, config) == {}
    assert look.merged(config, settle({"colors": [{"of": "cost", "color": "red"}]})[0])["seriesColors"]["income"] == "#123456"


def test_a_model_is_not_told_names_from_the_data():
    config = {"seriesColors": {"Eide Catering": "#123456", "cost": "var(--hv-8)"}, "referenceLines": [{"value": 1, "label": "Eide"}]}
    assert look.told(config, ["income", "cost"]) == {
        "colors": [{"of": "cost", "color": "red"}], "lines": [{"value": 1, "label": "Eide", "color": None}]}
    # A widget with SQL of its own: what is written on it can quote the data.
    assert look.told(config, []) is None


def test_an_axis_that_ends_before_it_starts_is_left_alone():
    assert settle({"min": 5, "max": 1})[0] == {}


def test_an_answer_takes_its_look_with_it_to_a_dashboard():
    answer = {**BOTH, "chart": {"type": "grouped", "look": {"colors": [{"of": "cost", "color": "red"}], "grid": False}}}
    assert look.of_answer(answer) == {"seriesColors": {"cost": "var(--hv-8)"}, "showGridlines": False}
    widget = store.answer_widget(answer, "grouped", settings={"showGridlines": None, "showDataLabels": True}, rows=5)
    assert widget["config"] == {"seriesColors": {"cost": "var(--hv-8)"}, "showDataLabels": True, "rows": 5}
    assert look.of_answer({**BOTH, "chart": None}) == {}


def test_colours_on_paper():
    cfg = {"seriesColors": {"Cost": "var(--hv-8)"}, "palette": ["light-dark(#8c8c8c, #ffffff)"]}
    assert colors_of(cfg, ["income", "cost"]) == ["#8c8c8c", "#c93a3a"]
    assert colors_of({}, ["income"]) == colors_of({"palette": "default"}, ["income"])


def test_a_ready_question_made_of_an_answer_has_none_of_its_colours():
    plan = {"answer": {"chart": {"type": "pie", "look": {"colors": [{"of": "Eide Catering", "color": "red"}]}}}}
    assert registry._without_look(plan) == {"answer": {"chart": {"type": "pie"}}}


def test_every_word_has_its_text():
    for word in look.SETTINGS:
        assert {f"look.auto_{word}", f"look.word_{word}"} <= set(COPY)
    assert {f"colour.{name}" for name in look.COLOURS} <= set(COPY)


def test_whole_means_whole():
    """What the page before says is what the chart gets, also where single names had a colour of their own."""
    days = {"spec": {"metrics": ["orders"], "dimensions": ["day"]}}
    was = {"seriesColors": {"Mandag": look.colour("pink"), "orders": look.colour("blue")}}
    settings, why = settle({"colors": [{"of": None, "color": "#800020"}]}, days, "bars")
    assert look.said(settings, days, "nb") == ["Farge: #800020"] and why == []
    assert look.merged(was, look.news(settings, was)) == {"seriesColors": {"orders": "#800020"}}
    # One that is named beside it keeps the one it is given.
    settings, _ = settle({"colors": [{"of": None, "color": "#800020"}, {"of": "Mandag", "color": "pink"}]}, days, "bars")
    assert look.merged(was, settings) == {"seriesColors": {"orders": "#800020", "Mandag": look.colour("pink")}}
    # Several colours, in a chart that has room for them: the old ones do not stand in the way.
    settings, why = settle({"palette": ["#800020", "pink"]}, days, "pie")
    assert look.merged(was, settings) == {"palette": ["#800020", look.colour("pink")]} and why == []


@pytest.mark.parametrize("form", ["bars", "column", "line"])
def test_two_colours_for_a_chart_with_one_becomes_the_first(form):
    settings, why = settle({"palette": ["red", "pink"]}, {"spec": {"metrics": ["orders"]}}, form)
    assert look.merged({"palette": ["x"], "seriesColors": {"orders": "y"}}, settings)["seriesColors"] == {"orders": look.colour("red")}
    assert why == ["«Salg» viser ett tall og kan bare ha én farge. Den blir rød."]


def test_a_colour_finds_the_number_the_plan_has_called_something_longer():
    plan = {"spec": {"metrics": ["sales_vs_budget_sales", "sales_vs_budget_budget"], "grain": "month"},
            "labels": {"en": {"sales_vs_budget_sales": "Sales (NOK thousand)", "sales_vs_budget_budget": "Monthly budget (NOK thousand)"}}}
    settings, why = settle({"colors": [{"of": "sales", "color": "#12355b"}, {"of": "budget", "color": "#e4572e"}]}, plan, "column")
    assert set(settings["seriesColors"]) == {"sales_vs_budget_sales", "sales_vs_budget_budget"} and why == []
    assert settle({"colors": [{"of": "margin", "color": "red"}]}, plan, "column")[1] == ["Fant ikke «margin» i «Salg», så den fargen er ikke tatt med."]


TRAFFIC = {"scale": {"colors": ["green", "yellow", "red"]}}


@pytest.mark.parametrize("form", ["bars", "column", "pie", "map", "treemap", "funnel", "heatmap"])
def test_colours_can_follow_the_number_where_each_mark_has_one(form):
    """Traffic lights were answered with one green for the whole map."""
    one = {"spec": {"metrics": ["sales"], "dimensions": ["city"]}}
    settings, why = look.settle(TRAFFIC, one, form, "Salg", "en")
    assert not why
    assert settings == {"valueColors": {"colors": [look.SCALED[c] for c in ("green", "yellow", "red")]}}
    assert look.said(settings, one, "en") == ["Coloured by the number, from the lowest to the highest: green, yellow, red"]
    assert look.told(settings, ["sales"]) == {"scale": {"colors": ["green", "yellow", "red"], "limits": None}}


def test_a_scale_has_the_limits_somebody_gives_it():
    one = {"spec": {"metrics": ["sales"], "dimensions": ["city"]}}
    settings, _ = look.settle({"scale": {"colors": ["green", "yellow", "red"], "limits": [5e6, 1e6]}}, one, "bars", "Salg", "en")
    assert settings["valueColors"]["limits"] == [1e6, 5e6]
    assert look.said(settings, one, "en") == ["Coloured by the number: green below 1,000,000, yellow from 1,000,000, red from 5,000,000"]


def test_a_line_and_several_numbers_have_no_scale_and_say_so():
    one, two = ({"spec": {"metrics": m, "dimensions": ["city"]}} for m in (["sales"], ["sales", "cost"]))
    for shape, form in ((one, "line"), (one, "table"), (two, "bars")):
        settings, why = look.settle(TRAFFIC, shape, form, "Sales", "en")
        assert not settings and "colours that follow the number" in why[0]


def test_one_colour_for_all_of_it_takes_the_place_of_a_scale():
    one = {"spec": {"metrics": ["sales"], "dimensions": ["city"]}}
    scaled = look.merged({"seriesColors": {"sales": look.COLOURS["blue"]}}, look.settle(TRAFFIC, one, "bars", "Sales", "en")[0])
    blue, _ = look.settle({"colors": [{"of": None, "color": "blue"}]}, one, "bars", "Sales", "en")
    assert look.news(blue, scaled) == {"valueColors": None}
    assert "valueColors" not in look.merged(scaled, blue)
    assert look.merged(scaled, look.read({"colors": [{"of": "Oslo", "color": "pink"}]}, one)[0])["valueColors"], "one name leaves the rest"


def test_a_report_works_out_the_same_colours_as_the_page():
    """The numbers of frontend/src/charts/byValue.test.ts."""
    from havn.engine.report_charts.colors import by_value

    scale = {"valueColors": {"colors": ["#00ff00", "#ffff00", "#ff0000"]}}
    color, marks = by_value(scale, [1, 2, 3, 100, None])
    assert [color(v) for v in (1, 2.5, 100)] == ["#00ff00", "#ffff00", "#ff0000"]
    assert [at for at, _ in marks.values()] == [1, 2.5, 100]
    assert by_value(scale, [-10, 5])[0](0) == "#ffff00"
    assert by_value(scale, [4, 4])[0](4) == "#ffff00"
    color, marks = by_value({"valueColors": {**scale["valueColors"], "limits": [10, 50]}}, [1, 10, 49, 50])
    assert [color(v) for v in (1, 10, 49, 50)] == ["#00ff00", "#ffff00", "#ffff00", "#ff0000"]
    assert list(marks.values()) == [(10, False), (10, True), (50, True)]
    assert by_value({}, [1, 2]) is None


def test_circles_can_be_seen_through():
    from havn.engine.report_charts.colors import filled

    one = {"spec": {"metrics": ["sales"], "dimensions": ["city"]}}
    settings, why = look.settle({"transparent": 80}, one, "map", "Sales", "en")
    assert settings == {"seeThrough": 80} and not why
    assert look.said(settings, one, "en") == ["The circles are 80% transparent"]
    assert look.told(settings, ["sales"]) == {"transparent": 80}
    assert not look.settle({"transparent": 80}, one, "pie", "Sales", "en")[0]
    assert filled({}, "#ff0000", 0.75, "#ffffff") == {"color": "#ff0000", "alpha": 0.75, "edgecolors": "#ffffff"}
    assert filled({"seeThrough": 80}, "#ff0000", 0.75)["facecolors"] == [(1.0, 0.0, 0.0, pytest.approx(0.2))]
