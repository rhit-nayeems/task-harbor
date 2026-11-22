"""Poll a tracker for newly labeled issues: event-driven intake without a webhook relay.

``task-harbor watch --label harbor`` queues each new labeled issue that lists acceptance criteria. With
``--delegate`` it also runs every newly queued ticket that the readiness lint calls Ready, one at a time, through
the same path as ``task-harbor delegate``. Failures back off; nothing is posted back to the tracker.
"""
from __future__ import annotations

import os
import time
from argparse import Namespace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .backlog import parse_backlog
from .offline import read_config
from .roadmap_intake import READY, assess_task
from .state import atomic_write_json

MIN_INTERVAL = 60
MAX_BACKOFF = 3600


def status_path(repo: Path) -> Path:
    return repo / read_config(repo).manager_dir / "watch.json"


def read_status(repo: Path) -> dict | None:
    import json
    try:
        return json.loads(status_path(repo).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def poll(repo: Path, label: str, tracker: str, limit: int) -> list[str]:
    from .tracker_issues import import_labeled_issues
    queued: list[str] = []
    import_labeled_issues(repo, label, limit=limit, tracker=tracker, collect=queued)
    return queued


def run_ready(repo: Path, task_ids: list[str], delegator: Callable | None = None) -> list[str]:
    """Delegate the Ready tickets among ``task_ids``; return the ones that started."""
    from .delegation import delegate
    delegator = delegator or delegate
    cfg = read_config(repo)
    tasks = parse_backlog(repo / cfg.backlog_file, allow_empty=True)
    started = []
    for task_id in task_ids:
        task = tasks.get(task_id)
        if task is None:
            continue
        readiness = assess_task(task)
        if readiness.status != READY:
            print(f"Not delegating {task_id}: {readiness.reason or readiness.status}. It stays queued for you.")
            continue
        print(f"Delegating {task_id}: {task.title}", flush=True)
        try:
            delegator(repo, Namespace(task=task_id, preview=False, draft_pr=None, remote="origin", confirmation=None))
            started.append(task_id)
        except Exception as exc:  # One bad ticket must not stop the watcher.
            print(f"Could not delegate {task_id}: {exc}")
    return started


def watch(repo: Path, label: str, *, tracker: str = "github", interval: int = 300, limit: int = 50,
          once: bool = False, delegate_new: bool = False, max_polls: int | None = None,
          sleep: Callable[[float], None] = time.sleep, poller: Callable = poll, delegator: Callable | None = None) -> int:
    if interval < MIN_INTERVAL:
        raise ValueError(f"Use an --interval of at least {MIN_INTERVAL} seconds.")
    status = {"label": label, "tracker": tracker, "interval": interval, "delegate": delegate_new, "pid": os.getpid(),
              "started_at": _now(), "last_poll": None, "last_error": None, "queued": 0, "delegated": 0}
    path = status_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    failures = polls = 0
    print(f"Watching {'GitHub' if tracker == 'github' else 'Linear'} issues labeled '{label}' every {interval} s."
          + ("" if once else " Press Ctrl+C to stop."), flush=True)
    try:
        while True:
            polls += 1
            try:
                queued = poller(repo, label, tracker, limit)
                failures = 0
                status.update(last_poll=_now(), last_error=None, queued=status["queued"] + len(queued))
                if queued and delegate_new:
                    atomic_write_json(path, status)
                    status["delegated"] += len(run_ready(repo, queued, delegator))
            except Exception as exc:  # Network and sign-in failures are expected; keep polling.
                failures += 1
                status.update(last_poll=_now(), last_error=str(exc))
                print(f"Poll failed: {exc}", flush=True)
            atomic_write_json(path, status)
            if once or (max_polls is not None and polls >= max_polls):
                return 0 if status["last_error"] is None else 2
            wait = min(interval * 2 ** failures, MAX_BACKOFF) if failures else interval
            sleep(wait)
    except KeyboardInterrupt:
        print("Stopped watching.")
        return 0
    finally:
        status["stopped_at"] = _now()
        atomic_write_json(path, status)
