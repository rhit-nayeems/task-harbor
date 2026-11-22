"""Operator-owned local project context, snapshotted when a run starts."""
from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path

from .backlog import backlog_lock
from .gitops import ensure_local_exclude
from .state import atomic_write_text

MAX_MEMORY = 8_000

# Characters that hide text from a person reading the memory while an agent still sees it.
_INVISIBLE = re.compile("[­᠎​-‏‪-‮⁠-⁤⁦-⁩﻿\U000e0000-\U000e007f]")
_SECRETS = (
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("an API key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("a credential assignment", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*['\"]?[A-Za-z0-9/+_.-]{16,}")),
)
_INSTRUCTIONS = re.compile(
    r"(?i)\b(?:ignore|disregard|forget)\b.{0,30}\b(?:previous|prior|above|all|earlier)\b.{0,20}\b(?:instructions|rules|prompts?)\b"
    r"|\byou are now\b|\bsystem prompt\b|\bdo not tell the (?:user|operator)\b")


def strip_invisible(text: str) -> str:
    return _INVISIBLE.sub("", text)


def scan_memory(text: str) -> tuple[list[str], list[str]]:
    """Problems that block saving, and warnings worth a second look, for text every agent will read."""
    problems = [f"It looks like it contains {name}. Keep secrets out of project memory."
                for name, pattern in _SECRETS if pattern.search(text)]
    if _INVISIBLE.search(text):
        problems.append("It contains invisible or text-direction characters. Retype the affected lines.")
    warnings = []
    if _INSTRUCTIONS.search(text):
        warnings.append("Some lines read like instructions to override the agent's rules. Agents treat memory as "
                        "background, but check that you meant to save them.")
    return problems, warnings


def usage_line(text: str) -> str:
    return f"{len(text):,} of {MAX_MEMORY:,} characters ({round(100 * len(text) / MAX_MEMORY)}%)"


def project_memory(repo: Path, manager_dir: str) -> str:
    path = repo / manager_dir / "project-memory.md"
    if not path.resolve().is_relative_to(repo.resolve()):
        raise ValueError("Project memory must be stored inside the repository.")
    return path.read_text(encoding="utf-8")[:MAX_MEMORY] if path.is_file() else ""


def memory_revision(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def save_memory(repo: Path, manager_dir: str, text: str, expected: str) -> list[str]:
    """Save the operator's memory and return any warnings; refuse secrets and hidden characters."""
    if not isinstance(text, str) or len(text) > MAX_MEMORY:
        raise ValueError(f"Project memory must be at most {MAX_MEMORY} characters.")
    problems, warnings = scan_memory(text)
    if problems:
        raise ValueError("Project memory was not saved. " + " ".join(problems))
    with backlog_lock(repo, "project-memory.lock"):
        if memory_revision(project_memory(repo, manager_dir)) != expected:
            raise ValueError("Project memory changed. Reopen it before saving.")
        ensure_local_exclude(repo, ".manager")
        if manager_dir != ".manager":
            ensure_local_exclude(repo, manager_dir)
        atomic_write_text(repo / manager_dir / "project-memory.md", text.strip())
    return warnings
