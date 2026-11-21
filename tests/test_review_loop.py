import json
from pathlib import Path

import pytest

from opus_manager.agent import AgentResult as ClaudeResult
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.contracts import validate_contract
from opus_manager.desktop import Workspace
from opus_manager.ledger import awaiting_review, summary, ticket_ledger
from opus_manager.models import TaskStatus
from opus_manager.orchestrator import Orchestrator
from test_orchestrator_integration import FakeClaude, init_repo


def feedback(repo, run_id, task, outcome, minutes, supervision="1", repair="0"):
    return main(["--repo", str(repo), "feedback", "--run-id", run_id, "--task", task, "--outcome", outcome,
                 "--minutes", str(minutes), "--supervision-minutes", supervision, "--repair-minutes", repair])


def test_ledger_counts_effort_per_accepted_change_including_unaccepted_work(tmp_path, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = Orchestrator.start(repo, Config())
    manager.agent = FakeClaude()
    manager.run()
    run_id = manager.state.run_id
    runs = manager.paths.manager_root / "runs"
    assert awaiting_review(runs) == ["TASK-001", "TASK-002", "TASK-003"]
    assert feedback(repo, run_id, "TASK-001", "accepted", 4) == 0
    assert feedback(repo, run_id, "TASK-002", "rejected", 6, supervision="2", repair="1") == 0
    rows = ticket_ledger(runs)
    assert rows["TASK-001"]["outcome"] == "accepted" and rows["TASK-001"]["human_minutes"] == 5
    assert rows["TASK-002"]["human_minutes"] == 9 and rows["TASK-002"]["agent_calls"] == 2
    result = summary(rows)
    assert result["accepted"] == 1 and result["awaiting_review"] == ["TASK-003"]
    # 14 minutes and 6 calls across all attempted tickets, divided by one accepted change.
    assert result["human_minutes_per_accepted_change"] == 14
    assert result["agent_calls_per_accepted_change"] == 6
    assert result["cost_unknown"] and result["reported_cost_per_accepted_change_usd"] is None
    capsys.readouterr()
    assert main(["--repo", str(repo), "ledger"]) == 0
    out = capsys.readouterr().out
    assert "1 accepted of 3 attempted tickets" in out and "human minutes 14.0" in out
    assert "Awaiting review: TASK-003" in out
    assert main(["--repo", str(repo), "ledger", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["accepted"] == 1
    snapshot = Workspace(repo).snapshot(None)
    assert snapshot["ledger"]["awaiting_review"] == ["TASK-003"] and snapshot["review_queue_limit"] == 3


def test_review_queue_pauses_new_work_until_changes_are_reviewed(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(review_queue_limit=1)
    (repo / ".manager").mkdir()
    cfg.save(repo / ".manager" / "config.json")
    manager = Orchestrator.start(repo, cfg)
    manager.agent = FakeClaude()
    manager.run()
    assert manager.state.paused and manager.state.stop_reason.startswith("Review queue full: 1 completed")
    assert manager.state.tasks["TASK-001"].status == TaskStatus.COMPLETE
    assert manager.state.tasks["TASK-002"].status == TaskStatus.UNPLANNED
    assert len(manager.usage.read()["calls"]) == 2  # No agent call was spent on the paused task.

    assert feedback(repo, manager.state.run_id, "TASK-001", "accepted", 3) == 0
    resumed = Orchestrator.resume(repo, cfg, manager.state.run_id)
    resumed.agent = FakeClaude()
    resumed.run()
    assert resumed.state.tasks["TASK-002"].status == TaskStatus.COMPLETE
    assert resumed.state.paused and "TASK-002" in resumed.state.stop_reason
    with pytest.raises(ValueError, match="review_queue_limit"):
        Config(review_queue_limit=0)
    assert Config(review_queue_limit=None).review_queue_limit is None


def test_implementer_asks_one_question_with_suggested_answers(tmp_path, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)

    class Asking(FakeClaude):
        def run(self, prompt, **kwargs):
            assert '"question":"one concise question"' in prompt
            return self._r(json.dumps({"status": "NEEDS_CLARIFICATION", "question": "Which export format?",
                                       "options": ["CSV", "JSON", "Both", "Excel"]}))

    manager = Orchestrator.start(repo, Config())
    manager.agent = Asking()
    manager.run()
    task = manager.state.tasks["TASK-001"]
    assert task.contract["questions"] == {"Q-1": "Which export format?"}
    assert task.contract["options"] == {"Q-1": ["CSV", "JSON", "Both"]}
    assert validate_contract(task.contract, 1) is task.contract
    capsys.readouterr()
    assert main(["--repo", str(repo), "questions", "--run-id", manager.state.run_id]) == 0
    assert "TASK-001 Q-1 suggested answers: CSV | JSON | Both" in capsys.readouterr().out
    detail = Workspace(repo).snapshot("TASK-001")["detail"]
    assert detail["question_options"] == {"Q-1": ["CSV", "JSON", "Both"]}
    for invalid in ({"questions": {"Q-1": "Which?"}, "options": {"Q-2": ["A"]}},
                    {"questions": {"Q-1": "Which?"}, "options": {"Q-1": ["A", "B", "C", "D"]}}):
        with pytest.raises(ValueError, match="options"):
            validate_contract(invalid)


def test_edits_after_verification_make_evidence_stale(tmp_path, capsys):
    from opus_manager.gitops import git
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = Orchestrator.start(repo, Config())
    manager.agent = FakeClaude()
    manager.run()
    task = manager.state.tasks["TASK-001"]
    worktree = Path(task.worktree_path)
    assert Workspace(repo).snapshot("TASK-001")["detail"]["evidence_drift"] == []

    (worktree / "TASK-001.txt").write_text("edited after QA\n", encoding="utf-8")
    detail = Workspace(repo).snapshot("TASK-001")["detail"]
    assert detail["evidence_drift"] == ["The task worktree has uncommitted edits made after verification."]
    assert not detail["can_review"]
    capsys.readouterr()
    assert feedback(repo, manager.state.run_id, "TASK-001", "accepted", 2) == 2
    assert "evidence is stale" in capsys.readouterr().err
    assert feedback(repo, manager.state.run_id, "TASK-001", "needs_changes", 2) == 0  # Requesting changes stays allowed.

    git(worktree, "commit", "-am", "manual edit")
    detail = Workspace(repo).snapshot("TASK-001")["detail"]
    assert detail["evidence_drift"][0].startswith("The task branch moved to")


def test_ledger_lists_oldest_waiting_change_first(tmp_path, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = Orchestrator.start(repo, Config())
    manager.agent = FakeClaude()
    manager.run()
    waiting = summary(ticket_ledger(manager.paths.manager_root / "runs"))["waiting_since"]
    assert list(waiting) == ["TASK-001", "TASK-002", "TASK-003"]
    assert all(waiting.values())
    capsys.readouterr()
    assert main(["--repo", str(repo), "ledger"]) == 0
    assert "TASK-001 waiting 0 h" in capsys.readouterr().out
    assert Workspace(repo).snapshot(None)["ledger"]["waiting_since"] == waiting


@pytest.mark.parametrize("title,criteria,kind,fit", [
    ("Fix typo in README", ["README says install with pip"], "docs", "first"),
    ("Bump requests to 2.32", ["Tests pass with requests 2.32 pinned"], "dependencies", "first"),
    ("Fix crash in opus_manager/backlog.py", ["An empty backlog shows a message instead of crashing"], "bug", "first"),
    ("Add CSV export to billing/export.py", ["Download returns a CSV with a header row"], "feature", "good"),
    ("Speed up search in search.py", ["Search over 10k rows returns within 200 ms"], "performance", "close"),
    ("Improve search", [], "feature", "close"),
])
def test_tickets_are_labeled_by_kind_and_delegation_fit(title, criteria, kind, fit):
    from opus_manager.roadmap_intake import assess
    result = assess(title, criteria, [])
    assert (result.kind, result.fit) == (kind, fit)


def test_high_risk_plan_waits_for_approval_and_implementation_continues_the_session(tmp_path, capsys):
    from opus_manager.state import atomic_write_json
    repo = tmp_path / "repo"
    init_repo(repo)
    (repo / ".manager").mkdir()
    atomic_write_json(repo / ".manager" / "contracts.json", {"TASK-001": {"risk": "high"}})
    cfg = Config(verification_commands=["git diff --check"])
    cfg.save(repo / ".manager" / "config.json")
    calls = []

    class Planner(FakeClaude):
        def run(self, prompt, *, cwd, role, max_turns, resume_session=None, env=None):
            calls.append((role, resume_session, prompt))
            if "a person will approve your plan" in prompt:
                assert role == "analysis"
                return ClaudeResult(text="## Plan\nAdd TASK-001.txt.\n## Risks\nNone.", session_id="plan-session", raw={}, returncode=0)
            if "The operator approved your plan" in prompt:
                assert role == "implementer" and resume_session == "plan-session"
                (Path(cwd) / "TASK-001.txt").write_text("implemented TASK-001\n")
                return ClaudeResult(text="## Plan\nDone as approved.", session_id="plan-session", raw={}, returncode=0)
            return super().run(prompt, cwd=cwd, role=role, max_turns=max_turns, resume_session=resume_session, env=env)

    manager = Orchestrator.start(repo, cfg, task_id="TASK-001")
    manager.agent = Planner()
    manager.run()
    task = manager.state.tasks["TASK-001"]
    assert (task.plan_status, task.blocked_kind, task.status) == ("awaiting", "plan_approval", TaskStatus.UNPLANNED)
    assert len(calls) == 1 and (repo / task.plan_path).read_text(encoding="utf-8").startswith("## Plan")
    assert Workspace(repo).snapshot("TASK-001")["detail"]["plan_awaiting"]

    prefix = ["--repo", str(repo), "approve-plan", "--run-id", manager.state.run_id, "--task", "TASK-001"]
    assert main([*prefix, "--changes"]) == 2
    assert main([*prefix, "--changes", "--note", "Also update the README."]) == 0
    replanned = Orchestrator.resume(repo, cfg, manager.state.run_id)
    replanned.agent = Planner()
    replanned.run()
    assert "Also update the README." in calls[-1][2] and calls[-1][1] is None  # A fresh planning session with the note.
    assert replanned.state.tasks["TASK-001"].plan_status == "awaiting"

    assert main([*prefix, "--note", "Keep it small."]) == 0
    resumed = Orchestrator.resume(repo, cfg, manager.state.run_id)
    resumed.agent = Planner()
    resumed.run()
    done = resumed.state.tasks["TASK-001"]
    assert done.status == TaskStatus.COMPLETE and done.plan_status == "implementing"
    approved_call = next(call for call in calls if "The operator approved your plan" in call[2])
    assert "Keep it small." in approved_call[2]
    assert main([*prefix]) == 2  # Nothing is waiting any more.
    with pytest.raises(ValueError, match="plan_approval"):
        Config(plan_approval="sometimes")


def test_plan_approval_never_skips_the_gate_for_high_risk_tasks(tmp_path):
    from opus_manager.state import atomic_write_json
    repo = tmp_path / "repo"
    init_repo(repo)
    (repo / ".manager").mkdir()
    atomic_write_json(repo / ".manager" / "contracts.json", {"TASK-001": {"risk": "high"}})
    manager = Orchestrator.start(repo, Config(plan_approval="never", verification_commands=["git diff --check"]), task_id="TASK-001")
    manager.agent = FakeClaude()
    manager.run()
    assert manager.state.tasks["TASK-001"].status == TaskStatus.COMPLETE
    assert [call["role"] for call in manager.usage.read()["calls"]][0] == "implementer"
