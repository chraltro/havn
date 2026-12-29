"""Model unit tests: list what's declared, and run it."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.engine.unit_tests import (
    catalog_from_connection,
    example_for,
    last_outcomes,
    load_unit_tests,
    run_unit_tests,
)
from havn.server.deps import (
    DbConnReadOnlyOptional,
    _get_project_dir,
    _require_permission,
)

logger = logging.getLogger("havn.server")

router = APIRouter()


class UnitTestRunRequest(BaseModel):
    model: str | None = None


@router.get("/api/unit-tests")
def list_unit_tests_endpoint(request: Request) -> dict:
    """The unit tests declared in tests/unit/ with how each went last, wherever it ran, plus any load errors."""
    _require_permission(request, "read")
    tests, errors = load_unit_tests(_get_project_dir())
    last = last_outcomes(_get_project_dir(), tests)
    return {
        "tests": [{**t.to_dict(), "last": last.get(t.key)} for t in tests],
        "errors": errors,
    }


@router.get("/api/unit-tests/example")
def example_unit_test_endpoint(request: Request, model: str, conn: DbConnReadOnlyOptional) -> dict:
    """A test for ``model`` to fill in, and the file to put it in: what ``havn test --example --model`` prints."""
    user = _require_permission(request, "read")
    from havn.engine.governance.source import type_label
    from havn.server.deps import _discover_models_cached

    found = next((m for m in _discover_models_cached(_get_project_dir() / "transform") if m.full_name == model), None)
    if found is None:
        raise HTTPException(404, f"There is no model {model}")
    catalog = catalog_from_connection(conn) if conn is not None else {}
    if user.get("role") != "admin" or user.get("agent"):
        # An ENUM lists the values of the column, which may be masked.
        catalog = {t: [(c, type_label(kind)) for c, kind in columns] for t, columns in catalog.items()}
    return {"path": f"tests/unit/{found.name}.yml", "content": example_for(found, catalog)}


@router.post("/api/unit-tests/run")
def run_unit_tests_endpoint(
    request: Request,
    req: UnitTestRunRequest,
    conn: DbConnReadOnlyOptional,
) -> dict:
    """Run the unit tests, optionally filtered to a single model.

    The run itself happens on a throwaway in-memory database. The warehouse
    connection is only read for column types, so the endpoint still works
    (and still means something) before anything has been built.
    """
    _require_permission(request, "execute")

    catalog: dict = {}
    if conn is not None:
        try:
            catalog = catalog_from_connection(conn)
        except Exception as e:  # a catalog is an optimisation, never a blocker
            logger.debug("Could not snapshot catalog for unit tests: %s", e)

    result = run_unit_tests(_get_project_dir(), model=req.model, catalog=catalog, keep=True)
    return result.to_dict()
