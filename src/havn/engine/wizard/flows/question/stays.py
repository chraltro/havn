"""An answer nobody saved, that the one who asked has gone on from.

"Who did we earn most from?", "show it per month" and "only that one customer" are three questions to the one who asks
them. The last but one is a button away ("show the previous one"). Those before it stay among what the person has
asked before, each in a conversation of its own, and go when it is discarded or has waited too long, as any other.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable

from havn.engine.utils import or_without
from havn.engine.wizard import sessions
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Ctx, enter

logger = logging.getLogger("havn.wizard")

#: What the conversation is about, whichever of its answers is shown.
_SHARED = ("goal", "typed", "clarifications", "replaces", "of", "idents")


def let_go(ctx: Ctx, version: dict | None, undo: Callable[[Ctx, dict], None]) -> None:
    """Nobody can go back to ``version`` here any more: it stays in a conversation of its own, or what it built goes."""
    if version and version.get("build") and not _stays(ctx, version):
        undo(ctx, version["build"])


def _name(version: dict, locale: str) -> str | None:
    return pick((version.get("plan") or {}).get("title"), locale)


def same_name(version: dict, now: dict, locale: str) -> bool:
    return _name(version, locale) == _name(now, locale)


def _stays(ctx: Ctx, version: dict) -> bool:
    """Whether ``version`` has got a conversation of its own.

    One with the name of the answer that took its place is that answer before it was put right, and gets none.
    """
    if same_name(version, ctx.data, ctx.locale) or version.get("saved") or ctx.session.kind != "new_question":
        return False
    data = {k: copy.deepcopy(ctx.data.get(k)) for k in _SHARED if k in ctx.data} | copy.deepcopy(version)
    own = ctx.data.get("own_question")
    if own in (data.get("feedback") or []):
        data.update(apart=True, own_question=own)
    alone = sessions.Session(id=sessions.new_id(), kind="new_question", user=ctx.session.user,
                             locale=ctx.session.locale, revision=1, data={**data, "built": True, "mode": "change"})

    def put() -> bool:
        enter(Ctx(ctx.rt, alone, ctx.user), "result")
        sessions.save(ctx.rt.project_dir, alone)
        return True

    # The answer that is asked for now is worth more than the one that was left.
    return or_without(False, put, logger, "An earlier answer of session %s was not kept", ctx.session.id)
