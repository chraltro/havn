"""The analysis entry points: lineage, impact, validation and freshness in one place."""

from __future__ import annotations

from .config_checks import validate_model_config as validate_model_config
from .freshness import check_freshness as check_freshness
from .lineage import (
    extract_column_lineage as extract_column_lineage,
    impact_analysis as impact_analysis,
)
from .validation import validate_models as validate_models, _bind_errors as _bind_errors
