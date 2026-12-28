"""Secrets management.

Loads secrets from .env file (never committed), makes them available to scripts
via environment variables. Masks secret values in logs and API responses.
"""

from __future__ import annotations

from havn.textio import read_project_text

import json
import os
import re
from pathlib import Path
from typing import Any


#: For the server alone. A project's .env is written through the API, and what is
#: in os.environ reaches every script, so these are never copied from one to the
#: other. (server/setup_guard.py reads the setup code from the file itself.)
OPERATOR_ONLY = frozenset({"HAVN_TRIPLETEX_URL", "HAVN_SETUP_CODE"})


# What a secret is called. A .env also holds hosts and user names, which are no
# secret and would leave holes in every message if they were taken out.
_SECRET_KEY = re.compile(r"PASS|PWD|SECRET|TOKEN|KEY|CREDENTIAL|AUTH", re.IGNORECASE)
# Shorter ones would also be found inside ordinary words and numbers.
_SHORTEST_KNOWN = 6
_known_values: set[str] = set()

_IN_CONNECTION_STRING = re.compile(
    # password=... quoted the way Postgres, MySQL and SQL do it, or up to the next space.
    r"""\b(password|passwd|pwd)=(?!\{|os\.)(?:''(?:\\.|[^'\\])+''|'(?:\\.|''|[^'\\])*'|"(?:\\.|[^"\\])*"|\S+?(?=["']?[:,;)]?(?:\s|$)))""",
    re.IGNORECASE,
)
_IN_URL = re.compile(r"(://[^\s:/@]+:)[^\s@/]+(?=@)")


def _remember(key: str, value: str) -> None:
    if len(value) >= _SHORTEST_KNOWN and _SECRET_KEY.search(key):
        _known_values.add(value)


def redact(text: str, *secrets: Any) -> str:
    """``text`` without passwords and tokens, for a log or a message somebody reads.

    A database driver repeats the whole connection string when it cannot
    connect, password included, and what a script says goes into the run log,
    which everyone with access to the project can read. Taken out are the
    ``secrets`` given, the ones this project's .env holds, and whatever stands
    as a password in a connection string or a URL.
    """
    if not text:
        return text
    given = {str(s) for s in secrets if s}
    for value in sorted(given | _known_values, key=len, reverse=True):
        text = text.replace(value, "***")
    text = _IN_CONNECTION_STRING.sub(r"\1=***", text)
    return _IN_URL.sub(r"\1***", text)


def redact_result(result: dict) -> dict:
    """What a script or a notebook cell came back with, its texts redacted."""
    for key in ("error", "log_output", "text"):
        if isinstance(result.get(key), str):
            result[key] = redact(result[key])
    for output in result.get("outputs") or []:
        if isinstance(output, dict):
            redact_result(output)
    return result


def load_env(project_dir: Path) -> dict[str, str]:
    """Load secrets from .env file into os.environ. Returns loaded keys."""
    env_path = project_dir / ".env"
    loaded: dict[str, str] = {}
    if not env_path.exists():
        return loaded
    try:
        text = read_project_text(env_path)
    except PermissionError:
        from havn.engine.governance.viewer import run_by_agent

        # A command of the sidebar's agent: the file is kept from it, and what
        # it runs (query, tables, ls) needs none of it.
        if run_by_agent():
            return loaded
        raise

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        # Strip surrounding quotes
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key not in OPERATOR_ONLY:
            os.environ[key] = value
        _remember(key, value)
        loaded[key] = value

    return loaded


def list_secrets(project_dir: Path) -> list[dict]:
    """List secret keys from .env (values are never returned)."""
    env_path = project_dir / ".env"
    secrets = []
    if not env_path.exists():
        return secrets

    for line in read_project_text(env_path).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        secrets.append({
            "key": key,
            "is_set": bool(value),
            "masked_value": _mask(value),
        })

    return secrets


def set_secret(project_dir: Path, key: str, value: str) -> None:
    """Set or update a secret in .env file.

    Raises ValueError for what a line of the file cannot hold.
    """
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", key):
        raise ValueError("A secret's name has letters, digits and underscores only.")
    if "\0" in value:
        raise ValueError("The value has a character a secret cannot hold.")
    value = one_line(value)
    env_path = project_dir / ".env"
    lines: list[str] = []
    found = False

    if env_path.exists():
        for line in read_project_text(env_path).splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                existing_key = stripped.split("=", 1)[0].strip()
                if existing_key == key:
                    lines.append(f'{key}="{value}"')
                    found = True
                    continue
            lines.append(line)

    if not found:
        lines.append(f'{key}="{value}"')

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    # Restrict file permissions to owner-only (no effect on Windows)
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass
    _remember(key, value)
    if key not in OPERATOR_ONLY:
        os.environ[key] = value


def one_line(value: str) -> str:
    """A pasted value on one line: a key file in JSON is the same without its line breaks."""
    if "\n" not in value and "\r" not in value:
        return value
    value = value.strip()
    if "\n" not in value and "\r" not in value:
        return value
    try:
        return json.dumps(json.loads(value))
    except ValueError:
        raise ValueError(
            "The value has more than one line. Save it in a file and give the path instead."
        ) from None


def delete_secret(project_dir: Path, key: str) -> bool:
    """Delete a secret from .env file. Returns True if found."""
    env_path = project_dir / ".env"
    if not env_path.exists():
        return False

    lines: list[str] = []
    found = False
    for line in read_project_text(env_path).splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            existing_key = stripped.split("=", 1)[0].strip()
            if existing_key == key:
                found = True
                continue
        lines.append(line)

    if found:
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        if key not in OPERATOR_ONLY:
            os.environ.pop(key, None)

    return found


def _mask(value: str) -> str:
    """Mask a secret value for display.

    Reveals nothing but the length. The previous form kept the first and last
    two characters, which for short or structured secrets (prefixed API keys,
    PINs, four-character tokens) is a meaningful chunk of the plaintext -- and
    it is returned by GET /api/secrets.
    """
    if not value:
        return "(empty)"
    return "*" * 8 + f" ({len(value)} chars)"


def mask_output(text: str, project_dir: Path) -> str:
    """Mask any secret values that appear in text output."""
    env_path = project_dir / ".env"
    if not env_path.exists():
        return text

    for line in read_project_text(env_path).splitlines():
        line_stripped = line.strip()
        if not line_stripped or line_stripped.startswith("#") or "=" not in line_stripped:
            continue
        _, _, value = line_stripped.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if len(value) >= 4:  # Only mask non-trivial values
            text = text.replace(value, "***")

    return text


ENV_TEMPLATE = """\
# Secrets for havn project
# This file should NEVER be committed to version control.
# Add your API keys, database passwords, etc. here.
# Reference them in project.yml as ${VARIABLE_NAME}
#
# Example:
# POSTGRES_USER="myuser"
# POSTGRES_PASSWORD="mypassword"
# API_KEY="sk-..."
#
# Alerts (uncomment in project.yml to enable):
# SLACK_WEBHOOK="https://hooks.slack.com/services/..."
# ALERT_WEBHOOK_URL="https://your-webhook.example.com/alerts"
#
# Environments: use `havn env use prod` to switch database targets
# PROD_DATABASE_PATH="warehouse_prod.duckdb"
"""
