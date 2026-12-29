"""The key a ``havn`` command on this machine signs in to the running server with.

``havn serve`` makes a new one each time it starts and keeps it in
``.havn/serve.key``, a file only the operating-system user who runs the server
can read. That person could stop the server and open the warehouse, so the key
gives nothing they do not have. It is accepted from this machine alone, never
through a proxy, and it ends with the server.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
import stat
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger("havn.server")

FILE = "serve.key"
PREFIX = "havn_local_"
#: What requests with the key are logged as. No account can have a space in its name.
USERNAME = "command line"

#: SHA-256 of the key of this process, or None: nothing signs in with a key.
_expected: bytes | None = None


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).digest()


def _keep_private(path: Path) -> bool:
    """Whether nobody else can read ``path``, after trying to see to it."""
    if sys.platform == "win32":
        try:
            done = subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{os.environ['USERNAME']}:F"],
                capture_output=True, timeout=15,
            )
            return done.returncode == 0
        except (OSError, KeyError, subprocess.SubprocessError):
            return False
    # Some mounted folders give every file the same rights, whatever is asked for.
    return not stat.S_IMODE(path.stat().st_mode) & 0o077


def create(project_dir: Path) -> bool:
    """Make the key of this process and write it for commands to find. False when it cannot be kept private."""
    global _expected
    drop(project_dir)
    path = Path(project_dir) / ".havn" / FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Never through a link or into a file somebody else has open.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as f:
            if not _keep_private(path):
                raise PermissionError("other users of this machine could read it")
            token = PREFIX + secrets.token_urlsafe(32)
            f.write(token)
    except OSError as e:
        path.unlink(missing_ok=True)
        logger.warning("No key for commands on this machine: %s. They need HAVN_TOKEN.", e)
        return False
    _expected = _digest(token)
    return True


def drop(project_dir: Path) -> None:
    """End the key of this process and remove its file."""
    global _expected
    _expected = None
    try:
        (Path(project_dir) / ".havn" / FILE).unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Could not remove .havn/%s: %s", FILE, e)


def read(project_dir: Path) -> str:
    """The key of the project's running server, or "" when this user may not have it."""
    path = Path(project_dir) / ".havn" / FILE
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, encoding="ascii") as f:
            return f.read(200).strip()
    except (OSError, ValueError):
        return ""


def presented(token: str) -> bool:
    return token.startswith(PREFIX)


def accepts(token: str, client: str | None, server: str | None, headers) -> bool:
    """Whether ``token`` is this server's key, sent straight from this machine."""
    import ipaddress

    if _expected is None or not hmac.compare_digest(_digest(token), _expected):
        return False
    if any(name in headers for name in ("forwarded", "x-forwarded-for", "x-real-ip", "x-forwarded-host")):
        return False
    try:
        # A server that listens on one address of the machine is reached from that same address.
        return client is not None and (ipaddress.ip_address(client).is_loopback or client == server)
    except ValueError:
        return False
