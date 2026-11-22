"""The local graphical workspace and native desktop entry point."""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import webbrowser
from dataclasses import asdict, replace
from datetime import datetime, timezone
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from .backlog import backlog_lock, dependency_errors, parse_backlog, unfinished_prerequisites, write_task_intent
from .capture import (draft_from_notes, github_issue_preview, open_capture, publish_github_issue, save_capture,
                      save_draft, saved_captures)
from .contracts import load_contracts, unanswered
from .delegation import delegation_brief
from .evidence import evidence_drift
from .desktop_actions import cli_command, launch_run
from .gitops import ensure_repo, git
from .github_issues import read_project_issues
from .issue_content import issue_draft
from .insights import connections, usage_stats
from .ledger import summary as ledger_summary, ticket_ledger
from .memory import MAX_MEMORY, memory_revision, project_memory, save_memory
from .models import TaskStatus
from .nudges import last_activity, nudge
from .offline import read_config, readiness
from .onboarding import append_task, append_tasks, existing_tasks, new_task, next_task_id, setup
from .orchestrator import Orchestrator
from .preflight import project_recipe
from .recall import archive_lesson, confirm_lesson, read_recall_source, remember, search_recall
from .revisions import revision_available
from .roadmap import parse_roadmap, source_fingerprint
from .roadmap_intake import (accepted_items, build_roadmap_tasks, link_written_ids, locate_roadmap, plan_mark_done,
                             plan_write_back, preview_rows, suggest_criteria,
                             queue_roadmap_tasks, repo_terms, roadmap_match as _roadmap_match,
                             roadmap_references as _roadmap_references, summary_line, write_roadmap_file)
from .reporting import load_feedback, run_report
from .state import atomic_write_json, load_state, save_state
from .tracker_issues import fetch_tracker_issue, queue_issue, reviewed_issue_task

ASSETS = Path(__file__).with_name("workspace_assets")
RUN_ID = re.compile(r"[A-Za-z0-9_-]+")
MAX_ISSUE_BATCH = 5
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/app.css": ("app.css", "text/css")}


def _ensure_project(repo: Path) -> None:
    ensure_repo(repo)
    if Path(git(repo, "rev-parse", "--show-toplevel").stdout).resolve() != repo:
        raise ValueError("Open the top-level folder of the Git repository.")


def _run_active(path: Path) -> bool:
    try:
        with path.open("r+b") as handle:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return True
    except OSError:
        return False
    return False


def _settings_revision(repo: Path) -> str:
    path = repo / ".manager/config.json"
    return sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _desktop_preferences() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif sys.platform == "darwin":
        root = Path.home() / "Library/Application Support"
    else:
        root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return root / "Task Harbor" / "workspace.json"


def _last_project(preferences: Path) -> Path | None:
    try:
        path = Path(json.loads(preferences.read_text(encoding="utf-8"))["project"]).resolve()
        _ensure_project(path)
        return path
    except (KeyError, TypeError, OSError, ValueError, RuntimeError):
        return None


def _pin_legacy_agents(repo: Path, cfg, runs: Path) -> None:
    for path in runs.glob("*/state.json"):
        if path.parent.is_symlink() or not RUN_ID.fullmatch(path.parent.name):
            continue
        state = load_state(path)
        if state.agent_override or state.provider != cfg.provider:
            continue
        manager = Orchestrator(repo, cfg, path.parent.name, state=state)
        manager._acquire_run_lock()
        try:
            state = load_state(path)
            if not state.agent_override and state.provider == cfg.provider:
                state.agent_override = cfg.run_agent_settings()
                save_state(path, state)
        finally:
            manager._release_run_lock()


def _lines(value, label, *, required=False):
    if (not isinstance(value, list) or (required and not value)
            or any(not isinstance(line, str) or not line.strip() or line.splitlines() != [line] for line in value)):
        raise ValueError(f"Enter {label}, one nonempty line at a time.")
    return [line.strip() for line in value]


def _ticket_revision(task):
    return sha256(json.dumps(task.to_dict(), sort_keys=True).encode("utf-8")).hexdigest()


def _editable_ticket(task):
    return task.status == TaskStatus.UNPLANNED and task.plan_path in (None, "—", "-")


def _roadmap_source(candidate, filename, references, task=None):
    incoming, fingerprints = candidate.source_values(filename), candidate.fingerprints(filename)
    if references or (task and "dependencies" in (task.roadmap_baseline or {})):
        incoming["dependencies"] = [ref["queued_task"] or f"Not queued: {ref['title']}" for ref in references]
        fingerprints["dependencies"] = source_fingerprint(incoming["dependencies"])
    return incoming, fingerprints


def _roadmap_changes(task, incoming, fingerprints):
    baseline = task.roadmap_baseline or {}
    changes = {}
    for field, from_roadmap in incoming.items():
        current = getattr(task, field)
        if field == "description":
            current = current or ""
        if fingerprints[field] != baseline.get(field) and current != from_roadmap:
            changes[field] = {
                "current": current,
                "incoming": from_roadmap,
                "local_edit": field != "source_label" and field in baseline and (
                    current is None or source_fingerprint(current) != baseline[field]
                ),
            }
    return changes


def _roadmap_row(candidate, filename, references, task=None, *, editable=False, titles=None):
    row = asdict(candidate)
    row["queued_task"] = task.task_id if task else None
    row["references"] = references
    if task:
        incoming, fingerprints = _roadmap_source(candidate, filename, references, task)
        changes = _roadmap_changes(task, incoming, fingerprints)
        if "dependencies" in changes:
            changes["dependencies"]["current_display"] = [(titles or {}).get(key, key) for key in task.dependencies]
            changes["dependencies"]["incoming_display"] = [
                ref["title"] if ref["queued_task"] else f"{ref['title']} (not queued)" for ref in references
            ]
        row.update(queued_title=task.title, changes=changes,
                   link_id=task.source_id != f"roadmap:{candidate.id}", revision=_ticket_revision(task) if editable else None)
    return row


class Workspace:
    def __init__(self, repo: Path | None, preferences: Path | None = None):
        self.repo = repo
        self.preferences = preferences
        self.lock = threading.Lock()
        self.job = None
        self.pick_folder = None
        self.roadmaps = {}
        self.issue_previews = {}

    def _inputs(self):
        repo = self.repo
        if repo is None:
            raise ValueError("Open a Git repository first.")
        cfg = read_config(repo)
        return repo, cfg, repo / cfg.manager_dir / "runs"

    def _latest_runs(self, runs):
        latest = {}
        for path in sorted(runs.glob("*/state.json"), reverse=True):
            if path.parent.is_symlink() or not RUN_ID.fullmatch(path.parent.name):
                continue
            state = load_state(path)
            for task_id in ([state.delegated_task] if state.delegated_task else state.tasks):
                latest.setdefault(task_id, (path.parent, state))
        return latest

    def _queue(self, repo, cfg, runs):
        backlog = repo / cfg.backlog_file
        tasks = parse_backlog(backlog, allow_empty=True) if backlog.exists() else {}
        latest = self._latest_runs(runs)
        reviews = {}
        activity = {}
        quiet = {}
        now = datetime.now(timezone.utc)
        rows = []
        for task_id in dict.fromkeys([*tasks, *latest]):
            saved = latest.get(task_id)
            directory, state = saved if saved else (None, None)
            task = state.tasks[task_id] if state else tasks[task_id]
            if directory and directory not in activity:
                activity[directory] = _run_active(directory / "manager.lock")
                reviews[directory] = {(item.get("task"), item.get("checkpoint")): item.get("outcome")
                                      for item in load_feedback(directory)}
                quiet[directory] = last_activity(directory)
            active = activity.get(directory, False)
            claim = state.human_takeover if state else None
            human = bool(claim and claim["task"] == task_id)
            publication = bool(state and state.delegated_task == task_id and state.draft_pr_ready
                               and (not state.draft_pr_url or state.draft_pr_update_pending))
            review = reviews.get(directory, {}).get((task_id, task.checkpoint_commit)) if task.checkpoint_commit else None
            complete = task.status.value == "COMPLETE"
            waiting_for = unfinished_prerequisites(state.tasks if state else tasks, task_id) if not complete else []
            category = (
                "attention" if human else "active" if active and not complete
                else "attention" if publication else "review" if complete and task.checkpoint_commit and review != "accepted"
                else "done" if complete
                else "attention" if saved or task.blocked
                else "waiting" if waiting_for else "queued"
            )
            rows.append({
                "id": task_id, "title": task.title, "status": task.status.value, "category": category,
                "dependencies": task.dependencies, "waiting_for": waiting_for, "in_backlog": task_id in tasks,
                "source_id": task.source_id, "source_url": task.source_url, "source_label": task.source_label,
                "edit_revision": _ticket_revision(task) if not saved and _editable_ticket(task) else None,
                "run_id": directory.name if directory else None, "active": active, "human": human,
                "delegated": bool(state and state.delegated_task == task_id),
                "blocked": task.blocked_reason,
                "plan_awaiting": task.plan_status == "awaiting" and task.blocked_kind == "plan_approval",
                "review": review,
                "provider": state.provider if state else cfg.provider,
                "model": (state.agent_override or {}).get("model") if state else cfg.model,
                "paused": bool(state and state.paused), "publication": publication,
                "checkpoint": task.checkpoint_commit, "next_action": task.next_action,
                "acceptance_criteria": task.acceptance_criteria, "owner": task.owner,
                "description": task.description,
                "worktree": task.worktree_path, "task_branch": task.branch_name,
                "can_takeover": bool(state and task.worktree_path and not task.completed_commit
                                     and task.status.value in {"READY", "IMPLEMENTING", "QA", "QA_FAIL", "QA_PASSED"}),
            })
        for row in rows:
            run_latest, per_task = quiet.get(runs / row["run_id"], (None, {})) if row["run_id"] else (None, {})
            row["nudge"] = nudge(row, run_latest, per_task.get(row["id"]), now,
                                 stall_minutes=cfg.stall_minutes, stale_hours=cfg.stale_after_hours)
        return rows, latest

    def snapshot(self, selected: str | None):
        if self.repo is None:
            demo = json.loads((ASSETS / "demo.json").read_text(encoding="utf-8"))
            rows = demo["rows"]
            demo["detail"] = next((row for row in rows if row["id"] == selected), rows[0])
            demo["native"] = self.pick_folder is not None
            return demo
        repo, cfg, runs = self._inputs()
        rows, latest = self._queue(repo, cfg, runs)
        row = next((row for row in rows if row["id"] == selected), None)
        row = row or next((item for category in ("attention", "review") for item in rows if item["category"] == category), None)
        row = row or (rows[0] if rows else None)
        detail = None
        if row:
            detail = {**row, "checks": [], "files": [], "acceptance": [], "events": []}
            if saved := latest.get(row["id"]):
                path, state = saved
                task = state.tasks[row["id"]]
                report = run_report(path)
                item = next(item for item in report["tasks"] if item["id"] == row["id"])
                evidence = item["evidence"]
                reviews = [review for review in report["feedback"] if review.get("task") == row["id"]]
                current_review = next((review for review in reversed(reviews)
                                       if review.get("checkpoint") == row["checkpoint"]), {})
                drift = (evidence_drift(repo, task, state.integration_branch, cfg)
                         if row["status"] == "COMPLETE" and not row["active"] else [])
                can_review = bool(not row["active"] and row["status"] == "COMPLETE" and row["checkpoint"]
                                  and evidence.get("checkpoint_commit") == row["checkpoint"] and not drift)
                plan = Path(task.plan_path) if task.plan_path else None
                if plan:
                    plan = (repo / plan).resolve()
                events = []
                event_file = path / "events.jsonl"
                if event_file.is_file():
                    for line in event_file.read_text(encoding="utf-8").splitlines():
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue  # The running manager can be mid-append.
                        if event.get("task_id") in (None, row["id"]):
                            events.append(event)
                detail.update({
                    "checks": evidence.get("harness_checks", []),
                    "files": evidence.get("changes", {}).get("files", []),
                    "revision_files": evidence.get("revision_changes", {}).get("files", []),
                    "revision_verification": evidence.get("revision"),
                    "review_revision": item["review_revision"],
                    "acceptance": evidence.get("acceptance", []), "events": events[-35:],
                    "summary": evidence.get("summary"), "risks": evidence.get("risks", []),
                    "evidence_commit": evidence.get("checkpoint_commit"),
                    "usage": item["usage"], "stop_reason": state.stop_reason,
                    "draft_url": state.draft_pr_url, "draft_error": state.draft_pr_error,
                    "draft_head": state.draft_pr_head,
                    "claim": state.human_takeover, "integration_branch": state.integration_branch,
                    "contract": item["contract"],
                    "questions": unanswered(item["contract"]),
                    "question_options": item["contract"].get("options", {}),
                    "evidence_drift": drift,
                    "project_memory": state.project_memory,
                    "decisions": [entry for entry in state.decisions if entry.get("task") == task.task_id],
                    "shared_decisions": [entry for entry in state.decisions if entry.get("task") != task.task_id],
                    "recalled_lessons": task.recalled_lessons,
                    "reviews": reviews[-12:], "current_review": current_review, "can_review": can_review,
                    "can_revise": bool(can_review and revision_available(state, task) and task.completed_commit
                                       and current_review.get("outcome") == "needs_changes"
                                       and current_review.get("note", "").strip()),
                    "plan": plan.read_text(encoding="utf-8")[:40000]
                    if plan and plan.is_file() and plan.is_relative_to(repo) else None,
                })
        branch = git(repo, "branch", "--show-current", check=False).stdout
        recent_job = None
        if self.job:
            process, log = self.job
            if process.poll() is not None:
                recent_job = {"code": process.returncode,
                              "message": log.read_text(encoding="utf-8", errors="replace")[-1500:]}
        ledger = ledger_summary(ticket_ledger(runs))
        return {"project": repo.name, "branch": branch, "path": str(repo), "rows": rows, "detail": detail,
                "ledger": {key: ledger[key] for key in ("accepted", "awaiting_review", "waiting_since",
                                                         "human_minutes_per_accepted_change")},
                "review_queue_limit": cfg.review_queue_limit, "demo": False, "recent_job": recent_job, "native": self.pick_folder is not None,
                "setup_required": not (repo / ".manager/config.json").is_file() or not cfg.verification_commands}

    def _roadmap_action(self, data, repo, cfg, runs):
        path = repo / cfg.backlog_file
        if data["action"] == "preview-roadmap":
            filename = data.get("filename")
            tickets = parse_roadmap(filename, data.get("markdown"))
            candidates = {ticket.id: ticket for ticket in tickets}
            existing = existing_tasks(path)
            sources = {task.source_id: task for task in existing.values() if task.source_id}
            titles = {key: task.title for key, task in existing.items()}
            latest = self._latest_runs(runs)
            rows = []
            for candidate in tickets:
                task = _roadmap_match(sources, candidate)
                references = _roadmap_references(candidate, candidates, sources)
                rows.append(_roadmap_row(candidate, filename, references, task, titles=titles, editable=bool(
                    task and _editable_ticket(task) and task.task_id not in latest
                )))
            extra, orphans, counts = preview_rows(filename, tickets, existing, repo_terms(repo))
            for row in rows:
                row.update(extra[row["id"]])
            located = locate_roadmap(repo, filename, data["markdown"]) if tickets else None
            needs_ids = sum(ticket.legacy_id is None for ticket in tickets)
            outcomes = {task: row["outcome"] for task, row in ticket_ledger(runs).items()}
            done = len(accepted_items(filename, tickets, existing, outcomes)) if located else 0
            preview = secrets.token_urlsafe(24)
            if tickets:
                if len(self.roadmaps) >= 8:
                    del self.roadmaps[next(iter(self.roadmaps))]
                self.roadmaps[preview] = (filename, candidates, data["markdown"], located)
            return {"preview": preview, "tickets": rows, "orphans": orphans, "counts": counts, "summary": summary_line(counts),
                    "write_ids": {"path": located.relative_to(repo).as_posix() if located else None, "missing": needs_ids},
                    "mark_done": done}

        preview = data.get("preview")
        saved_preview = self.roadmaps.get(preview) if isinstance(preview, str) else None
        if saved_preview is None:
            raise ValueError("This preview expired. Choose the roadmap file again.")
        filename, candidates, markdown, located = saved_preview
        if data["action"] in {"preview-roadmap-ids", "write-roadmap-ids"}:
            return self._roadmap_ids(data, repo, runs, path, filename, markdown, located, preview)
        if data["action"] == "suggest-roadmap-criteria":
            return {"suggestions": suggest_criteria(cfg, list(candidates.values()))}
        if data["action"] in {"preview-roadmap-done", "mark-roadmap-done"}:
            if located is None:
                raise ValueError(f"Harbor could not find {filename} in this repository with the same content. "
                                 "Run task-harbor roadmap PATH --mark-done instead.")
            outcomes = {task: row["outcome"] for task, row in ticket_ledger(runs).items()}
            plan = plan_mark_done(filename, markdown, accepted_items(filename, list(candidates.values()),
                                                                     existing_tasks(path), outcomes))
            if not plan.assigned:
                raise ValueError("No unchecked items in this roadmap have an accepted ticket.")
            relative = located.relative_to(repo).as_posix()
            if data["action"] == "preview-roadmap-done":
                return {"diff": plan.diff(markdown, relative), "count": len(plan.assigned), "path": relative}
            write_roadmap_file(located, markdown, plan.markdown)
            self.roadmaps.pop(preview, None)
            count = len(plan.assigned)
            return {"message": f"Marked {count} accepted {'item' if count == 1 else 'items'} done in {relative}.",
                    "markdown": plan.markdown, "filename": filename}
        if data["action"] == "update-roadmap-ticket":
            identity = data.get("id")
            if not isinstance(identity, str) or identity not in candidates:
                raise ValueError("Choose a ticket from the roadmap preview.")
            return self._update_roadmap_ticket(data, repo, cfg, runs, path, filename, candidates, candidates[identity])
        tasks = build_roadmap_tasks(filename, candidates, data.get("tickets"))
        results = queue_roadmap_tasks(repo, path, candidates, tasks)
        created = [task_id for task_id, added in results if added]
        skipped = len(results) - len(created)
        message = f"Added {len(created)} {'ticket' if len(created) == 1 else 'tickets'}."
        if skipped:
            message += f" {skipped} already queued."
        return {"task": created[0] if created else results[0][0], "message": message}

    def _roadmap_ids(self, data, repo, runs, path, filename, markdown, located, preview):
        if located is None:
            raise ValueError(f"Harbor could not find {filename} in this repository with the same content. "
                             "Add Harbor IDs by hand, or run task-harbor roadmap PATH --write-ids.")
        plan = plan_write_back(filename, markdown)
        if not plan.assigned:
            raise ValueError("Every item that can carry an ID already has one.")
        relative = located.relative_to(repo).as_posix()
        if data["action"] == "preview-roadmap-ids":
            return {"diff": plan.diff(markdown, relative), "count": len(plan.assigned), "skipped": len(plan.skipped),
                    "path": relative}
        write_roadmap_file(located, markdown, plan.markdown)
        self.roadmaps.pop(preview, None)
        latest = self._latest_runs(runs)
        linked = link_written_ids(repo, path, plan.assigned,
                                  lambda task: _editable_ticket(task) and task.task_id not in latest)
        count = len(plan.assigned)
        message = f"Added {count} Harbor {'ID' if count == 1 else 'IDs'} to {relative}."
        if linked:
            message += f" Linked {len(linked)} queued {'ticket' if len(linked) == 1 else 'tickets'}."
        return {"message": message, "markdown": plan.markdown, "filename": filename}

    def _update_roadmap_ticket(self, data, repo, cfg, runs, path, filename, candidates, candidate):
        decisions = data.get("decisions")
        if not isinstance(decisions, dict):
            raise ValueError("Choose which roadmap changes to apply or keep.")
        with backlog_lock(repo, "dispatch.lock"), backlog_lock(repo):
            tasks = existing_tasks(path)
            sources = {task.source_id: task for task in tasks.values() if task.source_id}
            task = _roadmap_match(sources, candidate)
            if task is None or not _editable_ticket(task) or task.task_id in self._latest_runs(runs):
                raise ValueError("Roadmap changes can only be applied before work starts.")
            if data.get("revision") != _ticket_revision(task):
                raise ValueError("This ticket changed. Preview the roadmap again before updating it.")
            references = _roadmap_references(candidate, candidates, sources)
            incoming, fingerprints = _roadmap_source(candidate, filename, references, task)
            changes = _roadmap_changes(task, incoming, fingerprints)
            if (decisions.keys() - changes.keys()
                    or any(choice not in ("roadmap", "ticket") for choice in decisions.values())):
                raise ValueError("Choose changes shown in the current roadmap preview.")
            source_id = f"roadmap:{candidate.id}"
            if not decisions and task.source_id == source_id:
                raise ValueError("Choose at least one change to apply or keep.")
            updates = {key: incoming[key] for key, choice in decisions.items() if choice == "roadmap"}
            if "acceptance_criteria" in updates:
                criteria = _lines(updates["acceptance_criteria"], "acceptance criteria", required=True)
                self._check_criteria_edit(repo, cfg, task, criteria)
            if "description" in updates:
                updates["description"] = updates["description"] or None
            if "dependencies" in updates and any(not ref["queued_task"] for ref in references):
                raise ValueError("Queue the missing prerequisites before applying this roadmap change.")
            baseline = {**(task.roadmap_baseline or {})}
            baseline.update({key: digest for key, digest in fingerprints.items() if key not in changes or key in decisions})
            updated = replace(task, **updates, source_id=source_id, roadmap_baseline=baseline)
            changed_dependencies = updated.dependencies != task.dependencies
            if changed_dependencies and (errors := dependency_errors({**tasks, task.task_id: updated})):
                raise ValueError("Invalid prerequisites.\n" + "\n".join(errors))
            write_task_intent(path, updated, update_roadmap=True, update_dependencies=changed_dependencies)
        titles = {key: item.title for key, item in tasks.items()}
        return {"ticket": _roadmap_row(candidate, filename, references, updated, editable=True, titles=titles),
                "message": "Roadmap review saved."}

    def _check_criteria_edit(self, repo, cfg, task, criteria):
        if criteria != task.acceptance_criteria:
            contract = load_contracts(repo, cfg.manager_dir).get(task.task_id, {})
            if contract.get("acceptance_checks"):
                raise ValueError("Update the acceptance criteria and their assigned checks together in the project files.")

    def _edit_ticket(self, data, repo, cfg, runs):
        path = repo / cfg.backlog_file
        task_id = data["task"]
        criteria = _lines(data.get("criteria"), "acceptance criteria", required=True)
        if not isinstance(task_id, str) or not isinstance(data.get("description"), str):
            raise ValueError("Select a ticket and enter its details as text.")
        with backlog_lock(repo, "dispatch.lock"), backlog_lock(repo):
            tasks = existing_tasks(path)
            task = tasks.get(task_id)
            if task is None or not _editable_ticket(task) or task_id in self._latest_runs(runs):
                raise ValueError("This ticket can only be edited before work starts.")
            if data.get("revision") != _ticket_revision(task):
                raise ValueError("This ticket changed. Close and reopen the editor to see its latest version.")
            title = _lines([data.get("title")], "a one-line title")[0]
            self._check_criteria_edit(repo, cfg, task, criteria)
            dependencies = task.dependencies
            if "dependencies" in data:
                selected = dict.fromkeys(_lines(data["dependencies"], "prerequisites"))
                dependencies = [dependency for dependency in dict.fromkeys([*dependencies, *selected])
                                if dependency in selected]
            updated = replace(task, title=title, acceptance_criteria=criteria,
                              description=data["description"].strip() or None, dependencies=dependencies)
            changed_dependencies = dependencies != task.dependencies
            if changed_dependencies and (errors := dependency_errors({**tasks, task_id: updated})):
                raise ValueError("Invalid prerequisites.\n" + "\n".join(errors))
            if updated != task:
                write_task_intent(path, updated, update_dependencies=changed_dependencies)
        return {"task": task_id, "message": "Ticket updated."}

    def _tracker_project(self, data):
        with self.lock:
            repo, _, _ = self._inputs()
            if data.get("project") != str(repo):
                raise ValueError("The open project changed. Open the form again for this project.")
        return repo

    def _browse_github_project(self, data):
        url, query, limit = data.get("url"), data.get("query", ""), data.get("limit", 50)
        if not isinstance(url, str) or len(url) > 2048:
            raise ValueError("Provide a valid GitHub Projects URL.")
        if not isinstance(query, str) or len(query) > 500 or any(ord(character) < 32 for character in query):
            raise ValueError("Enter a GitHub filter of up to 500 characters on one line.")
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Choose a board item limit between 1 and 200.")
        query = query.strip()
        repo = self._tracker_project(data)
        board = read_project_issues(repo, url, limit=limit, query=query)
        with self.lock:
            if self.repo != repo:
                raise ValueError("The open project changed. Open the board again.")
            cfg = read_config(repo)
            current = existing_tasks(repo / cfg.backlog_file)
            queued = {task.source_url.lower().rstrip("/"): task.task_id for task in current.values()
                      if task.source_url and (task.source_id or "").startswith("github:")}
            if "limit" not in data:
                try:
                    atomic_write_json(repo / cfg.manager_dir / "github-board.json", {"url": board["url"], "query": query})
                except OSError:
                    board["notice"] = "Board loaded. Harbor couldn't remember it for this project."
        for issue in board["issues"]:
            issue["queued_task"] = queued.get(issue["url"].lower().rstrip("/"))
        return board

    def _preview_tracker_issue(self, data):
        url = data.get("url")
        if not isinstance(url, str) or len(url) > 2048:
            raise ValueError("Provide a valid issue URL.")
        repo = self._tracker_project(data)
        issue = fetch_tracker_issue(repo, url)
        draft = issue_draft(issue)
        with self.lock:
            if self.repo != repo:
                raise ValueError("The open project changed. Open the form again for this project.")
            path = repo / read_config(repo).backlog_file
            existing = next((task for task in existing_tasks(path).values() if task.source_id == issue.source_id), None)
            if existing:
                return {"queued_task": existing.task_id, "title": existing.title, "source_url": issue.url}
            preview = secrets.token_urlsafe(24)
            if len(self.issue_previews) >= 24:
                del self.issue_previews[next(iter(self.issue_previews))]
            self.issue_previews[preview] = replace(issue, description="", acceptance="")
        return {"preview": preview, "source_url": issue.url, **draft}

    def _reviewed_issue_task(self, data):
        preview = data.get("preview")
        issue = self.issue_previews.get(preview) if isinstance(preview, str) else None
        if issue is None:
            raise ValueError("This preview expired. Fetch the issue again.")
        criteria = _lines(data.get("criteria"), "acceptance criteria", required=True)
        title = _lines([data.get("title")], "a one-line title")[0]
        description = data.get("description")
        if not isinstance(description, str):
            raise ValueError("Enter issue details as text.")
        return reviewed_issue_task(issue, criteria, title=title, description=description)

    def action(self, data):
        name = data.get("action")
        if name == "preview-tracker-issue":
            return self._preview_tracker_issue(data)
        if name == "browse-github-project":
            return self._browse_github_project(data)
        if name in {"open-project", "pick-project"}:
            if name == "pick-project":
                if self.pick_folder is None:
                    raise ValueError("Enter a repository folder to open it.")
                selected = self.pick_folder(self.repo or Path.home())
                if not selected:
                    return {"cancelled": True}
                value = selected[0]
            else:
                value = data["path"]
            path = Path(value).expanduser().resolve()
            _ensure_project(path)
            if self.repo != path:
                self.job = None
                self.roadmaps.clear()
                self.issue_previews.clear()
            self.repo = path
            if self.preferences:
                try:
                    atomic_write_json(self.preferences, {"project": str(path)})
                except OSError:
                    return {"message": f"Opened {path.name}. The app could not remember this project."}
            return {"message": f"Opened {path.name}"}
        repo, cfg, runs = self._inputs()
        if "project" in data and data["project"] != str(repo):
            raise ValueError("The open project changed. Open the form again for this project.")
        if name == "insights-usage":
            return {"usage": usage_stats(runs), "ledger": ledger_summary(ticket_ledger(runs)),
                    "review_queue_limit": cfg.review_queue_limit}
        if name == "insights-connections":
            return {"connections": connections(cfg), "provider": cfg.provider}
        if name == "last-github-board":
            try:
                saved = json.loads((repo / cfg.manager_dir / "github-board.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
            if isinstance(saved, dict) and all(isinstance(saved.get(key), str) for key in ("url", "query")):
                return {"url": saved["url"], "query": saved["query"]}
            return {}
        if name in {"preview-roadmap", "queue-roadmap", "update-roadmap-ticket", "preview-roadmap-ids", "write-roadmap-ids",
                    "suggest-roadmap-criteria", "preview-roadmap-done", "mark-roadmap-done"}:
            return self._roadmap_action(data, repo, cfg, runs)
        if name == "edit-ticket":
            return self._edit_ticket(data, repo, cfg, runs)
        if name == "queue-reviewed-issue":
            task, added = append_task(repo / cfg.backlog_file, self._reviewed_issue_task(data), repo=repo)
            return {"task": task, "message": f"{'Imported' if added else 'Already queued'} {task}."}
        if name == "queue-reviewed-issues":
            entries = data.get("issues")
            if data.get("project") != str(repo) or not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ISSUE_BATCH:
                raise ValueError("Select one to five reviewed issues from this project.")
            if any(not isinstance(entry, dict) for entry in entries):
                raise ValueError("Each selected issue must have a reviewed draft.")
            tasks = [self._reviewed_issue_task(entry) for entry in entries]
            if any(not task.source_id.startswith("github:") for task in tasks):
                raise ValueError("Batch intake supports GitHub issues.")
            results = append_tasks(repo / cfg.backlog_file, tasks, repo=repo)
            count = sum(added for _, added in results)
            skipped = len(tasks) - count
            message = f"Added {count} {'ticket' if count == 1 else 'tickets'}."
            if skipped:
                message += f" {skipped} already queued."
            return {"tasks": [task_id for task_id, _ in results], "message": message}
        if name == "project-memory":
            text = project_memory(repo, cfg.manager_dir)
            return {"text": text, "revision": memory_revision(text), "limit": MAX_MEMORY}
        if name == "save-memory":
            warnings = save_memory(repo, cfg.manager_dir, data["text"], data["revision"])
            return {"message": " ".join(["Project memory saved for future runs.", *warnings])}
        if name == "search-recall":
            return search_recall(repo, cfg.manager_dir, data["query"])
        if name == "open-recall-source":
            return read_recall_source(repo, cfg.manager_dir, data["source"])
        if name == "remember":
            source = data["source"]
            if (not isinstance(source, dict) or not isinstance(source.get("run"), str)
                    or not RUN_ID.fullmatch(source["run"]) or not runs.resolve().is_relative_to(repo.resolve())
                    or (runs / source["run"]).is_symlink()):
                raise ValueError("Choose a saved run.")
            manager = Orchestrator.resume(repo, cfg, source["run"])
            manager._acquire_run_lock()
            try:
                remember(repo, cfg.manager_dir, source, data["title"], data["text"],
                         approve_untrusted=data.get("approve_untrusted") is True)
            finally:
                manager._release_run_lock()
            return {"message": "Lesson saved for relevant future runs."}
        if name == "archive-lesson":
            archive_lesson(repo, cfg.manager_dir, data["id"])
            return {"message": "Lesson archived."}
        if name == "confirm-lesson":
            confirm_lesson(repo, cfg.manager_dir, data["id"])
            return {"message": "Lesson confirmed at the current commit. Future runs can recall it again."}
        if name == "draft-capture":
            return draft_from_notes(cfg, data["kind"], data["notes"])
        if name == "save-capture":
            return save_capture(repo, cfg, data["kind"], data["draft"])
        if name == "save-capture-draft":
            return save_draft(repo, cfg, data["kind"], data["draft"], data.get("repository", ""))
        if name == "saved-captures":
            return {"items": saved_captures(repo, cfg)}
        if name == "open-capture":
            return open_capture(repo, cfg, data["id"])
        if name == "preview-issue":
            return github_issue_preview(repo, data["repository"], data["draft"])
        if name == "publish-issue":
            return publish_github_issue(repo, cfg, data["repository"], data["draft"], data["confirmation"])
        if name == "settings":
            return {"provider": cfg.provider, "model": cfg.model,
                    "binaries": {"claude": cfg.claude_bin, "codex": cfg.codex_bin},
                    "verification_commands": cfg.verification_commands, "setup_commands": cfg.setup_commands,
                    "max_agent_calls": cfg.max_agent_calls, "revision": _settings_revision(repo),
                    "readiness": readiness(repo)}
        if name == "verification-profile":
            return asdict(project_recipe(repo, data["profile"]))
        if name == "save-settings":
            with backlog_lock(repo, "project-config.lock"):
                if data["revision"] != _settings_revision(repo):
                    raise ValueError("Project settings changed. Reopen settings before saving again.")
                cfg = read_config(repo)
                provider, model = data["provider"], data["model"].strip()
                check = _lines(data["checks"], "verification commands", required=True)
                setup_commands = _lines(data["setup_commands"], "setup commands")
                limit = data["max_agent_calls"]
                binary = data["agent_executable"].strip()
                if not binary:
                    raise ValueError("Enter an agent executable or its path.")
                changed_agent = provider != cfg.provider
                replace(cfg, provider=provider, model=model, max_agent_calls=limit,
                        effort="medium" if changed_agent else cfg.effort,
                        max_run_cost_usd=None if changed_agent else cfg.max_run_cost_usd,
                        max_call_cost_usd=None if changed_agent else cfg.max_call_cost_usd)
                if changed_agent or model != cfg.model:
                    _pin_legacy_agents(repo, cfg, runs)
                options = SimpleNamespace(provider=provider, model=model, check=check, max_agent_calls=limit,
                                          setup_command=setup_commands, agent_executable=binary, allow_unlimited=True)
                setup(repo, options, interactive=False, empty_backlog=True, emit=lambda _: None)
            return {"message": "Project settings saved."}
        if name in {"create-ticket", "import"}:
            criteria = _lines(data["criteria"], "acceptance criteria", required=True)
            if name == "import":
                task_id, added, _ = queue_issue(repo, data["url"], criteria)
                return {"task": task_id, "message": f"{'Imported' if added else 'Already queued'} {task_id}."}
            path = repo / cfg.backlog_file
            task = new_task(next_task_id(path), data["title"], criteria)
            task.dependencies = list(dict.fromkeys(_lines(data.get("dependencies", []), "prerequisites")))
            task_id, _ = append_task(path, task, repo=repo)
            return {"task": task_id, "message": f"Created {task_id}."}
        if name in {"preview", "delegate"}:
            task = data["task"]
            base = data.get("base") or None
            brief = delegation_brief(repo, task, base)
            if name == "preview":
                return {"brief": brief.text, "confirmation": brief.confirmation}
            if brief.confirmation != data["confirmation"]:
                raise ValueError("The ticket or configuration changed. Review the new brief.")
            args = ["--task", task, "--confirmation", brief.confirmation]
            if base:
                args += ["--draft-pr", base]
            return self._launch(repo, runs, delegation=args)
        if name not in {"stop", "resume", "takeover", "handback", "switch-agent", "open-worktree", "answer", "feedback", "revise",
                        "approve-plan"}:
            raise ValueError("Unknown workspace action.")
        run_id = data["run"]
        if not RUN_ID.fullmatch(run_id) or not (runs / run_id / "state.json").is_file():
            raise ValueError("Select a saved run.")
        if name == "open-worktree":
            state = load_state(runs / run_id / "state.json")
            task = state.tasks.get(data["task"])
            if task is None or not task.worktree_path:
                raise ValueError("This ticket has no saved worktree.")
            path = Path(task.worktree_path).resolve()
            root = (repo.parent / f".{repo.name}-opus-worktrees" / run_id).resolve()
            if not path.is_dir() or not path.is_relative_to(root):
                raise ValueError("The saved worktree is unavailable.")
            if os.name == "nt":
                os.startfile(path)
            else:
                launcher = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([launcher, str(path)], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"message": "Opened the task worktree."}
        args = [name, "--run-id", run_id]
        if name in {"takeover", "handback", "answer", "feedback", "revise", "approve-plan"}:
            args += ["--task", data["task"]]
        if name == "approve-plan":
            args += [f'--note={data.get("note", "")}'] + (["--changes"] if data.get("changes") else [])
            self._command(repo, args)
            try:
                return self._launch(repo, runs, run_id)
            except (OSError, ValueError) as exc:
                return {"message": f"Saved. Resume the run from the ticket to continue. {exc}"}
        if name == "answer":
            args += [f'--question={data["question"]}', f'--text={data["text"]}',
                     f'--expected-question={data["expected_question"]}']
        if name == "feedback":
            args += [f'--expected-checkpoint={data["checkpoint"]}', f'--outcome={data["outcome"]}',
                     f'--minutes={data["minutes"]}', f'--note={data.get("note", "")}']
        if name == "switch-agent":
            args += ["--provider", data["provider"], "--model", data["model"]]
        if name == "resume":
            return self._launch(repo, runs, run_id)
        if name == "revise":
            self._require_launch_available(runs, run_id)
            self._command(repo, [*args, "--checkpoint", data["checkpoint"], "--review-time", data["review_time"]])
            try:
                return self._launch(repo, runs, run_id)
            except (OSError, ValueError) as exc:
                return {"message": f"Revision prepared. Resume it from the ticket. {exc}"}
        return self._command(repo, args)

    def _require_launch_available(self, runs, run_id):
        if self.job and self.job[0].poll() is None:
            raise ValueError("A run launched from this workspace is already in progress.")
        if run_id and _run_active(runs / run_id / "manager.lock"):
            raise ValueError("This run is already in progress.")

    def _launch(self, repo, runs, run_id=None, *, delegation=None):
        self._require_launch_available(runs, run_id)
        self.job = launch_run(repo, runs, run_id, delegation=delegation)
        return {"message": "Run started. Activity will update here."}

    def _command(self, repo, args):
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        result = subprocess.run([*cli_command(repo), *args], cwd=repo, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=45, **options)
        if result.returncode:
            raise ValueError((result.stderr or result.stdout or "Action failed.").strip())
        return {"message": result.stdout.strip() or "Saved."}


class WorkspaceHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj):
        self._reply(status, json.dumps(obj).encode("utf-8"), "application/json")

    def _local(self) -> bool:
        return self.headers.get("Host") == self.server.host and self.headers.get("Sec-Fetch-Site") != "cross-site"

    def _authorized(self) -> bool:
        supplied = self.headers.get("X-Harbor-Token", "")
        return supplied.isascii() and hmac.compare_digest(supplied, self.server.token)

    def do_GET(self):
        if not self._local():
            return self._json(403, {"error": "This workspace is local to this window."})
        url = urlsplit(self.path)
        if url.path in FILES:
            filename, mime = FILES[url.path]
            content = (ASSETS / filename).read_bytes()
            if filename == "index.html":
                content = content.replace(b"__HARBOR_TOKEN__", self.server.token.encode("ascii"))
            return self._reply(200, content, mime)
        if url.path != "/api/workspace":
            return self._json(404, {"error": "Not found."})
        if not self._authorized():
            return self._json(403, {"error": "Reopen the workspace window to reconnect."})
        try:
            selected = parse_qs(url.query).get("task", [None])[0]
            with self.server.workspace.lock:
                data = self.server.workspace.snapshot(selected)
            self._json(200, data)
        except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
            self._json(400, {"error": str(exc)})

    def do_POST(self):
        if not self._local() or not self._authorized() or self.headers.get("Origin") != self.server.url:
            return self._json(403, {"error": "Reopen the workspace window to reconnect."})
        if self.path not in {"/api/action", "/api/issue-batch"} or self.headers.get_content_type() != "application/json":
            return self._json(400, {"error": "Invalid workspace action request."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            maximum = 512 if self.path == "/api/issue-batch" else 96
            if not 0 < size <= maximum * 1024:
                raise ValueError("The workspace request is empty or too large.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Expected a workspace action.")
            if (self.path == "/api/issue-batch") != (data.get("action") == "queue-reviewed-issues"):
                raise ValueError("Invalid workspace action request.")
            workspace = self.server.workspace
            if data.get("action") in {"preview-tracker-issue", "browse-github-project"}:
                # A slow tracker must not block other workspace actions or polling.
                response = workspace.action(data)
            else:
                with workspace.lock:
                    response = workspace.action(data)
            self._json(200, response)
        except (ValueError, OSError, RuntimeError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            self._json(400, {"error": str(exc)})


class WorkspaceServer(ThreadingHTTPServer):
    def __init__(self, repo: Path | None, port: int = 0, *, preferences: Path | None = None):
        super().__init__(("127.0.0.1", port), WorkspaceHandler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = f"http://{self.host}"
        self.token = secrets.token_urlsafe(32)
        self.workspace = Workspace(repo, preferences)


def open_workspace(repo: Path | None, *, browser: bool = False, auto_open: bool = True, port: int = 0,
                   preferences: Path | None = None) -> int:
    if repo is not None:
        _ensure_project(repo)
    if not browser:
        try:
            import webview
        except ImportError:
            # The native window is optional; the same workspace runs in the default browser.
            print('Opening the workspace in your browser. For a native window, install the desktop extra: '
                  'python -m pip install "task-harbor[desktop]"', flush=True)
            browser = True
    with WorkspaceServer(repo, port, preferences=preferences) as server:
        if browser:
            print(server.url, flush=True)
            if auto_open:
                webbrowser.open(server.url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        else:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                window = webview.create_window("Task Harbor", server.url, width=1440, height=940, min_size=(760, 560))
                server.workspace.pick_folder = lambda directory: window.create_file_dialog(
                    webview.FileDialog.FOLDER, directory=str(directory),
                )
                webview.start(gui="edgechromium" if os.name == "nt" else "qt" if sys.platform == "linux" else None)
            finally:
                server.shutdown()
                thread.join()
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--harbor-cli"]:
        # Windowed Windows executables can have no Python stdout/stderr.
        if sys.stdout is None:
            sys.stdout = open(1, "w", encoding="utf-8", closefd=False, errors="replace")
        if sys.stderr is None:
            sys.stderr = open(2, "w", encoding="utf-8", closefd=False, errors="replace")
        from .cli import main as cli_main
        return cli_main(args[1:])
    parser = argparse.ArgumentParser(description="Open the Task Harbor desktop workspace")
    parser.add_argument("--repo", type=Path)
    parsed = parser.parse_args(args)
    preferences = _desktop_preferences()
    return open_workspace(parsed.repo.resolve() if parsed.repo else _last_project(preferences), preferences=preferences)


def nudges_command(repo: Path, args) -> int:
    """Print stalled agents and tickets that have waited on a person longer than configured."""
    workspace = Workspace(repo)
    rows, _ = workspace._queue(*workspace._inputs())
    found = [{"task": row["id"], "title": row["title"], "run_id": row["run_id"], **row["nudge"]}
             for row in rows if row.get("nudge")]
    if args.json:
        print(json.dumps({"nudges": found}, indent=2))
        return 0
    if not found:
        print("Nothing has stalled or waited too long.")
        return 0
    for item in sorted(found, key=lambda entry: -entry["minutes"]):
        print(f"{item['task']}  {item['title']}\n  {item['text']}" + (f"\n  Run: {item['run_id']}" if item["run_id"] else ""))
    return 0
