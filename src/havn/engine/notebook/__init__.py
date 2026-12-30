"""Notebook-style execution with cell-by-cell output.

Notebooks are stored as .dpnb files (JSON format).
Cell types:
  - code:     Python code (shared namespace with `db` and `pd`)
  - markdown: Rendered text (not executed)
  - sql:      Pure SQL executed against DuckDB, results auto-rendered as table
  - ingest:   Structured data ingestion (source → landing table)

This package re-exports all public symbols so existing imports continue to work:
    from havn.engine.notebook import run_notebook, execute_cell, ...
"""

from __future__ import annotations

# Cell execution
from .code_cell import execute_cell

# Conversion
from .conversion import model_to_notebook, promote_sql_to_model

# Debug
from .debug import generate_debug_notebook

# Formatting
from .formatting import (
    format_dataframe as format_dataframe,
)
from .formatting import (
    format_result as format_result,
)
from .ingest_cell import execute_ingest_cell
from .ingest_cell import resolve_path as resolve_path

# I/O
from .io import create_notebook, load_notebook, save_notebook

# Outputs
from .outputs import extract_notebook_outputs

# Runner
from .runner import run_notebook
from .sql_cell import execute_sql_cell
from .sql_cell import split_sql_statements as split_sql_statements

__all__ = [
    # I/O
    "create_notebook",
    "load_notebook",
    "save_notebook",
    # Cell execution
    "execute_cell",
    "execute_ingest_cell",
    "execute_sql_cell",
    # Runner
    "run_notebook",
    # Conversion
    "model_to_notebook",
    "promote_sql_to_model",
    # Debug
    "generate_debug_notebook",
    # Outputs
    "extract_notebook_outputs",
]
