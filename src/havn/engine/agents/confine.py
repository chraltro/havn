"""Keep a coding agent's shell away from the warehouse file and the secrets.

The agent runs as the server's own OS user, so file permissions do not stop it
from copying ``warehouse.duckdb`` or reading ``.env``. Linux can: Landlock
(kernel 5.13 and newer) lets a process give up access to files for itself and
everything it starts, without root and without a package.

Landlock has only "allow" rules, and a rule covers everything below a
directory. To keep one file back, everything beside it is allowed by name. So a
file made later beside a path that is kept back, or in a directory above it, is
out of reach too, until the agent is started again.

This file is also the wrapper that is run in front of the agent's command,
``python -I confine.py '<rules>' <command...>``, and so it uses the standard
library alone. Applying the rules between fork and exec inside the server
would run Python in a forked copy of a process with many threads.
"""

from __future__ import annotations

import ctypes
import errno
import json
import os
import stat
import sys

_CREATE_RULESET, _ADD_RULE, _RESTRICT_SELF = 444, 445, 446
_RULE_PATH_BENEATH = 1
_PR_SET_NO_NEW_PRIVS, _PR_CAPBSET_DROP = 38, 24
_CAP_SYS_ADMIN, _CAP_PERFMON = 21, 38

_EXECUTE, _WRITE_FILE, _READ_FILE, _READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
_MAKE_BLOCK = 1 << 11
_ALL_V1 = (1 << 13) - 1
_REFER, _TRUNCATE = 1 << 13, 1 << 14
#: What a rule on a file, not a directory, may name.
_ON_FILES = _EXECUTE | _WRITE_FILE | _READ_FILE | _TRUNCATE
_READING = _EXECUTE | _READ_FILE | _READ_DIR


class _Ruleset(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


class _PathRule(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def _libc():
    return ctypes.CDLL(None, use_errno=True)


def abi_version() -> int:
    """The kernel's Landlock version, 0 where there is none (other systems, old kernels, switched off)."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        version = _libc().syscall(_CREATE_RULESET, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    except Exception:
        return 0
    return max(0, version)


def _check(result: int, what: str) -> int:
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, f"{what}: {os.strerror(code)}")
    return result


def _drop_capabilities(libc) -> None:
    """Without these, root in the agent's shell cannot read another process's environment past the rules.

    The kernel lets CAP_PERFMON or CAP_SYS_ADMIN do that before it asks
    Landlock. Dropped from the set a later exec may hand out; for a server that
    does not run as root there is nothing to drop and the call fails harmlessly.
    """
    for cap in (_CAP_SYS_ADMIN, _CAP_PERFMON):
        libc.prctl(_PR_CAPBSET_DROP, cap, 0, 0, 0)


def restrict(rules: dict[str, str]) -> None:
    """Hold this process, and all it starts, to ``{path: "none" | "read" | "all"}``.

    The nearest rule at or above a path decides; a path under no rule is "all".
    """
    version = abi_version()
    if version < 1:
        raise OSError(errno.ENOSYS, "Landlock is not available")
    everything = _ALL_V1 | (_REFER if version >= 2 else 0) | (_TRUNCATE if version >= 3 else 0)
    # A device node made or opened by root would be the disk under the files.
    usable = everything & ~_MAKE_BLOCK
    levels = {"none": 0, "read": _READING, "all": usable}
    libc = _libc()
    attr = _Ruleset(everything)
    ruleset = _check(libc.syscall(_CREATE_RULESET, ctypes.byref(attr), ctypes.c_size_t(ctypes.sizeof(attr)),
                                  ctypes.c_uint32(0)), "landlock_create_ruleset")

    access_at = {os.path.realpath(p): levels[level] for p, level in rules.items()}
    for name in os.listdir("/dev"):
        device = os.path.join("/dev", name)
        try:
            if stat.S_ISBLK(os.lstat(device).st_mode):
                access_at[device] = 0
        except OSError:
            continue

    def allow(path: str, access: int) -> None:
        try:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
        except OSError:
            return
        try:
            mode = os.fstat(fd).st_mode
            if stat.S_ISLNK(mode):  # what it points to is judged where it really is
                return
            if not stat.S_ISDIR(mode):
                access &= _ON_FILES
            if not access:
                return
            rule = _PathRule(access, fd)
            _check(libc.syscall(_ADD_RULE, ctypes.c_int(ruleset), ctypes.c_int(_RULE_PATH_BENEATH),
                                ctypes.byref(rule), ctypes.c_uint32(0)), f"landlock_add_rule {path}")
        finally:
            os.close(fd)

    def walk(path: str, access: int) -> None:
        access = access_at.get(path, access)
        inside = path.rstrip("/") + "/"
        below = [level for p, level in access_at.items() if p != path and p.startswith(inside)]
        if all(level & access == access for level in below):
            # Nothing further down is to have less, so one rule covers it; what
            # is to have more gets its own.
            allow(path, access)
            if not any(level != access for level in below):
                return
        else:
            # Listing it is harmless; anything more would reach what is kept back below.
            allow(path, _READ_DIR)
        try:
            names = os.listdir(path)
        except OSError:
            return
        for name in names:
            walk(inside + name, access)

    walk("/", usable)
    _drop_capabilities(libc)
    _check(libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "no_new_privs")
    _check(libc.syscall(_RESTRICT_SELF, ctypes.c_int(ruleset), ctypes.c_uint32(0)), "landlock_restrict_self")
    os.close(ruleset)


def wrapped(cmd: list[str], rules: dict[str, str]) -> list[str]:
    """``cmd`` run through this file, so that it starts with the rules in force."""
    return [sys.executable, "-I", os.path.abspath(__file__), json.dumps(rules), *cmd]


if __name__ == "__main__":
    try:
        restrict(json.loads(sys.argv[1]))
    except OSError as e:
        # Never run it without the rules it was promised to run under.
        sys.exit(f"The agent was not started: its access to files could not be limited ({e})")
    try:
        os.execvp(sys.argv[2], sys.argv[2:])
    except OSError as e:
        sys.exit(f"{sys.argv[2]}: {e.strerror}")
