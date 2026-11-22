from __future__ import annotations

import json

from .decisions import DECISIONS_SECTION
from .models import BacklogTask


def task_context(t: BacklogTask) -> str:
    context = {
        "id": t.task_id,
        "title": t.title,
        "priority": t.priority.value,
        "dependencies": t.dependencies,
        "acceptance_criteria": t.acceptance_criteria,
        "acceptance_ids": {f"AC-{i+1}": text for i, text in enumerate(t.acceptance_criteria)},
        "next_action": t.next_action,
        "task_agreement": t.contract,
    }
    if t.description:
        context["description"] = t.description
    if revision := t.review_revision:
        context["requested_revision"] = {"previous_checkpoint": revision["checkpoint"], "review_notes": revision["note"]}
    if lessons := t.recalled_lessons:
        context["earlier_lessons"] = {
            "guidance": "Use as background and verify against the current repository and task agreement.",
            "lessons": [{"title": lesson["title"], "text": lesson["text"], "source": lesson["source"]} for lesson in lessons],
        }
    return json.dumps(context, indent=2)


HARNESS_RULES = """Requirements enforced by the harness:
- Do not edit BACKLOG.md or .manager/.
- Do not push, create PRs, publish packages, deploy, or alter remote repositories/services.
- Do not commit; the harness creates local checkpoint commits."""


def implement(t: BacklogTask) -> str:
    return f"""You are the implementer for this task. Work directly in the current isolated Git worktree. You plan and implement in this one session; no separate planner or reviewer will check your plan first.

Task:
{task_context(t)}

First inspect the repository and decide on an approach. If a material decision is missing from the task and reasonable answers would change the result, do not edit any files. Ask the one question whose answer matters most, with up to three likely answers the operator can pick from, then stop. Reply with ONLY JSON:
{{"status":"NEEDS_CLARIFICATION","question":"one concise question","options":["likely answer", "another likely answer"]}}
Do not invent the answer, and do not ask about details you can settle from the repository.

Otherwise implement the task to production quality. Keep the change focused on the task. When the repository contradicts an assumption in the task, follow the repository and the acceptance criteria, and say so in your summary.

{HARNESS_RULES}
- Run focused validation while implementing when practical.

Finish with these sections:
## Plan
The approach you took, in a few bullets.
## Acceptance mapping
How each acceptance ID (AC-1, AC-2, ...) is met and how you validated it.
## Validation
Commands you ran and their results.
## Remaining uncertainty
{DECISIONS_SECTION}
"""


def plan_only(t: BacklogTask, feedback: str | None = None) -> str:
    note = f"\nThe operator asked for these changes to your previous plan:\n{feedback}\n" if feedback else ""
    return f"""You are the implementer for this task. Before you change anything, a person will approve your plan. Inspect the repository and write the plan only. Do not edit any files.

Task:
{task_context(t)}
{note}
If a material decision is missing from the task and reasonable answers would change the result, ask instead. Reply with ONLY JSON and stop:
{{"status":"NEEDS_CLARIFICATION","question":"one concise question","options":["likely answer", "another likely answer"]}}

Otherwise reply with these sections, short enough to review in two minutes:
## Plan
The approach, in a few bullets.
## Files likely to change
## Acceptance mapping
How each acceptance ID (AC-1, AC-2, ...) will be met and validated.
## Risks
"""


def implement_approved(t: BacklogTask, note: str | None, plan: str | None = None) -> str:
    """Continue the planning session after approval; pass the plan only when that session is unavailable."""
    approved = f"\nThe approved plan:\n{plan}\n" if plan else ""
    extra = f"\nThe operator added this note when approving:\n{note}\n" if note else ""
    return f"""The operator approved your plan. Implement it now in this isolated Git worktree, to production quality.
{approved}{extra}
Task:
{task_context(t)}

{HARNESS_RULES}
- Run focused validation while implementing when practical.

Finish with these sections:
## Plan
What you did, including any departure from the approved plan and why.
## Acceptance mapping
How each acceptance ID (AC-1, AC-2, ...) is met and how you validated it.
## Validation
Commands you ran and their results.
## Remaining uncertainty
{DECISIONS_SECTION}
"""


def same_implementer_fix(t: BacklogTask, qa_evidence: str, attempt: int, *, plan: str | None = None) -> str:
    """Repair prompt. Pass the saved plan only when the original session is unavailable."""
    context = (f"QA did not verify your implementation. This is repair attempt {attempt}. You retain your implementation context."
               if plan is None else f"QA did not verify the implementation. This is repair attempt {attempt}. "
               f"Continue from the checked-out implementation. The earlier implementer's saved plan and summary:\n\n{plan}")
    return f"""{context}

Task:
{task_context(t)}

Independent QA evidence:
---
{qa_evidence}
---

Diagnose the evidence against the actual repository and fix the underlying issue. Do not merely patch toward the wording of QA if the evidence points elsewhere. Re-run relevant validation. Do not edit BACKLOG.md/.manager, push, create PRs, publish, deploy, or commit.

Finish with what changed and what you validated.
"""


def qa(t: BacklogTask, verification_commands: list[str]) -> str:
    commands = json.dumps(verification_commands)
    revision = (
        '\nVerify the requested revision against the previous checkpoint as well as the original criteria. '
        'Include "revision": {"status":"PASS"|"FAIL"|"UNVERIFIED", "evidence":"specific evidence"} '
        'in the JSON response. A passing verdict requires evidence that addresses the review notes.\n'
        if t.review_revision else ""
    )
    return f"""You are an independent QA agent. You did not implement this task and do not inherit the implementer's reasoning. You have not seen the implementer's plan. Inspect the current disposable verification worktree and determine whether the delivered code satisfies the task and its acceptance criteria.

Task:
{task_context(t)}

Configured verification commands (run when applicable; add focused checks when engineering judgment requires it):
{commands}

You may inspect files and run commands. Do not edit source code, fix the implementation, push, publish, deploy, or create PRs. Distinguish an actual implementation failure from inability to verify due to environment/tooling.

Return ONLY JSON:
{{
  "verdict":"PASS"|"FAIL"|"UNVERIFIED",
  "summary":"short conclusion",
  "acceptance": [{{"criterion_id":"AC-1", "criterion":"...", "status":"PASS"|"FAIL"|"UNVERIFIED", "evidence":"specific evidence"}}],
  "commands_run":[{{"command":"...", "result":"..."}}],
  "failures":["concrete reproducible failure evidence"],
  "risks":["remaining risk if any"]
}}
PASS only when every acceptance ID appears exactly once with specific evidence.
{revision}"""


def fresh_implementer(t: BacklogTask, restart_packet: str) -> str:
    revision = t.review_revision
    review_notes = f"\nRequested review changes: {json.dumps(revision['note'])}\n" if revision else ""
    return f"""You are a fresh implementer taking over after a previous implementation repeatedly failed QA. You have deliberately NOT been given the previous implementer's conversation, plan, or solution strategy.

Task:
{task_context(t)}

Clean restart packet:
---
{restart_packet}
---
{review_notes}

Independently diagnose the failure and implement the best solution in this isolated worktree. The code already in the worktree and the QA evidence are facts to examine, not an approach to preserve. You may choose a different strategy.

Do not edit BACKLOG.md/.manager, push, create PRs, publish, deploy, or commit. Finish with the same sections as a first implementation: Plan, Acceptance mapping, Validation, Remaining uncertainty, and Decisions.
"""


def code_review(batch_task_ids: list[str], base_commit: str, diff_stat: str) -> str:
    return f"""You are an independent senior code reviewer. Review the cumulative code delivered since the last code-review checkpoint. Focus on blockers, correctness bugs, security/reliability problems, regressions, and critical maintainability issues. Avoid blocking on style or subjective polish.

Tasks in/around this review batch: {json.dumps(batch_task_ids)}
Review base commit: {base_commit}
Current diff summary:
{diff_stat}

Inspect the repository and diff directly. Do not edit code.

Return ONLY JSON:
{{
  "verdict":"PASS"|"CHANGES_REQUIRED",
  "findings":[{{"severity":"BLOCKER"|"BUG"|"CRITICAL"|"NON_BLOCKING", "title":"...", "evidence":"file/behavior-specific evidence", "affected_task_ids":["TASK-ID"]}}],
  "summary":"concise review conclusion"
}}
CHANGES_REQUIRED only when at least one finding is BLOCKER, BUG, or CRITICAL.
"""


def review_fix(review_json: str) -> str:
    return f"""You are an implementer assigned to resolve critical findings from an independent cumulative code review on the integration branch. Work in the isolated review-fix worktree.

Review findings:
---
{review_json}
---

Use engineering judgment to fix the root causes without broad unrelated refactors. Do not edit BACKLOG.md/.manager, push, create PRs, publish, deploy, or commit. Run relevant validation and summarize the changes.
"""


def review_qa(review_json: str, verification_commands: list[str]) -> str:
    return f"""You are independent QA verifying fixes for cumulative code-review findings.

Original code review:
---
{review_json}
---

Configured verification commands: {json.dumps(verification_commands)}

Inspect and test the disposable worktree. Do not edit source code. Return ONLY JSON:
{{"verdict":"PASS"|"FAIL"|"UNVERIFIED", "summary":"...", "failures":["concrete evidence"], "commands_run":[{{"command":"...", "result":"..."}}]}}
"""
