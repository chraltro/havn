"""The checked-out branch, read from git's own files without running git."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from havn.textio import read_project_text


# ---------------------------------------------------------------------------
# Git HEAD, read from the files
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GitHead:
    """What is checked out, as far as ``.git/HEAD`` says."""

    in_repo: bool = False
    branch: str | None = None
    detached: bool = False
    sha: str | None = None
    git_dir: str | None = None
    common_dir: str | None = None

    @property
    def key(self) -> str:
        """A string that changes exactly when the checkout does."""
        if not self.in_repo:
            return "none"
        if self.branch:
            return f"branch:{self.branch}"
        return f"detached:{self.sha or ''}"


def _find_git_dirs(start: Path) -> tuple[Path, Path] | None:
    """``(git_dir, common_dir)`` for the repository containing ``start``.

    Handles the ``.git`` *file* of a worktree or submodule (``gitdir: ...``)
    and the ``commondir`` file that points a worktree at the shared refs.
    """
    try:
        start = start.resolve()
    except OSError:
        pass
    for d in (start, *start.parents):
        dotgit = d / ".git"
        try:
            if dotgit.is_dir():
                git_dir = dotgit
            elif dotgit.is_file():
                text = read_project_text(dotgit).strip()
                if not text.startswith("gitdir:"):
                    return None
                git_dir = Path(text[len("gitdir:"):].strip())
                if not git_dir.is_absolute():
                    git_dir = d / git_dir
            else:
                continue
            common = git_dir
            commondir = git_dir / "commondir"
            if commondir.is_file():
                c = Path(read_project_text(commondir).strip())
                common = c if c.is_absolute() else git_dir / c
            return git_dir, common
        except OSError:
            return None
    return None


def _packed_refs(common: Path) -> dict[str, str]:
    path = common / "packed-refs"
    out: dict[str, str] = {}
    try:
        text = read_project_text(path)
    except OSError:
        return out
    for line in text.splitlines():
        if not line or line.startswith(("#", "^")):
            continue
        parts = line.split(" ", 1)
        if len(parts) == 2:
            out[parts[1].strip()] = parts[0].strip()
    return out


def _resolve_ref(common: Path, ref: str) -> str | None:
    loose = common / ref
    try:
        if loose.is_file():
            return read_project_text(loose).strip() or None
    except OSError:
        return None
    return _packed_refs(common).get(ref)


def read_git_head(project_dir: Path | str) -> GitHead:
    """The checked-out branch of the repository holding ``project_dir``.

    Never raises and never runs git: it is called on every config load and,
    in ``havn serve``, on every request (throttled). No repository, an
    unreadable HEAD and a detached HEAD all come back as values.
    """
    dirs = _find_git_dirs(Path(project_dir))
    if dirs is None:
        return GitHead()
    git_dir, common = dirs
    try:
        head = read_project_text(git_dir / "HEAD").strip()
    except OSError:
        return GitHead(in_repo=True, detached=True, git_dir=str(git_dir), common_dir=str(common))
    if head.startswith("ref:"):
        ref = head[len("ref:"):].strip()
        if ref.startswith("refs/heads/"):
            return GitHead(
                in_repo=True,
                branch=ref[len("refs/heads/"):],
                sha=_resolve_ref(common, ref),
                git_dir=str(git_dir),
                common_dir=str(common),
            )
        return GitHead(in_repo=True, detached=True, git_dir=str(git_dir), common_dir=str(common))
    return GitHead(
        in_repo=True, detached=True, sha=head or None,
        git_dir=str(git_dir), common_dir=str(common),
    )


def _local_branch_exists(head: GitHead, name: str) -> bool:
    if not head.common_dir:
        return False
    return _resolve_ref(Path(head.common_dir), f"refs/heads/{name}") is not None


def detect_main_branches(head: GitHead) -> list[str]:
    """``main``, or ``master`` in a repository that has a master and no main."""
    if _local_branch_exists(head, "main"):
        return ["main"]
    if _local_branch_exists(head, "master"):
        return ["master"]
    return ["main"]
