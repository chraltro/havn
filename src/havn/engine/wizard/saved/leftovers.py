"""What nothing uses any more when an answer is deleted: its tables, their files and the jobs that build them.

As when a source is disconnected, only what the wizard made and nobody has
changed since can go. A table that another answer, a dashboard, a model, an
export or any other file in the project names stays, and so does everything it
reads. Tables that belong to a source go with the source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from havn.engine.ai.gate import forget_visibility
from havn.engine.orchestration import discover_jobs
from havn.engine.semantic import load_metrics
from havn.engine.wizard import library, warehouse
from havn.engine.wizard.saved import answer_file, answers
from havn.engine.wizard.sources.disconnect import digest, strip_jobs, wizard_texts

#: Folders whose files may name a table.
_READERS = ("transform", "metrics", "export", "ingest", "notebooks", "tests", "contracts", "macros", "simple", "orchestration")
_READ_BYTES = 2_000_000


@dataclass
class Unused:
    #: Model and metric files, and the tables the models built.
    files: list[str] = field(default_factory=list)
    relations: list[str] = field(default_factory=list)
    #: Jobs that have nothing left to do.
    jobs: list[str] = field(default_factory=list)


def texts_of(project_dir: Path) -> dict[str, str]:
    """``{path: text}`` of every file that may name a table or a metric, in lower case."""
    out = {}
    for folder in _READERS:
        for path in sorted((project_dir / folder).rglob("*")):
            try:
                if path.is_file() and path.stat().st_size <= _READ_BYTES:
                    out[path.relative_to(project_dir).as_posix()] = path.read_text(encoding="utf-8").lower()
            except (OSError, UnicodeDecodeError):
                continue
    return out


def named(words: str, text: str) -> bool:
    """Whether ``text`` has the name ``words`` in it, and not only a longer one."""
    return re.search(rf"(?<![\w]){re.escape(words)}(?![\w])", text) is not None


def plan(conn, project_dir: Path, config, slug: str, file: str | None = None) -> Unused:
    """What only the answer ``slug`` uses. ``file`` is its text, when it is deleted already."""
    from havn.engine.transform.discovery import discover_all_models

    answer = answer_file.load(file) if file is not None else answers.load_answer(project_dir, slug)
    models = {m.full_name.lower(): m for m in discover_all_models(project_dir, config)}
    rel = {n: Path(m.path).resolve().relative_to(project_dir.resolve()).as_posix() for n, m in models.items()}
    reads = {n: {d.lower() for d in m.depends_on} for n, m in models.items()}
    texts, made = texts_of(project_dir), wizard_texts(project_dir)
    texts.pop(f"simple/answers/{slug}.yml", None)
    texts = {p: x for p, x in texts.items() if not p.startswith("orchestration/simple-")}
    of_sources = {str(f["path"]) for src in library.sources().values() for f in src.pack_files}
    used = "\n".join(str(r[0]).lower() for r in warehouse.widgets_as_text(conn))

    def is_made(path: str) -> bool:
        full = project_dir / path
        return path not in of_sources and full.is_file() and digest(full.read_text(encoding="utf-8")) in made.get(path, ())

    below, more = set(), {m.lower() for m in answer.get("models") or []}
    while more:
        below |= more
        more = {d for n in more for d in reads.get(n, ())} - below
    going = {n for n in below if n in models and is_made(rel[n])}
    metrics, _ = load_metrics(project_dir)
    files: dict[str, dict[str, str]] = {}
    for name, m in metrics.items():
        files.setdefault(f"metrics/{m.source_path}", {})[name.lower()] = m.model.lower()

    while True:
        gone = {p for p, on in files.items() if set(on.values()) <= going and is_made(p)
                and not any(named(n, used) or any(named(n, x) for q, x in texts.items() if q.startswith(("simple/", "metrics/")) and q != p)
                            for n in on)}
        kept = "\n".join(x for p, x in texts.items() if p not in gone and p not in {rel[n] for n in going})
        stays = {n for n in going if named(n, used) or named(n, kept) or any(n in d for m, d in reads.items() if m not in going)}
        if not stays:
            break
        going -= stays
    jobs = [j.name for j in discover_jobs(project_dir)
            if j.name.startswith("simple-") and j.targets and all(x.lower() in going for x in j.targets)]
    return Unused(sorted({rel[n] for n in going} | gone), sorted(going), jobs)


def remove(conn, project_dir: Path, slug: str, unused: Unused, user: str) -> None:
    """Take ``unused`` away. The files are kept in a change set, as with every other change of the wizard's."""
    from havn.engine.changesets import apply_change_set, create_change_set

    if not unused.files:
        return
    strip_jobs(project_dir, "", "", set(unused.relations))
    cs = create_change_set(project_dir, [{"path": p, "content": None} for p in unused.files], source="wizard", title=f"Delete {slug}")
    apply_change_set(project_dir, cs.id, force=True, user=user)
    layers = {"gold": 0, "silver": 1, "bronze": 2}
    gone = [tuple(m.split(".", 1)) for m in sorted(unused.relations, key=lambda m: (layers.get(m.split(".")[0], 0), m))]
    for schema, table in gone:
        warehouse.drop_relation(conn, schema, table)
    forget_visibility(conn, gone, user)
