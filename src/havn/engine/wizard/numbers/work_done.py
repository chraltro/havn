"""Numbers about the work, where persons are behind the rows and the number says nothing of them.

A timesheet says who worked, and on which job. What was earned on the job is about the job: a firm of nine has one or
two people on most of them, and would see next to nothing if they were counted as a group of people. Hours per
position, pay and absence are about persons, whoever's work it was.

So :mod:`.small_groups` leaves a number alone when all of this holds, and counts persons when any of it is not known:

- the persons come from a list of work, which has the job, the order or the customer on each row, and from tables that
  are only looked in, such as what an hour of each costs;
- it is split and filtered by nothing that is said of a person;
- none of it is pay or absence, or the most or least of anybody.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from havn.engine.ai.work import is_work_record, names_work, private_columns
from havn.engine.governance.catalog import project_models
from havn.engine.wizard import warehouse
from havn.engine.wizard.plans import parts


@dataclass
class Work:
    """What the tables behind an answer are about."""

    sources: parts.SourceMap
    snapshot: Any
    #: The tables about persons that are lists of work.
    records: set[tuple[str, str]] = field(default_factory=set)
    #: The columns of tables about persons that hold pay, absence or a birth number.
    private: dict[tuple[str, str], set[str]] = field(default_factory=dict)

    def _persons(self, relation: str) -> set[tuple[str, str]]:
        return self.snapshot.behind(tuple(relation.split(".", 1))) & self.snapshot.about_people

    def _of_work(self, model: str, column: str) -> bool:
        """Whether a column says something of the work: what nobody is behind, or which job a row of it is for."""
        found = self.sources.origins(model, column)
        return bool(found) and all(
            not (people := self._persons(relation)) or (people <= self.records and names_work(name))
            for relation, name in found)

    def _is_private(self, model: str, column: str) -> bool:
        found = self.sources.origins(model, column)
        return not found or any(
            name in self.private.get(table, ()) for relation, name in found for table in self._persons(relation))

    def is_about_it(self, metric: Any, asked: list[str]) -> bool:
        """Whether ``metric``, split and filtered by ``asked``, is about the work and not the persons."""
        tree, model = parts.expression(str(metric.measure)), str(metric.model).lower()
        if tree is None or metric.filters:
            return False
        private = any(self._is_private(model, c) for c in parts.columns_in(tree))
        return not private and all(self._of_work(model, c.lower()) for c in asked)


def behind(conn, project_dir: Path, snapshot: Any, relations: set[tuple[str, str]]) -> Work | None:
    """:class:`Work` for the tables an answer rests on.

    None when no list of work is among them, or one of them is about absence.
    """
    people = relations & snapshot.about_people
    records = {key for key in people if is_work_record(conn, *key)}
    private = {key: private_columns(conn, *key) for key in people}
    if not records or None in private.values():
        return None
    models = list(project_models(project_dir).values())
    return Work(parts.source_map(project_dir, models, warehouse.source_columns(conn)), snapshot, records, private)
