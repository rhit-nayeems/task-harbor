from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Config:
    provider: str = "claude"
    model: str = "opus"
    effort: str = "medium"
    claude_bin: str = "claude"
    codex_bin: str = "codex"
    max_fix_attempts_before_restart: int = 2
    max_fresh_implementer_generations: int = 3
    max_code_review_fix_attempts: int = 2
    # Cumulative code review across merged tasks is opt-in; set a number of merges to enable it.
    qa_passes_per_code_review: int | None = None
    agent_timeout_seconds: int = 3600
    max_turns_implementer: int = 80
    max_turns_qa: int = 40
    max_turns_reviewer: int = 50
    max_manager_cycles: int = 1000
    final_code_review: bool = False
    max_agent_calls: int | None = None
    max_task_agent_calls: int | None = None
    max_run_cost_usd: float | None = None
    max_call_cost_usd: float | None = None
    verification_timeout_seconds: int = 300
    evidence_max_chars: int = 12000
    verification_commands: list[str] = field(default_factory=list)
    setup_commands: list[str] = field(default_factory=list)
    required_executables: list[str] = field(default_factory=list)
    required_env: list[str] = field(default_factory=list)
    verification_artifacts: list[str] = field(default_factory=list)
    require_verification: bool = False
    repeated_failure_limit: int = 4
    protected_paths: list[str] = field(default_factory=lambda: [
        ".git", ".manager", ".env", ".env.*", "**/.env", "**/.env.*",
        "*.pem", "*.key", "**/*.pem", "**/*.key", "secrets.*", "**/secrets.*"
    ])
    allow_dirty_repo: bool = False
    # Harbor-launched agents read checked-in CLAUDE.md/AGENTS.md but do not use
    # the CLI's own self-written memory, which bypasses approved lessons and can
    # leak implementer reasoning into independent QA through shared worktree memory.
    agent_cli_memory: bool = False
    # Stop starting new tasks while this many completed changes wait for human review; null disables the cap.
    review_queue_limit: int | None = 3
    # Pause for a human to approve the plan before implementing: never, high_risk (task agreement risk "high"), or always.
    plan_approval: str = "high_risk"
    # Nudge when a running agent logs nothing for this many minutes; null disables.
    stall_minutes: int | None = 45
    # Nudge when a ticket waits on a person (review, decision, takeover) this many hours; null disables.
    stale_after_hours: float | None = 24
    keep_task_worktrees: bool = True
    manager_dir: str = ".manager"
    backlog_file: str = "BACKLOG.md"
    integration_branch_prefix: str = "manager/integration"
    task_branch_prefix: str = "manager/task"

    def __post_init__(self) -> None:
        if type(self.agent_cli_memory) is not bool:
            raise ValueError("agent_cli_memory must be a boolean")
        if type(self.require_verification) is not bool:
            raise ValueError("require_verification must be a boolean")
        if type(self.repeated_failure_limit) is not int or self.repeated_failure_limit < 2:
            raise ValueError("repeated_failure_limit must be at least 2")
        if self.provider not in {"claude", "codex"}:
            raise ValueError("provider must be claude or codex")
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("model must be a nonempty model identifier")
        if self.provider == "codex":
            if not self.model.startswith("gpt-"):
                raise ValueError("Set model to a GPT model available in your Codex account when provider=codex")
            if self.max_run_cost_usd is not None or self.max_call_cost_usd is not None:
                raise ValueError("Codex dollar budgets are unsupported; set max_run_cost_usd and max_call_cost_usd to null and use call limits")
        nonnegative = {"max_fix_attempts_before_restart", "max_code_review_fix_attempts"}
        for name, value in asdict(self).items():
            if name.startswith("max_turns_") or name in nonnegative | {
                "max_fresh_implementer_generations",
                "agent_timeout_seconds", "max_manager_cycles", "verification_timeout_seconds", "evidence_max_chars",
            }:
                if type(value) is not int or value < (0 if name in nonnegative else 1):
                    raise ValueError(f"Invalid {name}: {value!r}")
        if self.plan_approval not in {"never", "high_risk", "always"}:
            raise ValueError("plan_approval must be never, high_risk, or always")
        if self.stall_minutes is not None and (type(self.stall_minutes) is not int or self.stall_minutes < 1):
            raise ValueError("stall_minutes must be a positive integer or null")
        hours = self.stale_after_hours
        if hours is not None and (type(hours) not in (int, float) or hours <= 0):
            raise ValueError("stale_after_hours must be a positive number or null")
        limit = self.review_queue_limit
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("review_queue_limit must be a positive integer or null")
        every = self.qa_passes_per_code_review
        if every is not None and (type(every) is not int or every < 1):
            raise ValueError("qa_passes_per_code_review must be a positive integer or null")
        if self.max_agent_calls is not None and (type(self.max_agent_calls) is not int or self.max_agent_calls < 1):
            raise ValueError("max_agent_calls must be a positive integer")
        if self.max_task_agent_calls is not None and (type(self.max_task_agent_calls) is not int or self.max_task_agent_calls < 1):
            raise ValueError("max_task_agent_calls must be a positive integer")
        for name in ("max_run_cost_usd", "max_call_cost_usd"):
            value = getattr(self, name)
            if value is not None and (type(value) not in {int, float} or not math.isfinite(value) or value <= 0):
                raise ValueError(f"{name} must be a positive finite number")
        for name in ("verification_commands", "setup_commands", "required_executables", "required_env", "verification_artifacts", "protected_paths"):
            value = getattr(self, name)
            if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
                raise ValueError(f"{name} must be a list of nonempty strings")
        for value in self.verification_artifacts:
            path = Path(value)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("verification_artifacts must be paths inside the verification worktree")
        for name in ("manager_dir", "backlog_file"):
            value = Path(getattr(self, name))
            if value.is_absolute() or ".." in value.parts or str(value) == ".":
                raise ValueError(f"{name} must be a relative path inside the repository")
        allowed_effort = {"low", "medium", "high", "xhigh", "max"} if self.provider == "claude" else {"low", "medium", "high", "xhigh", "max", "ultra"}
        self.effort = self.effort.lower()
        if self.effort not in allowed_effort:
            raise ValueError(
                f"Invalid {'Claude' if self.provider == 'claude' else 'Codex'} effort {self.effort!r}; expected one of: "
                + ", ".join(sorted(allowed_effort))
            )

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")

    def run_agent_settings(self) -> dict:
        return {"provider": self.provider, "model": self.model, "effort": self.effort,
                "max_run_cost_usd": self.max_run_cost_usd, "max_call_cost_usd": self.max_call_cost_usd}

    @classmethod
    def load(cls, path: Path) -> "Config":
        if not path.exists():
            cfg = cls()
            path.parent.mkdir(parents=True, exist_ok=True)
            cfg.save(path)
            return cfg
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in __import__("dataclasses").fields(cls)}
        cfg = cls(**{k: v for k, v in raw.items() if k in known})
        missing = known.difference(raw)
        if missing:
            # Migrate older config files when new settings gain defaults. Preserve
            # unknown keys so forward-compatible or locally managed settings are
            # not destroyed by an older manager version.
            migrated = dict(raw)
            migrated.update(asdict(cfg))
            path.write_text(json.dumps(migrated, indent=2) + "\n", encoding="utf-8")
        return cfg
