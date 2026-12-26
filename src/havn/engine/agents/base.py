"""Base class for coding agent adapters."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from havn.engine.agents.launch import Launch


def _resolve_npm_wrapper(cmd_path: str) -> list[str] | None:
    """Extract [node, script_path] from an npm .cmd wrapper on Windows.

    npm-installed CLIs on Windows are thin .cmd wrappers that invoke node
    with a JS entry point.  We parse that path so we can call node directly
    via create_subprocess_exec, avoiding cmd.exe shell interpretation
    (and the command-injection risk that comes with it).
    """
    try:
        content = Path(cmd_path).read_text(encoding="utf-8")
        cmd_dir = str(Path(cmd_path).parent)
        # npm .cmd wrappers reference scripts relative to %~dp0
        # e.g.: "%~dp0\node_modules\@openai\codex\bin\codex.js" %*
        for m in re.finditer(r"%~dp0\\([^\"*\n]+\.(?:js|mjs|cjs))", content):
            script = os.path.join(cmd_dir, m.group(1))
            if os.path.isfile(script):
                node = shutil.which("node")
                if node:
                    return [node, script]
        return None
    except Exception:
        return None


def resolve_cli_command(cmd: list[str]) -> list[str]:
    """``cmd`` with its program resolved so it runs without a shell.

    On Windows an npm .cmd wrapper becomes ``[node, script]`` (see
    :func:`_resolve_npm_wrapper`); elsewhere the list is returned as is.
    """
    cmd = list(cmd)
    if sys.platform == "win32":
        resolved = shutil.which(cmd[0])
        if resolved and resolved.lower().endswith((".cmd", ".bat")):
            node_cmd = _resolve_npm_wrapper(resolved)
            if node_cmd:
                return node_cmd + cmd[1:]
            # Last resort: resolved full path, let Windows try to exec it.
            # This may fail for .cmd files, but is safer than shell=True.
            cmd[0] = resolved
        elif resolved:
            cmd[0] = resolved
    return cmd


async def spawn_cli(
    cmd: list[str],
    cwd: str | None = None,
    stdin: int | None = None,
    launch: "Launch | None" = None,
) -> asyncio.subprocess.Process:
    """Spawn a CLI subprocess safely on all platforms.

    On Windows, npm-installed CLIs are .cmd wrappers that must run through
    cmd.exe, but piping user input through cmd.exe is a command-injection
    risk. Instead we resolve the wrapper to its underlying node script and
    call node directly via create_subprocess_exec (no shell).

    Pass `stdin=asyncio.subprocess.PIPE` if you need to write to the child's
    stdin (e.g. to feed a long prompt that would otherwise overflow the
    Windows ~32 KB CreateProcess argv limit).

    `launch` says what environment the command gets and which files it may
    open (see launch.py); without one it only knows that it is an agent.
    """
    from havn.engine.governance.viewer import AGENT_ENV

    env = launch.env if launch is not None else {**os.environ, AGENT_ENV: "1"}
    if shutil.which(cmd[0], path=env.get("PATH")) is None:
        raise FileNotFoundError(cmd[0])
    cmd = resolve_cli_command(cmd)
    if launch is not None:
        cmd = launch.command(cmd)
    return await asyncio.create_subprocess_exec(
        *cmd,
        stdin=stdin,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
        env=env,
    )


class AgentAdapter(ABC):
    """Base class for all coding agent adapters.

    Each adapter wraps a specific coding agent (Claude Code, Codex, Gemini CLI)
    and provides a uniform streaming interface for the agent sidebar.
    """

    name: str = "base"
    display_name: str = "Base Agent"
    #: Set before each message: the environment and file rules it runs with.
    launch: "Launch | None" = None

    @property
    def confined(self) -> bool:
        return self.launch is not None and self.launch.confined

    @abstractmethod
    async def start_session(
        self, project_path: str, system_prompt: str | None = None
    ) -> None:
        """Initialize a new agent session pointed at the project directory."""

    @abstractmethod
    async def send_message(self, message: str) -> AsyncGenerator[dict, None]:
        """Send a user message and yield response chunks.

        Each chunk is a dict with at minimum:
          { "type": "text" | "tool_use" | "diff" | "error" | "done",
            "content": str }
        """

    @abstractmethod
    async def stop_session(self) -> None:
        """Clean up the agent subprocess."""

    @classmethod
    def is_available(cls) -> bool:
        """Check whether this agent's CLI/SDK is installed."""
        return False
