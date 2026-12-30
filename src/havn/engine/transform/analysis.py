"""The analysis entry points: lineage, impact, validation and freshness in one place."""

from __future__ import annotations

from .config_checks import validate_model_config as validate_model_config
from .freshness import check_freshness as check_freshness
from .lineage import (
    extract_column_lineage as extract_column_lineage,
)
from .lineage import (
    impact_analysis as impact_analysis,
)
from .validation import bind_errors_of as bind_errors_of
from .validation import validate_models as validate_models
