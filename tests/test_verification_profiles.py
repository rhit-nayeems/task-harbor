import json
import shutil
import subprocess

import pytest

from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.gitops import git
from opus_manager.orchestrator import Orchestrator
from opus_manager.reporting import run_report
from test_orchestrator_integration import FakeClaude, init_repo


@pytest.mark.parametrize("profile", ["python", "typescript"])
def test_profile_runs_from_clean_checkout_to_checkpoint_evidence(tmp_path, capsys, profile):
    if profile == "typescript":
        if not shutil.which("node") or not shutil.which("npm"):
            pytest.skip("Node.js and npm are required for the TypeScript fixture")
        version = subprocess.check_output(["node", "--version"], text=True).strip()
        if tuple(map(int, version.removeprefix("v").split(".")[:2])) < (22, 18):
            pytest.skip("The fixture uses native TypeScript support in Node.js 22.18+")

    repo = tmp_path / "repo"
    init_repo(repo)
    backlog = repo / "BACKLOG.md"
    backlog.write_text("# Backlog\n\n## TASK-001 — One\n- **Acceptance criteria:**\n  - works\n", encoding="utf-8")
    if profile == "python":
        (repo / "requirements-dev.txt").write_text("# The fixture uses the standard library.\n", encoding="utf-8")
        tests = repo / "tests"
        tests.mkdir()
        (tests / "test_math.py").write_text(
            "import unittest\n\nclass MathTest(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(1 + 2, 3)\n",
            encoding="utf-8",
        )
    else:
        (repo / "package.json").write_text(json.dumps({"name": "fixture", "version": "1.0.0", "type": "module",
                                                       "scripts": {"test": "node --test math.test.ts"}}), encoding="utf-8")
        (repo / "package-lock.json").write_text(json.dumps({"name": "fixture", "version": "1.0.0", "lockfileVersion": 3,
                                                            "packages": {"": {"name": "fixture", "version": "1.0.0"}}}), encoding="utf-8")
        (repo / "math.test.ts").write_text("import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
                                           "const add = (a: number, b: number): number => a + b;\n"
                                           "test('adds numbers', () => assert.equal(add(1, 2), 3));\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "Add project verification fixture")

    prefix = ["--repo", str(repo)]
    assert main([*prefix, "preflight", "--profile", profile]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert not (repo / ".manager").exists()
    assert main([*prefix, "setup", "--profile", profile, "--provider", "claude", "--model", "opus"]) == 0
    assert git(repo, "status", "--porcelain").stdout == ""
    assert main([*prefix, "preflight", "--run-checks"]) == 0
    preflight = json.loads((repo / ".manager/preflight.json").read_text(encoding="utf-8"))
    assert preflight["status"] == "PASS"
    assert [check["command"] for check in preflight["setup"]] == preview["setup_commands"]

    config = Config.load(repo / ".manager/config.json")
    manager = Orchestrator.start(repo, config)
    manager.agent = FakeClaude()
    manager.run()
    task = run_report(manager.paths.run_dir)["tasks"][0]
    assert task["status"] == "COMPLETE"
    assert task["evidence"]["checkpoint_commit"] == task["checkpoint"]
    assert task["evidence"]["verification_level"] == "executed_checks_and_model"
    check, = task["evidence"]["harness_checks"]
    assert check["exit_code"] == 0
    assert ("Ran 1 test" if profile == "python" else "adds numbers") in check["output"]


def test_unittest_profile_fails_when_it_discovers_no_tests(tmp_path, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    prefix = ["--repo", str(repo)]
    assert main([*prefix, "setup", "--profile", "python", "--provider", "claude", "--model", "opus"]) == 0
    assert main([*prefix, "preflight", "--run-checks"]) == 2
    assert "No unittest tests discovered" in capsys.readouterr().out
