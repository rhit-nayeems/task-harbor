"""Import an operator-selected GitHub issue into the local backlog."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .issue_content import issue_text
from .models import IssueReference


ISSUE_URL = re.compile(r"https://github\.com/[a-z0-9-]+/[a-z0-9_.-]+/issues/[1-9][0-9]*/?", re.IGNORECASE | re.ASCII)
PROJECT_URL = re.compile(r"(https://github\.com/(?:orgs|users)/([a-zA-Z0-9-]+)/projects/([1-9][0-9]*))(?:/views/[1-9][0-9]*)?/?")


def _github_json(repo: Path, subject: str, *args: str, expect=dict):
    try:
        result = subprocess.run(
            ["gh", *args],
            cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1"}, timeout=30,
        )
    except FileNotFoundError as exc:
        raise ValueError("Install the GitHub CLI (gh) and run gh auth login first.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"GitHub {subject} lookup timed out. Retry the command.") from exc
    if result.returncode:
        raise ValueError(f"GitHub {subject} lookup failed: {result.stderr.strip() or 'check gh auth status and access'}")
    payload = json.loads(result.stdout)
    if not isinstance(payload, expect):
        raise ValueError(f"GitHub returned an invalid {subject} response.")
    return payload


def _issue_reference(issue: dict) -> IssueReference:
    issue_id, number, title, source_url = (issue.get(key) for key in ("id", "number", "title", "url"))
    if (not isinstance(issue_id, str) or not re.fullmatch(r"[A-Za-z0-9_+/=-]+", issue_id)
            or type(number) is not int or number < 1 or not isinstance(title, str)
            or not isinstance(source_url, str) or not ISSUE_URL.fullmatch(source_url)
            or source_url.rstrip("/").rsplit("/", 1)[-1] != str(number)):
        raise ValueError("GitHub returned an invalid issue record.")
    return IssueReference(f"github:{issue_id}", f"GH-{number}", title, source_url.rstrip("/"), issue_text(issue.get("body")))


def labeled_issues(repo: Path, label: str, *, limit: int) -> list[IssueReference]:
    """Open issues in the repository's GitHub remote that carry ``label``."""
    if not label.strip() or label.splitlines() != [label] or limit < 1:
        raise ValueError("Provide one label and a positive --limit.")
    issues = _github_json(repo, "issue list", "issue", "list", "--state", "open", "--label", label,
                          "--limit", str(limit), "--json", "id,number,title,url,body", expect=list)
    return [_issue_reference(issue) for issue in issues if isinstance(issue, dict)]


def open_pull_requests(repo: Path, *, limit: int = 200) -> list[dict]:
    """Titles and links of open pull requests, for duplicate checks. Read-only."""
    pulls = _github_json(repo, "pull request list", "pr", "list", "--state", "open", "--limit", str(limit),
                         "--json", "number,title,url", expect=list)
    return [{"number": pr["number"], "title": " ".join(pr["title"].split()), "url": pr["url"]}
            for pr in pulls if isinstance(pr, dict) and type(pr.get("number")) is int
            and isinstance(pr.get("title"), str) and isinstance(pr.get("url"), str)]


def fetch_issue(repo: Path, url: str) -> IssueReference:
    if not ISSUE_URL.fullmatch(url):
        raise ValueError("Provide a GitHub issue URL such as https://github.com/OWNER/REPO/issues/123.")
    return _issue_reference(_github_json(repo, "issue", "issue", "view", url.rstrip("/"), "--json", "id,number,title,url,body"))


def read_project_issues(repo: Path, url: str, *, limit: int, query: str = "") -> dict:
    parts = urlsplit(url)
    project = PROJECT_URL.fullmatch(f"{parts.scheme}://{parts.netloc}{parts.path}")
    if not project or any(character.isspace() for character in url):
        raise ValueError("Provide a GitHub Projects board URL such as https://github.com/orgs/OWNER/projects/1.")
    if limit < 1:
        raise ValueError("Provide a positive --limit.")
    canonical, owner, number = project.groups()
    command = ["project", "item-list", number, "--owner", owner, "--limit", str(limit), "--format", "json"]
    if query:
        command.append(f"--query={query}")
    result = _github_json(repo, "project", *command)
    items = result.get("items")
    if not isinstance(items, list):
        raise ValueError("GitHub returned an invalid project item list.")
    issues = []
    seen = set()
    for item in items:
        content = item.get("content") if isinstance(item, dict) else None
        if not isinstance(content, dict) or content.get("type") != "Issue":
            continue
        url, title = content.get("url"), content.get("title")
        if not isinstance(url, str) or not ISSUE_URL.fullmatch(url) or not isinstance(title, str):
            continue
        url = url.rstrip("/")
        if url.lower() not in seen:
            seen.add(url.lower())
            repository, _, issue_number = urlsplit(url).path.lstrip("/").rsplit("/", 2)
            issues.append({"url": url, "title": " ".join(title.split()), "repository": repository, "number": issue_number})
    total = result.get("totalCount")
    return {"url": canonical, "issues": issues, "fetched": len(items),
            "more": (total > len(items) if type(total) is int else len(items) >= limit)}


def project_issues(repo: Path, args) -> int:
    board = read_project_issues(repo, args.url, limit=args.limit, query=args.query)
    issues = [{"url": issue["url"], "title": issue["title"]} for issue in board["issues"]]
    if args.json:
        print(json.dumps(issues, indent=2))
    elif issues:
        for issue in issues:
            print(f"{issue['url']}  {issue['title']}")
    else:
        print("No accessible repository issues found in the selected project items.")
    return 0
