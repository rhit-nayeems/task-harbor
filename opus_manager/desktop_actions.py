"""Launch existing CLI commands without a shell or a second terminal."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def cli_command(repo: Path) -> list[str]:
    entry = ["--harbor-cli"] if getattr(sys, "frozen", False) else ["-m", "task_harbor"]
    return [sys.executable, *entry, "--repo", str(repo)]


def launch_run(repo: Path, runs: Path, run_id: str | None = None, *, delegation: list[str] | None = None):
    command = cli_command(repo)
    if delegation is not None:
        command += ["delegate", *delegation]
    else:
        command += ["resume", "--run-id", run_id] if run_id else ["manage"]
    logs = runs.parent / "launch-logs"
    logs.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    log = logs / f"{name}.log"
    options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with log.open("wb") as output:
        process = subprocess.Popen(command, cwd=repo, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=subprocess.STDOUT, **options)
    return process, log
