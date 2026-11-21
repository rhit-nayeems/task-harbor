"""Prepare a local follow-up to a checkpoint-scoped human review."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .gitops import GitError, git
from .handoff import release_handoff_checkout
from .models import BacklogTask, ManagerState, TaskStatus
from .reporting import load_feedback, task_evidence

if TYPE_CHECKING:
    from .config import Config
    from .orchestrator import Orchestrator


def source_changed(repo, config: Config, previous: str, current: str) -> bool:
    diff = git(repo, "diff", "--quiet", "--no-ext-diff", previous, current, "--", ".",
               f":(top,exclude,literal){config.backlog_file}", f":(top,exclude,literal){config.manager_dir}", check=False)
    if diff.code not in (0, 1):
        raise GitError(diff.stderr or "Could not compare the revision with the reviewed checkpoint.")
    return diff.code == 1


def revision_available(state: ManagerState, task: BacklogTask) -> bool:
    return (state.delegated_task == task.task_id and not state.draft_pr_update_pending
            and (not state.draft_pr_base or bool(state.draft_pr_url and state.draft_pr_repository)))


def prepare_revision(manager: Orchestrator, task: BacklogTask, checkpoint: str, review_time: str) -> None:
    state = manager.state
    manager._require_agent_ownership()
    if not revision_available(state, task):
        raise ValueError("Revisions require a completed single-ticket run with any draft publication finished.")
    evidence = task_evidence(manager.paths.run_dir, task)
    if (task.status != TaskStatus.COMPLETE or not checkpoint or task.checkpoint_commit != checkpoint
            or not task.completed_commit or evidence.get("checkpoint_commit") != checkpoint):
        raise ValueError("The completed checkpoint changed. Refresh the ticket and review its current evidence.")
    review = next((entry for entry in reversed(load_feedback(manager.paths.run_dir))
                   if entry.get("task") == task.task_id and entry.get("checkpoint") == checkpoint), {})
    if (review.get("time") != review_time or review.get("outcome") != "needs_changes"
            or not str(review.get("note") or "").strip()):
        raise ValueError("The latest review must request changes and include notes. Refresh the ticket.")
    if not manager.config.verification_commands:
        raise ValueError("Configure verification commands before running a revision.")
    manager._task_plan(task)
    integration = git(manager.repo, "rev-parse", "--verify", f"refs/heads/{state.integration_branch}").stdout
    if (git(manager.repo, "merge-base", "--is-ancestor", checkpoint, integration, check=False).code != 0
            or source_changed(manager.repo, manager.config, checkpoint, integration)):
        raise ValueError("The integration branch has source changes beyond the reviewed checkpoint.")
    if state.draft_pr_base:
        if state.draft_pr_checkpoint and state.draft_pr_checkpoint != checkpoint:
            raise ValueError("The draft PR was published from a different checkpoint.")
        if not state.draft_pr_head:
            from .publishing import initial_draft_head
            state.draft_pr_head = initial_draft_head(manager.repo, manager.config, state.base_commit, task, evidence)
        state.draft_pr_checkpoint = checkpoint
        state.draft_pr_update_pending = True
        state.draft_pr_ready = False
        state.draft_pr_error = None
    previous = task.metadata.get("review_revision", {})
    revision = {"number": previous.get("number", 0) + 1, "checkpoint": checkpoint,
                "review_time": review_time, "note": review["note"], "evidence": task.last_qa_path}
    task.metadata.setdefault("implementation_base", evidence.get("changes", {}).get("base_commit") or state.base_commit)
    task.metadata["review_revision"] = revision
    for key in ("resume_mode", "failure_signature", "identical_failures", "counted_qa_commit", "restart_packet",
                "agent_handoff_packet", "blocked_kind"):
        task.metadata.pop(key, None)
    release_handoff_checkout(task)
    task.status = TaskStatus.READY
    task.next_action = "Address the requested review changes"
    task.owner = task.blocked_reason = task.last_error = None
    task.implementer_session_id = task.worktree_path = task.branch_name = None
    task.checkpoint_commit = task.last_qa_path = task.completed_commit = None
    task.qa_failures = task.generation = task.plan_reworks = 0
    task.plan_base_commit = integration
    state.paused = True
    state.stop_reason = "Revision prepared. Resume to start work."
    manager._event("REVIEW_REVISION_PREPARED", task_id=task.task_id, **revision)
    manager._sync_backlog()
