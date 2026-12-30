"""The SQL havn writes is in the style of the project it is written into."""

from __future__ import annotations

from havn.engine.wizard.plans import plan as plans
from havn.templates import SQLFLUFF_TEMPLATE
from tests.wizard_plans import margin_plan


def _untidy() -> dict:
    plan = margin_plan()
    return {**plan, "files": [{**f, "content": plans.with_grain(f["content"]).replace("SELECT", "select").replace(" AS ", " as ")}
                              if f["path"].endswith(".sql") else f for f in plan["files"]]}


def _marks(plan: dict, project_dir) -> int:
    from havn.lint.linter import lint_file

    return sum(lint_file(project_dir / f["path"], project_dir, content=f["content"], rules=["CP01", "LT01", "LT02", "LT12"])[0]
               for f in plan["files"] if f["path"].endswith(".sql"))


def test_a_plan_is_written_in_the_style_of_the_project(tmp_path):
    plan = _untidy()
    assert plans.tidy(plan, tmp_path) == plan  # nothing says how it is to look
    (tmp_path / ".sqlfluff").write_text(SQLFLUFF_TEMPLATE)
    after = plans.tidy(plan, tmp_path)
    assert _marks(plan, tmp_path) > 0 and _marks(after, tmp_path) == 0
    assert [f["path"] for f in after["files"]] == [f["path"] for f in plan["files"]]
    assert [f for f in after["files"] if not f["path"].endswith(".sql")] == [f for f in plan["files"] if not f["path"].endswith(".sql")]


def test_what_one_row_is_stands_as_the_grain(tmp_path):
    from havn.engine.sql_analysis import parse_assertions, parse_grain

    def tidied(directives: str) -> str:
        files = [{"path": "transform/gold/a.sql", "content": f"@config materialized=table, schema=gold\n{directives}\nSELECT 1 AS month\n"}]
        return plans.tidy({"files": files}, tmp_path)["files"][0]["content"]

    one = tidied("@assert row_count > 0\n@assert unique(month)\n@assert unique(number)")
    assert parse_grain(one) == ["month"] and parse_assertions(one) == ["row_count > 0", "unique(number)"]
    both = tidied("@grain month\n@assert row_count > 0\n@assert unique(month)")
    assert parse_grain(both) == ["month"] and parse_assertions(both) == ["row_count > 0"]
    several = "@grain month, city\n@assert unique(number)"
    assert several in tidied(several)


def test_a_file_that_is_there_already_is_still_the_same_file(tmp_path):
    (tmp_path / ".sqlfluff").write_text(SQLFLUFF_TEMPLATE)
    plan = _untidy()
    model = next(f for f in plan["files"] if f["path"].endswith(".sql"))
    (tmp_path / model["path"]).parent.mkdir(parents=True)
    (tmp_path / model["path"]).write_text(model["content"])
    assert next(f for f in plans.tidy(plan, tmp_path)["files"] if f["path"] == model["path"]) == model


def test_what_is_not_a_plan_goes_on_to_the_checks(tmp_path):
    (tmp_path / ".sqlfluff").write_text(SQLFLUFF_TEMPLATE)
    odd = {"files": [{"path": "../x.sql", "content": "select 1"}, {"path": "transform/gold/a.sql"}, {"path": "transform/gold/b.sql", "content": "select ("}]}
    assert plans.tidy(odd, tmp_path) == odd
    assert plans.tidy({"files": None}, tmp_path) == {"files": None}
