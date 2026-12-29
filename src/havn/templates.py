"""Scaffold templates for `havn init`.

These are large string constants used to create sample projects.
Separated from config.py to keep configuration logic focused.
"""

from __future__ import annotations

import json
from pathlib import Path


# ---------------------------------------------------------------------------
# .sqlfluff: opt-out of the rules that fire on idiomatic havn SQL by default
# ---------------------------------------------------------------------------

SQLFLUFF_TEMPLATE = """\
# havn default sqlfluff config: relaxed rule set tuned to idiomatic
# warehouse SQL. Tighten or relax as your team prefers.

[sqlfluff]
dialect = duckdb
templater = raw
max_line_length = 120

# Rules excluded by default:
#   RF03: flags unqualified column refs in single-table SELECTs; defensible
#          style choice in idiomatic dim/fact SQL. Re-enable for stricter
#          codebases.
#   AM05: implicit join type. False-positives on idiomatic LEFT JOIN.
#   ST06: column ordering in CREATE TABLE; irrelevant here (every model
#          is a SELECT).
#   LT05: line length, already covered by max_line_length above.
exclude_rules = RF03, AM05, ST06, LT05

[sqlfluff:rules:capitalisation.keywords]
capitalisation_policy = upper

[sqlfluff:rules:capitalisation.identifiers]
extended_capitalisation_policy = lower
"""


# ---------------------------------------------------------------------------
# project.yml
# ---------------------------------------------------------------------------

def yaml_dq(value: str) -> str:
    """``value`` escaped for use inside a YAML double-quoted scalar.

    project.yml writes ``name: "{name}"`` so a name like ``yes`` or ``123``
    stays a string; a quote or backslash in the name must not end it early.
    """
    return value.replace("\\", "\\\\").replace('"', '\\"')


PROJECT_YML_TEMPLATE = """\
name: "{name}"
description: "Earthquake analytics pipeline: a havn sample project"
sample: true

database:
  path: warehouse.duckdb
  memory_limit: 75%
  threads: 4

connections: {{}}
  # Example: connect to a PostgreSQL database
  # prod_postgres:
  #   type: postgres
  #   host: localhost
  #   port: 5432
  #   database: production
  #   user: ${{POSTGRES_USER}}
  #   password: ${{POSTGRES_PASSWORD}}

# Each git branch builds into a database of its own, so work that is not
# merged never changes the tables of the main branch.
branches:
  enabled: true

# Pipelines live in orchestration/ as individual YAML job files. Edit them
# in the web UI (Develop -> Orchestration) or directly on disk. The starter
# jobs in this sample project run the earthquake pipeline end-to-end.

# alerts:
#   channels: [slack, webhook]
#   slack_webhook_url: ${{SLACK_WEBHOOK_URL}}
#   webhook_url: ${{ALERT_WEBHOOK_URL}}
#   on_success: false
#   on_failure: true
#   on_assertion_failure: true

lint:
  dialect: duckdb
"""

# What `havn init` writes into the folders that clearing the sample empties.
SAMPLE_FILES = frozenset({
    "ingest/earthquakes.dpnb",
    "transform/bronze/earthquakes.sql",
    "transform/silver/earthquake_events.sql",
    "transform/silver/earthquake_daily.sql",
    "transform/gold/earthquake_summary.sql",
    "transform/gold/top_earthquakes.sql",
    "transform/gold/region_risk.sql",
    "transform/gold/magnitude_frequency.py",
    "export/earthquake_report.py",
    "macros/geo.py",
    "seeds/magnitude_scale.csv",
    "contracts/quality.yml",
    "notebooks/explore.dpnb",
})
# What it writes where a project keeps files of its own from the start.
SAMPLE_JOBS_AND_TESTS = frozenset({
    "orchestration/full-refresh.yml",
    "orchestration/incremental.yml",
    "tests/unit/top_earthquakes.yml",
})
SAMPLE_CLEARED_DIRS = ("ingest", "transform", "export", "macros", "seeds", "contracts", "notebooks")


def files_beside_the_sample(project_dir: Path) -> list[str]:
    """The user's own files in the folders that clearing the sample empties.

    A project that starts as the sample and then gets a data source of its own
    is no longer the sample: clearing it would delete that work with it.
    """
    own: list[str] = []
    for folder in SAMPLE_CLEARED_DIRS:
        root = project_dir / folder
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(project_dir)
            if not path.is_file() or "__pycache__" in rel.parts or path.name in (".gitkeep", ".DS_Store"):
                continue
            if rel.as_posix() not in SAMPLE_FILES:
                own.append(rel.as_posix())
    return own


def name_a_few(files: list[str], shown: int = 3) -> str:
    """`a, b, c and 4 more`, for a message that has to stay one line."""
    head = ", ".join(files[:shown])
    return head if len(files) <= shown else f"{head} and {len(files) - shown} more"


PROJECT_YML_EMPTY_TEMPLATE = """\
name: "{name}"

database:
  path: warehouse.duckdb

connections: {{}}
  # Example: connect to a PostgreSQL database
  # prod_postgres:
  #   type: postgres
  #   host: localhost
  #   port: 5432
  #   database: production
  #   user: ${{POSTGRES_USER}}
  #   password: ${{POSTGRES_PASSWORD}}

# Each git branch builds into a database of its own, so work that is not
# merged never changes the tables of the main branch.
branches:
  enabled: true

# Pipelines live in orchestration/ as individual YAML job files.
# Create them via the web UI (Develop -> Orchestration) or add YAML
# files directly. Each job picks targets from your DAG; schedules can
# be cron expressions (e.g. "0 6 * * *") or intervals (e.g. "every 2 weeks").

lint:
  dialect: duckdb
"""

PROJECT_YML_DUCKLAKE_TEMPLATE = """\
name: "{name}"
description: "A havn sample project (DuckLake backend)"
sample: {sample}

database:
  backend: ducklake
  catalog: .havn/catalog.ducklake
  data_path: .havn/data
  encrypted: false
  memory_limit: 75%
  threads: 4

connections: {{}}

# Pipelines live in orchestration/ as individual YAML job files.

lint:
  dialect: duckdb
"""

# ---------------------------------------------------------------------------
# Ingest notebook: fetches USGS earthquake data, falls back to sample data
# ---------------------------------------------------------------------------

# Build the ingest cell source: this is the core data loading logic
_INGEST_FETCH_SOURCE = """\
import json
from pathlib import Path
from urllib.request import urlopen

FEED_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_month.geojson"

try:
    print("Fetching live earthquake data from USGS...")
    with urlopen(FEED_URL, timeout=15) as resp:
        data = json.loads(resp.read())
    features = data.get("features", [])
    if not features:
        # An empty-but-valid response (the M2.5+ feed can legitimately return
        # zero events) would produce a zero-column table downstream and break
        # the pipeline; fall back to sample data instead.
        raise ValueError("USGS feed returned no earthquakes")
    print(f"Fetched {len(features)} earthquakes (M2.5+, last 30 days)")
except Exception as e:
    print(f"USGS API unavailable ({type(e).__name__}), using sample data...")
    features = [
        {"id":"us7000m1a1","properties":{"mag":7.1,"place":"154km SSW of Kainantu, Papua New Guinea","time":1735776000000,"updated":1735862400000,"felt":120,"tsunami":0,"sig":776,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[146.49,-6.45,90.2]}},
        {"id":"us7000m2b2","properties":{"mag":6.4,"place":"67km SW of Dili, Timor Leste","time":1735862400000,"updated":1735948800000,"felt":30,"tsunami":1,"sig":450,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[125.12,-9.01,35.0]}},
        {"id":"us7000m3c3","properties":{"mag":5.8,"place":"12km SE of Ridgecrest, CA","time":1735948800000,"updated":1736035200000,"felt":892,"tsunami":0,"sig":518,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-117.59,35.55,8.1]}},
        {"id":"us7000m4d4","properties":{"mag":4.9,"place":"88km S of Kainantu, Papua New Guinea","time":1735797600000,"updated":1735884000000,"felt":4,"tsunami":0,"sig":369,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[145.91,-7.08,64.3]}},
        {"id":"us7000m5e5","properties":{"mag":3.1,"place":"9km NNE of Ridgecrest, CA","time":1735808400000,"updated":1735894800000,"felt":210,"tsunami":0,"sig":148,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-117.64,35.7,6.4]}},
        {"id":"us7000m6f6","properties":{"mag":5.2,"place":"34km E of Hualien City, Taiwan","time":1735876800000,"updated":1735963200000,"felt":512,"tsunami":0,"sig":416,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[121.95,23.99,21.7]}},
        {"id":"us7000m7g7","properties":{"mag":4.4,"place":"102km WNW of Iquique, Chile","time":1735902000000,"updated":1735988400000,"felt":12,"tsunami":0,"sig":298,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-71.05,-19.86,38.9]}},
        {"id":"us7000m8h8","properties":{"mag":2.8,"place":"41km N of Anchorage, Alaska","time":1735916400000,"updated":1736002800000,"felt":65,"tsunami":0,"sig":121,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-149.87,61.58,32.4]}},
        {"id":"us7000m9i9","properties":{"mag":6.8,"place":"112km NNE of Neiafu, Tonga","time":1735959600000,"updated":1736046000000,"felt":0,"tsunami":1,"sig":711,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-173.45,-17.72,561.8]}},
        {"id":"us7000mak0","properties":{"mag":3.6,"place":"5km W of Ridgecrest, CA","time":1736017200000,"updated":1736103600000,"felt":340,"tsunami":0,"sig":199,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-117.73,35.62,4.9]}},
        {"id":"us7000mbl1","properties":{"mag":4.7,"place":"58km SW of Dili, Timor Leste","time":1736042400000,"updated":1736128800000,"felt":18,"tsunami":0,"sig":340,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[125.18,-9.05,112.6]}},
        {"id":"us7000mcm2","properties":{"mag":5.5,"place":"71km SSE of Kainantu, Papua New Guinea","time":1736064000000,"updated":1736150400000,"felt":22,"tsunami":0,"sig":465,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[146.12,-6.92,101.5]}},
        {"id":"us7000mdn3","properties":{"mag":3.9,"place":"28km SE of Hualien City, Taiwan","time":1736085600000,"updated":1736172000000,"felt":145,"tsunami":0,"sig":236,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[121.78,23.81,17.2]}},
        {"id":"us7000meo4","properties":{"mag":2.6,"place":"18km E of Anchorage, Alaska","time":1736125200000,"updated":1736211600000,"felt":38,"tsunami":0,"sig":104,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-149.56,61.2,40.8]}},
        {"id":"us7000mfp5","properties":{"mag":4.1,"place":"95km W of Iquique, Chile","time":1736146800000,"updated":1736233200000,"felt":6,"tsunami":0,"sig":259,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-71.03,-20.21,26.3]}},
        {"id":"us7000mgq6","properties":{"mag":6.1,"place":"121km NE of Neiafu, Tonga","time":1736193600000,"updated":1736280000000,"felt":0,"tsunami":0,"sig":572,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-173.12,-17.94,398.4]}},
        {"id":"us7000mhr7","properties":{"mag":4.3,"place":"66km S of Kainantu, Papua New Guinea","time":1736226000000,"updated":1736312400000,"felt":3,"tsunami":0,"sig":284,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[145.98,-6.87,77.9]}},
        {"id":"us7000mis8","properties":{"mag":3.4,"place":"14km NNW of Ridgecrest, CA","time":1736251200000,"updated":1736337600000,"felt":96,"tsunami":0,"sig":178,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-117.72,35.75,7.3]}},
        {"id":"us7000mjt9","properties":{"mag":5.0,"place":"41km ENE of Hualien City, Taiwan","time":1736326800000,"updated":1736413200000,"felt":389,"tsunami":0,"sig":385,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[122.01,24.17,29.5]}},
        {"id":"us7000mku0","properties":{"mag":3.3,"place":"52km NNW of Anchorage, Alaska","time":1736352000000,"updated":1736438400000,"felt":71,"tsunami":0,"sig":168,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-150.21,61.63,55.1]}},
        {"id":"us7000mlv1","properties":{"mag":4.6,"place":"77km SSW of Dili, Timor Leste","time":1736395200000,"updated":1736481600000,"felt":9,"tsunami":0,"sig":326,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[125.24,-9.23,151.0]}},
        {"id":"us7000mmw2","properties":{"mag":5.6,"place":"110km NW of Iquique, Chile","time":1736427600000,"updated":1736514000000,"felt":41,"tsunami":0,"sig":482,"magType":"mww","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-70.91,-19.55,44.2]}},
        {"id":"us7000mnx3","properties":{"mag":4.0,"place":"23km SSW of Hengchun, Taiwan","time":1736474400000,"updated":1736560800000,"felt":58,"tsunami":0,"sig":246,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[120.66,21.83,15.8]}},
        {"id":"us7000moy4","properties":{"mag":4.8,"place":"Kermadec Islands region","time":1736503200000,"updated":1736589600000,"felt":0,"tsunami":0,"sig":354,"magType":"mb","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[-177.43,-29.51,48.0]}},
        {"id":"us7000mpz5","properties":{"mag":3.7,"place":"8km S of Ishinomaki, Japan","time":1736575200000,"updated":1736661600000,"felt":122,"tsunami":0,"sig":211,"magType":"ml","type":"earthquake","status":"reviewed","detail":""},"geometry":{"coordinates":[141.31,38.36,52.6]}},
    ]
    print(f"Loaded {len(features)} sample earthquakes")\
"""

_INGEST_LOAD_SOURCE = """\
import json
import os
import tempfile

# Flatten each GeoJSON feature into one row (no pandas needed: DuckDB reads
# JSON natively, so a default `havn init` project runs with zero extra installs).
rows = [
    {**f["properties"], "id": f["id"],
     "latitude": f["geometry"]["coordinates"][1],
     "longitude": f["geometry"]["coordinates"][0],
     "depth_km": f["geometry"]["coordinates"][2]}
    for f in features
]

# Hand the rows to DuckDB via a temporary JSON file. read_json auto-detects the
# full column set, so `SELECT *` still picks up every field automatically.
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
    json.dump(rows, f)
    tmp_path = f.name

try:
    dest = tmp_path.replace("\\\\", "/").replace("'", "''")
    db.execute("CREATE SCHEMA IF NOT EXISTS landing")
    db.execute(
        "CREATE OR REPLACE TABLE landing.earthquakes AS "
        "SELECT * REPLACE ("
        "  epoch_ms(time::BIGINT) AS time,"
        "  epoch_ms(updated::BIGINT) AS updated"
        f") FROM read_json('{dest}')"
    )
finally:
    os.unlink(tmp_path)

print(f"Loaded {len(rows)} earthquakes into landing.earthquakes")\
"""

SAMPLE_INGEST_NOTEBOOK = json.dumps({
    "title": "Earthquake Ingestion",
    "cells": [
        {
            "id": "cell_1",
            "type": "markdown",
            "source": (
                "# Earthquake Data Ingestion\n\n"
                "Fetches M2.5+ earthquakes from the past 30 days via the "
                "[USGS GeoJSON API](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php).\n\n"
                "If the API is unavailable (offline, firewall, timeout), the notebook "
                "falls back to 25 sample earthquakes so the pipeline always works."
            ),
        },
        {
            "id": "cell_2",
            "type": "code",
            "source": _INGEST_FETCH_SOURCE,
            "outputs": [],
        },
        {
            "id": "cell_3",
            "type": "markdown",
            "source": "## Load into landing table\n\nCreate `landing.earthquakes` and insert the raw data.",
        },
        {
            "id": "cell_4",
            "type": "code",
            "source": _INGEST_LOAD_SOURCE,
            "outputs": [],
        },
        {
            "id": "cell_5",
            "type": "markdown",
            "source": "## Preview\n\nTop 10 earthquakes by magnitude.",
        },
        {
            "id": "cell_6",
            "type": "code",
            "source": 'db.execute("SELECT id, mag AS magnitude, place FROM landing.earthquakes ORDER BY magnitude DESC LIMIT 10")',
            "outputs": [],
        },
    ],
}, indent=2) + "\n"

# ---------------------------------------------------------------------------
# SQL transform models: bronze / silver / gold with assertions & docs
# ---------------------------------------------------------------------------

SAMPLE_BRONZE_SQL = """\
@config materialized=table, schema=bronze
@depends_on landing.earthquakes
@description Cleaned earthquake records with proper types and readable column names
@assert row_count > 0
@assert no_nulls(event_id)

SELECT
    id AS event_id,
    mag AS magnitude,
    -- The USGS feed spells this magType. DuckDB matches unquoted identifiers
    -- case-insensitively, so the lowercase spelling resolves and lints clean.
    magtype AS mag_type,
    place,
    latitude,
    longitude,
    depth_km,
    sig AS significance,
    type AS event_type,
    status,
    time AS event_time,
    updated AS updated_at,
    coalesce(felt, 0) AS felt_reports,
    tsunami = 1 AS tsunami_alert
FROM landing.earthquakes
WHERE mag IS NOT NULL
"""

SAMPLE_SILVER_EVENTS_SQL = """\
@config materialized=table, schema=silver
-- havn:primary_key = event_id
@depends_on bronze.earthquakes
@description Enriched earthquake events with magnitude class, region, and depth classification
@assert row_count > 0
@assert unique(event_id)
@assert accepted_values(magnitude_class, ['Minor', 'Light', 'Moderate', 'Strong', 'Major', 'Great'])
@assert accepted_values(depth_class, ['Shallow', 'Intermediate', 'Deep'])

SELECT
    event_id,
    event_time,
    magnitude,
    mag_type,
    place,
    latitude,
    longitude,
    depth_km,
    felt_reports,
    tsunami_alert,
    significance,
    cast(event_time AS DATE) AS event_date,
    classify_magnitude(magnitude) AS magnitude_class,  -- Python macro (see macros/geo.py)
    CASE
        WHEN place LIKE '% of %'
            THEN trim(split_part(place, ' of ', 2))
        ELSE place
    END AS region,
    CASE
        WHEN depth_km < 70 THEN 'Shallow'
        WHEN depth_km < 300 THEN 'Intermediate'
        ELSE 'Deep'
    END AS depth_class,
    hour(event_time) AS event_hour
FROM bronze.earthquakes
"""

SAMPLE_SILVER_DAILY_SQL = """\
@config materialized=table, schema=silver
@depends_on silver.earthquake_events
@description Daily earthquake aggregates for dashboard and trend analysis
@assert row_count > 0
@assert unique(event_date)
@assert total_events > 0

SELECT
    event_date,
    count(*) AS total_events,
    round(avg(magnitude), 2) AS avg_magnitude,
    max(magnitude) AS max_magnitude,
    round(avg(depth_km), 1) AS avg_depth_km,
    sum(
        CASE
            WHEN
                magnitude_class IN (
                    'Strong', 'Major', 'Great'
                )
                THEN 1
            ELSE 0
        END
    ) AS significant_count,
    sum(
        CASE WHEN tsunami_alert THEN 1 ELSE 0 END
    ) AS tsunami_alerts,
    sum(felt_reports) AS total_felt_reports,
    arg_max(place, magnitude) AS strongest_location
FROM silver.earthquake_events
GROUP BY event_date
ORDER BY event_date DESC
"""

SAMPLE_GOLD_SUMMARY_SQL = """\
@config materialized=table, schema=gold
@depends_on silver.earthquake_events, silver.earthquake_daily
@description Daily earthquake dashboard with magnitude class breakdown
@col event_date: Calendar date
@col total_events: Number of earthquakes recorded
@col significant_count: Events with magnitude >= 6.0 (Strong, Major, Great)
@assert row_count > 0
@assert unique(event_date)

SELECT
    d.event_date,
    d.total_events,
    d.avg_magnitude,
    d.max_magnitude,
    d.avg_depth_km,
    d.significant_count,
    d.tsunami_alerts,
    d.total_felt_reports,
    d.strongest_location,
    sum(CASE
        WHEN e.magnitude_class = 'Minor' THEN 1
        ELSE 0
    END) AS minor_count,
    sum(CASE
        WHEN e.magnitude_class = 'Light' THEN 1
        ELSE 0
    END) AS light_count,
    sum(CASE
        WHEN e.magnitude_class = 'Moderate' THEN 1
        ELSE 0
    END) AS moderate_count,
    sum(CASE
        WHEN e.magnitude_class = 'Strong' THEN 1
        ELSE 0
    END) AS strong_count,
    sum(CASE
        WHEN e.magnitude_class = 'Major' THEN 1
        ELSE 0
    END) AS major_count,
    sum(CASE
        WHEN e.magnitude_class = 'Great' THEN 1
        ELSE 0
    END) AS great_count
FROM silver.earthquake_daily AS d
INNER JOIN silver.earthquake_events AS e
    ON d.event_date = e.event_date
GROUP BY ALL
ORDER BY d.event_date DESC
"""

SAMPLE_GOLD_TOP_SQL = """\
@config materialized=table, schema=gold
@depends_on silver.earthquake_events
@description Significant earthquakes (M4.5+) ranked by magnitude
@col event_id: USGS earthquake identifier
@col magnitude: Richter scale magnitude
@col magnitude_class: Human-readable severity (Moderate/Strong/Major/Great)
@assert row_count > 0
@assert no_nulls(event_id)

SELECT
    event_id,
    event_time,
    magnitude,
    magnitude_class,
    place,
    region,
    latitude,
    longitude,
    depth_km,
    depth_class,
    felt_reports,
    tsunami_alert,
    significance
FROM silver.earthquake_events
WHERE magnitude >= 4.5
ORDER BY magnitude DESC, event_time DESC
"""

SAMPLE_GOLD_REGIONS_SQL = """\
@config materialized=table, schema=gold
@depends_on silver.earthquake_events
@description Regional seismic activity summary for risk assessment
@col region: Geographic region extracted from USGS place description
@col significant_events: Events with magnitude >= 5.0
@col avg_distance_to_ring_of_fire_km: Average distance from the Pacific Ring of Fire (Tokyo reference point)
@assert row_count > 0

SELECT
    region,
    count(*) AS total_events,
    round(avg(magnitude), 2) AS avg_magnitude,
    max(magnitude) AS max_magnitude,
    round(avg(depth_km), 1) AS avg_depth_km,
    sum(CASE
        WHEN magnitude >= 5.0 THEN 1 ELSE 0
    END) AS significant_events,
    sum(CASE
        WHEN tsunami_alert THEN 1 ELSE 0
    END) AS tsunami_alerts,
    min(event_date) AS first_event,
    max(event_date) AS last_event,
    round(avg(haversine_km(latitude, longitude, 35.68, 139.69)), 0)  -- Python macro: distance to Tokyo
        AS avg_distance_to_ring_of_fire_km
FROM silver.earthquake_events
GROUP BY region
HAVING count(*) >= 2
ORDER BY total_events DESC
"""

# ---------------------------------------------------------------------------
# Python model -- a DAG node built by a function instead of a query
# ---------------------------------------------------------------------------

SAMPLE_GOLD_MAGNITUDE_PY = '''\
"""Gutenberg-Richter magnitude-frequency table, built in Python.

For each half-magnitude bin: how many events were at least that strong, and
the b-value (Aki's maximum-likelihood estimate) of the events at or above it.
A loop over sorted magnitudes is easier to read as code than as SQL, which is
what a Python model is for. ref() returns a DuckDB relation and makes the
model a dependency; whatever the function returns (a relation, a DataFrame
or a pyarrow Table) is materialized like any other model.
"""
import math

import pyarrow as pa

from havn import model

BIN = 0.5


@model(
    materialized="table",
    tags=["seismology"],
    assertions=["row_count > 0", "unique(min_magnitude)"],
    columns={
        "min_magnitude": "Lower edge of the magnitude bin",
        "events_at_or_above": "Events with magnitude >= min_magnitude (the cumulative count N)",
        "log10_n": "log10(N): a straight line on a Gutenberg-Richter plot",
        "b_value": "Aki maximum-likelihood b-value for the events at or above the bin",
    },
)
def magnitude_frequency(ref):
    events = ref("silver.earthquake_events").filter("magnitude IS NOT NULL")
    mags = sorted(m for (m,) in events.project("CAST(magnitude AS DOUBLE)").fetchall())

    rows = []
    for edge in sorted({math.floor(m / BIN) * BIN for m in mags}):
        above = [m for m in mags if m >= edge]
        n = len(above)
        # b = log10(e) / (mean(M) - (Mc - bin/2)); undefined for one event.
        spread = sum(above) / n - (edge - BIN / 2)
        b_value = math.log10(math.e) / spread if n > 1 and spread > 0 else None
        rows.append({
            "min_magnitude": edge,
            "events_at_or_above": n,
            "log10_n": round(math.log10(n), 3),
            "b_value": round(b_value, 3) if b_value is not None else None,
        })
    return pa.Table.from_pylist(rows)
'''

# ---------------------------------------------------------------------------
# Python SQL macro: reusable functions callable directly in SQL
# ---------------------------------------------------------------------------

SAMPLE_MACRO_GEO = '''\
"""Geospatial and seismology helpers -- callable directly in SQL.

Scalar macros return a single value per row:
    SELECT classify_magnitude(6.5)            -- returns \'Strong\'
    SELECT haversine_km(35.6, -117.6, 0, 0)   -- returns distance in km

Table macros return multiple rows and are called with FROM:
    SELECT * FROM magnitude_scale(\'Moderate\')  -- returns scale rows
"""

import math

from havn import macro, table_macro


@macro
def classify_magnitude(mag: float) -> str:
    """Classify earthquake magnitude on the standard seismological scale."""
    if mag is None:
        return "Unknown"
    if mag >= 8.0:
        return "Great"
    if mag >= 7.0:
        return "Major"
    if mag >= 6.0:
        return "Strong"
    if mag >= 5.0:
        return "Moderate"
    if mag >= 4.0:
        return "Light"
    return "Minor"


@macro
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometers."""
    R = 6371.0  # Earth radius in km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# Table macros return rows and are called with FROM in SQL.
# Each dict in the returned list is one row; keys are column names.
# schema= declares the column types so DuckDB knows the output shape.
@table_macro(schema={"class": "VARCHAR", "min_mag": "DOUBLE", "max_mag": "DOUBLE"})
def magnitude_scale(filter_class: str) -> list:
    """Return magnitude scale rows, optionally filtered by class name.

    Usage in SQL:
        SELECT * FROM magnitude_scale(\'all\')
        SELECT * FROM magnitude_scale(\'Strong\')
    """
    rows = [
        {"class": "Minor",    "min_mag": 2.5, "max_mag": 3.9},
        {"class": "Light",    "min_mag": 4.0, "max_mag": 4.9},
        {"class": "Moderate", "min_mag": 5.0, "max_mag": 5.9},
        {"class": "Strong",   "min_mag": 6.0, "max_mag": 6.9},
        {"class": "Major",    "min_mag": 7.0, "max_mag": 7.9},
        {"class": "Great",    "min_mag": 8.0, "max_mag": 9.9},
    ]
    if filter_class and filter_class != "all":
        rows = [r for r in rows if r["class"] == filter_class]
    return rows
'''

# ---------------------------------------------------------------------------
# Export script
# ---------------------------------------------------------------------------

SAMPLE_EXPORT_SCRIPT = '''\
"""Export earthquake analytics to CSV files."""

from pathlib import Path

output_dir = Path(__file__).parent.parent / "output"
output_dir.mkdir(exist_ok=True)

tables = [
    ("gold.earthquake_summary", "earthquake_summary.csv"),
    ("gold.top_earthquakes", "top_earthquakes.csv"),
    ("gold.region_risk", "region_risk.csv"),
]

for table, filename in tables:
    dest = str(output_dir / filename).replace("'", "''")
    db.execute(f"COPY {table} TO '{dest}' (HEADER, DELIMITER ',')")
    rows = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"Exported {rows} rows to output/{filename}")
'''

# ---------------------------------------------------------------------------
# Seed data: magnitude scale lookup table
# ---------------------------------------------------------------------------

SAMPLE_SEED_CSV = """\
class,min_magnitude,max_magnitude,description,risk_level,typical_effects
Minor,2.5,3.9,Minor earthquake,low,Often felt; rarely causes damage
Light,4.0,4.9,Light earthquake,low,Noticeable shaking of indoor objects
Moderate,5.0,5.9,Moderate earthquake,medium,Can damage poorly constructed buildings
Strong,6.0,6.9,Strong earthquake,high,Destructive in populated areas up to 160km
Major,7.0,7.9,Major earthquake,critical,Serious damage over large areas
Great,8.0,10.0,Great earthquake,critical,Can totally destroy communities near epicenter
"""

# ---------------------------------------------------------------------------
# Contracts: data quality rules
# ---------------------------------------------------------------------------

SAMPLE_FULL_REFRESH_JOB = """\
name: full-refresh
description: Full pipeline that rebuilds every gold model and exports the results
targets:
  - gold.*
  - export/earthquake_report.py
resolve: upstream
tags:
  - daily
enabled: true
retry: 1
retry_delay: 30
timeout_minutes: 60
# Uncomment to run automatically:
# schedules:
#   - "0 6 * * *"          # every day at 6:00 AM
#   - "every 1 day"        # or an interval, whichever you prefer
# timezone: Europe/Oslo    # evaluate the cron in this zone (default: server local time)
# overlap: skip            # still running at the next fire: skip it, or queue one run
"""

SAMPLE_INCREMENTAL_JOB = """\
name: incremental
description: Quick refresh that rebuilds only the changed gold models and their upstream
targets:
  - gold.*
resolve: upstream
tags:
  - hourly
enabled: true
retry: 0
timeout_minutes: 30
full_refresh: false        # skip models whose SQL and upstream are unchanged
# schedules:
#   - "0 * * * *"          # every hour on the hour
"""

SAMPLE_CONTRACTS_YML = """\
contracts:
  - name: pipeline_produces_data
    description: "The pipeline must produce earthquake summary data"
    model: gold.earthquake_summary
    severity: error
    assertions:
      - row_count > 0
      - no_nulls(event_date)
      - unique(event_date)

  - name: significant_earthquakes_valid
    description: "Top earthquakes table must contain only M4.5+ events"
    model: gold.top_earthquakes
    severity: warn
    assertions:
      - row_count > 0
      - no_nulls(event_id)
      - unique(event_id)

  - name: regions_have_data
    description: "Region risk table must have aggregated data"
    model: gold.region_risk
    severity: warn
    assertions:
      - row_count > 0
      - no_nulls(region)
"""

# ---------------------------------------------------------------------------
# Unit test: fixed input rows in, expected rows out, no warehouse involved
# ---------------------------------------------------------------------------

SAMPLE_UNIT_TEST_YML = """\
# Unit tests run the model against these rows on a throwaway in-memory
# database: no warehouse, no ingest, no network. Run them with `havn test`.
# Docs: https://chraltro.github.io/havn/docs/unit-tests/
model: gold.top_earthquakes

tests:
  - name: keeps only magnitude 4.5 and above
    description: The M4.5 cutoff is the whole point of this model.
    given:
      # Every upstream the model reads must be mocked. Declaring column types
      # is optional but recommended: it pins the fixture to the real shape.
      silver.earthquake_events:
        columns:
          event_id: VARCHAR
          event_time: TIMESTAMP
          magnitude: DOUBLE
          magnitude_class: VARCHAR
          place: VARCHAR
          region: VARCHAR
          latitude: DOUBLE
          longitude: DOUBLE
          depth_km: DOUBLE
          depth_class: VARCHAR
          felt_reports: BIGINT
          tsunami_alert: BOOLEAN
          significance: BIGINT
        format: csv
        csv: |
          event_id,event_time,magnitude,magnitude_class,place,region,latitude,longitude,depth_km,depth_class,felt_reports,tsunami_alert,significance
          us1000,2026-01-02 03:04:05,5.2,Moderate,10km N of Reykjavik,Reykjavik,64.1,-21.9,10.0,Shallow,12,false,420
          us2000,2026-01-02 06:07:08,2.1,Minor,5km S of Bergen,Bergen,60.4,5.3,8.0,Shallow,0,false,60
    expect:
      # Row order is not compared unless you set `ordered: true`.
      format: csv
      csv: |
        event_id,event_time,magnitude,magnitude_class,place,region,latitude,longitude,depth_km,depth_class,felt_reports,tsunami_alert,significance
        us1000,2026-01-02 03:04:05,5.2,Moderate,10km N of Reykjavik,Reykjavik,64.1,-21.9,10.0,Shallow,12,false,420
"""

# ---------------------------------------------------------------------------
# Interactive notebook: explore the data after a pipeline run
# ---------------------------------------------------------------------------

SAMPLE_EXPLORE_NOTEBOOK = json.dumps({
    "title": "Earthquake Explorer",
    "cells": [
        {
            "id": "cell_1",
            "type": "markdown",
            "source": (
                "# Earthquake Explorer\n\n"
                "Interactive analysis of earthquake data. "
                "Run `havn jobs run full-refresh` first to populate the warehouse."
            ),
        },
        {
            "id": "cell_2",
            "type": "sql",
            "source": (
                "-- Overview: date range, event count, magnitude stats\n"
                "SELECT\n"
                "    count(*) AS total_events,\n"
                "    min(event_date) AS earliest,\n"
                "    max(event_date) AS latest,\n"
                "    round(avg(magnitude), 2) AS avg_magnitude,\n"
                "    max(magnitude) AS max_magnitude\n"
                "FROM silver.earthquake_events"
            ),
            "outputs": [],
        },
        {
            "id": "cell_3",
            "type": "sql",
            "source": (
                "-- Strongest earthquakes\n"
                "SELECT magnitude, magnitude_class, place, event_time, depth_class\n"
                "FROM silver.earthquake_events\n"
                "ORDER BY magnitude DESC\n"
                "LIMIT 10"
            ),
            "outputs": [],
        },
        {
            "id": "cell_4",
            "type": "sql",
            "source": (
                "-- Events by magnitude class\n"
                "SELECT\n"
                "    magnitude_class,\n"
                "    count(*) AS events,\n"
                "    round(avg(depth_km), 1) AS avg_depth_km,\n"
                "    sum(CASE WHEN tsunami_alert THEN 1 ELSE 0 END) AS tsunami_alerts\n"
                "FROM silver.earthquake_events\n"
                "GROUP BY magnitude_class\n"
                "ORDER BY min(magnitude) DESC"
            ),
            "outputs": [],
        },
        {
            "id": "cell_5",
            "type": "sql",
            "source": (
                "-- Most active regions (with distance from Ring of Fire)\n"
                "SELECT region, total_events, max_magnitude, avg_magnitude,\n"
                "       avg_distance_to_ring_of_fire_km\n"
                "FROM gold.region_risk\n"
                "ORDER BY total_events DESC\n"
                "LIMIT 10"
            ),
            "outputs": [],
        },
        {
            "id": "cell_6",
            "type": "sql",
            "source": (
                "-- Python macros in action: call classify_magnitude() and haversine_km() directly in SQL\n"
                "-- These are plain Python functions from macros/geo.py, auto-registered as DuckDB UDFs\n"
                "SELECT\n"
                "    classify_magnitude(7.5) AS major_class,\n"
                "    classify_magnitude(3.2) AS minor_class,\n"
                "    round(haversine_km(35.68, 139.69, 37.77, -122.42), 0) AS tokyo_to_sf_km"
            ),
            "outputs": [],
        },
        {
            "id": "cell_7",
            "type": "markdown",
            "source": (
                "## Next steps\n\n"
                "- Add new SQL models in `transform/` to explore different angles\n"
                "- Create Python macros in `macros/` for reusable SQL functions\n"
                "- Run `havn jobs run incremental` for a fast re-run (only changed models)\n"
                "- Run `havn diff` to see what changed in the data\n"
                "- Use `havn query \"SELECT ...\"` for quick ad-hoc queries\n"
                "- Run `havn contracts` to validate data quality rules"
            ),
        },
    ],
}, indent=2) + "\n"

# ---------------------------------------------------------------------------
# CLAUDE.md: agent instructions
# ---------------------------------------------------------------------------

CURSORRULES_TEMPLATE = """\
You are working on a havn data platform project. havn uses DuckDB + plain SQL transforms + Python ingest/export. All data in a single warehouse.duckdb file.

# SQL models go in transform/ with @decorator config:
# @config materialized=table, schema=silver
# @depends_on bronze.customers
# Folder name = default schema. No Jinja: plain SQL only.
# Materializations: view (default), table, incremental, ephemeral, snapshot.
# Incremental: @config materialized=incremental, schema=silver, unique_key=id, incremental_strategy=delete+insert
# Strategies: delete+insert (default), merge, append, microbatch. A table is rebuilt in full
# and ignores incremental_strategy; unique_key does not change how it is built. havn diff matches rows
# of a SQL model with a `-- havn:primary_key = col` comment.

# Python SQL macros go in macros/ with @macro decorator:
# from havn import macro
# @macro
# def my_func(x: str) -> int: ...
# Then call directly in SQL: SELECT my_func(col) FROM table

# Python scripts go in ingest/ or export/:
# A DuckDB connection is available as `db`: just write top-level code.
# Legacy `def run(db)` scripts are also supported.

# Key commands:
# havn transform        build SQL models (incremental change detection)
# havn run <script>     run an ingest or export script
# havn jobs run <name>  run a job from orchestration/ (full-refresh or incremental)
# havn seed             load seeds/*.csv (not part of the starter jobs)
# havn query "<sql>"    run ad-hoc SQL queries
# havn macros           list Python SQL macros
# havn tables           list warehouse tables
# havn diff             diff changed models
# havn lint             lint SQL (SQLFluff, DuckDB dialect)
# havn serve            start web UI on :3000

# Code patterns:
# - from __future__ import annotations in all Python files
# - DuckDB connections: always try/finally with conn.close()
# - Tests: pytest tests/ (real temp DuckDB, no mocks)

# Don't:
# - Add Jinja/templating to SQL: use Python macros for reusable logic
# - Mock DuckDB in tests
# - Modify _havn schema from user-facing code
"""

COPILOT_INSTRUCTIONS_TEMPLATE = """\
## havn: Self-Hosted Data Platform

havn uses DuckDB + plain SQL transforms + Python ingest/export. All data in a single `warehouse.duckdb` file. Data in safe waters.

### SQL models go in `transform/` with @decorator config:

```sql
@config materialized=table, schema=silver
@depends_on bronze.customers
SELECT * FROM bronze.customers WHERE active = true
```

Folder name = default schema. No Jinja: plain SQL only. Use Python macros for reusable logic.

### Materializations and incremental models:

`view` (default), `table`, `incremental`, `ephemeral` and `snapshot`. A `table` is rebuilt in full on every change and ignores `incremental_strategy`; `unique_key` does not change how it is built. `havn diff` matches the rows of a SQL model with a `-- havn:primary_key = col` comment. Strategies for `incremental`: `delete+insert` (default), `merge`, `append`, `microbatch`.

```sql
@config materialized=incremental, schema=silver, unique_key=id, incremental_strategy=delete+insert
```

### Python SQL macros go in `macros/` with `@macro` decorator:
```python
from havn import macro

@macro
def my_func(x: str) -> str:
    return x.upper()
```
Then call directly in SQL: `SELECT my_func(col) FROM table`

### Python scripts go in `ingest/` or `export/`:

```python
# A DuckDB connection is available as `db`: just write top-level code
db.execute("CREATE OR REPLACE TABLE landing.x AS SELECT * FROM ...")
```

### Key commands: `havn transform`, `havn run <script>`, `havn jobs run <name>` (jobs live in `orchestration/`), `havn seed`, `havn query "<sql>"`, `havn macros`, `havn diff`, `havn lint`, `havn tables`, `havn serve`

### Code patterns:
- `from __future__ import annotations` in all Python files
- DuckDB connections: always `try/finally` with `conn.close()`
- Tests: `pytest tests/` (real temp DuckDB, no mocks)

### Don't:
- Add Jinja/templating to SQL: use Python macros instead
- Mock DuckDB in tests
- Modify `_havn` schema from user-facing code
"""

CLAUDE_MD_TEMPLATE = """\
# CLAUDE.md: Agent Instructions for {name}

This is a havn data platform project. havn uses DuckDB for analytics, plain SQL for transforms, and Python for ingest/export.

## Commands

```bash
havn transform              # build SQL models in dependency order
havn transform --force      # force rebuild all
havn run ingest/script.py   # run a single script
havn jobs run full-refresh  # run a job: ingest, gold models and their upstream, export
havn jobs run incremental   # quick refresh (skips models whose SQL and upstream are unchanged)
havn seed                   # load CSV files from seeds/ into DuckDB (not part of the jobs)
havn query "SELECT 1"       # ad-hoc SQL query
havn tables                 # list warehouse objects
havn macros                 # list Python SQL macros (UDFs)
havn lint                   # lint SQL (SQLFluff, DuckDB dialect)
havn lint --fix             # auto-fix lint violations
havn diff                   # diff changed models + downstream
havn diff gold.orders       # diff a single model
havn serve                  # start web UI on :3000
havn history                # show run log
havn contracts              # evaluate data quality contracts
havn test                   # run model unit tests (tests/unit/*.yml)
havn snapshot create "name" # create warehouse snapshot
havn validate               # check project structure and DAG
havn context                # generate AI-friendly project summary
havn ci generate            # generate GitHub Actions workflow
havn env list               # show available environments
```

## Project Layout

```
ingest/           Python scripts / .dpnb notebooks that load data into DuckDB
transform/
  bronze/         Light cleanup SQL (views/tables)
  silver/         Business logic, joins, enrichment
  gold/           Consumption-ready models
export/           Python scripts that export data out
macros/           Python SQL macros: functions callable directly in SQL queries
seeds/            CSV reference data (loaded with havn seed)
contracts/        YAML data quality rules (evaluated with havn contracts)
tests/unit/       Model unit tests: fixture rows in, expected rows out (havn test)
notebooks/        Interactive .dpnb notebooks for exploration
orchestration/    Job files: targets and schedules (havn jobs run NAME)
project.yml       Connections, alerts, scheduler and other settings
.env              Secrets (never committed)
warehouse.duckdb  The database (single file)
```

## SQL Model Convention

```sql
@config materialized=table, schema=silver
@depends_on bronze.customers, bronze.orders
@description Customer order summary with aggregates
@col customer_id: Unique customer identifier
@col order_count: Total orders including cancelled
@assert row_count > 0
@assert unique(customer_id)
@assert no_nulls(customer_id)

SELECT c.customer_id, c.name, COUNT(o.order_id) AS order_count
FROM bronze.customers c
LEFT JOIN bronze.orders o ON c.customer_id = o.customer_id
GROUP BY 1, 2
```

- `@config` sets materialization (`view`, `table`, `incremental`, `ephemeral`, `snapshot`) and schema
- `@depends_on` declares upstream dependencies for DAG ordering
- `@description` documents what the model does
- `@col name: desc` documents individual columns
- `@assert` defines data quality checks (row_count, unique, no_nulls, accepted_values)
- Folder name = default schema (e.g., transform/bronze/ -> schema=bronze)
- No Jinja, no templating: plain SQL only (use Python macros for reusable logic)

### Incremental Models

For models that should only process new or changed rows:
```sql
@config materialized=incremental, schema=silver, unique_key=event_id, incremental_strategy=delete+insert
```

Strategies: `delete+insert` (default), `merge` (upsert), `append`, `microbatch`.
`partition_by` is a separate key, not a strategy. A `table` model is rebuilt in
full whenever its SQL or an upstream changes and ignores `incremental_strategy`;
`unique_key` does not change how it is built. `havn diff` matches the rows of a SQL model
with a `-- havn:primary_key = col` comment. The sample models are all tables.

## Python SQL Macros

Python functions in `macros/` are auto-registered as DuckDB UDFs, callable directly in SQL:

```python
# macros/geo.py
from havn import macro

@macro
def classify_magnitude(mag: float) -> str:
    if mag >= 8.0: return "Great"
    if mag >= 7.0: return "Major"
    ...
```
```sql
-- Use in any SQL model:
SELECT event_id, classify_magnitude(magnitude) AS magnitude_class FROM bronze.earthquakes
```

- `@macro` decorator marks functions for registration
- Type hints map to DuckDB types (str->VARCHAR, int->INTEGER, float->DOUBLE)
- Run `havn macros` to list all available macros

## Python Script Convention

```python
# A DuckDB connection is available as `db`: just write top-level code
db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute("CREATE OR REPLACE TABLE landing.data AS SELECT * FROM ...")
```

- Scripts run as top-level code with `db` (DuckDB connection) pre-injected
- Legacy `def run(db)` scripts are still supported (backward compatible)
- `.dpnb` notebooks can also be used as ingest/export steps
- Scripts prefixed with `_` are skipped

### Python Dependencies

Ingest/export scripts and notebook cells run inside havn's own Python
environment, so any third-party library you import must be installed there.
DuckDB can read CSV, JSON, and Parquet natively, so you often need nothing
extra, but to use a library like pandas:

```bash
# If havn was installed with uv (uv tool install havn):
uv tool install havn --with pandas        # re-run with more --with flags to add more

# If havn was installed with pipx:
pipx inject havn pandas

# If havn is installed in a regular venv / via pip:
pip install pandas
```

If a script or notebook hits `ModuleNotFoundError`, havn appends a hint
showing the exact command for your install method.

## Data Quality

**Inline assertions** (in SQL models):
```sql
@assert row_count > 0
@assert unique(order_id)
@assert no_nulls(customer_id)
@assert accepted_values(status, ['pending', 'shipped', 'delivered'])
```

**Contracts** (in contracts/*.yml):
```yaml
contracts:
  - name: orders_valid
    model: gold.orders
    severity: error
    assertions:
      - row_count > 0
      - unique(order_id)
```

## Schemas

- `landing`: raw data from ingest scripts
- `bronze`: cleaned, deduplicated
- `silver`: business logic, joins
- `gold`: consumption-ready
- `seeds`: reference data from CSV files
- `_havn`: metadata (do not modify directly)

## Things You Can Ask Your AI Assistant

**Adding data:**
- "Load CSV files from data/customers.csv into the warehouse"
- "Create an ingest script that pulls data from our Postgres database"
- "Add a new data source for our Stripe payments API"

**Transforming data:**
- "Create a silver model that joins customers with their orders"
- "Add a gold table that shows monthly revenue by product category"
- "Create a Python macro to mask email addresses, then use it in a gold model"

**Data quality:**
- "Add assertions to check that order amounts are positive"
- "Create a contract that validates customer data completeness"
- "Set up a masking policy to redact PII columns for non-admin users"

**Querying & exploring:**
- "Show me the top 10 customers by order count"
- "What tables are in the warehouse and what columns do they have?"
- "Run a diff to see what changed since the last transform"

**Operations:**
- "Run the full pipeline and show me what happened"
- "Run the incremental job to rebuild only what changed"
- "Add a daily schedule to the full-refresh job"
- "Create a snapshot before I make changes"
- "Generate a CI workflow for GitHub Actions"

**Tip:** Run `havn context` to generate a summary of your project that you can
paste into any AI chat (ChatGPT, Claude, etc.) for instant context.
"""
