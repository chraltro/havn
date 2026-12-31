"""Build a model and check it before anybody can read it.

The table, its state and its checks belong to one transaction. A check with
severity=error that fails rolls all of it back, so the last version that
passed is the one people go on reading. Afterwards the failed checks and the
mark that blocks the model are written down on their own.

Three builds are left as they are: a microbatch model commits window by
window, a build inside somebody else's transaction is theirs to commit or roll
back, and a model without checks has nothing to wait for.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable

import duckdb

from havn.engine.run_origin import interrupting
from havn.engine.utils import in_transaction

from .discovery import clear_block, invalidate_state, update_state
from .inputs import remember
from .locks import model_lock
from .models import AssertionResult, SQLModel
from .quality import CheckCannotRun, run_assertions, save_assertions, tested, waits_for_checks

logger = logging.getLogger("havn.transform")

#: Writes the table and returns (duration_ms, row_count). It calls what it is
#: given right before its first write, once anything slow is out of the way.
Write = Callable[[Callable[[], None]], "tuple[int, int | None]"]


@dataclass
class Build:
    """A finished build: what it took, what its checks said, and whether it was let through."""

    duration_ms: int
    row_count: int | None
    assertions: list[AssertionResult] = field(default_factory=list)

    @property
    def rejected_by(self) -> list[AssertionResult]:
        return [ar for ar in self.assertions if not ar.passed and (ar.severity or "error") == "error"]

    @property
    def rejection(self) -> str | None:
        """The checks that stopped it, as the run log says it."""
        said = [f"{ar.expression} ({ar.detail})" if ar.detail else ar.expression for ar in self.rejected_by]
        return "assertion failed: " + "; ".join(said) if said else None


def build_and_check(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    write: Write,
    *,
    check: bool = True,
    cancel: threading.Event | None = None,
    read: dict[str, str] | None = None,
) -> Build:
    """Build ``model`` with ``write`` and run its checks; a rejected build is taken back.

    ``read`` is what it reads, as :func:`~.inputs.versions` gives it, and is
    kept with the build.

    A check that cannot run at all (a column that is not there) ends the
    transaction it runs in. The model is then built once more with that check
    down as failed, so the other checks are heard and a warning stops nothing.
    """
    def written(begin: Callable[[], None]) -> tuple[int, int | None]:
        took = write(begin)
        if model.materialized == "table":
            remember(conn, model, read or {})
        return took

    with model_lock(model.full_name):
        if in_transaction(conn) or not (check and waits_for_checks(model)):
            return _build_in_the_open(conn, model, written, check, cancel)
        cannot_run: dict[str, AssertionResult] = {}
        while True:
            try:
                return _build_out_of_sight(conn, model, written, cancel, cannot_run)
            except CheckCannotRun as e:
                cannot_run[e.result.expression] = e.result


def _build_in_the_open(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, write: Write, check: bool, cancel: threading.Event | None,
) -> Build:
    build = Build(*write(lambda: None))
    update_state(conn, model, build.duration_ms, build.row_count)
    if check:
        try:
            build.assertions = _checked(conn, model, cancel)
        except duckdb.InterruptException:
            # Never checked, so the next run builds it again. Inside somebody's
            # transaction the build goes when they roll back.
            if not in_transaction(conn):
                invalidate_state(conn, model)
            raise
        save_assertions(conn, model, build.assertions)
    (invalidate_state if build.rejected_by else clear_block)(conn, model)
    return build


def _build_out_of_sight(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    write: Write,
    cancel: threading.Event | None,
    cannot_run: dict[str, AssertionResult],
) -> Build:
    began = False

    def begin() -> None:
        nonlocal began
        conn.execute("BEGIN TRANSACTION")
        began = True

    try:
        build = Build(*write(begin))
        update_state(conn, model, build.duration_ms, build.row_count)
        build.assertions = _checked(conn, model, cancel, cannot_run)
        if not build.rejected_by:
            save_assertions(conn, model, build.assertions)
            clear_block(conn, model)
            conn.execute("COMMIT")
    except BaseException:
        if began:
            _roll_back(conn, model)
        raise
    if build.rejected_by:
        _roll_back(conn, model)
        save_assertions(conn, model, build.assertions)
        invalidate_state(conn, model)
    elif model.live:
        from havn.engine.live.refresh import announce

        announce(model.full_name)
    return build


def _roll_back(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> None:
    try:
        conn.execute("ROLLBACK")
    except duckdb.Error as e:
        logger.debug("Rollback of %s failed: %s", model.full_name, e)


def _checked(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    cancel: threading.Event | None,
    cannot_run: dict[str, AssertionResult] | None = None,
) -> list[AssertionResult]:
    if not (model.assertions or model.grain):
        return []
    try:
        with interrupting(conn, cancel):
            results = run_assertions(conn, model, cannot_run)
    except CheckCannotRun as e:
        results = [e.result]
        if not _stopped(results, cancel):
            raise
    if _stopped(results, cancel):
        raise duckdb.InterruptException("Stopped before its checks had run")
    return tested(conn, model, results)


def _stopped(results: list[AssertionResult], cancel: threading.Event | None) -> bool:
    return cancel is not None and cancel.is_set() and any("INTERRUPT Error" in (ar.detail or "") for ar in results)
