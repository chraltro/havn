"""The charts and numbers of a report are those of the dashboard."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from havn.engine import report_charts as charts
from havn.engine import report_render as render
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
    return fig if charts.draw(fig, w, (0.01, 0.01, 0.98, 0.98), locale) else None


# frontend/src/charts/numbers.test.ts holds the browser to the same list.
def test_numbers_are_written_as_in_the_browser():
    wrong = []
    for kind, locale, v, *rest in json.loads((ROOT / "frontend/src/test/numbers.json").read_text(encoding="utf-8")):
        said = (charts.value_text(v, locale) if kind == "value" else charts.axis_text(v, rest[0], locale) if kind == "axis"
                else charts.format_number(v, rest[0], rest[1], rest[2], locale))
        if said != rest[-1]:
            wrong.append((kind, locale, v, *rest, said))
    assert wrong == []


def test_every_chart_type_of_the_browser_can_be_drawn():
    source = (ROOT / "frontend/src/charts/types.ts").read_text(encoding="utf-8")
    listed = re.search(r"CHART_TYPES = \[(.*?)\n\]", source, re.DOTALL)
    assert listed and set(re.findall(r'id: "(\w+)"', listed.group(1))) == set(charts.DRAW)


@pytest.mark.parametrize("kind", sorted(charts.DRAW))
def test_each_type_is_drawn_and_awkward_rows_do_not_break_it(kind):
    pytest.importorskip("matplotlib")
    if kind in ("heatmap", "sankey"):
        good = widget(kind, ["a", "b", "n"], [["x", "p", 1], ["x", "q", 2], ["y", "p", 3]])
    elif kind in ("bubble", "radar", "scatter"):
        good = widget(kind, ["name", "a", "b", "c"], [["x", 1, 2, 3], ["y", 4, 5, 6]])
    else:
        good = widget(kind, ["month", "income", "cost"], [[m, i * 10, 50 - i] for i, m in enumerate(MONTHS, 1)])
    assert render.render_widget_png(good, "nb").startswith(b"\x89PNG")
    names = [None, "", "x" * 90, "x" * 90]
    for rows in ([[n, None, None] for n in names], [[n, 0, 0] for n in names], [[n, -(i + 1) * 1e13, None] for i, n in enumerate(names)],
                 [[n, i, 1e-7] for i, n in enumerate(names * 40)], [["one", 5, 6]]):
        awkward = widget(kind, ["name", "a", "b"], rows)
        fig = render._figure(6.4, 3.2)
        charts.draw(fig, awkward, (0.01, 0.01, 0.98, 0.98), "en")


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
    found = charts.read(widget("line", ["month", "region", "n"], rows))
    assert found.columns[1:] == ["north", "south"] and [r[1:] for r in found.rows] == [[1, 1], [2, 2], [3, 3]]


def test_a_chart_says_what_it_leaves_out_and_uses_the_language_of_the_project():
    fig = drawn(widget("bar", ["name", "n"], [[f"c{i}", 1234.5] for i in range(140)], showDataLabels=False), "nb")
    assert "60 av 140 rader er tegnet." in texts(fig)
    fig = drawn(widget("waterfall", ["month", "n"], [[MONTHS[0], 1500], [MONTHS[1], -500]]), "nb")
    assert {"Sum", "+1\u00a0500", "\u2212500", "1\u00a0000"} <= set(texts(fig))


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

    fig = drawn(widget("progress", ["name", "n", "goal"], [["$a$", 5, 10]], numberFormat="currency"))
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
    assert cells[2] == ["", "", "\u2212429,00", "", ""] and numbers == [False, True, True, True, False]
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
