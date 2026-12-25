"""Output formatting and serialization for notebook cells."""

from __future__ import annotations

import logging
from typing import Any

from havn.engine.utils import serialize_value

logger = logging.getLogger("havn.notebook")


def _format_result(result: Any) -> dict:
    """Format a cell result for display."""
    # DuckDB result
    if hasattr(result, "fetchdf"):
        try:
            df = result.fetchdf()
            return _format_dataframe(df)
        except Exception:
            return {"type": "text", "text": str(result)}

    # Pandas DataFrame
    try:
        import pandas as pd
        if isinstance(result, pd.DataFrame):
            return _format_dataframe(result)
        if isinstance(result, pd.Series):
            return _format_dataframe(result.to_frame())
    except ImportError:
        pass

    # DuckDB relation
    if hasattr(result, "columns") and hasattr(result, "fetchall"):
        try:
            columns = result.columns
            rows = result.fetchall()
            return {
                "type": "table",
                "columns": columns,
                "rows": [[serialize_value(v) for v in row] for row in rows[:500]],
                "displayed_rows": min(len(rows), 500),
                "truncated": len(rows) > 500,
            }
        except Exception as e:
            logger.debug("Result serialization fallback: %s", e)

    # Plain text
    return {"type": "text", "text": repr(result)}


def _format_dataframe(df) -> dict:
    """Format a pandas DataFrame for display."""
    columns = list(df.columns)
    rows = []
    for _, row in df.head(500).iterrows():
        rows.append([serialize_value(v) for v in row])
    return {
        "type": "table",
        "columns": columns,
        "rows": rows,
        "displayed_rows": min(len(df), 500),
        "truncated": len(df) > 500,
    }
