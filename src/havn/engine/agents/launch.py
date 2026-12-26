"""How the sidebar starts a coding agent: its environment, and which files its shell may open."""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from havn.engine.agents import confine
from havn.engine.governance.viewer import AGENT_ENV, AGENT_TOKEN_ENV, AGENT_URL_ENV

logger = logging.getLogger("havn.agents")

#: What an agent's own command line signs in or finds its model with. A key for
#: it may be kept in the project's .env; every other name in there is a secret
#: of the data platform's and not the agent's business.
_OWN_SETTINGS = ("ANTHROPIC_", "CLAUDE_", "OPENAI_", "CODEX_", "GEMINI_", "GOOGLE_")

#: Folders of a project that hold data, not work: backups, snapshots, exports,
#: and all that havn keeps for itself (uploads, sessions, parquet copies).
_DATA_DIRS = ("_backups", "_snapshots", "output")
_OPEN_STATE_FILES = {"README.md", "serve.json", ".gitignore"}
_DATABASE_FILE = re.compile(r"\.(?:duckdb|ddb|ducklake)(?:\.|$)|\.wal$", re.IGNORECASE)
_ENV_EXAMPLE = re.compile(r"\.(?:example|sample|template|dist)$", re.IGNORECASE)
_NOT_SEARCHED = {"node_modules", ".git", ".venv", "venv", "__pycache__"}

#: What an agent's command line keeps for itself under the home directory:
#: sign-in, settings, stored conversations, caches.
_HOME_STATE = (".claude", ".claude.json", ".codex", ".gemini", ".cache", ".config", ".npm", ".local/state")
_HOME_STATE_VARS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME")

#: Folders a project may lack and an agent may be asked to put something in. One
#: made while the agent runs would be out of its reach (see confine.py).
_PROJECT_DIRS = ("transform", "ingest", "export", "macros", "metrics", "contracts", "orchestration",
                 "notebooks", "seeds", "tests")


@dataclass
class Launch:
    """What one run of the agent's command line gets besides its arguments."""

    env: dict[str, str]
    #: See confine.restrict; None where the system cannot hold a process to rules.
    rules: dict[str, str] | None = None

    @property
    def confined(self) -> bool:
        return self.rules is not None

    def command(self, cmd: list[str]) -> list[str]:
        return confine.wrapped(cmd, self.rules) if self.rules is not None else cmd


def can_confine() -> bool:
    return confine.abi_version() >= 1


def agent_env(project_dir: Path, *, url: str = "", token: str = "", temp_dir: Path | None = None) -> dict[str, str]:
    """The server's environment without the project's secrets, and with the way to read through the server."""
    from havn.engine.secrets import OPERATOR_ONLY, list_secrets

    env = dict(os.environ)
    try:
        names = {s["key"] for s in list_secrets(Path(project_dir))}
    except OSError:
        names = set()
    # The operator's own token would read as the operator, unmasked.
    for name in names | OPERATOR_ONLY | {"HAVN_TOKEN"}:
        if not name.startswith(_OWN_SETTINGS):
            env.pop(name, None)
    env[AGENT_ENV] = "1"
    if url and token:
        env[AGENT_URL_ENV], env[AGENT_TOKEN_ENV] = url, token
    if temp_dir is not None:
        env["TMPDIR"] = env["CLAUDE_CODE_TMPDIR"] = str(temp_dir)
    # `havn` is not on the PATH of a server started from its virtualenv by path.
    if shutil.which("havn", path=env.get("PATH")) is None:
        for start in (sys.argv[0] if sys.argv else "", sys.executable):
            folder = os.path.dirname(os.path.abspath(start)) if start else ""
            if folder and shutil.which("havn", path=folder):
                env["PATH"] = os.pathsep.join(p for p in (env.get("PATH"), folder) if p)
                break
    return env


def data_paths(project_dir: Path, config=None) -> list[Path]:
    """Files and folders that hold table values or secrets, and that no agent has a reason to open itself."""
    root = Path(project_dir)
    found: set[Path] = {root / name for name in _DATA_DIRS if (root / name).exists()}
    try:
        entries = list(root.iterdir())
    except OSError:
        entries = []
    found |= {p for p in entries if p.name.startswith(".env") and not _ENV_EXAMPLE.search(p.name)}
    state = root / ".havn"
    if state.is_dir():
        found |= {p for p in state.iterdir() if p.name not in _OPEN_STATE_FILES}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _NOT_SEARCHED and Path(folder, d) not in found]
        found |= {Path(folder, f) for f in files if _DATABASE_FILE.search(f)}

    databases = [getattr(config, "database", None)] if config is not None else []
    databases = [vars(d) for d in databases if d is not None]
    databases += [env.database or {} for env in (getattr(config, "environments", None) or {}).values()]
    for database in databases:
        for key in ("path", "catalog", "data_path"):
            value = str(database.get(key) or "")
            if not value or "://" in value or value.startswith("postgres"):
                continue
            path = (root / value.removeprefix("ducklake:")).resolve()
            # DuckDB puts its log and its spill folder beside the file, by its name.
            if path.parent.is_dir():
                found |= {p for p in path.parent.iterdir() if p.name == path.name or p.name.startswith(path.name + ".")}
    return sorted(p for p in found if p.exists())


def file_rules(project_dir: Path, config, *, writes_project: bool, open_dirs: list[Path]) -> dict[str, str]:
    """Rules for :func:`confine.restrict`.

    Where the agent has no business changing the project (ask and review mode)
    it can write only to ``open_dirs`` and to what its own command line keeps
    under the home directory. Nowhere may it open the data files.
    """
    rules: dict[str, str] = {}
    if not writes_project:
        rules["/"] = "read"
        rules["/dev"] = "all"
        home = Path.home()
        own = [home / name for name in _HOME_STATE]
        own += [Path(os.environ[name]) for name in _HOME_STATE_VARS if os.environ.get(name)]
        rules.update({str(p): "all" for p in own if p.exists()})
        rules[str(project_dir)] = "read"
    rules.update({str(p): "all" for p in open_dirs})
    rules.update({str(p): "none" for p in data_paths(project_dir, config)})
    return rules


def make_project_dirs(project_dir: Path) -> list[Path]:
    """The usual project folders that were missing, now made. Give them to :func:`drop_empty_dirs` afterwards."""
    made = []
    for name in _PROJECT_DIRS:
        path = Path(project_dir) / name
        try:
            path.mkdir()
            made.append(path)
        except OSError:
            continue
    return made


def drop_empty_dirs(paths: list[Path]) -> None:
    for path in paths:
        try:
            path.rmdir()
        except OSError:  # the agent put something in it
            continue
