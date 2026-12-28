"""Built-in data connectors.

The classes are in :mod:`havn.connectors.builtin` and load on first use. An
ingest script imports small helpers from this package, and for a person whom
masks apply to it runs in a process where DuckDB cannot be loaded.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "PostgresConnector",
    "MySQLConnector",
    "RESTAPIConnector",
    "GoogleSheetsConnector",
    "CSVConnector",
    "S3GCSConnector",
    "SpreadsheetConnector",
    "StripeConnector",
    "HubSpotConnector",
    "ShopifyConnector",
    "WebhookConnector",
    "DatabricksConnector",
    "SnowflakeConnector",
    "BigQueryConnector",
    "RedshiftConnector",
    "DemoAccountingConnector",
    "DemoWebshopConnector",
    "TripletexConnector",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from havn.connectors import builtin

        return getattr(builtin, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
