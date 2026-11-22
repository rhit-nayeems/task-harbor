"""Cross-cutting decisions one task records for the tasks that run after it.

An implementer lists choices that other tasks must follow (an interface, a data format, a name) under a
``## Decisions`` heading. When the task merges, Harbor keeps those lines in the run state and gives them to
every later implementer in the run, so parallel and dependent work stays consistent without sharing transcripts.
"""
from __future__ import annotations

import re
from typing import Any

from .memory import strip_invisible

MAX_PER_TASK = 5
MAX_CHARS = 300
MAX_SHARED = 12

DECISIONS_SECTION = """## Decisions
Cross-cutting choices that later tasks in this repository must follow, such as an interface, a data format, or a
name, one bullet each. Write "None" when there are none. Do not repeat the plan."""

_HEADING = re.compile(r"^#{1,6}\s*decisions\s*$", re.IGNORECASE | re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
_NONE = {"none", "none.", "n/a", "na", "no decisions", "nothing", "-"}


def parse_decisions(text: str | None) -> list[str]:
    """Bullets under the last ``## Decisions`` heading, cleaned and capped."""
    if not text:
        return []
    headings = list(_HEADING.finditer(text))
    if not headings:
        return []
    body = text[headings[-1].end():]
    end = re.search(r"^#{1,6}\s", body, re.MULTILINE)
    body = body[:end.start()] if end else body
    found: list[str] = []
    for line in body.splitlines():
        match = _BULLET.match(line)
        if not match:
            continue
        item = " ".join(strip_invisible(match.group(1)).split()).strip("`* ")
        if not item or item.lower() in _NONE:
            continue
        if len(item) > MAX_CHARS:
            item = item[:MAX_CHARS - 1].rstrip() + "…"
        if item.lower() not in {existing.lower() for existing in found}:
            found.append(item)
        if len(found) == MAX_PER_TASK:
            break
    return found


def record(decisions: list[dict[str, Any]], task_id: str, items: list[str], commit: str | None) -> list[dict[str, Any]]:
    """Replace a task's decisions; a revision of the task supersedes what it decided before."""
    kept = [entry for entry in decisions if entry.get("task") != task_id]
    return kept + [{"task": task_id, "text": item, "commit": commit} for item in items]


def shared_for(decisions: list[dict[str, Any]], task_id: str | None, dependencies: list[str] | None = None) -> list[dict[str, Any]]:
    """Decisions from other tasks, dependencies first, then the most recent, capped."""
    others = [entry for entry in decisions if entry.get("task") != task_id]
    deps = set(dependencies or [])
    ordered = [entry for entry in others if entry.get("task") in deps]
    ordered += [entry for entry in reversed(others) if entry.get("task") not in deps]
    return ordered[:MAX_SHARED]


def context_block(entries: list[dict[str, Any]]) -> str:
    if not entries:
        return ""
    lines = "\n".join(f"- {entry['text']} ({entry['task']})" for entry in entries)
    return ("\n\n# Decisions from earlier tasks in this run\n"
            "Other tasks already merged with these choices. Follow them unless this task's acceptance criteria "
            "say otherwise; if you must depart from one, say so under Decisions.\n" + lines + "\n")
