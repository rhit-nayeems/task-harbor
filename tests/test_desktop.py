import json
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from opus_manager.backlog import parse_backlog, render_backlog
from opus_manager.config import Config
from opus_manager.desktop import Workspace, WorkspaceServer, _last_project
from opus_manager.gitops import git
from opus_manager.models import BacklogTask, IssueReference, TaskStatus
from opus_manager.onboarding import demo
from opus_manager.offline import read_config
from opus_manager.orchestrator import Orchestrator
from opus_manager.state import load_state, save_state


# Each workspace request runs git commands; allow for a slow, loaded Windows CI runner.
TIMEOUT = 60


def request(server, path="/api/workspace", *, payload=None, auth=True, origin=None):
    headers = {"X-Harbor-Token": server.token} if auth else {}
    if payload is not None:
        headers.update({"Content-Type": "application/json", "Origin": origin or server.url})
    body = json.dumps(payload).encode() if payload is not None else None
    with urlopen(Request(server.url + path, data=body, headers=headers), timeout=TIMEOUT) as response:
        return json.load(response)


def test_workspace_projects_saved_evidence_and_guards_actions(tmp_path):
    project = tmp_path / "relay"
    assert demo(project) == 0
    with WorkspaceServer(None) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with urlopen(server.url, timeout=TIMEOUT) as response:
                html = response.read().decode()
                assert server.token in html and "/app.js" in html

            sample = request(server, "/api/workspace?task=REL-131")
            assert sample["demo"] and sample["detail"]["id"] == "REL-131"
            action = {"action": "open-project", "path": str(project)}
            for headers in ({"auth": False}, {"origin": "https://example.test"}):
                with pytest.raises(HTTPError) as denied:
                    request(server, "/api/action", payload=action, **headers)
                assert denied.value.code == 403
            assert request(server)["demo"]
            server.workspace.pick_folder = lambda _: None
            assert request(server, "/api/action", payload={"action": "pick-project"}) == {"cancelled": True}
            request(server, "/api/action", payload=action)
            snapshot = request(server)
            assert not snapshot["demo"]
            task = snapshot["detail"]
            assert task["category"] == "review" and task["can_review"]
            assert task["edit_revision"] is None
            with pytest.raises(HTTPError) as edit_started:
                request(server, "/api/action", payload={"action": "edit-ticket", "task": task["id"],
                        "title": "New title", "description": "", "criteria": ["New criterion."]})
            assert edit_started.value.code == 400 and "before work starts" in edit_started.value.read().decode()
            assert task["evidence_commit"] == task["checkpoint"]
            assert task["checks"][0]["exit_code"] == 0
            assert task["files"][0]["path"] == "search.py"
            feedback = {"action": "feedback", "task": task["id"], "run": task["run_id"], "checkpoint": task["checkpoint"],
                        "outcome": "accepted", "minutes": 3.5, "note": "-- good coverage"}
            request(server, "/api/action", payload=feedback)
            reviewed = request(server)["detail"]
            assert reviewed["category"] == "done" and reviewed["review"] == "accepted"
            assert reviewed["reviews"][0]["note"] == "-- good coverage"

            state_file = project / ".manager/runs/demo-001/state.json"
            state = load_state(state_file)
            state.tasks[task["id"]].checkpoint_commit = "b" * 40
            save_state(state_file, state)
            with pytest.raises(HTTPError) as stale:
                request(server, "/api/action", payload=feedback)
            assert stale.value.code == 400 and "current completed checkpoint" in stale.value.read().decode()
            changed = request(server)["detail"]
            assert changed["category"] == "review" and changed["review"] is None and not changed["can_review"]
            assert changed["reviews"][0]["checkpoint"] == task["checkpoint"]
        finally:
            server.shutdown()
            thread.join()


def test_workspace_saves_answers_only_for_current_open_questions(tmp_path):
    project = tmp_path / "relay"
    assert demo(project) == 0
    path = project / ".manager/runs/demo-001/state.json"
    state = load_state(path)
    task = state.tasks["BUG-001"]
    task.status = TaskStatus.PLAN_REVIEW
    task.blocked_reason = "Clarification required"
    question = "Keep the first word for nonempty input?"
    task.metadata.update(contract={"questions": {"Q-1": question}}, blocked_kind="clarification")
    save_state(path, state)
    workspace = Workspace(project)
    assert workspace.snapshot(task.task_id)["detail"]["questions"] == {"Q-1": question}
    answer = {"action": "answer", "task": task.task_id, "run": state.run_id, "question": "Q-1",
              "text": "- Preserve existing behavior", "expected_question": "An earlier version of the question"}
    with pytest.raises(ValueError, match="question changed"):
        workspace.action(answer)
    answer["expected_question"] = question
    workspace.action(answer)
    details = workspace.snapshot(task.task_id)["detail"]
    assert details["questions"] == {} and details["blocked"] is None
    assert details["contract"]["answers"] == {"Q-1": answer["text"]}
    assert details["events"][-1]["kind"] == "OPERATOR_ANSWER"
    with pytest.raises(ValueError, match="was answered"):
        workspace.action(answer)


def test_workspace_dispatches_only_the_confirmed_brief(tmp_path, monkeypatch):
    project = tmp_path / "relay"
    assert demo(project) == 0
    task = BacklogTask("BUG-002", "Keep the original query", acceptance_criteria=["Preserve the query."],
                       source_label="Roadmap.md · Phase 1 · Line 7")
    render_backlog(project / "BACKLOG.md", {task.task_id: task})
    workspace = Workspace(project)
    dispatched = []
    monkeypatch.setattr(workspace, "_launch", lambda *args, **kwargs: dispatched.append(kwargs["delegation"]))
    preview = workspace.action({"action": "preview", "task": task.task_id})
    assert task.title in preview["brief"]
    assert task.source_label in preview["brief"]
    action = {"action": "delegate", "task": task.task_id, "confirmation": preview["confirmation"]}
    row = workspace.snapshot(task.task_id)["detail"]
    workspace.action({"action": "edit-ticket", "task": task.task_id, "revision": row["edit_revision"],
                      "title": task.title, "description": "", "criteria": [*task.acceptance_criteria, "Preserve query whitespace."]})
    with pytest.raises(ValueError, match="changed"):
        workspace.action(action)
    assert not dispatched
    action["confirmation"] = workspace.action({"action": "preview", "task": task.task_id})["confirmation"]
    workspace.action(action)
    assert dispatched == [["--task", task.task_id, "--confirmation", action["confirmation"]]]


def test_workspace_orders_ticket_work_and_guards_prerequisites(tmp_path):
    git(tmp_path, "init")
    git(tmp_path, "-c", "user.name=Tester", "-c", "user.email=test@example.test",
        "commit", "--allow-empty", "-m", "Initial commit")
    config_path = tmp_path / ".manager/config.json"
    config_path.parent.mkdir()
    Config(verification_commands=["python --version"]).save(config_path)
    workspace = Workspace(tmp_path)
    backlog = tmp_path / "BACKLOG.md"

    def create(title, *dependencies):
        return workspace.action({"action": "create-ticket", "title": title, "criteria": ["Done when verified."],
                                 "dependencies": list(dependencies)})["task"]

    first = create("Update the schema")
    second = create("Populate the schema", first)
    third = create("Display the new results")
    row = workspace.snapshot(third)["detail"]
    edit = {"action": "edit-ticket", "task": third, "title": row["title"], "description": "",
            "revision": row["edit_revision"], "criteria": row["acceptance_criteria"], "dependencies": [second]}
    workspace.action(edit)
    waiting = workspace.snapshot(third)["detail"]
    assert waiting["category"] == "waiting"
    assert waiting["dependencies"] == [second]
    assert waiting["waiting_for"] == [second, first]
    assert waiting["edit_revision"]

    with pytest.raises(ValueError, match=f"Complete these prerequisites.*{second}.*{first}"):
        workspace.action({"action": "preview", "task": third})
    before = backlog.read_bytes()
    with pytest.raises(ValueError, match="unknown dependency"):
        create("Invalid", "MISSING")
    current = workspace.snapshot(first)["detail"]
    with pytest.raises(ValueError, match="dependency cycle"):
        workspace.action({**edit, "task": first, "revision": current["edit_revision"], "dependencies": [third]})
    with pytest.raises(ValueError, match="cannot depend on itself"):
        workspace.action({**edit, "task": first, "revision": current["edit_revision"], "dependencies": [first]})
    assert backlog.read_bytes() == before

    tasks = parse_backlog(backlog)
    tasks[second].status = TaskStatus.COMPLETE
    render_backlog(backlog, tasks)
    assert workspace.snapshot(third)["detail"]["waiting_for"] == [first]
    with pytest.raises(ValueError, match=f"Complete these prerequisites.*{first}"):
        workspace.action({"action": "preview", "task": third})

    tasks[first].status = TaskStatus.COMPLETE
    render_backlog(backlog, tasks)
    ready = workspace.snapshot(third)["detail"]
    assert ready["category"] == "queued" and not ready["waiting_for"]
    brief = workspace.action({"action": "preview", "task": third})["brief"]
    assert "Completed prerequisites" in brief
    assert tasks[first].title in brief and tasks[second].title in brief


def test_tracker_preview_can_be_reviewed_without_blocking_other_workspace_requests(tmp_path, monkeypatch):
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init")
    source = IssueReference("linear:issue-42", "LIN-ENG-42", "Export all invoices",
                            "https://linear.app/team/issue/ENG-42/export",
                            "Export from invoice history.\n\n## Acceptance criteria\n- The export downloads as CSV.")
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def fetch(project, url):
        calls.append((project, url))
        entered.set()
        assert release.wait(5)
        return source

    monkeypatch.setattr("opus_manager.desktop.fetch_tracker_issue", fetch)
    with WorkspaceServer(repo) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            payload = {"action": "preview-tracker-issue", "project": str(repo), "url": source.url}
            with ThreadPoolExecutor(2) as pool:
                pending = pool.submit(request, server, "/api/action", payload=payload)
                assert entered.wait(TIMEOUT)
                try:
                    snapshot = pool.submit(request, server).result(timeout=TIMEOUT)
                    assert snapshot["rows"] == []
                finally:
                    release.set()
                preview = pending.result(timeout=TIMEOUT)
            assert preview["criteria"] == ["The export downloads as CSV."]
            assert not (repo / "BACKLOG.md").exists()
            submit = {"action": "queue-reviewed-issue", "project": str(repo), "preview": preview["preview"],
                      "title": "Export paid invoices", "description": "Use the current filters.", "criteria": preview["criteria"],
                      "source_url": "https://untrusted.example/other", "source_id": "changed-id"}
            result = request(server, "/api/action", payload=submit)
            task = parse_backlog(repo / "BACKLOG.md")[result["task"]]
            assert task.title == submit["title"]
            assert task.description == submit["description"]
            assert task.acceptance_criteria == preview["criteria"]
            assert (task.source_id, task.source_url) == (source.source_id, source.url)
            assert calls == [(repo, source.url)]
            assert request(server, "/api/action", payload=submit)["task"] == task.task_id
            assert request(server, "/api/action", payload=payload)["queued_task"] == task.task_id
            assert server.workspace.job is None

            other = tmp_path / "other"
            other.mkdir()
            git(other, "init")
            request(server, "/api/action", payload={"action": "open-project", "path": str(other)})
            with pytest.raises(HTTPError) as expired:
                request(server, "/api/action", payload={**submit, "project": str(other)})
            assert expired.value.code == 400 and "preview expired" in expired.value.read().decode()
        finally:
            release.set()
            server.shutdown()
            thread.join()


def test_github_board_marks_local_tickets_and_capture_preview_stays_available(tmp_path, monkeypatch):
    git(tmp_path, "init")
    workspace = Workspace(tmp_path)
    url = "https://github.com/example/project/issues/2"
    board_url = "https://github.com/orgs/example/projects/1"
    issue = BacklogTask("GH-2", "Already in the queue", source_id="github:issue-2", source_url=url.upper() + "/")
    render_backlog(tmp_path / "BACKLOG.md", {issue.task_id: issue})
    original = (tmp_path / "BACKLOG.md").read_bytes()

    def list_board(repo, url, *, limit, query):
        assert (repo, url, limit, query) == (tmp_path, board_url, 50, "status:Ready")
        return {"url": board_url, "more": False, "fetched": 2, "issues": [
            {"url": "https://github.com/example/project/issues/2", "title": "Existing", "repository": "example/project", "number": "2"},
            {"url": "https://github.com/example/project/issues/3", "title": "New", "repository": "example/project", "number": "3"},
        ]}

    monkeypatch.setattr("opus_manager.desktop.read_project_issues", list_board)
    payload = {"action": "browse-github-project", "project": str(tmp_path), "url": board_url, "query": "status:Ready"}
    assert [item["queued_task"] for item in workspace.action(payload)["issues"]] == ["GH-2", None]
    with pytest.raises(ValueError, match="between 1 and 200"):
        workspace.action({**payload, "limit": 201})
    assert (tmp_path / "BACKLOG.md").read_bytes() == original

    def preview(repo, repository, draft):
        assert (repo, repository, draft) == (tmp_path, "example/project", {"title": "A new issue"})
        return {"confirmation": "publish-confirmation"}

    monkeypatch.setattr("opus_manager.desktop.github_issue_preview", preview)
    assert workspace.action({"action": "preview-issue", "project": str(tmp_path), "repository": "example/project",
                             "draft": {"title": "A new issue"}}) == {"confirmation": "publish-confirmation"}


def test_last_working_github_board_is_remembered_per_repository(tmp_path, monkeypatch):
    first, other = tmp_path / "first", tmp_path / "other"
    for repo in (first, other):
        repo.mkdir()
        git(repo, "init")
    canonical = "https://github.com/orgs/example/projects/7"
    read = {"action": "last-github-board", "project": str(first)}
    load = {"action": "browse-github-project", "project": str(first), "url": canonical + "/views/1",
            "query": " status:Ready "}
    workspace = Workspace(first)
    assert workspace.action(read) == {}

    def list_board(repo, url, *, limit, query):
        if query == "broken":
            raise ValueError("GitHub project lookup failed")
        return {"url": canonical, "issues": [], "fetched": 0, "more": False}

    monkeypatch.setattr("opus_manager.desktop.read_project_issues", list_board)
    workspace.action(load)
    with pytest.raises(ValueError, match="lookup failed"):
        workspace.action({**load, "query": "broken"})
    workspace.action({**load, "query": "status:Done", "limit": 100})
    assert Workspace(first).action(read) == {"url": canonical, "query": "status:Ready"}
    assert Workspace(other).action({**read, "project": str(other)}) == {}
    (first / read_config(first).manager_dir / "github-board.json").write_text("invalid", encoding="utf-8")
    assert Workspace(first).action(read) == {}


def test_reviewed_board_batch_is_atomic_and_retries_keep_existing_tickets(tmp_path, monkeypatch):
    git(tmp_path, "init")
    workspace = Workspace(tmp_path)
    linked = [
        IssueReference(f"github:node-{number}", f"GH-{number}", f"Original issue {number}",
                       f"https://github.com/example/project/issues/{number}")
        for number in (1, 2, 3)
    ]
    monkeypatch.setattr("opus_manager.desktop.fetch_tracker_issue",
                        lambda repo, url: next(issue for issue in linked if issue.url == url))
    previews = [
        workspace.action({"action": "preview-tracker-issue", "project": str(tmp_path), "url": issue.url})["preview"]
        for issue in linked
    ]
    reviewed = [{"preview": preview, "title": f"Reviewed issue {i}", "description": f"Details for {i}",
                 "criteria": ["Check the result."]} for i, preview in enumerate(previews)]
    queue = {"action": "queue-reviewed-issues", "project": str(tmp_path), "issues": reviewed}
    path = tmp_path / "BACKLOG.md"
    with pytest.raises(ValueError, match="acceptance criteria"):
        workspace.action({**queue, "issues": [reviewed[0], {**reviewed[1], "criteria": []}]})
    with pytest.raises(ValueError, match="preview expired"):
        workspace.action({**queue, "issues": [reviewed[0], {**reviewed[1], "preview": "invalid"}]})
    assert not path.exists()

    existing = workspace.action({**reviewed[0], "action": "queue-reviewed-issue", "project": str(tmp_path)})
    added = workspace.action(queue)
    assert added["message"] == "Added 2 tickets. 1 already queued."
    assert added["tasks"][0] == existing["task"]
    tasks = parse_backlog(path)
    assert [tasks[key].source_id for key in added["tasks"]] == [issue.source_id for issue in linked]
    assert [tasks[key].title for key in added["tasks"]] == [entry["title"] for entry in reviewed]
    assert [tasks[key].description for key in added["tasks"]] == [entry["description"] for entry in reviewed]
    previous = path.read_bytes()
    assert workspace.action(queue)["message"] == "Added 0 tickets. 3 already queued."
    assert path.read_bytes() == previous


def test_new_project_uses_desktop_setup_then_delegates(tmp_path, monkeypatch):
    project = tmp_path / "relay"
    project.mkdir()
    git(project, "init", "-b", "main")
    git(project, "config", "user.name", "Test")
    git(project, "config", "user.email", "test@example.invalid")
    (project / "README.md").write_text("relay\n", encoding="utf-8")
    git(project, "add", "README.md")
    git(project, "-c", "commit.gpgsign=false", "commit", "-m", "init")
    preferences = tmp_path / "desktop/workspace.json"
    workspace = Workspace(None, preferences)
    workspace.action({"action": "open-project", "path": str(project)})
    assert _last_project(preferences) == project
    assert workspace.snapshot(None)["setup_required"]
    settings = workspace.action({"action": "settings", "project": str(project)})
    recipe = workspace.action({"action": "verification-profile", "profile": "python"})
    assert recipe["verification_commands"] and not (project / ".manager").exists()
    update = {"action": "save-settings", "project": str(project), "revision": settings["revision"],
              "provider": "claude", "model": "opus", "agent_executable": "claude-local",
              "max_agent_calls": 6, "checks": ["git diff --check"], "setup_commands": ["python --version"]}
    workspace.action(update)
    clean = workspace.snapshot(None)
    assert not clean["setup_required"] and not clean["rows"]
    assert read_config(project).claude_bin == "claude-local"
    with pytest.raises(ValueError, match="settings changed"):
        workspace.action(update)
    ticket = workspace.action({"action": "create-ticket", "project": str(project), "title": "Preserve an empty response",
                               "criteria": ["A valid empty response returns zero items."]})
    assert workspace.snapshot(ticket["task"])["detail"]["status"] == "UNPLANNED"
    settings = workspace.action({"action": "settings", "project": str(project)})
    assert next(item for item in settings["readiness"]["checks"] if item["name"] == "Working tree")["status"] == "pass"
    approval = workspace.action({"action": "preview", "task": ticket["task"]})
    assert "Environment setup\n- python --version" in approval["brief"]
    dispatched = []
    monkeypatch.setattr(workspace, "_launch", lambda *args, **kwargs: dispatched.append(kwargs["delegation"]))
    workspace.action({"action": "delegate", "task": ticket["task"], "confirmation": approval["confirmation"]})
    assert dispatched == [["--task", ticket["task"], "--confirmation", approval["confirmation"]]]

    saved = Orchestrator.start(project, read_config(project), task_id=ticket["task"])
    workspace.action({**update, "revision": settings["revision"], "provider": "codex", "model": "gpt-test",
                      "agent_executable": "codex", "setup_commands": [], "max_agent_calls": None})
    current = read_config(project)
    assert current.provider == "codex" and current.setup_commands == [] and current.max_agent_calls is None
    resumed = Orchestrator.resume(project, current, saved.state.run_id)
    assert resumed.config.provider == "claude" and resumed.config.model == "opus"
