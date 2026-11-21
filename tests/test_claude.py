import pytest

from opus_manager.agent import AgentError as ClaudeError, extract_json
from opus_manager.claude import ClaudeClient
from opus_manager.config import Config


def test_extract_json_plain_and_fenced():
    assert extract_json('{"verdict":"PASS"}')["verdict"] == "PASS"
    assert extract_json('```json\n{"verdict":"FAIL"}\n```')["verdict"] == "FAIL"
    assert extract_json('note before {"x":1} after')["x"] == 1


def test_extract_json_rejects_missing_object():
    with pytest.raises(ClaudeError):
        extract_json("nothing structured here")


def test_config_validates_claude_effort():
    assert Config(effort="XHIGH").effort == "xhigh"
    with pytest.raises(ValueError, match="Invalid Claude effort"):
        Config(effort="unlimited")


def test_claude_client_passes_configured_effort(monkeypatch, tmp_path):
    captured = {}

    class Process:
        stdout = '{"result":"OK","session_id":"s1"}'
        stderr = ""
        returncode = 0

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        return Process()

    monkeypatch.setattr("opus_manager.claude.subprocess.run", fake_run)
    client = ClaudeClient(Config(effort="xhigh"), tmp_path / "hooks")
    client.run("test", cwd=tmp_path, role="analysis", max_turns=1)

    index = captured["cmd"].index("--effort")
    assert captured["cmd"][index + 1] == "xhigh"


def test_loading_old_config_persists_new_default_fields(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"model":"opus","local_extension":"kept"}\n', encoding="utf-8")

    cfg = Config.load(path)
    migrated = __import__("json").loads(path.read_text(encoding="utf-8"))

    assert cfg.effort == "medium"
    assert migrated["effort"] == "medium"
    assert migrated["local_extension"] == "kept"


def _capture_claude_env(monkeypatch, tmp_path, cfg, env=None):
    captured = {}

    class Process:
        stdout = '{"result":"OK","session_id":"s1"}'
        stderr = ""
        returncode = 0

    def fake_run(cmd, **kwargs):
        captured.update(kwargs)
        return Process()

    monkeypatch.setattr("opus_manager.claude.subprocess.run", fake_run)
    ClaudeClient(cfg, tmp_path / "hooks").run("test", cwd=tmp_path, role="implementer", max_turns=1, env=env)
    return captured["env"]


def test_claude_auto_memory_disabled_by_default(monkeypatch, tmp_path):
    env = _capture_claude_env(monkeypatch, tmp_path, Config(),
                              env={"PATH": "x", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "0"})
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert env["PATH"] == "x"
    assert "CLAUDE_CODE_DISABLE_CLAUDE_MDS" not in env


def test_claude_auto_memory_disable_inherits_process_env(monkeypatch, tmp_path):
    monkeypatch.setenv("HARBOR_TEST_MARKER", "kept")
    env = _capture_claude_env(monkeypatch, tmp_path, Config())
    assert env["HARBOR_TEST_MARKER"] == "kept"
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_claude_auto_memory_opt_in_leaves_env_untouched(monkeypatch, tmp_path):
    original = {"PATH": "x"}
    env = _capture_claude_env(monkeypatch, tmp_path, Config(agent_cli_memory=True), env=original)
    assert env is original
    with pytest.raises(ValueError, match="agent_cli_memory"):
        Config(agent_cli_memory="yes")
