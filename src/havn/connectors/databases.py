"""What the connectors for databases ask about fetching only what is new, and what their scripts say of it."""

from __future__ import annotations

from typing import Any

from havn.engine.connector import ParamSpec, validate_identifier


def sync_params(changed: str = "updated_at", key: str = "id") -> list[ParamSpec]:
    """What a connector for a database asks about fetching only what is new."""
    return [
        ParamSpec("cdc_column", f"Column for incremental sync (e.g. {changed})", required=False, example=changed),
        ParamSpec("key_column", f"Column that tells the rows apart (e.g. {key}). With it, a row that "
                  "changed replaces the one you have. Several are written with a comma between", required=False,
                  example=key),
        ParamSpec("compare_days", "With such a column: days between the loads that fetch everything, so that "
                  "rows deleted in the source go here too. 0 is never", required=False, default=7, param_type="integer", min_value=0,
                  max_value=365, example="7"),
    ]


def sync_options(config: dict[str, Any]) -> str:
    """How far back a load goes and what tells the rows apart, as arguments for ``sync_tables``."""
    column = config.get("cdc_column") or ""
    key = tuple(k.strip() for k in str(config.get("key_column") or "").split(",") if k.strip())
    for name in (column, *key):
        if name:
            validate_identifier(name, "column")
    if key and not column:
        raise ValueError("A column that tells the rows apart is only used together with one for incremental sync")
    said = f'cdc_column="{column}"'
    if key:
        days = config.get("compare_days")
        said += f", key={key!r}, compare_days={7 if days in (None, '') else int(days)}"
    return said
