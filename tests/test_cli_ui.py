from opus_manager.cli import main
from opus_manager.gitops import git


def test_guide_does_not_create_project_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["guide"]) == 0
    assert "TROUBLESHOOTING" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_default_command_opens_workspace(tmp_path, monkeypatch):
    launched = []

    def open_workspace(repo, **options):
        launched.append((repo, options))
        return 0

    monkeypatch.setattr("opus_manager.desktop.open_workspace", open_workspace)
    monkeypatch.chdir(tmp_path)
    assert main([]) == 0  # Outside a repository: open without a project.
    git(tmp_path, "init", "-q")
    assert main([]) == 0
    assert main(["--repo", str(tmp_path)]) == 0
    assert [repo for repo, _ in launched] == [None, tmp_path, tmp_path]
    assert launched[0][1] == {"browser": False, "auto_open": True, "port": 0}


def test_public_module_entry_point():
    import subprocess
    import sys

    result = subprocess.run([sys.executable, "-m", "task_harbor", "--help"], capture_output=True, text=True)
    assert result.returncode == 0
    assert "usage: task-harbor" in result.stdout
