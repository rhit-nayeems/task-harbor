import json
from pathlib import Path

import pytest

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
