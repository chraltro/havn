"""The charts and numbers of a report are those of the dashboard."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from havn.engine import report_render as render
from havn.engine.report_charts.colors import colors_of
from havn.engine.report_charts.draw import DRAW, draw, measure_of
from havn.engine.report_charts.rows import chosen_places, columns_of, kpi_of, plotted, read
from havn.engine.report_charts.rules import KINDS, REST_COLOR, SERIES_COLORS
from havn.engine.report_charts.text import (
    axis_text,
    date_writer,
    day_in,
    format_number,
    percent_text,
    units_note,
    value_text,
)
from havn.engine.reports import evaluate_condition

ROOT = Path(__file__).resolve().parents[1]
MONTHS = [f"2026-{m:02d}-01" for m in range(1, 13)]


def widget(kind: str, columns: list[str], rows: list[list], tile: dict | None = None, **config) -> dict:
    return {"id": "w", "title": "Title", "widget_type": "chart", "chart_type": kind, "config": config,
            "columns": columns, "rows": rows, "row_count": len(rows), "tile": tile}


def texts(fig) -> list[str]:
    from matplotlib.text import Text

    return [t.get_text() for t in fig.findobj(Text) if t.get_visible() and t.get_text()]


def drawn(w: dict, locale: str = "en"):
    pytest.importorskip("matplotlib")
    fig = render._figure(6.4, 3.2)
    return fig if draw(fig, w, (0.01, 0.01, 0.98, 0.98), locale) else None


# frontend/src/charts/numbers.test.ts holds the browser to the same list.
def test_numbers_are_written_as_in_the_browser():
    wrong = []
    for kind, locale, v, *rest in json.loads((ROOT / "frontend/src/test/numbers.json").read_text(encoding="utf-8")):
        said = (value_text(v, locale) if kind == "value" else axis_text(v, rest[0], locale) if kind == "axis"
                else axis_text(v, rest[0], locale, top=rest[1]) if kind == "scale"
                else percent_text(v, locale, [v, rest[0]]) if kind == "share"
                else axis_text(v, rest[0], locale, True) if kind == "whole"
                else format_number(v, rest[0], rest[1], None, locale, rest[2]) if kind == "units"
                else date_writer(rest[0])(day_in(v), locale) if kind == "date"
                else format_number(v, rest[0], rest[1], rest[2], locale))
        if said != rest[-1]:
            wrong.append((kind, locale, v, *rest, said))
    assert wrong == []


def test_every_chart_type_of_the_browser_can_be_drawn():
    source = (ROOT / "frontend/src/charts/types.ts").read_text(encoding="utf-8")
    listed = re.search(r"CHART_TYPES = \[(.*?)\n\]", source, re.DOTALL)
    assert listed and set(re.findall(r'id: "(\w+)"', listed.group(1))) == set(DRAW)
    assert set(DRAW) == set(KINDS)


def test_the_pages_have_the_colours_of_the_shared_rules():
    css = (ROOT / "frontend/src/charts/charts.css").read_text(encoding="utf-8")
    pairs = re.findall(r"--hv-(\d|rest): light-dark\((#\w+), (#\w+)\)", css)
    both = json.loads((ROOT / "src/havn/engine/report_charts/rules.json").read_text(encoding="utf-8"))
    want = {str(i): pair for i, pair in enumerate(zip(both["light"], both["dark"]), 1)}
    want["rest"] = (both["rest"]["light"], both["rest"]["dark"])
    assert {name: (light, dark) for name, light, dark in pairs} == want


@pytest.mark.parametrize("kind", sorted(DRAW))
def test_each_type_is_drawn_and_awkward_rows_do_not_break_it(kind):
    pytest.importorskip("matplotlib")
    if kind in ("heatmap", "sankey"):
        good = widget(kind, ["a", "b", "n"], [["x", "p", 1], ["x", "q", 2], ["y", "p", 3]])
    elif kind in ("bubble", "radar", "scatter"):
        good = widget(kind, ["name", "a", "b", "c"], [["x", 1, 2, 3], ["y", 4, 5, 6]])
    elif kind == "map":
        good = widget(kind, ["city", "income", "cost"], [["Oslo", 5, 2], ["Bergen", -3, 1], ["Nowhere", 4, 1]])
    else:
        good = widget(kind, ["month", "income", "cost"], [[m, i * 10, 50 - i] for i, m in enumerate(MONTHS, 1)])
    assert render.render_widget_png(good, "nb").startswith(b"\x89PNG")
    names = [None, "", "x" * 90, "x" * 90]
    for rows in ([[n, None, None] for n in names], [[n, 0, 0] for n in names], [[n, -(i + 1) * 1e13, None] for i, n in enumerate(names)],
                 [[n, i, 1e-7] for i, n in enumerate(names * 40)], [["one", 5, 6]]):
        awkward = widget(kind, ["name", "a", "b"], rows)
        fig = render._figure(6.4, 3.2)
        draw(fig, awkward, (0.01, 0.01, 0.98, 0.98), "en")


def test_stacks_are_stacked_and_an_empty_month_is_a_gap():
    pytest.importorskip("matplotlib")
    fig = drawn(widget("stacked", ["month", "a", "b"], [[MONTHS[0], 10, 5], [MONTHS[1], 20, 5]]))
    bars = [p for c in fig.axes[0].containers for p in c.patches]
    assert [(b.get_y(), b.get_height()) for b in bars] == [(0, 10), (0, 20), (10, 5), (20, 5)]
    fig = drawn(widget("line", ["month", "a"], [[MONTHS[0], 10], [MONTHS[1], None], [MONTHS[2], 20], [MONTHS[3], 25]]))
    line = fig.axes[0].lines[0].get_ydata()
    assert line[0] == 10 and line[1] != line[1] and line[2] == 20


def test_rows_with_a_name_a_period_and_a_number_become_a_series_per_name():
    rows = [[m, g, i] for i, m in enumerate(MONTHS[:3], 1) for g in ("north", "south")]
    found = read(widget("line", ["month", "region", "n"], rows))
    assert found.columns[1:] == ["north", "south"] and [r[1:] for r in found.rows] == [[1, 1], [2, 2], [3, 3]]


def test_a_chart_says_what_it_leaves_out_and_uses_the_language_of_the_project():
    fig = drawn(widget("bar", ["name", "n"], [[f"c{i}", 1234.5] for i in range(140)], showDataLabels=False), "nb")
    assert "60 av 140 rader er tegnet." in texts(fig)
    fig = drawn(widget("waterfall", ["month", "n"], [[MONTHS[0], 1500], [MONTHS[1], -500]]), "nb")
    assert {"Sum", "+1\u00a0500", "\u2212500", "1\u00a0000"} <= set(texts(fig))


def test_a_split_chart_has_its_names_in_the_key_and_says_which_of_them_it_shows():
    said = "The 6 largest of 46. The rest are added together as Other."
    tile = {"label": "Amount", "split": "City", "top": said, "series": [{"name": "Oslo"}]}
    fig = drawn(widget("stacked", ["month", "Oslo"], [[MONTHS[0], 10], [MONTHS[1], 20]], tile))
    assert fig.axes[0].get_ylabel() == ""
    assert [t.get_text() for t in fig.axes[0].get_legend().get_texts()] == ["Oslo"]
    assert {"Amount", said} <= set(texts(fig))


def test_a_waterfall_starts_and_pauses_on_the_ground():
    rows = [["Result 2025", 805.6], ["More sales", 300], ["Gross profit", 1105.6], ["Wages", -200], ["Result 2026", 905.6]]
    fig = drawn(widget("waterfall", ["what", "n"], rows, totalBars=["Gross profit"]))
    bars = [(round(p.get_y(), 1), round(p.get_y() + p.get_height(), 1)) for p in fig.axes[0].patches[:5]]
    assert bars == [(0, 805.6), (805.6, 1105.6), (0, 1105.6), (1105.6, 905.6), (0, 905.6)]
    said = texts(fig)
    assert "+300" in " ".join(said) and not any(t.startswith("+805") or t.startswith("+1") for t in said)


def test_settings_reach_the_report():
    fig = drawn(widget("bar", ["month", "n"], [[m, 1000 * i] for i, m in enumerate(MONTHS, 1)], numberFormat="currency", currency="EUR",
                       dateFormat="YYYY", xAxisLabel="When", yAxisLabel="How much", hideYLabels=True,
                       referenceBands=[{"from": 1, "to": 2, "label": "Band"}], referenceLines=[{"value": 3000, "label": "Goal"}]))
    said = texts(fig)
    assert {"When", "How much", "Band", "Goal", "2026"} <= set(said)
    names = drawn(widget("donut", ["month", "n"], [["Jan", 1], ["Feb", 3]], palette="colorblind"))
    assert names.axes[0].patches[1].get_facecolor()[:3] == pytest.approx((0xE6 / 255, 0x9F / 255, 0))


def test_a_card_is_about_the_first_number_and_written_as_it_was_set():
    w = {"title": "", "config": {}, "columns": ["month", "net_result", "last_year"], "rows": [["2026-01-01", 1234567, 1000000]]}
    card = render.kpi_display(w)
    assert (card["label"], card["display"], card["comparison_column"]) == ("Net result", "1.2M", "Last year")
    assert round(card["delta_pct"], 1) == 23.5
    w["config"] = {"value_column": "last_year", "kpiValueFormat": "currency", "kpiDecimals": 0, "currency": "NOK", "suffix": " net", "kpiSubtitle": "ex. VAT"}
    card = render.kpi_display(w, "nb")
    assert card["display"] == "1\u00a0000\u00a0000\u00a0kr net" and card["subtitle"] == "ex. VAT"


def test_a_condition_is_about_the_number_the_card_shows():
    w = {"title": "Sales", "config": {"value_column": "b"}, "columns": ["a", "b"], "rows": [[1, 500]], "row_count": 1}
    data = {"locale": "nb", "_all_results": {"w": w}}
    assert evaluate_condition({"widget_id": "w", "op": "gt", "value": 100}, data) == (True, "b er 500, over 100")
    assert evaluate_condition({"widget_id": "w", "op": "lt", "value": 100}, {**data, "locale": "en"}) == (False, "b is 500, not below 100")


def report(**more) -> dict:
    wide = {"id": "t", "title": "Wide", "widget_type": "table", "config": {}, "columns": [f"column_{i}" for i in range(30)],
            "rows": [list(range(30))], "row_count": 1}
    return {"title": "R", "generated_at": "2026-10-09T07:00:00", "widgets": [
        {"id": "n", "title": "Note", "widget_type": "text", "config": {"content": "Read this first"}, "columns": [], "rows": []}, wide,
        {**widget("radar", ["name", "a"], [["x", 1]]), "title": "Radar"}], **more}


def test_amounts_in_dollars_are_not_read_as_a_formula():
    pytest.importorskip("matplotlib")
    from matplotlib.text import Text

    fig = drawn(widget("progress", ["name", "n", "goal"], [["$a$", 5, 10]], numberFormat="currency", currency="USD"))
    assert "$5.00 / $10.00" in texts(fig) and not any(t.get_parse_math() for t in fig.findobj(Text))


def test_a_report_in_norwegian_has_no_english_in_it():
    html = render.render_html(report(locale="nb", condition={"description": "tallet er over 100"}))
    assert "Laget 9.10.2026 kl. 07:00" in html and "Sendt fordi tallet er over 100" in html and "Sendt av havn" in html
    assert not re.search(r"Generated|Sent |Open the|havn report", html)


def test_the_pdf_has_the_text_boxes_and_says_which_columns_are_missing(monkeypatch):
    figures = []
    pytest.importorskip("matplotlib")
    make = render._figure
    monkeypatch.setattr(render, "_figure", lambda *a: figures.append(make(*a)) or figures[-1])
    assert render.render_pdf(report()).startswith(b"%PDF")
    said = [t for f in figures for t in texts(f)]
    assert "Read this first" in said and any(re.fullmatch(r"\d+ of 30 columns shown; see the CSV attachment", t) for t in said)
    # What cannot be drawn is a table, and not an empty page.
    assert {"Radar", "Name", "x"} <= set(said)


def test_the_cells_of_a_column_are_written_the_same_way():
    w = {"columns": ["invoice_date", "customer_id", "net_amount", "count", "paid"], "tile": {"labels": {"count": "How many"}}}
    rows = [["2026-01-05", 20260114, 289615.0, 3, True], ["2026-02-07", 20260115, 72120.15, 12, False], [None, None, -429.0, None, None]]
    assert render.headings(w) == ["Invoice date", "Customer id", "Net amount", "How many", "Paid"]
    cells, numbers = render.table_cells(w, rows, "nb")
    assert cells[0] == ["5.1.2026", "20260114", "289\u00a0615,00", "3", "Ja"]
    assert cells[2] == ["", "", "\u2212429,00", "", ""] and numbers == [False, False, True, True, False]
    assert render.table_cells(w, rows, "en")[0][1] == ["2026-02-07", "20260115", "72,120.15", "12", "No"]
    months = {"columns": ["month", "n"]}
    assert render.table_cells(months, [[m, 1] for m in MONTHS[:3]], "en")[0][0] == ["Jan 2026", "1"]


def test_an_amount_and_a_percentage_by_name_are_bars_with_the_percentage_after_them():
    tile = {"form": "hbar", "series": [{"name": "Growth", "panel": 0, "unit": "kr"}, {"name": "Growth in percent", "panel": 1, "unit": "%"}]}
    fig = drawn(widget("hbar", ["account", "Growth", "Growth in percent"], [["Pay", 289615, 20.3], ["Ads", -6449, -21.2]], tile))
    assert len(fig.axes[0].patches) == 2
    assert {"Growth. In grey: Growth in percent.", "289,615", "20.3%", "-6,449", "-21.2%"} <= set(texts(fig))


def test_the_text_only_pdf_keeps_the_minus():
    assert render._pdf_escape("\u2212429,00") == "-429,00"


def test_number_labels_as_percentages_and_where_they_stand():
    def said(kind, columns, rows, **config):
        return [t for t in texts(drawn(widget(kind, columns, rows, showDataLabels=True, **config))) if "%" in t]

    one = [["a", 30], ["b", 50], ["c", 20]]
    assert said("bar", ["who", "n"], one, dataLabelFormat="percent") == ["30%", "50%", "20%"]
    assert said("line", ["who", "n"], one, dataLabelFormat="both") == ["30 (30%)", "50 (50%)", "20 (20%)"]
    assert said("stacked", ["who", "n", "m"], [["a", 30, 10], ["b", 50, 50]], dataLabelFormat="percent") == ["75%", "50%", "25%", "50%"]
    inside = {t.get_text(): t.xy[1] for t in drawn(widget("bar", ["who", "n"], one, showDataLabels=True, dataLabelPosition="center")).axes[0].texts}
    assert inside == {"30": 15, "50": 25, "20": 10}


@pytest.mark.parametrize("kind", ["pie", "hbar"])
def test_hours_have_the_decimals_they_need_all_the_same_and_amounts_two(kind):
    def said(unit):
        tile = {"series": [{"name": "n", "unit": unit, "panel": 0}]}
        return " ".join(texts(drawn(widget(kind, ["day", "n"], [["Mon", 47.5], ["Tue", 62]], tile))))

    assert "47.5" in said("hours") and "62.0" in said("hours") and "47.50" not in said("hours")
    assert "47.50" in said("kr") and "62.00" in said("kr")


def test_a_currency_someone_chose_is_that_of_the_amounts():
    tile = {"grain": "month", "series": [{"name": "income", "unit": "kr", "panel": 0, "mark": "column"},
                                         {"name": "margin", "unit": "%", "panel": 1, "mark": "line"}]}
    said = texts(drawn(widget("combo", ["month", "income", "margin"], [[MONTHS[0], 12000, 34.5], [MONTHS[1], 15000, 36]], tile,
                              numberFormat="currency", currency="EUR", showDataLabels=True)))
    assert "income (EUR)" in said and "34.5%" in said
    assert not [t for t in said if "34.5" in t and "EUR" in t]
    several = texts(drawn(widget("grouped", ["who", "n", "m"], [["a", 1, 2], ["b", 3, 4]], numberFormat="currency", currency="EUR")))
    assert "EUR" in several
    assert "n (EUR)" in [t.lower().replace("eur", "EUR") for t in texts(drawn(widget("bar", ["who", "n"], [["a", 1], ["b", 3]], numberFormat="currency", currency="EUR")))]


@pytest.mark.parametrize("kind", ["combo", "line"])
def test_a_line_is_read_on_the_right_when_someone_has_asked_for_it(kind):
    rows = [[MONTHS[0], 900000, 31], [MONTHS[1], 1200000, 35]]
    columns = ["month", "Revenue", "Margin %"]

    def names(**config):
        fig = drawn(widget(kind, columns, rows, **config))
        return [a.get_ylabel() for a in fig.axes[0].figure.axes if a.yaxis.get_label_position() == "right"]

    assert names() == [] and names(rightColumns=["gone"]) == []
    assert names(rightColumns=["Margin %"]) == ["Margin %"]


def test_a_target_past_the_longest_lying_bar_is_on_the_chart():
    fig = drawn(widget("hbar", ["who", "n"], [["a", 30], ["b", 50]], referenceLines=[{"value": 90, "label": "Target"}]))
    low, high = fig.axes[0].get_xlim()
    assert low <= 0 and high >= 90


def test_the_simple_view_is_told_that_a_pie_says_only_its_amounts():
    from havn.engine.dashboards.look import details_of

    assert details_of({"dataLabelFormat": "value"}, "chart", "bars", "donut") == {"dataLabelFormat": "value"}
    assert details_of({"dataLabelFormat": "value"}, "chart", "bars", "hbar") == {}


def _report(*widgets, **more):
    return {"title": "Weekly", "generated_at": "2026-01-05T08:00:00", "freshness": {}, **more,
            "widgets": [{"id": str(i), "config": {}, **w} for i, w in enumerate(widgets)]}


def _table(**config):
    return {"widget_type": "table", "title": "Customers", "columns": ["customer_no", "name", "amount", "margin_pct", "year"],
            "rows": [[1001, "Nord", 1200.5, 10, 2025], [1002, "Sør", 300.25, None, 2026]], "row_count": 2, "config": config}


def test_a_table_in_a_report_adds_up_what_adds_up():
    data = _report(_table(showSummary=True))
    assert render.table_totals(data["widgets"][0], data) == ["Total", "", "1,500.75", "", ""]
    assert "Total |  | 1,500.75 |  | " in render.render_text(data)
    assert "1,500.75" in render.render_html(data)
    part = _report({**_table(showSummary=True), "truncated": True}, locale="nb")
    assert render.table_totals(part["widgets"][0], part)[0] == "Sum av de første 2 radene"
    assert render.table_totals(_table(), data) is None


def test_a_line_under_the_table_says_which_rows_the_total_of_a_variance_is_not_of():
    w = {"widget_type": "table", "title": "Budget", "columns": ["month", "actual", "budget", "variance"], "row_count": 3, "truncated": False,
         "column_types": ["VARCHAR", "DOUBLE", "DOUBLE", "DOUBLE"], "config": {"showSummary": True},
         "rows": [["Oct", 100, 90, 10], ["Nov", 200, 180, 20], ["Dec", None, 50, None]]}
    data = _report(w)
    said = "Dec has budget but no actual, and is not in the total of variance."
    assert render.table_totals(data["widgets"][0], data) == ["Total", "300", "320", "30"]
    assert said in render.render_html(data) and said in render.render_text(data)
    nb = _report(w, locale="nb")
    assert "Dec har budget, men ikke actual, og er ikke med i summen av variance." in render.render_text(nb)
    plain = _report({**w, "config": {}})
    assert said not in render.render_html(plain)


def test_an_amount_kept_with_all_its_decimals_is_written_as_a_number():
    # A DECIMAL comes from the warehouse as text, and digits in a text column are not a number.
    w = {"widget_type": "table", "title": "T", "columns": ["amount", "count", "postcode", "long"], "row_count": 2,
         "column_types": ["DECIMAL(18,4)", "HUGEINT", "VARCHAR", "HUGEINT"], "config": {"showSummary": True},
         "rows": [["1300.5000", 4, "0150", "12345678901234567890"], ["9103.2500", 5, "5003", "1"]]}
    cells, numbers = render.table_cells(w, w["rows"], "nb")
    assert cells == [["1\u00a0300,50", "4", "0150", "12345678901234567890"], ["9\u00a0103,25", "5", "5003", "1"]]
    assert numbers == [True, True, False, True]
    assert render.table_totals({**w, "columns": w["columns"][:3]}, {"locale": "nb"}) == ["10\u00a0403,75", "9", ""]


def test_a_table_in_a_report_has_the_colours_and_the_empty_cells_of_the_dashboard():
    rules = [{"column": "amount", "op": ">", "value": 1000, "bgColor": "#ff0000"}, {"op": ">", "value": 5, "bgColor": "url(x)"}]
    html = render.render_html(_report(_table(conditionalRules=rules, nullHandling="na")))
    assert html.count("background:#ff0000;color:#000000;font-weight:600\">1,200.50") == 1 and "url(x)" not in html
    own = [{"op": ">", "value": 1000, "bgColor": None, "color": "#e4572e"}]
    assert ";color:#e4572e;font-weight:600\">1,200.50" in render.render_html(_report(_table(conditionalRules=own)))
    assert ">N/A<" in html
    assert render.table_cells(_table(nullHandling="zero"), _table()["rows"])[0][1][3] == "0"


def test_a_note_in_a_report_reads_like_the_note_on_the_dashboard():
    note = "# Status\n\n**Up** 5 < 6\n- one\n2. two\n[more](https://example.com) [bad](javascript:x)"
    data = _report({"widget_type": "text", "title": "", "config": {"content": note}})
    html = render.render_html(data)
    assert "<b>Up</b> 5 &lt; 6" in html and 'href="https://example.com"' in html
    assert "javascript" not in html and "# Status" not in html and "**" not in html
    assert "Status\n\nUp 5 < 6\n\u2022 one\n2. two\nmore (https://example.com) bad" in render.render_text(data)


def test_a_key_figure_takes_its_colour_and_can_stand_alone():
    card = {"columns": ["now", "before"], "rows": [[120, 100]],
            "config": {"kpiConditionalRules": [{"op": ">=", "value": 100, "color": "#22aa55"}]}}
    k = kpi_of(card)
    assert k["color"] == "#22aa55" and k["delta_pct"] == 20
    # A percentage moves by points: 40.7 % to 34.5 % is not 15 % down.
    margin = {"columns": ["margin", "previous_period"], "rows": [[34.47, 40.71]], "tile": {"form": "figure", "unit": "%"},
              "config": {"comparison_column": "previous_period"}}
    assert render._delta(kpi_of(margin), "nb") == "\u22126,2 prosentpoeng"
    assert render._delta(kpi_of(margin), "en") == "-6.2 percentage points"
    assert render._delta(kpi_of({**margin, "tile": {}, "rows": [[0.3447, 0.4071]], "config": {"kpiValueFormat": "percent"}}), "en") == "-6.2 percentage points"
    k = kpi_of({**card, "config": {"noComparison": True}})
    assert k["color"] is None and k["delta_pct"] is None and k["comparison_column"] is None


# frontend/src/charts/odd.test.tsx holds the browser to the same.
def test_a_key_figure_without_a_number_is_not_the_date_before_it():
    def said(columns: list[str], row: list) -> str:
        return kpi_of({"columns": columns, "rows": [row]}, "nb")["display"]

    assert said(["month", "sales"], ["2026-01-01", None]) == "\u2013"
    assert said(["best", "since"], ["Nord AS", None]) == "Nord AS"
    assert said(["last"], ["2026-01-05"]) == "5. jan. 2026"
    assert said(["last"], ["2026-01-05T14:30:00"]) == "5. jan. 2026 14:30"


# A red dot of one pixel.
DOT = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def _picture(url: str, title: str = "") -> dict:
    return {"id": "p", "widget_type": "image", "title": title, "config": {"image_url": url}}


def test_a_picture_of_the_dashboard_is_in_the_report():
    dot = _picture(f"data:image/png;base64,{DOT}", "Logo")
    raw = render.picture_of(dot)
    assert raw.startswith(b"\x89PNG") and render.picture_type(raw) == "png"
    html = render.render_html(_report(dot), {"p": "picture-p"})
    assert 'src="cid:picture-p" alt="Logo"' in html
    assert render.render_pdf(_report(dot)).startswith(b"%PDF")
    assert render.render_pdf(_report(dot), use_charts=False).startswith(b"%PDF")


def test_a_picture_that_cannot_be_shown_is_left_out():
    for url in ("data:image/svg+xml;base64,PHN2Zy8+", f"data:image/png;base64,{DOT[:20]}", "javascript:alert(1)", "/api/x", ""):
        w = _picture(url, "Logo")
        assert render.picture_of(w) is None or not url.startswith("data:image/svg")
        if render.picture_of(w) is None:
            assert "<img" not in render.render_html(_report(w)) and "Logo" not in render.render_html(_report(w))
        assert render.render_pdf(_report(w)).startswith(b"%PDF")
    html = render.render_html(_report(_picture('https://example.com/a.png?x="><script>')))
    assert "https://example.com/a.png" in html and "<script>" not in html


def test_a_bar_towards_a_goal_goes_down_from_zero_when_there_is_a_loss():
    def bar(value: float) -> tuple[float, float, float]:
        fig = drawn(widget("bullet", ["result"], [[value]]))
        track, mark = (next(p for p in fig.axes[0].patches[i:]) for i in (0, 1))
        return track.get_width(), mark.get_x(), mark.get_width()

    pytest.importorskip("matplotlib")
    wide, x, width = bar(-1500)
    assert width > wide / 2 and x + width == pytest.approx(wide)
    assert bar(1500) == pytest.approx((wide, 0, width))


def chosen(kind: str, columns: list[str], data: list[list], **config) -> dict:
    return {**widget(kind, columns, data), "config": config}


CITIES = [["Oslo", 50], ["Moss", 30], ["Bodø", 20], ["Lom", 15], ["Voss", 10]]


@pytest.mark.parametrize("kind,config,names,rest", [
    ("donut", {}, ["Oslo", "Moss", "Bodø", "Lom", "Voss"], None),
    ("donut", {"rows": 2}, ["Oslo", "Moss", "Other"], 45),
    ("hbar", {"rows": 2}, ["Oslo", "Moss"], None),
    ("hbar", {"rows": 2, "rest": "together"}, ["Oslo", "Moss", "Other"], 45),
    ("treemap", {"rows": 3, "rest": "out"}, ["Oslo", "Moss", "Bodø"], None),
    ("bar", {"rows": 500}, ["Oslo", "Moss", "Bodø", "Lom", "Voss"], None),
])
def test_a_report_has_as_many_names_as_was_chosen(kind, config, names, rest):
    found = read(chosen(kind, ["city", "n"], CITIES, **config))
    assert [r[0] for r in found.rows] == names
    assert rest is None or found.rows[-1][1] == rest


def test_a_split_in_a_report_adds_the_others_together_at_every_place():
    rows = [[m, c, n + i] for i, m in enumerate(MONTHS[:2]) for c, n in CITIES]
    found = read(chosen("stacked", ["month", "city", "n"], rows, rows=2), "nb")
    assert found.columns[1:] == ["Moss", "Oslo", "Andre"]
    assert [r[1:] for r in found.rows] == [[30, 50, 45], [31, 51, 48]]
    alone = read(chosen("line", ["month", "city", "n"], rows, rows=2))
    assert alone.columns[1:] == ["Moss", "Oslo"]


def test_a_pie_nobody_chose_a_number_for_stops_at_twelve_and_one_with_a_choice_does_not():
    many = [[f"N{i:02d}", 100 - i] for i in range(20)]
    assert [r[0] for r in read(chosen("pie", ["name", "n"], many)).rows][11:] == ["N11", "Other"]
    found = read(chosen("pie", ["name", "n"], many, rows=500))
    colors = colors_of(found.cfg, [r[0] for r in found.rows])
    assert len(found.rows) == 20 and len(set(colors)) == 20 and REST_COLOR not in colors


@pytest.mark.parametrize("config,color", [({}, REST_COLOR), ({"seriesColors": {"Andre": "#aa0000"}}, "#aa0000")])
def test_the_others_are_grey_until_someone_gives_them_a_colour(config, color):
    pytest.importorskip("matplotlib")
    from matplotlib.colors import to_hex

    fig = drawn(chosen("donut", ["city", "n"], CITIES, rows=2, **config))
    assert to_hex(fig.axes[0].patches[-1].get_facecolor()) == color


def test_a_column_that_gave_another_type_its_series_does_not_reshape_a_heatmap():
    rows = [["2026-01-01", "a", 1], ["2026-01-01", "b", 2], ["2026-02-01", "a", 3]]
    found = read(chosen("heatmap", ["month", "who", "n"], rows, columnEncoding={"x": "month", "y": "n", "color": "who"}))
    assert found.rows == rows and found.columns == ["Month", "Who", "N"]


def test_the_names_of_bubbles_that_stand_together_are_not_written_over_each_other():
    rows = [["Molde", 13000, 610, 330], ["Oslo", 3700, 160, 330], ["Kristiansand", 3200, 140, 330], ["Bodø", 2700, 120, 330], ["Hamar", 2600, 150, 330], ["Stavanger", 2400, 130, 330]]
    fig = drawn(widget("bubble", ["city", "revenue", "invoices", "months"], rows))
    fig.canvas.draw()
    named = [t for t in fig.axes[0].texts if t.get_text() in {r[0] for r in rows}]
    assert {"Molde", "Oslo"} <= {t.get_text() for t in named}
    boxes = [t.get_window_extent() for t in named]
    assert not [(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:] if a.overlaps(b)]


def test_a_column_is_read_as_somebody_said():
    columns, rows = ["year", "sales"], [[2024, 10], [2025, 12]]
    assert [c.numeric for c in columns_of(columns, rows)] == [True, True]
    said = columns_of(columns, rows, {"year": "category"})
    assert [c.numeric for c in said] == [False, True]
    assert plotted(said) == (0, [1])


def test_the_columns_somebody_has_chosen_are_on_the_axes():
    columns, rows = ["region", "city", "sales", "cost"], [["North", "Oslo", 10, 4], ["South", "Bergen", 12, 5]]
    cols = columns_of(columns, rows)
    assert chosen_places("bar", columns, cols, {"x": "city", "y": "cost"}) == (1, [3])
    assert chosen_places("bar", columns, cols, {}) is None
    fig = drawn(widget("bar", columns, rows, columnEncoding={"x": "city", "y": "cost"}))
    assert "Bergen" in texts(fig) and "North" not in texts(fig)


def test_a_series_keeps_its_color_when_the_others_are_filtered_away():
    whole = colors_of({"colorNames": ["North", "South", "East"]}, ["North", "South", "East"])
    assert whole == colors_of({}, ["North", "South", "East"])
    assert colors_of({"colorNames": ["North", "South", "East"]}, ["South"]) == [whole[1]]
    assert colors_of({"colorNames": ["North", "South"]}, ["West", "South"]) == [SERIES_COLORS[2], whole[1]]
    alone = read(widget("stacked", ["month", "who", "n"], [[MONTHS[0], "South", 5], [MONTHS[1], "South", 6]], colorNames=["North", "South"]))
    assert alone.columns[1:] == ["South"]


def test_all_columns_have_one_color_and_one_its_own():
    pytest.importorskip("matplotlib")
    from matplotlib.colors import to_hex

    fig = drawn(widget("bar", ["who", "n"], [["a", 1], ["b", 2], ["c", 3]], seriesColors={"n": "#111111", "b": "#222222"}))
    assert [to_hex(p.get_facecolor()) for p in fig.axes[0].patches] == ["#111111", "#222222", "#111111"]


def test_a_report_has_the_numbers_the_key_and_the_axis_somebody_has_set():
    rows = [[MONTHS[0], 41, 52], [MONTHS[1], 43, 54]]
    said = texts(drawn(widget("line", ["month", "a", "b"], rows, showDataLabels=True, labelSeries=["b"], legendPosition="right")))
    assert {"52", "54"} <= set(said) and not {"41", "43"} & set(said) and {"a", "b"} <= {t.lower() for t in said}
    bare = texts(drawn(widget("hbar", ["who", "n"], [["a", 37], ["b", 91]], showDataLabels=False)))
    assert "100" in bare and "37" not in bare
    for place in ("bottom", "left"):
        assert drawn(widget("line", ["month", "a", "b"], rows, legendPosition=place))
    # A column that is only said in the box at a mark is not on paper.
    assert "Orders" not in texts(drawn(widget("line", ["month", "a", "orders"], rows, tipColumns=["orders"])))


def test_a_table_and_a_key_figure_are_written_as_somebody_has_asked():
    formats = {"amount": {"units": "thousands", "decimals": 2}, "year": {"format": "0.0"}}
    data = _report(_table(columnFormats=formats, showSummary=True))
    text = render.render_text(data)
    assert "Amount (in thousands)" in text and " 1.20 " in text and "2025.0" in text
    assert render.table_totals(data["widgets"][0], data)[2] == "1.50"
    card = kpi_of({"columns": ["n"], "rows": [[1033412]], "config": {"displayUnits": "thousands", "kpiColor": "#12355b"}})
    assert (card["display"], card["color"]) == ("1,033", "#12355b")
    assert units_note({"displayUnits": "thousands"}, "Sales", "nb") == "i tusen"
    assert units_note({"displayUnits": "thousands"}, "Sales, NOK thousand", "en") is None


def test_groups_stand_without_the_number_they_are_sorted_by():
    from havn.engine.report_charts.rows import without_order

    assert without_order(["1 Not yet due", "2 1–30 days", "3 31–60 days", "Other"], "Other") == ["Not yet due", "1–30 days", "31–60 days", "Other"]
    for names in (["1 day", "2 days", "3 days"], ["3 Sales", "4 Goods", "5 Pay"], ["1 A", "2 B"], ["1 A", "2 B", "C"], []):
        assert without_order(names) == names


def test_the_axis_follows_the_settings_of_the_widget():
    from unittest.mock import MagicMock

    from havn.engine.report_charts.axes import place_names, value_axis

    def drawn(config, kind="stacked", rows=((1000000, 500000), (1500000, 250000))):
        c = read({"chart_type": kind, "columns": ["who", "a", "b"], "column_types": ["VARCHAR", "DOUBLE", "DOUBLE"],
                     "rows": [[f"Name {i}", *r] for i, r in enumerate(rows)], "config": config})
        ax = MagicMock()
        value_axis(ax, c, [float(v) for r in rows for v in r])
        place_names(ax, c, len(rows))
        return ax

    ticks = drawn({"axisFormat": "0.00,,"}).yaxis.set_ticks.call_args[0]
    assert ticks[1][:2] == ["0.00", "0.50"]
    # No two of them read the same.
    said = [t for t in drawn({"numberFormat": "#,##0,,"}).yaxis.set_ticks.call_args[0][1] if t]
    assert said == sorted(set(said))
    drawn({"logScale": True}, "line").set_yscale.assert_called_once_with("log")
    drawn({"logScale": True}, "line", ((0, 1), (2, 3))).set_yscale.assert_not_called()
    assert drawn({"labelAngle": "upright"}).set_xticks.call_args[1]["rotation"] == 90


@pytest.mark.parametrize(("kind", "title", "said"), [
    ("hbar", "Longest city names", "Letters"), ("donut", "Longest city names", "Letters"), ("treemap", "Longest city names", "Letters"),
    ("hbar", "Letters per city", None), ("bar", "Longest city names", None),
])
def test_a_chart_on_paper_says_what_it_measures_where_nothing_else_does(kind, title, said):
    w = {"title": title, "chart_type": kind, "columns": ["city", "letters"], "rows": [["Kristiansand", 12], ["Bodø", 4]]}
    assert measure_of(read(w), w) == said


def test_a_split_on_paper_says_what_its_series_count():
    rows = [[c, k, v] for c, a, b in (("Oslo", 1, 2), ("Bergen", 3, 4)) for k, v in (("Shop", a), ("Web", b))]
    w = {"title": "Channels", "chart_type": "stacked", "columns": ["city", "channel", "net_sales"], "rows": rows}
    assert measure_of(read(w), w) == "Net sales"
    of_answer = {"title": "Channels", "chart_type": "hbar", "columns": ["city", "revenue"], "rows": [["Oslo", 3], ["Bergen", 4]],
                 "tile": {"labels": {"revenue": "Revenue"}, "label": "Revenue", "unit": "kr"}}
    assert measure_of(read(of_answer), of_answer) == "Revenue (kr)"


@pytest.mark.parametrize("kind", ["bar", "waterfall", "treemap", "funnel", "donut"])
def test_numbers_per_month_with_a_bar_for_each_name_have_no_time_along_the_axis(kind):
    rows = [["empty", 402085], ["1", 346418], ["3", 317279]]
    w = widget(kind, ["rating", "margin"], rows, tile={"grain": "month", "form": "bars"})
    assert read(w).grain is None and "empty" in " ".join(texts(drawn(w)))
    assert read(widget("bar", ["month", "margin"], [["2026-10-01", 1], ["2026-11-01", 2]], tile={"grain": "month"})).grain == "month"


def test_a_name_that_is_missing_and_names_left_out_are_said_in_the_table_of_a_saved_answer():
    from havn.engine import report_render as render

    w = {"id": "w", "title": "Amount per rating", "widget_type": "chart", "chart_type": "bar", "config": {}, "row_count": 2,
         "columns": ["rating", "amount"], "column_types": ["INTEGER", "DOUBLE"], "rows": [[None, 5], [4, 3]],
         "tile": {"form": "bars", "top": "De 2 største av 9."}}
    assert render.table_cells(w, w["rows"], "nb") == ([["tom", "5"], ["4", "3"]], [False, True])
    data = {"title": "R", "locale": "nb", "widgets": [w]}
    assert "De 2 største av 9." in render.render_text(data) and "De 2 største av 9." in render.render_html(data)
    # Rows of somebody's own SQL are as they are.
    assert render.table_cells({**w, "tile": None}, w["rows"], "nb")[0][0] == ["", "5"]


@pytest.mark.parametrize("kind", ["histogram", "boxplot"])
def test_how_an_answer_is_spread_is_about_its_numbers_also_when_its_names_are_numbers(kind):
    rows = [["1", 900.0], ["2", 1100.0], ["3", 800.0]]
    columns = ["rating", "amount"]
    of_answer = read(widget(kind, columns, rows, {"label": "Amount"}))
    assert of_answer.numeric == [1]
    assert read(widget(kind, columns, rows)).numeric == [0, 1], "a query of one's own is read as it is"


def test_a_histogram_says_what_it_counts_and_what_the_numbers_are():
    rows = [["Oslo", 900.0], ["Bergen", 1100.0], ["Hamar", 800.0]]
    fig = drawn(widget("histogram", ["city", "amount"], rows))
    assert {"Count (City)", "Amount"} <= set(texts(fig))
    fig = drawn(widget("histogram", ["city", "amount"], [*rows, ["Oslo", 5.0]]))
    assert "Number of rows" in texts(fig)


def test_a_heat_map_of_an_answer_has_a_row_per_name_and_says_what_a_shade_is():
    rows = [[f"20{y}-{m:02d}-01", 100000.0 * y + m, None, 5.0] for y in range(24, 27) for m in range(1, 13)]
    each = {"unit": None, "panel": 0, "mark": "column", "rest": False}
    tile = {"label": "Amount", "split": "city", "grain": "month",
            "series": [{"name": n, **each} for n in ("Oslo", "Bergen", "Hamar")]}
    fig = drawn(widget("heatmap", ["month", "Oslo", "Bergen", "Hamar"], rows, tile))
    said = texts(fig)
    assert {"Oslo", "Bergen", "Hamar", "Jan 2024", "5", "2.6M"} <= set(said), said


def test_points_without_a_number_are_counted_under_the_chart():
    fig = drawn(widget("scatter", ["rating", "amount"], [[1, 5.0], [None, 9.0], [3, 7.0]]))
    assert "1 without a number left out." in texts(fig)
    fig = drawn(widget("bubble", ["name", "a", "b", "c"], [["x", 1, 2, 3], [None, 40, 50, 6], ["y", 4, None, 6]]))
    assert {"empty", "1 without a number left out."} <= set(texts(fig))
