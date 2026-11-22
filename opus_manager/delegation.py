"""Start and follow through on one reviewed backlog task."""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .backlog import backlog_lock, parse_backlog, prerequisites
from .config import Config
from .contracts import load_contracts
from .gitops import head
from .models import BacklogTask, TaskStatus
from .memory import project_memory
from .offline import read_config
from .orchestrator import Orchestrator, validate_tasks
from .publishing import publication_target, publish_task
from .recall import load_lessons, recall_lessons
from .state import load_state
from .usage import RunStopped


@dataclass
class DelegationBrief:
    config: Config
    tasks: dict[str, BacklogTask]
    contracts: dict[str, dict]
    base_commit: str
    draft_repository: str | None
    memory: str
    lessons: list[dict]
    confirmation: str
    text: str


def delegation_brief(repo: Path, task_id: str, draft_base: str | None = None, remote: str = "origin") -> DelegationBrief:
    cfg = read_config(repo)
    if not cfg.verification_commands:
        raise ValueError("Run setup and configure verification commands before delegating a task.")
    cfg = replace(cfg, require_verification=True)
    tasks = parse_backlog(repo / cfg.backlog_file)
    validate_tasks(tasks)
    task = tasks.get(task_id)
    if task is None or task.status == TaskStatus.COMPLETE or not task.acceptance_criteria:
        raise ValueError("Select a queued task with acceptance criteria.")
    required = prerequisites(tasks, task_id)
    waiting = [dependency for dependency, item in required.items() if item.status != TaskStatus.COMPLETE]
    if waiting:
        raise ValueError("Complete these prerequisites before delegating: " + ", ".join(waiting))
    contracts = load_contracts(repo, cfg.manager_dir)
    base_commit = head(repo)
    draft_repository = None
    if draft_base is not None:
        _, draft_repository = publication_target(repo, remote, draft_base)
        destination = (f"Open a GitHub draft PR on {draft_repository} targeting {draft_base} "
                       f"after verification. This publishes the task patch and source link to that repository.")
    else:
        destination = "Save the change and review evidence locally."

    memory = project_memory(repo, cfg.manager_dir)
    lessons = recall_lessons(task, load_lessons(repo, cfg.manager_dir), repo)
    scope = [str(repo), asdict(cfg), task.to_dict(), contracts.get(task_id), base_commit, draft_base, remote, destination, memory, lessons]
    if required:
        scope.append([item.to_dict() for item in required.values()])
    confirmation = hashlib.sha256(json.dumps(scope, sort_keys=True).encode("utf-8")).hexdigest()
    lines = [f"Delegate {task.task_id} — {task.title}", f"Repository: {repo}", f"Starting commit: {base_commit}",
             f"Agent: {cfg.provider} / {cfg.model} · Call limit: {cfg.max_agent_calls or 'Unlimited'}"]
    if task.source_url:
        lines.append(f"Source issue: {task.source_url}")
    if task.source_label:
        lines.append(f"Source roadmap: {task.source_label}")
    if task.description:
        lines.extend(["", "Description", task.description])
    if required:
        lines.extend(["", "Completed prerequisites", *(f"- {key} — {item.title}" for key, item in required.items())])
    lines += ["", "Acceptance criteria", *(f"- {criterion}" for criterion in task.acceptance_criteria),
              ""]
    if cfg.setup_commands:
        lines += ["Environment setup", *(f"- {command}" for command in cfg.setup_commands), ""]
    lines += ["Verification", *(f"- {command}" for command in cfg.verification_commands)]
    if contract := contracts.get(task_id):
        lines.extend(["", "Task agreement", json.dumps(contract, indent=2)])
    if memory:
        lines.extend(["", "Project memory shared with the agents in this run", memory])
    if lessons:
        lines.extend(["", "Earlier lessons shared with the agents in this run"])
        for lesson in lessons:
            source = lesson["source"]
            lines.append(f"- {lesson['title']} ({source['task']} · {source['checkpoint'][:12]})\n  {lesson['text']}")
    lines.extend(["", destination])
    return DelegationBrief(cfg, tasks, contracts, base_commit, draft_repository, memory, lessons, confirmation, "\n".join(lines))


def delegate(repo: Path, args) -> int:
    if args.preview:
        print(delegation_brief(repo, args.task, args.draft_pr, args.remote).text)
        return 0
    with backlog_lock(repo, "dispatch.lock"):
        brief = delegation_brief(repo, args.task, args.draft_pr, args.remote)
        if args.confirmation and args.confirmation != brief.confirmation:
            raise ValueError("The task brief, configuration, or base changed after confirmation. Review it again.")
        runs = repo / brief.config.manager_dir / "runs"
        for path in runs.glob("*/state.json"):
            saved = load_state(path)
            if saved.delegated_task == args.task and saved.tasks[args.task].status != TaskStatus.COMPLETE:
                raise ValueError(f"This task already has a saved run. Resume {saved.run_id} to continue.")
        manager = Orchestrator.start(repo, brief.config, task_id=args.task, task_snapshot=brief.tasks,
                                     contract_snapshot=brief.contracts, expected_base=brief.base_commit,
                                     draft_pr_base=args.draft_pr, draft_pr_remote=args.remote,
                                     draft_pr_repository=brief.draft_repository, memory_snapshot=brief.memory,
                                     lesson_snapshot={args.task: brief.lessons})
    print(f"Run ID: {manager.state.run_id}", flush=True)
    manager.run()
    print(f"Stopped: {manager.state.stop_reason}")
    if manager.state.draft_pr_url:
        print(f"Draft PR: {manager.state.draft_pr_url}")
    return 0 if manager.state.tasks[args.task].status == TaskStatus.COMPLETE and not manager.state.paused else 2


def finish_draft_publication(manager: Orchestrator) -> None:
    state = manager.state
    if state.draft_pr_url and not state.draft_pr_update_pending:
        state.stop_reason = "draft PR ready for review"
        manager._persist()
        return
    def check_stop():
        if (manager.paths.run_dir / "stop-request.json").exists():
            raise RunStopped("Operator requested a stop before draft publication")

    def record_head(commit: str, checkpoint: str):
        state.draft_pr_head = commit
        state.draft_pr_checkpoint = checkpoint

    check_stop()
    try:
        state.draft_pr_url = publish_task(manager.repo, state.run_id, state.delegated_task,
                                          state.draft_pr_base, state.draft_pr_remote,
                                          expected_repository=state.draft_pr_repository, check_stop=check_stop,
                                          record_head=record_head)
    except RunStopped:
        raise
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        state.paused = True
        state.stop_reason = "draft PR publication blocked"
        state.draft_pr_error = str(exc)
        manager._event("DRAFT_PR_BLOCKED", task_id=state.delegated_task, reason=state.draft_pr_error)
    else:
        updated = state.draft_pr_update_pending
        state.draft_pr_update_pending = False
        state.draft_pr_error = None
        state.stop_reason = "draft PR ready for review"
        manager._event("DRAFT_PR_UPDATED" if updated else "DRAFT_PR_READY", task_id=state.delegated_task,
                       url=state.draft_pr_url, head=state.draft_pr_head)
