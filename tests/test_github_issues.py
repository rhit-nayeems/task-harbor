import json
from subprocess import CompletedProcess

import pytest

from opus_manager import github_issues
from opus_manager.backlog import parse_backlog
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.orchestrator import Orchestrator
from opus_manager.reporting import review_text, run_report
from test_orchestrator_integration import init_repo


def test_import_preserves_issue_identity_through_backlog_sync_and_review(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    init_repo(repo)
    backlog = repo / "BACKLOG.md"
    url = "https://github.com/example/project/issues/123"
    issue = {"id": "I_kwExample123", "number": 123, "title": "Handle café searches", "url": url,
             "body": "Search should support accented text."}
    real_run = github_issues.subprocess.run

    def run(command, **kwargs):
        if command[0] != "gh":
            return real_run(command, **kwargs)
        assert command == ["gh", "issue", "view", issue["url"], "--json", "id,number,title,url,body"]
        assert kwargs["cwd"] == repo
        return CompletedProcess(command, 0, json.dumps(issue, ensure_ascii=False), "")

    monkeypatch.setattr(github_issues.subprocess, "run", run)
    assert github_issues.fetch_issue(repo, url).description == issue["body"]
    prefix = ["--repo", str(repo), "import-issue"]
    criterion = "An empty search returns a message"
    assert main([*prefix, url, "--accept", criterion]) == 0
    tasks = parse_backlog(backlog)
    assert "TASK-001" in tasks
    task, = [task for task in tasks.values() if task.source_url]
    assert task.title == "Handle café searches"
    assert task.acceptance_criteria == [criterion]
    assert task.source_id == "github:I_kwExample123"
    assert task.source_url == url

    manager = Orchestrator.start(repo, Config())
    report = run_report(manager.paths.run_dir)
    assert f"Source issue: {url}" in review_text(report, task.task_id)
    reported = next(item for item in report["tasks"] if item["id"] == task.task_id)
    assert reported["source_id"] == task.source_id
    assert parse_backlog(backlog)[task.task_id].source_url == url

    issue.update(url="https://github.com/example/renamed/issues/123", title="Updated title")
    synced = backlog.read_bytes()
    assert main([*prefix, issue["url"], "--accept", "New criteria"]) == 0
    assert backlog.read_bytes() == synced


def test_import_rejects_other_urls_and_failed_lookups_without_writing(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "project"
    init_repo(repo)
    backlog = repo / "BACKLOG.md"
    original = backlog.read_bytes()
    real_run = github_issues.subprocess.run
    requests = []

    def run(command, **kwargs):
        if command[0] != "gh":
            return real_run(command, **kwargs)
        requests.append(command)
        return CompletedProcess(command, 1, "", "issue unavailable")

    monkeypatch.setattr(github_issues.subprocess, "run", run)
    prefix = ["--repo", str(repo), "import-issue"]
    flags = ["--accept", "Tests pass"]
    assert main([*prefix, "https://github.com/example/project/pull/123", *flags]) == 2
    assert not requests
    assert main([*prefix, "https://github.com/example/project/issues/123", *flags]) == 2
    assert len(requests) == 1
    assert "issue unavailable" in capsys.readouterr().err
    assert backlog.read_bytes() == original


def test_project_issues_lists_filtered_repository_issues_for_explicit_import(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "project"
    init_repo(repo)
    backlog = repo / "BACKLOG.md"
    original = backlog.read_bytes()
    url = "https://github.com/example/project/issues/42"
    issue = {"type": "Issue", "url": url, "title": "Handle café searches"}
    real_run = github_issues.subprocess.run

    def run(command, **kwargs):
        if command[0] != "gh":
            return real_run(command, **kwargs)
        if command[1] == "project":
            assert command == ["gh", "project", "item-list", "2", "--owner", "example", "--limit", "15", "--format", "json",
                               "--query=status:Ready is:issue"]
            payload = {"items": [{"content": issue}, {"content": issue}, {"content": {"type": "PullRequest", "url": url}},
                                 {"content": {"type": "DraftIssue", "title": "Draft"}}, {}]}
        else:
            assert command[1:4] == ["issue", "view", url]
            payload = {"id": "I_42", "number": 42, "title": issue["title"], "url": url}
        return CompletedProcess(command, 0, json.dumps(payload), "")

    monkeypatch.setattr(github_issues.subprocess, "run", run)
    prefix = ["--repo", str(repo)]
    assert main([*prefix, "project-issues", "https://github.com/orgs/example/projects/2",
                 "--query", "status:Ready is:issue", "--limit", "15", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"url": url, "title": issue["title"]}]
    assert backlog.read_bytes() == original
    assert main([*prefix, "import-issue", url, "--accept", "Tests pass"]) == 0
    assert any(task.source_url == url for task in parse_backlog(backlog).values())


def test_board_read_keeps_issue_context_and_reports_additional_items(tmp_path, monkeypatch):
    url = "https://github.com/example/project/issues/2"
    calls = []

    def run(repo, subject, *args):
        calls.append((repo, subject, args))
        return {"totalCount": 31, "items": [
            {"content": {"type": "Issue", "url": url, "title": "Review café output"}},
            {"content": {"type": "Issue", "url": url + "/", "title": "Duplicate"}},
            {"content": {"type": "PullRequest", "url": url, "title": "Patch"}},
        ]}

    monkeypatch.setattr(github_issues, "_github_json", run)
    board = github_issues.read_project_issues(tmp_path, "https://github.com/users/example/projects/2/views/4?pane=issue",
                                             limit=20, query="status:Ready")
    assert board == {
        "url": "https://github.com/users/example/projects/2", "more": True, "fetched": 3,
        "issues": [{"url": url, "title": "Review café output", "repository": "example/project", "number": "2"}],
    }
    assert calls == [(tmp_path, "project", ("project", "item-list", "2", "--owner", "example", "--limit",
                                          "20", "--format", "json", "--query=status:Ready"))]
    with pytest.raises(ValueError, match="GitHub Projects board URL"):
        github_issues.read_project_issues(tmp_path, "https://other.example/orgs/example/projects/2", limit=20)
    assert len(calls) == 1
