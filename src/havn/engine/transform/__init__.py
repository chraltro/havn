"""SQL transformation engine.

Parses SQL files with config comments, builds a DAG, executes in dependency order.
Handles change detection via content hashing, incremental models, data quality
assertions, auto-profiling, freshness monitoring, and parallel execution.

This package re-exports all public symbols so existing imports continue to work:
    from havn.engine.transform import run_transform, discover_models, SQLModel, ...
"""

from __future__ import annotations

# Shadow bind pass
from .bind import (
    BindError,
    BindResult,
    ancestor_closure,
    bind_models,
)

# Execution
from .build_helpers import resolve_query

# Persisted model column schemas
from .columns import (
    load_model_columns,
    save_model_columns,
)
from .discovery import (
    build_dag,
    build_dag_tiers,
    discover_all_models,
    discover_models,
    discover_package_models,
)

# Discovery and DAG
from .discovery import (
    compute_upstream_hash as compute_upstream_hash,
)
from .discovery import (
    has_changed as has_changed,
)
from .discovery import (
    update_state as update_state,
)
from .execution import (
    execute_incremental as execute_incremental,
)
from .execution import (
    execute_model,
)
from .execution import (
    execute_single_model as execute_single_model,
)

# Analysis, validation, lineage, freshness
from .freshness import check_freshness

# Ephemeral model inlining
from .inline import (
    EphemeralInlineError,
    cte_name_for,
    inline_ephemeral,
)
from .lineage import extract_column_lineage, impact_analysis
from .microbatch import (
    BatchRange,
    MicrobatchError,
    compute_batch_windows,
    execute_microbatch,
    parse_event_time,
    shift_batch,
    substitute_batch_window,
    truncate_to_batch,
)

# Data models
from .models import (
    AssertionResult,
    ModelResult,
    ProfileResult,
    SQLModel,
    ValidationError,
)
from .models import (
    hash_content as hash_content,
)

# Orchestration
from .orchestration import (
    run_transform,
)

# Data quality and profiling
from .quality import (
    evaluate_assertion as evaluate_assertion,
)
from .quality import (
    failing_rows_sql,
    profile_model,
    run_assertions,
)
from .quality import (
    save_assertions as save_assertions,
)
from .quality import (
    save_profile as save_profile,
)
from .schema_change import SchemaChangeError
from .snapshot_model import (
    SnapshotError,
    SnapshotSettings,
    execute_snapshot,
    snapshot_settings_for,
    snapshot_settings_from_config,
)
from .validation import validate_models

__all__ = [
    # Models
    "AssertionResult",
    "ModelResult",
    "ProfileResult",
    "SQLModel",
    "ValidationError",
    # Discovery
    "build_dag",
    "build_dag_tiers",
    "discover_all_models",
    "discover_models",
    "discover_package_models",
    # Quality
    "failing_rows_sql",
    "profile_model",
    "run_assertions",
    # Execution
    "SchemaChangeError",
    "execute_model",
    "BatchRange",
    "MicrobatchError",
    "execute_microbatch",
    "compute_batch_windows",
    "parse_event_time",
    "shift_batch",
    "substitute_batch_window",
    "truncate_to_batch",
    "SnapshotError",
    "SnapshotSettings",
    "execute_snapshot",
    "snapshot_settings_for",
    "snapshot_settings_from_config",
    "resolve_query",
    "run_transform",
    # Ephemeral inlining
    "EphemeralInlineError",
    "cte_name_for",
    "inline_ephemeral",
    # Bind
    "BindError",
    "BindResult",
    "ancestor_closure",
    "bind_models",
    "load_model_columns",
    "save_model_columns",
    # Analysis
    "check_freshness",
    "extract_column_lineage",
    "impact_analysis",
    "validate_models",
]
