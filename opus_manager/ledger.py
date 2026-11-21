"""Effort per accepted change across every run in a repository, with no model calls.

The measure that matters is human minutes and model spend per change a reviewer
accepted, counting abandoned and rejected attempts too. Model output volume alone
does not show whether delegation saves time.
"""
from __future__ import annotations

import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

from .reporting import load_feedback
from .state import load_state

OUTCOMES = ("accepted", "needs_changes", "rejected", "abandoned")


def _runs(runs: Path):
    for path in sorted(runs.glob("*/state.json")):
        if path.parent.is_symlink():
            continue
        try:
            state = load_state(path)
        except (OSError, ValueError, TypeError, KeyError):
            continue
        usage_file = path.parent / "usage.json"
        try:
            usage = json.loads(usage_file.read_text(encoding="utf-8")) if usage_file.exists() else {"calls": []}
        except (OSError, ValueError):
            usage = {"calls": []}
        yield path.parent, state, usage.get("calls", []), load_feedback(path.parent)


def _completion_times(run_dir: Path) -> dict[str, str]:
    """Latest TASK_COMPLETE time per task, from the run's event log."""
    times = {}
    events = run_dir / "events.jsonl"
    if not events.is_file():
        return times
    for line in events.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue  # A running manager can be mid-append.
        if event.get("kind") == "TASK_COMPLETE" and event.get("task_id"):
            times[event["task_id"]] = event.get("time", "")
    return times


def ticket_ledger(runs: Path, current=None) -> dict[str, dict]:
    """One row per task ID. ``current`` replaces a run's saved state with an in-memory one."""
    rows: dict[str, dict] = {}
    for run_dir, state, calls, feedback in _runs(runs):
        if current is not None and state.run_id == current.run_id:
            state = current
        completed_at = _completion_times(run_dir)
        for task in state.tasks.values():
            row = rows.setdefault(task.task_id, {
                "task": task.task_id, "title": task.title, "runs": 0, "agent_calls": 0, "reported_cost_usd": 0.0,
                "calls_without_cost": 0, "human_minutes": 0.0, "minutes_incomplete": False, "reviews": 0,
                "outcome": None, "outcome_time": "", "status": None, "checkpoint": None, "awaiting_review": False,
                "last_run": None, "completed_at": None,
            })
            row["runs"] += 1
            task_calls = [c for c in calls if c.get("task") == task.task_id]
            row["agent_calls"] += len(task_calls)
            known = [c["cost_usd"] for c in task_calls if c.get("cost_usd") is not None]
            row["reported_cost_usd"] += sum(known)
            row["calls_without_cost"] += len(task_calls) - len(known)
            reviews = [f for f in feedback if f.get("task") == task.task_id]
            row["reviews"] += len(reviews)
            for review in reviews:
                minutes = review.get("active_engineer_minutes")
                if minutes is None:
                    row["minutes_incomplete"] = True
                    minutes = review.get("active_review_minutes") or 0
                row["human_minutes"] += minutes
                if review.get("time", "") >= row["outcome_time"]:
                    row["outcome"], row["outcome_time"] = review.get("outcome"), review.get("time", "")
            if row["last_run"] is None or state.run_id >= row["last_run"]:
                row["last_run"], row["status"], row["checkpoint"] = state.run_id, task.status.value, task.checkpoint_commit
                reviewed = any(f.get("checkpoint") == task.checkpoint_commit for f in reviews)
                row["awaiting_review"] = bool(task.status.value == "COMPLETE" and task.checkpoint_commit and not reviewed)
                row["completed_at"] = completed_at.get(task.task_id)
    return rows


def awaiting_review(runs: Path, current=None) -> list[str]:
    return sorted(task for task, row in ticket_ledger(runs, current).items() if row["awaiting_review"])


def _median(values):
    return statistics.median(values) if values else None


def summary(rows: dict[str, dict]) -> dict:
    accepted = [row for row in rows.values() if row["outcome"] == "accepted"]
    attempted = [row for row in rows.values() if row["agent_calls"] or row["reviews"]]
    unknown_cost = any(row["calls_without_cost"] for row in attempted)
    total_minutes = sum(row["human_minutes"] for row in attempted)
    total_calls = sum(row["agent_calls"] for row in attempted)
    total_cost = sum(row["reported_cost_usd"] for row in attempted)
    count = len(accepted)
    return {
        "accepted": count,
        "outcomes": {outcome: sum(row["outcome"] == outcome for row in rows.values()) for outcome in OUTCOMES},
        "awaiting_review": sorted(row["task"] for row in rows.values() if row["awaiting_review"]),
        # Oldest first: a change that waits for review is the cost this tool exists to cut.
        "waiting_since": dict(sorted(((row["task"], row["completed_at"]) for row in rows.values()
                                      if row["awaiting_review"] and row["completed_at"]), key=lambda item: item[1])),
        "attempted": len(attempted),
        # Totals include attempts that were never accepted, then divide by accepted changes.
        "human_minutes_per_accepted_change": total_minutes / count if count else None,
        "agent_calls_per_accepted_change": total_calls / count if count else None,
        "reported_cost_per_accepted_change_usd": None if unknown_cost or not count else total_cost / count,
        "median_human_minutes_accepted": _median([row["human_minutes"] for row in accepted]),
        "minutes_incomplete": any(row["minutes_incomplete"] for row in attempted),
        "cost_unknown": unknown_cost,
        "total_human_minutes": total_minutes, "total_agent_calls": total_calls, "total_reported_cost_usd": total_cost,
    }


def _age(now, since: str) -> str:
    try:
        hours = (now - datetime.fromisoformat(since)).total_seconds() / 3600
    except (TypeError, ValueError):
        return "for an unknown time"
    return f"{hours:.0f} h" if hours < 48 else f"{hours / 24:.0f} days"


def _number(value, unit=""):
    return "unknown" if value is None else f"{value:.1f}{unit}" if isinstance(value, float) else f"{value}{unit}"


def ledger_command(repo: Path, args) -> int:
    from .offline import read_config
    cfg = read_config(repo)
    from .insights import usage_lines, usage_stats
    rows = ticket_ledger(repo / cfg.manager_dir / "runs")
    result = summary(rows)
    usage = usage_stats(repo / cfg.manager_dir / "runs")
    if args.json:
        print(json.dumps({"summary": result, "usage": usage, "tickets": list(rows.values())}, indent=2))
        return 0
    print(f"{result['accepted']} accepted of {result['attempted']} attempted tickets")
    print(f"Per accepted change, including attempts that were not accepted:")
    print(f"  human minutes {_number(result['human_minutes_per_accepted_change'])}"
          + (" (some feedback lacks supervision or repair minutes)" if result["minutes_incomplete"] else ""))
    print(f"  agent calls   {_number(result['agent_calls_per_accepted_change'])}")
    cost = result["reported_cost_per_accepted_change_usd"]
    print("  reported cost " + ("unknown (a provider did not report cost)" if result["cost_unknown"]
                               else _number(cost) if cost is None else f"${cost:.2f}"))
    if result["awaiting_review"]:
        print("Awaiting review: " + ", ".join(result["awaiting_review"]))
        now = datetime.now(timezone.utc)
        for task, since in result["waiting_since"].items():
            print(f"  {task} waiting {_age(now, since)}")
    for row in sorted(rows.values(), key=lambda item: item["task"]):
        print(f"  {row['task']:<12} {(row['outcome'] or row['status'] or '').lower():<14} "
              f"{row['agent_calls']:>3} calls  {row['human_minutes']:>6.1f} min  {row['title']}")
    print("\n".join(usage_lines(usage)))
    return 0
