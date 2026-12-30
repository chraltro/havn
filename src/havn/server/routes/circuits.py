"""Circuit breaker status endpoint."""

from __future__ import annotations

import logging

import duckdb
from fastapi import APIRouter, Request

from havn.engine.circuit_breaker import default_breaker
from havn.server.deps import DbConn, ensure_meta_table, require_permission

logger = logging.getLogger("havn.server")

router = APIRouter()


@router.get("/api/circuits")
def get_circuits(request: Request, conn: DbConn) -> list[dict]:
    """Return the current state of all circuit breakers."""
    require_permission(request, "read")
    ensure_meta_table(conn)

    # Try to load persisted state so the response includes historical data
    try:
        default_breaker.load_state(conn)
    except (duckdb.Error, ValueError):
        logger.debug("The state of the circuit breakers could not be read", exc_info=True)

    return default_breaker.get_all_states()


@router.post("/api/circuits/{name}/reset")
def reset_circuit(request: Request, name: str, conn: DbConn) -> dict:
    """Manually reset a circuit breaker to CLOSED."""
    require_permission(request, "execute")

    default_breaker.reset(name)

    # Persist the reset
    try:
        default_breaker.save_state(conn)
    except duckdb.Error:
        logger.warning("The reset of a circuit breaker was not kept", exc_info=True)

    return {"name": name, "state": "closed"}
