"""What havn is to remember: notes for everybody, and each person's own (:mod:`havn.engine.wizard.notes`)."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.audit import log_audit
from havn.engine.wizard import notes
from havn.engine.wizard.copy import t
from havn.server.deps import get_auth_enabled, get_project_dir, get_shared_conn
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import has_all, locale_of, name_of_person, require_enabled

router = APIRouter()

Whose = Literal["everyone", "own", "suggested"]


def _signed_in(request: Request) -> dict:
    require_enabled()
    return _require_permission(request, "read")


def _list(user: dict) -> dict:
    may = has_all(user, "write")
    return {**notes.listed(get_project_dir(), user, may), "can_write": may, "alone": not get_auth_enabled()}


@router.get("/api/simple/notes")
def get_notes(request: Request) -> dict:
    """Those for everybody, one's own, and the suggestions this person may see."""
    return _list(_signed_in(request))


class NewNote(BaseModel):
    whose: Literal["everyone", "own"]
    text: str = Field(max_length=2000)


@router.post("/api/simple/notes")
def add_note(body: NewNote, request: Request) -> dict:
    """Write one. For everybody it takes the right to change answers: without it, it is a suggestion."""
    user = _signed_in(request)
    whose = "suggested" if body.whose == "everyone" and not has_all(user, "write") else body.whose
    with _told(request):
        notes.add(get_project_dir(), user, whose, body.text, name_of_person(user))
    _log(user, whose, "added")
    return _list(user)


class NoteChange(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    paused: bool | None = None
    #: Take a suggestion in, or give a note of one's own to everybody.
    for_everyone: bool = False


@router.put("/api/simple/notes/{whose}/{note}")
def change_note(whose: Whose, note: str, body: NoteChange, request: Request) -> dict:
    user = _signed_in(request)
    if whose != "own":
        _require_permission(request, "write")
    with _told(request):
        if body.for_everyone and whose != "everyone":
            _to_everyone(user, whose, note)
        else:
            notes.change(get_project_dir(), user, whose, note, name_of_person(user), text=body.text, paused=body.paused)
            _log(user, whose, "changed")
    return _list(user)


def _to_everyone(user: dict, whose: str, note: str) -> None:
    to = "everyone" if has_all(user, "write") else "suggested"
    notes.move(get_project_dir(), user, whose, note, to, name_of_person(user))
    _log(user, to, "added")


@router.delete("/api/simple/notes/{whose}/{note}")
def remove_note(whose: Whose, note: str, request: Request) -> dict:
    """Take it away. Whoever made a suggestion may take it back."""
    user = _signed_in(request)
    if whose == "everyone":
        _require_permission(request, "write")
    with _told(request):
        notes.remove(get_project_dir(), user, whose, note, has_all(user, "write"))
    _log(user, whose, "removed")
    return _list(user)


@contextmanager
def _told(request: Request) -> Iterator[None]:
    """What is wrong with a note, in the language of the page."""
    try:
        yield
    except notes.NoteError as e:
        raise HTTPException(400, t(str(e), locale_of(request))) from e
    except KeyError as e:
        raise HTTPException(404, t("notes.gone", locale_of(request))) from e


def _log(user: dict, whose: str, what: str) -> None:
    """A person's own notes are nobody else's business, and are not in the log."""
    if whose == "own":
        return
    cursor = get_shared_conn().cursor()
    try:
        log_audit(cursor, user=str(user.get("username") or "local"), action="note_" + what,
                  resource="simple/notes.yml" if whose == "everyone" else "suggestion")
    finally:
        cursor.close()
