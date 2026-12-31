"""The ``simple_view:`` section and ``ai.wizard:`` settings of project.yml.

.. code-block:: yaml

    simple_view:
      enabled: true
      default_view: simple      # simple | engineer
      locale: en                # en | nb
      showcase: false           # true = for showing havn to others: no sample sources, no "test server" marks
    ai:
      provider: agent
      wizard:
        router_model: claude-haiku-5-5
        builder_model: claude-opus-5-5
        router_effort: low      # low | medium | high | xhigh | max, for Claude Code
        builder_effort: low
        router_timeout: 60
        builder_timeout: 300
        builder_max_tokens: 12000
        max_repair_rounds: 2
        sample_rows: 5
        monthly_token_cap: 0    # 0 = no cap
        share_results: true     # results may be sent: figures of an answer, what the model looks up, lists of values

Read from ``config._raw`` with a default for every absent key, so a project
without these sections loads and the simple view is simply off.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from havn import yamlio
from havn.engine.ai.config import AGENT_CLIS, parse_ai_config
from havn.engine.ai.providers import EFFORTS
from havn.engine.utils import as_bool

LOCALES = ("nb", "en")
#: What somebody chooses between for working out an answer. project.yml takes any other name too.
MODELS = ("claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2")
#: No option of the command line it is handed to.
MODEL_NAME = r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,99}$"
VIEWS = ("simple", "engineer")
TIERS = ("router", "builder")


class WizardConfigError(ValueError):
    """The simple view settings are invalid."""


@dataclass(frozen=True)
class WizardConfig:
    enabled: bool = False
    default_view: str = "engineer"
    locale: str = "en"
    showcase: bool = False
    router_model: str = "claude-haiku-5-5"
    builder_model: str = "claude-opus-5-5"
    router_effort: str = "low"
    builder_effort: str = "low"
    router_timeout: float = 60.0
    builder_timeout: float = 300.0
    builder_max_tokens: int = 12000
    max_repair_rounds: int = 2
    sample_rows: int = 5
    monthly_token_cap: int = 0
    share_results: bool = True

    def public(self) -> dict:
        """What ``GET /api/simple/config`` may say: three keys, nothing else."""
        return {"enabled": self.enabled, "default_view": self.default_view, "locale": self.locale}


def _num(raw: dict, key: str, default, kind):
    value = raw.get(key, default)
    try:
        value = kind(value)
    except (TypeError, ValueError):
        raise WizardConfigError(f"ai.wizard.{key} must be a number, got {value!r}") from None
    if value < 0:
        raise WizardConfigError(f"ai.wizard.{key} must not be negative")
    return value


def _effort(raw: dict, key: str, default: str) -> str:
    level = str(raw.get(key) or default).strip().lower()
    if level not in EFFORTS:
        raise WizardConfigError(f"ai.wizard.{key} must be one of {', '.join(EFFORTS)}, got {raw[key]!r}")
    return level


def parse_wizard_config(raw: dict | None) -> WizardConfig:
    """Build the settings from the whole raw project.yml mapping."""
    raw = raw or {}
    sv = raw.get("simple_view") or {}
    if not isinstance(sv, dict):
        raise WizardConfigError("simple_view: must be a mapping")
    ai = raw.get("ai") or {}
    wz = (ai.get("wizard") if isinstance(ai, dict) else None) or {}
    if not isinstance(wz, dict):
        raise WizardConfigError("ai.wizard: must be a mapping")
    view = str(sv.get("default_view") or "engineer").strip().lower()
    if view not in VIEWS:
        raise WizardConfigError(f"simple_view.default_view must be one of {', '.join(VIEWS)}")
    locale = str(sv.get("locale") or "en").strip().lower()
    if locale not in LOCALES:
        raise WizardConfigError(f"simple_view.locale must be one of {', '.join(LOCALES)}")
    base = WizardConfig()
    return WizardConfig(
        enabled=as_bool(sv.get("enabled"), False),
        default_view=view,
        locale=locale,
        showcase=as_bool(sv.get("showcase"), False),
        router_model=str(wz.get("router_model") or base.router_model),
        builder_model=str(wz.get("builder_model") or base.builder_model),
        router_effort=_effort(wz, "router_effort", base.router_effort),
        builder_effort=_effort(wz, "builder_effort", base.builder_effort),
        router_timeout=_num(wz, "router_timeout", base.router_timeout, float) or base.router_timeout,
        builder_timeout=_num(wz, "builder_timeout", base.builder_timeout, float) or base.builder_timeout,
        builder_max_tokens=_num(wz, "builder_max_tokens", base.builder_max_tokens, int) or base.builder_max_tokens,
        max_repair_rounds=_num(wz, "max_repair_rounds", base.max_repair_rounds, int),
        sample_rows=_num(wz, "sample_rows", base.sample_rows, int),
        monthly_token_cap=_num(wz, "monthly_token_cap", base.monthly_token_cap, int),
        share_results=as_bool(wz.get("share_results"), base.share_results),
    )


def load_wizard_config(config: Any) -> WizardConfig:
    """From a loaded ProjectConfig (its ``_raw`` mapping)."""
    return parse_wizard_config(getattr(config, "_raw", None) or {})


def wizard_ai_config(config: Any, tier: str, wizard: WizardConfig):
    """The project's ``ai:`` settings with the wizard's model and limits for ``tier``.

    A project that names no provider gets Claude Code. ``havn ask`` picks the
    Anthropic API when it finds a key, and another CLI when Claude Code is not
    installed; here the default models are Claude's, and which account pays is
    for project.yml to say, so neither happens.
    """
    raw = dict((getattr(config, "_raw", None) or {}).get("ai") or {})
    named = str(raw.get("provider") or "").strip().lower()
    if not named and not raw.get("base_url") and not raw.get("api_key_env"):
        named = raw["provider"] = "agent"
    if named == "agent" and not raw.get("agent"):
        raw["agent"] = "claude"
    ai = parse_ai_config(raw)
    models = raw.get("wizard") or {}
    model = wizard.router_model if tier == "router" else wizard.builder_model
    if ai.provider == "agent" and ai.agent in AGENT_CLIS and ai.agent != "claude":
        # The wizard's default models are Claude's, which another vendor's CLI refuses.
        model = str(models.get(f"{tier}_model") or raw.get("model") or "")
    if tier == "router":
        return dataclasses.replace(ai, model=model, timeout=wizard.router_timeout)
    return dataclasses.replace(ai, model=model, timeout=wizard.builder_timeout, max_tokens=wizard.builder_max_tokens)


def provider_name(config: Any) -> dict:
    """Which language model service the simple view uses, for an administrator to read."""
    ai = wizard_ai_config(config, "router", load_wizard_config(config))
    if ai.provider != "agent":
        return {"provider": ai.provider, "name": urlparse(ai.base_url).hostname or ai.provider, "ready": bool(ai.api_key) or ai.is_local}

    names = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI"}
    # Claude Code is started without a key, so it is always its own sign-in. The other two take one they find.
    keyed = {"codex": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}.get(ai.agent)
    return {"provider": "agent", "name": names[ai.agent], "ready": shutil.which(ai.agent) is not None,
            "own_sign_in": not (keyed and os.environ.get(keyed))}


def provider_for(tier: str, config: Any, wizard: WizardConfig | None = None):
    """The language model provider for ``tier`` (``router`` or ``builder``).

    The project's ``ai:`` settings decide the provider, Claude Code when they
    name none; the wizard settings decide model, effort, timeout and, for the
    builder, the output budget.
    """
    from havn.engine.ai.providers import provider_from_config

    if tier not in TIERS:
        raise WizardConfigError(f"unknown tier {tier!r}")
    wizard = wizard or load_wizard_config(config)
    provider = provider_from_config(wizard_ai_config(config, tier, wizard))
    provider.effort = wizard.router_effort if tier == "router" else wizard.builder_effort
    return provider


def model_name(config: Any) -> str | None:
    """"Claude" when that is what the project uses; another model is called the language model."""
    ai = wizard_ai_config(config, "builder", load_wizard_config(config))
    return "Claude" if ai.provider == "anthropic" or (ai.provider == "agent" and ai.agent == "claude") else None


def _called(model: str) -> str:
    """``claude-haiku-5-5`` as "Haiku 5.5". Another name is said as it is."""
    found = re.fullmatch(r"claude-([a-z]+)-(\d+)-(\d+)", model)
    return f"{found[1].title()} {found[2]}.{found[3]}" if found else model


def model_choice(config: Any) -> dict:
    """The model that works out answers and how much it thinks, with what there is to choose between.

    ``models`` is empty where another service than Claude is used: its names are not known here.
    """
    wizard = load_wizard_config(config)
    known = MODELS if model_name(config) else ()
    model = wizard_ai_config(config, "builder", wizard).model
    offered = dict.fromkeys([*known, model] if known and model else known)
    return {"model": model, "effort": wizard.builder_effort, "efforts": list(EFFORTS),
            "models": [{"id": m, "name": _called(m)} for m in offered]}


def set_model_choice(project_dir: Path, model: str, effort: str) -> None:
    """Write both under ``ai: wizard:`` in project.yml."""
    with yamlio.edit_yaml(Path(project_dir) / "project.yml") as raw:
        for key in ("ai", "wizard"):
            if not isinstance(raw.get(key), dict):
                raw[key] = {}
            raw = raw[key]
        yamlio.set_value(raw, "builder_model", model)
        yamlio.set_value(raw, "builder_effort", effort)
