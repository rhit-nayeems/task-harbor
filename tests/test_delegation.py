import sys

from opus_manager import delegation
from opus_manager.backlog import parse_backlog
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.gitops import git
from opus_manager.models import TaskStatus
from opus_manager.offline import saved_runs
from opus_manager.reporting import run_report
from opus_manager.state import load_state
from test_orchestrator_integration import FakeClaude, init_repo


def test_delegates_one_task_and_resumes_publication_without_new_agent_work(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    (repo / ".manager").mkdir()
    Config(verification_commands=[f'"{sys.executable}" -c "print(1)"']).save(repo / ".manager/config.json")
    git(repo, "remote", "add", "origin", "https://github.com/example/project.git")
    agent = FakeClaude()
    monkeypatch.setattr("opus_manager.orchestrator.create_client", lambda *_: agent)
    calls = []

    def publish(path, run_id, task_id, base, remote, *, expected_repository, check_stop, record_head):
        check_stop()
        assert path == repo
        assert (task_id, base, remote, expected_repository) == ("TASK-001", "main", "origin", "example/project")
        calls.append(run_id)
        if len(calls) == 1:
            raise ValueError("temporary API error")
        state_file = repo / ".manager" / "runs" / run_id / "state.json"
        record_head("a" * 40, load_state(state_file).tasks[task_id].checkpoint_commit)
        return "https://github.com/example/project/pull/42"

    monkeypatch.setattr(delegation, "publish_task", publish)
    command = ["--repo", str(repo), "delegate", "--task", "TASK-001", "--draft-pr", "main"]
    assert main([*command, "--preview"]) == 0
    preview = capsys.readouterr().out
    assert "works" in preview and "example/project" in preview
    assert not (repo / ".manager/runs").exists() and not calls and agent.n == 0
    assert main([*command, "--confirmation", "stale"]) == 2
    assert not (repo / ".manager/runs").exists()
    assert main(command) == 2
    state_path, = (repo / ".manager/runs").glob("*/state.json")
    state = load_state(state_path)
    assert set(state.tasks) == {"TASK-001"}
    assert state.tasks["TASK-001"].status == TaskStatus.COMPLETE
    assert state.draft_pr_ready and state.paused and state.draft_pr_error == "temporary API error"
    assert saved_runs(repo, "paused")["runs"][0]["id"] == state.run_id
    assert parse_backlog(repo / "BACKLOG.md")["TASK-002"].status == TaskStatus.UNPLANNED
    assert parse_backlog(repo / "BACKLOG.md")["TASK-003"].status == TaskStatus.UNPLANNED
    after_qa = agent.n

    resume = ["--repo", str(repo), "resume", "--run-id", state.run_id]
    assert main(resume) == 0
    assert main(resume) == 0
    assert calls == [state.run_id, state.run_id]
    assert agent.n == after_qa
    assert run_report(state_path.parent)["draft_pr_url"] == "https://github.com/example/project/pull/42"
    assert load_state(state_path).draft_pr_head == "a" * 40
    assert saved_runs(repo, "complete")["runs"][0]["id"] == state.run_id
