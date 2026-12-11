"""The masking method names, kept free of imports.

``havn mask --help`` lists them, and importing ``havn.engine.masking`` (which
loads duckdb) for a help screen would slow every command down.
``tests/test_cli_output.py`` fails if this tuple and the functions registered
in ``havn.engine.masking`` ever disagree.
"""

from __future__ import annotations

MASKING_METHOD_NAMES: tuple[str, ...] = (
    "hash",
    "redact",
    "null",
    "partial",
    "email",
    "phone",
    "credit_card",
    "first_initial",
    "ip_address",
    "range",
    "noise",
    "date_shift",
    "truncate",
    "consistent_hash",
)
