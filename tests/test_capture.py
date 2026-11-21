import io
import json
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from opus_manager import capture
from opus_manager.backlog import parse_backlog
from opus_manager.config import Config
from opus_manager.delegation import delegation_brief
from opus_manager.desktop import Workspace
from opus_manager.gitops import git
from opus_manager.memory import memory_revision, project_memory, save_memory
from opus_manager.orchestrator import Orchestrator
from opus_manager.prompts import task_context


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "relay"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "init")
    cfg = Config(verification_commands=["git diff --check"])
    (repo / ".manager").mkdir()
    cfg.save(repo / ".manager/config.json")
    return repo, cfg


def test_capture_and_memory_are_durable_and_in_the_reviewed_brief(project, monkeypatch):
    repo, cfg = project
    workspace = Workspace(repo)
    draft = {"title": "Keep zero results", "body": "Context line one\n\nA Markdown paragraph.", "criteria": ["Return zero items."]}

    class DraftAgent:
        def run(self, prompt, **kwargs):
            assert "Meeting excerpt" in prompt and kwargs["role"] == "draft"
            assert kwargs["cwd"] != repo and not list(kwargs["cwd"].glob("README*"))
            return SimpleNamespace(text=json.dumps(draft))

    monkeypatch.setattr(capture, "create_client", lambda *_: DraftAgent())
    assert workspace.action({"action": "draft-capture", "kind": "task", "notes": "Meeting excerpt"}) == draft
    saved = workspace.action({"action": "save-capture", "kind": "task", "draft": draft})
    task_id = saved["task"]
    assert parse_backlog(repo / cfg.backlog_file)[task_id].description == draft["body"]
    document = workspace.action({"action": "save-capture", "kind": "document", "draft": draft})["document"]
    assert Path(document["path"]).read_text(encoding="utf-8") == document["markdown"]
    workspace.action({"action": "save-capture-draft", "kind": "github", "draft": draft, "repository": "team/relay"})
    items = workspace.action({"action": "saved-captures"})["items"]
    entry = next(item for item in items if item["kind"] == "github")
    assert workspace.action({"action": "open-capture", "id": entry["id"]})["destination"] == "team/relay"
    doc = next(item for item in items if item["saved_document"])
    assert workspace.action({"action": "open-capture", "id": doc["id"]})["document"] == document

    original_memory = "All empty result counts use zero."
    revision = memory_revision("")
    save_memory(repo, cfg.manager_dir, original_memory, revision)
    brief = delegation_brief(repo, task_id)
    assert original_memory in brief.text and draft["body"] in brief.text
    memory = project_memory(repo, cfg.manager_dir)
    manager = Orchestrator.start(repo, cfg, task_id=task_id, memory_snapshot=brief.memory)
    save_memory(repo, cfg.manager_dir, "Use a named result type.", memory_revision(memory))
    with pytest.raises(ValueError, match="memory changed"):
        save_memory(repo, cfg.manager_dir, "Stale form", revision)
    assert delegation_brief(repo, task_id).confirmation != brief.confirmation
    resumed = Orchestrator.resume(repo, cfg, manager.state.run_id)
    assert original_memory in task_context(resumed.state.tasks[task_id])
    assert "Use a named result type" not in task_context(resumed.state.tasks[task_id])


def test_local_audio_uses_temporary_files(project, tmp_path, monkeypatch):
    repo, cfg = project
    model = tmp_path / "model.bin"
    model.write_bytes(b"fixture")
    capture.save_voice_settings(repo, cfg.manager_dir, "whisper-cli", str(model))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0" * 320)
    observed = []

    def transcriber(args, cwd, **kwargs):
        assert args[:3] == ["whisper-cli", "-m", str(model)]
        assert Path(args[4]).read_bytes() == buffer.getvalue()
        observed.append(cwd)
        Path(args[args.index("-of") + 1] + ".txt").write_text("Keep the loopback address.", encoding="utf-8")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(capture.subprocess, "run", transcriber)
    assert capture.transcribe(repo, cfg.manager_dir, buffer.getvalue()) == "Keep the loopback address."
    assert not observed[0].exists()
    with pytest.raises(ValueError, match="supported WAV"):
        capture.transcribe(repo, cfg.manager_dir, b"not audio")


def test_issue_requires_current_account_and_content_and_records_one_post(project, monkeypatch):
    repo, cfg = project
    identity = {"login": "operator"}
    posted = []
    draft = {"title": "Keep zero results", "body": "Confirmed note.", "criteria": ["Return zero items."]}

    def gh(_, *args, body=None):
        if args == ("user",):
            return identity.copy()
        if args == ("repos/team/relay",):
            return {"full_name": "team/relay", "has_issues": True}
        assert args == ("--method", "POST", "repos/team/relay/issues", "--input", "-")
        posted.append(body)
        return {"html_url": "https://github.com/team/relay/issues/42"}

    monkeypatch.setattr(capture, "_gh", gh)
    approved = capture.github_issue_preview(repo, "team/relay", draft)
    assert approved["actor"] == "operator" and not posted
    identity["login"] = "different"
    with pytest.raises(ValueError, match="account changed"):
        capture.publish_github_issue(repo, cfg, "team/relay", draft, approved["confirmation"])
    assert not posted
    identity["login"] = "operator"
    token = approved["confirmation"]
    for _ in range(2):
        result = capture.publish_github_issue(repo, cfg, "team/relay", draft, token)
        assert result["issue_url"] == "https://github.com/team/relay/issues/42"
    assert posted == [{"title": draft["title"], "body": approved["body"]}]

    second = {**draft, "title": "Second issue"}
    token = capture.github_issue_preview(repo, "team/relay", second)["confirmation"]

    def timed_out(path, *args, **kwargs):
        if args[0] == "--method":
            posted.append(kwargs["body"])
            raise subprocess.TimeoutExpired("gh", 35)
        return gh(path, *args, **kwargs)

    monkeypatch.setattr(capture, "_gh", timed_out)
    with pytest.raises(ValueError, match="creation is unconfirmed"):
        capture.publish_github_issue(repo, cfg, "team/relay", second, token)
    with pytest.raises(ValueError, match="earlier attempt"):
        capture.publish_github_issue(repo, cfg, "team/relay", second, token)
    assert len(posted) == 2
