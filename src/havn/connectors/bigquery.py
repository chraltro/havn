"""Google BigQuery connector -- syncs tables via google-cloud-bigquery with Arrow transfer."""

from __future__ import annotations

import logging
import re
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    in_schemas,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import from_env, literal, tables_code

logger = logging.getLogger("havn.connectors")


@register_connector
class BigQueryConnector(BaseConnector):
    name = "bigquery"
    display_name = "Google BigQuery"
    description = "Import tables from Google BigQuery."
    default_schedule = "0 6 * * *"
    can_leave_out = True

    keeps_table_names = True

    params = [
        ParamSpec("project", "GCP project ID", example="my-project-123"),
        ParamSpec("dataset", "BigQuery dataset name", example="analytics"),
        ParamSpec("credentials_json", "Service account JSON key (base64-encoded)", secret=True),
        ParamSpec("location", "Dataset location", required=False, default="US", example="EU"),
        ParamSpec("cdc_column", "Column for incremental sync (e.g. updated_at)", required=False, example="updated_at"),
    ]

    def _get_client(self, config: dict[str, Any]) -> Any:
        """Build a BigQuery client from config. Raises ImportError if SDK missing."""
        import base64
        import json

        from google.cloud import bigquery
        from google.oauth2 import service_account

        creds_b64 = config.get("credentials_json", "")
        if not creds_b64:
            raise ValueError("credentials_json is required")

        try:
            creds_json = json.loads(base64.b64decode(creds_b64))
        except Exception:
            # Try as raw JSON (not base64)
            try:
                creds_json = json.loads(creds_b64)
            except Exception:
                raise ValueError(
                    "credentials_json must be a base64-encoded or raw JSON service account key"
                )

        credentials = service_account.Credentials.from_service_account_info(creds_json)
        project = config.get("project", creds_json.get("project_id", ""))
        location = config.get("location", "US")

        return bigquery.Client(
            project=project,
            credentials=credentials,
            location=location,
        )

    def test_connection(self, config: dict[str, Any]) -> dict:
        project = config.get("project", "")
        if not project:
            return {"success": False, "error": "project is required"}

        try:
            client = self._get_client(config)
            query_job = client.query("SELECT 1")
            list(query_job.result())
            client.close()
            return {"success": True}
        except ImportError:
            return {
                "success": False,
                "error": (
                    "google-cloud-bigquery is not installed. Run: "
                    "pip install google-cloud-bigquery google-auth"
                ),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        dataset = config.get("dataset", "")
        if not dataset:
            return []

        try:
            client = self._get_client(config)
            project = config.get("project", "")
            found = [(dataset, t.table_id) for t in client.list_tables(f"{project}.{dataset}")]
            try:
                for other in client.list_datasets():
                    if other.dataset_id != dataset:
                        found += [(other.dataset_id, t.table_id) for t in client.list_tables(f"{project}.{other.dataset_id}")]
            except Exception as e:  # noqa: BLE001 - the key may be for the one dataset only
                logger.info("Could not list the other datasets: %s", e)
            client.close()
            return in_schemas(found, dataset)
        except ImportError:
            return []

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")

        project = config.get("project", "")
        # It stands between backticks in the query. Older projects have a
        # domain in front: example.com:my-project.
        if not re.fullmatch(r"[A-Za-z0-9.:_-]*", project):
            raise ValueError(f"Invalid project: {project!r}")
        dataset = config.get("dataset", "")
        validate_identifier(dataset, "dataset")
        location = config.get("location", "US")

        cdc_column = config.get("cdc_column", "")
        if cdc_column:
            validate_identifier(cdc_column, "cdc_column")

        # Credentials env var
        creds_line = "credentials_b64 = " + from_env(config.get("credentials_json"), "BIGQUERY_CREDENTIALS_JSON")

        return f'''\
"""Auto-generated BigQuery ingest script.

Loads tables from {project}.{dataset} into {target_schema}.* via google-cloud-bigquery.
Data is fetched as Arrow tables for efficient columnar transfer to DuckDB.
"""

import base64
import json
import os

from havn.connectors.loading import quoted, sync_tables

try:
    from google.cloud import bigquery
    from google.oauth2 import service_account
except ImportError:
    raise ImportError(
        "google-cloud-bigquery is required for this connector. "
        "Install it with: pip install google-cloud-bigquery google-auth"
    )

{creds_line}

project = {literal(project)}
location = {literal(location)}


def _get_client():
    """Build BigQuery client from credentials."""
    if not credentials_b64:
        raise ValueError("BigQuery credentials not found in environment")
    try:
        creds_json = json.loads(base64.b64decode(credentials_b64))
    except Exception:
        creds_json = json.loads(credentials_b64)
    credentials = service_account.Credentials.from_service_account_info(creds_json)
    return bigquery.Client(project=project, credentials=credentials, location=location)


def _read(table, where):
    """The rows of a table as an Arrow table."""
    name = table if "." in table else f"{dataset}.{{table}}"
    return bq.query(f"SELECT * FROM {{quoted(f'{project}.{{name}}', '`')}}{{where}}").to_arrow()


# What each table is called here, and in the source
{tables_code(tables)}

bq = _get_client()
try:
    sync_tables(db, tables, "{target_schema}", _read, connector="bigquery_sync", cdc_column="{cdc_column}", quote="`")
finally:
    bq.close()
'''
