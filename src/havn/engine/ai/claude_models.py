"""Which models Claude Code offers, as it tells itself. A list written down here is out of date with the next model.

It is the first thing an editor asks Claude Code when it starts it, and costs nothing: no language model is called.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass

from havn.engine.agents.base import resolve_cli_command

logger = logging.getLogger("havn.ai")

COMMAND = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--tools", "",
           "--no-session-persistence", "--strict-mcp-config", "--setting-sources", ""]
ASKED = json.dumps({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}) + "\n"
#: Seconds an answer is used, and how soon it is asked again when there was none.
KEPT, AGAIN = 6 * 3600, 300
WAIT = 20


@dataclass(frozen=True)
class Model:
    #: What ``--model`` takes: ``opus`` is always the newest of them, and the empty one what Claude Code chooses itself.
    id: str
    #: The model itself: ``claude-opus-5-6``.
    model: str
    name: str
    older: bool


_lock = threading.Lock()
_had: dict[str, tuple[float, tuple[Model, ...]]] = {}


def called(model: str) -> str:
    """``claude-haiku-5-5`` as "Haiku 5.5". Another name is said as it is."""
    found = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?", model)
    return f"{found[1].title()} {found[2]}{f'.{found[3]}' if found[3] else ''}" if found else model


def read(output: str) -> tuple[Model, ...]:
    """The models in what Claude Code wrote, none when it does not say."""
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "control_response":
            continue
        told = ((event.get("response") or {}).get("response") or {}).get("models") or []
        out = []
        for m in (m for m in told if isinstance(m, dict) and isinstance(m.get("value"), str)):
            model = str(m.get("resolvedModel") or m["value"])
            out.append(Model("" if m["value"] == "default" else m["value"], model, called(model), bool(m.get("overflow"))))
        return tuple(out)
    return ()


def _ask() -> tuple[Model, ...]:
    # Without the key, as when it answers: Claude Code is used with its own sign-in (providers.py).
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    try:
        with tempfile.TemporaryDirectory(prefix="havn-models-") as empty:
            done = subprocess.run(resolve_cli_command(COMMAND), input=ASKED, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", cwd=empty, timeout=WAIT, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        logger.info("Claude Code did not say which models it has: %s", type(e).__name__)
        return ()
    return read(done.stdout)


def offered() -> tuple[Model, ...]:
    """The models of the Claude Code installed here, asked for now and then. None without it."""
    path = shutil.which("claude")
    if not path:
        return ()
    with _lock:
        at, models = _had.get(path, (0.0, ()))
        if not at or time.monotonic() - at > (KEPT if models else AGAIN):
            # An answer there was is better than none.
            models = _ask() or models
            _had[path] = (time.monotonic(), models)
        return models
