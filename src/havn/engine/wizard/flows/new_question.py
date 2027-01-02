"""Flow ``new_question``: from what someone wants to know to a checked number.

goal → planning (→ clarify) (→ plan_review) → building → result → schedule →
question_done, with problem. A question goes from its plan straight to the
number, and the plan is folded beside it. It stops at the plan first when that
reads hidden columns, or when the workspace has chosen to read every plan. A ready question (a playbook) never calls a
model. A question in the user's own words is routed, and when no playbook
fits, the model writes a plan; the static checks, verification, the build
and reconciliation decide whether it stands. A plan that fails is repaired
at most ``max_repair_rounds`` times, then everything it wrote is undone.

A question that is best answered in words ("five key findings", "why did sales
fall?") goes from planning to looking and findings (:mod:`.question.findings`).

The user may change the plan or the result in words as often as they like,
and so for an answer that is saved (follow_up → planning …). The model then
gets the plan it is to change. The answer that stands (``before`` in the
session's data) keeps its files and tables until the new one is confirmed.
"""

from __future__ import annotations

import logging

from havn.engine.wizard.flows import Flow, State, register_flow
from havn.engine.wizard.flows.question.asking import (
    accounts_handle,
    accounts_step,
    begin_from_saved,
    clarify_handle,
    clarify_step,
    follow_up_handle,
    follow_up_step,
    goal_handle,
    goal_step,
    plan_review_handle,
    plan_review_step,
    planning_job,
    planning_step,
    planning_tasks,
)
from havn.engine.wizard.flows.question.building import build_the_plan, building_step
from havn.engine.wizard.flows.question.findings import (
    findings_handle,
    findings_step,
    looking_job,
    looking_step,
    looking_tasks,
)
from havn.engine.wizard.flows.question.own_names import abandon
from havn.engine.wizard.flows.question.placing import placing_job, placing_step
from havn.engine.wizard.flows.question.result import (
    proposal_handle,
    proposal_step,
    question_done_handle,
    question_done_step,
    result_handle,
    result_step,
    swap_handle,
    swap_step,
    telling_job,
    telling_step,
)
from havn.engine.wizard.flows.question.schedule import schedule_handle, schedule_step
from havn.engine.wizard.flows.question.shared import BUILD_TASKS, known_identifiers

logger = logging.getLogger("havn.wizard")


# ---------------------------------------------------------------------------
# question_done
# ---------------------------------------------------------------------------


FLOW = register_flow(Flow(
    kind="new_question",
    start="goal",
    total=4,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=known_identifiers,
    abandon=abandon,
    begin=begin_from_saved,
    states={
        "goal": State("goal", goal_step, goal_handle, index=1),
        "follow_up": State("follow_up", follow_up_step, follow_up_handle, index=1, unused=True),
        "planning": State("planning", planning_step, job=planning_job, tasks=planning_tasks, index=2),
        "accounts": State("accounts", accounts_step, accounts_handle, index=2),
        "clarify": State("clarify", clarify_step, clarify_handle, index=2),
        "plan_review": State("plan_review", plan_review_step, plan_review_handle, index=2),
        "building": State("building", building_step, job=build_the_plan,
                          tasks=lambda ctx: list(BUILD_TASKS), index=3),
        "proposal": State("proposal", proposal_step, proposal_handle, index=4),
        "result": State("result", result_step, result_handle, index=4),
        "telling": State("telling", telling_step, job=telling_job, tasks=lambda ctx: [("tell", "task.tell")], index=4),
        "looking": State("looking", looking_step, job=looking_job, tasks=looking_tasks, index=2),
        "findings": State("findings", findings_step, findings_handle, index=4),
        "swap": State("swap", swap_step, swap_handle),
        "placing": State("placing", placing_step, job=placing_job, tasks=lambda ctx: list(BUILD_TASKS), index=4),
        "schedule": State("schedule", schedule_step, schedule_handle),
        "question_done": State("question_done", question_done_step, question_done_handle, terminal=True),
    },
))
