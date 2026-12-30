"""SQL analysis using sqlglot AST parsing.

Provides shared functions for extracting table references, column lineage,
and parsing SQL config comments. Replaces regex-based parsing with proper
AST analysis that correctly handles CTEs, subqueries, UNION ALL, and
complex expressions.
"""

from __future__ import annotations

from .column_refs import ColumnRef, extract_column_references, relation_aliases, relation_of
from .directives import (
    ASSERT_PATTERN,
    BATCH_SIZES,
    CDC_DELETE_POLICIES,
    COL_PATTERN,
    CONFIG_KEYS,
    CONFIG_PATTERN,
    DECLASSIFY_PATTERN,
    DEPENDS_PATTERN,
    DESCRIPTION_PATTERN,
    GRAIN_PATTERN,
    HARD_DELETE_POLICIES,
    INCREMENTAL_STRATEGIES,
    MATERIALIZATIONS,
    ON_SCHEMA_CHANGE_POLICIES,
    OWNER_PATTERN,
    PII_PATTERN,
    SNAPSHOT_STRATEGIES,
    SOURCE_FRESHNESS_PATTERN,
    commented_directives,
    parse_assertion_specs,
    parse_assertions,
    parse_column_docs,
    parse_config,
    parse_declassify,
    parse_depends,
    parse_description,
    parse_grain,
    parse_owner,
    parse_pii,
    parse_source_freshness,
    strip_config_comments,
)
from .directives import (
    CONFIG_PAREN as CONFIG_PAREN,
)
from .directives import (
    CONFIG_SPACE as CONFIG_SPACE,
)
from .directives import (
    LEGACY_CONFIG_PATTERN as LEGACY_CONFIG_PATTERN,
)
from .directives import (
    META_PREFIXES as META_PREFIXES,
)
from .directives import (
    parse_duration as parse_duration,
)
from .lineage import (
    LINEAGE_DIALECT as LINEAGE_DIALECT,
)
from .lineage import (
    clear_lineage_cache,
    extract_column_lineage,
)
from .lineage import (
    disambiguate as disambiguate,
)
from .lineage import (
    leaf_sources as leaf_sources,
)
from .lineage import (
    mapping_schema as mapping_schema,
)
from .lineage import (
    table_alias_map as table_alias_map,
)
from .lineage import (
    table_fqn as table_fqn,
)
from .lineage import (
    unquote as unquote,
)
from .refs import (
    SKIP_SCHEMAS,
    extract_table_refs,
    fetch_column_catalog,
    parse_sql,
    parse_sql_with_error,
)

__all__ = [
    "commented_directives",
    "ASSERT_PATTERN",
    "BATCH_SIZES",
    "CDC_DELETE_POLICIES",
    "COL_PATTERN",
    "CONFIG_KEYS",
    "CONFIG_PATTERN",
    "ColumnRef",
    "DECLASSIFY_PATTERN",
    "DEPENDS_PATTERN",
    "DESCRIPTION_PATTERN",
    "GRAIN_PATTERN",
    "HARD_DELETE_POLICIES",
    "INCREMENTAL_STRATEGIES",
    "MATERIALIZATIONS",
    "ON_SCHEMA_CHANGE_POLICIES",
    "OWNER_PATTERN",
    "PII_PATTERN",
    "SKIP_SCHEMAS",
    "SNAPSHOT_STRATEGIES",
    "SOURCE_FRESHNESS_PATTERN",
    "clear_lineage_cache",
    "extract_column_lineage",
    "extract_column_references",
    "extract_table_refs",
    "fetch_column_catalog",
    "parse_assertion_specs",
    "parse_assertions",
    "parse_column_docs",
    "parse_config",
    "parse_declassify",
    "parse_depends",
    "parse_description",
    "parse_grain",
    "parse_owner",
    "parse_pii",
    "parse_source_freshness",
    "parse_sql",
    "parse_sql_with_error",
    "relation_aliases",
    "relation_of",
    "strip_config_comments",
]
