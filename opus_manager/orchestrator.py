from __future__ import annotations

import json
import hashlib
import os
import re
import threading
import time
from dataclasses import dataclass
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .backlog import backlog_lock, dependency_errors, parse_backlog, prerequisites, render_backlog
from .agent import extract_json
from .claude import ClaudeClient
from .codex import CodexClient
from .providers import create_client
from .config import Config
from .handoff import agent_handoff_context, handoff_commit, release_handoff_checkout, verify_handoff_checkout
from .gitops import (
    branch_exists,
    changed_paths,
    checkpoint,
    current_branch,
    detached_worktree_add,
    ensure_local_exclude,
    ensure_repo,
    git,
    head,
    meaningful_dirty,
    matches_protected,
    merge_branch,
    remote_block_env,
    repo_snapshot,
    restore_paths,
    worktree_add,
    worktree_remove,
)
from .models import BacklogTask, ManagerState, PRIORITY_ORDER, TaskStatus
from .decisions import context_block, parse_decisions, record as record_decisions, shared_for
from .memory import project_memory, scan_memory, strip_invisible
from .prompts import (code_review, fresh_implementer, implement, implement_approved, plan_only, qa, review_fix, review_qa,
                      same_implementer_fix)
from .state import append_event, load_state, save_state
from .usage import RunStopped, UsageLedger
from .verification import run_checks
from .preflight import baseline, execute_checks, verification_mutations, collect_artifacts
from .contracts import load_contracts, validate_contract, unanswered
from .evidence import change_evidence, review_chunks, failure_signature
from .revisions import source_changed
from .recall import load_lessons, recall_lessons
from .ledger import awaiting_review


class ManagerError(RuntimeError):
    pass


@dataclass
class Paths:
    repo: Path
    manager_root: Path
    run_dir: Path
    state_file: Path
    events_file: Path
    plans_dir: Path
    qa_dir: Path
    reviews_dir: Path
    diagnostics_dir: Path
    logs_dir: Path
    hooks_dir: Path
    lock_file: Path
    worktrees_root: Path


class Orchestrator:
    def __init__(self, repo: Path, config: Config, run_id: str, *, state: ManagerState | None = None):
        self.repo = repo.resolve()
        self.config = config
        manager_root = self.repo / config.manager_dir
        run_dir = manager_root / "runs" / run_id
        external_root = self.repo.parent / f".{self.repo.name}-opus-worktrees" / run_id
        self.paths = Paths(
            repo=self.repo,
            manager_root=manager_root,
            run_dir=run_dir,
            state_file=run_dir / "state.json",
            events_file=run_dir / "events.jsonl",
            plans_dir=run_dir / "plans",
            qa_dir=run_dir / "qa",
            reviews_dir=run_dir / "reviews",
            diagnostics_dir=run_dir / "diagnostics",
            logs_dir=run_dir / "logs",
            hooks_dir=run_dir / "hooks",
            lock_file=run_dir / "manager.lock",
            worktrees_root=external_root,
        )
        for p in [run_dir, self.paths.plans_dir, self.paths.qa_dir, self.paths.reviews_dir, self.paths.diagnostics_dir, self.paths.logs_dir]:
            p.mkdir(parents=True, exist_ok=True)
        self.state = state
        self.agent = create_client(config, self.paths.hooks_dir)
        self.agent_env = remote_block_env(self.paths.hooks_dir)
        self._persist_lock = threading.Lock()
        self._run_lock: Any | None = None
        self._resuming = False
        self.usage = UsageLedger(run_dir / "usage.json", config)

    @classmethod
    def start(cls, repo: Path, config: Config, backlog_path: Path | None = None, *,
              task_id: str | None = None, draft_pr_base: str | None = None, draft_pr_remote: str = "origin",
              draft_pr_repository: str | None = None,
              expected_base: str | None = None, task_snapshot: dict[str, BacklogTask] | None = None,
              contract_snapshot: dict[str, dict] | None = None, memory_snapshot: str | None = None,
              lesson_snapshot: dict[str, list[dict]] | None = None) -> "Orchestrator":
        repo = repo.resolve()
        ensure_repo(repo)
        ensure_local_exclude(repo, config.manager_dir)
        dirty = meaningful_dirty(repo, config.manager_dir, config.backlog_file)
        if dirty and not config.allow_dirty_repo:
            raise ManagerError(
                "Repository has pre-existing changes outside manager-owned files. "
                "Commit/stash them or set allow_dirty_repo=true.\n" + "\n".join(dirty)
            )
        backlog = backlog_path or (repo / config.backlog_file)
        tasks = parse_backlog(backlog) if task_snapshot is None else task_snapshot
        validate_tasks(tasks)
        if task_id is not None:
            task = tasks.get(task_id)
            if task is None or task.status == TaskStatus.COMPLETE or not task.acceptance_criteria:
                raise ValueError("Select a queued task with acceptance criteria.")
            required = prerequisites(tasks, task_id)
            if any(dependency.status != TaskStatus.COMPLETE for dependency in required.values()):
                raise ValueError("Complete the selected task's dependencies before delegating it.")
            tasks = {key: value for key, value in tasks.items() if key == task_id or key in required}
        # A fresh manager run re-establishes runtime state from durable backlog intent.
        for t in tasks.values():
            if t.status == TaskStatus.COMPLETE:
                continue
            # Each run plans inside the implementer session; plans from earlier runs are not reused.
            t.status = TaskStatus.UNPLANNED
            t.plan_path = None
            t.owner = None
            t.blocked_reason = None
            t.qa_failures = 0
            t.generation = 0
            t.checkpoint_commit = None
            t.last_qa_path = None
            t.contract = {}
            t.reset_run_state()

        contracts = load_contracts(repo, config.manager_dir) if contract_snapshot is None else contract_snapshot
        for contract_task, contract in contracts.items():
            if contract_task not in tasks:
                if task_snapshot is not None and contract_task in task_snapshot:
                    continue
                raise ManagerError(f"Contract refers to unknown task: {contract_task}")
            tasks[contract_task].contract = validate_contract(contract, len(tasks[contract_task].acceptance_criteria))

        memory = project_memory(repo, config.manager_dir) if memory_snapshot is None else memory_snapshot
        if memory_snapshot is None and memory:
            memory = strip_invisible(memory)
            problems, _ = scan_memory(memory)
            if problems:
                raise ManagerError("Project memory blocks this run. " + " ".join(problems))
        lessons = load_lessons(repo, config.manager_dir) if lesson_snapshot is None else []
        for task in tasks.values():
            if task.status == TaskStatus.COMPLETE:
                continue
            selected_lessons = (recall_lessons(task, lessons, repo) if lesson_snapshot is None
                                else lesson_snapshot.get(task.task_id, []))
            if selected_lessons:
                task.recalled_lessons = selected_lessons

        base_branch = current_branch(repo)
        base_commit = head(repo)
        if expected_base is not None and base_commit != expected_base:
            raise ValueError("The current commit changed after the task brief was prepared. Review it again.")
        stamp = "%Y%m%d_%H%M%S_%f" if task_snapshot is not None else "%Y%m%d_%H%M%S"
        now = datetime.now(timezone.utc).strftime(stamp)
        run_id = f"{now}_{base_commit[:8]}"
        integration_branch = f"{config.integration_branch_prefix}/{run_id}"
        external_root = repo.parent / f".{repo.name}-opus-worktrees" / run_id
        integration_path = external_root / "integration"
        if branch_exists(repo, integration_branch):
            raise ManagerError(f"Integration branch already exists: {integration_branch}")
        worktree_add(repo, integration_path, integration_branch, base_commit, create_branch=True)
        state = ManagerState(
            run_id=run_id,
            provider=config.provider,
            repo=str(repo),
            integration_branch=integration_branch,
            integration_worktree=str(integration_path),
            base_branch=base_branch,
            base_commit=base_commit,
            tasks=tasks,
            last_review_commit=base_commit,
            delegated_task=task_id,
            agent_override=config.run_agent_settings() if task_id else None,
            draft_pr_base=draft_pr_base,
            draft_pr_remote=draft_pr_remote,
            draft_pr_repository=draft_pr_repository,
            project_memory=memory or None,
        )
        obj = cls(repo, config, run_id, state=state)
        obj._sync_backlog(commit_integration=True)
        obj._event("RUN_STARTED", base_branch=base_branch, base_commit=base_commit, integration_branch=integration_branch)
        obj._persist()
        return obj

    @classmethod
    def resume(cls, repo: Path, config: Config, run_id: str) -> "Orchestrator":
        state_path = repo.resolve() / config.manager_dir / "runs" / run_id / "state.json"
        if not state_path.exists():
            raise ManagerError(f"Run not found: {run_id}")
        state = load_state(state_path)
        if state.agent_override:
            config = replace(config, **state.agent_override)
        if state.provider != config.provider:
            raise ManagerError("Cannot change provider while resuming a run; start a new run instead")
        obj = cls(repo, config, run_id, state=state)
        obj._resuming = True
        return obj

    def _recover_interrupted_tasks(self) -> None:
        """Move in-flight states to explicit, idempotent recovery transitions.

        Claude invocations cannot be resumed until the harness knows whether the prior
        process returned. Durable checkpoint/session fields let the next manager turn
        repeat the smallest safe unit instead of deadlocking on a transient status.
        """
        assert self.state is not None
        recovered: list[dict[str, str]] = []
        for t in self.state.tasks.values():
            previous = t.status
            mode: str | None = None
            if previous in {TaskStatus.PLANNING, TaskStatus.PLAN_REVIEW}:
                # Runs saved before planning moved into the implementer session.
                t.status = TaskStatus.UNPLANNED
                t.owner = None
                t.next_action = "Implement the task"
            elif previous == TaskStatus.IMPLEMENTING:
                t.status = TaskStatus.READY
                t.owner = None
                mode = (t.resume_mode or "implementation")
                t.next_action = "Resume implementation after interruption"
            elif previous == TaskStatus.QA:
                t.status = TaskStatus.READY
                t.owner = None
                mode = "qa" if t.checkpoint_commit else "implementation"
                t.next_action = "Repeat interrupted independent QA"
            elif previous == TaskStatus.QA_FAIL:
                t.status = TaskStatus.READY
                t.owner = None
                mode = "repair"
                t.next_action = "Resume repair from persisted QA evidence"
            elif previous == TaskStatus.QA_PASSED:
                t.status = TaskStatus.READY
                t.owner = None
                mode = "merge"
                t.next_action = "Resume merge of QA-passed checkpoint"
            if mode:
                t.resume_mode = mode
            if t.status != previous:
                recovered.append({"task_id": t.task_id, "from": previous.value, "to": t.status.value})
        if recovered:
            self._event("INTERRUPTED_TRANSITIONS_RECOVERED", tasks=recovered)

    def _persist(self) -> None:
        assert self.state is not None
        with self._persist_lock:
            save_state(self.paths.state_file, self.state)

    def _event(self, kind: str, **data: Any) -> None:
        assert self.state is not None
        with self._persist_lock:
            self.state.event_seq += 1
            event = {
                "seq": self.state.event_seq,
                "time": datetime.now(timezone.utc).isoformat(),
                "kind": kind,
                **data,
            }
            append_event(self.paths.events_file, event)
            save_state(self.paths.state_file, self.state)

    def _write_artifact(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.rstrip() + "\n", encoding="utf-8")

    def _sync_backlog(self, *, commit_integration: bool = False) -> None:
        assert self.state is not None
        # This run owns its saved tasks. Preserve newly queued tasks in the user's
        # backlog without admitting them into the current run or integration branch.
        path = self.repo / self.config.backlog_file
        with backlog_lock(self.repo):
            pending = parse_backlog(path) if path.exists() else {}
            updates = self.state.tasks
            if self.state.delegated_task:
                task = self.state.tasks[self.state.delegated_task]
                updates = {task.task_id: task}
            render_backlog(path, {**pending, **updates})
        integration = Path(self.state.integration_worktree)
        if integration.exists():
            render_backlog(integration / self.config.backlog_file, self.state.tasks)
            if commit_integration:
                checkpoint(integration, "manager: synchronize backlog state")

    def _shared_prefix(self) -> str:
        """Identical leading text for every call in a run, so providers can reuse their prompt cache."""
        memory = self.state.project_memory if self.state else None
        if not memory:
            return ""
        return ("# Project memory for this run\n"
                "Conventions and decisions saved by the operator. Use them as background and verify them "
                "against the repository and the task agreement.\n\n" + memory.strip() + "\n\n---\n\n")

    def _decision_context(self, task_id: str) -> str:
        """Decisions other merged tasks recorded, appended after the task so the cached prefix stays identical."""
        if not self.state or not self.state.decisions:
            return ""
        task = self.state.tasks.get(task_id)
        return context_block(shared_for(self.state.decisions, task_id, task.dependencies if task else None))

    def _record_decisions(self, t: BacklogTask, commit: str | None) -> None:
        assert self.state is not None
        items = parse_decisions(self._task_plan(t))
        if not items and not any(entry.get("task") == t.task_id for entry in self.state.decisions):
            return
        self.state.decisions = record_decisions(self.state.decisions, t.task_id, items, commit)
        if items:
            self._event("DECISIONS_RECORDED", task_id=t.task_id, decisions=items)

    def _call(self, prompt: str, **kwargs: Any):
        task_match = re.search(r'Task:\s*\{\s*"id":\s*"([^"\n]+)"', prompt)
        if task_match is None:
            task_match = re.search(r"# Clean restart packet [^\w]+ ([A-Za-z0-9_.-]+)", prompt)
        call_id, cap = self.usage.reserve(kwargs["role"], task_match.group(1) if task_match else None)
        if isinstance(self.agent, (ClaudeClient, CodexClient)):
            kwargs["budget_usd"] = cap
        if kwargs["role"] in {"implementer", "analysis"} and task_match is not None:
            prompt += self._decision_context(task_match.group(1))
        try:
            result = self.agent.run(self._shared_prefix() + prompt, **kwargs)
        except BaseException as exc:
            self.usage.finish(call_id, getattr(exc, "raw", None), type(exc).__name__)
            raise
        self.usage.finish(call_id, result.raw)
        return result

    def probe(self) -> None:
        result = self.agent.probe(Path(self.state.integration_worktree))
        if result.text.strip().upper() != "OK":
            raise ManagerError(f"Agent probe returned unexpected response: {result.text}")
        self._event("AGENT_PROBE_OK")

    def run(self) -> None:
        self._acquire_run_lock()
        try:
            if self._resuming:
                loaded_override = self.state.agent_override
                self.state = load_state(self.paths.state_file)
                self._require_agent_ownership()
                if self.state.provider != self.config.provider or self.state.agent_override != loaded_override:
                    raise ManagerError("Run agent changed while opening this run. Resume again to load the new settings.")
                for task in self.state.tasks.values():
                    verify_handoff_checkout(self, task)
                if not Path(self.state.integration_worktree).exists():
                    worktree_add(self.repo, Path(self.state.integration_worktree), self.state.integration_branch,
                                 self.state.integration_branch, create_branch=False)
                self._recover_interrupted_tasks()
                self.state.paused = False
                self.state.stop_reason = None
                (self.paths.run_dir / "stop-request.json").unlink(missing_ok=True)
                self._event("RUN_RESUMED")
            if self.state.delegated_task:
                self.config = replace(self.config, require_verification=True)
            if not self.state.draft_pr_ready:
                self._run_locked()
            if self.state.draft_pr_ready:
                from .delegation import finish_draft_publication
                finish_draft_publication(self)
        except (RunStopped, KeyboardInterrupt) as exc:
            self.state.paused = True
            self.state.stop_reason = str(exc) or "Interrupted by operator"
            self._event("RUN_PAUSED", reason=self.state.stop_reason)
            self._sync_backlog()
        finally:
            self._release_run_lock()

    def _require_agent_ownership(self) -> None:
        claim = self.state.human_takeover
        if claim:
            raise ManagerError(
                f'{claim["task"]} is under human takeover. Use handback --run-id '
                f'{self.state.run_id} --task {claim["task"]} first.'
            )

    def _acquire_run_lock(self) -> None:
        self.paths.lock_file.parent.mkdir(parents=True, exist_ok=True)
        handle = self.paths.lock_file.open("a+b")
        if self.paths.lock_file.stat().st_size == 0:
            handle.write(b" ")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            handle.close()
            raise ManagerError(f"Run {self.state.run_id} is already active in another manager process") from e
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({"pid": os.getpid(), "run_id": self.state.run_id}).encode("utf-8"))
        handle.flush()
        self._run_lock = handle

    def _release_run_lock(self) -> None:
        handle = self._run_lock
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
            self._run_lock = None

    def _run_locked(self) -> None:
        assert self.state is not None
        baseline_path = self.paths.run_dir / "baseline.json"
        evidence = json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else {}
        # Environment fixes and changed recipes must be rechecked on resume.
        recipe = {"setup": self.config.setup_commands, "checks": self.config.verification_commands,
                  "env": self.config.required_env, "executables": self.config.required_executables,
                  "artifacts": self.config.verification_artifacts, "timeout": self.config.verification_timeout_seconds}
        if evidence.get("recipe") != recipe or evidence.get("status") in {"ENVIRONMENT_BLOCKED", "FAIL"}:
            evidence = baseline(self.repo, self.config, self.state.base_commit, self.agent_env)
        evidence["recipe"] = recipe
        self._write_artifact(baseline_path, json.dumps(evidence, indent=2))
        if evidence["status"] == "ENVIRONMENT_BLOCKED":
            raise RunStopped("Preflight environment blocked; inspect baseline.json and fix the environment recipe")
        if self.config.require_verification and evidence["status"] != "PASS":
            raise RunStopped("Preflight requires passing baseline checks; inspect baseline.json")
        cycles = 0
        while not self.state.paused:
            if (self.paths.run_dir / "stop-request.json").exists():
                raise RunStopped("Operator requested a stop")
            cycles += 1
            if cycles > self.config.max_manager_cycles:
                self.state.paused = True
                self.state.stop_reason = "max_manager_cycles reached"
                self._event("RUN_PAUSED", reason=self.state.stop_reason)
                break

            self._refresh_blocking()
            if all(t.status == TaskStatus.COMPLETE for t in self.state.tasks.values()):
                if self.config.final_code_review and self.state.qa_passes_since_review:
                    if not self._run_code_review():
                        return
                self.state.stop_reason = "all tasks complete"
                self.state.draft_pr_ready = bool(self.state.draft_pr_base)
                self._sync_backlog(commit_integration=True)
                self._event("RUN_COMPLETE")
                self._persist()
                return

            progressed = False
            reviewing = [t for t in self.state.tasks.values() if t.status == TaskStatus.CODE_REVIEW and not t.blocked]
            if reviewing:
                self._post_merge(reviewing[0])
                progressed = True
                if self.state.paused:
                    return

            ready = [t for t in self.state.tasks.values()
                     if t.status in {TaskStatus.UNPLANNED, TaskStatus.READY} and not t.blocked]
            ready.sort(key=lambda t: (PRIORITY_ORDER[t.priority], t.task_id))
            if ready:
                if ready[0].status == TaskStatus.UNPLANNED:
                    self._check_review_queue()
                # One task at a time: each starts from the current integration branch, so there are
                # no stale plans to revalidate and no cross-task integration races.
                self._execute_task(ready[0])
                progressed = True

            if not progressed:
                actionable = [t for t in self.state.tasks.values() if t.status != TaskStatus.COMPLETE and not t.blocked]
                if actionable:
                    self.state.paused = True
                    self.state.stop_reason = "no executable transition for current state"
                else:
                    self.state.stop_reason = "no actionable work; remaining tasks are blocked"
                self._sync_backlog(commit_integration=True)
                self._event("RUN_STOPPED", reason=self.state.stop_reason)
                self._persist()
                return

    def _check_review_queue(self) -> None:
        """Backpressure: unreviewed agent changes are the bottleneck, so stop adding to the pile."""
        limit = self.config.review_queue_limit
        if limit is None:
            return
        waiting = awaiting_review(self.paths.manager_root / "runs", self.state)
        if len(waiting) >= limit:
            self._event("REVIEW_QUEUE_FULL", waiting=waiting, limit=limit)
            raise RunStopped(f"Review queue full: {len(waiting)} completed changes await human review "
                             f"({', '.join(waiting)}). Record feedback on them, then resume.")

    def _refresh_blocking(self) -> None:
        assert self.state is not None
        complete = {tid for tid, t in self.state.tasks.items() if t.status == TaskStatus.COMPLETE}
        for t in self.state.tasks.values():
            if t.status == TaskStatus.COMPLETE:
                t.blocked_reason = None
                t.blocked_kind = None
                continue
            questions = unanswered(t.contract)
            if questions:
                t.blocked_reason = "Clarification required: " + ", ".join(questions)
                t.blocked_kind = "clarification"
                continue
            missing = [d for d in t.dependencies if d not in complete]
            if missing:
                t.blocked_reason = "Waiting for dependencies: " + ", ".join(missing)
                t.blocked_kind = "dependency"
            elif not t.acceptance_criteria:
                t.blocked_reason = "Acceptance criteria are required before planning"
                t.blocked_kind = "acceptance"
            elif t.blocked_kind in {"dependency", "acceptance", "clarification"}:
                t.blocked_reason = None
                t.blocked_kind = None
        self._persist()

    def _task_plan(self, t: BacklogTask) -> str:
        """The implementer's saved plan and summary, or an empty string before the first attempt."""
        if not t.plan_path:
            return ""
        path = Path(t.plan_path)
        path = path if path.is_absolute() else self.repo / path
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def _save_plan(self, t: BacklogTask, text: str) -> None:
        path = self.paths.plans_dir / f"{t.task_id}.{t.attempt_tag}.md"
        self._write_artifact(path, text)
        t.plan_path = str(path.relative_to(self.repo)) if path.is_relative_to(self.repo) else str(path)

    def _clarification(self, t: BacklogTask, worktree: Path, text: str) -> bool:
        """Block the task when the implementer asked questions instead of changing code."""
        try:
            reply = extract_json(text)
        except Exception:
            return False
        questions = reply.get("questions") if "question" not in reply else [reply.get("question")]
        options = reply.get("options") if "question" in reply else None
        if (str(reply.get("status", "")).upper() != "NEEDS_CLARIFICATION" or changed_paths(worktree)
                or not isinstance(questions, list) or not questions
                or any(not isinstance(q, str) or not q.strip() for q in questions)):
            return False
        stored = t.contract.setdefault("questions", {})
        for question in questions:
            index = 1
            while f"Q-{index}" in stored:
                index += 1
            stored[f"Q-{index}"] = question.strip()
        suggestions = [o.strip() for o in options if isinstance(o, str) and o.strip()][:3] if isinstance(options, list) else []
        if suggestions:
            t.contract.setdefault("options", {})[f"Q-{index}"] = suggestions
        t.status = TaskStatus.UNPLANNED
        t.owner = None
        t.implementer_session_id = None
        t.blocked_reason = "Implementer needs clarification; use questions and answer commands"
        t.blocked_kind = "clarification"
        t.resume_mode = None
        self._event("CLARIFICATION_REQUESTED", task_id=t.task_id, questions=stored)
        self._sync_backlog()
        return True

    def _prepare_task_worktree(self, t: BacklogTask) -> Path:
        assert self.state is not None
        if t.worktree_path and Path(t.worktree_path).exists():
            return Path(t.worktree_path)
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", t.task_id)
        branch = f"{self.config.task_branch_prefix}/{self.state.run_id}/{safe_id}-{t.attempt_tag}"
        path = self.paths.worktrees_root / "tasks" / f"{safe_id}-{t.attempt_tag}"
        revision = t.review_revision
        start = revision["checkpoint"] if revision else head(Path(self.state.integration_worktree))
        if branch_exists(self.repo, branch):
            worktree_add(self.repo, path, branch, branch, create_branch=False)
        else:
            worktree_add(self.repo, path, branch, start, create_branch=True)
        t.worktree_path = str(path)
        t.branch_name = branch
        return path

    def _execute_task(self, t: BacklogTask) -> None:
        assert self.state is not None
        verify_handoff_checkout(self, t)
        worktree = self._prepare_task_worktree(t)
        if t.implementation_base is None:
            t.implementation_base = head(worktree)
        reproduction = t.contract.get("reproduction_commands", [])
        if reproduction and t.reproduction_before is None:
            t.reproduction_before = baseline(self.repo, replace(self.config, verification_commands=reproduction),
                                                       t.implementation_base, self.agent_env)
            self._persist()
        resume_mode = str((t.resume_mode or "implementation"))
        checkpoint_commit = t.checkpoint_commit

        if resume_mode == "merge" and checkpoint_commit:
            merged = self._merge_task(t, worktree)
            if merged:
                self._count_qa_pass(t, t.checkpoint_commit or checkpoint_commit)
                self._post_merge(t)
            return

        if resume_mode == "qa" and checkpoint_commit:
            self._event("QA_RESTARTED_AFTER_INTERRUPTION", task_id=t.task_id, commit=checkpoint_commit)
        else:
            context = agent_handoff_context(t, self.config.evidence_max_chars)
            release_handoff_checkout(t)
            t.status = TaskStatus.IMPLEMENTING
            t.owner = f"implementer:{t.task_id}:g{t.generation}"
            self._sync_backlog()
            self._event("IMPLEMENTATION_STARTED", task_id=t.task_id, generation=t.generation, branch=t.branch_name, recovery=resume_mode)

            if resume_mode == "repair" and t.qa_failures > self.config.max_fix_attempts_before_restart:
                checkpoint_commit = self._clean_restart(t, worktree, self._last_qa_evidence(t))
                t.checkpoint_commit = checkpoint_commit
                t.resume_mode = "qa"
                self._persist()
                return self._execute_task(t)
            if resume_mode == "repair":
                evidence = self._last_qa_evidence(t)
                result = self._call(
                    same_implementer_fix(t, evidence, max(1, t.qa_failures), plan=self._plan_for_new_session(t)) + context,
                    cwd=worktree,
                    role="implementer",
                    max_turns=self.config.max_turns_implementer,
                    resume_session=t.implementer_session_id,
                    env=self.agent_env,
                )
                t.implementer_session_id = result.session_id or t.implementer_session_id
            elif t.plan_status == "approved":
                # Continue the planning session so the implementer keeps the context behind its plan.
                t.plan_status = "implementing"
                self._persist()
                result = self._call(
                    implement_approved(t, t.plan_feedback, None if t.implementer_session_id else self._task_plan(t)) + context,
                    cwd=worktree,
                    role="implementer",
                    max_turns=self.config.max_turns_implementer,
                    resume_session=t.implementer_session_id,
                    env=self.agent_env,
                )
                t.implementer_session_id = result.session_id or t.implementer_session_id
                self._save_plan(t, result.text)
            elif t.implementer_session_id:
                result = self._call(
                    "Resume the assigned implementation after a manager interruption. Re-read the task and current worktree, finish the task, validate it, and report what remains with the Plan, Acceptance mapping, Validation, and Remaining uncertainty sections.",
                    cwd=worktree,
                    role="implementer",
                    max_turns=self.config.max_turns_implementer,
                    resume_session=t.implementer_session_id,
                    env=self.agent_env,
                )
            else:
                packet_path = t.restart_packet
                fresh = resume_mode == "fresh" and packet_path
                if not fresh and self._needs_plan_approval(t):
                    self._request_plan_approval(t, worktree)
                    return
                initial_prompt = fresh_implementer(t, Path(packet_path).read_text(encoding="utf-8")) if fresh else implement(t)
                result = self._call(
                    initial_prompt + context,
                    cwd=worktree,
                    role="implementer",
                    max_turns=self.config.max_turns_implementer,
                    env=self.agent_env,
                )
                t.implementer_session_id = result.session_id
                if not fresh and self._clarification(t, worktree, result.text):
                    return
                self._save_plan(t, result.text)
            self._write_artifact(self.paths.logs_dir / f"{t.task_id}.{t.attempt_tag}.implement.md", result.text)
            self._guard_agent_changes(t, worktree)
            checkpoint_commit = checkpoint(worktree, f"manager checkpoint: {t.task_id} implementation g{t.generation}")
            t.checkpoint_commit = checkpoint_commit
            t.agent_handoff_packet = None
            self._event("IMPLEMENTATION_CHECKPOINT", task_id=t.task_id, commit=checkpoint_commit, session=t.implementer_session_id)

        while True:
            assert checkpoint_commit is not None
            qa_result = self._run_qa(t, checkpoint_commit)
            verify_handoff_checkout(self, t)
            verdict = str(qa_result.get("verdict", "UNVERIFIED")).upper()
            if verdict == "PASS":
                t.status = TaskStatus.QA_PASSED
                t.owner = "manager"
                self._sync_backlog()
                self._event("QA_PASSED", task_id=t.task_id, commit=checkpoint_commit)
                if (self.paths.run_dir / "stop-request.json").exists():
                    raise RunStopped("Operator requested a stop before task integration")
                merged = self._merge_task(t, worktree)
                if not merged:
                    # _merge_task put the task back through repair/QA or paused it.
                    return
                self._count_qa_pass(t, t.checkpoint_commit or checkpoint_commit)
                self._post_merge(t)
                return

            release_handoff_checkout(t)
            t.status = TaskStatus.QA_FAIL
            t.qa_failures += 1
            tree = git(worktree, "rev-parse", f"{checkpoint_commit}^{{tree}}").stdout
            signature = failure_signature(qa_result) + tree
            prior = t.failure_signature
            t.identical_failures = t.identical_failures + 1 if prior == signature else 1
            t.failure_signature = signature
            if t.identical_failures >= self.config.repeated_failure_limit:
                t.blocked_reason = "Repeated failure with no code changes; inspect evidence before retrying"
                t.blocked_kind = "no_progress"
                self._sync_backlog()
                raise RunStopped(f"{t.task_id}: {t.blocked_reason}")
            evidence = json.dumps(qa_result, indent=2)
            self._event("QA_FAILED", task_id=t.task_id, verdict=verdict, failures=t.qa_failures)
            if t.qa_failures <= self.config.max_fix_attempts_before_restart:
                t.status = TaskStatus.IMPLEMENTING
                t.resume_mode = "repair"
                self._event("REPAIR_STARTED", task_id=t.task_id, attempt=t.qa_failures)
                fix = self._call(
                    same_implementer_fix(t, evidence, t.qa_failures, plan=self._plan_for_new_session(t))
                    + agent_handoff_context(t, self.config.evidence_max_chars),
                    cwd=worktree,
                    role="implementer",
                    max_turns=self.config.max_turns_implementer,
                    resume_session=t.implementer_session_id,
                    env=self.agent_env,
                )
                t.implementer_session_id = fix.session_id or t.implementer_session_id
                self._write_artifact(self.paths.logs_dir / f"{t.task_id}.{t.attempt_tag}.fix{t.qa_failures}.md", fix.text)
                self._guard_agent_changes(t, worktree)
                checkpoint_commit = checkpoint(worktree, f"manager checkpoint: {t.task_id} repair {t.qa_failures}")
                t.checkpoint_commit = checkpoint_commit
                t.agent_handoff_packet = None
                continue

            if t.generation + 1 >= self.config.max_fresh_implementer_generations:
                t.blocked_reason = "Repeated QA failures exceeded fresh-implementer generation limit"
                t.blocked_kind = "qa_generation_limit"
                t.owner = None
                self.state.paused = True
                self.state.stop_reason = f"{t.task_id} requires human escalation after repeated clean restarts"
                self._event("TASK_ESCALATED_TO_HUMAN", task_id=t.task_id, generations=t.generation + 1)
                self._sync_backlog()
                self._persist()
                return

            checkpoint_commit = self._clean_restart(t, worktree, evidence)
            t.checkpoint_commit = checkpoint_commit

    def _needs_plan_approval(self, t: BacklogTask) -> bool:
        mode = self.config.plan_approval
        return t.plan_status is None and (mode == "always" or (mode == "high_risk" and t.contract.get("risk") == "high"))

    def _request_plan_approval(self, t: BacklogTask, worktree: Path) -> None:
        """One read-only planning call; the session is kept so implementation continues it after approval."""
        result = self._call(plan_only(t, t.plan_feedback), cwd=worktree, role="analysis",
                            max_turns=self.config.max_turns_implementer, env=self.agent_env)
        t.implementer_session_id = result.session_id
        if self._clarification(t, worktree, result.text):
            return
        self._save_plan(t, result.text)
        t.plan_status = "awaiting"
        t.status = TaskStatus.UNPLANNED
        t.owner = None
        t.resume_mode = None
        t.blocked_reason = "Plan awaits your approval"
        t.blocked_kind = "plan_approval"
        t.next_action = "Approve the plan or request changes"
        self._event("PLAN_AWAITING_APPROVAL", task_id=t.task_id, plan=t.plan_path)
        self._sync_backlog()

    def _plan_for_new_session(self, t: BacklogTask) -> str | None:
        """None when the implementer session continues; otherwise the saved plan as context."""
        if t.implementer_session_id:
            return None
        return self._task_plan(t) or "No plan was saved. Inspect the worktree and the task."

    def _last_qa_evidence(self, t: BacklogTask) -> str:
        if t.last_qa_path:
            path = Path(t.last_qa_path)
            if path.exists():
                return path.read_text(encoding="utf-8")
        return json.dumps({
            "verdict": "UNVERIFIED",
            "summary": "The prior QA turn was interrupted or its artifact is unavailable. Re-inspect the current worktree and acceptance criteria.",
        }, indent=2)

    def _count_qa_pass(self, t: BacklogTask, commit: str) -> None:
        assert self.state is not None
        if t.counted_qa_commit == commit:
            return
        self.state.qa_passes_since_review += 1
        t.counted_qa_commit = commit
        self._event("QA_PASS_COUNTED", task_id=t.task_id, commit=commit, pass_counter=self.state.qa_passes_since_review)

    def _guard_agent_changes(self, t: BacklogTask, worktree: Path) -> None:
        paths = changed_paths(worktree)
        violations = [p for p in paths if matches_protected(p, self.config.protected_paths, self.config.backlog_file)]
        if violations:
            restore_paths(worktree, violations)
            raise ManagerError(f"{t.task_id}: agent attempted to modify protected paths: {violations}")

    def _run_qa(self, t: BacklogTask, commit: str) -> dict[str, Any]:
        assert self.state is not None
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", t.task_id)
        qa_path = self.paths.worktrees_root / "qa" / f"{safe_id}-{int(time.time() * 1000)}"
        detached_worktree_add(self.repo, qa_path, commit)
        try:
            t.resume_mode = None
            t.status = TaskStatus.QA
            t.owner = f"qa:{t.task_id}"
            t.checkpoint_commit = commit
            self._sync_backlog()
            self._event("QA_STARTED", task_id=t.task_id, commit=commit)
            verification = execute_checks(self.config, qa_path, self.agent_env)
            checks = list(verification["checks"])
            contract = t.contract
            mapped = {}
            reproduction_after = []
            if verification["status"] not in {"FAIL", "ENVIRONMENT_BLOCKED"}:
                for criterion, commands in contract.get("acceptance_checks", {}).items():
                    mapped[criterion] = run_checks(commands, qa_path, timeout=self.config.verification_timeout_seconds,
                                                  limit=self.config.evidence_max_chars, env=self.agent_env)
                    checks.extend(mapped[criterion])
                if contract.get("reproduction_commands"):
                    reproduction_after = run_checks(contract["reproduction_commands"], qa_path,
                                                     timeout=self.config.verification_timeout_seconds,
                                                     limit=self.config.evidence_max_chars, env=self.agent_env)
                    checks.extend(reproduction_after)
            failed = any(c["exit_code"] != 0 or c["timed_out"] for c in checks)
            if verification["status"] == "ENVIRONMENT_BLOCKED":
                self._write_artifact(self.paths.qa_dir / f"{t.task_id}.environment.json", json.dumps(verification, indent=2))
                raise RunStopped(f"{t.task_id}: verification environment blocked; no repair attempted")
            if self.config.require_verification and not checks:
                raise RunStopped("Verification commands are required before spending QA calls")
            model_qa_ran = False
            revision = t.review_revision
            if failed:
                obj = {"verdict": "FAIL", "summary": "Configured verification failed before model QA",
                       "failures": [c for c in checks if c["exit_code"] != 0 or c["timed_out"]]}
            elif verification_mutations(self.config, qa_path):
                obj = {"verdict": "UNVERIFIED", "summary": "Configured checks modified the verification worktree"}
            elif revision and not source_changed(self.repo, self.config, revision["checkpoint"], commit):
                obj = {"verdict": "FAIL", "summary": "The revision contains no source changes from the reviewed checkpoint.",
                       "failures": ["Make a source change that addresses the review notes."]}
            else:
                evidence = json.dumps(checks, indent=2)
                result = self._call(
                    qa(t, []) + "\nHarness verification at this exact commit (do not repeat successful commands without a reason):\n" + evidence,
                    cwd=qa_path, role="read_only", max_turns=self.config.max_turns_qa, env=self.agent_env,
                )
                obj = extract_json(result.text)
                self._normalize_task_qa(t, obj)
                if revision and obj.get("verdict") == "PASS":
                    finding = obj.get("revision")
                    if (not isinstance(finding, dict) or finding.get("status") != "PASS"
                            or not isinstance(finding.get("evidence"), str) or not finding["evidence"].strip()):
                        obj["verdict"] = "UNVERIFIED"
                        obj.setdefault("failures", []).append("QA must verify that the requested review changes were addressed.")
                model_qa_ran = True
            obj["harness_checks"] = checks
            obj["acceptance_checks"] = mapped
            obj["reproduction"] = {"before": t.reproduction_before, "after": reproduction_after}
            obj["environment"] = verification
            obj["verification_level"] = ("executed_checks_and_model" if checks else "model_only") if model_qa_ran else "deterministic_checks_only"
            obj["artifacts"] = collect_artifacts(self.config, qa_path, self.paths.run_dir / "artifacts")
            changes = change_evidence(self.repo, (t.implementation_base or t.plan_base_commit or self.state.base_commit), commit, self.config, contract)
            obj["changes"] = changes
            if revision:
                obj["revision_changes"] = change_evidence(self.repo, revision["checkpoint"], commit, self.config, contract)
            if any("outside_declared_scope" in f["warnings"] for f in changes["files"]):
                obj["verdict"] = "FAIL"
                obj.setdefault("failures", []).append("Changes exceed operator-declared allowed_paths")
            if obj.get("verdict") == "PASS" and contract.get("risk") == "high":
                focused = self._review_changes(qa_path, changes["base_commit"], commit, [t.task_id])
                obj["focused_review"] = focused
                if self._review_requires_changes(focused):
                    obj["verdict"] = "FAIL"
                    obj.setdefault("failures", []).append(focused)
            obj["baseline"] = json.loads((self.paths.run_dir / "baseline.json").read_text(encoding="utf-8")) if (self.paths.run_dir / "baseline.json").exists() else None
            baseline_failures = {c["command"] for c in (obj["baseline"] or {}).get("checks", []) if c["exit_code"] or c["timed_out"]}
            obj["failure_classification"] = [{"command": c["command"],
                "classification": "also_failed_on_baseline" if c["command"] in baseline_failures else "new_failure_or_environment_change"}
                for c in checks if c["exit_code"] or c["timed_out"]]
            obj["checkpoint_commit"] = commit
            # QA is disposable. Record if it mutated anything, but discard regardless.
            mutation = verification_mutations(self.config, qa_path)
            if mutation:
                obj.setdefault("risks", []).append(f"QA agent mutated disposable worktree paths (discarded): {mutation}")
                if str(obj.get("verdict", "")).upper() == "PASS":
                    obj["verdict"] = "UNVERIFIED"
                    obj["summary"] = "QA mutated its supposedly read-only verification worktree; pass rejected."
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            artifact = self.paths.qa_dir / f"{t.task_id}.{stamp}.json"
            self._write_artifact(artifact, json.dumps(obj, indent=2))
            t.last_qa_path = str(artifact)
            return obj
        finally:
            worktree_remove(self.repo, qa_path, force=True)

    def _normalize_task_qa(self, t: BacklogTask, obj: dict[str, Any]) -> None:
        """Reject optimistic PASS wrappers that do not support every criterion."""
        verdict = str(obj.get("verdict", "UNVERIFIED")).upper()
        if verdict not in {"PASS", "FAIL", "UNVERIFIED"}:
            obj["verdict"] = "UNVERIFIED"
            obj["summary"] = f"QA returned unsupported verdict {verdict!r}."
            return
        obj["verdict"] = verdict
        if verdict != "PASS":
            return
        acceptance = obj.get("acceptance")
        expected = {f"AC-{i+1}": criterion for i, criterion in enumerate(t.acceptance_criteria)}
        seen = set()
        supported = isinstance(acceptance, list) and len(acceptance) == len(expected)
        for item in acceptance if isinstance(acceptance, list) else []:
            if not isinstance(item, dict):
                supported = False
                continue
            criterion_id = item.get("criterion_id")
            if criterion_id is None:
                matches = [key for key, text in expected.items() if text == item.get("criterion")]
                criterion_id = matches[0] if len(matches) == 1 else None
            if (not isinstance(criterion_id, str) or criterion_id not in expected or criterion_id in seen
                    or str(item.get("status", "")).upper() != "PASS"
                    or not isinstance(item.get("evidence"), str) or not item["evidence"].strip()):
                supported = False
            seen.add(criterion_id if isinstance(criterion_id, str) else None)
        supported = supported and seen == set(expected)
        if not supported:
            obj["verdict"] = "UNVERIFIED"
            obj["summary"] = "QA claimed PASS without PASS evidence for every acceptance criterion."
            obj.setdefault("failures", []).append("Acceptance evidence was missing, incomplete, or non-passing.")

    def _clean_restart(self, t: BacklogTask, worktree: Path, evidence: str) -> str:
        """Retire the session and hand the evidence, not the old reasoning, to a fresh implementer."""
        assert self.state is not None
        if t.generation + 1 >= self.config.max_fresh_implementer_generations:
            t.blocked_reason = "Fresh-implementer generation limit reached"
            t.blocked_kind = "qa_generation_limit"
            raise RunStopped(f"{t.task_id}: {t.blocked_reason}")
        packet = self._restart_packet(t, worktree, evidence)
        packet_path = self.paths.diagnostics_dir / f"{t.task_id}.{t.attempt_tag}.restart_packet.md"
        self._write_artifact(packet_path, packet)
        self._event("CLEAN_RESTART_PACKET", task_id=t.task_id, path=str(packet_path))

        t.generation += 1
        t.qa_failures = 0
        t.implementer_session_id = None
        t.owner = f"implementer:{t.task_id}:g{t.generation}"
        t.status = TaskStatus.IMPLEMENTING
        t.resume_mode = "fresh"
        t.restart_packet = str(packet_path)
        self._event("FRESH_IMPLEMENTER_STARTING", task_id=t.task_id, generation=t.generation)
        # Keep code as evidence, but retire the previous conversation.
        result = self._call(
            fresh_implementer(t, packet),
            cwd=worktree,
            role="implementer",
            max_turns=self.config.max_turns_implementer,
            env=self.agent_env,
        )
        t.implementer_session_id = result.session_id
        self._save_plan(t, result.text)
        self._write_artifact(self.paths.logs_dir / f"{t.task_id}.{t.attempt_tag}.fresh_implement.md", result.text)
        self._guard_agent_changes(t, worktree)
        commit = checkpoint(worktree, f"manager checkpoint: {t.task_id} clean restart g{t.generation}")
        self._event("FRESH_IMPLEMENTER_STARTED", task_id=t.task_id, generation=t.generation, session=t.implementer_session_id)
        return commit

    def _restart_packet(self, t: BacklogTask, worktree: Path, evidence: str) -> str:
        criteria = "\n".join(f"- {c}" for c in t.acceptance_criteria)
        return (f"# Clean restart packet \u2014 {t.task_id}\n\n## Objective\n{t.title}\n\n## Acceptance criteria\n{criteria}\n\n"
                f"## Current repository state\n```text\n{repo_snapshot(worktree)}\n```\n\n"
                f"## Concrete failure evidence\n```json\n{evidence}\n```\n\n"
                "This packet intentionally omits the prior implementer's conversation, plan, and solution strategy. "
                "Evidence is context, not an instruction to preserve the previous approach.\n")

    def _merge_task(self, t: BacklogTask, worktree: Path) -> bool:
        assert self.state is not None
        verify_handoff_checkout(self, t)
        revision = t.review_revision
        if revision and (head(worktree) != t.checkpoint_commit or changed_paths(worktree)):
            raise RunStopped(f"{t.task_id}: worktree changed after revision verification. Take over and hand back the new checkpoint.")
        integration = Path(self.state.integration_worktree)
        target = t.checkpoint_commit if revision else handoff_commit(t) or t.branch_name
        ok, detail = merge_branch(integration, target or "", t.task_id)
        release_handoff_checkout(t)
        if ok:
            t.agent_handoff_packet = None
            t.completed_commit = detail
            self._event("TASK_MERGED", task_id=t.task_id, integration_commit=detail)
            self._record_decisions(t, detail)
            return True

        # Integration moved since this task branched and a real conflict exists. Put latest integration into
        # the task worktree and let the same implementer resolve with context, then QA again.
        self._event("MERGE_CONFLICT", task_id=t.task_id, detail=detail)
        merge = git(worktree, "merge", self.state.integration_branch, check=False, timeout=300)
        conflict_paths = git(worktree, "diff", "--name-only", "--diff-filter=U", check=False).stdout
        evidence = json.dumps({
            "verdict": "FAIL",
            "summary": "Task passed isolated QA but conflicts with the current integration branch.",
            "failures": [f"Merge conflict paths: {conflict_paths or detail}"],
        }, indent=2)
        if merge.code == 0:
            checkpoint_commit = head(worktree)
        else:
            t.qa_failures += 1
            if t.qa_failures > self.config.max_fix_attempts_before_restart:
                # Integration conflicts can poison assumptions too; use the same clean-restart policy.
                checkpoint_commit = self._clean_restart(t, worktree, evidence)
            else:
                fix = self._call(
                    same_implementer_fix(t, evidence, t.qa_failures, plan=self._plan_for_new_session(t))
                    + agent_handoff_context(t, self.config.evidence_max_chars),
                    cwd=worktree,
                    role="implementer",
                    max_turns=self.config.max_turns_implementer,
                    resume_session=t.implementer_session_id,
                    env=self.agent_env,
                )
                t.implementer_session_id = fix.session_id or t.implementer_session_id
                filename = f"{t.task_id}.{t.attempt_tag}" if revision else t.task_id
                self._write_artifact(self.paths.logs_dir / f"{filename}.merge_fix{t.qa_failures}.md", fix.text)
                self._guard_agent_changes(t, worktree)
                checkpoint_commit = checkpoint(worktree, f"manager checkpoint: {t.task_id} integration conflict repair")
        t.checkpoint_commit = checkpoint_commit
        qa_result = self._run_qa(t, checkpoint_commit)
        if str(qa_result.get("verdict", "")).upper() != "PASS":
            # Re-enter the normal execution loop with the concrete recheck evidence.
            t.qa_failures += 1
            t.status = TaskStatus.READY
            t.owner = None
            t.resume_mode = "repair"
            t.next_action = "Re-run implementation/repair after integration recheck failure"
            self._event("INTEGRATION_RECHECK_FAILED", task_id=t.task_id, qa=qa_result)
            return False
        ok2, detail2 = merge_branch(integration, checkpoint_commit if revision else t.branch_name or "", t.task_id)
        if not ok2:
            t.blocked_reason = f"Repeated integration conflict requires manager intervention: {detail2}"
            t.blocked_kind = "integration_conflict"
            self.state.paused = True
            self.state.stop_reason = f"Integration conflict on {t.task_id}"
            self._event("INTEGRATION_CONFLICT_ESCALATED", task_id=t.task_id, detail=detail2)
            return False
        t.completed_commit = detail2
        t.agent_handoff_packet = None
        self._event("TASK_MERGED", task_id=t.task_id, integration_commit=detail2)
        self._record_decisions(t, detail2)
        return True

    def _post_merge(self, t: BacklogTask) -> None:
        assert self.state is not None
        every = self.config.qa_passes_per_code_review
        if every is not None and self.state.qa_passes_since_review >= every:
            t.status = TaskStatus.CODE_REVIEW
            self._sync_backlog(commit_integration=True)
            if not self._run_code_review():
                return
        t.status = TaskStatus.COMPLETE
        t.owner = None
        t.next_action = "Complete"
        t.blocked_reason = None
        self._sync_backlog(commit_integration=True)
        self._event("TASK_COMPLETE", task_id=t.task_id, commit=t.completed_commit)
        if not self.config.keep_task_worktrees and t.worktree_path:
            worktree_remove(self.repo, Path(t.worktree_path), force=True)

    def _review_changes(self, repo: Path, base: str, tip: str, task_ids: list[str]) -> dict:
        evidence = change_evidence(repo, base, tip, self.config)
        chunks = list(review_chunks(evidence, self.config.evidence_max_chars))
        coverage, findings = [], []
        passed = True
        for chunk in chunks:
            identity = hashlib.sha256(json.dumps({"base": base, "tip": tip, "chunk": chunk,
                "provider": self.config.provider, "model": self.config.model, "effort": self.config.effort}, sort_keys=True).encode()).hexdigest()
            cached = self.paths.reviews_dir / f"chunk-{identity}.json"
            prompt = code_review(task_ids, base, json.dumps(chunk))
            prompt += f"\nExact tip: {tip}. This is one complete chunk of a file, not the entire change. Inspect related files at this tip as needed."
            if cached.exists():
                result = json.loads(cached.read_text(encoding="utf-8"))
            else:
                result = extract_json(self._call(prompt, cwd=repo, role="analysis",
                                                max_turns=self.config.max_turns_reviewer, env=self.agent_env).text)
                self._write_artifact(cached, json.dumps(result, indent=2))
            passed = passed and not self._review_requires_changes(result)
            findings.extend(result.get("findings", []) if isinstance(result.get("findings"), list) else [])
            coverage.append({k: v for k, v in chunk.items() if k != "diff"})
        return {"verdict": "PASS" if passed else "CHANGES_REQUIRED", "findings": findings,
                "summary": "All diff chunks submitted for review", "base_commit": base, "checkpoint_commit": tip,
                "coverage": coverage, "files": [f["path"] for f in evidence["files"]]}

    def _run_code_review(self) -> bool:
        assert self.state is not None
        integration = Path(self.state.integration_worktree)
        base = self.state.last_review_commit or self.state.base_commit
        current = head(integration)
        batch = [tid for tid, task in self.state.tasks.items() if task.completed_commit and git(integration, "merge-base", "--is-ancestor", base, task.completed_commit, check=False).code == 0]
        review_obj = self._review_changes(integration, base, current, batch)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        review_path = self.paths.reviews_dir / f"code_review_{stamp}.json"
        self._write_artifact(review_path, json.dumps(review_obj, indent=2))
        self._event("CODE_REVIEW_PROVIDED", verdict=review_obj.get("verdict"), path=str(review_path))
        if not self._review_requires_changes(review_obj):
            self.state.last_review_commit = current
            self.state.qa_passes_since_review = 0
            self._event("CODE_REVIEW_COMPLETED", commit=current)
            return True

        if not self._fix_code_review(review_obj):
            return False
        self.state.last_review_commit = head(integration)
        self.state.qa_passes_since_review = 0
        self._event("CODE_REVIEW_COMPLETED", commit=self.state.last_review_commit)
        return True

    def _review_requires_changes(self, review_obj: dict[str, Any]) -> bool:
        verdict = str(review_obj.get("verdict", "CHANGES_REQUIRED")).upper()
        findings = review_obj.get("findings", [])
        if not isinstance(findings, list):
            return True
        blocking = any(
            isinstance(finding, dict)
            and str(finding.get("severity", "")).upper() in {"BLOCKER", "BUG", "CRITICAL"}
            for finding in findings
        )
        return verdict != "PASS" or blocking

    def _fix_code_review(self, review_obj: dict[str, Any]) -> bool:
        assert self.state is not None
        integration = Path(self.state.integration_worktree)
        safe = f"review-fix-{self.state.event_seq}"
        branch = f"{self.config.task_branch_prefix}/{self.state.run_id}/{safe}"
        worktree = self.paths.worktrees_root / "review-fixes" / safe
        worktree_add(self.repo, worktree, branch, head(integration), create_branch=True)
        session: str | None = None
        payload = json.dumps(review_obj, indent=2)
        try:
            for attempt in range(self.config.max_code_review_fix_attempts + 1):
                if attempt == 0:
                    result = self._call(
                        review_fix(payload), cwd=worktree, role="implementer",
                        max_turns=self.config.max_turns_implementer, env=self.agent_env,
                    )
                    session = result.session_id
                else:
                    result = self._call(
                        review_fix(payload),
                        cwd=worktree, role="implementer", max_turns=self.config.max_turns_implementer,
                        resume_session=session, env=self.agent_env,
                    )
                violations = [p for p in changed_paths(worktree) if matches_protected(p, self.config.protected_paths, self.config.backlog_file)]
                if violations:
                    restore_paths(worktree, violations)
                    raise ManagerError(f"Code-review fixer modified protected paths: {violations}")
                commit = checkpoint(worktree, f"manager checkpoint: cumulative code review fix {attempt + 1}")
                qa_path = self.paths.worktrees_root / "qa" / f"review-{int(time.time()*1000)}"
                detached_worktree_add(self.repo, qa_path, commit)
                try:
                    verification = execute_checks(self.config, qa_path, self.agent_env)
                    if verification["status"] in {"FAIL", "ENVIRONMENT_BLOCKED"} or (self.config.require_verification and not verification["checks"]):
                        qa_obj = {"verdict": "UNVERIFIED", "summary": "Deterministic review-fix verification did not pass"}
                    else:
                        qa_obj = extract_json(self._call(
                            review_qa(payload, []) + "\nExecuted checks at this commit:\n" + json.dumps(verification),
                            cwd=qa_path, role="read_only", max_turns=self.config.max_turns_qa, env=self.agent_env,
                        ).text)
                    qa_obj["harness_checks"] = verification["checks"]
                    qa_obj["environment"] = verification
                    qa_obj["checkpoint_commit"] = commit
                    mutation = verification_mutations(self.config, qa_path)
                    if mutation:
                        qa_obj.setdefault("failures", []).append(f"Review QA mutated disposable paths: {mutation}")
                        qa_obj["verdict"] = "UNVERIFIED"
                        qa_obj["summary"] = "Review QA mutated its disposable worktree; verdict rejected."
                finally:
                    worktree_remove(self.repo, qa_path, force=True)
                self._write_artifact(self.paths.reviews_dir / f"review_fix_qa_{attempt}.json", json.dumps(qa_obj, indent=2))
                if str(qa_obj.get("verdict", "")).upper() != "PASS":
                    payload += "\n\nLatest QA evidence:\n" + json.dumps(qa_obj, indent=2)
                    continue
                ok, detail = merge_branch(integration, branch, "CODE_REVIEW_FIX")
                if not ok:
                    payload += f"\n\nIntegration merge conflict after fix: {detail}"
                    continue
                # Re-review after QA recheck, matching the intended REVIEW_PROVIDED -> FIX -> QA_RECHECK -> review loop.
                base = self.state.last_review_commit or self.state.base_commit
                rereview = self._review_changes(integration, base, head(integration), [])
                self._write_artifact(self.paths.reviews_dir / f"review_rereview_{attempt}.json", json.dumps(rereview, indent=2))
                if not self._review_requires_changes(rereview):
                    return True
                payload = json.dumps(rereview, indent=2)
            self.state.paused = True
            self.state.stop_reason = "Cumulative code-review fixes exceeded bounded retry limit"
            self._event("CODE_REVIEW_ESCALATED", reason=self.state.stop_reason)
            return False
        finally:
            if not self.config.keep_task_worktrees:
                worktree_remove(self.repo, worktree, force=True)


def validate_tasks(tasks: dict[str, BacklogTask]) -> None:
    if errors := dependency_errors(tasks):
        raise ManagerError("Invalid backlog:\n- " + "\n- ".join(errors))
