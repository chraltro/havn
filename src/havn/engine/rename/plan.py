"""Planning a rename, and writing it to every file or to none."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any

from havn.engine.sql_analysis import parse_sql, strip_config_comments
from havn.textio import read_project_text

from .scan import (
    _IDENTIFIER,
    _has_star,
    _output_selects,
    _unquote,
    is_package_path,
)
from .sites import (
    Blocker,
    FileEdit,
    PACKAGE_MESSAGE,
    ReferenceReport,
    RenameError,
    RenameSite,
)


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------


def _rename_text(old_text: str, new: str) -> str:
    """Keep the identifier's quoting when replacing it."""
    if len(old_text) >= 2 and old_text[0] == '"' and old_text[-1] == '"':
        return f'"{new}"'
    return new


def plan_rename(
    sites: ReferenceReport | list[RenameSite],
    old: str,
    new: str,
    *,
    force: bool = False,
    schemas: dict[str, list[tuple[str, str]]] | None = None,
    blocked: list[Blocker] | None = None,
    target_model: str | None = None,
) -> list[FileEdit]:
    """Turn an index into splices, grouped per file, highest offset first.

    Descending order is what makes applying them trivial: every edit is at an
    offset the earlier edits have not moved.

    ``alias`` sites are reported but never edited. A downstream model that
    re-aliases the column keeps its own output name, so rewriting the alias
    would rename a second, different column nobody asked about.

    Args:
        sites: A :class:`ReferenceReport`, or a bare list of sites plus
            ``blocked`` and ``target_model``.
        old: The current column name, for the sanity check against each site.
        new: The new column name.
        force: Plan even though blockers were reported.
        schemas: Used for the collision check against the target's columns.
        blocked: Blockers, when ``sites`` is a bare list.
        target_model: The target, when ``sites`` is a bare list.

    Raises:
        RenameError: ``new`` is not an identifier, ``new`` already names a
            column of the target model, or blockers were reported without
            ``force``.
    """
    if isinstance(sites, ReferenceReport):
        site_list = sites.sites
        blockers = sites.blocked
        target = sites.target
    else:
        site_list = list(sites)
        blockers = list(blocked or [])
        target = target_model or next(
            (s.model for s in site_list if s.kind == "definition"), ""
        )

    old = _unquote(old).lower()
    new_clean = _unquote(new)
    if not _IDENTIFIER.match(new_clean):
        raise RenameError(
            f"{new!r} is not a valid column name: letters, digits and "
            "underscores only, not starting with a digit"
        )
    if new_clean.lower() == old:
        raise RenameError(f"{new_clean!r} is already the column's name")

    if schemas and target:
        existing = {
            name.lower() for name, _type in schemas.get(target, []) or []
        }
        if new_clean.lower() in existing:
            raise RenameError(
                f"{target} already has a column named {new_clean!r}"
            )

    if blockers and not force:
        reasons = "; ".join(f"{b.path}: {b.message}" for b in blockers[:5])
        raise RenameError(
            f"{len(blockers)} blocker(s) stand in the way of renaming "
            f"{old} to {new_clean}: {reasons}"
        )

    edits: list[FileEdit] = []
    for site in site_list:
        if site.kind == "alias":
            continue
        if not site.resolved and site.kind != "yaml":
            continue
        if is_package_path(site.path):
            # Also checked here, not only in the index: a caller may pass a
            # bare site list of its own. ``--force`` does not reach inside a
            # package either, because the next install would delete the edit.
            continue
        replacement = _rename_text(site.text, new_clean)
        if site.needs_alias:
            replacement = f"{site.text} AS {new_clean}"
        edits.append(
            FileEdit(
                path=site.path,
                start=site.start,
                end=site.end,
                old_text=site.text,
                new_text=replacement,
                kind=site.kind,
                model=site.model,
                line=site.line,
            )
        )

    edits.sort(key=lambda e: (e.path, -e.start))
    return edits


# ---------------------------------------------------------------------------
# Applying
# ---------------------------------------------------------------------------


def _splice(content: str, edits: list[FileEdit], path: str) -> str:
    """Apply one file's edits, checking the old text is still where it was."""
    for edit in sorted(edits, key=lambda e: -e.start):
        found = content[edit.start : edit.end]
        if found != edit.old_text:
            raise RenameError(
                f"{path}: expected {edit.old_text!r} at offset {edit.start}, "
                f"found {found!r}. The file changed since the plan was made."
            )
        content = content[: edit.start] + edit.new_text + content[edit.end :]
    return content


def apply_rename(
    project_dir: Path | str,
    edits: list[FileEdit],
    *,
    dry_run: bool = False,
) -> dict[str, str]:
    """Apply ``edits`` to the project, all of them or none.

    Every file is read back and checked against the plan before anything is
    written, and each file is written to a temporary neighbour and renamed
    into place. If a write fails part way through, the files already written
    are restored from the copies held in memory, so the project is never left
    half renamed.

    Args:
        project_dir: The project root the edits' paths are relative to.
        edits: What :func:`plan_rename` produced.
        dry_run: Compute the new contents and write nothing.

    Returns:
        ``{path: new content}`` for every file the plan touches.

    Raises:
        RenameError: a file is missing, is not writable, no longer matches the
            plan, or a write failed. Nothing is left changed in any case.
    """
    root = Path(project_dir)
    grouped: dict[str, list[FileEdit]] = {}
    for edit in edits:
        if is_package_path(edit.path):
            # The last line of defence. Writing here is always wrong: the
            # checkout is regenerated by `havn packages install`.
            raise RenameError(f"{edit.path}: {PACKAGE_MESSAGE}")
        grouped.setdefault(edit.path, []).append(edit)

    originals: dict[str, str] = {}
    updated: dict[str, str] = {}
    for path, file_edits in sorted(grouped.items()):
        full = root / path
        if not full.is_file():
            raise RenameError(f"{path}: file not found")
        try:
            # Discovery read the model with read_project_text (BOM dropped,
            # newlines normalised), so the plan's offsets are into that text;
            # reading the raw file here put every offset one off after a BOM.
            content = read_project_text(full)
        except OSError as e:
            raise RenameError(f"{path}: cannot read ({e})") from e
        originals[path] = content
        updated[path] = _splice(content, file_edits, path)

    if dry_run:
        return updated

    write_files_atomically(root, updated, originals=originals)
    return updated


def write_files_atomically(
    project_dir: Path | str,
    contents: dict[str, str],
    *,
    originals: dict[str, str] | None = None,
) -> None:
    """Write several files, or leave every one of them as it was.

    Each file goes to a temporary neighbour and is renamed into place, and the
    previous contents are held in memory so a failure part way through can put
    back what was already written. A file whose owner-write bit is clear is
    refused instead of replaced: ``os.replace`` only needs the *directory* to
    be writable, so without the check a read-only file would be overwritten
    without a word.

    Args:
        project_dir: Root the paths are relative to.
        contents: ``{path: new content}``.
        originals: Previous contents, read here when not supplied.

    Raises:
        RenameError: nothing was left changed.
    """
    root = Path(project_dir)
    previous = dict(originals or {})
    written: list[str] = []
    try:
        for path in sorted(contents):
            full = root / path
            if path not in previous and full.is_file():
                previous[path] = read_project_text(full)
            mode = full.stat().st_mode if full.exists() else stat.S_IWUSR
            if not mode & stat.S_IWUSR:
                raise RenameError(f"{path}: file is read-only")
            full.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write(full, contents[path])
            written.append(path)
    except Exception as e:
        for path in written:
            try:
                if path in previous:
                    _atomic_write(root / path, previous[path])
                else:  # pragma: no cover - a file that did not exist before
                    (root / path).unlink(missing_ok=True)
            except OSError:  # pragma: no cover - restoring is best effort
                pass
        if isinstance(e, RenameError):
            raise
        raise RenameError(f"Write failed, all files restored: {e}") from e


def _atomic_write(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` through a temporary neighbour.

    ``content`` has LF line endings (files are read in text mode). The
    file's own line endings are kept: writing in text mode on Windows turned
    every LF file a rename touched into CRLF, a whole-file diff in git.
    """
    newline = "\n"
    encoding = "utf-8"
    try:
        raw = path.read_bytes()
        if b"\r\n" in raw:
            newline = "\r\n"
        if raw.startswith(b"\xef\xbb\xbf"):
            # read_project_text dropped the BOM; put it back so the rename
            # is not also an invisible encoding change.
            encoding = "utf-8-sig"
    except OSError:
        pass  # a new file: LF
    tmp = path.with_name(f".{path.name}.havn-rename")
    with open(tmp, "w", encoding=encoding, newline=newline) as f:
        f.write(content)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------


def schemas_from_models(models: list[Any]) -> dict[str, list[tuple[str, str]]]:
    """A best-effort schema map built from the models' own projections.

    Only used when neither the bind pass nor ``_havn.model_columns`` has
    anything to say: it knows the output column *names* of every model that
    does not project a star, with no types, which is enough to disambiguate an
    unqualified reference and to catch a collision.
    """
    found: dict[str, list[tuple[str, str]]] = {}
    for model in models:
        if getattr(model, "is_python", False):
            continue
        parsed = getattr(model, "ast", None) or parse_sql(
            model.query or strip_config_comments(model.sql)
        )
        if parsed is None:
            continue
        names: list[tuple[str, str]] = []
        for select in _output_selects(parsed):
            if _has_star(select):
                names = []
                break
            for projection in select.expressions:
                name = _unquote(projection.alias_or_name or "")
                if name and name != "*":
                    names.append((name.lower(), ""))
        if names:
            found[model.full_name] = names
    return found
