import json
from pathlib import Path

import pytest

from opus_manager.delegation import delegation_brief
from opus_manager.desktop import Workspace
from opus_manager.models import BacklogTask
from opus_manager.offline import read_config
from opus_manager.onboarding import append_task, demo
from opus_manager.orchestrator import Orchestrator
from opus_manager.prompts import task_context
from opus_manager.recall import load_lessons
from opus_manager.state import atomic_write_json, load_state, save_state


def test_approved_lesson_is_searchable_and_frozen_with_delegation(tmp_path):
    repo = tmp_path / "repo"
    assert demo(repo) == 0
    cfg = read_config(repo)
    workspace = Workspace(repo)
    item = workspace.snapshot("BUG-001")["detail"]
    reference = {"run": item["run_id"], "task": item["id"], "checkpoint": item["checkpoint"]}
    action = {"action": "remember", "source": reference, "title": "Empty search response",
              "text": "Represent an empty search explicitly and retain a normal-query regression check."}
    with pytest.raises(ValueError, match="accepted checkpoint"):
        workspace.action(action)
    workspace.action({"action": "feedback", **reference, "outcome": "accepted", "minutes": 2})
    workspace.action(action)
    workspace.action(action)
    assert len(load_lessons(repo, cfg.manager_dir)) == 1
    result = workspace.action({"action": "search-recall", "query": "empty search"})
    assert result["lessons"][0]["text"] == action["text"]
    assert result["evidence"][0]["checkpoint"] == reference["checkpoint"]
    assert result["evidence"][0]["checks"][0]["exit_code"] == 0
    assert workspace.action({"action": "open-recall-source", "source": reference}) == result["evidence"][0]

    matching = BacklogTask("NEXT-001", "Improve empty search response", acceptance_criteria=["Return no results."])
    unrelated = BacklogTask("NEXT-002", "Paginate invoices", acceptance_criteria=["Return a page cursor."])
    for task in (matching, unrelated):
        append_task(repo / cfg.backlog_file, task, repo=repo)
    earlier = delegation_brief(repo, matching.task_id)
    assert action["text"] in earlier.text and earlier.lessons
    assert not delegation_brief(repo, unrelated.task_id).lessons
    manager = Orchestrator.start(repo, cfg, task_id=matching.task_id,
                                 lesson_snapshot={matching.task_id: earlier.lessons})
    workspace.action({"action": "archive-lesson", "id": result["lessons"][0]["id"]})
    later = delegation_brief(repo, matching.task_id)
    assert not later.lessons and later.confirmation != earlier.confirmation
    resumed = Orchestrator.resume(repo, cfg, manager.state.run_id)
    context = json.loads(task_context(resumed.state.tasks[matching.task_id]))
    assert context["earlier_lessons"]["lessons"][0]["source"] == reference
    assert workspace.action({"action": "search-recall", "query": "empty search"})["lessons"] == []


def test_recall_finds_superseded_checkpoint_evidence(tmp_path):
    repo = tmp_path / "repo"
    assert demo(repo) == 0
    cfg = read_config(repo)
    directory = repo / cfg.manager_dir / "runs" / "demo-001"
    state_path = directory / "state.json"
    state = load_state(state_path)
    task = state.tasks["BUG-001"]
    old_commit = task.checkpoint_commit
    evidence = json.loads(Path(task.last_qa_path).read_text(encoding="utf-8"))
    atomic_write_json(directory / "qa" / "BUG-001.archived.json", evidence)
    task.checkpoint_commit = "b" * 40
    task.last_qa_path = str(directory / "qa" / "BUG-001.current.json")
    atomic_write_json(Path(task.last_qa_path), {**evidence, "checkpoint_commit": task.checkpoint_commit,
                                               "summary": "The regression check was expanded."})
    save_state(state_path, state)
    workspace = Workspace(repo)
    recovered = workspace.action({"action": "open-recall-source",
                                  "source": {"run": state.run_id, "task": task.task_id, "checkpoint": old_commit}})
    assert recovered["summary"] == evidence["summary"]
    result = workspace.action({"action": "search-recall", "query": "scripted fix"})
    assert [item["checkpoint"] for item in result["evidence"]] == [old_commit]


def test_lessons_go_stale_when_their_files_change_and_can_be_confirmed(tmp_path):
    import subprocess

    from opus_manager.recall import lesson_status, recall_lessons

    repo = tmp_path / "repo"
    assert demo(repo) == 0
    cfg = read_config(repo)
    workspace = Workspace(repo)
    item = workspace.snapshot("BUG-001")["detail"]
    reference = {"run": item["run_id"], "task": item["id"], "checkpoint": item["checkpoint"]}
    workspace.action({"action": "feedback", **reference, "outcome": "accepted", "minutes": 2})
    workspace.action({"action": "remember", "source": reference, "title": "Empty search response",
                      "text": "Represent an empty search explicitly."})
    lesson = load_lessons(repo, cfg.manager_dir)[0]
    assert lesson["touches_paths"] and lesson["verified_commit"] == reference["checkpoint"]
    task = BacklogTask("NEXT-001", "Improve empty search response", acceptance_criteria=["Return no results."])

    # Put the source checkpoint on the current branch, then change one of its files.
    subprocess.run(["git", "merge", "-q", "--no-edit", reference["checkpoint"]], cwd=repo, check=True, capture_output=True)
    assert lesson_status(repo, lesson)["state"] == "current"
    assert recall_lessons(task, [lesson], repo) == [lesson]
    touched = repo / lesson["touches_paths"][0]
    touched.write_text(touched.read_text(encoding="utf-8") + "\n# changed later\n", encoding="utf-8")
    subprocess.run(["git", "commit", "-qam", "Change the lesson's file"], cwd=repo, check=True, capture_output=True)
    status = lesson_status(repo, lesson)
    assert status == {"state": "stale", "changed": [lesson["touches_paths"][0]]}
    assert recall_lessons(task, [lesson], repo) == []
    assert recall_lessons(task, [lesson]) == [lesson]
    assert workspace.action({"action": "search-recall", "query": "empty search"})["lessons"][0]["status"]["state"] == "stale"

    workspace.action({"action": "confirm-lesson", "id": lesson["id"]})
    confirmed = load_lessons(repo, cfg.manager_dir)[0]
    assert lesson_status(repo, confirmed)["state"] == "current"
    assert recall_lessons(task, [confirmed], repo) == [confirmed]
    assert lesson_status(repo, {"title": "old", "text": "no provenance"})["state"] == "unknown"
