"""Several models about one thing become one. A language model writes it, and nothing it wrote is believed.

Every model that is touched is built as it was and as it would be, and only a merge that leaves every row of every one
of them as it was is shown to anybody (:mod:`.prove`). What cannot be rewritten, such as an export or a dashboard's
own query, goes on reading the old name, which is then a view on the new model.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.changesets.overlay import overlay_project
from havn.engine.diff import model_key
from havn.engine.governance.catalog import get_snapshot
from havn.engine.sql_rewrite import mask_placeholders, table_key
from havn.engine.tidy import find
from havn.engine.tidy.conditions import with_condition
from havn.engine.transform.bind import read_only_rejection
from havn.engine.transform.discovery import discover_all_models
from havn.engine.wizard import warehouse
from havn.engine.wizard.plans.plan import table_refs
from havn.engine.wizard.saved import answer_file, answers, written_for

#: More than this in one go is more than a language model writes well.
MOST_READERS = 25
_NAME = re.compile(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*")


@dataclass
class Task:
    """What is to be merged, as the project is now."""

    project_dir: Path
    config: Any
    members: list[str]
    models: dict[str, Any]
    #: Models that read a member and are written again.
    readers: list[str]
    #: Members something reads that is not written again: ``{member: why}``.
    kept: dict[str, str]
    #: Models with a condition put in or taken out, as somebody decided: ``{name: query}``.
    decided: dict[str, str] = field(default_factory=dict)

    def before(self) -> list[Any]:
        """The project's models, with what was decided in them."""
        return [
            dataclasses.replace(m, query=self.decided[n], sql=self.decided[n]) if n in self.decided else m
            for n, m in self.models.items()
        ]


@dataclass
class Merge:
    shared: str
    files: dict[str, str | None]
    stands_for: dict[str, str]
    #: Members that are gone afterwards.
    gone: list[str]
    #: ``{slug: the file's new text}``.
    answers: dict[str, str]
    rule: str | None = None


# -- what is there ------------------------------------------------------------


def own_rules(conn: Any, project_dir: Path, members: list[str]) -> list[str]:
    """The members somebody has made access rules for. Those are for a person to move."""
    snapshot = get_snapshot(conn, project_dir)
    named = {
        f"{p['schema_name']}.{p['table_name']}".lower()
        for p in [*snapshot.masks, *snapshot.row_policies]
        if not p.get("inherited_from")
    }
    named |= {
        f"{s}.{t}".lower()
        for s, t in conn.execute("SELECT DISTINCT schema_name, table_name FROM _havn.ai_column_visibility").fetchall()
    }
    return [m for m in members if m in named]


def task(
    conn: Any, project_dir: Path, config: Any, members: list[str], choices: dict[str, str], conditions: list[dict]
) -> Task:
    """The members with everything that reads them. ``choices`` says of a condition ``everywhere`` or ``nowhere``."""
    models = find.by_name(discover_all_models(project_dir, config))
    readers, kept = _readers(conn, project_dir, config, models, members)
    decided: dict[str, str] = {}
    for c in conditions:
        if (choice := choices.get(c["id"])) in ("everywhere", "nowhere"):
            for n in members:
                decided[n] = with_condition(decided.get(n, models[n].sql), c, choice == "everywhere")
    return Task(project_dir, config, members, models, readers, kept, decided)


def _readers(
    conn: Any, project_dir: Path, config: Any, models: dict[str, Any], members: list[str]
) -> tuple[list[str], dict[str, str]]:
    not_yet = find.drafts(project_dir)
    readers: list[str] = []
    kept: dict[str, str] = {}
    for n, m in models.items():
        read = [d.lower() for d in m.depends_on if d.lower() in members]
        if not read or n in members:
            continue
        if find.is_plain(m) and n not in not_yet:
            readers.append(n)
        else:
            kept.update(dict.fromkeys(read, m.full_name))
    files = {p: x for p, x in find.texts(project_dir).items() if not p.startswith("simple/answers/")}
    files["dashboard"] = "\n".join(str(r[0]).lower() for r in warehouse.widgets_as_text(conn))
    for a in answers.list_answers(project_dir):
        files[f"simple/answers/{a['slug']}.yml"] = "\n".join(
            str(ln.get(s)).lower() for ln in a.get("links") or [] for s in ("left", "right")
        )
    for member in members:
        for path, text in files.items():
            if find.names(member, text):
                kept.setdefault(member, path)
    return sorted(readers), kept


# -- what the language model wrote ----------------------------------------------


def _header(text: str) -> list[str]:
    """The lines above the query: directives and comments."""
    lines = text.splitlines()
    end = next((i for i, x in enumerate(lines) if x.strip() and not x.lstrip().startswith(("@", "--"))), len(lines))
    return [x for x in lines[:end] if x.strip()]


def _body(sql: str) -> str:
    return "\n".join(x for x in sql.splitlines() if not x.lstrip().startswith("@")).strip().rstrip(";").strip()


def _as_view(model: Any, sql: str) -> str:
    rest = [x for x in _header(model.sql) if not x.lstrip().startswith("@config")]
    return "\n".join([f"@config materialized=view, schema={model.schema}", *rest, _body(sql), ""])


def rel(task: Task, name: str) -> str:
    if name in task.models:
        return Path(task.models[name].path).resolve().relative_to(task.project_dir.resolve()).as_posix()
    schema, table = name.split(".", 1)
    return f"transform/{schema}/{table}.sql"


def _wrong_name(task: Task, name: str, there: set[str]) -> str | None:
    if not _NAME.fullmatch(name):
        return f"{name} is not a name for a model: schema.name in small letters, digits and _"
    if name.split(".")[0] not in {m.split(".")[0] for m in task.members}:
        return f"{name} must be in the same schema as the old models"
    if name not in task.members and (name in task.models or name in there):
        return f"{name} exists already"
    return None


def _wrong_reads(what: str, sql: str, may: set[str]) -> list[str]:
    if refused := read_only_rejection(sql):
        return [f"{what}: {refused}"]
    refs, trouble = table_refs(_body(sql))
    return [f"{what}: {t}" for t in trouble] + [f"{what} may not read {r}" for r in sorted(refs - may)]


def _wrong(task: Task, shared: str, content: str, replaces: dict[str, str], written: dict[str, str]) -> list[str]:
    """What is missing, and what reads a table it has no business with."""
    members = set(task.members)
    reads = {n: {d.lower() for d in m.depends_on} for n, m in task.models.items()}
    wrong = [f"replaces lacks {n}" for n in task.members if n not in replaces]
    wrong += [f"readers lacks {n}" for n in task.readers if n not in written]
    wrong += _wrong_reads(shared, content, set().union(*(reads[n] for n in members)) - members)
    for n in sorted(set(replaces) & members):
        wrong += _wrong_reads(f"the query that replaces {n}", replaces[n], {shared})
    for n in sorted(set(written) & set(task.readers)):
        wrong += _wrong_reads(n, written[n], reads[n] - members | {shared})
    return wrong


def read(task: Task, said: dict[str, Any], there: set[str]) -> tuple[Merge | None, list[str]]:
    """What was written, as files, and what is wrong with it. ``there`` are the tables of the warehouse."""
    shared = str(said["model"]["name"]).strip().lower()
    if wrong := _wrong_name(task, shared, there):
        return None, [wrong]
    replaces = {str(r["name"]).lower(): r["sql"] for r in said["replaces"]}
    written = {str(r["name"]).lower(): r["sql"] for r in said["readers"]}
    if wrong := _wrong(task, shared, said["model"]["content"], replaces, written):
        return None, wrong
    files: dict[str, str | None] = {rel(task, shared): said["model"]["content"].strip() + "\n"}
    for n in task.members:
        if n != shared:
            files[rel(task, n)] = _as_view(task.models[n], replaces[n]) if n in task.kept else None
    for n in task.readers:
        files[rel(task, n)] = "\n".join([*_header(task.models[n].sql), _body(written[n]), ""])
    gone = [n for n in task.members if n != shared and n not in task.kept]
    stands_for = {n: _body(replaces[n]) for n in task.members}
    return Merge(shared, files, stands_for, gone, _answers(task, shared, stands_for), said.get("rule") or None), []


def after(task: Task, merge: Merge) -> tuple[list[Any], list[str]]:
    """The project's models as they would be."""
    with overlay_project(task.project_dir, merge.files) as overlay:
        try:
            models = discover_all_models(overlay, task.config)
        except (ValueError, OSError, sqlglot.errors.SqlglotError) as e:
            return [], [str(e)]
    new = next((m for m in models if m.full_name.lower() == merge.shared), None)
    if new is None or not find.is_plain(new):
        return [], [f"{merge.shared} must be a table or a view"]
    return models, [] if model_key(new, task.config) else [f"{merge.shared} has no @grain"]


# -- the saved answers ---------------------------------------------------------


def _reading(sql: str, stands_for: dict[str, str]) -> str:
    """The query with each old model in it replaced by what stands for it."""
    masked, restore = mask_placeholders(sql)
    tree = sqlglot.parse_one(masked, read="duckdb")
    hit = [t for t in tree.find_all(exp.Table) if table_key(t) in stands_for]
    for table in hit:
        inner = sqlglot.parse_one(stands_for[table_key(table)], read="duckdb")
        table.replace(exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier(table.alias_or_name))))
    return restore(tree.sql(dialect="duckdb", pretty=True)) if hit else sql


def _answers(task: Task, shared: str, stands_for: dict[str, str]) -> dict[str, str]:
    """The files of the saved answers that name a model that changes, reading the new one."""
    out = {}
    for path in sorted(answers.answers_dir(task.project_dir).glob("*.yml")):
        data = answer_file.load(path.read_text(encoding="utf-8"))
        new = answer_file.each_sql(data, lambda sql: _reading(sql, stands_for))
        new["models"] = list(
            dict.fromkeys(shared if str(m).lower() in task.members else m for m in data.get("models") or [])
        )
        if new != data:
            out[path.stem] = answer_file.dump(new)
    return out


def with_words_that_hold(project_dir: Path, before: list[str], slugs: dict[str, str]) -> dict[str, str]:
    """The answers' files once the models are written. The words of those in ``before`` were right, and still are."""
    out = {}
    for slug, text in slugs.items():
        data = answer_file.load(text)
        if slug in before:
            data["written_for"] = written_for.now(project_dir, data.get("models") or [], data)
        out[slug] = answer_file.dump(data)
    return out
