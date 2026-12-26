"""REST API connector — fetches data from HTTP endpoints (JSON, Parquet, CSV)."""

from __future__ import annotations

import ast
import json
import textwrap
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, env_name, from_env, fstring, literal


def _headers_literal(value: Any) -> str:
    """The extra headers, given as a mapping or as JSON text, as a Python dict literal."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                value = None
    if not isinstance(value, dict):
        raise ValueError('headers must be a JSON object, such as {"X-Api-Version": "2"}')
    return "{" + ", ".join(f"{literal(k)}: {literal(v)}" for k, v in value.items()) + "}"


@register_connector
class RESTAPIConnector(BaseConnector):
    name = "rest_api"
    display_name = "REST API"
    description = "Fetch data from any REST API endpoint (JSON, Parquet, or CSV)."
    default_schedule = "0 */6 * * *"  # every 6 hours

    params = [
        ParamSpec("url", "API base URL (e.g. https://api.example.com/v1/data)", param_type="url", example="https://api.example.com/v1/data"),
        ParamSpec("method", "HTTP method", required=False, default="GET", param_type="enum", enum_values=["GET", "POST"], example="GET"),
        ParamSpec("headers", "Extra headers as JSON string", required=False, default="{}"),
        ParamSpec("auth_header", "Authorization header value", required=False, secret=True),
        ParamSpec("key_header", "Header the auth_header value is sent in", required=False, default="Authorization",
                  pattern=r"^[A-Za-z0-9-]+$", example="X-Api-Key"),
        ParamSpec("response_format", "Response format: json, parquet, or csv (auto-detected if omitted)", required=False, default="json", param_type="enum", enum_values=["json", "parquet", "csv"], example="json"),
        ParamSpec("json_path", "JSONPath to the data array (e.g. $.data or $.results) — only used for JSON", required=False, default="$", example="$.data"),
        ParamSpec("table_name", "Target table name", required=False, default="api_data", example="api_data"),
        ParamSpec("timeout", "Request timeout in seconds", required=False, param_type="integer", min_value=1, max_value=300, default=30, example="30"),
        ParamSpec("pagination_key", "Key for next-page URL in response (links.next.href for a nested one, header:Link for the Link header)", required=False, example="next"),
        ParamSpec("since_param", "Query param for incremental fetch (e.g. since, updated_after)", required=False, example="since"),
        # --- Polling config (used by APIPollConsumer) ---
        ParamSpec("poll_interval_seconds", "Seconds between scheduled polls", required=False, param_type="integer", min_value=1, default=60, example="60"),
        ParamSpec("watermark_field", "Response field whose max value becomes the next poll watermark (enables incremental mode)", required=False, example="updated_at"),
        ParamSpec("watermark_param", "Query param sent with the watermark value (defaults to watermark_field)", required=False, example="since"),
        ParamSpec("max_pages_per_poll", "Maximum pages to fetch per poll cycle", required=False, param_type="integer", min_value=1, default=10, example="10"),
    ]

    @staticmethod
    def _request_headers(config: dict[str, Any]) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        extra = config.get("headers")
        if extra:
            headers.update(json.loads(extra) if isinstance(extra, str) else extra)
        if config.get("auth_header"):
            headers[config.get("key_header") or "Authorization"] = config["auth_header"]
        return headers

    def inspect(self, config: dict[str, Any]) -> dict:
        """:meth:`test_connection`, with the settings that make this address load.

        ``config`` in the result has the format, the path to the rows and the
        way to the next page; ``partial`` says that there are more rows than
        havn knows how to ask for. A key that is refused as it was pasted is
        tried once more as a bearer token, which is how most services take it.
        """
        from havn.connectors.rest_probe import ProbeError, read

        config = dict(config)
        key = str(config.get("auth_header") or "").strip()
        named = (config.get("key_header") or "Authorization").lower() != "authorization"
        tries = [key] if named or not key or " " in key else [key, f"Bearer {key}"]
        for i, value in enumerate(tries):
            if value:
                config["auth_header"] = value
            try:
                found = read(str(config.get("url") or ""), config.get("method") or "GET", self._request_headers(config))
            except ProbeError as e:
                if e.code == "refused" and i + 1 < len(tries):
                    continue
                return {"success": False, "code": e.code if key or e.code != "refused" else "key_missing", "error": str(e)}
            return {"success": True, "config": {**config, **found.config}, "rows": found.rows, "total": found.total,
                    "partial": found.partial}
        raise AssertionError("every attempt returns")

    def test_connection(self, config: dict[str, Any]) -> dict:
        from urllib.request import Request

        from havn.connectors.web import open_url

        url = config.get("url", "")
        if not url:
            return {"success": False, "error": "URL is required"}

        try:
            headers = self._request_headers(config)
            req = Request(url, method=config.get("method", "GET"), headers=headers)
            with open_url(req, timeout=15) as resp:
                if resp.status < 400:
                    return {"success": True}
                return {"success": False, "error": f"HTTP {resp.status}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        table_name = config.get("table_name", "api_data")
        return [DiscoveredResource(name=table_name, description=config.get("url", ""))]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")
        for t in tables:
            validate_identifier(t, "table name")

        url = config.get("url", "")
        method = config.get("method", "GET")
        headers = _headers_literal(config.get("headers") or "{}")
        response_format = config.get("response_format", "json")
        json_path = config.get("json_path", "$")
        table_name = tables[0] if tables else config.get("table_name", "api_data")
        validate_identifier(table_name, "table name")
        pagination_key = config.get("pagination_key", "")
        since_param = config.get("since_param", "")

        auth = config.get("auth_header", "")
        auth_line = 'auth_header = ""' if env_name(auth) is None else "auth_header = " + from_env(auth, "")

        key_header = config.get("key_header") or "Authorization"

        pagination_block = ""
        if pagination_key:
            pagination_block = f'''
# Pagination support
from urllib.parse import urljoin, urlsplit


def _next_page(page, headers, current):
    """The address of the page after ``current``, or None on the last one."""
    key = {literal(pagination_key)}
    if key == "header:Link":
        found = None
        for part in (headers.get("Link") or "").split(","):
            if 'rel="next"' in part and "<" in part:
                found = part.split("<")[1].split(">")[0]
    elif isinstance(page, dict) and key in page:
        found = page[key]
    else:
        found = page
        for part in key.split("."):
            found = found.get(part) if isinstance(found, dict) else None
    return urljoin(current, found) if found and isinstance(found, str) else None


page_headers, seen_pages = _, {{url}}
next_url = _next_page(data, page_headers, url)
while next_url and next_url not in seen_pages:
    seen_pages.add(next_url)
    # The key belongs to the address it was given for, and goes nowhere else.
    own_host = urlsplit(next_url).netloc == urlsplit(url).netloc
    send = req_headers if own_host else {{k: v for k, v in req_headers.items() if k != key_header}}
    page_data, page_headers = _fetch_with_retry(next_url, {literal(method)}, send)
    page_records = _extract(page_data, json_path)
    if not page_records:
        break
    all_records.extend(page_records)
    next_url = _next_page(page_data, page_headers, next_url)
'''

        # Incremental fetch block
        incremental_block = ""
        incremental_update = ""
        if since_param:
            incremental_block = f'''
# Incremental: append {comment(since_param)}=<last_value> to URL
from havn.engine.cdc import ensure_cdc_table, get_watermark, update_watermark
ensure_cdc_table(db)

_watermark = get_watermark(db, "rest_api", "{target_schema}.{table_name}")
if _watermark:
    _sep = "&" if "?" in url else "?"
    url = {fstring("", "url", "", "_sep", f"{since_param}=", "_watermark")}
    print({fstring(f"Incremental fetch: {since_param}=", "_watermark")})
'''
            incremental_update = f'''
    # Update watermark for next incremental fetch
    from datetime import datetime, timezone
    update_watermark(
        db, "rest_api", "{target_schema}.{table_name}",
        "high_watermark", datetime.now(timezone.utc).isoformat(),
        rows_synced=rows,
    )'''

        # Binary formats (parquet, csv) use a simpler download-and-load pattern
        if response_format in ("parquet", "csv"):
            return self._generate_binary_script(
                url=url,
                method=method,
                headers=headers,
                auth_line=auth_line,
                key_header=key_header,
                response_format=response_format,
                table_name=table_name,
                target_schema=target_schema,
                incremental_block=incremental_block,
                # Written for the inside of an `if`; here it stands on its own.
                incremental_update=textwrap.dedent(incremental_update),
            )

        return f'''\
"""Auto-generated REST API ingest script.

Fetches data from {comment(url)} into {target_schema}.{table_name}.
Includes retry logic with exponential backoff.
"""

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request

from havn.connectors.web import open_url

{auth_line}

url = {literal(url)}
json_path = {literal(json_path)}

req_headers = {{"Content-Type": "application/json"}}
extra_headers = {headers}
if isinstance(extra_headers, str):
    extra_headers = json.loads(extra_headers)
req_headers.update(extra_headers)
key_header = {literal(key_header)}
if auth_header:
    req_headers[key_header] = auth_header


def _fetch_with_retry(fetch_url, method, headers, max_retries=3):
    """Fetch URL with retry on rate-limit (429) and server errors (5xx)."""
    for attempt in range(max_retries + 1):
        try:
            req = Request(fetch_url, method=method, headers=headers)
            with open_url(req, timeout=30) as resp:
                return json.loads(resp.read()), resp.headers
        except HTTPError as e:
            if e.code == 429 or e.code >= 500:
                retry_after = int(e.headers.get("Retry-After", 2 ** attempt))
                print(f"  HTTP {{e.code}}, retrying in {{retry_after}}s... ({{attempt + 1}}/{{max_retries}})")
                time.sleep(retry_after)
            else:
                raise
        except (OSError, TimeoutError) as e:
            if attempt == max_retries:
                raise
            wait = 2 ** attempt
            print(f"  Network error ({{e}}), retrying in {{wait}}s... ({{attempt + 1}}/{{max_retries}})")
            time.sleep(wait)
    raise RuntimeError(f"Failed after {{max_retries}} retries: {{fetch_url}}")


def _extract(obj, path):
    """Simple JSONPath-like extraction for $.key.subkey patterns."""
    if path == "$" or not path:
        return obj if isinstance(obj, list) else [obj]
    parts = path.lstrip("$.").split(".")
    current = obj
    for part in parts:
        if isinstance(current, dict):
            current = current.get(part, [])
        else:
            break
    return current if isinstance(current, list) else [current]

{incremental_block}
print(f"Fetching data from {{url}}...")
data, _ = _fetch_with_retry(url, {literal(method)}, req_headers)

all_records = _extract(data, json_path)
{pagination_block}
print(f"Got {{len(all_records)}} records")

if all_records:
    db.execute("CREATE SCHEMA IF NOT EXISTS {target_schema}")
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(all_records, f)
        tmp_path = f.name

    db.execute(f"""
        CREATE OR REPLACE TABLE {target_schema}.{table_name} AS
        SELECT * FROM read_json('{{tmp_path}}', auto_detect=true)
    """)

    os.unlink(tmp_path)
    rows = db.execute("SELECT COUNT(*) FROM {target_schema}.{table_name}").fetchone()[0]
    print(f"Loaded {{rows}} rows into {target_schema}.{table_name}")
{incremental_update}
else:
    print("No records found")
'''

    def _generate_binary_script(
        self,
        *,
        url: str,
        method: str,
        headers: str,
        auth_line: str,
        key_header: str,
        response_format: str,
        table_name: str,
        target_schema: str,
        incremental_block: str,
        incremental_update: str,
    ) -> str:
        """Generate ingest script for binary response formats (Parquet, CSV)."""
        if response_format == "parquet":
            reader = f"read_parquet('{{tmp_path}}')"
            suffix = ".parquet"
        else:  # csv
            reader = f"read_csv('{{tmp_path}}', auto_detect=true)"
            suffix = ".csv"

        return f'''\
"""Auto-generated REST API ingest script.

Fetches {response_format.upper()} data from {comment(url)} into {target_schema}.{table_name}.
Includes retry logic with exponential backoff.
"""

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request

from havn.connectors.web import open_url

{auth_line}

url = {literal(url)}

req_headers = {{}}
extra_headers = {headers}
if isinstance(extra_headers, str):
    extra_headers = json.loads(extra_headers)
req_headers.update(extra_headers)
key_header = {literal(key_header)}
if auth_header:
    req_headers[key_header] = auth_header


def _download_with_retry(fetch_url, method, headers, max_retries=3):
    """Download binary data with retry on rate-limit (429) and server errors (5xx)."""
    for attempt in range(max_retries + 1):
        try:
            req = Request(fetch_url, method=method, headers=headers)
            with open_url(req, timeout=60) as resp:
                return resp.read()
        except HTTPError as e:
            if e.code == 429 or e.code >= 500:
                retry_after = int(e.headers.get("Retry-After", 2 ** attempt))
                print(f"  HTTP {{e.code}}, retrying in {{retry_after}}s... ({{attempt + 1}}/{{max_retries}})")
                time.sleep(retry_after)
            else:
                raise
        except (OSError, TimeoutError) as e:
            if attempt == max_retries:
                raise
            wait = 2 ** attempt
            print(f"  Network error ({{e}}), retrying in {{wait}}s... ({{attempt + 1}}/{{max_retries}})")
            time.sleep(wait)
    raise RuntimeError(f"Failed after {{max_retries}} retries: {{fetch_url}}")

{incremental_block}
print(f"Fetching {response_format.upper()} data from {{url}}...")
import tempfile

raw_data = _download_with_retry(url, {literal(method)}, req_headers)

with tempfile.NamedTemporaryFile(mode="wb", suffix="{suffix}", delete=False) as f:
    f.write(raw_data)
    tmp_path = f.name

print(f"Downloaded {{len(raw_data)}} bytes")

db.execute("CREATE SCHEMA IF NOT EXISTS {target_schema}")
db.execute(f"""
    CREATE OR REPLACE TABLE {target_schema}.{table_name} AS
    SELECT * FROM {reader}
""")

os.unlink(tmp_path)
rows = db.execute("SELECT COUNT(*) FROM {target_schema}.{table_name}").fetchone()[0]
print(f"Loaded {{rows}} rows into {target_schema}.{table_name}")
{incremental_update}
'''
