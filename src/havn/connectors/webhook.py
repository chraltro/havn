"""Webhook connector — receives data via HTTP POST to a local endpoint."""

from __future__ import annotations

from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)


@register_connector
class WebhookConnector(BaseConnector):
    name = "webhook"
    display_name = "Webhook"
    description = "Receive data via HTTP POST webhook endpoint. havn serve exposes /api/webhook/<name>."
    default_schedule = None  # event-driven, no schedule

    params = [
        ParamSpec("table_name", "Target table name for incoming data", example="webhook_events"),
        ParamSpec("secret", "Shared secret, sent in the header X-Havn-Webhook-Secret", required=False, secret=True),
        ParamSpec("append", "Add to the table (true), or keep only what the latest run brought (false)", required=False, default="true", param_type="boolean", example="true"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        table_name = config.get("table_name", "")
        if not table_name:
            return {"success": False, "error": "table_name is required"}
        return {"success": True}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        table_name = config.get("table_name", "webhook_data")
        return [
            DiscoveredResource(
                name=table_name,
                description="Incoming webhook data",
            )
        ]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")
        table_name = tables[0] if tables else config.get("table_name", "webhook_data")
        validate_identifier(table_name, "table name")
        append = str(config.get("append", "true")).strip().lower() not in ("false", "0", "no")
        return (
            _SCRIPT.replace("__SCHEMA__", target_schema)
            .replace("__TABLE__", table_name)
            .replace("__APPEND__", str(append))
        )


_SCRIPT = '''\
"""Auto-generated webhook ingest script.

What is sent to /api/webhook/__TABLE__ waits in landing.__TABLE___inbox. This
script moves it to __SCHEMA__.__TABLE__, with a column per field: one row for an
object, one for each object in a list.
"""

import json

from havn.connectors.loading import write_rows

APPEND = __APPEND__  # False: keep only what the latest run brought

INBOX = 'landing."__TABLE___inbox"'
TYPES = {"UBIGINT": "BIGINT", "BIGINT": "BIGINT", "DOUBLE": "DOUBLE", "BOOLEAN": "BOOLEAN", "VARCHAR": "VARCHAR"}

db.execute("CREATE SCHEMA IF NOT EXISTS landing")
db.execute(f"""
    CREATE TABLE IF NOT EXISTS {INBOX} (
        id VARCHAR DEFAULT gen_random_uuid()::VARCHAR,
        received_at TIMESTAMP DEFAULT current_timestamp,
        payload JSON
    )
""")

# What arrives while this runs waits for the next run.
db.execute(f"CREATE OR REPLACE TEMP TABLE webhook_waiting AS SELECT * FROM {INBOX}")
db.execute("""
    CREATE OR REPLACE TEMP TABLE webhook_items AS
    SELECT webhook_id, webhook_received_at,
           CASE WHEN json_type(item) = 'OBJECT' THEN item ELSE json_object('value', item) END AS item
    FROM (
        SELECT id AS webhook_id, received_at AS webhook_received_at,
               unnest(CASE WHEN json_type(payload) = 'ARRAY' THEN payload->'$[*]' ELSE [payload] END) AS item
        FROM webhook_waiting
    )
""")
waiting = db.execute("SELECT COUNT(*) FROM webhook_waiting").fetchone()[0]

if waiting == 0:
    print("No new webhook data to process")
else:
    print(f"Processing {waiting} webhook records...")
    found = db.execute("SELECT json_group_structure(item) FROM webhook_items").fetchone()[0]
    # Lists and objects inside a field stay JSON. A field that is always null says nothing yet.
    fields = {
        name: TYPES.get(kind, "JSON") if isinstance(kind, str) else "JSON"
        for name, kind in (json.loads(found) if found else {}).items()
        if kind != "NULL"
    }
    shape = json.dumps(fields, ensure_ascii=False).replace("'", "''")
    rows = write_rows(
        db,
        f"""
            SELECT webhook_id, webhook_received_at{f", unnest(from_json(item, '{shape}'))" if fields else ""}
            FROM webhook_items
        """,
        "__SCHEMA__", "__TABLE__", append=APPEND,
        then=f"DELETE FROM {INBOX} WHERE id IN (SELECT id FROM webhook_waiting)",
    )
    print(f"Loaded {rows} rows into __SCHEMA__.__TABLE__")
'''
