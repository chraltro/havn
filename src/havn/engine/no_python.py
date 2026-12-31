"""Editors who may not run Python.

An editor can run Python on the server, and Python that a schedule starts
reads every value, masked or not. The attribute ``no_python`` takes that part
away: such an editor builds models in SQL, and the masks and row policies hold
for them in everything they can do.

What they may change is listed here. An address that is not listed is refused,
so a new endpoint is closed to them until somebody lists it. Addresses that
only read are open as before.
"""

from __future__ import annotations

import re

ATTRIBUTE = "no_python"

REFUSED = "This account cannot run Python. What you asked for can run it, or read past a mask."

#: Files that are neither Python nor say what the server runs.
_FILES = r"/api/files/(?!project\.yml$)(?!havn_packages/).+\.(?:sql|ya?ml|csv|md)"
_MAY_CHANGE = tuple(re.compile(pattern + r"\Z", re.IGNORECASE) for pattern in (
    # Models, metrics, checks and jobs as files. What is in them is looked at as well.
    r"PUT /api/files",
    rf"(?:PUT|DELETE) {_FILES}",
    rf"POST {_FILES}/move",
    r"POST /api/models/create",
    r"POST /api/rename/apply",
    r"POST /api/ask/accept-metric",
    r"POST /api/(?:lint|lint/file|lint/start)",
    r"GET /api/lint/fixes",
    r"(?:GET|POST) /api/changesets(?:/[^/]+(?:/(?:verify|apply|discard))?)?",
    r"POST /api/sentinel/resolve",
    r"POST /api/home/dismiss",
    # Building them, and what is built already.
    r"POST /api/(?:transform|transform/start|branch/build|unit-tests/run|contracts/run/start|run/start|run|pipeline/start)",
    r"POST /api/stream/(?!.*/events)[^/]+(?:/start)?",
    r"GET /api/stream/[^/]+/events",
    r"GET /api/models/.+/explain",
    r"POST /api/jobs/[^/]+/run",
    r"POST /api/job-runs/[^/]+/cancel",
    r"POST /api/resources/cancel/[^/]+",
    r"POST /api/live/.+",
    r"POST /api/jobs",
    r"(?:PATCH|DELETE) /api/jobs/[^/]+",
    r"POST /api/(?:backup|versions)",
    r"(?:POST|DELETE) /v1/sql(?:/[^/]+)?",
    # What people look at. Every value in it is read for the person who asks.
    r"(?:GET|POST|PUT|PATCH|DELETE) /api/(?:dashboards|shares|reports|sessions)(?:/.*)?",
    r"(?:GET|POST) /api/perf/.+",
    r"GET /api/masking/policies(?:/[^/]+)?",
    r"(?:POST|PATCH) /api/prs(?:/.+)?",
    r"(?:POST|DELETE) /api/git/.+",
    r"(?:GET|POST|PATCH|DELETE) /api/simple/(?!exports).+",
    r"(?:POST|PUT|DELETE) /api/judgements/.+",
    r"POST /api/tidy/(?:merge|apart|remove)",
    r"PUT /api/(?:auth|simple)/password",
))
#: The simple view's guides that do no more than ask and show, and the two that take in a file and take it away again. The
#: script for a file is havn's own, and what the person chose is in it as values (``connectors/spreadsheet.py``).
#: Which files are theirs is up to ``wizard/access.py``.
WIZARD_KINDS = frozenset({"new_question", "explain_answer", "ask_about", "draft_report", "look_through", "new_dashboard", "new_report",
                          "new_source", "remove_source", "tidy_models", "place_accounts"})


def is_no_python(user: object) -> bool:
    """Whether ``user`` (a dict or a Viewer) may not run Python. ``"true"`` typed as text counts: it was meant to."""
    get = user.get if isinstance(user, dict) else lambda key: getattr(user, key, None)
    value = (get("attributes") or {}).get(ATTRIBUTE)
    return get("role") != "admin" and str(value).strip().lower() in ("true", "1")


def may_change(method: str, path: str) -> bool:
    """Whether such a person may ask for ``method`` on ``path``, where the answer takes more than the right to read."""
    path = re.sub(r"/{2,}", "/", path)
    return not _climbs(path) and any(p.match(f"{method.upper()} {path}") for p in _MAY_CHANGE)


def _climbs(path: str) -> bool:
    return any(part in (".", "..") for part in re.split(r"[\\/]", path))


def may_write_file(rel_path: str) -> bool:
    """The same for a file by its place in the project, where a request names it in what it sends."""
    return may_change("PUT", "/api/files/" + rel_path.replace("\\", "/").lstrip("/"))
