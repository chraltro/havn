"""Shopify connector — syncs e-commerce data (orders, products, customers)."""

from __future__ import annotations

import re
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import from_env, literal, named_resources

SHOPIFY_RESOURCES = [
    ("orders", "/admin/api/2024-01/orders.json", "Orders"),
    ("products", "/admin/api/2024-01/products.json", "Products"),
    ("customers", "/admin/api/2024-01/customers.json", "Customers"),
    ("collections", "/admin/api/2024-01/custom_collections.json", "Collections"),
    ("inventory_items", "/admin/api/2024-01/inventory_items.json", "Inventory items"),
]

_STORE = r"^\s*(https://)?[A-Za-z0-9][A-Za-z0-9-]*(\.myshopify\.com/?)?\s*$"


def _store_name(value: Any) -> str:
    """``my-store`` from any way of writing it; ValueError for another address.

    The access token is sent to this host, so nothing but a name directly
    under myshopify.com will do.
    """
    text = str(value or "").strip().lower()
    match = re.fullmatch(r"(?:https://)?([a-z0-9][a-z0-9-]*)(?:\.myshopify\.com/?)?", text)
    if not match:
        raise ValueError(f"Not a Shopify store: {text!r}. Write the name, such as my-store from my-store.myshopify.com")
    return match.group(1)


@register_connector
class ShopifyConnector(BaseConnector):
    name = "shopify"
    display_name = "Shopify"
    description = "Import e-commerce data from Shopify (orders, products, customers)."
    default_schedule = "0 */6 * * *"

    params = [
        ParamSpec("store", "Shopify store name (e.g. my-store from my-store.myshopify.com)", pattern=_STORE, example="my-store"),
        ParamSpec("access_token", "Shopify Admin API access token", secret=True),
        ParamSpec(
            "resources",
            "Comma-separated resources to sync",
            required=False,
            default="orders,products,customers",
            example="orders,products,customers",
        ),
        ParamSpec("order_status", "Which orders to sync. Shopify gives only the open ones unless told otherwise",
                  required=False, default="open", param_type="enum", enum_values=["open", "closed", "cancelled", "any"]),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        from urllib.request import Request, urlopen

        store = config.get("store", "")
        token = config.get("access_token", "")
        if not store or not token:
            return {"success": False, "error": "store and access_token are required"}

        try:
            url = f"https://{_store_name(store)}.myshopify.com/admin/api/2024-01/shop.json"
            req = Request(url, headers={"X-Shopify-Access-Token": token})
            with urlopen(req, timeout=15) as resp:
                if resp.status < 400:
                    return {"success": True}
                return {"success": False, "error": f"HTTP {resp.status}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        resources_str = config.get("resources", "orders,products,customers")
        selected = [r.strip() for r in resources_str.split(",")]
        return [
            DiscoveredResource(name=f"shopify_{r[0]}", description=r[2])
            for r in SHOPIFY_RESOURCES
            if r[0] in selected
        ]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")

        store = _store_name(config.get("store"))
        token_line = "access_token = " + from_env(config.get("access_token"), "SHOPIFY_ACCESS_TOKEN")

        resources_str = config.get("resources", "orders,products,customers")
        selected = named_resources("shopify_", tables) or [r.strip() for r in resources_str.split(",")]

        order_status = config.get("order_status") or "open"
        if order_status not in ("open", "closed", "cancelled", "any"):
            raise ValueError(f"Unknown order_status {order_status!r}")
        resource_entries = []
        for name, endpoint, _ in SHOPIFY_RESOURCES:
            if name in selected:
                resource_entries.append(f'    "{name}": "{endpoint}",')
        resource_map = "\n".join(resource_entries)

        return f'''\
"""Auto-generated Shopify ingest script.

Syncs Shopify data from {store}.myshopify.com into {target_schema}.shopify_* tables.
"""

import json
import os
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

{token_line}

STORE = {literal(store)}
BASE = f"https://{{STORE}}.myshopify.com"

RESOURCES = {{
{resource_map}
}}

PAGE_DELAY = 0.5  # Shopify rate limit: ~2 requests/second for REST


def _fetch_with_retry(url, headers, max_retries=3):
    """Fetch URL with retry on rate-limit (429) and server errors."""
    for attempt in range(max_retries + 1):
        try:
            req = Request(url, headers=headers)
            resp = urlopen(req, timeout=30)
            return json.loads(resp.read()), resp.headers
        except HTTPError as e:
            if e.code == 429 or e.code >= 500:
                retry_after = float(e.headers.get("Retry-After", 2 ** attempt))
                print(f"  Rate limited ({{e.code}}), retrying in {{retry_after}}s...")
                time.sleep(retry_after)
            else:
                raise
    raise RuntimeError(f"Failed after {{max_retries}} retries: {{url}}")


db.execute("CREATE SCHEMA IF NOT EXISTS {target_schema}")

total_rows = 0
for resource_name, endpoint in RESOURCES.items():
    table = f"{target_schema}.shopify_{{resource_name}}"
    all_records = []
    url = f"{{BASE}}{{endpoint}}?limit=250" + ("&status={order_status}" if resource_name == "orders" else "")

    print(f"Fetching Shopify {{resource_name}}...")
    while url:
        data, resp_headers = _fetch_with_retry(
            url, {{"X-Shopify-Access-Token": access_token}}
        )

        # Shopify returns {{ "orders": [...] }} etc.
        key = resource_name
        if key == "collections":
            key = "custom_collections"
        records = data.get(key, [])
        all_records.extend(records)

        # Link-header pagination
        link_header = resp_headers.get("Link", "")
        url = None
        if 'rel="next"' in link_header:
            for part in link_header.split(","):
                if 'rel="next"' in part:
                    url = part.split("<")[1].split(">")[0]
                    break
        if url:
            time.sleep(PAGE_DELAY)

    if all_records:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(all_records, f)
            tmp_path = f.name

        db.execute(f"""
            CREATE OR REPLACE TABLE {{table}} AS
            SELECT * FROM read_json('{{tmp_path}}', auto_detect=true)
        """)
        os.unlink(tmp_path)

        rows = db.execute(f"SELECT COUNT(*) FROM {{table}}").fetchone()[0]
        total_rows += rows
        print(f"Loaded {{rows}} rows into {{table}}")
    else:
        print(f"No records for {{resource_name}}")

print(f"Loaded {{total_rows}} rows total from Shopify")
'''
