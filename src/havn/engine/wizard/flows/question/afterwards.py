"""What the numbers say, written while the reader already has them.

The number is right without the text, and the text takes a language model some seconds. So the result is shown when
the number is ready, with a line that says the text is being written, and it comes on by itself.
"""

from __future__ import annotations

import logging
import secrets

from havn.engine.wizard import sessions
from havn.engine.wizard.flows import Ctx, explain_answer
from havn.engine.wizard.flows.question.result import text_for_the_step
from havn.engine.wizard.flows.question.shared import as_answer, in_full
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard.explain")


class _Quiet:
    """A job handle for work nobody is shown the steps of, and that goes on when the session is left."""

    def check(self) -> None:
        return None


def write_later(ctx: Ctx, plan: dict) -> None:
    """Have the text about the number ``plan`` gives written once the number is shown."""
    ctx.data.update(explanation=None, writing=None)
    # A dashboard is five numbers side by side; each answer's own page offers to have it written.
    if ctx.session.kind != "new_question" or not explain_answer.possible(ctx):
        return
    token = ctx.data["writing"] = secrets.token_hex(4)
    answer, question = as_answer(plan), in_full(ctx)

    def work() -> None:
        made = None
        try:
            made = explain_answer.text(ctx, _Quiet(), answer, question)
        finally:
            _keep(ctx, token, made)

    ctx.later = work


def _keep(ctx: Ctx, token: str, made: dict | None) -> None:
    """Put the text where the number is by now: on the page, or with the answer that has been saved meanwhile."""
    project_dir, session_id = ctx.rt.project_dir, ctx.session.id
    with sessions.lock_for(session_id):
        now = sessions.load(project_dir, session_id)
    if now.data.get("writing") != token:
        return  # another number stands there now
    shown = text_for_the_step(Ctx(ctx.rt, now, ctx.user), made) if made and now.state == "result" else None
    with sessions.lock_for(session_id):
        now = sessions.load(project_dir, session_id)
        if now.data.get("writing") != token:
            return
        now.data.update(explanation=made, writing=None)
        if now.state == "result" and now.step.get("component") == "result":
            now.step["props"].update(explanation=shown, writing=False)
        now.revision += 1
        sessions.save(project_dir, now)
        slug = now.data.get("answer_slug") if now.data.get("confirmed") else None
        if slug and made:
            answers.save_explanation(project_dir, slug, made)
