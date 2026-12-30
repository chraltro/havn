"""Reading, right after a start, what the first visitor would otherwise wait for.

The rules for who sees what, the models and the ready questions are the same
for everyone and are kept in memory once read. Nothing here asks a question of
the data.
"""

from __future__ import annotations

import logging
import threading

from havn.engine.governance import catalog
from havn.engine.wizard import library

logger = logging.getLogger(__name__)


def warm_up() -> None:
    """Read them. A failure only means the first visitor reads them after all."""
    from havn.engine.transform import discover_all_models
    from havn.server.deps import get_backend, get_db_readonly, get_project_dir

    project_dir = get_project_dir()
    for read in (library.playbooks, library.sources, lambda: discover_all_models(project_dir)):
        try:
            read()
        except Exception as e:
            logger.debug("Not read ahead: %s", e)
    if not get_backend().exists():
        return
    conns = get_db_readonly()
    try:
        conn = next(conns)
        for simple_view, on_page in ((True, True), (True, False), (False, False)):
            catalog.get_snapshot(conn, project_dir, simple_view=simple_view, on_page=on_page)
    except Exception as e:
        logger.debug("The rules were not read ahead: %s", e)
    finally:
        conns.close()


def start() -> threading.Thread:
    thread = threading.Thread(target=warm_up, name="havn-warm-up", daemon=True)
    thread.start()
    return thread
