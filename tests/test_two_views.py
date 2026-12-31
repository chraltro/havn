"""The engineer view and the simple view of one dashboard draw the same charts from the same numbers.

What the server gives both is also recorded in ``frontend/src/test/two-views.json``, which
``twoViews.test.tsx`` draws with the components of each view and compares. After a change that is
meant to alter it, record it again: ``HAVN_RECORD=1 pytest tests/test_two_views.py``.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from tests.test_dashboard_tiles import c, ok, shop  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "frontend" / "src" / "test" / "two-views.json"
CHARTS = re.findall(r'\{ id: "(\w+)"', (ROOT / "frontend" / "src" / "charts" / "types.ts").read_text())
#: One number over time, several of different kinds, one split by name, one per name, and one that goes below zero.
ANSWERS = ("revenue", "both", "split", "by-customer", "owed")
#: A chart of the engineer's own SQL: a name and two numbers.
SQL = "SELECT customer, SUM(revenue) AS revenue_sum, SUM(cost) AS cost_sum FROM gold.sales GROUP BY customer ORDER BY customer"
#: What the simple view draws from another place than the settings of the chart.
ELSEWHERE = {"bgColor": "background", "emptyStateMessage": "empty_text"}
SETTINGS: list[tuple[str, dict]] = [
    ("bar", {"numberFormat": "compact"}),
    ("bar", {"numberFormat": "currency", "currency": "EUR"}),
    ("bar", {"showDataLabels": True, "dataLabelPosition": "inside", "decimalPrecision": 2}),
    ("bar", {"showGridlines": False}),
    ("bar", {"gridlineStyle": "dotted", "gridlineColor": "#ff0000"}),
    ("bar", {"hideXLabels": True}),
    ("bar", {"hideYLabels": True}),
    ("bar", {"referenceBands": [{"from": 100, "to": 300, "color": "#22c55e", "label": "Goal"}]}),
    ("bar", {"referenceLines": [{"value": 400, "label": "Limit"}]}),
    ("line", {"dateFormat": "Q YYYY"}),
    ("line", {"nullHandling": "zero"}),
    ("bar", {"bgColor": "#1e3a5f"}),
    ("bar", {"xAxisLabel": "Time", "yAxisLabel": "Kroner", "yMin": 0, "yMax": 900}),
    ("hbar", {"yMax": 900}),
    ("bar", {"_visual": {"columnDisplayNames": {"revenue": "Sales"}}}),
    ("bar", {"textSize": "large"}),
    ("bar", {"seriesColors": {"revenue": "#d6336c"}}),
    ("donut", {"showDataLabels": True, "palette": ["#d6336c", "#1971c2", "#2f9e44"]}),
    ("pie", {"showLegend": False}),
    ("gauge", {"min": 0, "max": 100000}),
    ("bullet", {"target": 5000, "max": 100000}),
    ("progress", {"target": 9000}),
    ("bar", {"decimalPrecision": 0, "showDataLabels": True}),
    ("kpi", {"kpiDecimals": 0, "kpiValueFormat": "full"}),
    ("kpi", {"prefix": "about ", "suffix": " NOK", "kpiSubtitle": "after discount", "kpiDecimals": 1}),
    ("kpi", {"kpiConditionalRules": [{"op": ">", "value": 0, "color": "#d6336c"}]}),
    ("table", {"conditionalRules": [{"column": "", "op": ">", "value": 400, "bgColor": "#22c55e"}], "showSummary": True}),
]


def _kind(name: str) -> tuple[str, str | None]:
    return (name, None) if name in ("kpi", "table") else ("chart", name)


def _pairs(c, widgets: list[tuple[str, str, dict]]) -> list[dict]:  # noqa: F811
    """Each ``(chart, answer, settings)`` as saved, and what the server gives the engineer view and the simple view."""
    made = ok(c.post("/api/dashboards", json={"name": "Two views", "settings": {"simple": True}}))["id"]
    for n, (name, answer, config) in enumerate(widgets):
        kind, chart = _kind(name)
        r = c.post(f"/api/dashboards/{made}/widgets", json={
            "widget_type": kind, "chart_type": chart, "title": f"{name} {answer}", "config": config,
            **({"source": "sql", "sql_query": SQL} if answer == "sql" else {"source": "answer", "source_ref": answer}),
            "position": {"x": 1, "y": 1 + 4 * n, "w": 12, "h": 4}, "sort_order": n})
        assert r.status_code == 200, r.text
    saved = sorted(ok(c.get(f"/api/dashboards/{made}"))["widgets"], key=lambda w: w["sort_order"])
    engineer = ok(c.post(f"/api/dashboards/{made}/query-batch", json={}))["results"]
    simple = {t["id"]: t for t in ok(c.get(f"/api/simple/dashboards/{made}?locale=en"))["tiles"]}
    c.delete(f"/api/dashboards/{made}")
    assert len(saved) == len(widgets)
    return [{"widget": w, "engineer": engineer[w["id"]], "simple": simple[w["id"]]} for w in saved]


@pytest.fixture
def pairs(c, shop):  # noqa: F811
    if "pairs" not in shop:
        charts = _pairs(c, [(name, a, {}) for a in (*ANSWERS, "sql") for name in CHARTS])
        shop["pairs"] = charts, _pairs(c, [(name, "revenue", config) for name, config in SETTINGS])
    return shop["pairs"]


def _same(pair: dict) -> list[str]:
    """What the simple view would draw otherwise than the engineer view does."""
    widget, engineer, simple = pair["widget"], pair["engineer"], pair["simple"]
    tile, made = engineer.get("tile") or widget, simple.get("made") or simple.get("result")
    wrong = []
    if engineer.get("error") or simple["problem"]:
        return [f"no numbers: {engineer.get('error')} {simple['problem']}"]
    if simple["chart_type"] != tile["chart_type"]:
        wrong.append(f"chart {tile['chart_type']} against {simple['chart_type']}")
    if made and (made["columns"], made["rows"]) != (engineer["columns"], engineer["rows"]):
        wrong.append("other numbers")
    drawn = (made or {}).get("config") or simple.get("look") or {}
    for key, value in widget["config"].items():
        got = simple.get(ELSEWHERE[key]) if key in ELSEWHERE else drawn.get(key)
        if key == "_visual":
            got, value = (got or {}).get("columnDisplayNames") or {}, value["columnDisplayNames"]
            got = {k: got.get(k) for k in value}
        if got != value:
            wrong.append(f"{key}: {value} against {got}")
    return wrong


def test_both_views_draw_every_chart_and_setting_the_same(pairs):
    charts, settings = pairs
    wrong = {f"{p['widget']['title']} {p['widget']['config']}": w for p in [*charts, *settings] if (w := _same(p))}
    assert not wrong


def test_the_chart_someone_picks_is_the_one_that_is_drawn(pairs):
    drawn = {tuple(p["widget"]["title"].split(" ", 1)): p["simple"]["chart_type"] for p in pairs[0]}
    assert drawn["donut", "by-customer"] == "donut"
    assert drawn["area", "revenue"] == drawn["stacked_area", "revenue"] == "area"
    assert {drawn[name, "revenue"] for name in ("bar", "stacked", "grouped", "combo")} == {"bar"}
    assert drawn["stacked_area", "split"] == "stacked_area"
    # Only these say no to the chart that was picked: there is one series and nothing to stack, no name
    # to split by, or a number below zero. None of
    # the customers is on a map.
    others = {k: v for k, v in drawn.items() if v != k[0]}
    assert {k: v for k, v in others.items() if k[0] in ("pie", "donut")} == {("pie", "owed"): "hbar", ("donut", "owed"): "hbar"}
    assert {k for k in others if k[0] in ("treemap", "funnel")} <= {("treemap", "owed"), ("funnel", "owed")}
    assert {k[0] for k in others} <= {"pie", "donut", "treemap", "funnel", "map", "grouped", "heatmap",
                                      "stacked", "stacked_area", "stacked100", "combo"}


def _steady(value, ids: dict):
    """The recording without what is new each time: ids and times of day."""
    if isinstance(value, dict):
        return {k: _steady(v, ids) for k, v in value.items()
                if not k.endswith("_at") and k not in ("trust", "duration_ms", "dashboard_id", "answer_checked", "execution_time_ms")}
    if isinstance(value, list):
        return [_steady(v, ids) for v in value]
    return ids.setdefault(value, f"w{len(ids)}") if isinstance(value, str) and re.fullmatch(r"[0-9a-f-]{36}", value) else value


def test_the_recording_the_front_end_compares_is_what_the_server_says(pairs):
    charts, settings = pairs
    kept = [p for p in charts if p["widget"]["title"].split(" ", 1)[1] != "split"]
    lines = [json.dumps(_steady(p, {}), sort_keys=True, ensure_ascii=False, separators=(",", ":")) for p in [*kept, *settings]]
    text = "[\n" + ",\n".join(lines) + "\n]\n"
    if os.environ.get("HAVN_RECORD"):
        RECORDED.parent.mkdir(exist_ok=True)
        RECORDED.write_text(text)
    assert json.loads(RECORDED.read_text()) == json.loads(text), "Record it again: HAVN_RECORD=1 pytest tests/test_two_views.py"
