"""The charts of a report, drawn with matplotlib as the dashboard draws them in the browser.

A report has no browser, so every chart type a widget can have is drawn a
second time here. The colours, the families, the limits and the words both use
are written once, in ``rules.json``. The rest follows ``frontend/src/charts``:
which columns are read, what an empty cell looks like and when a number is
written short. Change one and the other has to follow.
"""
from __future__ import annotations

from havn.engine.report_charts.draw import draw, literal, measure_of, rows_tall
from havn.engine.report_charts.rows import read

__all__ = ["draw", "literal", "measure_of", "read", "rows_tall"]
