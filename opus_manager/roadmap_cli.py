"""`task-harbor roadmap` and `task-harbor lint`: the roadmap intake flow without the desktop app."""
from __future__ import annotations

import sys
from pathlib import Path

from .models import TaskStatus
from .offline import read_config
from .onboarding import existing_tasks
from .roadmap import MAX_FILE_BYTES, RoadmapTicket, parse_roadmap, stable_roadmap_id
from .ledger import ticket_ledger
from .roadmap_intake import (HUMAN_ONLY, NEEDS_DETAIL, READY, accepted_items, assess_task, build_roadmap_tasks,
                             link_written_ids, plan_mark_done, plan_write_back, preview_rows, queue_roadmap_tasks,
                             repo_terms, roadmap_match, suggest_criteria, summary_line, write_roadmap_file)
from .state import load_state

CHIPS = {READY: "Ready", NEEDS_DETAIL: "Needs detail", HUMAN_ONLY: "Human-only"}
FITS = {"first": "delegate first", "good": "good fit", "close": "review closely"}


def started_tasks(runs: Path) -> set[str]:
    started = set()
    for path in runs.glob("*/state.json"):
        if path.parent.is_symlink():
            continue
        try:
            state = load_state(path)
        except (OSError, ValueError):
            continue
        started.update([state.delegated_task] if state.delegated_task else state.tasks)
    return started


def _confirm(prompt: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        raise ValueError("Pass --yes to confirm when not running interactively.")
    return input(f"{prompt} [y/N] ").strip().casefold() in {"y", "yes"}


def queue_selection(tickets: list[RoadmapTicket], picked: list[str]) -> tuple[list[str], list[str]]:
    """Add prerequisites that can be queued; drop items whose prerequisites cannot."""
    by_id = {ticket.id: ticket for ticket in tickets}
    chosen, dropped = list(dict.fromkeys(picked)), []
    changed = True
    while changed:
        changed = False
        for identity in list(chosen):
            for name in by_id[identity].requires:
                needed = by_id.get(stable_roadmap_id(name))
                if needed is None or needed.id in chosen:
                    continue
                if needed.criteria:
                    chosen.append(needed.id)
                else:
                    chosen.remove(identity)
                    dropped.append(by_id[identity].title)
                changed = True
                break
            if changed:
                break
    return chosen, dropped


def _report(name, tickets, existing, extra, orphans, counts):
    sources = {task.source_id: task for task in existing.values() if task.source_id}
    # Plain ASCII separators: Windows consoles may not use UTF-8.
    print(f"{name}: {summary_line(counts).replace(' · ', ', ')}")
    for ticket in tickets:
        info = extra[ticket.id]
        queued = roadmap_match(sources, ticket)
        readiness = info["readiness"]
        chip = f"Queued {queued.task_id}" if queued else CHIPS[readiness["status"]]
        print(f"  {chip:<14} {readiness['size']}  {readiness['kind']:<12} {ticket.title}  ({ticket.section or 'top'}, line {ticket.line})")
        if not queued and readiness["status"] == READY:
            print(f"  {'':<14}    {FITS[readiness['fit']]}")
        if not queued and readiness["question"] and readiness["status"] != READY:
            print(f"  {'':<14}    -> {readiness['question']}")
        if info["possible_duplicate"]:
            match = info["possible_duplicate"]
            print(f"  {'':<14}    Possible duplicate of {match['task_id']}: {match['title']}")
    if orphans:
        print("No longer in this roadmap (kept, not deleted):")
        for row in orphans:
            print(f"  {row['task_id']}  {row['title']}  [{row['status']}]")


def roadmap_command(repo: Path, args) -> int:
    cfg = read_config(repo)
    path = Path(args.file).expanduser()
    path = (path if path.is_absolute() else Path.cwd() / path).resolve()
    if not path.is_file():
        raise ValueError(f"Roadmap file not found: {path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Choose a Markdown file up to 40 KB.")
    markdown = path.read_bytes().decode("utf-8")
    backlog = repo / cfg.backlog_file
    terms = repo_terms(repo)
    tickets = parse_roadmap(path.name, markdown)
    existing = existing_tasks(backlog)
    extra, orphans, counts = preview_rows(path.name, tickets, existing, terms)
    _report(path.name, tickets, existing, extra, orphans, counts)

    if args.suggest:
        suggestions = suggest_criteria(cfg, tickets)
        if not suggestions:
            print("No items without acceptance criteria." if all(t.criteria for t in tickets)
                  else "The agent returned no usable suggestions.")
        for ticket in tickets:
            for line in suggestions.get(ticket.id, []):
                print(f"  suggested for {ticket.title}: {line}")
        if suggestions:
            print("Suggestions are not queued. Copy the ones you agree with under 'Acceptance criteria' in the roadmap,"
                  " or accept them in the workspace.")

    if args.mark_done:
        outcomes = {task: row["outcome"] for task, row in ticket_ledger(repo / cfg.manager_dir / "runs").items()}
        plan = plan_mark_done(path.name, markdown, accepted_items(path.name, tickets, existing, outcomes))
        if not plan.assigned:
            print("No unchecked items with an accepted ticket.")
        else:
            name = path.relative_to(repo).as_posix() if path.is_relative_to(repo) else path.name
            print(plan.diff(markdown, name), end="")
            if _confirm(f"Mark {len(plan.assigned)} accepted items done in {path.name}?", args.yes):
                write_roadmap_file(path, markdown, plan.markdown)
                print(f"Marked {len(plan.assigned)} items done.")
                markdown = plan.markdown

    if args.write_ids:
        plan = plan_write_back(path.name, markdown)
        if not plan.assigned:
            print("Every item that can carry a Harbor ID already has one.")
        else:
            name = path.relative_to(repo).as_posix() if path.is_relative_to(repo) else path.name
            print(plan.diff(markdown, name), end="")
            if plan.skipped:
                print(f"Table rows keep title-based matching: {len(plan.skipped)} skipped.")
            if _confirm(f"Add {len(plan.assigned)} Harbor IDs to {path.name}?", args.yes):
                write_roadmap_file(path, markdown, plan.markdown)
                started = started_tasks(repo / cfg.manager_dir / "runs")
                linked = link_written_ids(repo, backlog, plan.assigned, lambda task: (
                    task.status == TaskStatus.UNPLANNED and task.plan_path in (None, "—", "-")
                    and task.task_id not in started))
                print(f"Added {len(plan.assigned)} Harbor IDs. Linked {len(linked)} queued tickets.")
                markdown = plan.markdown
                tickets = parse_roadmap(path.name, markdown)
                existing = existing_tasks(backlog)
                extra, _, _ = preview_rows(path.name, tickets, existing, terms)

    if args.queue_ready:
        sources = {task.source_id: task for task in existing.values() if task.source_id}
        picked = [ticket.id for ticket in tickets if not roadmap_match(sources, ticket)
                  and extra[ticket.id]["readiness"]["status"] == READY and not extra[ticket.id]["possible_duplicate"]]
        chosen, dropped = queue_selection(tickets, picked)
        for title in dropped:
            print(f"Skipped {title}: a prerequisite has no acceptance criteria.")
        if not chosen:
            print("No ready tickets to queue. Add acceptance criteria, or review them in the desktop workspace.")
            return 0
        candidates = {ticket.id: ticket for ticket in tickets}
        edits = [{"id": identity, "title": candidates[identity].title, "criteria": candidates[identity].criteria,
                  "description": "\n".join(candidates[identity].details)} for identity in chosen]
        if not _confirm(f"Queue {len(edits)} tickets into {cfg.backlog_file}?", args.yes):
            return 0
        results = queue_roadmap_tasks(repo, backlog, candidates, build_roadmap_tasks(path.name, candidates, edits))
        created = [task_id for task_id, added in results if added]
        print(f"Queued {len(created)} tickets: {', '.join(created) or 'none'}.")
    return 0


def lint_command(repo: Path, args) -> int:
    cfg = read_config(repo)
    tasks = existing_tasks(repo / cfg.backlog_file)
    pending = [task for task in tasks.values() if task.status == TaskStatus.UNPLANNED]
    if not pending:
        print("No unplanned tickets to check.")
        return 0
    terms = repo_terms(repo)
    results = [(task, assess_task(task, terms)) for task in pending]
    counts = {status: sum(result.status == status for _, result in results) for status in CHIPS}
    print(", ".join(f"{counts[status]} {CHIPS[status].lower()}" for status in CHIPS))
    for task, result in results:
        print(f"  {CHIPS[result.status]:<13} {result.size}  {result.kind:<12} {FITS[result.fit]:<15} {task.task_id}  {task.title}")
        if result.question:
            print(f"  {'':<13}    -> {result.question}")
    return 1 if args.strict and counts[READY] != len(results) else 0
