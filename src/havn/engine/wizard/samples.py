"""Which numbers are made of data that is not the company's own.

A sample source comes with havn, and a test server is a stand-in for a real
system. What is made of either says so wherever it is shown, unless havn is
being shown to others (``simple_view.showcase``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from havn.engine.wizard import library
from havn.engine.wizard.copy import t


def behind(project_dir: Path, answers: Iterable[dict], locale: str) -> list[str]:
    """The names of the sources with invented data that ``answers`` are made of."""
    from havn.config import load_project
    from havn.engine.wizard.config import load_wizard_config
    from havn.engine.wizard.flows.new_source import connections, source_label

    read = {str(s).lower() for a in answers for s in a.get("sources") or []}
    out = []
    for name, entry in sorted(connections(project_dir).items()):
        src = library.source(entry.get("connector") or "")
        if not (entry.get("test_server") or src and src.sample) or not any(f"landing.{x}".lower() in read for x in entry.get("tables") or []):
            continue
        label = source_label(name, entry, locale)
        out.append(t("samples.test_server", locale, source=label) if entry.get("test_server") else label)
    return [] if not out or load_wizard_config(load_project(project_dir)).showcase else out
