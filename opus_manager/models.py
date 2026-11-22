from __future__ import annotations

from dataclasses import MISSING, asdict, dataclass, field, fields
from enum import StrEnum
from typing import Any


class TaskStatus(StrEnum):
    UNPLANNED = "UNPLANNED"
    PLANNING = "PLANNING"
    PLAN_REVIEW = "PLAN_REVIEW"
    READY = "READY"
    IMPLEMENTING = "IMPLEMENTING"
    QA = "QA"
    QA_FAIL = "QA_FAIL"
    QA_PASSED = "QA_PASSED"
    CODE_REVIEW = "CODE_REVIEW"
    COMPLETE = "COMPLETE"


class Priority(StrEnum):
    BLOCKER = "blocker"
    CRITICAL_BUG = "critical_bug"
    HIGH_RISK = "high_risk"
    CORE = "core"
    LOW_RISK = "low_risk"
    POLISH = "polish"


PRIORITY_ORDER = {
    Priority.BLOCKER: 0,
    Priority.CRITICAL_BUG: 1,
    Priority.HIGH_RISK: 2,
    Priority.CORE: 3,
    Priority.LOW_RISK: 4,
    Priority.POLISH: 5,
}


@dataclass(frozen=True)
class IssueReference:
    source_id: str
    task_prefix: str
    title: str
    url: str
    description: str = ""
    acceptance: str = ""


@dataclass
class BacklogTask:
    task_id: str
    title: str
    priority: Priority = Priority.CORE
    status: TaskStatus = TaskStatus.UNPLANNED
    owner: str | None = None
    dependencies: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    next_action: str = ""
    blocked_reason: str | None = None
    plan_path: str | None = None
    plan_base_commit: str | None = None
    implementer_session_id: str | None = None
    worktree_path: str | None = None
    branch_name: str | None = None
    checkpoint_commit: str | None = None
    last_qa_path: str | None = None
    qa_failures: int = 0
    generation: int = 0
    last_error: str | None = None
    completed_commit: str | None = None
    source_id: str | None = None
    source_url: str | None = None
    description: str | None = None
    source_label: str | None = None
    roadmap_baseline: dict[str, str] | None = None
    # Operator task agreement: risk, allowed paths, checks, questions, and answers.
    contract: dict[str, Any] = field(default_factory=dict)
    # Run state below is reset when a new run starts; see RUN_FIELDS.
    blocked_kind: str | None = None  # dependency, acceptance, clarification, no_progress, qa_generation_limit, ...
    resume_mode: str | None = None  # implementation, repair, qa, merge, fresh
    review_revision: dict[str, Any] | None = None
    implementation_base: str | None = None
    reproduction_before: dict[str, Any] | None = None
    restart_packet: str | None = None
    agent_handoff_packet: str | None = None
    handoff_commit: str | None = None
    human_handback_commit: str | None = None
    failure_signature: str | None = None
    identical_failures: int = 0
    counted_qa_commit: str | None = None
    recalled_lessons: list[dict[str, Any]] = field(default_factory=list)
    plan_status: str | None = None  # awaiting, approved, implementing
    plan_feedback: str | None = None  # Operator note from approving or requesting plan changes.

    @property
    def blocked(self) -> bool:
        return bool(self.blocked_reason)

    @property
    def attempt_tag(self) -> str:
        revision = self.review_revision
        return f"r{revision['number']}-g{self.generation}" if revision else f"g{self.generation}"

    def reset_run_state(self) -> None:
        for name in RUN_FIELDS:
            setattr(self, name, _default(name))

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["priority"] = self.priority.value
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "BacklogTask":
        names = {f.name for f in fields(cls)}
        # Runs saved before typed run state kept these values in a free-form metadata dict.
        legacy = {key: value for key, value in (d.get("metadata") or {}).items() if key in names}
        # Ignore fields from older versions, such as plan_reworks.
        x = {**legacy, **{key: value for key, value in d.items() if key in names}}
        x["priority"] = Priority(x.get("priority", Priority.CORE))
        x["status"] = TaskStatus(x.get("status", TaskStatus.UNPLANNED))
        return cls(**x)


@dataclass
class ManagerState:
    run_id: str
    repo: str
    integration_branch: str
    integration_worktree: str
    base_branch: str
    base_commit: str
    tasks: dict[str, BacklogTask] = field(default_factory=dict)
    qa_passes_since_review: int = 0
    last_review_commit: str | None = None
    event_seq: int = 0
    paused: bool = False
    stop_reason: str | None = None
    schema_version: int = 3
    provider: str = "claude"
    delegated_task: str | None = None
    draft_pr_base: str | None = None
    draft_pr_remote: str = "origin"
    draft_pr_repository: str | None = None
    draft_pr_ready: bool = False
    draft_pr_url: str | None = None
    draft_pr_error: str | None = None
    draft_pr_head: str | None = None
    draft_pr_checkpoint: str | None = None
    draft_pr_update_pending: bool = False
    human_takeover: dict[str, str] | None = None
    agent_override: dict[str, Any] | None = None
    # Snapshot of the operator's project memory for this run, shared by every agent call.
    project_memory: str | None = None
    # Cross-cutting decisions merged tasks recorded for later tasks: [{"task", "text", "commit"}].
    decisions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tasks"] = {k: v.to_dict() for k, v in self.tasks.items()}
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ManagerState":
        # Ignore fields from older versions, such as active_planners.
        x = {key: value for key, value in d.items() if key in {f.name for f in fields(cls)}}
        tasks = x.get("tasks", {})
        if x.get("project_memory") is None:
            # Older runs copied the memory into each task's metadata.
            x["project_memory"] = next(((v.get("metadata") or {}).get("project_memory") for v in tasks.values()
                                        if (v.get("metadata") or {}).get("project_memory")), None)
        x["tasks"] = {k: BacklogTask.from_dict(v) for k, v in tasks.items()}
        return cls(**x)


RUN_FIELDS = ("blocked_kind", "resume_mode", "review_revision", "implementation_base", "reproduction_before",
              "restart_packet", "agent_handoff_packet", "handoff_commit", "human_handback_commit",
              "failure_signature", "identical_failures", "counted_qa_commit", "recalled_lessons", "plan_status",
              "plan_feedback")


def _default(name: str) -> Any:
    spec = BacklogTask.__dataclass_fields__[name]
    return spec.default_factory() if spec.default_factory is not MISSING else spec.default
