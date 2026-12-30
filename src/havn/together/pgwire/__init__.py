"""A PostgreSQL endpoint for havn: Power BI, Tableau and any PostgreSQL client read the warehouse through it.

The clients speak PostgreSQL's wire protocol; what they ask goes through the
governed read path (``havn.engine.governed_query``), so column masks and row
policies apply to the person who signed in, as they do in the web interface.
Nothing can be written over it.
"""

from havn.together.pgwire.server import (
    HavnBackend,
    PgServer,
    PgSettings,
    SettingsError,
    active,
    start_for_serve,
    stop_for_serve,
)

__all__ = ["HavnBackend", "PgServer", "PgSettings", "SettingsError", "active", "start_for_serve", "stop_for_serve"]
