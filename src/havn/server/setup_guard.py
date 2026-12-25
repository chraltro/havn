"""Who may create the first account of a server started with ``--auth``.

By default the first caller of ``POST /api/auth/setup`` becomes the admin,
which is fine on a machine only its owner can reach. Two environment
variables close that window on a server others can reach:

- ``HAVN_SETUP_CODE``: the caller must also send this code.
- ``HAVN_SETUP=off``: nobody can; accounts come from ``havn users create``.

The code is taken out of ``os.environ`` when it is read, so a project's
scripts, which run in this process or inherit its environment, do not see it.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass, field
from pathlib import Path

MIN_CODE_LENGTH = 12

CODE_VAR = "HAVN_SETUP_CODE"
SWITCH_VAR = "HAVN_SETUP"

_ON = ("", "on", "1", "true", "yes")
_OFF = ("off", "0", "false", "no")


class SetupGuardError(ValueError):
    """A setting that cannot be used. The message never holds the code."""


@dataclass(frozen=True)
class SetupGuard:
    closed: bool = False
    code: str | None = field(default=None, repr=False)

    def accepts(self, given: str | None) -> bool:
        if self.code is None:
            return True
        return hmac.compare_digest(self.code.encode(), (given or "").encode("utf-8", "replace"))


_guard = SetupGuard()
_loaded = False


def configure(project_dir: Path) -> SetupGuard:
    """Read the settings from the environment and ``.env``; once per process.

    Raises :class:`SetupGuardError` for a code that is too short or a
    ``HAVN_SETUP`` that says neither on nor off: a server that was meant to be
    closed must not start open.
    """
    global _guard, _loaded
    from havn.engine.secrets import load_env

    dotenv = load_env(project_dir)
    code = os.environ.pop(CODE_VAR, None)
    code = dotenv.get(CODE_VAR, code)
    if code is None and _loaded:
        return _guard
    switch = os.environ.get(SWITCH_VAR, "").strip().lower()
    if switch not in _ON + _OFF:
        raise SetupGuardError(f"{SWITCH_VAR} must be on or off")
    code = (code or "").strip() or None
    if code is not None and len(code) < MIN_CODE_LENGTH:
        raise SetupGuardError(f"{CODE_VAR} must be at least {MIN_CODE_LENGTH} characters")
    _guard = SetupGuard(closed=switch in _OFF, code=code)
    _loaded = True
    return _guard


def current() -> SetupGuard:
    return _guard


def reset() -> None:
    """Forget the settings (tests start several servers in one process)."""
    global _guard, _loaded
    _guard, _loaded = SetupGuard(), False
