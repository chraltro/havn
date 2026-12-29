"""What a commit, a branch or an edited file changes, line by line, and how to take a commit back."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from pathlib import Path

from havn.engine.git import (
    _identity,
    _listed,
    _run_git,
    _validate_file_path,
    git_commit,
    is_git_repo,
    project_prefix,
)

#: A longer change is cut there, and says so.
LONGEST_PATCH = 200_000
LONGEST_ALL = 2_000_000

_COMMIT = re.compile(r"^[0-9a-fA-F]{4,64}$")
_PATCH = ("--patch", "--no-color", "--no-ext-diff", "--no-textconv", "-M")


def read_changes(
    project_dir: Path, *source: str, paths: tuple[str, ...] = (), withheld: Callable[[Path], bool] | None = None,
) -> list[dict]:
    """The changed files with their lines, from ``git <source>``, such as ``("diff", "--cached")``.

    Each is ``{path, old_path, status, added, removed, patch, binary, cut, withheld}``.
    ``withheld`` says which files the reader may not open; their lines are left out.
    """
    only = ("--", *paths) if paths else ()
    listed = _run_git(project_dir, *source, "--name-status", "-z", "-M", *only, timeout=30, here=bool(paths))
    if listed.returncode:
        return []
    files, names = [], iter(listed.stdout.lstrip("\n").split("\0"))
    for status in names:
        if not status:
            continue
        old = next(names, "") if status[0] in "RC" else None
        files.append((status[0], old, next(names, "")))
    text = _run_git(project_dir, *source, *_PATCH, *only, timeout=30, here=bool(paths)).stdout
    # A line of a file always starts with a space, + or -, so this is never one.
    patches = iter(re.split(r"^diff --git .*\n", text, flags=re.MULTILINE)[1:])
    out, room = [], LONGEST_ALL
    for status, old, name in files:
        patch = "" if status == "U" else next(patches, "")
        if status == "T":  # a file that became a link, or the other way: given as removed and added
            patch += next(patches, "")
        path, before = (_listed(project_dir, n)[0] if n else None for n in (name, old))
        entry = _entry(path, status, patch, room, before)
        if withheld and any(withheld(project_dir / p) for p in (path, before) if p):
            entry.update(patch="", added=None, removed=None, withheld=True)
        room -= len(entry["patch"])
        out.append(entry)
    return out


def _entry(path: str, status: str, patch: str, room: int = LONGEST_ALL, old_path: str | None = None) -> dict:
    first = re.search(r"^@@", patch, re.MULTILINE)
    lines = patch[first.start():] if first else ""
    most = max(0, min(LONGEST_PATCH, room))
    return {
        "path": path, "old_path": old_path, "status": status,
        "added": len(re.findall(r"^\+", lines, re.MULTILINE)), "removed": len(re.findall(r"^-", lines, re.MULTILINE)),
        "patch": lines if len(lines) <= most else lines[: lines.rfind("\n", 0, most) + 1],
        "binary": "\nBinary files " in f"\n{patch}", "cut": len(lines) > most, "withheld": False,
    }


def text_change(path: str, before: str | None, after: str | None) -> dict:
    """The same entry for two texts Git has not seen, such as a file as it is and as it is proposed."""
    rows = list(difflib.unified_diff((before or "").splitlines(), (after or "").splitlines(), lineterm="", n=3))[2:]
    return _entry(path, "A" if before is None else "D" if after is None else "M", "".join(f"{row}\n" for row in rows))


def file_change(
    project_dir: Path, path: str, staged: bool = False, withheld: Callable[[Path], bool] | None = None,
) -> dict | None:
    """What was edited in one file since the last commit, or staged for the next one; None when nothing was."""
    if not is_git_repo(project_dir) or not _validate_file_path(path):
        return None
    found = read_changes(project_dir, "diff", *(["--cached"] if staged else []), paths=(path,), withheld=withheld)
    if found:
        return found[0]
    return None if staged else _new_file(project_dir, path, withheld)


def _new_file(project_dir: Path, path: str, withheld: Callable[[Path], bool] | None) -> dict | None:
    """A file git does not know yet, as lines that are all new. One it is told to ignore, such as ``.env``, is not shown."""
    listed = _run_git(project_dir, "ls-files", "--others", "--exclude-standard", "-z", "--", path, here=True)
    full = project_dir / path
    if path not in listed.stdout.split("\0") or full.is_symlink() or not full.is_file():
        return None
    if withheld and withheld(full):
        return {**_entry(path, "U", ""), "added": None, "removed": None, "withheld": True}
    return _entry(path, "U", _run_git(project_dir, "diff", "--no-index", *_PATCH, "--", "/dev/null", path, here=True).stdout)


def commit_changes(project_dir: Path, commit: str, withheld: Callable[[Path], bool] | None = None) -> dict | None:
    """One commit: who, when, the whole message, and its files with lines. A merge is what it brought in."""
    if not is_git_repo(project_dir) or not _COMMIT.match(commit or ""):
        return None
    told = _run_git(project_dir, "show", "--no-patch", "--format=%H%x00%h%x00%an%x00%aI%x00%P%x00%B", commit)
    parts = told.stdout.split("\0", 5)
    if told.returncode or len(parts) < 6:
        return None
    return {
        "hash": parts[0], "short_hash": parts[1], "author": parts[2], "date": parts[3],
        "merge": len(parts[4].split()) > 1, "message": parts[5].strip(),
        "files": read_changes(project_dir, "show", "--format=", "-m", "--first-parent", parts[0], withheld=withheld),
    }


def undo_commit(project_dir: Path, commit: str, author: str | None = None) -> dict:
    """Make a new commit that takes back ``commit``; for a merge, all it brought in.

    ``{success, hash, message, files}`` or ``{success, error}``. Nothing is
    changed when it cannot be done. The pull requests' own records stay, since
    they say what was done and are no part of it.
    """
    def no(why: str) -> dict:
        return {"success": False, "error": why}

    what = commit_changes(project_dir, commit) if is_git_repo(project_dir) else None
    if what is None:
        return no("There is no such commit")
    if _run_git(project_dir, "merge-base", "--is-ancestor", what["hash"], "HEAD").returncode:
        return no("That commit is not in the branch that is checked out")
    if _run_git(project_dir, "diff", "--cached", "--quiet").returncode:
        return no("There are staged changes. Commit or unstage them first")
    from havn.engine.pr.merge import records_aside

    with records_aside(project_dir):
        return _undo(project_dir, what, author, no)


def _undo(project_dir: Path, what: dict, author: str | None, no: Callable[[str], dict]) -> dict:
    merge = ["-m", "1"] if what["merge"] else []
    name = project_prefix(project_dir) + ".havn/prs"
    done = _run_git(project_dir, *_identity(project_dir, author), "revert", "--no-commit", *merge, what["hash"], timeout=60)
    if _run_git(project_dir, "ls-tree", "HEAD", "--", name).stdout.strip():
        # Also when the commit touched nothing else: then nothing is left to undo.
        _run_git(project_dir, "checkout", "HEAD", "--", name)
    stuck = _listed(project_dir, _run_git(project_dir, "diff", "--name-only", "--diff-filter=U", "-z").stdout)
    if stuck or done.returncode:
        _run_git(project_dir, "reset", "--merge")
        if stuck:
            return no(f"{', '.join(stuck)} {'has' if len(stuck) == 1 else 'have'} been changed since, in the same lines. Undo it by hand")
        if "local changes" in done.stderr:
            return no("Files it touches have changes that are not committed. Commit or discard them first")
        return no(done.stderr.strip() or "Git could not undo it")
    files = _listed(project_dir, _run_git(project_dir, "diff", "--cached", "--name-only", "-z").stdout)
    if not files:
        _run_git(project_dir, "reset", "--merge")
        return no("It is undone already, so there is nothing to take back")
    first = what["message"].splitlines()[0] if what["message"] else what["short_hash"]
    made = git_commit(project_dir, f'Undo "{first}"\n\nThis reverts commit {what["hash"]}.', author)
    if made is None:
        _run_git(project_dir, "reset", "--merge")
        return no("Git could not make the commit")
    return {"success": True, "hash": made["hash"], "message": made["message"].splitlines()[0], "files": files}
