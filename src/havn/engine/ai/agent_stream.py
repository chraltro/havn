"""Claude Code's answer as it is written, for somebody who waits for it.

A plan takes a minute to write, and what is written first says what is being worked on.
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
import threading
from typing import Any, Callable

from havn.engine.utils import or_without

logger = logging.getLogger("havn.ai")

#: What Claude Code is told besides, to answer in lines of events.
OPTIONS = ["--output-format", "stream-json", "--include-partial-messages", "--verbose"]


def run(cmd: list[str], prompt: str, *, cwd: str, env: dict[str, str], timeout: float,
        heard: Callable[[str], None]) -> subprocess.CompletedProcess:
    """As ``subprocess.run``, the answer as its output. ``heard`` gets each new piece, and "" when the model begins."""
    late = threading.Event()
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as said_wrong:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=said_wrong, text=True,
                                encoding="utf-8", errors="replace", cwd=cwd, env=env)

        def stop() -> None:
            late.set()
            proc.kill()

        clock = threading.Timer(timeout, stop)
        clock.daemon = True
        clock.start()
        # Beside the reading: neither side then waits for the other to empty its pipe.
        threading.Thread(target=_give, args=(proc, prompt), daemon=True).start()
        try:
            text = _read(proc.stdout, heard)
            code = proc.wait()
        finally:
            clock.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
        if late.is_set():
            raise subprocess.TimeoutExpired(cmd, timeout)
        said_wrong.seek(0)
        return subprocess.CompletedProcess(cmd, code, text, said_wrong.read())


def _give(proc: subprocess.Popen, prompt: str) -> None:
    try:
        proc.stdin.write(prompt)
        proc.stdin.close()
    except (OSError, ValueError):
        pass  # It has ended, and its output says why.


def _read(lines: Any, heard: Callable[[str], None]) -> str:
    """The whole answer: the one given at the end, or the pieces when there is none."""
    pieces, whole = [], None
    for line in lines:
        try:
            said = json.loads(line)
        except ValueError:
            pieces.append(line)
            continue
        if not isinstance(said, dict):
            continue
        if said.get("type") == "result" and isinstance(said.get("result"), str):
            whole = said["result"]
        event = said.get("event") or {}
        delta = event.get("delta") or {}
        if event.get("type") == "message_start":
            new = ""
        elif delta.get("type") == "text_delta":
            new = str(delta.get("text") or "")
            pieces.append(new)
        else:
            continue
        # What is shown meanwhile never stands in the way of the answer.
        or_without(None, lambda: heard(new), logger, "Could not show what is being written")
    return "".join(pieces) if whole is None else whole
