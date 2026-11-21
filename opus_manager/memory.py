"""Operator-owned local project context, snapshotted when a run starts."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from .backlog import backlog_lock
from .gitops import ensure_local_exclude
from .state import atomic_write_text

MAX_MEMORY = 8_000


def project_memory(repo: Path, manager_dir: str) -> str:
    path = repo / manager_dir / "project-memory.md"
    if not path.resolve().is_relative_to(repo.resolve()):
        raise ValueError("Project memory must be stored inside the repository.")
    return path.read_text(encoding="utf-8")[:MAX_MEMORY] if path.is_file() else ""


def memory_revision(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def save_memory(repo: Path, manager_dir: str, text: str, expected: str) -> None:
    if not isinstance(text, str) or len(text) > MAX_MEMORY:
        raise ValueError(f"Project memory must be at most {MAX_MEMORY} characters.")
    with backlog_lock(repo, "project-memory.lock"):
        if memory_revision(project_memory(repo, manager_dir)) != expected:
            raise ValueError("Project memory changed. Reopen it before saving.")
        ensure_local_exclude(repo, ".manager")
        if manager_dir != ".manager":
            ensure_local_exclude(repo, manager_dir)
        atomic_write_text(repo / manager_dir / "project-memory.md", text.strip())
