"""DuckDB's JSON query profile, as havn reads it.

DuckDB groups the root into ``query``, ``system`` and ``io`` sections, puts the
operator tree under ``operator`` and wraps a SELECT's plan in a
``RESULT_COLLECTOR`` operator. :func:`normalize_profile` makes one flat root of
it, with the operators under ``children``. EXPLAIN ANALYZE parsing
(:mod:`havn.engine.explain`) and build capture (:mod:`havn.engine.perf.capture`)
read that, and plans kept in the warehouse have the same names.
"""

from __future__ import annotations

from typing import Any

# DuckDB's section -> {DuckDB's key: the name here}
_ROOT_FIELDS: dict[str, dict[str, str]] = {
    "query": {
        "sql": "query_name",
        "total_time": "latency",
        "cpu_time": "cpu_time",
        "total_rows_scanned": "cumulative_rows_scanned",
    },
    "system": {
        "peak_buffer_memory": "system_peak_buffer_memory",
        "peak_temp_dir_size": "system_peak_temp_dir_size",
        "total_memory_allocated": "total_memory_allocated",
        "total_bytes_spilled": "total_bytes_spilled",
        "blocked_thread_time": "blocked_thread_time",
    },
    "io": {
        "total_bytes_read": "total_bytes_read",
        "total_bytes_written": "total_bytes_written",
    },
}

_NODE_FIELDS = {
    "name": "operator_name",
    "type": "operator_type",
    "intermediate_rows": "operator_cardinality",
    "rows_scanned": "operator_rows_scanned",
    "timing": "operator_timing",
}


def normalize_profile(profile: dict) -> dict:
    """``profile`` with one flat root and the operators under ``children``."""
    out: dict = {}
    for section, mapping in _ROOT_FIELDS.items():
        values = profile.get(section)
        if not isinstance(values, dict):
            continue
        for key, name in mapping.items():
            if key in values:
                out[name] = values[key]
    out["extra_info"] = {}
    out["children"] = [_normalize_node(n) for n in _unwrap(profile.get("operator") or [])]
    return out


def _unwrap(nodes: list) -> list:
    """Drop RESULT_COLLECTOR wrappers, which are no step of the query."""
    flat: list = []
    for node in nodes:
        if isinstance(node, dict) and node.get("type") == "RESULT_COLLECTOR":
            flat.extend(_unwrap(node.get("children") or []))
        else:
            flat.append(node)
    return flat


def _normalize_node(node: Any) -> Any:
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "children":
            continue
        out[_NODE_FIELDS.get(key, key)] = value
    out["children"] = [_normalize_node(c) for c in node.get("children") or []]
    return out
