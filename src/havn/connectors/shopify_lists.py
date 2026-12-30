"""What a store has in Shopify's REST Admin API, and how it is read."""

from __future__ import annotations

import re
import time
from typing import Any

from havn.connectors.service_lists import ServiceList, ask, by_name, load_lists

# Shopify answers with its oldest supported version when a request names one that is retired.
API = "/admin/api/2024-01"
PAGE_DELAY = 0.5  # seconds: the REST API takes about two requests a second

_ORDERS, _GOODS = ("Ordrer", "Orders"), ("Varer og lager", "Products and stock")
_PEOPLE, _MONEY = ("Kunder og rabatter", "Customers and discounts"), ("Oppgjør", "Settlement")
_SITE, _OTHER = ("Nettsidene", "The website"), ("Oppsett og logg", "Setup and log")

# Left out: access keys, charges of apps, and what only a sales channel's own app is given.
LISTS = by_name(
    ServiceList("orders", "/orders.json", "Ordrer", "Orders", _ORDERS),
    ServiceList("products", "/products.json", "Varer", "Products", _GOODS),
    ServiceList("customers", "/customers.json", "Kunder", "Customers", _PEOPLE),
    ServiceList("collections", "/custom_collections.json", "Kolleksjoner", "Collections", _GOODS),
    ServiceList("inventory_items", "/inventory_items.json?ids={id}", "Lagerførte varer", "Inventory items", _GOODS),
    ServiceList("order_lines", "", "Ordrelinjer", "Order lines", _ORDERS, "orders", "line_items"),
    ServiceList("order_refunds", "", "Refusjoner", "Refunds", _ORDERS, "orders", "refunds"),
    ServiceList("order_fulfillments", "", "Leveringer", "Fulfillments", _ORDERS, "orders", "fulfillments"),
    ServiceList("order_transactions", "/orders/{id}/transactions.json", "Betalinger per ordre", "Order transactions", _ORDERS, "orders"),
    ServiceList("fulfillment_orders", "/orders/{id}/fulfillment_orders.json", "Leveringsoppdrag", "Fulfillment orders", _ORDERS, "orders"),
    ServiceList("draft_orders", "/draft_orders.json", "Ordreutkast", "Draft orders", _ORDERS),
    ServiceList("abandoned_checkouts", "/checkouts.json?status=any", "Forlatte handlekurver", "Abandoned checkouts", _ORDERS),
    ServiceList("product_variants", "", "Varianter", "Product variants", _GOODS, "products", "variants"),
    ServiceList("product_images", "", "Bilder av varene", "Product images", _GOODS, "products", "images"),
    ServiceList("smart_collections", "/smart_collections.json", "Automatiske kolleksjoner", "Smart collections", _GOODS),
    ServiceList("collects", "/collects.json", "Hvilke varer som er i hvilken kolleksjon", "Products in collections", _GOODS),
    ServiceList("locations", "/locations.json", "Lagersteder", "Locations", _GOODS),
    ServiceList("inventory_levels", "/inventory_levels.json?location_ids={id}", "Lagerbeholdning", "Inventory levels", _GOODS, "locations"),
    ServiceList("customer_addresses", "/customers/{id}/addresses.json", "Kundenes adresser", "Customer addresses", _PEOPLE, "customers"),
    ServiceList("price_rules", "/price_rules.json", "Prisregler", "Price rules", _PEOPLE),
    ServiceList("discount_codes", "/price_rules/{id}/discount_codes.json", "Rabattkoder", "Discount codes", _PEOPLE, "price_rules"),
    ServiceList("gift_cards", "/gift_cards.json", "Gavekort", "Gift cards", _PEOPLE),
    ServiceList("marketing_events", "/marketing_events.json", "Markedsføring", "Marketing events", _PEOPLE),
    ServiceList("payouts", "/shopify_payments/payouts.json", "Utbetalinger", "Payouts", _MONEY),
    ServiceList("balance_transactions", "/shopify_payments/balance/transactions.json", "Saldobevegelser", "Balance transactions", _MONEY),
    ServiceList("disputes", "/shopify_payments/disputes.json", "Tvister", "Disputes", _MONEY),
    ServiceList("tender_transactions", "/tender_transactions.json", "Betalinger inn", "Tender transactions", _MONEY),
    ServiceList("blogs", "/blogs.json", "Blogger", "Blogs", _SITE),
    ServiceList("articles", "/blogs/{id}/articles.json", "Artikler", "Articles", _SITE, "blogs"),
    ServiceList("comments", "/comments.json", "Kommentarer", "Comments", _SITE),
    ServiceList("pages", "/pages.json", "Sider", "Pages", _SITE),
    ServiceList("redirects", "/redirects.json", "Videresendinger", "Redirects", _SITE),
    ServiceList("themes", "/themes.json", "Temaer", "Themes", _SITE),
    ServiceList("shop", "/shop.json", "Butikken", "The store", _OTHER),
    ServiceList("countries", "/countries.json", "Land dere sender til", "Countries", _OTHER),
    ServiceList("currencies", "/currencies.json", "Valutaer", "Currencies", _OTHER),
    ServiceList("policies", "/policies.json", "Vilkår", "Policies", _OTHER),
    ServiceList("fulfillment_services", "/fulfillment_services.json?scope=all", "Leveringstjenester", "Fulfillment services", _OTHER),
    ServiceList("carrier_services", "/carrier_services.json", "Frakttjenester", "Carrier services", _OTHER),
    ServiceList("metafields", "/metafields.json", "Egne felt på butikken", "Metafields of the store", _OTHER),
    ServiceList("users", "/users.json", "Ansatte med tilgang", "Staff accounts", _OTHER),
    ServiceList("events", "/events.json", "Hendelser", "Events", _OTHER),
    ServiceList("webhooks", "/webhooks.json", "Mottakere av varsler", "Webhooks", _OTHER),
)


def load(db: Any, tables: list[str], schema: str, store: str, access_token: str, order_status: str) -> None:
    """Every row and every field of ``tables``."""
    base, headers = f"https://{store}.myshopify.com{API}", {"X-Shopify-Access-Token": access_token}

    def pages(path: str) -> list[dict]:
        url, rows = f"{base}{path}{'&' if '?' in path else '?'}limit=250", []
        while url:
            data, answered = ask(url, headers)
            for found in data.values():  # {"orders": [...]}, or {"shop": {...}}
                rows += found if isinstance(found, list) else [found]
            more = re.search(r'<([^>]+)>;\s*rel="?next', answered.get("Link") or "")
            url = more.group(1) if more else None
            if url:
                time.sleep(PAGE_DELAY)
        return rows

    def read(path: str, one: ServiceList) -> list[dict]:
        if one.name == "orders":
            path += f"?status={order_status}"
        if one.name == "inventory_items":  # given only by their numbers, a hundred at a time
            ids = [str(v["inventory_item_id"]) for p in pages("/products.json") for v in p.get("variants") or [] if v.get("inventory_item_id")]
            return [r for i in range(0, len(ids), 100) for r in pages(path.replace("{id}", ",".join(ids[i:i + 100])))]
        return pages(path)

    load_lists(db, tables, schema, "shopify_", LISTS, read)
