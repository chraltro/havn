"""Dashboards: one definition, one store and one way to read what a tile shows.

* :mod:`.store` keeps dashboards in ``_havn.dashboards`` and
  ``_havn.dashboard_widgets``. A widget shows SQL of its own, a saved answer
  of the simple view, or a metric; the last two are references, so the tile
  follows what it refers to.
* :mod:`.forms` says how a widget is drawn and which forms suit its data.
* :mod:`.periods` turns "the last twelve months" into dates.
* :mod:`.queries` runs a widget's own SQL with filters and parameters bound.
* :mod:`.tiles` runs every widget, whatever its source.

The dashboard editor, published links, embeds, scheduled reports and the
simple view all read through :class:`.tiles.DashboardRun`.
"""
