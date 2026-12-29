"""Sample webshop: the orders behind two thirds of the sample company's invoices.

No credentials and no network. The orders come from the same generator as the
sample company's books, so an order carries the number of its invoice, its
lines add up to that invoice, and what the goods cost is what the ledger says.
"""

from __future__ import annotations

from typing import Any

from havn.connectors.demo_accounting import carries_generator, sample_script
from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    register_connector,
)

SHOP_TABLES = {
    "demo_shop_order": [
        ("id", "INTEGER"), ("order_number", "VARCHAR"), ("order_date", "DATE"),
        ("customer_name", "VARCHAR"), ("organization_number", "VARCHAR"), ("invoice_number", "INTEGER"),
        ("amount_excl_vat", "DECIMAL(18,2)"), ("shipping_cost", "DECIMAL(18,2)"),
    ],
    "demo_shop_order_line": [
        ("order_id", "INTEGER"), ("line_number", "INTEGER"), ("product_id", "INTEGER"),
        ("product", "VARCHAR"), ("product_group", "VARCHAR"), ("quantity", "INTEGER"),
        ("list_price", "DECIMAL(18,2)"), ("discount_amount", "DECIMAL(18,2)"),
        ("line_amount", "DECIMAL(18,2)"), ("unit_cost", "DECIMAL(18,2)"), ("campaign", "VARCHAR"),
    ],
    "demo_shop_product": [
        ("id", "INTEGER"), ("name", "VARCHAR"), ("product_group", "VARCHAR"),
        ("list_price", "DECIMAL(18,2)"), ("unit_cost", "DECIMAL(18,2)"),
    ],
}

_DESCRIPTIONS = {
    "demo_shop_order": "About 1 000 invented orders over 24 months, each with the number of its invoice",
    "demo_shop_order_line": "What was ordered: product, quantity, list price, discount and unit cost",
    "demo_shop_product": "The products, with their group and today's prices",
}


@register_connector
class DemoWebshopConnector(BaseConnector):
    name = "demo_webshop"
    display_name = "Sample webshop"
    description = "Invented webshop data for the sample company: orders, order lines and products."
    params = []
    default_schedule = None

    def test_connection(self, config: dict[str, Any]) -> dict:
        return {"success": True}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        from havn.connectors.demo_accounting_data import build_shop

        rows = build_shop()
        return [DiscoveredResource(name=n, schema="landing", description=d, rows=len(rows[n.removeprefix("demo_shop_")]))
                for n, d in _DESCRIPTIONS.items()]

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        return sample_script(self.name, self.display_name, SHOP_TABLES, tables, target_schema)

    def has_own_copy(self, script: str) -> bool:
        return carries_generator(script)
