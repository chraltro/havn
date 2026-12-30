"""How a ``havn`` command talks to the ``havn serve`` that has the warehouse open.

The server is found through ``.havn/serve.json``, or, for a command run by the
sidebar's agent, through the environment that agent was given. A person's
command sends the API token in ``HAVN_TOKEN``, or else the key the server left
for the user who runs it (server_key.py); the agent's sends its own credential, and says that an agent is asking (which turns off every
exemption from masking).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

from havn.engine import server_key
from havn.engine.governance.viewer import AGENT_HEADER, AGENT_TOKEN_ENV, AGENT_URL_ENV, run_by_agent
from havn.textio import read_project_text

SIGN_IN_HINT = (
    "The running server has sign-in on. Run the command as the user who started the server, or make a token "
    "in the web UI under Settings > Tokens and set HAVN_TOKEN to it."
)


def pid_alive(pid: int) -> bool:
    """Return True if the given PID names a live process, False otherwise.

    Used to detect stale ``.havn/serve.json`` lockfiles when a `havn serve`
    process was SIGKILL'd or crashed without running its finally-block
    cleanup.
    """
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # On Windows, os.kill(pid, 0) raises OSError with errno EINVAL for
        # signal 0; use the OpenProcess + GetExitCodeProcess Win32 dance via
        # ctypes. STILL_ACTIVE is 259.
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) == 0:
                    return False
                return exit_code.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            # If the introspection itself errors, assume alive (safer to
            # attempt HTTP than to delete a possibly-valid lockfile).
            return True
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            # Process exists but is owned by another user.
            return True
        except OSError:
            return False


def agent_server() -> str:
    """The address the sidebar's agent was given, or ""."""
    return os.environ.get(AGENT_URL_ENV, "").rstrip("/") if run_by_agent() else ""


def address(project_dir: Path) -> tuple[str, int] | None:
    """(host, port) of a live ``havn serve`` for this project, from its serve.json."""
    try:
        info = json.loads(read_project_text(Path(project_dir) / ".havn" / "serve.json"))
        if info.get("project", str(Path(project_dir).resolve())) != str(Path(project_dir).resolve()):
            return None  # copied from a project that has a server
        pid = info.get("pid")
        if pid is not None and not pid_alive(int(pid)):
            return None
        return info.get("host") or "127.0.0.1", int(info.get("port", 3000))
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def running(project_dir: Path) -> dict | None:
    """The serve.json of a ``havn serve`` that answers now, other than this process, or None.

    The process id alone does not say so: after a crash in a container the
    next process often gets the same one.
    """
    found = address(project_dir)
    if found is None:
        return None
    try:
        info = json.loads(read_project_text(Path(project_dir) / ".havn" / "serve.json"))
        if info.get("pid") == os.getpid():
            return None
        with open_request(urllib.request.Request(base_url(*found) + "/api/health"), 3) as answer:
            return info if "boot" in json.loads(answer.read()) else None
    except (OSError, ValueError, AttributeError):
        return None


def base_url(host: str, port: int) -> str:
    # A server that listens on every address answers on loopback.
    host = {"0.0.0.0": "127.0.0.1", "::": "::1", "": "127.0.0.1"}.get(host, host)
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


def find(project_dir: Path) -> str | None:
    """The base address of the server that has this project's warehouse open, or None."""
    given = agent_server()
    if given:
        return given
    found = address(project_dir)
    return base_url(*found) if found else None


def headers(project_dir: Path, *, agent: bool | None = None) -> dict[str, str]:
    """What to send with a request. ``agent`` says who asks; None: whoever runs this process."""
    out = {"Content-Type": "application/json"}
    if run_by_agent() if agent is None else agent:
        out[AGENT_HEADER] = "1"
    if run_by_agent():
        token = os.environ.get(AGENT_TOKEN_ENV, "")
    else:
        token = os.environ.get("HAVN_TOKEN", "") or server_key.read(project_dir)
    if token:
        out["Authorization"] = f"Bearer {token}"
    return out


def open_request(req: urllib.request.Request, timeout: float):
    """``urlopen``, never through a proxy from the environment: the server is on this machine."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)


def error_message(body: str, status: int) -> str:
    """The message in an error answer, with what to do about a missing sign-in."""
    text = body
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if isinstance(data, dict):
        text = next((data[k] for k in ("detail", "message", "error") if isinstance(data.get(k), str) and data[k]), body)
    if status == 401 and not run_by_agent():
        text = SIGN_IN_HINT if not os.environ.get("HAVN_TOKEN") else "HAVN_TOKEN was refused: it has expired or was revoked."
    return text
