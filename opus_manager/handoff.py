"""Transfer a stopped task's worktree between Harbor and an engineer."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from .gitops import checkpoint, git, head, matches_protected
from .models import BacklogTask, TaskStatus
from .state import atomic_write_json
from .usage import RunStopped

if TYPE_CHECKING:
    from .orchestrator import Orchestrator


def _task_checkout(manager: Orchestrator, task: BacklogTask) -> Path:
    if not task.worktree_path or not task.branch_name:
        raise ValueError("This task has no implementation worktree")
    path = Path(task.worktree_path).resolve()
    if not path.is_dir() or not path.is_relative_to(manager.paths.worktrees_root.resolve()):
        raise ValueError(f"Task worktree is unavailable: {path}")
    if (Path(git(path, "rev-parse", "--show-toplevel").stdout).resolve() != path
            or Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout).resolve()
            != Path(git(manager.repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout).resolve()
            or git(path, "branch", "--show-current").stdout != task.branch_name):
        raise ValueError(f"Expected the saved task branch {task.branch_name} in {path}")
    return path


def _handoff_worktree(manager: Orchestrator, task: BacklogTask) -> Path:
    if task.completed_commit or task.status not in {
        TaskStatus.READY, TaskStatus.IMPLEMENTING, TaskStatus.QA, TaskStatus.QA_FAIL, TaskStatus.QA_PASSED,
    }:
        raise ValueError("Handoff requires a task in implementation or verification before integration")
    return _task_checkout(manager, task)


def _packet_context(manager: Orchestrator, task: BacklogTask, path: Path) -> dict:
    return {
        "version": 1, "run_id": manager.state.run_id,
        "task": task.task_id, "branch": task.branch_name, "worktree": str(path),
        "title": task.title, "description": task.description, "source_id": task.source_id, "source_url": task.source_url,
        "acceptance_criteria": task.acceptance_criteria, "plan": manager._task_plan(task),
        "contract": task.metadata.get("contract", {}),
        "project_memory": task.metadata.get("project_memory"),
        "recalled_lessons": task.metadata.get("recalled_lessons", []),
        "status": task.status.value, "previous_owner": task.owner,
        "previous_checkpoint": task.checkpoint_commit, "qa_evidence": task.last_qa_path,
        "blocked_reason": task.blocked_reason, "stop_reason": manager.state.stop_reason,
        "next_action": task.next_action,
        "working_tree": git(path, "status", "--short", "--untracked-files=all").stdout,
    }


def take_over(manager: Orchestrator, task: BacklogTask) -> dict[str, str]:
    state = manager.state
    if state.human_takeover and state.human_takeover["task"] == task.task_id:
        return state.human_takeover
    manager._require_agent_ownership()
    path = _handoff_worktree(manager, task)
    packet = manager.paths.logs_dir / f"takeover-{state.event_seq + 1}.json"
    claim = {
        "task": task.task_id, "branch": task.branch_name, "worktree": str(path),
        "start_commit": head(path), "packet": str(packet),
    }
    atomic_write_json(packet, {**_packet_context(manager, task, path), **claim})
    state.human_takeover = claim
    state.paused = True
    state.stop_reason = f"{task.task_id} is under human takeover"
    manager._event("HUMAN_TAKEOVER", **claim)
    return claim


def _changes_since(path: Path, commit: str) -> list[str]:
    # Include both sides of renames and staged changes hidden by unstaged edits.
    return [
        name for args in (
            ("diff", "--name-only", "--no-renames", "-z", commit),
            ("diff", "--cached", "--name-only", "--no-renames", "-z", commit),
            ("ls-files", "--others", "--exclude-standard", "-z"),
        )
        for name in git(path, *args).stdout.split("\0") if name
    ]


def _require_stable_index(path: Path) -> None:
    git_dir = Path(git(path, "rev-parse", "--absolute-git-dir").stdout)
    if any((git_dir / marker).exists() for marker in (
        "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer",
    )) or git(path, "ls-files", "--unmerged").stdout:
        raise ValueError("Finish the in-progress Git operation before transferring the task")


def hand_back(manager: Orchestrator, task: BacklogTask) -> str:
    state = manager.state
    claim = state.human_takeover
    if not claim or claim["task"] != task.task_id:
        raise ValueError(f"No active human takeover for {task.task_id}")
    path = _task_checkout(manager, task)
    _require_stable_index(path)
    start = claim["start_commit"]
    if git(path, "merge-base", "--is-ancestor", start, "HEAD", check=False).code != 0:
        raise ValueError(f"Handback must preserve the takeover starting commit {start}")
    violations = sorted({name for name in _changes_since(path, start)
                         if matches_protected(name, manager.config.protected_paths, manager.config.backlog_file)})
    if violations:
        raise ValueError(f"Move changes to protected paths out of the task worktree: {', '.join(violations)}")
    commit = checkpoint(path, f"manager checkpoint: {task.task_id} human handback")
    if git(path, "status", "--porcelain", "-z").stdout:
        raise ValueError("The task worktree still has changes after checkpointing")
    verify = commit != (task.checkpoint_commit or task.metadata.get("implementation_base", start))
    task.metadata["handoff_commit"] = commit
    if verify:
        task.checkpoint_commit = commit
        task.status = TaskStatus.READY
        task.owner = None
        task.next_action = "Verify the human handback checkpoint"
        task.last_qa_path = None
        task.last_error = None
        task.implementer_session_id = None
        task.qa_failures = 0
        if task.metadata.get("blocked_kind") in {"no_progress", "qa_generation_limit"}:
            task.blocked_reason = None
            task.metadata.pop("blocked_kind")
        for key in ("failure_signature", "identical_failures"):
            task.metadata.pop(key, None)
        task.metadata["resume_mode"] = "qa"
    state.human_takeover = None
    state.stop_reason = f"{task.task_id} handed back; resume to continue"
    manager._event("HUMAN_HANDBACK", task_id=task.task_id, commit=commit,
                   start_commit=start, packet=claim["packet"], added_verification=verify)
    return commit


def handoff_commit(task: BacklogTask) -> str | None:
    return task.metadata.get("handoff_commit") or task.metadata.get("human_handback_commit")


def release_handoff_checkout(task: BacklogTask) -> None:
    task.metadata.pop("handoff_commit", None)
    task.metadata.pop("human_handback_commit", None)


def verify_handoff_checkout(manager: Orchestrator, task: BacklogTask) -> None:
    commit = handoff_commit(task)
    if not commit:
        return
    try:
        path = _task_checkout(manager, task)
        _require_stable_index(path)
    except (ValueError, RuntimeError) as exc:
        raise RunStopped(str(exc)) from exc
    if head(path) != commit or git(path, "status", "--porcelain", "-z").stdout:
        raise RunStopped(f"{task.task_id} changed after handback or agent transfer. Take over and hand back the new checkpoint.")


def switch_agent(manager: Orchestrator, *, provider: str, model: str, effort: str) -> Path:
    state = manager.state
    manager._require_agent_ownership()
    if not state.paused or not state.delegated_task:
        raise ValueError("Switching agents requires a paused single-ticket delegation")
    if provider == state.provider:
        raise ValueError(f"This run already uses {provider}")
    config = replace(manager.config, provider=provider, model=model, effort=effort)
    task = state.tasks[state.delegated_task]
    path = _handoff_worktree(manager, task)
    _require_stable_index(path)
    commit = head(path)
    expected = handoff_commit(task) or task.checkpoint_commit or task.metadata.get("implementation_base")
    if git(path, "status", "--porcelain", "-z").stdout or (expected and expected != commit):
        raise ValueError("Agent transfer requires the saved checkpoint in a clean worktree. Use takeover and handback to save edits first.")
    packet = manager.paths.logs_dir / f"agent-handoff-{state.event_seq + 1}.json"
    evidence = json.loads(manager._last_qa_evidence(task))
    previous_verification = {key: evidence[key] for key in (
        "verdict", "summary", "acceptance", "failures", "checkpoint_commit",
    ) if key in evidence}
    atomic_write_json(packet, {
        **_packet_context(manager, task, path), "checkpoint": commit,
        "from_provider": state.provider, "to_provider": config.provider,
        "to_model": config.model, "to_effort": config.effort,
        "previous_verification": previous_verification,
    })
    previous = state.provider
    state.provider = config.provider
    state.agent_override = config.run_agent_settings()
    task.implementer_session_id = None
    task.metadata["handoff_commit"] = commit
    task.metadata["agent_handoff_packet"] = str(packet)
    if task.status == TaskStatus.QA_PASSED or task.metadata.get("resume_mode") == "merge":
        task.status = TaskStatus.READY
        task.owner = None
        task.metadata["resume_mode"] = "qa"
        task.next_action = "Verify the saved checkpoint with the new provider"
    state.stop_reason = f"{config.provider} selected for {task.task_id}. Resume to continue."
    manager._event("AGENT_HANDOFF", task_id=task.task_id, checkpoint=commit, packet=str(packet),
                   from_provider=previous, to_provider=config.provider, to_model=config.model, to_effort=config.effort)
    return packet


def agent_handoff_context(task: BacklogTask, limit: int) -> str:
    path = task.metadata.get("agent_handoff_packet")
    if not path:
        return ""
    packet = json.loads(Path(path).read_text(encoding="utf-8"))
    evidence = json.dumps(packet["previous_verification"], indent=2)
    return (
        f"\n\nAgent handoff from {packet['from_provider']} at Git checkpoint {packet['checkpoint']}. "
        "Inspect the existing worktree and continue the approved task from the saved changes.\n"
        f"Source issue: {packet['source_url'] or 'Unlinked'}\n"
        "Earlier verification below is historical evidence. Verify it against the current worktree.\n"
        + evidence[:limit]
    )
