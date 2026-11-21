import json
import subprocess
from pathlib import Path

import pytest

from opus_manager.agent import AgentResult as ClaudeResult
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.desktop import Workspace
from opus_manager.gitops import head
from opus_manager.models import TaskStatus
from opus_manager.orchestrator import ManagerError, Orchestrator
from opus_manager.reporting import run_report
from opus_manager.state import atomic_write_json, load_state


class FakeClaude:
    def __init__(self):
        self.n = 0

    def _r(self, text):
        self.n += 1
        return ClaudeResult(text=text, session_id=f"s{self.n}", raw={}, returncode=0)

    def probe(self, cwd):
        return self._r("OK")

    def run(self, prompt, *, cwd, role, max_turns, resume_session=None, env=None):
        if "Choose up to" in prompt and "tasks to send" in prompt:
            ids = []
            data_start = prompt.find("Eligible candidates:")
            data = prompt[data_start:].split("Return ONLY JSON:", 1)[0]
            import re
            ids = re.findall(r'"id":\s*"([^"]+)"', data)
            return self._r(json.dumps({"task_ids": ids[:4], "reason": "priority"}))
        if "You are the planner" in prompt:
            return self._r("# Plan\nInspect, implement, and verify.\n\n## Acceptance mapping\nMap acceptance to tests.")
        if "IT Manager reviewing a planner" in prompt:
            return self._r(json.dumps({"verdict": "APPROVED", "feedback": "", "material_risks": []}))
        if "You are the implementer" in prompt and "approved plan" in prompt:
            task_id = json.loads(prompt.split("Task:\n",1)[1].split("\n\nApproved plan:",1)[0])["id"]
            (Path(cwd) / f"{task_id}.txt").write_text(f"implemented {task_id}\n")
            return self._r("implemented")
        if "independent QA agent" in prompt:
            return self._r(json.dumps({
                "verdict": "PASS", "summary": "verified",
                "acceptance": [{"criterion": "works", "status": "PASS", "evidence": "file present"}],
                "commands_run": [], "failures": [], "risks": []
            }))
        if "independent senior code reviewer" in prompt:
            return self._r(json.dumps({"verdict": "PASS", "findings": [], "summary": "clean"}))
        raise AssertionError(f"Unexpected prompt: {prompt[:200]}")


class StopAfterQA(FakeClaude):
    def __init__(self, run_dir):
        super().__init__()
        self.stop_request = run_dir / "stop-request.json"

    def run(self, prompt, **kwargs):
        result = super().run(prompt, **kwargs)
        if "independent QA agent" in prompt:
            atomic_write_json(self.stop_request, {"requested": True})
        return result


def init_repo(path: Path):
    path.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    (path / "README.md").write_text("test\n", encoding="utf-8")
    (path / "BACKLOG.md").write_text("""# Backlog

## TASK-001 — One
- **Priority:** blocker
- **Status:** UNPLANNED
- **Owner:** —
- **Dependencies:** —
- **Blocked reason:** —
- **Plan:** —
- **Acceptance criteria:**
  - works
- **Next action:** plan

## TASK-002 — Two
- **Priority:** core
- **Status:** UNPLANNED
- **Owner:** —
- **Dependencies:** TASK-001
- **Blocked reason:** —
- **Plan:** —
- **Acceptance criteria:**
  - works
- **Next action:** plan

## TASK-003 — Three
- **Priority:** polish
- **Status:** UNPLANNED
- **Owner:** —
- **Dependencies:** TASK-002
- **Blocked reason:** —
- **Plan:** —
- **Acceptance criteria:**
  - works
- **Next action:** plan
""", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def test_full_three_task_flow_and_periodic_review(tmp_path: Path):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(qa_passes_per_code_review=3, keep_task_worktrees=False)
    manager = Orchestrator.start(repo, cfg)
    manager.agent = FakeClaude()
    manager.run()
    assert manager.state.stop_reason == "all tasks complete"
    assert all(t.status == TaskStatus.COMPLETE for t in manager.state.tasks.values())
    assert manager.state.qa_passes_since_review == 0
    integration = Path(manager.state.integration_worktree)
    assert (integration / "TASK-001.txt").exists()
    assert (integration / "TASK-002.txt").exists()
    assert (integration / "TASK-003.txt").exists()
    assert "COMPLETE" in (repo / "BACKLOG.md").read_text()


def test_human_takeover_reverifies_the_returned_worktree(tmp_path: Path, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(verification_commands=["git diff --check"])
    manager = Orchestrator.start(repo, cfg, task_id="TASK-001")
    cfg.save(repo / cfg.manager_dir / "config.json")
    run_id = manager.state.run_id
    state_file = manager.paths.state_file
    def command(name, *args):
        return main(["--repo", str(repo), name, "--run-id", run_id, *args])

    manager.agent = StopAfterQA(manager.paths.run_dir)
    manager.run()
    task = manager.state.tasks["TASK-001"]
    previous_checkpoint = task.checkpoint_commit
    previous_evidence = Path(task.last_qa_path)
    assert manager.state.paused and task.status == TaskStatus.QA_PASSED
    assert not task.completed_commit
    assert command("takeover", "--task", task.task_id) == 0
    claim = load_state(state_file).human_takeover
    path = Path(claim["worktree"])
    packet = json.loads(Path(claim["packet"]).read_text(encoding="utf-8"))
    assert packet["previous_checkpoint"] == previous_checkpoint
    assert packet["qa_evidence"] == str(previous_evidence)
    assert packet["acceptance_criteria"] == ["works"]
    assert "Inspect, implement, and verify" in packet["plan"]
    assert command("takeover", "--task", task.task_id) == 0
    assert load_state(state_file).human_takeover == claim
    assert command("resume") == command("cleanup") == 2
    assert "under human takeover" in capsys.readouterr().err
    assert path.exists()

    assert command("handback", "--task", task.task_id) == 0
    unchanged = load_state(state_file).tasks[task.task_id]
    assert unchanged.status == TaskStatus.QA_PASSED
    assert unchanged.last_qa_path == str(previous_evidence)
    assert command("takeover", "--task", task.task_id) == 0

    protected = path / "temp key.pem"
    protected.write_text("locally generated fixture", encoding="utf-8")
    assert command("handback", "--task", task.task_id) == 2
    assert protected.exists() and load_state(state_file).human_takeover
    protected.unlink()
    edit = path / "TASK-001.txt"
    edit.write_text("engineer edit\n", encoding="utf-8")
    assert command("handback", "--task", task.task_id) == 0
    state = load_state(state_file)
    assert state.human_takeover is None
    assert state.tasks[task.task_id].checkpoint_commit != previous_checkpoint
    assert state.tasks[task.task_id].last_qa_path is None
    assert previous_evidence.exists()

    edit.write_text("later engineer edit\n", encoding="utf-8")
    assert command("resume") == 2
    assert "changed after handback" in capsys.readouterr().out
    assert command("takeover", "--task", task.task_id) == 0
    assert command("handback", "--task", task.task_id) == 0
    verified_commit = head(path)

    class VerifyEngineerEdit(FakeClaude):
        def run(self, prompt, **kwargs):
            assert "independent QA agent" in prompt
            checkout = Path(kwargs["cwd"])
            assert head(checkout) == verified_commit
            assert (checkout / edit.name).read_text(encoding="utf-8") == "later engineer edit\n"
            return super().run(prompt, **kwargs)

    resumed = Orchestrator.resume(repo, cfg, run_id)
    resumed.agent = VerifyEngineerEdit()
    resumed.run()
    task = resumed.state.tasks[task.task_id]
    assert task.status == TaskStatus.COMPLETE
    assert task.checkpoint_commit == verified_commit
    evidence = run_report(resumed.paths.run_dir)["tasks"][0]["evidence"]
    assert evidence["checkpoint_commit"] == verified_commit
    assert evidence["harness_checks"][0]["exit_code"] == 0
    assert (Path(resumed.state.integration_worktree) / edit.name).read_text(encoding="utf-8") == "later engineer edit\n"


def test_switch_agent_resumes_repair(tmp_path: Path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(verification_commands=["git diff --check"], max_agent_calls=8)
    original = Orchestrator.start(repo, cfg, task_id="TASK-001")
    config_path = repo / cfg.manager_dir / "config.json"
    cfg.save(config_path)

    class StopBeforeRepair(FakeClaude):
        def run(self, prompt, **kwargs):
            if "independent QA agent" in prompt:
                atomic_write_json(original.paths.run_dir / "stop-request.json", {"requested": True})
                return self._r(json.dumps({"verdict": "FAIL", "summary": "Missing retry handling",
                                           "failures": ["Add a retry for a transient failure"]}))
            return super().run(prompt, **kwargs)

    original.agent = StopBeforeRepair()
    original.run()
    assert original.state.paused
    task = original.state.tasks["TASK-001"]
    assert task.implementer_session_id and task.metadata["resume_mode"] == "repair"
    worktree = Path(task.worktree_path)
    paused_commit = task.checkpoint_commit
    before = config_path.read_bytes()
    cli = ["--repo", str(repo)]
    run = ["--run-id", original.state.run_id]
    switch = [*cli, "switch-agent", *run, "--provider", "codex", "--model", "gpt-5.4"]

    edit = worktree / "TASK-001.txt"
    previous = edit.read_bytes()
    edit.write_text("uncommitted edit\n", encoding="utf-8")
    assert main(switch) == 2
    assert "clean worktree" in capsys.readouterr().err
    edit.write_bytes(previous)

    stale = Orchestrator.resume(repo, cfg, original.state.run_id)
    assert main(switch) == 0
    switched = load_state(original.paths.state_file)
    switched_task = switched.tasks[task.task_id]
    assert switched.provider == "codex" and switched_task.implementer_session_id is None
    packet = json.loads(Path(switched_task.metadata["agent_handoff_packet"]).read_text(encoding="utf-8"))
    assert packet["version"] == 1 and packet["from_provider"] == "claude"
    assert packet["checkpoint"] == paused_commit
    assert packet["previous_verification"]["summary"] == "Missing retry handling"
    assert config_path.read_bytes() == before
    with pytest.raises(ManagerError, match="Run agent changed"):
        stale.run()

    class FreshCodex(FakeClaude):
        def run(self, prompt, **kwargs):
            assert kwargs.get("resume_session") is None
            checkout = Path(kwargs["cwd"])
            if kwargs["role"] == "implementer":
                assert "Missing retry handling" in prompt and "Inspect, implement, and verify" in prompt
                assert f"Agent handoff from claude at Git checkpoint {paused_commit}" in prompt
                assert checkout == worktree and head(checkout) == paused_commit
                (checkout / edit.name).write_text("implemented with retry\n", encoding="utf-8")
                return self._r("repaired")
            assert "independent QA agent" in prompt and head(checkout) != paused_commit
            assert (checkout / edit.name).read_text(encoding="utf-8") == "implemented with retry\n"
            return super().run(prompt, **kwargs)

    def make_agent(config, hooks_dir):
        assert (config.provider, config.model, config.max_agent_calls) == ("codex", "gpt-5.4", 8)
        return FreshCodex()

    monkeypatch.setattr("opus_manager.orchestrator.create_client", make_agent)
    assert main([*cli, "resume", *run]) == 0
    completed = load_state(original.paths.state_file).tasks[task.task_id]
    assert completed.status == TaskStatus.COMPLETE
    assert completed.checkpoint_commit != paused_commit
    calls = original.usage.read()["calls"]
    assert [call["provider"] for call in calls] == ["claude"] * 4 + ["codex"] * 2


def test_switch_agent_rechecks_passed_qa(tmp_path: Path, monkeypatch):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(provider="codex", model="gpt-5.4", verification_commands=["git diff --check"])
    old = Orchestrator.start(repo, cfg, task_id="TASK-001")
    cfg.save(repo / cfg.manager_dir / "config.json")
    old.agent = StopAfterQA(old.paths.run_dir)
    old.run()
    task = old.state.tasks["TASK-001"]
    assert task.status == TaskStatus.QA_PASSED
    commit = task.checkpoint_commit
    cli = ["--repo", str(repo)]
    run = ["--run-id", old.state.run_id]
    assert main([*cli, "switch-agent", *run, "--provider", "claude", "--model", "opus"]) == 0

    class VerifySavedCheckpoint(FakeClaude):
        def run(self, prompt, **kwargs):
            assert "independent QA agent" in prompt
            assert head(Path(kwargs["cwd"])) == commit
            assert kwargs.get("resume_session") is None
            return super().run(prompt, **kwargs)

    def make_agent(config, hooks_dir):
        assert config.provider == "claude"
        return VerifySavedCheckpoint()

    monkeypatch.setattr("opus_manager.orchestrator.create_client", make_agent)
    assert main([*cli, "resume", *run]) == 0
    resumed = load_state(old.paths.state_file).tasks[task.task_id]
    assert resumed.status == TaskStatus.COMPLETE and resumed.checkpoint_commit == commit
    assert resumed.last_qa_path != task.last_qa_path


def test_desktop_revision_returns_fresh_evidence(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    init_repo(repo)
    cfg = Config(verification_commands=["git diff --check"], max_agent_calls=12)
    first = Orchestrator.start(repo, cfg, task_id="TASK-001")
    cfg.save(repo / cfg.manager_dir / "config.json")
    first.agent = FakeClaude()
    first.run()
    task = first.state.tasks["TASK-001"]
    previous = task.checkpoint_commit
    old_evidence = Path(task.last_qa_path)
    assert task.status == TaskStatus.COMPLETE
    workspace = Workspace(repo)
    note = "Record a second line describing the result."
    action = {"task": task.task_id, "run": first.state.run_id, "checkpoint": previous}
    workspace.action({**action, "action": "feedback", "outcome": "needs_changes", "minutes": 2, "note": note})
    detail = workspace.snapshot(task.task_id)["detail"]
    assert detail["can_revise"]
    started = []
    monkeypatch.setattr(workspace, "_launch", lambda *args: started.append(args[-1]))
    with pytest.raises(ValueError, match="latest review"):
        workspace.action({**action, "action": "revise", "review_time": "stale"})
    assert not started
    workspace.action({**action, "action": "revise", "review_time": detail["current_review"]["time"]})
    assert started == [first.state.run_id]
    prepared = workspace.snapshot(task.task_id)["detail"]
    assert prepared["checkpoint"] is None and not prepared["can_review"]
    assert prepared["reviews"][0]["checkpoint"] == previous

    class RevisionAgent(FakeClaude):
        qa_attempts = 0

        def run(self, prompt, *, cwd, role, max_turns, resume_session=None, env=None):
            assert note in prompt
            if role == "implementer":
                if "approved plan to production quality" in prompt:
                    assert head(Path(cwd)) == previous
                    assert resume_session is None and Path(cwd) != Path(task.worktree_path)
                    return self._r("No changes made")
                if "contains no source changes" in prompt:
                    assert head(Path(cwd)) == previous
                    (Path(cwd) / "TASK-001.txt").write_text("implemented TASK-001\nResult documented\n", encoding="utf-8")
                    return self._r("Added requested line")
                assert "QA must verify that the requested review changes were addressed" in prompt
                return self._r("The requested line is present for independent QA")
            result = super().run(prompt, cwd=cwd, role=role, max_turns=max_turns, resume_session=resume_session, env=env)
            assert (Path(cwd) / "TASK-001.txt").read_text().endswith("Result documented\n")
            self.qa_attempts += 1
            if self.qa_attempts == 1:
                return result  # A generic passing result lacks proof for the requested change.
            verified = json.loads(result.text)
            verified["revision"] = {"status": "PASS", "evidence": "The output now includes a result line."}
            return self._r(json.dumps(verified))

    revised = Orchestrator.resume(repo, cfg, first.state.run_id)
    revised.agent = RevisionAgent()
    revised.run()
    detail = workspace.snapshot(task.task_id)["detail"]
    assert detail["category"] == "review" and detail["can_review"] and not detail["can_revise"]
    assert detail["checkpoint"] != previous and detail["evidence_commit"] == detail["checkpoint"]
    assert detail["revision_verification"]["status"] == "PASS"
    assert "Result documented" in detail["revision_files"][0]["diff"]
    assert detail["reviews"][0]["checkpoint"] == previous and old_evidence.is_file()
    assert len(revised.usage.read()["calls"]) == 9


class EscalationClaude:
    def __init__(self):
        self.n = 0
        self.resume_ids = []

    def _r(self, text, sid=None):
        self.n += 1
        return ClaudeResult(text=text, session_id=sid or f"esc{self.n}", raw={}, returncode=0)

    def probe(self, cwd):
        return self._r("OK")

    def run(self, prompt, *, cwd, role, max_turns, resume_session=None, env=None):
        if resume_session:
            self.resume_ids.append(resume_session)
        if "Choose up to" in prompt and "tasks to send" in prompt:
            return self._r(json.dumps({"task_ids": ["TASK-001"], "reason": "only task"}))
        if "You are the planner" in prompt:
            return self._r("# Plan\nImplement correctly.\n\n## Acceptance mapping\nVerify behavior.")
        if "IT Manager reviewing a planner" in prompt:
            return self._r(json.dumps({"verdict": "APPROVED", "feedback": "", "material_risks": []}))
        if "You are the implementer" in prompt and "approved plan" in prompt:
            (Path(cwd) / "bad.txt").write_text("bad\n")
            return self._r("initial implementation", sid="poison-session")
        if "repair attempt" in prompt:
            return self._r("attempted repair", sid=resume_session)
        if "independent QA agent" in prompt:
            passed = (Path(cwd) / "good.txt").exists()
            return self._r(json.dumps({
                "verdict": "PASS" if passed else "FAIL",
                "summary": "good" if passed else "repro still fails",
                "acceptance": [{"criterion": "works", "status": "PASS" if passed else "FAIL", "evidence": "good.txt" if passed else "bad.txt"}],
                "commands_run": [],
                "failures": [] if passed else ["Expected good.txt; only bad.txt exists"],
                "risks": [],
            }))
        if "handling a third QA failure" in prompt:
            return self._r(json.dumps({"role": "INVESTIGATOR", "question": "Why is expected output absent?", "reason": "localized repro"}))
        if "independent investigator" in prompt:
            return self._r(json.dumps({
                "findings": ["bad.txt exists and expected good.txt is absent"],
                "scope": "localized",
                "neutral_failure_note": "Current implementation writes the wrong output artifact.",
                "uncertainties": [],
            }))
        if "fresh implementer taking over" in prompt:
            (Path(cwd) / "good.txt").write_text("good\n")
            return self._r("fresh implementation", sid="fresh-session")
        raise AssertionError(f"Unexpected prompt: {prompt[:240]}")


def test_three_strike_clean_restart_uses_fresh_session(tmp_path: Path):
    repo = tmp_path / "repo"
    init_repo(repo)
    # Keep only one task so periodic review is irrelevant.
    text = (repo / "BACKLOG.md").read_text(encoding="utf-8")
    text = text.split("## TASK-002", 1)[0].rstrip() + "\n"
    (repo / "BACKLOG.md").write_text(text, encoding="utf-8")
    subprocess.run(["git", "add", "BACKLOG.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "single task"], cwd=repo, check=True, capture_output=True)

    cfg = Config(qa_passes_per_code_review=99, keep_task_worktrees=False)
    manager = Orchestrator.start(repo, cfg)
    fake = EscalationClaude()
    manager.agent = fake
    manager.run()
    task = manager.state.tasks["TASK-001"]
    assert task.status == TaskStatus.COMPLETE
    assert task.generation == 1
    assert task.implementer_session_id == "fresh-session"
    # First two fixes explicitly resume the original context; the fresh implementer does not.
    assert fake.resume_ids[:2] == ["poison-session", "poison-session"]
    assert "fresh-session" not in fake.resume_ids[:2]
    packets = list((manager.paths.diagnostics_dir).glob("*.restart_packet.md"))
    assert len(packets) == 1
    packet = packets[0].read_text()
    assert "Clean restart packet" in packet
    assert "prior implementer's conversation" in packet
