"""Publish one completed task as a draft pull request."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from .gitops import git, run
from .offline import read_config
from .preflight import baseline
from .reporting import draft_pr_body, run_report
from .state import load_state


GITHUB_REMOTE = re.compile(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+?)(?:\.git)?/?")
COMMIT = re.compile(r"[0-9a-f]{40}")


def _gh(repo: Path, *args: str):
    try:
        result = subprocess.run(["gh", *args], cwd=repo, timeout=45, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1"})
    except FileNotFoundError as exc:
        raise ValueError("Install the GitHub CLI and sign in with gh auth login.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("GitHub CLI timed out. Retry to check for an existing draft.") from exc
    if result.returncode:
        raise ValueError(result.stderr.strip() or "GitHub CLI request failed.")
    return json.loads(result.stdout)


def _existing_pr(repo: Path, slug: str, branch: str, base: str, candidate: str) -> str | None:
    owner = slug.split("/", 1)[0]
    prs = _gh(repo, "api", "--method", "GET", f"repos/{slug}/pulls", "-f", "state=all", "-f", f"head={owner}:{branch}")
    if not prs:
        return None
    if len(prs) == 1:
        pr = prs[0]
        if (pr["head"]["sha"] == candidate and (pr["head"].get("repo") or {}).get("full_name", "").lower() == slug.lower()
                and pr["base"]["ref"] == base
                and pr["state"] == "open" and pr["draft"]):
            return pr["html_url"]
    raise ValueError("A pull request already uses this publication branch with a different head, base, or status.")


def _publication_commit(repo: Path, base: str, patch_base: str, checkpoint: str, paths: list[str], title: str,
                        *, parent: str | None = None) -> str:
    if git(repo, "diff", "--quiet", patch_base, base, "--", *paths, check=False).code:
        raise ValueError("Other project changes are present in the task's starting tree. Start a fresh run from the target base.")
    patch = subprocess.run(["git", "diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-renames",
                            "--no-color", "--src-prefix=a/", "--dst-prefix=b/",
                            patch_base, checkpoint, "--", *paths], cwd=repo, check=False, capture_output=True, timeout=120)
    if patch.returncode or not patch.stdout:
        raise ValueError("The saved task checkpoint has no publishable patch or its patch could not be read.")
    name, email, date = git(repo, "show", "-s", "--format=%an%x00%ae%x00%aI", checkpoint).stdout.split("\0")
    with tempfile.TemporaryDirectory() as directory:
        patch_file = Path(directory) / "task.patch"
        patch_file.write_bytes(patch.stdout)
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(directory) / "index"),
               "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date,
               "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email, "GIT_COMMITTER_DATE": date}
        run(["git", "read-tree", base], repo, env=env)
        run(["git", "apply", "--cached", "--binary", "--whitespace=nowarn", str(patch_file)], repo, env=env)
        tree = run(["git", "write-tree"], repo, env=env).stdout
        return run(["git", "-c", "commit.gpgsign=false", "commit-tree", tree, "-p", parent or base, "-m", title], repo, env=env).stdout


def _task_commit(repo: Path, config, base: str, task: dict, *, parent: str | None = None) -> str:
    checkpoint = task["checkpoint"]
    patch_base = task["evidence"].get("changes", {}).get("base_commit", "")
    if not all(isinstance(value, str) and COMMIT.fullmatch(value) for value in (checkpoint, patch_base, base)):
        raise ValueError("Publication requires valid saved Git commit IDs.")
    if task["evidence"].get("verdict") != "PASS":
        raise ValueError("Publication requires recorded passing task QA.")
    paths = [".", f":(top,exclude,literal){config.backlog_file}", f":(top,exclude,literal){config.manager_dir}"]
    title = " ".join(task["title"].split())
    return _publication_commit(repo, base, patch_base, checkpoint, paths, title, parent=parent)


def initial_draft_head(repo: Path, config, base: str, task, evidence: dict) -> str:
    """Reconstruct the deterministic initial publication commit for older saved runs."""
    return _task_commit(repo, config, base,
                        {"title": task.title, "checkpoint": task.checkpoint_commit, "evidence": evidence})


def _revision_pr(repo: Path, slug: str, branch: str, base: str, url: str, allowed_heads: set[str]) -> None:
    match = re.fullmatch(rf"https://github\.com/{re.escape(slug)}/pull/([1-9][0-9]*)", url, re.IGNORECASE)
    if not match:
        raise ValueError("The saved draft PR URL does not match the approved GitHub repository.")
    pr = _gh(repo, "api", "--method", "GET", f"repos/{slug}/pulls/{match[1]}")
    if not isinstance(pr, dict) or not isinstance(pr.get("html_url"), str):
        raise ValueError("GitHub returned an invalid draft PR record.")
    remote_head = pr.get("head") or {}
    if (pr["html_url"].lower() != url.lower()
            or pr.get("state") != "open" or pr.get("draft") is not True
            or (pr.get("base") or {}).get("ref") != base or remote_head.get("ref") != branch
            or (remote_head.get("repo") or {}).get("full_name", "").lower() != slug.lower()
            or remote_head.get("sha") not in allowed_heads):
        raise ValueError("The draft PR is no longer open at a Harbor-owned head and the approved base. Inspect the draft before retrying.")


def _remote_refs(repo: Path, url: str, *refs: str) -> dict[str, str]:
    entries = git(repo, "ls-remote", "--refs", url, *refs).stdout.splitlines()
    return {ref: sha for sha, ref in (entry.split("\t", 1) for entry in entries)}


def publish_pr(repo: Path, args) -> int:
    print(publish_task(repo, args.run_id, args.task, args.base, args.remote))
    return 0


def publication_target(repo: Path, remote: str, base: str) -> tuple[str, str]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", remote):
        raise ValueError("Provide a configured Git remote name, such as origin.")
    base_ref = f"refs/heads/{base}"
    git(repo, "check-ref-format", base_ref)
    remote_urls = git(repo, "remote", "get-url", "--push", "--all", remote).stdout.splitlines()
    match = GITHUB_REMOTE.fullmatch(remote_urls[0]) if len(remote_urls) == 1 else None
    if not match:
        raise ValueError("Publication requires one github.com push URL using HTTPS or SSH.")
    return remote_urls[0], match[1]


def publish_task(repo: Path, run_id: str, task_id: str, base: str, remote: str, *, expected_repository: str | None = None,
                 check_stop: Callable[[], None] | None = None, record_head: Callable[[str, str], None] | None = None) -> str:
    if git(repo, "rev-parse", "--show-prefix").stdout:
        raise ValueError("Run publication from the repository root or pass it with --repo.")
    cfg = read_config(repo)
    run_dir = repo / cfg.manager_dir / "runs" / run_id
    state = load_state(run_dir / "state.json")
    report = run_report(run_dir)
    body = draft_pr_body(report, task_id, include_local_details=False)
    task = next(item for item in report["tasks"] if item["id"] == task_id)
    remote_url, slug = publication_target(repo, remote, base)
    source = re.fullmatch(rf"https://github\.com/{re.escape(slug)}/issues/([1-9][0-9]*)", task.get("source_url") or "", re.I)
    if source:
        # GitHub links the issue to the pull request and closes it when the pull request merges.
        body += f"\nResolves #{source[1]}\n"
    if expected_repository and slug.lower() != expected_repository.lower():
        raise ValueError("The push remote no longer matches the repository approved for draft publication.")
    if expected_repository:
        recipe = json.loads((run_dir / "baseline.json").read_text(encoding="utf-8"))["recipe"]
        cfg = replace(cfg, setup_commands=recipe["setup"], verification_commands=recipe["checks"],
                      required_env=recipe["env"], required_executables=recipe["executables"],
                      verification_artifacts=recipe["artifacts"], verification_timeout_seconds=recipe["timeout"])
    base_ref = f"refs/heads/{base}"

    key = hashlib.sha256(task_id.encode()).hexdigest()[:16]
    branch = f"task-harbor/{run_id}/{key}"
    head_ref = f"refs/heads/{branch}"
    if head_ref == base_ref:
        raise ValueError("The target base cannot be the publication branch.")
    title = " ".join(task["title"].split())
    updating = state.draft_pr_update_pending
    previous = state.draft_pr_head if updating else None
    if updating and (expected_repository is None or not isinstance(previous, str) or not COMMIT.fullmatch(previous) or not state.draft_pr_url
                     or state.delegated_task != task_id or base != state.draft_pr_base or remote != state.draft_pr_remote):
        raise ValueError("Resume the saved delegation with its approved destination to update the draft PR.")
    if previous and git(repo, "cat-file", "-e", f"{previous}^{{commit}}", check=False).code:
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", remote_url, head_ref)
    candidate = _task_commit(repo, cfg, state.base_commit, task, parent=previous)
    if updating:
        _revision_pr(repo, slug, branch, base, state.draft_pr_url, {previous, candidate})
    else:
        existing = _existing_pr(repo, slug, branch, base, candidate)
        if existing:
            if record_head:
                record_head(candidate, task["checkpoint"])
            return existing

    refs = _remote_refs(repo, remote_url, base_ref, head_ref)
    if refs.get(base_ref) != state.base_commit:
        raise ValueError("The remote base differs from this run's starting commit. Start a fresh run from the target base.")
    if refs.get(head_ref) not in (previous, candidate):
        raise ValueError("The publication branch already exists at a different commit.")

    contract = task["contract"]
    commands = [*cfg.verification_commands, *contract.get("reproduction_commands", [])]
    for checks in contract.get("acceptance_checks", {}).values():
        commands.extend(checks)
    result = baseline(repo, replace(cfg, verification_commands=list(dict.fromkeys(commands))), candidate)
    if result["status"] != "PASS":
        raise ValueError(f"Publication checks returned {result['status']}. Run the project checks before retrying.")

    checks = "\n".join(f"- Check {i} exited successfully." for i, _ in enumerate(result["checks"], 1))
    body += (f"\n## Publication checks\n\n**PR head** {candidate}\n\n{checks}\n\n"
             "The PR head contains the task patch based on the target branch. The task QA and human review above refer to the original checkpoint.\n")
    if check_stop:
        check_stop()
    if refs.get(head_ref) != candidate:
        if updating:
            _revision_pr(repo, slug, branch, base, state.draft_pr_url, {previous})
            current_refs = _remote_refs(repo, remote_url, base_ref, head_ref)
            if current_refs.get(base_ref) != state.base_commit or current_refs.get(head_ref) != previous:
                raise ValueError("The GitHub base or draft branch changed during verification. Inspect the draft before retrying.")
        # The candidate is a direct descendant of the saved head during revision.
        # The exact lease checks for a concurrent update or branch deletion.
        git(repo, "push", "--no-follow-tags", f"--force-with-lease={head_ref}:{previous or ''}",
            remote_url, f"{candidate}:{head_ref}")
    confirmed = _remote_refs(repo, remote_url, base_ref, head_ref)
    if confirmed.get(base_ref) != state.base_commit or confirmed.get(head_ref) != candidate:
        raise ValueError("The GitHub base or publication branch changed before the draft could be confirmed.")
    if check_stop:
        check_stop()
    if updating:
        _revision_pr(repo, slug, branch, base, state.draft_pr_url, {candidate})
        if record_head:
            record_head(candidate, task["checkpoint"])
        return state.draft_pr_url
    with tempfile.TemporaryDirectory() as directory:
        body_file = Path(directory) / "body.md"
        body_file.write_text(body, encoding="utf-8")
        try:
            pr = _gh(repo, "api", "--method", "POST", f"repos/{slug}/pulls", "-f", f"head={branch}",
                     "-f", f"base={base}", "-f", f"title={title}", "-F", f"body=@{body_file}", "-F", "draft=true")
        except ValueError:
            existing = _existing_pr(repo, slug, branch, base, candidate)
            if existing:
                if record_head:
                    record_head(candidate, task["checkpoint"])
                return existing
            raise
    if pr["head"]["sha"] != candidate or pr["base"]["ref"] != base or not pr["draft"]:
        raise ValueError(f"GitHub returned a draft with unexpected publication details. Inspect {pr['html_url']}.")
    if record_head:
        record_head(candidate, task["checkpoint"])
    return pr["html_url"]
