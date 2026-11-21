from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from .models import BacklogTask, Priority, TaskStatus
from .state import atomic_write_text


@contextmanager
def backlog_lock(repo: Path, filename: str = "backlog.lock"):
    """Serialize tool-owned read/modify/write operations across processes."""
    path = repo / ".manager" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if path.stat().st_size == 0:
            handle.write(b"\0")
            handle.flush()
        deadline = time.monotonic() + 5
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Backlog is busy; retry after the current update finishes.") from exc
                time.sleep(.02)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

TASK_RE = re.compile(r"^##\s+([A-Za-z0-9_.-]+)\s*[—-]\s*(.+?)\s*$")
FIELD_RE = re.compile(r"^-\s+\*\*(.+?):\*\*\s*(.*?)\s*$")
CRITERION_RE = re.compile(r"^\s{2,}-\s+(.*)$")


def prerequisites(tasks: dict[str, BacklogTask], task_id: str) -> dict[str, BacklogTask | None]:
    """Walk direct and transitive prerequisites in display order, including missing IDs."""
    pending = deque(tasks[task_id].dependencies)
    found = {}
    while pending:
        dependency = pending.popleft()
        if dependency in found:
            continue
        task = tasks.get(dependency)
        found[dependency] = task
        if task is not None:
            pending.extend(task.dependencies)
    return found


def unfinished_prerequisites(tasks: dict[str, BacklogTask], task_id: str) -> list[str]:
    return [key for key, task in prerequisites(tasks, task_id).items()
            if task is None or task.status != TaskStatus.COMPLETE]


def dependency_errors(tasks: dict[str, BacklogTask]) -> list[str]:
    errors = []
    for task_id, task in tasks.items():
        for dependency in task.dependencies:
            if dependency not in tasks:
                errors.append(f"{task_id}: unknown dependency {dependency}")
        if task_id in task.dependencies:
            errors.append(f"{task_id}: task cannot depend on itself")

    # Visit iteratively so a long dependency chain does not exhaust the call stack.
    visited = set()
    for task_id in tasks:
        if task_id in visited:
            continue
        path = {task_id: 0}
        stack = [(task_id, iter(tasks[task_id].dependencies))]
        while stack:
            current, dependencies = stack[-1]
            dependency = next(dependencies, None)
            if dependency is None:
                visited.add(current)
                del path[current]
                stack.pop()
            elif dependency in path:
                cycle = [key for key, _ in stack[path[dependency]:]] + [dependency]
                errors.append("dependency cycle: " + " -> ".join(cycle))
            elif dependency in tasks and dependency not in visited:
                path[dependency] = len(stack)
                stack.append((dependency, iter(tasks[dependency].dependencies)))
    return errors


def _split_csv(value: str) -> list[str]:
    value = value.strip()
    if not value or value in {"—", "-", "none", "None", "[]"}:
        return []
    return [x.strip() for x in value.split(",") if x.strip()]


def parse_backlog(path: Path, *, allow_empty: bool = False) -> dict[str, BacklogTask]:
    if not path.exists():
        raise FileNotFoundError(f"Backlog not found: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    tasks: dict[str, BacklogTask] = {}
    i = 0
    while i < len(lines):
        m = TASK_RE.match(lines[i])
        if not m:
            i += 1
            continue
        task_id, title = m.group(1), m.group(2)
        if task_id in tasks:
            raise ValueError(f"Duplicate backlog task ID: {task_id}")
        fields: dict[str, str] = {}
        criteria: list[str] = []
        i += 1
        in_criteria = False
        while i < len(lines) and not TASK_RE.match(lines[i]):
            line = lines[i]
            fm = FIELD_RE.match(line)
            if fm:
                key = fm.group(1).strip().lower().replace(" ", "_")
                val = fm.group(2).strip()
                fields[key] = val
                in_criteria = key == "acceptance_criteria"
            elif in_criteria:
                cm = CRITERION_RE.match(line)
                if cm:
                    criteria.append(cm.group(1).strip())
                elif line.strip():
                    in_criteria = False
            i += 1
        try:
            priority = Priority(fields.get("priority", "core").lower())
        except ValueError as e:
            raise ValueError(f"{task_id}: invalid priority {fields.get('priority')!r}") from e
        try:
            status = TaskStatus(fields.get("status", "UNPLANNED").upper())
        except ValueError as e:
            raise ValueError(f"{task_id}: invalid status {fields.get('status')!r}") from e
        owner = fields.get("owner") or None
        if owner in {"—", "-", "none", "None"}:
            owner = None
        blocked_reason = fields.get("blocked_reason") or None
        if blocked_reason in {"—", "-", "none", "None"}:
            blocked_reason = None
        description = fields.get("description")
        if description and description.startswith('"'):
            try:
                decoded = json.loads(description)
                if isinstance(decoded, str):
                    description = decoded
            except ValueError:
                pass
        try:
            baseline = json.loads(fields.get("roadmap_baseline", "null"))
        except ValueError as exc:
            raise ValueError(f"{task_id}: invalid roadmap baseline") from exc
        if baseline is not None and (not isinstance(baseline, dict) or not all(
            isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in baseline.values()
        )):
            raise ValueError(f"{task_id}: invalid roadmap baseline")
        tasks[task_id] = BacklogTask(
            task_id=task_id,
            title=title,
            priority=priority,
            status=status,
            owner=owner,
            dependencies=_split_csv(fields.get("dependencies", "")),
            acceptance_criteria=criteria,
            next_action=fields.get("next_action", ""),
            blocked_reason=blocked_reason,
            plan_path=(fields.get("plan") or None),
            source_id=fields.get("source_id") or None,
            source_url=fields.get("source_url") or None,
            description=description,
            source_label=fields.get("source_label") or None,
            roadmap_baseline=baseline,
        )
    if not tasks and not allow_empty:
        raise ValueError(f"No tasks found in {path}. Use the documented BACKLOG.md format.")
    return tasks


def render_backlog(path: Path, tasks: dict[str, BacklogTask]) -> None:
    parts = [
        "# Backlog",
        "",
        "> Managed by Task Harbor. Edit task intent/priority/dependencies/acceptance criteria when needed; runtime fields are synchronized by the manager.",
        "",
    ]
    for t in tasks.values():
        parts.extend([
            f"## {t.task_id} — {t.title}",
            f"- **Priority:** {t.priority.value}",
            f"- **Status:** {t.status.value}",
            f"- **Owner:** {t.owner or '—'}",
            f"- **Dependencies:** {', '.join(t.dependencies) if t.dependencies else '—'}",
            f"- **Blocked reason:** {t.blocked_reason or '—'}",
            f"- **Plan:** {t.plan_path or '—'}",
        ])
        if t.source_id:
            parts.append(f"- **Source ID:** {t.source_id}")
        if t.source_url:
            parts.append(f"- **Source URL:** {t.source_url}")
        if t.source_label:
            parts.append(f"- **Source label:** {t.source_label}")
        if t.roadmap_baseline is not None:
            parts.append(f"- **Roadmap baseline:** {json.dumps(t.roadmap_baseline, sort_keys=True)}")
        if t.description:
            parts.append(f"- **Description:** {json.dumps(t.description)}")
        parts.append("- **Acceptance criteria:**")
        if t.acceptance_criteria:
            parts.extend([f"  - {c}" for c in t.acceptance_criteria])
        else:
            parts.append("  - Define acceptance criteria")
        parts.extend([
            f"- **Next action:** {t.next_action or '—'}",
            "",
        ])
    atomic_write_text(path, "\n".join(parts).rstrip() + "\n")


def write_task_intent(path: Path, task: BacklogTask, *, update_roadmap: bool = False,
                      update_dependencies: bool = False) -> None:
    """Patch one task's editable fields while the caller holds the backlog lock."""
    source = path.read_text(encoding="utf-8")
    intent = [f"- **Description:** {json.dumps(task.description)}"] if task.description else []
    intent += ["- **Acceptance criteria:**", *(f"  - {criterion}" for criterion in task.acceptance_criteria)]
    fields = {"description"}
    if update_dependencies:
        fields.add("dependencies")
        intent.append(f"- **Dependencies:** {', '.join(task.dependencies) if task.dependencies else '—'}")
    if update_roadmap:
        fields.update(("source_id", "source_label", "roadmap_baseline"))
        intent += [f"- **Source ID:** {task.source_id}", f"- **Source label:** {task.source_label}",
                   f"- **Roadmap baseline:** {json.dumps(task.roadmap_baseline, sort_keys=True)}"]
    edited = []
    in_task = in_criteria = found = False
    for line in [*source.splitlines(), None]:
        heading = TASK_RE.match(line) if line is not None else None
        if heading or line is None:
            if in_task:
                end = len(edited)
                while end and not edited[end - 1].strip():
                    end -= 1
                edited[end:end] = intent
            if line is None:
                break
            in_task = heading[1] == task.task_id
            in_criteria = False
            if in_task:
                found = True
                edited.append(f"## {task.task_id} — {task.title}")
                continue
        if in_task:
            field = FIELD_RE.match(line)
            if field:
                name = field[1].strip().lower().replace(" ", "_")
                in_criteria = name == "acceptance_criteria"
                if in_criteria or name in fields:
                    continue
            elif in_criteria:
                if CRITERION_RE.match(line):
                    continue
                if line.strip():
                    in_criteria = False
        edited.append(line)
    if not found:
        raise ValueError("This ticket is no longer in the queue.")
    atomic_write_text(path, "\n".join(edited) + ("\n" if source.endswith("\n") else ""))


def write_template(path: Path) -> None:
    path.write_text(
        """# Backlog

## TASK-001 — Replace this with real work
- **Priority:** core
- **Status:** UNPLANNED
- **Owner:** —
- **Dependencies:** —
- **Blocked reason:** —
- **Plan:** —
- **Acceptance criteria:**
  - Define an observable success condition
- **Next action:** Plan the task
""",
        encoding="utf-8",
    )
