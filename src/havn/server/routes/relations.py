"""Relations between tables: the ones in ``relations.yml``, and the ones havn suggests."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import DbConnReadOnly, _get_config, _get_project_dir, _require_permission

router = APIRouter()


class RelationIn(BaseModel):
    many: str = Field(max_length=400)
    one: str = Field(max_length=400)
    active: bool = True


class RelationsIn(BaseModel):
    relations: list[RelationIn] = Field(max_length=500)
    columns: dict[str, str] = Field(default_factory=dict, max_length=2000)
    #: What the file was when it was read here, so that nobody writes over what somebody else has written since.
    stamp: str | None = None


def _shown() -> dict:
    from havn.engine.dashboards import relations

    project_dir = _get_project_dir()
    now, problems = relations.load(project_dir)
    return {"relations": [r.to_dict() for r in now.relations], "columns": now.columns, "problems": problems, "file": relations.FILE,
            "stamp": relations.stamp(project_dir)}


@router.get("/api/relations")
def read_relations(request: Request) -> dict:
    _require_permission(request, "read")
    return _shown()


@router.put("/api/relations")
def save_relations(request: Request, req: RelationsIn) -> dict:
    """Write the file. The dashboards follow at once."""
    _require_permission(request, "write")
    from havn.engine.dashboards import relations

    project_dir = _get_project_dir()
    if req.stamp is not None and req.stamp != relations.stamp(project_dir):
        raise HTTPException(409, f"{relations.FILE} was changed somewhere else. Open it again.")
    _, problems = relations.load(project_dir)
    if problems:
        raise HTTPException(409, f"Put {relations.FILE} right first: {problems[0]}")
    try:
        relations.write(project_dir, relations.Relations([relations.Relation(r.many.strip(), r.one.strip(), r.active) for r in req.relations], req.columns))
    except relations.RelationError as e:
        raise HTTPException(400, str(e)) from e
    return _shown()


@router.post("/api/relations/suggest")
def suggest_relations(request: Request, conn: DbConnReadOnly) -> dict:
    """Relations that are not in the file, tried on the data as the one who asks."""
    user = _require_permission(request, "write")
    from havn.engine.dashboards import relation_finder, relations
    from havn.engine.governance.catalog import pinned
    from havn.engine.governed_query import QueryIdentity

    project_dir = _get_project_dir()
    with pinned():
        return relation_finder.suggest(conn, project_dir, QueryIdentity.from_user(user), relations.load(project_dir)[0], _get_config())
