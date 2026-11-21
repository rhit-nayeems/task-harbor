import hashlib
import json
import sys
from pathlib import Path

import pytest

from opus_manager import publishing
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.desktop import Workspace
from opus_manager.gitops import CmdResult, git, head
from opus_manager.orchestrator import Orchestrator
from opus_manager.state import load_state, save_state
from test_orchestrator_integration import FakeClaude, init_repo


@pytest.mark.parametrize("lose_response", [False, True])
def test_publish_verifies_a_clean_patch_and_reuses_existing_draft(tmp_path, monkeypatch, capsys, lose_response):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(verification_commands=[f'"{sys.executable}" -c "print(1)"'])
    base = head(repo)
    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    git(repo, "push", str(remote), "main:main")

    manager = Orchestrator.start(repo, cfg)
    manager.agent = FakeClaude()
    manager.run()
    task = manager.state.tasks["TASK-001"]
    assert task.status == "COMPLETE"
    assert "BACKLOG.md" in git(repo, "diff", "--name-only", base, task.checkpoint_commit).stdout
    task.source_url = "https://github.com/example/project/issues/7"  # Imported from an issue in the same repository.
    manager._persist()

    url = "https://github.com/example/project.git"

    def routed_git(path, *args, **kwargs):
        if args == ("remote", "get-url", "--push", "--all", "origin"):
            return CmdResult(0, url, "")
        return git(path, *(str(remote) if arg == url else arg for arg in args), **kwargs)

    monkeypatch.setattr(publishing, "git", routed_git)
    pr = {}
    writes = []

    def github(path, *args):
        assert path == repo
        assert "repos/example/project/pulls" in args
        if "GET" in args:
            return [pr] if pr else []
        writes.append(args)
        branch = next(arg.split("=", 1)[1] for arg in args if arg.startswith("head="))
        sha = git(remote, "rev-parse", f"refs/heads/{branch}").stdout
        body = next(arg[6:] for arg in args if arg.startswith("body=@"))
        text = Path(body).read_text(encoding="utf-8")
        assert sha in text and task.checkpoint_commit in text
        assert "Check 1 exited successfully" in text
        assert "Resolves #7" in text
        assert str(sys.executable) not in text and "print(1)" not in text
        assert "draft=true" in args
        assert git(remote, "diff", "--name-only", base, sha).stdout == "TASK-001.txt"
        assert git(remote, "rev-parse", f"{sha}^").stdout == base
        pr.update(head={"sha": sha, "repo": {"full_name": "example/project"}}, base={"ref": "main"}, state="open", draft=True,
                  html_url="https://github.com/example/project/pull/1")
        if lose_response:
            raise ValueError("lost response")
        return pr

    monkeypatch.setattr(publishing, "_gh", github)
    command = ["--repo", str(repo), "publish-pr", "--run-id", manager.state.run_id,
               "--task", task.task_id, "--base", "main"]
    failing = Config(verification_commands=[f'"{sys.executable}" -c "raise SystemExit(1)"'])
    failing.save(repo / ".manager/config.json")
    assert main(command) == 2
    assert "Publication checks returned FAIL" in capsys.readouterr().err
    assert git(remote, "for-each-ref", "--format=%(refname)", "refs/heads").stdout == "refs/heads/main"
    assert not writes

    cfg.save(repo / ".manager/config.json")
    assert main(command) == 0
    assert main(command) == 0
    assert len(writes) == 1
    assert capsys.readouterr().out.count(pr["html_url"]) == 2
    assert git(repo, "branch", "--show-current").stdout == "main"
    assert head(repo) == base


def test_verified_revision_updates_same_draft_and_recovers_without_overwriting(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(verification_commands=["git diff --check"])
    original_base = head(repo)
    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    git(repo, "push", str(remote), "main:main")
    url = "https://github.com/example/project.git"
    draft_url = "https://github.com/example/project/pull/73"
    pushed, created = [], []
    draft_exists = False
    lose_update_confirmation = False
    race_on_update = False

    def routed_git(path, *args, **kwargs):
        nonlocal race_on_update
        if args == ("remote", "get-url", "--push", "--all", "origin"):
            return CmdResult(0, url, "")
        if args[0] == "push":
            pushed.append(args)
            if race_on_update:
                race_on_update = False
                git(remote, "update-ref", ref, other, old_head)
        return git(path, *(str(remote) if arg == url else arg for arg in args), **kwargs)

    monkeypatch.setattr(publishing, "git", routed_git)
    manager = Orchestrator.start(repo, cfg, task_id="TASK-001", draft_pr_base="main",
                                 draft_pr_repository="example/project")
    cfg.save(repo / cfg.manager_dir / "config.json")
    run_id = manager.state.run_id
    branch = f"task-harbor/{run_id}/{hashlib.sha256(b'TASK-001').hexdigest()[:16]}"
    ref = f"refs/heads/{branch}"

    def github(_, *args):
        nonlocal draft_exists, lose_update_confirmation
        endpoint = args[3]
        if args[2] == "POST":
            created.append(endpoint)
            draft_exists = True
        elif endpoint.endswith("/pulls") and not draft_exists:
            return []
        sha = git(remote, "rev-parse", ref).stdout
        if lose_update_confirmation and sha != old_head:
            lose_update_confirmation = False
            raise ValueError("GitHub confirmation was interrupted after push")
        pr = {"head": {"sha": sha, "ref": branch, "repo": {"full_name": "example/project"}},
              "base": {"ref": "main"}, "state": "open", "draft": True, "html_url": draft_url}
        return [pr] if args[2] == "GET" and endpoint.endswith("/pulls") else pr

    monkeypatch.setattr(publishing, "_gh", github)
    manager.agent = FakeClaude()
    manager.run()
    state_path = manager.paths.state_file
    saved = load_state(state_path)
    old_head = git(remote, "rev-parse", ref).stdout
    checkpoint = saved.tasks["TASK-001"].checkpoint_commit
    assert saved.draft_pr_url == draft_url and saved.draft_pr_head == old_head
    assert saved.draft_pr_checkpoint == checkpoint and len(pushed) == 1
    saved.draft_pr_checkpoint = saved.draft_pr_head = None  # A draft saved before publication receipts.
    save_state(state_path, saved)

    workspace = Workspace(repo)
    note = "Record the successful result."
    workspace.action({"action": "feedback", "run": run_id, "task": "TASK-001", "checkpoint": checkpoint,
                      "outcome": "needs_changes", "minutes": 1, "note": note})
    view = workspace.snapshot("TASK-001")["detail"]
    assert view["can_revise"] and view["draft_url"] == draft_url
    monkeypatch.setattr(workspace, "_launch", lambda *args: {"message": "Intercepted run"})
    workspace.action({"action": "revise", "run": run_id, "task": "TASK-001", "checkpoint": checkpoint,
                      "review_time": view["current_review"]["time"]})
    saved = load_state(state_path)
    assert saved.draft_pr_head == old_head and saved.draft_pr_update_pending and not saved.draft_pr_ready

    class RevisionAgent(FakeClaude):
        def run(self, prompt, *, cwd, role, max_turns, resume_session=None, env=None):
            assert note in prompt
            if role == "implementer":
                (Path(cwd) / "TASK-001.txt").write_text("implemented TASK-001\nResult successful\n", encoding="utf-8")
                return self._r("Revised")
            result = super().run(prompt, cwd=cwd, role=role, max_turns=max_turns, resume_session=resume_session, env=env)
            qa = json.loads(result.text)
            qa["revision"] = {"status": "PASS", "evidence": "The result is recorded."}
            return self._r(json.dumps(qa))

    other = git(repo, "-c", "commit.gpgsign=false", "commit-tree", f"{old_head}^{{tree}}", "-p", old_head,
                "-m", "Collaborator commit").stdout
    git(repo, "push", str(remote), f"{other}:{ref}")
    revision = Orchestrator.resume(repo, cfg, run_id)
    revision.agent = RevisionAgent()
    revision.run()
    saved = load_state(state_path)
    assert saved.paused and saved.draft_pr_update_pending and saved.draft_pr_ready
    assert "Harbor-owned head" in saved.draft_pr_error
    assert git(remote, "rev-parse", ref).stdout == other
    assert len(pushed) == 1 and workspace.snapshot("TASK-001")["detail"]["publication"]
    count = len(revision.usage.read()["calls"])

    git(remote, "update-ref", ref, old_head, other)
    run_baseline = publishing.baseline

    def change_base_after_checks(*args, **kwargs):
        result = run_baseline(*args, **kwargs)
        git(remote, "update-ref", "refs/heads/main", other, original_base)
        return result

    monkeypatch.setattr(publishing, "baseline", change_base_after_checks)
    Orchestrator.resume(repo, cfg, run_id).run()
    saved = load_state(state_path)
    assert "changed during verification" in saved.draft_pr_error and len(pushed) == 1
    assert git(remote, "rev-parse", ref).stdout == old_head
    git(remote, "update-ref", "refs/heads/main", original_base, other)
    monkeypatch.setattr(publishing, "baseline", run_baseline)

    race_on_update = True
    Orchestrator.resume(repo, cfg, run_id).run()
    saved = load_state(state_path)
    assert saved.draft_pr_update_pending and saved.draft_pr_error and len(pushed) == 2
    assert git(remote, "rev-parse", ref).stdout == other

    git(remote, "update-ref", ref, old_head, other)
    lose_update_confirmation = True
    Orchestrator.resume(repo, cfg, run_id).run()
    saved = load_state(state_path)
    advanced = git(remote, "rev-parse", ref).stdout
    assert advanced != old_head and git(remote, "rev-parse", f"{advanced}^").stdout == old_head
    assert saved.draft_pr_update_pending and "interrupted" in saved.draft_pr_error
    assert saved.draft_pr_head == old_head and len(pushed) == 3
    assert f"--force-with-lease={ref}:{old_head}" in pushed[-1]

    Orchestrator.resume(repo, cfg, run_id).run()
    saved = load_state(state_path)
    assert saved.draft_pr_url == draft_url and saved.draft_pr_head == advanced
    assert saved.draft_pr_checkpoint == saved.tasks["TASK-001"].checkpoint_commit
    assert saved.draft_pr_error is None and not saved.draft_pr_update_pending
    assert created == ["repos/example/project/pulls"] and len(pushed) == 3
    assert len(revision.usage.read()["calls"]) == count
    assert git(remote, "diff", "--name-only", original_base, advanced).stdout == "TASK-001.txt"
