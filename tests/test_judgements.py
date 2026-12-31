"""Rows a model lists for somebody to look at: a check that waits for people, what they say, and the rules they write."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine import judgements
from havn.engine.judgements import Rule, RulesError
from havn.engine.transform import run_transform
from havn.engine.transform.discovery import discover_all_models
from havn.engine.transform.quality import checks_not_run, current_assertion_results, failing_rows_sql

MODEL = """@config materialized=table, schema=gold
@assert unique(flag_id)
@assert judged(flag_id, amount), severity=warn

SELECT * FROM landing.src
"""


class Books:
    def __init__(self, root):
        self.root = root
        (root / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
        (root / "transform" / "gold").mkdir(parents=True)
        (root / "transform" / "gold" / "odd.sql").write_text(MODEL)
        self.conn = duckdb.connect(str(root / "w.duckdb"))
        self.conn.execute("CREATE SCHEMA landing")
        self.rows("('a', 'cost_missing', DATE '2025-06-01', '5000 Wages', 900.00), "
                  "('b', 'cost_missing', DATE '2025-07-01', '5000 Wages', 900.00), "
                  "('c', 'same_bill', DATE '2025-07-03', 'Rent''s twice', 12.50)")

    def rows(self, values):
        self.conn.execute("CREATE OR REPLACE TABLE landing.src AS SELECT * FROM (VALUES "
                          f"{values}) t(flag_id, kind, day, about, amount)")

    @property
    def model(self):
        [model] = discover_all_models(self.root)
        return model

    def build(self):
        """What the check says after a build."""
        assert run_transform(self.conn, self.root / "transform", force=True, project_dir=self.root) == {"gold.odd": "built"}
        return next((r[2], r[3], r[4]) for r in current_assertion_results(self.conn, [self.model]) if r[1].startswith("judged"))

    def waiting(self):
        found = judgements.standing(self.conn, self.model, ["flag_id", "amount"], limit=100)
        return [flag for flag, at in found.items() if at["open"]]


@pytest.fixture
def books(tmp_path):
    b = Books(tmp_path)
    yield b
    b.conn.close()


def test_the_check_counts_only_the_rows_nobody_has_judged_and_says_so_through_new_builds(books):
    assert books.build() == (False, "3 of 3 rows waiting for a judgement", "warn")
    assert judgements.judge(books.conn, books.model, ["a", "c", "gone"], "fine", reason="Known", by="kari") == ["a", "c"]
    assert books.waiting() == ["b"]
    assert books.build() == (False, "1 of 3 rows waiting for a judgement", "warn")
    judgements.judge(books.conn, books.model, ["b"], "wrong", reason="", by="kari")
    assert books.build() == (True, "all 3 rows are judged", "warn")
    books.rows("('z', 'x', DATE '2025-01-01', 'y', 1)")
    books.conn.execute("DELETE FROM landing.src")
    assert books.build() == (True, "no rows to judge", "warn")


def test_a_row_is_open_again_when_what_it_was_judged_on_changes_or_somebody_takes_it_back(books):
    books.build()
    judgements.judge(books.conn, books.model, ["a", "c"], "fine", reason="Known", by="kari")
    books.conn.execute("UPDATE landing.src SET amount = 950 WHERE flag_id = 'a'")
    books.conn.execute("UPDATE landing.src SET about = 'Another text' WHERE flag_id = 'c'")
    books.build()
    assert books.waiting() == ["a", "b"]
    before = judgements.standing(books.conn, books.model, ["flag_id", "amount"], limit=9)["a"]
    assert before["judgement"]["reason"] == "Known" and before["judgement"]["held"] == "[900.00]" and before["held"] == "[950.00]"
    judgements.judge(books.conn, books.model, ["c"], "open", reason="", by="ola")
    assert books.waiting() == ["a", "b", "c"]
    # Everything that was said is kept.
    assert books.conn.execute("SELECT flag, answer, decided_by FROM _havn.judgements ORDER BY decided_at, flag").fetchall() == [
        ("a", "fine", "kari"), ("c", "fine", "kari"), ("c", "open", "ola")]


def test_what_is_put_right_is_told_and_what_is_not_is_open_again(books):
    books.build()
    judgements.judge(books.conn, books.model, ["a", "c"], "wrong", reason="Paid twice", by="kari")
    assert books.waiting() == ["b"] and judgements.put_right(books.conn, books.model) == []
    # In the next load one of them is gone.
    books.rows("('a', 'cost_missing', DATE '2025-06-01', '5000 Wages', 900.00)")
    books.build()
    [right] = judgements.put_right(books.conn, books.model)
    assert right["flag"] == "c" and right["row"]["about"] == "Rent's twice" and right["judgement"]["reason"] == "Paid twice"
    assert books.waiting() == []
    # The other has not been put right in a week. It waits again once the list has been made after that, and not before.
    books.conn.execute("UPDATE _havn.judgements SET decided_at = decided_at - INTERVAL 8 DAY")
    assert books.waiting() == ["a"]
    books.conn.execute("UPDATE _havn.model_state SET last_run_at = last_run_at - INTERVAL 5 DAY")
    assert books.waiting() == []
    # Said again, it has another week. What is fine is fine for good.
    books.build()
    judgements.judge(books.conn, books.model, ["a"], "wrong", reason="", by="kari")
    assert books.waiting() == []
    judgements.judge(books.conn, books.model, ["a"], "fine", reason="As agreed", by="kari")
    books.conn.execute("UPDATE _havn.judgements SET decided_at = decided_at - INTERVAL 80 DAY")
    assert books.waiting() == []


def test_a_rule_is_of_every_row_like_it_and_stands_in_a_file(books):
    books.build()
    when = judgements.rule_like(books.conn, books.model, "a", ["kind", "about"], "day")
    assert when == "kind = 'cost_missing' AND about = '5000 Wages' AND MONTH(day) = 6"
    (books.root / "rules.yml").write_text("# Ours\n- model: gold.other\n  when: 1 = 1\n  reason: Not this one\n")
    judgements.add_rule(books.root, Rule("gold.odd", when, "Holiday pay: paid instead, 100 %", "kari", "2025-12-31"))
    assert books.waiting() == ["b", "c"]
    assert books.build() == (False, "2 of 3 rows waiting for a judgement", "warn")
    assert judgements.standing(books.conn, books.model, ["flag_id", "amount"], limit=9)["a"]["rule"].reason == "Holiday pay: paid instead, 100 %"
    text = (books.root / "rules.yml").read_text()
    assert text.startswith("# Ours\n- model: gold.other\n") and text.endswith("  by: kari\n  since: '2025-12-31'\n")
    assert judgements.remove_rule(books.root, "gold.odd", when) and not judgements.remove_rule(books.root, "gold.odd", when)
    assert (books.root / "rules.yml").read_text() == "# Ours\n- model: gold.other\n  when: 1 = 1\n  reason: Not this one\n"
    assert judgements.rule_like(books.conn, books.model, "c", ["about", "amount"], None) == "about = 'Rent''s twice' AND CAST(amount AS VARCHAR) = '12.50'"
    assert judgements.rule_like(books.conn, books.model, "nobody", ["about"], None) is None
    for same, month in (["nope"], None), ([], None), (["kind"], "about"):
        with pytest.raises(ValueError):
            judgements.rule_like(books.conn, books.model, "a", same, month)


@pytest.mark.parametrize("text, said", [
    ("a: 1", "should be a list"),
    ("- model: gold.odd\n  reason: x", "Rule 1 in rules.yml has no `when`"),
    ("- model: gold.odd\n  when: 1 = 1\n  reason: x\n- 5", "Rule 2 in rules.yml has no `model`"),
    ("- model: gold.odd\n  when: '1 = 1; DROP TABLE x'\n  reason: x", "not one SQL condition"),
    ("- model: gold.odd\n  when: TRUE) OR (TRUE\n  reason: x", "not one SQL condition"),
    ("- model: gold.odd\n  when: TRUE GROUP BY 1\n  reason: x", "not one SQL condition"),
    ("- model: [", "not valid YAML"),
])
def test_a_rule_that_cannot_be_read_says_which_one_and_what_is_wrong(books, text, said):
    (books.root / "rules.yml").write_text(text)
    with pytest.raises(RulesError, match=said):
        judgements.rules_in(books.root)
    passed, detail, _ = books.build()
    assert not passed and said in detail


def test_a_rule_with_a_column_that_is_not_there_fails_the_check_and_not_the_build(books):
    (books.root / "rules.yml").write_text("- model: gold.odd\n  when: nowhere = 1 -- why\n  reason: x\n")
    passed, detail, severity = books.build()
    assert (passed, severity) == (False, "warn") and "nowhere" in detail
    (books.root / "rules.yml").write_text("- model: gold.odd\n  when: kind = 'same_bill' -- twice\n  reason: x\n")
    assert books.build()[1] == "2 of 3 rows waiting for a judgement"


def test_a_check_that_only_warns_has_run_when_it_has(books):
    books.build()
    assert checks_not_run(books.conn, [books.model]) == {}


def test_a_judged_check_has_its_own_list_of_rows(books):
    assert judgements.columns_of("judged(flag_id, amount)") == ["flag_id", "amount"] and judgements.columns_of("judged") is None
    assert judgements.check_of(books.model) == "judged(flag_id, amount)"
    assert failing_rows_sql(books.model, "judged(flag_id, amount)") is None
    with pytest.raises(ValueError):
        judgements.judge(books.conn, books.model, ["a"], "maybe", reason="", by=None)
