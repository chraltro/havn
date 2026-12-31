"""SQL linting endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.project_check import as_marks
from havn.lint.linter import LintRefused, fixed_text, lint, lint_file, lint_fixes
from havn.server.deps import get_config, get_project_dir, require_permission
from havn.server.routes.files import keeping_versions, safe_project_path
from havn.textio import read_project_text

router = APIRouter()


# --- Pydantic models ---


class LintFileRequest(BaseModel):
    path: str = Field(..., max_length=1000)
    fix: bool = False
    content: str | None = Field(None, max_length=1_000_000)


class LintConfigRequest(BaseModel):
    content: str = Field(..., max_length=100_000)


# --- Lint endpoints ---


@router.post("/api/lint")
def lint_endpoint(request: Request, fix: bool = False) -> dict:
    """Run SQLFluff on transform files."""
    user = require_permission(request, "execute")

    config = get_config()
    transform = get_project_dir() / "transform"
    with keeping_versions(user, transform.rglob("*.sql") if fix else []):
        count, violations, fixed = lint(
            transform,
            fix=fix,
            dialect=config.lint.dialect,
            rules=config.lint.rules or None,
        )
    return {"count": count, "violations": violations, "fixed": fixed}


@router.get("/api/lint/fixes")
def lint_fixes_endpoint(request: Request) -> dict:
    """What a fix would change in each file. Changes nothing."""
    require_permission(request, "write")

    config = get_config()
    try:
        return {"files": lint_fixes(
            get_project_dir() / "transform", dialect=config.lint.dialect, rules=config.lint.rules or None)}
    except LintRefused as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/api/lint/file")
def lint_file_endpoint(request: Request, req: LintFileRequest) -> dict:
    """Run SQLFluff on a single SQL file, or find the settings in project.yml that havn does not know.

    Linting a buffer reads it and returns violations, which is no more than a
    viewer can already do by opening the file, so a plain check needs only
    read. Auto-fix rewrites the file and needs write. The editor polls this
    for diagnostics on an idle debounce and would otherwise be closed to every
    viewer in the project.
    """
    user = require_permission(request, "write" if req.fix else "read")

    project_dir = get_project_dir()
    config = get_config()
    # Containment is by path parts, not by string prefix: `/proj-backup`
    # starts with `/proj`, and a plain `startswith` let a viewer read a `.sql`
    # file in a sibling directory through this endpoint.
    file_path = safe_project_path(project_dir, req.path)
    if file_path == project_dir.resolve() / "project.yml" and not req.fix:
        found = as_marks(read_project_text(file_path) if req.content is None else req.content)
        return {"count": len(found), "violations": found, "fixed": 0, "content": None}
    if file_path.suffix != ".sql":
        raise HTTPException(status_code=400, detail="Not a SQL file")

    try:
        with keeping_versions(user, [file_path] if req.fix else []):
            count, violations, fixed, new_content = lint_file(
                file_path,
                project_dir=project_dir,
                fix=req.fix,
                dialect=config.lint.dialect,
                rules=config.lint.rules or None,
                content=req.content,
            )
    except LintRefused as e:
        raise HTTPException(status_code=400, detail=str(e))
    # A check returns violations only. `new_content` is the whole file, and
    # returning it on a read-permission call would hand a viewer the contents
    # of any .sql file in the project through what is meant to be a
    # diagnostics poll. Only a fix, which needs write, returns content.
    return {
        "count": count,
        "violations": violations,
        "fixed": fixed,
        "content": new_content if req.fix else None,
    }


class FormatSqlRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=1_000_000)
    rules: list[str] | None = Field(None, max_length=50)


@router.post("/api/format-sql")
def format_sql_endpoint(request: Request, req: FormatSqlRequest) -> dict:
    """Format SQL with the project's rules, or fix what breaks the rules in ``rules`` only. Writes nothing."""
    require_permission(request, "read")

    config = get_config()
    try:
        formatted = fixed_text(
            req.sql, get_project_dir(), dialect=config.lint.dialect, rules=req.rules or config.lint.rules or None)
    except Exception:
        return {"formatted": req.sql}
    return {"formatted": formatted if req.rules else (formatted or req.sql).strip()}


@router.get("/api/lint/config")
def get_lint_config(request: Request) -> dict:
    """Get the .sqlfluff config file contents."""
    require_permission(request, "read")
    sqlfluff_path = get_project_dir() / ".sqlfluff"
    if not sqlfluff_path.exists():
        return {"exists": False, "content": ""}
    return {"exists": True, "content": read_project_text(sqlfluff_path)}


@router.put("/api/lint/config")
def save_lint_config(request: Request, req: LintConfigRequest) -> dict:
    """Save the .sqlfluff config file."""
    require_permission(request, "write")
    sqlfluff_path = get_project_dir() / ".sqlfluff"
    sqlfluff_path.write_text(req.content, encoding="utf-8")
    return {"status": "saved"}


@router.delete("/api/lint/config")
def delete_lint_config(request: Request) -> dict:
    """Delete the .sqlfluff config file (revert to defaults)."""
    require_permission(request, "write")
    sqlfluff_path = get_project_dir() / ".sqlfluff"
    if sqlfluff_path.exists():
        sqlfluff_path.unlink()
    return {"status": "deleted"}
