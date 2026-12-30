"""S3 / GCS connector — imports data from cloud storage buckets."""

from __future__ import annotations

from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, from_env, literal, sql_text
from havn.engine.utils import plain_name


@register_connector
class S3GCSConnector(BaseConnector):
    name = "s3_gcs"
    display_name = "S3 / GCS"
    description = "Import files from Amazon S3 or Google Cloud Storage buckets."
    default_schedule = "0 6 * * *"
    can_leave_out = True

    params = [
        ParamSpec("path", "Bucket path (s3://bucket/prefix or gs://bucket/prefix)", pattern=r"^(s3|gs)://", example="s3://my-bucket/data/"),
        ParamSpec("format", "File format: csv, parquet, json (auto-detected if omitted)", required=False, param_type="enum", enum_values=["csv", "parquet", "json"], example="parquet"),
        ParamSpec("table_name", "Target table name", required=False, example="my_data"),
        ParamSpec("aws_access_key_id", "Access key ID (for gs://, an HMAC key)", required=False, secret=True),
        ParamSpec("aws_secret_access_key", "Secret access key", required=False, secret=True),
        ParamSpec("aws_region", "AWS region", required=False, default="us-east-1", example="eu-west-1"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        import duckdb

        path = config.get("path", "")
        if not path:
            return {"success": False, "error": "path is required"}

        conn = duckdb.connect(":memory:")
        try:
            self._setup_credentials(conn, config)

            # Try to list/read from the path
            fmt = self._detect_format(config)
            reader = self._reader_func(fmt)
            conn.execute(f"SELECT COUNT(*) FROM {reader}('{sql_text(self._files(config))}')")
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}
        finally:
            conn.close()

    def _setup_credentials(self, conn: Any, config: dict[str, Any]) -> None:
        path = config.get("path", "")
        if path.startswith(("s3://", "gs://")):
            conn.execute("INSTALL httpfs; LOAD httpfs;")
            key_id = config.get("aws_access_key_id", "")
            secret_key = config.get("aws_secret_access_key", "")
            region = config.get("aws_region", "us-east-1")
            if key_id:
                conn.execute(f"SET s3_access_key_id = '{sql_text(key_id)}'")
            if secret_key:
                conn.execute(f"SET s3_secret_access_key = '{sql_text(secret_key)}'")
            if region and path.startswith("s3://"):
                conn.execute(f"SET s3_region = '{sql_text(region)}'")

    def _files(self, config: dict[str, Any]) -> str:
        """What to read: the path, or every file of the format in it when it is a folder."""
        path = config.get("path", "")
        last = path.split("://", 1)[-1].partition("/")[2].rsplit("/", 1)[-1]
        if last and ("." in last or "*" in last):
            return path
        ending = {"csv": "*.csv*", "json": "*.json*"}.get(self._detect_format(config), "*.parquet")
        return f"{path.rstrip('/')}/{ending}"

    def _detect_format(self, config: dict[str, Any]) -> str:
        fmt = config.get("format", "")
        if fmt:
            return fmt
        path = config.get("path", "").lower()
        if ".parquet" in path or ".pq" in path:
            return "parquet"
        if ".json" in path or ".jsonl" in path:
            return "json"
        return "csv"

    def _reader_func(self, fmt: str) -> str:
        return {
            "csv": "read_csv",
            "parquet": "read_parquet",
            "json": "read_json",
        }.get(fmt, "read_csv")

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        path = config.get("path", "")
        table_name = config.get("table_name")
        if not table_name:
            # The last part that names something: data/2026/*.parquet gives _2026
            parts = [p.split(".")[0] for p in path.split("://", 1)[-1].split("/")]
            table_name = plain_name(next((p for p in reversed(parts) if p and "*" not in p), "cloud_data"))
        return [DiscoveredResource(name=table_name, description=path)]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")
        for t in tables:
            validate_identifier(t, "table name")

        path = self._files(config)
        fmt = self._detect_format(config)
        load = "write_csv(db, bucket_path" if fmt == "csv" else (
            f"write_rows(db, f\"SELECT * FROM {self._reader_func(fmt)}('{{sql_path}}')\"")
        table_name = tables[0] if tables else "cloud_data"
        region = config.get("aws_region", "us-east-1")

        # Build credential setup
        cred_lines = []
        if path.startswith(("s3://", "gs://")):
            cred_lines.append('db.execute("INSTALL httpfs; LOAD httpfs;")')
            cred_lines.append("key_id = " + from_env(config.get("aws_access_key_id"), "AWS_ACCESS_KEY_ID"))
            cred_lines.append(
                "secret_key = " + from_env(config.get("aws_secret_access_key"), "AWS_SECRET_ACCESS_KEY")
            )

            cred_lines.append('if key_id:')
            cred_lines.append('    key_id = key_id.replace("\'", "\'\'")')
            cred_lines.append('    db.execute(f"SET s3_access_key_id = \'{key_id}\'")')
            cred_lines.append('if secret_key:')
            cred_lines.append('    secret_key = secret_key.replace("\'", "\'\'")')
            cred_lines.append('    db.execute(f"SET s3_secret_access_key = \'{secret_key}\'")')
            if path.startswith("s3://"):
                set_region = f"SET s3_region = '{sql_text(region)}'"
                cred_lines.append(f"db.execute({literal(set_region)})")

        cred_block = "\n".join(cred_lines)

        return f'''\
"""Auto-generated S3/GCS ingest script.

Imports data from {comment(path)} into {target_schema}.{table_name}.
"""

import os

from havn.connectors.loading import write_csv, write_rows

{cred_block}

bucket_path = {literal(path)}
sql_path = bucket_path.replace("'", "''")

print(f"Reading from {{bucket_path}}...")
rows = {load}, "{target_schema}", "{table_name}")
print(f"Loaded {{rows}} rows into {target_schema}.{table_name}")
'''
