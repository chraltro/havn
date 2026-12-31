"""What several parts of the engine use."""

from __future__ import annotations

from havn.engine.utils import error_place, validate_identifier


def test_the_log_says_where_it_failed_and_not_what_it_was_about():
    try:
        validate_identifier("Kari Nordmann")
    except Exception as e:  # noqa: BLE001 - any will do
        said = error_place(e)
    assert " at utils.py:" in said and "Kari" not in said
    try:
        {}["Kari Nordmann"]
    except KeyError as e:
        assert "Kari" not in error_place(e) and error_place(e).startswith("KeyError")
