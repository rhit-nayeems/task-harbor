import json
from datetime import datetime, timezone
from subprocess import CompletedProcess

from opus_manager import insights
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.desktop import Workspace
from opus_manager.orchestrator import Orchestrator
from opus_manager.state import atomic_write_json
from test_orchestrator_integration import init_repo

NOW = datetime(2026, 11, 21, 12, tzinfo=timezone.utc)
TODAY = NOW.timestamp()
YESTERDAY = TODAY - 86400


def usage_project(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = Orchestrator.start(repo, Config())
    atomic_write_json(manager.paths.run_dir / "usage.json", {"calls": [
        {"role": "implementer", "task": "TASK-001", "provider": "claude", "model": "opus", "status": "completed",
         "started_at": TODAY, "cost_usd": 0.5,
         "usage": {"input_tokens": 100, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 600, "output_tokens": 40}},
        {"role": "read_only", "task": "TASK-001", "provider": "claude", "model": "opus", "status": "completed",
         "started_at": YESTERDAY, "cost_usd": 0.25, "usage": {"input_tokens": 200, "output_tokens": 10}},
        {"role": "implementer", "task": "TASK-002", "provider": "codex", "model": "gpt-5.4", "status": "failed",
         "started_at": TODAY, "cost_usd": None, "usage": {"input_tokens": 1000, "cached_input_tokens": 500, "output_tokens": 5}},
    ]})
    return repo, manager


def test_usage_stats_count_calls_cache_reuse_cost_and_days(tmp_path):
    repo, manager = usage_project(tmp_path)
    stats = insights.usage_stats(manager.paths.manager_root / "runs", now=NOW)
    totals = stats["totals"]
    assert (totals["calls"], totals["failed"], totals["runs"]) == (3, 1, 1)
    assert totals["cost_usd"] == 0.75 and not totals["cost_known"] and totals["calls_without_cost"] == 1
    # Claude: 600 cached of 800 input; Codex reports cached tokens inside input_tokens: 500 of 1000.
    assert totals["input_tokens"] == 2000 and totals["cached_input_tokens"] == 1100
    assert totals["cache_reuse"] == 0.55 and totals["output_tokens"] == 55
    assert [row["name"] for row in stats["by_role"]] == ["Implementation", "Verification"]
    assert stats["by_model"][0] == {"name": "claude / opus", "calls": 2, "cost_usd": 0.75, "output_tokens": 50}
    assert len(stats["daily"]) == 14 and stats["daily"][-1] == {"date": "2026-11-21", "calls": 2, "cost_usd": 0.5}
    assert stats["daily"][-2]["calls"] == 1
    lines = "\n".join(insights.usage_lines(stats))
    assert "3 calls (1 failed)" in lines and "55% of input served from cache" in lines and "some calls did not report cost" in lines


def test_connections_report_sign_ins_without_exposing_tokens(monkeypatch):
    monkeypatch.setattr(insights.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr("opus_manager.codex.shutil.which", lambda name: f"/bin/{name}")

    def run(command, timeout=20):
        if command[1:] == ["auth", "status"]:
            return CompletedProcess(command, 0, json.dumps({"loggedIn": True, "authMethod": "claude.ai",
                                                            "subscriptionType": "max", "email": "dev@example.com"}), "")
        if command[1:] == ["login", "status"]:
            return CompletedProcess(command, 1, "", "Not logged in")
        return CompletedProcess(command, 0, "", "github.com\n  Logged in to github.com account octocat (keyring)\n  - Token scopes: 'repo'")

    monkeypatch.setattr(insights, "_run", run)
    monkeypatch.setenv("LINEAR_API_KEY", "lin_secret_value")
    for key in ("JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    items = {item["name"]: item for item in insights.connections(Config())}
    assert items["Claude Code"]["status"] == "ready" and items["Claude Code"]["active"]
    assert items["Claude Code"]["detail"] == "Claude account · max plan · dev@example.com"
    assert items["Codex"]["status"] == "missing" and items["Codex"]["fix"] == "Run codex login."
    assert items["GitHub"]["detail"].startswith("Signed in as octocat")
    assert items["Linear"]["status"] == "ready" and items["Jira Cloud"]["status"] == "not_set"
    assert "lin_secret_value" not in json.dumps(list(items.values()))
    assert "!! Codex" in "\n".join(insights.connection_lines(list(items.values())))


def test_missing_cli_is_reported_with_a_fix(monkeypatch):
    monkeypatch.setattr(insights.shutil, "which", lambda name: None)
    monkeypatch.setattr("opus_manager.codex.shutil.which", lambda name: None)
    items = {item["name"]: item for item in insights.connections(Config())}
    assert items["Claude Code"]["status"] == items["GitHub"]["status"] == "missing"
    assert "gh auth login" in items["GitHub"]["fix"]


def test_workspace_and_cli_expose_usage_and_connections(tmp_path, monkeypatch, capsys):
    repo, manager = usage_project(tmp_path)
    monkeypatch.setattr(insights, "connections", lambda cfg: [{"name": "Claude Code", "kind": "agent", "status": "ready",
                                                              "detail": "Signed in", "fix": None, "active": True}])
    monkeypatch.setattr("opus_manager.desktop.connections", insights.connections)
    workspace = Workspace(repo)
    usage = workspace.action({"action": "insights-usage"})
    assert usage["usage"]["totals"]["calls"] == 3 and "accepted" in usage["ledger"]
    assert workspace.action({"action": "insights-connections"})["connections"][0]["status"] == "ready"
    capsys.readouterr()
    assert main(["--repo", str(repo), "ledger"]) == 0
    assert "Agent usage across 1 runs" in capsys.readouterr().out
    assert main(["--repo", str(repo), "ledger", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["usage"]["totals"]["calls"] == 3
    main(["--repo", str(repo), "check", "--connections"])
    out = capsys.readouterr().out
    assert "ok Claude Code" in out and "Sign-ins were checked" in out
