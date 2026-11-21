"""Deterministic environment recipes and baseline evidence in disposable worktrees."""
from __future__ import annotations

import json
import os
import shutil
import tomllib
import uuid
import hashlib
from dataclasses import dataclass
from pathlib import Path

from .gitops import detached_worktree_add, worktree_remove, changed_paths, git
from .verification import run_checks


@dataclass
class VerificationRecipe:
    setup_commands: list[str]
    verification_commands: list[str]
    required_executables: list[str]


def project_recipe(repo: Path, profile: str) -> VerificationRecipe:
    if profile == "python":
        project = repo / "pyproject.toml"
        settings = tomllib.loads(project.read_text(encoding="utf-8")) if project.is_file() else {}
        tools = settings.get("tool", {})
        uses_pytest = ((isinstance(tools, dict) and "pytest" in tools)
                       or any((repo / name).is_file() for name in ("pytest.ini", ".pytest.ini")))
        requirements = [name for name in ("requirements.txt", "requirements-dev.txt") if (repo / name).is_file()]
        setup = []
        python = "python"
        if requirements:
            env_path = Path(".manager/check-env")
            executable = env_path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python = f'"{executable}"'
            setup = [f'python -m venv "{env_path}"', f"{python} -m pip install " + " ".join(f"-r {name}" for name in requirements)]
        if uses_pytest:
            check = f"{python} -B -m pytest -p no:cacheprovider"
        else:
            start = "tests" if (repo / "tests").is_dir() else "."
            check = (f'{python} -B -c "import sys, unittest; suite = unittest.defaultTestLoader.discover(\'{start}\'); '
                     "sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful() "
                     'if suite.countTestCases() else \'No unittest tests discovered\')"')
        return VerificationRecipe(setup, [check], ["python"])

    if profile == "typescript":
        package = repo / "package.json"
        if not package.is_file():
            raise ValueError("The TypeScript profile requires a package.json at the repository root.")
        manifest = json.loads(package.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("package.json must contain an object.")
        manager = manifest.get("packageManager", "npm")
        if not isinstance(manager, str) or manager.split("@", 1)[0] != "npm":
            raise ValueError("The TypeScript profile supports npm. Supply setup and check commands for other package managers.")
        if not any((repo / name).is_file() for name in ("package-lock.json", "npm-shrinkwrap.json")):
            raise ValueError("The TypeScript profile needs a committed npm lockfile for npm ci.")
        scripts = manifest.get("scripts", {})
        if not isinstance(scripts, dict):
            raise ValueError("The package.json scripts field must contain an object.")
        checks = [f"npm run {name}" for name in ("test", "typecheck", "lint")
                  if isinstance(scripts.get(name), str) and scripts[name].strip()]
        if not checks and isinstance(scripts.get("build"), str) and scripts["build"].strip():
            checks = ["npm run build"]
        if not checks:
            raise ValueError("Define a test, typecheck, lint, or build script in package.json, or configure checks manually.")
        return VerificationRecipe(["npm ci"], checks, ["node", "npm"])

    raise ValueError(f"Unknown verification profile: {profile}")


def verification_mutations(cfg, cwd: Path) -> list[str]:
    tracked = set(filter(None, git(cwd, "ls-files", "-z").stdout.split("\0")))
    return [p for p in changed_paths(cwd) if p in tracked or p not in cfg.verification_artifacts]


def collect_artifacts(cfg, cwd: Path, destination: Path) -> list[dict]:
    """Retain explicit check outputs; never follow links outside the worktree."""
    records = []
    for name in cfg.verification_artifacts:
        source = cwd / name
        record = {"source": name}
        if not source.resolve().is_relative_to(cwd.resolve()) or source.is_symlink():
            record["status"] = "rejected_path"
        elif not source.is_file():
            record["status"] = "missing"
        elif source.stat().st_size > 20 * 1024 * 1024:
            record["status"] = "too_large"
        else:
            data = source.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            destination.mkdir(parents=True, exist_ok=True)
            target = destination / (digest + source.suffix)
            target.write_bytes(data)
            record.update(status="retained", path=str(target.resolve()), sha256=digest, bytes=len(data))
        records.append(record)
    return records


def suggestions(repo: Path) -> list[str]:
    found = []
    package = repo / "package.json"
    if package.exists():
        scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
        for name in ("test", "lint", "build"):
            if name in scripts:
                found.append(f"npm run {name}")
    if (repo / "pytest.ini").exists() or ((repo / "pyproject.toml").exists() and (repo / "tests").is_dir()):
        found.append("python -m pytest")
    if (repo / "Cargo.toml").exists():
        found.append("cargo test")
    if (repo / "go.mod").exists():
        found.append("go test ./...")
    return found


def execute_checks(cfg, cwd: Path, env=None) -> dict:
    missing = [f"executable:{name}" for name in cfg.required_executables if not shutil.which(name)]
    missing += [f"environment:{name}" for name in cfg.required_env if not (env or os.environ).get(name)]
    setup = []
    checks = []
    if not missing:
        setup = run_checks(cfg.setup_commands, cwd, timeout=cfg.verification_timeout_seconds,
                           limit=cfg.evidence_max_chars, env=env)
        if all(c["exit_code"] == 0 and not c["timed_out"] for c in setup):
            checks = run_checks(cfg.verification_commands, cwd, timeout=cfg.verification_timeout_seconds,
                                limit=cfg.evidence_max_chars, env=env)
    # Explicit artifact paths may be newly generated, never edits to tracked files.
    mutation = verification_mutations(cfg, cwd)
    status = "PASS"
    if missing or any(c["exit_code"] or c["timed_out"] for c in setup) or mutation:
        status = "ENVIRONMENT_BLOCKED"
    elif any(c["exit_code"] or c["timed_out"] for c in checks):
        status = "FAIL"
    elif not checks:
        status = "UNVERIFIED"
    return {"status": status, "missing": missing, "setup": setup, "checks": checks,
            "mutated_paths": mutation, "commands": list(cfg.verification_commands)}


def baseline(repo: Path, cfg, commit: str, env=None) -> dict:
    path = repo.parent / f".{repo.name}-harbor-preflight-{uuid.uuid4().hex}"
    detached_worktree_add(repo, path, commit)
    try:
        result = execute_checks(cfg, path, env)
        result.update(commit=commit, suggestions=suggestions(path))
        return result
    finally:
        worktree_remove(repo, path, force=True)
