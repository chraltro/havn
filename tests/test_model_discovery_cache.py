"""Reading a project's models again gives the same models without parsing their SQL again."""

from __future__ import annotations

import pytest

from havn.engine.transform import discovery
from havn.engine.transform.discovery import discover_models


@pytest.fixture
def models(tmp_path):
    d = tmp_path / "transform"
    (d / "silver").mkdir(parents=True)
    (d / "silver" / "orders.sql").write_text(
        "@config materialized=table, tags=daily\n@assert row_count > 0\n@col id: The key\n"
        "SELECT id, amount FROM bronze.orders\n")
    return d


def test_the_same_text_is_parsed_once_and_changed_text_again(models, monkeypatch):
    asked = []
    real = discovery.parse_sql
    monkeypatch.setattr(discovery, "parse_sql", lambda sql: asked.append(sql) or real(sql))
    first, second = discover_models(models), discover_models(models)
    assert len(asked) == 1
    assert first == second
    assert first[0].content_hash == second[0].content_hash
    assert second[0].ast is not None

    (models / "silver" / "orders.sql").write_text("SELECT id FROM bronze.returns\n")
    assert discover_models(models)[0].depends_on == ["bronze.returns"]
    assert len(asked) == 2


def test_a_model_changed_by_whoever_read_it_stays_theirs(models):
    for _ in range(2):
        m = discover_models(models)[0]
        m.depends_on.append("gold.other")
        m.tags.clear()
        m.column_docs["id"] = "changed"
        m.query = "SELECT 1"
    again = discover_models(models)[0]
    assert again.depends_on == ["bronze.orders"]
    assert again.tags == ["daily"]
    assert again.column_docs == {"id": "The key"}
    assert "bronze.orders" in again.query


def test_a_tree_is_not_shared(models):
    a, b = discover_models(models)[0], discover_models(models)[0]
    assert a.ast is not b.ast
