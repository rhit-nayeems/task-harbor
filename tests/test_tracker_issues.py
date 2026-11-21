import base64
import io
import json
from urllib.error import HTTPError

import pytest

from opus_manager import tracker_issues
from opus_manager.backlog import parse_backlog
from opus_manager.cli import main
from test_orchestrator_integration import init_repo


@pytest.mark.parametrize(("url", "endpoint", "result", "source_id", "source_url", "headers", "env"), [
    ("https://linear.app/team/issue/ENG-3/old-title", "https://api.linear.app/graphql",
     {"data": {"issue": {"id": "1111-abcd", "title": "Handle café searches", "url": "https://linear.app/team/issue/ENG-8/current-title"}}},
     "linear:1111-abcd", "https://linear.app/team/issue/ENG-8/current-title", {"Authorization": "linear-test"},
     {"LINEAR_API_KEY": "linear-test"}),
    ("https://work.atlassian.net/browse/APP-3?from=board", "https://work.atlassian.net/rest/api/3/issue/APP-3?fields=summary,description",
     {"id": "10042", "key": "APP-4", "fields": {"summary": "Handle café searches"}},
     "jira:work.atlassian.net:10042", "https://work.atlassian.net/browse/APP-4",
     {"Authorization": "Basic " + base64.b64encode(b"test@example.com:jira-test").decode("ascii")},
     {"JIRA_URL": "https://work.atlassian.net", "JIRA_EMAIL": "test@example.com", "JIRA_API_TOKEN": "jira-test"}),
    ("https://gitlab.example.com/team/sub/app/-/issues/3#note_1", "https://gitlab.example.com/api/v4/projects/team%2Fsub%2Fapp/issues/3",
     {"id": 987, "iid": 3, "title": "Handle café searches"},
     "gitlab:gitlab.example.com:987", "https://gitlab.example.com/team/sub/app/-/issues/3", {"Private-token": "gitlab-test"},
     {"GITLAB_URL": "https://gitlab.example.com", "GITLAB_TOKEN": "gitlab-test"}),
    ("https://gitlab.com/team/app/-/work_items/3", "https://gitlab.com/api/v4/projects/team%2Fapp/issues/3",
     {"id": 987, "iid": 3, "title": "Handle café searches"},
     "gitlab:gitlab.com:987", "https://gitlab.com/team/app/-/work_items/3", {}, {}),
    ("https://dev.azure.com/Example/Old%20Team/_workitems/edit/42",
     "https://dev.azure.com/example/_apis/wit/workitems/42?fields=System.Title,System.TeamProject,System.Description,Microsoft.VSTS.Common.AcceptanceCriteria&api-version=7.1",
     {"id": 42, "fields": {"System.Title": "Handle café searches", "System.TeamProject": "New Team"}},
     "azure:example:42", "https://dev.azure.com/example/New%20Team/_workitems/edit/42", {"Authorization": "Bearer azure-test"},
     {"AZURE_DEVOPS_ORG": "example", "AZURE_DEVOPS_TOKEN": "azure-test"}),
    ("https://work.service-now.com/now/nav/ui/classic/params/target/rm_story.do%3Fsys_id%3D0123456789abcdef0123456789abcdef",
     "https://work.service-now.com/api/now/table/rm_story/0123456789abcdef0123456789abcdef?sysparm_fields=sys_id,number,short_description,description,acceptance_criteria",
     {"result": {"sys_id": "0123456789abcdef0123456789abcdef", "number": "STRY001", "short_description": "Handle café searches"}},
     "servicenow:work.service-now.com:0123456789abcdef0123456789abcdef",
     "https://work.service-now.com/rm_story.do?sys_id=0123456789abcdef0123456789abcdef", {"Authorization": "Bearer snow-test"},
     {"SERVICENOW_URL": "https://work.service-now.com", "SERVICENOW_TOKEN": "snow-test"}),
    ("https://app.shortcut.com/example/story/42/current-title", "https://api.app.shortcut.com/api/v4/example/stories/42?fields=id,name,description",
     {"entity": {"id": 42, "name": "Handle café searches"}}, "shortcut:example:42", "https://app.shortcut.com/example/story/42/current-title",
     {"Authorization": "Bearer shortcut-test"}, {"SHORTCUT_API_TOKEN": "shortcut-test"}),
    ("https://app.asana.com/0/2/42/f", "https://app.asana.com/api/1.0/tasks/42?opt_fields=gid,name,permalink_url,notes",
     {"data": {"gid": "42", "name": "Handle café searches", "permalink_url": "https://app.asana.com/1/12/task/42"}},
     "asana:42", "https://app.asana.com/1/12/task/42", {"Authorization": "Bearer asana-test"},
     {"ASANA_ACCESS_TOKEN": "asana-test"}),
])
def test_import_from_tracker_uses_canonical_identity(tmp_path, monkeypatch, url, endpoint, result, source_id, source_url, headers, env):
    repo = tmp_path / "repo"
    init_repo(repo)
    for key in ("LINEAR_API_KEY", "JIRA_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "GITLAB_URL", "GITLAB_TOKEN",
                "AZURE_DEVOPS_ORG", "AZURE_DEVOPS_TOKEN", "AZURE_DEVOPS_PAT", "SERVICENOW_URL", "SERVICENOW_TOKEN",
                "SHORTCUT_API_TOKEN", "ASANA_ACCESS_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    class Opener:
        def open(self, request, *, timeout):
            assert request.full_url == endpoint and timeout == 30
            for key, value in headers.items():
                assert request.headers[key] == value
            if source_id.startswith("linear:"):
                assert request.get_method() == "POST"
                assert json.loads(request.data)["variables"] == {"id": "ENG-3"}
            else:
                assert request.get_method() == "GET"
            return io.BytesIO(json.dumps(result).encode("utf-8"))

    def opener(handler):
        assert handler.redirect_request(None, None, 302, None, {}, "https://other.example") is None
        return Opener()

    monkeypatch.setattr(tracker_issues, "build_opener", opener)
    body = "Tracker details"
    if source_id.startswith("linear:"):
        result["data"]["issue"]["description"] = body
    elif source_id.startswith("jira:"):
        result["fields"]["description"] = {"type": "doc", "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": body}]}
        ]}
    elif source_id.startswith("azure:"):
        result["fields"].update({"System.Description": f"<p>{body}</p>",
                                 "Microsoft.VSTS.Common.AcceptanceCriteria": "<p>Report matches records</p>"})
    elif source_id.startswith("servicenow:"):
        result["result"].update(description=body, acceptance_criteria="Report matches records")
    elif source_id.startswith("shortcut:"):
        result["entity"]["description"] = body
    elif source_id.startswith("asana:"):
        result["data"]["notes"] = body
    else:
        result["description"] = body
    issue = tracker_issues.fetch_tracker_issue(repo, url)
    assert issue.description == body
    if source_id.startswith(("azure:", "servicenow:")):
        assert issue.acceptance == "Report matches records"
    command = ["--repo", str(repo), "import-issue", url, "--accept"]
    assert main([*command, "Original acceptance criterion"]) == 0
    backlog = repo / "BACKLOG.md"
    saved = backlog.read_bytes()
    assert main([*command, "New criterion"]) == 0
    assert backlog.read_bytes() == saved
    task, = [task for task in parse_backlog(backlog).values() if task.source_id]
    assert (task.source_id, task.source_url, task.title) == (source_id, source_url, "Handle café searches")
    assert task.acceptance_criteria == ["Original acceptance criterion"]


def test_import_rejects_unconfigured_hosts_and_failed_requests(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    init_repo(repo)
    monkeypatch.setenv("JIRA_URL", "https://allowed.atlassian.net")
    monkeypatch.setenv("GITLAB_URL", "https://gitlab.example.com")
    monkeypatch.setenv("LINEAR_API_KEY", "test-secret")
    monkeypatch.setenv("AZURE_DEVOPS_ORG", "allowed")
    monkeypatch.setenv("SERVICENOW_URL", "https://allowed.service-now.com")
    requests = []

    class Opener:
        def open(self, request, *, timeout):
            requests.append(request.full_url)
            raise HTTPError(request.full_url, 302, "redirect", {}, io.BytesIO(b"https://other.example"))

    monkeypatch.setattr(tracker_issues, "build_opener", lambda _: Opener())
    prefix = ["--repo", str(repo), "import-issue"]
    accept = ["--accept", "Tests pass"]
    backlog = (repo / "BACKLOG.md").read_bytes()
    assert main([*prefix, "https://other.atlassian.net/browse/APP-3", *accept]) == 2
    assert main([*prefix, "https://other.example/group/app/-/issues/3", *accept]) == 2
    assert main([*prefix, "https://dev.azure.com/other/project/_workitems/edit/42", *accept]) == 2
    assert main([*prefix, "https://other.service-now.com/rm_story.do?sys_id=0123456789abcdef0123456789abcdef", *accept]) == 2
    assert not requests
    assert main([*prefix, "https://linear.app/team/issue/ENG-3", *accept]) == 2
    assert requests == ["https://api.linear.app/graphql"]
    assert (repo / "BACKLOG.md").read_bytes() == backlog
    stderr = capsys.readouterr().err
    assert "HTTP 302" in stderr and "test-secret" not in stderr


def test_linear_label_import_queues_open_issues_with_criteria(tmp_path, monkeypatch, capsys):
    from opus_manager import github_issues
    repo = tmp_path / "repo"
    init_repo(repo)
    nodes = [
        {"id": "aaaa-1111", "title": "Show a message for empty search", "url": "https://linear.app/team/issue/ENG-5/empty",
         "description": "Acceptance criteria:\n- An empty search shows a message"},
        {"id": "bbbb-2222", "title": "Polish settings", "url": "https://linear.app/team/issue/ENG-6/polish", "description": ""},
    ]
    requests = []

    def request_json(provider, url, headers, payload=None):
        requests.append(payload)
        assert provider == "Linear" and headers["Authorization"] == "linear-test"
        return {"data": {"issues": {"nodes": nodes}}}

    monkeypatch.setattr(tracker_issues, "_request_json", request_json)
    monkeypatch.setattr(github_issues, "_github_json", lambda *args, **kwargs: [])
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    prefix = ["--repo", str(repo), "import-issue", "--label", "harbor", "--tracker", "linear"]
    assert main(prefix) == 2
    assert "LINEAR_API_KEY" in capsys.readouterr().err
    monkeypatch.setenv("LINEAR_API_KEY", "linear-test")
    assert main(prefix) == 0
    out = capsys.readouterr().out
    assert requests[0]["variables"] == {"label": "harbor", "first": 50}
    assert "Skipped ENG-6 Polish settings: add an 'Acceptance criteria' list" in out
    assert "1 queued from 2 open Linear issues labeled 'harbor'" in out
    task, = [t for t in parse_backlog(repo / "BACKLOG.md").values() if t.source_id]
    assert task.source_id == "linear:aaaa-1111" and task.acceptance_criteria == ["An empty search shows a message"]
