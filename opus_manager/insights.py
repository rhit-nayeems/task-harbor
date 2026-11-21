"""Connection checks and usage statistics for the workspace and CLI. No model calls.

Connections run each CLI's own local status command (`claude auth status`,
`codex login status`, `gh auth status`) and check tracker settings by name only.
Token values are never read back or returned.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Config

READY, MISSING, NOT_SET, ERROR = "ready", "missing", "not_set", "error"
ROLE_LABELS = {"implementer": "Implementation", "read_only": "Verification", "analysis": "Code review",
               "draft": "Drafts and suggestions"}
TRACKERS = (
    ("Linear", ("LINEAR_API_KEY",), "Set LINEAR_API_KEY to a Linear personal API key."),
    ("Jira Cloud", ("JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"), "Set JIRA_URL, JIRA_EMAIL, and JIRA_API_TOKEN."),
    ("GitLab", ("GITLAB_TOKEN",), "Set GITLAB_TOKEN (and GITLAB_URL for self-managed GitLab)."),
    ("Azure Boards", ("AZURE_DEVOPS_ORG", "AZURE_DEVOPS_TOKEN|AZURE_DEVOPS_PAT"),
     "Set AZURE_DEVOPS_ORG and AZURE_DEVOPS_TOKEN or AZURE_DEVOPS_PAT."),
    ("Shortcut", ("SHORTCUT_API_TOKEN",), "Set SHORTCUT_API_TOKEN."),
    ("Asana", ("ASANA_ACCESS_TOKEN",), "Set ASANA_ACCESS_TOKEN."),
    ("ServiceNow", ("SERVICENOW_URL", "SERVICENOW_TOKEN"), "Set SERVICENOW_URL and SERVICENOW_TOKEN."),
)


def _run(command: list[str], timeout: int = 20) -> subprocess.CompletedProcess | None:
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}, **options)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _entry(name, kind, status, detail, fix=None, active=False):
    return {"name": name, "kind": kind, "status": status, "detail": detail, "fix": fix, "active": active}


def _claude(cfg: Config) -> dict:
    active = cfg.provider == "claude"
    if not shutil.which(cfg.claude_bin):
        return _entry("Claude Code", "agent", MISSING, "The claude CLI is not installed or not on PATH.",
                      "Install Claude Code, then run claude and sign in.", active)
    result = _run([cfg.claude_bin, "auth", "status"])
    try:
        status = json.loads(result.stdout) if result else {}
    except ValueError:
        status = {}
    if not status.get("loggedIn"):
        return _entry("Claude Code", "agent", MISSING, "Installed, but not signed in.", "Run claude and sign in.", active)
    plan = status.get("subscriptionType") or status.get("planTier")
    method = {"claude.ai": "Claude account", "apiKey": "API key"}.get(status.get("authMethod"), status.get("authMethod"))
    detail = " · ".join(str(part) for part in (method, plan and f"{plan} plan", status.get("email")) if part)
    return _entry("Claude Code", "agent", READY, detail or "Signed in.", active=active)


def _codex(cfg: Config) -> dict:
    active = cfg.provider == "codex"
    from .codex import executable_command
    try:
        command = executable_command(cfg.codex_bin)
    except Exception:
        command = None
    if not command or not shutil.which(command[0]):
        return _entry("Codex", "agent", MISSING, "The codex CLI is not installed or not on PATH.",
                      "Install the Codex CLI, then run codex login.", active)
    result = _run([*command, "login", "status"])
    text = " ".join(((result.stdout or "") + " " + (result.stderr or "")).split()) if result else ""
    if result is None or result.returncode or "logged in" not in text.lower() or "not logged in" in text.lower():
        return _entry("Codex", "agent", MISSING, "Installed, but not signed in.", "Run codex login.", active)
    return _entry("Codex", "agent", READY, text[:120], active=active)


def _github() -> dict:
    if not shutil.which("gh"):
        return _entry("GitHub", "code host", MISSING, "The GitHub CLI (gh) is not installed.",
                      "Install the GitHub CLI, then run gh auth login.")
    result = _run(["gh", "auth", "status", "--hostname", "github.com"])
    text = (result.stdout + result.stderr) if result else ""
    account = re.search(r"account (\S+)", text)
    if result is None or result.returncode or not account:
        return _entry("GitHub", "code host", MISSING, "Not signed in to github.com.", "Run gh auth login.")
    scopes = re.search(r"Token scopes: (.+)", text)
    detail = f"Signed in as {account[1]}" + (f" · scopes {scopes[1].strip()}" if scopes else "")
    return _entry("GitHub", "code host", READY, detail)


def _tracker(name: str, names: tuple[str, ...], fix: str) -> dict:
    missing = [key for key in names if not any(os.environ.get(option) for option in key.split("|"))]
    if not missing:
        return _entry(name, "tracker", READY, "Credentials are set in the environment.")
    return _entry(name, "tracker", NOT_SET, "Not configured. Optional; needed only to import from " + name + ".", fix)


def connections(cfg: Config) -> list[dict]:
    """Agents and the code host are checked in parallel; each check has its own timeout."""
    with ThreadPoolExecutor(3) as pool:
        checks = [pool.submit(_claude, cfg), pool.submit(_codex, cfg), pool.submit(_github)]
        results = [future.result() for future in checks]
    return results + [_tracker(*tracker) for tracker in TRACKERS]


def _cached_and_input(call: dict) -> tuple[int, int]:
    usage = call.get("usage") or {}
    number = lambda key: usage.get(key) if type(usage.get(key)) is int else 0
    if call.get("provider") == "codex":
        # Codex reports cached tokens as part of input_tokens.
        return number("cached_input_tokens"), number("input_tokens")
    read = number("cache_read_input_tokens")
    return read, number("input_tokens") + number("cache_creation_input_tokens") + read


def usage_stats(runs: Path, *, days: int = 14, now: datetime | None = None) -> dict:
    """Agent calls, tokens, cache reuse, and reported cost across every run in a project."""
    from .ledger import _runs
    now = now or datetime.now(timezone.utc)
    start = (now - timedelta(days=days - 1)).date()
    daily = {(start + timedelta(days=i)).isoformat(): {"calls": 0, "cost_usd": 0.0} for i in range(days)}
    by_role = defaultdict(lambda: {"calls": 0, "cost_usd": 0.0})
    by_model = defaultdict(lambda: {"calls": 0, "cost_usd": 0.0, "output_tokens": 0})
    totals = {"calls": 0, "failed": 0, "cost_usd": 0.0, "calls_without_cost": 0, "input_tokens": 0,
              "cached_input_tokens": 0, "output_tokens": 0, "runs": 0}
    for _, _, calls, _ in _runs(runs):
        totals["runs"] += 1
        for call in calls:
            cost = call.get("cost_usd")
            known = cost if type(cost) in {int, float} else 0.0
            totals["calls"] += 1
            totals["failed"] += call.get("status") == "failed"
            totals["cost_usd"] += known
            totals["calls_without_cost"] += cost is None
            cached, total_in = _cached_and_input(call)
            output = (call.get("usage") or {}).get("output_tokens")
            output = output if type(output) is int else 0
            totals["cached_input_tokens"] += cached
            totals["input_tokens"] += total_in
            totals["output_tokens"] += output
            role = by_role[ROLE_LABELS.get(call.get("role"), call.get("role") or "Other")]
            role["calls"] += 1
            role["cost_usd"] += known
            model = by_model[f'{call.get("provider", "claude")} / {call.get("model", "unknown")}']
            model["calls"] += 1
            model["cost_usd"] += known
            model["output_tokens"] += output
            started = call.get("started_at")
            if type(started) in {int, float}:
                day = datetime.fromtimestamp(started, timezone.utc).date().isoformat()
                if day in daily:
                    daily[day]["calls"] += 1
                    daily[day]["cost_usd"] += known
    totals["cache_reuse"] = totals["cached_input_tokens"] / totals["input_tokens"] if totals["input_tokens"] else None
    totals["cost_known"] = not totals["calls_without_cost"]
    order = lambda table: [{"name": name, **values} for name, values in sorted(table.items(), key=lambda item: -item[1]["calls"])]
    return {"totals": totals, "daily": [{"date": day, **values} for day, values in daily.items()],
            "by_role": order(by_role), "by_model": order(by_model), "days": days}


def _money(value: float, known: bool) -> str:
    return f"${value:.2f}" + ("" if known else " reported (some calls did not report cost)")


def usage_lines(stats: dict) -> list[str]:
    totals = stats["totals"]
    reuse = totals["cache_reuse"]
    lines = [f"Agent usage across {totals['runs']} runs",
             f"  {totals['calls']} calls ({totals['failed']} failed), {_money(totals['cost_usd'], totals['cost_known'])}",
             f"  {totals['input_tokens']:,} input tokens, {totals['output_tokens']:,} output tokens"
             + (f", {reuse:.0%} of input served from cache" if reuse is not None else "")]
    for title, rows in (("By role", stats["by_role"]), ("By model", stats["by_model"])):
        if rows:
            lines.append(title)
            lines += [f"  {row['name']:<26} {row['calls']:>4} calls  ${row['cost_usd']:.2f}" for row in rows]
    return lines


def connection_lines(items: list[dict]) -> list[str]:
    marks = {READY: "ok ", MISSING: "!! ", NOT_SET: "-- ", ERROR: "!! "}
    lines = ["Connections"]
    for item in items:
        detail = item["detail"].replace(" · ", ", ")  # Plain ASCII: Windows consoles may not use UTF-8.
        lines.append(f"  {marks[item['status']]}{item['name']:<12} {detail}" + (" (in use)" if item["active"] else ""))
        if item["fix"] and item["status"] != NOT_SET:
            lines.append(f"     -> {item['fix']}")
    return lines
