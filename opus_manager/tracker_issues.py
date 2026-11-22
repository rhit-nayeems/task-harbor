"""Read explicitly selected issues and add them to the local backlog."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import SplitResult, parse_qs, quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .github_issues import fetch_issue as fetch_github_issue
from .gitops import ensure_repo
from .issue_content import adf_text, issue_text
from .models import BacklogTask, IssueReference
from .offline import read_config
from .onboarding import append_task, new_task


LINEAR_PATH = re.compile(r"/(?:(?P<workspace>[a-zA-Z0-9_-]+)/)?issue/(?P<key>[a-zA-Z0-9_-]+-[1-9][0-9]*)(?:/[a-zA-Z0-9%._~-]+)?")
JIRA_HOST = re.compile(r"[a-z0-9-]+\.atlassian\.net")
JIRA_PATH = re.compile(r"/browse/([a-zA-Z][a-zA-Z0-9_]*-[1-9][0-9]*)")
GITLAB_PATH = re.compile(r"/((?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*/)+[a-zA-Z0-9_][a-zA-Z0-9_.-]*)/-(?:/issues|/work_items)/([1-9][0-9]*)")
AZURE_PATH = re.compile(r"/([a-zA-Z0-9-]+)/(?:[a-zA-Z0-9%.~_-]+/)?_workitems/edit/([1-9][0-9]*)", re.IGNORECASE)
SERVICENOW_NAV = "/now/nav/ui/classic/params/target/"
SHORTCUT_PATH = re.compile(r"/([a-zA-Z0-9_-]+)/story/([1-9][0-9]*)(?:/[a-zA-Z0-9%._~-]+)?")
ASANA_PATH = re.compile(r"/(?:0/[0-9]+/|1/[0-9]+/(?:project/[0-9]+/)?task/)([1-9][0-9]*)(?:/f)?")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _url_parts(url: str) -> SplitResult:
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.netloc or parts.netloc.lower() != parts.hostname
            or any(character.isspace() for character in url)):
        raise ValueError("Provide a full HTTPS tracker URL with no credentials or port.")
    return parts


def _request_json(provider: str, url: str, headers: dict[str, str], payload: dict | None = None) -> dict:
    if any(not value.isascii() or not value.isprintable() for value in headers.values()):
        raise ValueError(f"Check the {provider} credentials for invalid characters.")
    request = Request(url, data=json.dumps(payload).encode("utf-8") if payload is not None else None,
                      headers={"Accept": "application/json", **headers})
    try:
        with build_opener(_NoRedirect()).open(request, timeout=30) as response:
            body = response.read(2_000_001)
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise ValueError(f"{provider} issue lookup returned HTTP {status}. Check the issue URL and credentials.") from None
    except (URLError, TimeoutError):
        raise ValueError(f"Could not reach the {provider} issue API. Retry the import.") from None
    if len(body) > 2_000_000:
        raise ValueError(f"{provider} issue response exceeded the size limit.")
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError):
        raise ValueError(f"{provider} returned an invalid issue response.") from None
    if not isinstance(result, dict):
        raise ValueError(f"{provider} returned an invalid issue response.")
    return result


def _linear_issue(path: str) -> IssueReference:
    link = LINEAR_PATH.fullmatch(path)
    if not link:
        raise ValueError("Provide a Linear issue URL such as https://linear.app/WORKSPACE/issue/ENG-123.")
    token = os.environ.get("LINEAR_API_KEY")
    if not token:
        raise ValueError("Set LINEAR_API_KEY to import a Linear issue.")
    result = _request_json("Linear", "https://api.linear.app/graphql",
                           {"Authorization": token, "Content-Type": "application/json"}, {
        "query": "query Issue($id: String!) { issue(id: $id) { id title url description } }",
        "variables": {"id": link["key"].upper()},
    })
    data = result.get("data")
    issue = data.get("issue") if isinstance(data, dict) and not result.get("errors") else None
    if not isinstance(issue, dict):
        raise ValueError("Linear did not return an issue. Check the issue URL and workspace access.")
    source = _url_parts(issue["url"]) if isinstance(issue.get("url"), str) else None
    canonical = LINEAR_PATH.fullmatch(source.path.rstrip("/")) if source and source.hostname == "linear.app" else None
    if not canonical or (link["workspace"] and link["workspace"] != canonical["workspace"]):
        raise ValueError("Linear returned a different workspace. Use the current issue URL or credentials for its workspace.")
    issue_id, title = issue.get("id"), issue.get("title")
    if not isinstance(issue_id, str) or not re.fullmatch(r"[a-zA-Z0-9-]+", issue_id) or not isinstance(title, str):
        raise ValueError("Linear returned an invalid issue record.")
    return IssueReference(f"linear:{issue_id}", f"LIN-{canonical['key']}", title, f"https://linear.app{source.path}",
                          issue_text(issue.get("description")))


def _jira_issue(host: str, path: str) -> IssueReference:
    link = JIRA_PATH.fullmatch(path)
    if not link:
        raise ValueError("Provide a Jira Cloud issue URL such as https://SITE.atlassian.net/browse/ENG-123.")
    site = f"https://{host}"
    if os.environ.get("JIRA_URL", "").rstrip("/").lower() != site:
        raise ValueError(f"Set JIRA_URL to {site} to select the Jira site before using your credentials.")
    email, token = os.environ.get("JIRA_EMAIL"), os.environ.get("JIRA_API_TOKEN")
    if not email or not token:
        raise ValueError("Set JIRA_EMAIL and JIRA_API_TOKEN to import a Jira Cloud issue.")
    credentials = base64.b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")
    issue = _request_json("Jira", f"{site}/rest/api/3/issue/{link[1].upper()}?fields=summary,description",
                          {"Authorization": f"Basic {credentials}"})
    issue_id, key, fields = issue.get("id"), issue.get("key"), issue.get("fields")
    title = fields.get("summary") if isinstance(fields, dict) else None
    if (not isinstance(issue_id, str) or not re.fullmatch(r"[0-9]+", issue_id) or not isinstance(key, str)
            or not JIRA_PATH.fullmatch(f"/browse/{key}") or not isinstance(title, str)):
        raise ValueError("Jira returned an invalid issue record.")
    description = fields.get("description")
    body = adf_text(description).strip() if isinstance(description, dict) else issue_text(description)
    return IssueReference(f"jira:{host}:{issue_id}", f"JIRA-{key}", title, f"{site}/browse/{key}", body)


def _gitlab_issue(host: str, path: str) -> IssueReference:
    link = GITLAB_PATH.fullmatch(path)
    if not link:
        raise ValueError("Provide a GitLab issue URL such as https://gitlab.com/GROUP/PROJECT/-/issues/123.")
    site = f"https://{host}"
    project, number = link.groups()
    token = os.environ.get("GITLAB_TOKEN")
    headers = {"PRIVATE-TOKEN": token} if token else {}
    issue = _request_json("GitLab", f"{site}/api/v4/projects/{quote(project, safe='')}/issues/{number}", headers)
    issue_id, iid, title = issue.get("id"), issue.get("iid"), issue.get("title")
    if type(issue_id) is not int or issue_id < 1 or type(iid) is not int or str(iid) != number or not isinstance(title, str):
        raise ValueError("GitLab returned an invalid issue record.")
    return IssueReference(f"gitlab:{host}:{issue_id}", f"GL-{number}", title, f"{site}{path}",
                          issue_text(issue.get("description")))


def _azure_work_item(path: str) -> IssueReference:
    link = AZURE_PATH.fullmatch(path)
    if not link:
        raise ValueError("Provide an Azure Boards work item URL such as https://dev.azure.com/ORG/PROJECT/_workitems/edit/123.")
    organization, number = link[1].lower(), link[2]
    if os.environ.get("AZURE_DEVOPS_ORG", "").lower() != organization:
        raise ValueError(f"Set AZURE_DEVOPS_ORG to {organization} before importing from this organization.")
    token, pat = os.environ.get("AZURE_DEVOPS_TOKEN"), os.environ.get("AZURE_DEVOPS_PAT")
    if not token and not pat:
        raise ValueError("Set AZURE_DEVOPS_TOKEN or AZURE_DEVOPS_PAT to import an Azure Boards work item.")
    authorization = f"Bearer {token}" if token else "Basic " + base64.b64encode(f":{pat}".encode()).decode("ascii")
    site = f"https://dev.azure.com/{organization}"
    requested = "System.Title,System.TeamProject,System.Description,Microsoft.VSTS.Common.AcceptanceCriteria"
    item = _request_json("Azure Boards", f"{site}/_apis/wit/workitems/{number}?fields={requested}&api-version=7.1",
                         {"Authorization": authorization})
    fields = item.get("fields")
    title = fields.get("System.Title") if isinstance(fields, dict) else None
    project = fields.get("System.TeamProject") if isinstance(fields, dict) else None
    if type(item.get("id")) is not int or str(item["id"]) != number or not isinstance(title, str) or not isinstance(project, str) or not project:
        raise ValueError("Azure Boards returned an invalid work item record.")
    return IssueReference(f"azure:{organization}:{number}", f"ADO-{number}", title,
                          f"{site}/{quote(project, safe='')}/_workitems/edit/{number}",
                          issue_text(fields.get("System.Description"), html=True),
                          issue_text(fields.get("Microsoft.VSTS.Common.AcceptanceCriteria"), html=True))


def _servicenow_story(site: str, path: str, query: str) -> IssueReference:
    if path == "/nav_to.do":
        target = parse_qs(query).get("uri", [""])[0]
    elif path.startswith(SERVICENOW_NAV):
        target = unquote(path[len(SERVICENOW_NAV):])
    else:
        target = f"{path}?{query}"
    record = urlsplit(target)
    ids = parse_qs(record.query).get("sys_id", [])
    if record.scheme or record.netloc or record.path.lstrip("/") != "rm_story.do" or len(ids) != 1 or not re.fullmatch(r"[0-9a-fA-F]{32}", ids[0]):
        raise ValueError("Provide a ServiceNow Agile story link containing rm_story.do and its sys_id.")
    token = os.environ.get("SERVICENOW_TOKEN")
    if not token:
        raise ValueError("Set SERVICENOW_TOKEN to an OAuth access token for the selected instance.")
    story_id = ids[0].lower()
    requested = "sys_id,number,short_description,description,acceptance_criteria"
    response = _request_json("ServiceNow", f"{site}/api/now/table/rm_story/{story_id}?sysparm_fields={requested}",
                             {"Authorization": f"Bearer {token}"})
    story = response.get("result")
    if (not isinstance(story, dict) or story.get("sys_id") != story_id or not isinstance(story.get("short_description"), str)
            or not isinstance(story.get("number"), str) or not re.fullmatch(r"[A-Za-z0-9_-]+", story["number"])):
        raise ValueError("ServiceNow returned an invalid story record.")
    return IssueReference(f"servicenow:{urlsplit(site).hostname}:{story_id}", f"SN-{story['number']}",
                          story["short_description"], f"{site}/rm_story.do?sys_id={story_id}",
                          issue_text(story.get("description"), html=True), issue_text(story.get("acceptance_criteria"), html=True))


def _shortcut_story(path: str) -> IssueReference:
    link = SHORTCUT_PATH.fullmatch(path)
    if not link:
        raise ValueError("Provide a Shortcut story URL such as https://app.shortcut.com/WORKSPACE/story/123.")
    token = os.environ.get("SHORTCUT_API_TOKEN")
    if not token:
        raise ValueError("Set SHORTCUT_API_TOKEN to a Shortcut v4 token with read access.")
    workspace, number = link[1].lower(), link[2]
    response = _request_json("Shortcut", f"https://api.app.shortcut.com/api/v4/{workspace}/stories/{number}?fields=id,name,description",
                             {"Authorization": f"Bearer {token}"})
    story = response.get("entity")
    if (not isinstance(story, dict) or type(story.get("id")) is not int or str(story["id"]) != number
            or not isinstance(story.get("name"), str)):
        raise ValueError("Shortcut returned an invalid story record.")
    return IssueReference(f"shortcut:{workspace}:{number}", f"SC-{number}", story["name"], f"https://app.shortcut.com{path}",
                          issue_text(story.get("description")))


def _asana_task(path: str) -> IssueReference:
    link = ASANA_PATH.fullmatch(path)
    if not link:
        raise ValueError("Provide a full Asana task link copied from the task.")
    token = os.environ.get("ASANA_ACCESS_TOKEN")
    if not token:
        raise ValueError("Set ASANA_ACCESS_TOKEN to an Asana access token.")
    number = link[1]
    response = _request_json("Asana", f"https://app.asana.com/api/1.0/tasks/{number}?opt_fields=gid,name,permalink_url,notes",
                             {"Authorization": f"Bearer {token}"})
    task = response.get("data")
    if not isinstance(task, dict) or task.get("gid") != number or not isinstance(task.get("name"), str) or not isinstance(task.get("permalink_url"), str):
        raise ValueError("Asana returned an invalid task record.")
    source = _url_parts(task["permalink_url"])
    canonical = ASANA_PATH.fullmatch(source.path.rstrip("/")) if source.hostname == "app.asana.com" else None
    if not canonical or canonical[1] != number:
        raise ValueError("Asana returned a link for a different task.")
    return IssueReference(f"asana:{number}", f"ASANA-{number}", task["name"], f"https://app.asana.com{source.path}",
                          issue_text(task.get("notes")))


def fetch_tracker_issue(repo: Path, url: str) -> IssueReference:
    parts = _url_parts(url)
    host, path = parts.hostname, parts.path.rstrip("/")
    ensure_repo(repo)
    if host == "github.com":
        issue = fetch_github_issue(repo, f"https://{host}{path}")
    elif host == "linear.app":
        issue = _linear_issue(path)
    elif JIRA_HOST.fullmatch(host):
        issue = _jira_issue(host, path)
    elif host == "dev.azure.com":
        issue = _azure_work_item(path)
    elif host == "app.shortcut.com":
        issue = _shortcut_story(path)
    elif host == "app.asana.com":
        issue = _asana_task(path)
    elif f"https://{host}" == os.environ.get("SERVICENOW_URL", "").rstrip("/").lower():
        issue = _servicenow_story(f"https://{host}", path, parts.query)
    elif host.endswith(".service-now.com"):
        raise ValueError(f"Set SERVICENOW_URL to https://{host} to select the ServiceNow instance.")
    elif f"https://{host}" == os.environ.get("GITLAB_URL", "https://gitlab.com").rstrip("/").lower():
        issue = _gitlab_issue(host, path)
    else:
        raise ValueError("Unsupported tracker URL. See the issue tracker setup guide for supported URLs and instance settings.")

    return issue


def reviewed_issue_task(issue: IssueReference, criteria: list[str], *,
                        title: str | None = None, description: str = "") -> BacklogTask:
    stable_id = issue.source_id.removeprefix("github:")
    suffix = hashlib.sha256(stable_id.encode("utf-8")).hexdigest()[:12]
    task = new_task(f"{issue.task_prefix}-{suffix}", " ".join(issue.title.split()) if title is None else title, criteria)
    task.source_id = issue.source_id
    task.source_url = issue.url
    task.description = description.strip() or None
    return task


def queue_reviewed_issue(repo: Path, issue: IssueReference, criteria: list[str], *,
                         title: str | None = None, description: str = "") -> tuple[str, bool, Path]:
    backlog = repo / read_config(repo).backlog_file
    task = reviewed_issue_task(issue, criteria, title=title, description=description)
    task_id, added = append_task(backlog, task, repo=repo)
    return task_id, added, backlog


def queue_issue(repo: Path, url: str, criteria: list[str]) -> tuple[str, bool, Path]:
    return queue_reviewed_issue(repo, fetch_tracker_issue(repo, url), criteria)


def _matching_pull_request(title: str, pulls: list[dict]) -> dict | None:
    from .roadmap_intake import DUPLICATE_THRESHOLD, similarity
    scored = [(similarity(title, pr["title"]), pr) for pr in pulls]
    score, pr = max(scored, key=lambda item: item[0], default=(0, None))
    return pr if score >= DUPLICATE_THRESHOLD else None


def _open_pulls_or_none(repo: Path) -> list[dict] | None:
    from .github_issues import open_pull_requests
    try:
        return open_pull_requests(repo)
    except ValueError:
        return None  # Duplicate checks are advisory; intake still works without GitHub access.


def import_issue(repo: Path, url: str, criteria: list[str]) -> int:
    issue = fetch_tracker_issue(repo, url)
    if issue.url.startswith("https://github.com/") and (pulls := _open_pulls_or_none(repo)):
        if pr := _matching_pull_request(issue.title, pulls):
            print(f"Note: open pull request #{pr['number']} looks similar: {pr['title']} ({pr['url']})")
    task_id, added, backlog = queue_reviewed_issue(repo, issue, criteria)
    if added:
        print(f"Imported {task_id} into {backlog}. Review the task before starting a run.")
    else:
        print(f"This issue is already in the backlog as {task_id}.")
    return 0


def linear_labeled_issues(label: str, *, limit: int) -> list[IssueReference]:
    """Open (not completed or canceled) Linear issues with ``label``."""
    token = os.environ.get("LINEAR_API_KEY")
    if not token:
        raise ValueError("Set LINEAR_API_KEY to import Linear issues.")
    if not label.strip() or label.splitlines() != [label] or not 0 < limit <= 250:
        raise ValueError("Provide one label and a --limit from 1 to 250.")
    result = _request_json("Linear", "https://api.linear.app/graphql",
                           {"Authorization": token, "Content-Type": "application/json"}, {
        "query": "query Labeled($label: String!, $first: Int!) { issues(first: $first, filter: { "
                 "labels: { name: { eq: $label } }, state: { type: { nin: [\"completed\", \"canceled\"] } } }) "
                 "{ nodes { id title url description } } }",
        "variables": {"label": label, "first": limit},
    })
    data = result.get("data") if not result.get("errors") else None
    nodes = ((data or {}).get("issues") or {}).get("nodes") if isinstance(data, dict) else None
    if not isinstance(nodes, list):
        raise ValueError("Linear did not return an issue list. Check the label and workspace access.")
    issues = []
    for node in nodes:
        url = node.get("url") if isinstance(node, dict) else None
        source = _url_parts(url) if isinstance(url, str) else None
        link = LINEAR_PATH.fullmatch(source.path.rstrip("/")) if source and source.hostname == "linear.app" else None
        issue_id, title = (node.get("id"), node.get("title")) if isinstance(node, dict) else (None, None)
        if not link or not isinstance(issue_id, str) or not re.fullmatch(r"[a-zA-Z0-9-]+", issue_id) or not isinstance(title, str):
            raise ValueError("Linear returned an invalid issue record.")
        issues.append(IssueReference(f"linear:{issue_id}", f"LIN-{link['key']}", title, f"https://linear.app{source.path}",
                                     issue_text(node.get("description"))))
    return issues


def import_labeled_issues(repo: Path, label: str, *, limit: int = 50, tracker: str = "github",
                          collect: list[str] | None = None) -> int:
    """Queue every open issue with ``label`` whose body states acceptance criteria.

    Run it on a schedule (cron or Task Scheduler) to pick up newly labeled issues without
    a webhook relay. Issues already queued, lacking criteria, or matching an open pull
    request are reported and skipped.
    """
    from .github_issues import labeled_issues
    from .issue_content import issue_draft
    ensure_repo(repo)
    issues = labeled_issues(repo, label, limit=limit) if tracker == "github" else linear_labeled_issues(label, limit=limit)
    pulls = _open_pulls_or_none(repo)
    added_count = 0
    for issue in issues:
        draft = issue_draft(issue)
        name = (f"#{issue.url.rsplit('/', 1)[-1]}" if tracker == "github" else issue.task_prefix.removeprefix("LIN-")) + f" {draft['title']}"
        if pulls and (pr := _matching_pull_request(issue.title, pulls)):
            print(f"Skipped {name}: open pull request #{pr['number']} looks like the same work ({pr['url']}).")
            continue
        if not draft["criteria"]:
            print(f"Skipped {name}: add an 'Acceptance criteria' list to the issue, or import it with --accept.")
            continue
        task_id, added, _ = queue_reviewed_issue(repo, issue, draft["criteria"], title=draft["title"],
                                                 description=draft["description"])
        if added:
            added_count += 1
            if collect is not None:
                collect.append(task_id)
            print(f"Queued {task_id}: {draft['title']}")
    already = len(issues) - added_count
    print(f"{added_count} queued from {len(issues)} open {'GitHub' if tracker == 'github' else 'Linear'} issues labeled '{label}'"
          + (f"; {already} skipped or already queued." if already else "."))
    if pulls is None:
        print("Open pull requests could not be checked for duplicates.")
    return 0
