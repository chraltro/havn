"""The command line. Each module here has a group of commands; what they share is in ``base``."""

from havn import parts

# Importing a module registers its commands on ``app``.
from havn.cli import (  # noqa: F401
    access,
    admin,
    ai,
    ask,
    branch,
    connectors,
    deploy,
    diff,
    doctor,
    env,
    governance,
    jobs,
    live,
    macros,
    masking,
    mcp,
    migrate,
    models,
    packages,
    perf,
    pipeline,
    project,
    quality,
    query,
    registry,
    rename,
    reports,
    rewind,
    sentinel,
    serve,
    shell,
    streaming,
    unit_tests,
    version,
)
from havn.cli.base import app
from havn.cli.metrics import metrics_app

app.add_typer(metrics_app, name="metrics")
parts.add_commands()

__all__ = ["app"]
