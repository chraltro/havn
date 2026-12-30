"""Checks of a model's @config header: keys, tags, snapshot and microbatch settings."""

from __future__ import annotations

import difflib
import re

from havn.engine.sql_analysis import (
    BATCH_SIZES,
    CONFIG_KEYS,
    HARD_DELETE_POLICIES,
    INCREMENTAL_STRATEGIES,
    MATERIALIZATIONS,
    ON_SCHEMA_CHANGE_POLICIES,
    SNAPSHOT_STRATEGIES,
    parse_config,
)

from .microbatch import parse_event_time
from .models import SQLModel, ValidationError


def _did_you_mean(value: str, options: set[str] | frozenset[str]) -> str:
    """A ``Did you mean 'x'?`` clause for a near miss, or "" when there is none."""
    close = difflib.get_close_matches(value.lower(), sorted(options), n=1, cutoff=0.6)
    return f" Did you mean '{close[0]}'?" if close else ""


# The settings that take one of a fixed set of values: the model attribute,
# what a message calls it, and the values.
_FIXED_VALUES = (
    ("materialized", "materialization", MATERIALIZATIONS),
    ("incremental_strategy", "incremental_strategy", INCREMENTAL_STRATEGIES),
    ("on_schema_change", "on_schema_change policy", ON_SCHEMA_CHANGE_POLICIES),
    ("strategy", "snapshot strategy", SNAPSHOT_STRATEGIES),
    ("hard_deletes", "hard_deletes policy", HARD_DELETE_POLICIES),
    ("batch_size", "batch_size", BATCH_SIZES),
)


class ConfigValueError(ValueError):
    """A model setting has a value havn does not know."""


def unknown_config_values(model: SQLModel) -> list[str]:
    """One message per setting of ``model`` whose value havn does not know.

    A setting the model's materialization does not use is checked too: a
    value no model could use is a typo wherever it stands.
    """
    problems = []
    for attr, label, allowed in _FIXED_VALUES:
        value = getattr(model, attr)
        if value is None or value in allowed:
            continue
        problems.append(
            f"Unknown {label} '{value}'.{_did_you_mean(value, allowed)}"
            f" Supported: {', '.join(sorted(allowed))}."
        )
    return problems


def unbounded_incremental(model: SQLModel) -> str | None:
    """Why ``model`` would add every row of its query again on each run, or None.

    ``delete+insert`` and ``merge`` replace rows by ``unique_key``. Without one
    they have nothing to replace by and add what the query returns, so a
    model that reads its whole source grew by the whole source on every run,
    and it ran every time. A filter, a watermark or a query that reads its
    own table bounds what is read; ``incremental_strategy=append`` says that
    adding is what is wanted.
    """
    if model.materialized != "incremental" or model.is_python or model.cdc_op:
        return None
    if model.incremental_strategy not in ("delete+insert", "merge"):
        return None
    if any(k.strip() for k in (model.unique_key or "").split(",")):
        return None
    if model.incremental_filter or model.watermark:
        return None
    text = f"{model.sql}\n{model.query}".lower()
    if "{this}" in text or model.full_name.lower() in text:
        return None
    return (
        "Incremental model has no unique_key, no watermark and no "
        "incremental_filter, so each run would add every row of its query "
        "again. Set unique_key=<column> to replace rows by key, or "
        "watermark=<column> to read only newer rows. If adding every row "
        "each time is what you want, say incremental_strategy=append."
    )


def check_config_values(model: SQLModel) -> None:
    """Refuse to build a model with an unknown value in its settings.

    An unknown ``incremental_strategy`` used to load the model with the
    default strategy, so ``mrege`` deleted and inserted without a word.
    """
    problems = unknown_config_values(model)
    if not problems and (unbounded := unbounded_incremental(model)):
        problems = [unbounded]
    if problems:
        raise ConfigValueError(" ".join(problems))


def _validate_config_values(models: list[SQLModel]) -> list[ValidationError]:
    """Report every setting whose value havn does not know."""
    return [
        ValidationError(model=model.full_name, severity="error", message=problem)
        for model in models
        for problem in unknown_config_values(model)
    ]


_INCREMENTAL_ONLY_KEYS = (
    "incremental_strategy", "incremental_filter", "partition_by", "watermark",
)


def _validate_config_keys(models: list[SQLModel]) -> list[ValidationError]:
    """Report `@config` keys that mean nothing, or nothing on this model.

    Discovery reads a fixed set of keys off the config dict and ignores the
    rest, so `materialised=table` used to build a view without a word of
    complaint, and any key from a newer version of havn (or a plain typo)
    did the same.
    """
    errors: list[ValidationError] = []
    for model in models:
        config = parse_config(model.sql)
        for key in config:
            if key in CONFIG_KEYS:
                continue
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=(
                    f"Unknown @config key '{key}'."
                    f"{_did_you_mean(key, CONFIG_KEYS)}"
                    f" Known keys: {', '.join(sorted(CONFIG_KEYS))}."
                ),
            ))

        policy = config.get("on_schema_change")
        if policy in ON_SCHEMA_CHANGE_POLICIES and config.get("materialized") != "incremental":
            errors.append(ValidationError(
                model=model.full_name,
                severity="warning",
                message=(
                    "on_schema_change only applies to incremental models; "
                    f"this model is materialized as "
                    f"'{config.get('materialized', 'view')}' and the policy is ignored"
                ),
            ))

        # unique_key is not listed: snapshots, live models and CDC apply
        # need it, and `havn diff` reads it for Python models.
        built_as = config.get("materialized", "view")
        if built_as in ("view", "table") and not model.live:
            ignored_keys = _INCREMENTAL_ONLY_KEYS
        elif built_as in ("snapshot", "ephemeral"):
            # Their own checks already refuse incremental_filter and watermark.
            ignored_keys = ("incremental_strategy", "partition_by")
        else:
            ignored_keys = ()
        for key in ignored_keys:
            if key in config:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="warning",
                    message=(
                        f"@config {key}= has no effect unless "
                        f"materialized=incremental; this model is materialized "
                        f"as '{built_as}' and the setting is ignored"
                    ),
                ))
    return errors


_TAG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def _validate_tags(models: list[SQLModel]) -> list[ValidationError]:
    """Report `@config tags=` entries that no `tag:` selector could match.

    Tags are free text on the way in, so `tags = daily finance` (a space
    instead of a comma) used to produce a single tag nobody would ever type
    at the command line. Identifier-shaped tags keep `tag:` selectors
    predictable, and a hyphen is allowed because job names use them.
    """
    errors: list[ValidationError] = []
    for model in models:
        for tag in getattr(model, "tags", []) or []:
            if not _TAG_RE.match(tag):
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=(
                        f"Invalid tag '{tag}' in @config tags=. Tags must be "
                        "identifiers (letters, digits, underscore, hyphen; "
                        "not starting with a digit) and separated by commas."
                    ),
                ))
    return errors


_SNAPSHOT_ONLY_KEYS = ("strategy", "updated_at", "check_cols", "hard_deletes")


def _validate_snapshot_config(models: list[SQLModel]) -> list[ValidationError]:
    """Check that a `materialized=snapshot` model can actually be merged.

    Every one of these is caught at execution time too, because the engine
    refuses to write history it cannot reason about. Catching them here means
    `havn check` says so before a run, rather than after the first table has
    already been built.
    """
    errors: list[ValidationError] = []
    for model in models:
        # A Python model has no @config header to read the raw keys from;
        # its settings are checked through the model's own attributes.
        config = {} if model.is_python else parse_config(model.sql)
        is_snapshot = model.materialized == "snapshot"

        if not is_snapshot:
            for key in _SNAPSHOT_ONLY_KEYS:
                if key in config:
                    errors.append(ValidationError(
                        model=model.full_name,
                        severity="warning",
                        message=(
                            f"@config {key}= only applies to a snapshot model; "
                            f"this model is materialized as '{model.materialized}' "
                            "and the setting is ignored"
                        ),
                    ))
            continue

        if not model.unique_key:
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=(
                    "Snapshot models need @config unique_key=<column> so a "
                    "source row can be matched against its own history."
                ),
            ))
        if model.strategy == "timestamp" and not model.updated_at:
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=(
                    "strategy=timestamp needs @config updated_at=<column>: the "
                    "engine compares that column against the stored valid_from "
                    "to decide whether a row changed."
                ),
            ))
        if model.updated_at and model.strategy != "timestamp":
            errors.append(ValidationError(
                model=model.full_name,
                severity="warning",
                message=(
                    "updated_at only applies to strategy=timestamp; this "
                    f"snapshot uses strategy={model.strategy} and the column "
                    "is ignored"
                ),
            ))
        if model.check_cols and model.strategy != "check":
            errors.append(ValidationError(
                model=model.full_name,
                severity="error",
                message=(
                    "check_cols only applies to strategy=check. Drop "
                    "check_cols, or switch the snapshot to strategy=check."
                ),
            ))
        for key in ("incremental_filter", "watermark"):
            if key in config:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=(
                        f"@config {key}= is not supported on a snapshot model. "
                        "A snapshot always reads the source's current state in "
                        "full and compares it against the history it already "
                        "holds; filtering the read would silently look like a "
                        "hard delete of every row that got filtered out."
                    ),
                ))
    return errors


_MICROBATCH_ONLY_KEYS = ("event_time", "batch_size", "begin", "lookback")


def _validate_microbatch_config(models: list[SQLModel]) -> list[ValidationError]:
    """Check that a microbatch model can be cut into windows.

    The engine refuses to run one it cannot window, so everything here is a
    pre-flight of the same rules. The point is that `havn check` answers
    before a backfill starts rather than after the first window.
    """
    errors: list[ValidationError] = []
    for model in models:
        config = parse_config(model.sql)
        is_microbatch = (
            model.materialized == "incremental"
            and model.incremental_strategy == "microbatch"
        )

        if not is_microbatch:
            for key in _MICROBATCH_ONLY_KEYS:
                if key in config:
                    errors.append(ValidationError(
                        model=model.full_name,
                        severity="warning",
                        message=(
                            f"@config {key}= only applies to "
                            "incremental_strategy=microbatch; this model uses "
                            f"'{model.incremental_strategy}' and the setting "
                            "is ignored"
                        ),
                    ))
            continue

        for key, what in (
            ("event_time", "the column each window is cut on"),
            ("batch_size", "one of hour, day, month, year"),
            ("begin", "the first window to process, as a date"),
        ):
            if not getattr(model, key):
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=(
                        f"incremental_strategy=microbatch needs @config "
                        f"{key}=: {what}."
                    ),
                ))
        if model.begin:
            try:
                parse_event_time(model.begin, "begin=")
            except Exception as e:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=str(e),
                ))
        raw_lookback = config.get("lookback")
        if raw_lookback is not None:
            try:
                if int(raw_lookback) < 0:
                    raise ValueError
            except ValueError:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=(
                        f"lookback must be a whole number of windows, not "
                        f"'{raw_lookback}'."
                    ),
                ))
        for key in ("incremental_filter", "watermark"):
            if key in config:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="error",
                    message=(
                        f"@config {key}= cannot be combined with "
                        "incremental_strategy=microbatch. The batch window is "
                        "already the filter; a second one would silently "
                        "narrow every window and leave gaps nothing refills."
                    ),
                ))
        for placeholder in ("{start}", "{end}"):
            if placeholder not in model.query:
                errors.append(ValidationError(
                    model=model.full_name,
                    severity="warning",
                    message=(
                        f"Microbatch model does not use {placeholder}. havn "
                        "does not add an event-time filter for you, so every "
                        "window would read the whole source and the last "
                        "window would win."
                    ),
                ))
    return errors


def validate_model_config(models: list[SQLModel]) -> list[ValidationError]:
    """The checks on what a model's `@config` header says, no catalog needed.

    The @config checks read a SQL file's header; a Python model's keys were
    checked against PYTHON_CONFIG_KEYS when it was discovered. Tags, the
    snapshot settings and the values a setting can take mean the same thing in
    both, so those run on both.
    """
    # That module reads this package's models.
    from havn.engine.live.graph import validate_live

    sql_models = [m for m in models if not m.is_python]
    errors = _validate_config_keys(sql_models)
    errors.extend(_validate_config_values(models))
    errors.extend(_validate_tags(models))
    errors.extend(_validate_snapshot_config(models))
    errors.extend(_validate_microbatch_config(sql_models))
    errors.extend(validate_live(sql_models, {m.full_name: parse_config(m.sql) for m in sql_models}))
    return errors
