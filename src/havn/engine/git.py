"""Git detection utilities.

All functions shell out to the git CLI via subprocess. No Python git libraries.
Every function returns None/empty gracefully if not a git repo or git is not installed.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from havn.engine.local_state import complete_gitignore

logger = logging.getLogger("havn.git")

# Pattern for validating branch names (reject shell metacharacters and git-unsafe chars)
_SAFE_BRANCH_RE = re.compile(r"^[\w./#+\-]+$")


def validate_branch_name(name: str) -> bool:
    """Validate that a branch name is safe (no shell injection)."""
    if not name or len(name) > 250:
        return False
    if name.startswith("-") or ".." in name or name.endswith(".lock"):
        return False
    return bool(_SAFE_BRANCH_RE.match(name))


def validate_file_path(path: str) -> bool:
    """Validate that a file path is safe (no shell injection)."""
    if not path or len(path) > 500:
        return False
    if path.startswith("-"):
        return False
    # Reject null bytes and other dangerous characters
    if "\x00" in path:
        return False
    return True


def git_root(project_dir: Path) -> Path:
    """Resolve the git repository root for a project directory.

    When a havn project lives in a subdirectory of a git repo (e.g.
    ``repo/internal_stress_project/``), git commands must run from the repo root
    so that file paths from ``git status --porcelain`` resolve correctly.
    Falls back to *project_dir* if the root cannot be determined.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return project_dir


def run_git(project_dir: Path, *args: str, timeout: int = 10, here: bool = False) -> subprocess.CompletedProcess:
    """Run a git command from the repository root, or from the project with ``here``."""
    root = project_dir if here else git_root(project_dir)
    try:
        return subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(args=["git", *args], returncode=1, stdout="", stderr="")


def project_prefix(project_dir: Path) -> str:
    """Where the project is in its repository, ending in a slash; empty when it is the repository."""
    try:
        inside = project_dir.resolve().relative_to(git_root(project_dir).resolve()).as_posix()
    except ValueError:
        return ""
    return "" if inside == "." else f"{inside}/"


def listed_files(project_dir: Path, output: str) -> list[str]:
    """The files of a ``-z`` listing, relative to the project.

    Git lists from the root of the repository, and the project may be a folder
    in it; a file outside the project comes out as ``../name``. Without ``-z``
    git writes a name such as ``kjøp.sql`` with its letters escaped.
    """
    names = [n for n in output.split("\0") if n]
    root, here = git_root(project_dir).resolve(), project_dir.resolve()
    if root == here:
        return names
    return [Path(os.path.relpath(root / n, here)).as_posix() for n in names]


def is_git_repo(project_dir: Path) -> bool:
    """Check if the directory is inside a git repository."""
    result = run_git(project_dir, "rev-parse", "--is-inside-work-tree")
    return result.returncode == 0 and result.stdout.strip() == "true"


def current_branch(project_dir: Path) -> str | None:
    """Get the current branch name."""
    if not is_git_repo(project_dir):
        return None
    result = run_git(project_dir, "rev-parse", "--abbrev-ref", "HEAD")
    if result.returncode != 0:
        return None
    branch = result.stdout.strip()
    return branch if branch else None


def is_dirty(project_dir: Path, ignore: tuple[str, ...] = ()) -> bool:
    """Check if there are uncommitted changes.

    ``ignore`` is a tuple of path prefixes (posix, relative to the repo root)
    whose changes do not count, e.g. ``(".havn/prs/",)``.
    """
    if not is_git_repo(project_dir):
        return False
    # -uall lists untracked files one by one; without it git collapses a new
    # directory to "?? .havn/", which no prefix below .havn/ would match.
    args = ["status", "--porcelain"] + (["--untracked-files=all"] if ignore else [])
    result = run_git(project_dir, *args)
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        # "XY path" or "XY old -> new" for renames; paths may be quoted.
        paths = [p.strip().strip('"') for p in line[3:].split(" -> ")]
        if not ignore or not all(p.startswith(ignore) for p in paths):
            return True
    return False


def changed_files(project_dir: Path, ref: str = "HEAD") -> list[str]:
    """Get files changed since ref (modified, added, deleted)."""
    if not is_git_repo(project_dir):
        return []
    # Combine staged + unstaged + untracked
    files: set[str] = set()

    for args in (
        ("diff", "--name-only", "-z", ref),                       # modified, added or deleted since ref
        ("diff", "--cached", "--name-only", "-z"),                # staged
        ("ls-files", "--others", "--exclude-standard", "-z"),     # untracked
    ):
        result = run_git(project_dir, *args)
        if result.returncode == 0:
            files.update(listed_files(project_dir, result.stdout))

    return sorted(files)


def last_commit_hash(project_dir: Path) -> str | None:
    """Get the last commit hash."""
    if not is_git_repo(project_dir):
        return None
    result = run_git(project_dir, "rev-parse", "HEAD")
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def last_commit_message(project_dir: Path) -> str | None:
    """Get the last commit message."""
    if not is_git_repo(project_dir):
        return None
    result = run_git(project_dir, "log", "-1", "--format=%s")
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def diff_files_between(project_dir: Path, base_ref: str, head_ref: str) -> list[str]:
    """Get files changed between two refs."""
    if not is_git_repo(project_dir):
        return []
    result = run_git(project_dir, "diff", "--name-only", "-z", f"{base_ref}...{head_ref}")
    if result.returncode != 0:
        # Fall back to two-dot diff
        result = run_git(project_dir, "diff", "--name-only", "-z", base_ref, head_ref)
        if result.returncode != 0:
            return []
    return listed_files(project_dir, result.stdout)


# ---------------------------------------------------------------------------
# Extended git operations
# ---------------------------------------------------------------------------


def git_log(project_dir: Path, limit: int = 20) -> list[dict]:
    """Get commit log with hash, short_hash, message, author, date."""
    if not is_git_repo(project_dir):
        return []
    limit = max(1, min(limit, 500))
    sep = "---GIT_LOG_SEP---"
    fmt = f"%H{sep}%h{sep}%s{sep}%an{sep}%aI"
    result = run_git(project_dir, "log", f"-{limit}", f"--format={fmt}")
    if result.returncode != 0:
        return []
    entries = []
    for line in result.stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split(sep)
        if len(parts) < 5:
            continue
        entries.append({
            "hash": parts[0],
            "short_hash": parts[1],
            "message": parts[2],
            "author": parts[3],
            "date": parts[4],
        })
    return entries


def file_log(project_dir: Path, path: str, limit: int = 50) -> list[dict]:
    """The commits that changed ``path``, a file of the project, newest first."""
    if not is_git_repo(project_dir) or not validate_file_path(path):
        return []
    told = run_git(project_dir, "log", f"-{max(1, min(limit, 500))}", "--format=%H%x00%s%x00%an%x00%aI", "--",
                    f":(top,literal){project_prefix(project_dir)}{path}")
    entries = [line.split("\0") for line in told.stdout.splitlines()] if told.returncode == 0 else []
    return [dict(zip(("hash", "message", "author", "date"), e)) for e in entries if len(e) == 4]


def file_at(project_dir: Path, path: str, commit: str) -> str | None:
    """What ``path`` held at ``commit``; None when it was not there."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit) or not is_git_repo(project_dir) or not validate_file_path(path):
        return None
    told = run_git(project_dir, "show", f"{commit}:{project_prefix(project_dir)}{path}")
    return told.stdout if told.returncode == 0 else None


def git_diff(project_dir: Path, file: str | None = None, staged: bool = False) -> str:
    """Get diff text. Optionally for a specific file or staged changes."""
    if not is_git_repo(project_dir):
        return ""
    args = ["diff"]
    if staged:
        args.append("--cached")
    if file is not None:
        if not validate_file_path(file):
            return ""
        args.append("--")
        args.append(file)
    result = run_git(project_dir, *args, here=file is not None)
    if result.returncode != 0:
        return ""
    return result.stdout


def git_stage(project_dir: Path, files: list[str]) -> bool:
    """Stage files (git add). Returns True on success."""
    if not is_git_repo(project_dir):
        return False
    if not files:
        return False
    for f in files:
        if not validate_file_path(f):
            return False
    result = run_git(project_dir, "add", "--", *files, here=True)
    return result.returncode == 0


def git_unstage(project_dir: Path, files: list[str]) -> bool:
    """Unstage files (git reset HEAD). Returns True on success."""
    if not is_git_repo(project_dir):
        return False
    if not files:
        return False
    for f in files:
        if not validate_file_path(f):
            return False
    result = run_git(project_dir, "reset", "HEAD", "--", *files, here=True)
    return result.returncode == 0


def git_identity(project_dir: Path, author: str | None) -> list[str]:
    """What git needs to commit where nobody has told it who they are."""
    if run_git(project_dir, "var", "GIT_COMMITTER_IDENT").returncode == 0:
        return []
    return ["-c", f"user.name={author or 'havn'}", "-c", "user.email=havn@localhost"]


def signed_by(project_dir: Path, author: str | None) -> list[str]:
    """Git options that put ``author`` on a commit made by a command without ``--author``, such as a merge."""
    name = _plain_name(author)
    return git_identity(project_dir,
                        name) + (["-c", f"author.name={name}", "-c", "author.email=havn@localhost"] if name else [])


def _plain_name(author: str | None) -> str:
    return re.sub(r"[<>\x00-\x1f]", " ", author or "").strip()


def default_branch(project_dir: Path) -> str:
    """The branch changes are merged into: main, master, or the one that is checked out."""
    for ref in ("main", "master"):
        if run_git(project_dir, "rev-parse", "--verify", "--quiet", f"refs/heads/{ref}").returncode == 0:
            return ref
    return current_branch(project_dir) or "main"


def git_commit(project_dir: Path, message: str, author: str | None = None) -> dict | None:
    """Create a commit. Returns {hash, message} or None on failure.

    ``author`` is the signed-in person's name. Several people commit through
    one server, and git only knows the account the server runs as.
    """
    if not is_git_repo(project_dir):
        return None
    if not message or not message.strip():
        return None
    name = _plain_name(author)
    signed = [f"--author={name} <havn@localhost>"] if name else []
    result = run_git(project_dir, *git_identity(project_dir, name), "commit", *signed, "-m", message)
    if result.returncode != 0:
        return None
    # Get the hash of the new commit
    hash_result = run_git(project_dir, "rev-parse", "HEAD")
    if hash_result.returncode != 0:
        return None
    return {
        "hash": hash_result.stdout.strip(),
        "message": message,
    }


def commit_files(project_dir: Path, files: list[str], message: str, author: str | None = None) -> str | None:
    """Commit ``files``, relative to the project, and nothing else: what is staged or changed beside them stays as it is.

    Returns the hash. None when there is nothing in them to commit, when git leaves them out, or when no branch is checked out, such as in
    the middle of a rebase or a merge.
    """
    if not files or not all(map(validate_file_path, files)) or current_branch(project_dir) in (None, "HEAD"):
        return None
    ignored = set(run_git(project_dir, "check-ignore", "--", *files, here=True).stdout.splitlines())
    changed = set(changed_files(project_dir) if last_commit_hash(project_dir) else files)
    files = [f for f in files if f in changed and f not in ignored]
    if not files or not git_stage(project_dir, files):
        return None
    name = _plain_name(author)
    signed = [f"--author={name} <havn@localhost>"] if name else []
    done = run_git(project_dir, *git_identity(project_dir, name), "commit", "--only", *signed, "-m", message, "--",
                   *files, here=True)
    if done.returncode != 0:
        git_unstage(project_dir, files)
        return None
    return last_commit_hash(project_dir)


def git_pull(project_dir: Path, remote: str = "origin", branch: str | None = None, author: str | None = None) -> dict:
    """Pull from remote. Returns {success, output, error, commits}."""
    if not is_git_repo(project_dir):
        return {"success": False, "output": "", "error": "Not a git repository"}
    if not validate_branch_name(remote):
        return {"success": False, "output": "", "error": "Invalid remote name"}
    args = ["pull", remote]
    if branch is not None:
        if not validate_branch_name(branch):
            return {"success": False, "output": "", "error": "Invalid branch name"}
        args.append(branch)
    before = last_commit_hash(project_dir)
    # Git asks how to put two histories together where nobody has chosen. Answers saved here are commits the remote does not have.
    chosen = any(run_git(project_dir, "config", "--get", key).returncode == 0 for key in ("pull.rebase", "pull.ff"))
    how = [] if chosen else ["-c", "pull.rebase=false"]
    result = run_git(project_dir, *signed_by(project_dir, author), *how, *args, timeout=30)
    return {
        "success": result.returncode == 0,
        "output": result.stdout.strip(),
        "error": result.stderr.strip() if result.returncode != 0 else "",
        "commits": _count(project_dir, f"{before}..HEAD") if before else None,
    }


def git_push(project_dir: Path, remote: str = "origin", branch: str | None = None) -> dict:
    """Push to remote. Returns {success, output, error, commits}."""
    if not is_git_repo(project_dir):
        return {"success": False, "output": "", "error": "Not a git repository"}
    if not validate_branch_name(remote):
        return {"success": False, "output": "", "error": "Invalid remote name"}
    waiting = _count(project_dir, "@{u}..HEAD")
    args = ["push", remote]
    if branch is not None:
        if not validate_branch_name(branch):
            return {"success": False, "output": "", "error": "Invalid branch name"}
        args.append(branch)
    result = run_git(project_dir, *args, timeout=30)
    return {
        "success": result.returncode == 0,
        "output": result.stdout.strip(),
        "error": result.stderr.strip() if result.returncode != 0 else "",
        "commits": waiting,
    }


def _count(project_dir: Path, commits: str) -> int | None:
    """How many commits a range such as ``@{u}..HEAD`` holds; None where one end of it does not exist."""
    result = run_git(project_dir, "rev-list", "--count", commits)
    return int(result.stdout) if result.returncode == 0 and result.stdout.strip().isdigit() else None


def git_branches(project_dir: Path) -> list[dict]:
    """List branches. Returns list of {name, is_current, is_remote, is_default}."""
    if not is_git_repo(project_dir):
        return []
    result = run_git(project_dir, "branch", "-a", "--no-color")
    if result.returncode != 0:
        return []
    branches = []
    default = default_branch(project_dir)
    for line in result.stdout.strip().split("\n"):
        if not line.strip():
            continue
        is_current = line.startswith("*")
        name = line.lstrip("* ").strip()
        # Skip HEAD pointers like "remotes/origin/HEAD -> origin/main"
        if " -> " in name:
            continue
        is_remote = name.startswith("remotes/")
        if is_remote:
            # Strip "remotes/" prefix for display
            name = name[len("remotes/"):]
        branches.append({
            "name": name,
            "is_current": is_current,
            "is_remote": is_remote,
            "is_default": name == default and not is_remote,
        })
    return branches


def git_create_branch(project_dir: Path, name: str, checkout: bool = True) -> bool:
    """Create a new branch. Optionally check it out. Returns True on success."""
    if not is_git_repo(project_dir):
        return False
    if not validate_branch_name(name):
        return False
    if checkout:
        result = run_git(project_dir, "checkout", "-b", name)
    else:
        result = run_git(project_dir, "branch", name)
    return result.returncode == 0


def git_checkout_branch(project_dir: Path, name: str) -> dict:
    """Checkout a branch. Returns {success, error}."""
    if not is_git_repo(project_dir):
        return {"success": False, "error": "Not a git repository"}
    if not validate_branch_name(name):
        return {"success": False, "error": "Invalid branch name"}
    result = run_git(project_dir, "checkout", name)
    return {
        "success": result.returncode == 0,
        "error": result.stderr.strip() if result.returncode != 0 else "",
    }


def git_delete_branch(project_dir: Path, name: str) -> dict:
    """Delete a branch. Returns {success, error}."""
    if not is_git_repo(project_dir):
        return {"success": False, "error": "Not a git repository"}
    if not validate_branch_name(name):
        return {"success": False, "error": "Invalid branch name"}
    result = run_git(project_dir, "branch", "-d", name)
    return {
        "success": result.returncode == 0,
        "error": result.stderr.strip() if result.returncode != 0 else "",
    }


def git_stash(project_dir: Path, message: str | None = None) -> dict:
    """Stash changes. Returns {success, output}."""
    if not is_git_repo(project_dir):
        return {"success": False, "output": "Not a git repository"}
    args = ["stash", "push"]
    if message:
        args.extend(["-m", message])
    result = run_git(project_dir, *args)
    return {
        "success": result.returncode == 0,
        "output": result.stdout.strip(),
    }


def git_stash_pop(project_dir: Path) -> dict:
    """Pop the latest stash. Returns {success, output, error}."""
    if not is_git_repo(project_dir):
        return {"success": False, "output": "", "error": "Not a git repository"}
    result = run_git(project_dir, "stash", "pop")
    return {
        "success": result.returncode == 0,
        "output": result.stdout.strip(),
        "error": result.stderr.strip() if result.returncode != 0 else "",
    }


def git_stash_list(project_dir: Path) -> list[dict]:
    """List stashes. Returns list of {index, message}."""
    if not is_git_repo(project_dir):
        return []
    result = run_git(project_dir, "stash", "list")
    if result.returncode != 0:
        return []
    stashes = []
    for line in result.stdout.strip().split("\n"):
        if not line:
            continue
        # Format: "stash@{0}: WIP on main: abc1234 message" or "stash@{0}: On main: message"
        match = re.match(r"stash@\{(\d+)\}:\s*(.*)", line)
        if match:
            stashes.append({
                "index": int(match.group(1)),
                "message": match.group(2),
            })
    return stashes


def git_discard_changes(project_dir: Path, files: list[str]) -> bool:
    """Discard working directory changes (git checkout -- files). Returns True on success."""
    if not is_git_repo(project_dir):
        return False
    if not files:
        return False
    for f in files:
        if not validate_file_path(f):
            return False
    result = run_git(project_dir, "checkout", "--", *files, here=True)
    return result.returncode == 0


def git_remote_url(project_dir: Path) -> str | None:
    """Get the origin remote URL."""
    if not is_git_repo(project_dir):
        return None
    result = run_git(project_dir, "remote", "get-url", "origin")
    if result.returncode != 0:
        return None
    url = result.stdout.strip()
    return url if url else None


def git_init(project_dir: Path, initial_branch: str = "main") -> dict:
    """Initialize a new git repository in the project directory.

    Returns ``{success, error}``. Refuses to reinitialize if the directory
    already contains a git repository.
    """
    if is_git_repo(project_dir):
        return {"success": False, "error": "Already a git repository"}
    if not validate_branch_name(initial_branch):
        return {"success": False, "error": "Invalid initial branch name"}
    # Use -b only on git >= 2.28; fall back to init + rename on older versions
    result = subprocess.run(
        ["git", "init", "-b", initial_branch],
        cwd=project_dir,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        # Retry without -b for older git
        result = subprocess.run(
            ["git", "init"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return {
                "success": False,
                "error": result.stderr.strip() or "git init failed",
            }
        # Rename default branch if the old init created "master"
        run_git(project_dir, "symbolic-ref", "HEAD", f"refs/heads/{initial_branch}")
    return {"success": True, "output": result.stdout.strip()}


#: Folders whose files are the project's own work. ``data/`` is not here: it
#: holds the files people put in, and those can be about persons.
_OWN_FOLDERS = (
    "transform", "ingest", "export", "macros", "metrics", "seeds", "notebooks", "orchestration", "tests", "contracts",
    "simple", "docs", ".github", ".havn/prs", ".havn/README.md",
)
#: A larger file is data, whatever folder it is in.
_LARGEST_FIRST = 2 * 1024 * 1024


def start_history(project_dir: Path, author: str | None = None, initial_branch: str = "main") -> dict:
    """Make the project a repository and commit what is in it.

    What must never be in it, such as ``.env`` and the warehouse, is written to
    ``.gitignore`` first. Returns ``{success, error, committed}``; git missing or
    a project already in a repository is an answer, not an exception.
    """
    project_dir = Path(project_dir)
    if is_git_repo(project_dir):
        return {"success": False, "error": "Already a git repository"}
    complete_gitignore(project_dir)
    try:
        started = git_init(project_dir, initial_branch)
    except (OSError, subprocess.TimeoutExpired):
        return {"success": False, "error": "Git is not installed on the machine havn runs on"}
    if not started["success"]:
        return started
    found = run_git(project_dir, "ls-files", "--others", "--exclude-standard", "-z", here=True, timeout=60)
    own = [
        name for name in found.stdout.split("\0")
        if name and ("/" not in name or name.startswith(tuple(f"{f}/" for f in _OWN_FOLDERS)) or name in _OWN_FOLDERS)
        and _may_keep(project_dir / name)
    ]
    # In parts, for the length a command line may have.
    for at in range(0, len(own), 200):
        run_git(project_dir, "add", "--", *own[at:at + 200], here=True, timeout=60)
    done = git_commit(project_dir, "The project as it was when its history started", author) if own else None
    return {**started, "committed": len(own) if done else 0}


def _may_keep(path: Path) -> bool:
    """Whether a file may be in the first commit: no link, not large, and no key or password file."""
    name = path.name.lower()
    if path.is_symlink() or name.startswith(".env") or name.endswith((".pem", ".key", ".p12", ".pfx")):
        return False
    try:
        return path.stat().st_size <= _LARGEST_FIRST
    except OSError:
        return False


def git_status_detailed(project_dir: Path) -> list[dict]:
    """Get detailed file status with staged/unstaged distinction.

    Returns list of {path, status, staged} where status is one of:
    M (modified), A (added), D (deleted), R (renamed), C (copied), U (untracked).
    """
    if not is_git_repo(project_dir):
        return []
    result = run_git(project_dir, "status", "--porcelain", "-u", "-z")
    if result.returncode != 0:
        return []
    files: list[dict] = []
    seen: set[str] = set()
    entries = iter(result.stdout.split("\0"))
    for line in entries:
        if len(line) < 4:
            continue
        index_status = line[0]
        work_status = line[1]
        path = listed_files(project_dir, line[3:])[0]
        if index_status in "RC" or work_status in "RC":
            next(entries, None)  # the name it had before
        # Staged changes
        if index_status not in (" ", "?"):
            key = f"staged:{path}"
            if key not in seen:
                seen.add(key)
                files.append({"path": path, "status": index_status, "staged": True})
        # Unstaged changes
        if work_status not in (" ", "?") and index_status != "?":
            key = f"unstaged:{path}"
            if key not in seen:
                seen.add(key)
                files.append({"path": path, "status": work_status, "staged": False})
        # Untracked
        if index_status == "?" and work_status == "?":
            key = f"unstaged:{path}"
            if key not in seen:
                seen.add(key)
                files.append({"path": path, "status": "U", "staged": False})
    return files


def worktree_cleanup(project_dir: Path, worktree_path: Path) -> None:
    """Best-effort cleanup of a worktree. Safe to call even if nothing exists."""
    try:
        if worktree_path.exists():
            run_git(
                project_dir,
                "worktree",
                "remove",
                "--force",
                str(worktree_path),
                timeout=30,
            )
    except Exception as e:
        logger.debug("Worktree cleanup raised: %s", e)
    # If git still thinks the worktree exists but the path is gone, prune it
    try:
        run_git(project_dir, "worktree", "prune", timeout=10)
    except Exception:
        pass
    # Final belt-and-braces: rm -rf the directory if git left it behind
    if worktree_path.exists():
        try:
            shutil.rmtree(worktree_path, ignore_errors=True)
        except Exception:
            pass
