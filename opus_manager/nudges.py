"""Nudges for work that has gone quiet: a stalled agent, or a ticket that has waited on a person too long."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def _parse(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def last_activity(run_dir: Path) -> tuple[datetime | None, dict[str, datetime]]:
    """The run's latest event time, and the latest event time per task."""
    events = run_dir / "events.jsonl"
    latest, per_task = None, {}
    if not events.is_file():
        return latest, per_task
    for line in events.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue  # A running manager can be mid-append.
        moment = _parse(event.get("time")) if isinstance(event, dict) else None
        if moment is None:
            continue
        latest = max(latest, moment) if latest else moment
        task = event.get("task_id") or event.get("task")
        if isinstance(task, str):
            per_task[task] = max(per_task.get(task, moment), moment)
    return latest, per_task


def span(minutes: float) -> str:
    minutes = int(minutes)
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    if hours < 48:
        rest = minutes % 60
        return f"{hours} h" + (f" {rest} min" if rest and hours < 6 else "")
    return f"{hours // 24} days"


def nudge(row: dict, run_latest: datetime | None, task_latest: datetime | None, now: datetime,
          *, stall_minutes: int | None, stale_hours: float | None) -> dict | None:
    """One nudge for a queue row, or None. ``kind`` is ``stalled`` (agent) or ``waiting`` (a person)."""
    if row.get("active"):
        if stall_minutes is None or run_latest is None:
            return None
        idle = (now - run_latest).total_seconds() / 60
        if idle < stall_minutes:
            return None
        return {"kind": "stalled", "minutes": int(idle),
                "text": f"No progress for {span(idle)}. The agent may be stuck: check its log, or stop and resume the run."}
    if stale_hours is None or row.get("category") not in {"attention", "review"}:
        return None
    since = task_latest or run_latest
    if since is None:
        return None
    idle = (now - since).total_seconds() / 60
    if idle < stale_hours * 60:
        return None
    if row.get("human"):
        text = f"You took this over {span(idle)} ago. Hand it back or publish it so the work does not go stale."
    elif row.get("category") == "review":
        text = f"Waiting for your review for {span(idle)}. Review it, or reject it so the queue keeps moving."
    else:
        text = f"Waiting on you for {span(idle)}."
    return {"kind": "waiting", "minutes": int(idle), "text": text}
