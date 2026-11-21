"""Approved project lessons and searchable run evidence."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .backlog import backlog_lock
from .gitops import ensure_local_exclude
from .models import BacklogTask, TaskStatus
from .reporting import load_feedback, task_evidence
from .state import atomic_write_json, load_state

RUN_ID = re.compile(r"[A-Za-z0-9_-]+")
LESSON_ID = re.compile(r"[0-9a-f]{32}")
TOKEN = re.compile(r"[^\W_]{3,}", re.UNICODE)
COMMON = {"the", "and", "for", "with", "this", "that", "from", "only", "should", "when", "into", "add",
          "update", "task", "change", "work", "must", "use", "new", "fix", "return"}
RECALL_LIMIT = 5


def _words(text: str) -> set[str]:
    return set(TOKEN.findall(text.casefold())) - COMMON


def _score(query: set[str], title: str, detail: str) -> int:
    return 3 * len(query & _words(title)) + len(query & _words(detail))


def _root(repo: Path, manager_dir: str) -> Path:
    root = (repo / manager_dir).resolve()
    if not root.is_relative_to(repo.resolve()):
        raise ValueError("Project recall must be stored inside the repository.")
    return root


def load_lessons(repo: Path, manager_dir: str) -> list[dict]:
    path = _root(repo, manager_dir) / "memory-lessons.json"
    if path.is_symlink():
        raise ValueError("Project lessons must be a local file inside the repository.")
    return json.loads(path.read_text(encoding="utf-8"))["lessons"] if path.is_file() else []


def recall_lessons(task: BacklogTask, lessons: list[dict]) -> list[dict]:
    terms = _words(" ".join([task.title, task.description or "", *task.acceptance_criteria]))
    ranked = [(_score(terms, lesson["title"], lesson["text"]), lesson)
              for lesson in lessons if not lesson.get("archived")]
    ranked.sort(key=lambda item: (item[0], item[1]["saved_at"], item[1]["id"]), reverse=True)
    return [lesson for score, lesson in ranked if score > 0][:RECALL_LIMIT]


def _run_directory(repo: Path, manager_dir: str, run_id: str) -> Path:
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise ValueError("Choose a saved run.")
    runs = _root(repo, manager_dir) / "runs"
    path = runs / run_id
    if path.is_symlink() or not path.resolve().is_relative_to(_root(repo, manager_dir)):
        raise ValueError("Choose a saved run in this project.")
    return path


def _summarize(run_id: str, task: BacklogTask, evidence: dict) -> dict:
    return {
        "run": run_id, "task": task.task_id, "checkpoint": evidence["checkpoint_commit"],
        "title": task.title, "summary": evidence.get("summary", ""), "verdict": evidence.get("verdict"),
        "acceptance": [{"criterion": entry.get("criterion"), "status": entry.get("status"), "evidence": entry.get("evidence")}
                       for entry in evidence.get("acceptance", []) if isinstance(entry, dict)],
        "checks": [{"command": item["command"], "exit_code": item.get("exit_code"), "timed_out": item.get("timed_out", False)}
                   for item in evidence.get("harness_checks", []) if isinstance(item, dict) and "command" in item],
    }


def _task_evidence_history(run_dir: Path, task: BacklogTask):
    current = task_evidence(run_dir, task)
    seen = set()
    if checkout := current.get("checkpoint_commit"):
        seen.add(checkout)
        yield current
    if not RUN_ID.fullmatch(task.task_id):
        return
    qa = run_dir / "qa"
    if qa.is_symlink():
        return
    for path in sorted(qa.glob(f"{task.task_id}.*.json"), reverse=True):
        if path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if isinstance(data, dict) and (checkout := data.get("checkpoint_commit")) and checkout not in seen:
            seen.add(checkout)
            yield data


def read_recall_source(repo: Path, manager_dir: str, source: dict) -> dict:
    run_dir = _run_directory(repo, manager_dir, source["run"])
    state = load_state(run_dir / "state.json")
    task = state.tasks.get(source["task"])
    if task:
        for evidence in _task_evidence_history(run_dir, task):
            if evidence["checkpoint_commit"] == source["checkpoint"]:
                return _summarize(state.run_id, task, evidence)
    raise ValueError("Evidence for this checkpoint is no longer available.")


def _lesson_text(value, label: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Enter {label} within {limit} characters.")
    return value.strip()


def remember(repo: Path, manager_dir: str, source: dict, title: str, text: str) -> dict:
    title = _lesson_text(title, "a lesson title", 160)
    if len(title.splitlines()) != 1:
        raise ValueError("Use one line for the lesson title.")
    text = _lesson_text(text, "a lesson", 600)
    root = _root(repo, manager_dir)
    run_dir = _run_directory(repo, manager_dir, source["run"])
    with backlog_lock(repo, "project-memory.lock"):
        state = load_state(run_dir / "state.json")
        task = state.tasks.get(source["task"])
        review = next((entry for entry in reversed(load_feedback(run_dir))
                       if entry.get("task") == source["task"] and entry.get("checkpoint") == source["checkpoint"]), {})
        if (not task or task.status != TaskStatus.COMPLETE or not task.checkpoint_commit
                or task.checkpoint_commit != source["checkpoint"] or review.get("outcome") != "accepted"
                or task_evidence(run_dir, task).get("checkpoint_commit") != task.checkpoint_commit):
            raise ValueError("Save lessons from the current accepted checkpoint. Refresh the ticket and review its evidence.")
        lessons = load_lessons(repo, manager_dir)
        source = {key: source[key] for key in ("run", "task", "checkpoint")}
        for lesson in lessons:
            if ((lesson["source"], lesson["title"], lesson["text"]) == (source, title, text)
                    and not lesson.get("archived")):
                return lesson
        value = {"id": uuid4().hex, "title": title, "text": text, "source": source,
                 "saved_at": datetime.now(timezone.utc).isoformat()}
        ensure_local_exclude(repo, ".manager")
        if manager_dir != ".manager":
            ensure_local_exclude(repo, manager_dir)
        atomic_write_json(root / "memory-lessons.json", {"version": 1, "lessons": [*lessons, value]})
        return value


def archive_lesson(repo: Path, manager_dir: str, identifier: str) -> None:
    if not isinstance(identifier, str) or not LESSON_ID.fullmatch(identifier):
        raise ValueError("Choose a saved lesson.")
    with backlog_lock(repo, "project-memory.lock"):
        lessons = load_lessons(repo, manager_dir)
        lesson = next((lesson for lesson in lessons if lesson["id"] == identifier), None)
        if lesson is None:
            raise ValueError("This lesson could not be found.")
        lesson["archived"] = True
        atomic_write_json(_root(repo, manager_dir) / "memory-lessons.json", {"version": 1, "lessons": lessons})


def search_recall(repo: Path, manager_dir: str, query: str) -> dict:
    if not isinstance(query, str) or len(query) > 240:
        raise ValueError("Use a search query of up to 240 characters.")
    terms = _words(query)
    if query.strip() and not terms:
        return {"lessons": [], "evidence": []}
    lessons = [lesson for lesson in load_lessons(repo, manager_dir) if not lesson.get("archived")]
    indexed = [(_score(terms, lesson["title"], lesson["text"]), lesson) for lesson in lessons]
    indexed.sort(key=lambda pair: (pair[0], pair[1]["saved_at"]), reverse=True)
    matches = [lesson for score, lesson in indexed if score or not terms][:20]
    if not terms:
        return {"lessons": matches, "evidence": []}
    evidence_matches = []
    for directory in sorted((_root(repo, manager_dir) / "runs").glob("*/state.json"), reverse=True):
        run_dir = directory.parent
        if run_dir.is_symlink() or not RUN_ID.fullmatch(run_dir.name):
            continue
        try:
            state = load_state(directory)
        except (ValueError, TypeError, KeyError, OSError):
            continue
        for task in state.tasks.values():
            for record in _task_evidence_history(run_dir, task):
                item = _summarize(state.run_id, task, record)
                detail = " ".join([task.description or "", task.task_id, str(item["summary"]),
                                   *task.acceptance_criteria, *(check["command"] for check in item["checks"])])
                score = _score(terms, task.title, detail)
                if score:
                    evidence_matches.append((score, item))
    evidence_matches.sort(key=lambda pair: (pair[0], pair[1]["run"]), reverse=True)
    return {"lessons": matches, "evidence": [item for _, item in evidence_matches[:20]]}
