from pathlib import Path

import pytest

from opus_manager.backlog import parse_backlog
from opus_manager.desktop import Workspace
from opus_manager.gitops import git
from opus_manager.offline import read_config
from opus_manager.roadmap import parse_roadmap


ROADMAP = """# Roadmap

- Background reading
- [x] Already shipped

## Phase 1
- [ ] Export invoices
  Add export to the invoice history.
  Acceptance criteria:
  - Download a valid CSV
- Improve search

~~~markdown
- [ ] Example only
~~~

### Task: Show account status
Display the current state in settings.
#### Acceptance criteria
- Active accounts show an active badge
"""


def test_extracts_roadmap_items_with_details_and_criteria():
    export, search, status = parse_roadmap("Plan.md", ROADMAP)
    assert export.title == "Export invoices"
    assert export.section == "Roadmap / Phase 1"
    assert export.line == 7
    assert export.criteria == ["Download a valid CSV"]
    assert export.details == ["Add export to the invoice history."]
    assert search.title == "Improve search"
    assert not search.criteria
    assert status.title == "Show account status"
    assert status.criteria == ["Active accounts show an active badge"]
    edited = ROADMAP.replace("Download a valid CSV", "Download CSV with headers")
    assert parse_roadmap("plan.md", edited)[0].id == export.id


def test_extracts_existing_roadmap_table_without_reference_rows():
    path = Path(__file__).resolve().parents[1] / "docs" / "research" / "orchestration-roadmap.md"
    tickets = parse_roadmap(path.name, path.read_text(encoding="utf-8"))
    assert len(tickets) == 4
    assert all(ticket.criteria for ticket in tickets)
    assert tickets[0].title.startswith("Import one operator-selected GitHub issue")
    assert tickets[0].criteria[0].startswith("Reimporting the same issue")


def test_roadmap_review_saves_selected_edits_atomically_and_skips_reimports(tmp_path):
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init")
    workspace = Workspace(repo)
    path = repo / read_config(repo).backlog_file
    assert not path.exists()
    preview = workspace.action({"action": "preview-roadmap", "filename": "Plan.md", "markdown": ROADMAP})
    export, search, status = preview["tickets"]
    request = {
        "action": "queue-roadmap", "project": str(repo), "preview": preview["preview"],
        "tickets": [
            {"id": export["id"], "title": "Export invoice history", "criteria": export["criteria"],
             "description": "Include the header row."},
            {"id": search["id"], "title": search["title"], "criteria": []},
        ],
    }
    with pytest.raises(ValueError, match="acceptance criteria"):
        workspace.action(request)
    assert not path.exists()
    request["tickets"][1]["criteria"] = ["Case differences do not affect search results"]
    created = workspace.action(request)
    backlog = parse_backlog(path)
    assert len(backlog) == 2
    assert backlog[created["task"]].title == "Export invoice history"
    assert backlog[created["task"]].description == "Include the header row."
    assert backlog[created["task"]].source_label == "Plan.md · Roadmap / Phase 1 · Line 7"
    original = path.read_bytes()
    assert workspace.action(request)["message"] == "Added 0 tickets. 2 already queued."
    assert path.read_bytes() == original
    assert workspace.job is None
    repeated = workspace.action({"action": "preview-roadmap", "filename": "Plan.md", "markdown": ROADMAP})
    assert [candidate["queued_task"] for candidate in repeated["tickets"]] == [*backlog, None]
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init")
    workspace.action({"action": "open-project", "path": str(other)})
    request["project"] = str(other)
    with pytest.raises(ValueError, match="preview expired"):
        workspace.action(request)


def test_editing_queued_ticket_preserves_roadmap_identity_and_custom_markdown(tmp_path):
    repo = tmp_path
    git(repo, "init")
    workspace = Workspace(repo)
    roadmap = {"action": "preview-roadmap", "filename": "Plan.md", "markdown": ROADMAP}
    preview = workspace.action(roadmap)
    ticket = preview["tickets"][0]
    result = workspace.action({"action": "queue-roadmap", "preview": preview["preview"], "tickets": [ticket]})
    path = repo / read_config(repo).backlog_file
    original = path.read_text(encoding="utf-8")
    path.write_text(original + "\nNotes for the project team.\n- **Custom field:** keep me\n", encoding="utf-8")
    row = workspace.snapshot(result["task"])["detail"]
    request = {
        "action": "edit-ticket", "project": str(repo), "task": row["id"], "revision": row["edit_revision"],
        "title": "Export paid invoices", "description": "Only include paid invoices.\nAdd the invoice number.",
        "criteria": ["The downloaded CSV contains only paid invoices."],
    }
    workspace.action(request)
    task, = parse_backlog(path).values()
    assert (task.task_id, task.source_id, task.source_label) == (row["id"], row["source_id"], row["source_label"])
    assert task.title == request["title"]
    assert task.description == request["description"]
    assert task.acceptance_criteria == request["criteria"]
    assert "Notes for the project team.\n- **Custom field:** keep me\n" in path.read_text(encoding="utf-8")
    assert workspace.action(roadmap)["tickets"][0]["queued_task"] == task.task_id
    assert workspace.snapshot(task.task_id)["detail"]["edit_revision"] != request["revision"]
    updated = path.read_bytes()
    with pytest.raises(ValueError, match="This ticket changed"):
        workspace.action(request)
    assert path.read_bytes() == updated


def test_explicit_ids_work_across_roadmap_formats_and_reject_duplicates():
    checklist = "# Roadmap\n- [ ] Old name <!-- harbor-id: report-export -->"
    heading = "# New plan\n## Task: New name <!-- harbor-id: REPORT-EXPORT -->"
    table = """| Deliverable | Acceptance check |
| --- | --- |
| New name <!-- harbor-id: report-export --> | CSV downloads |
"""
    first, = parse_roadmap("Plan.md", checklist)
    renamed, = parse_roadmap("Revised.md", heading)
    tabular, = parse_roadmap("Revised.md", table)
    assert first.id == renamed.id == tabular.id
    assert first.title == "Old name" and renamed.title == "New name"
    assert tabular.criteria == ["CSV downloads"]
    with pytest.raises(ValueError, match="appears more than once"):
        parse_roadmap("Plan.md", checklist + "\n- [ ] Duplicate <!-- harbor-id: report-export -->")
    with pytest.raises(ValueError, match="line 2"):
        parse_roadmap("Plan.md", checklist.replace("report-export", "invalid identifier"))


def test_reimport_links_existing_ticket_and_reviews_each_changed_field(tmp_path):
    git(tmp_path, "init")
    workspace = Workspace(tmp_path)
    path = tmp_path / read_config(tmp_path).backlog_file
    original = """# Delivery
## Phase 1
- [ ] Report export
  Add export to the report screen.
  Acceptance criteria:
  - Export downloads a CSV.
"""

    def preview(markdown, filename="Plan.md"):
        result = Workspace(tmp_path).action({"action": "preview-roadmap", "filename": filename, "markdown": markdown})
        return result["tickets"][0]

    def open_preview(markdown, filename="Plan.md"):
        result = workspace.action({"action": "preview-roadmap", "filename": filename, "markdown": markdown})
        return result["preview"], result["tickets"][0]

    token, candidate = open_preview(original)
    task_id = workspace.action({"action": "queue-roadmap", "preview": token, "tickets": [
        {**candidate, "description": "Include the current report filters."}
    ]})["task"]
    marked = original.replace("- [ ] Report export", "- [ ] Report export <!-- harbor-id: reports -->")
    token, linked = open_preview(marked)
    assert linked["queued_task"] == task_id and linked["link_id"] and not linked["changes"]
    assert workspace.action({"action": "queue-roadmap", "preview": token,
                             "tickets": [linked]})["message"] == "Added 0 tickets. 1 already queued."
    workspace.action({"action": "update-roadmap-ticket", "id": linked["id"], "preview": token,
                      "revision": linked["revision"], "decisions": {}})
    assert not preview(marked)["link_id"]

    moved = (marked.replace("Phase 1", "Phase 2").replace("Report export", "Download reports")
             .replace("Add export to the report screen.", "Add CSV and JSON exports.")
             .replace("Export downloads a CSV.", "Both formats download successfully."))
    token, revised = open_preview(moved, "Revised.md")
    assert revised["queued_task"] == task_id
    assert revised["changes"]["title"]["current"] == "Report export"
    assert revised["changes"]["description"]["local_edit"]
    assert not revised["changes"]["acceptance_criteria"]["local_edit"]
    assert not preview("\n" + marked)["changes"]
    request = {"action": "update-roadmap-ticket", "id": revised["id"], "preview": token, "revision": revised["revision"],
               "decisions": {"title": "roadmap", "description": "ticket", "source_label": "roadmap"}}
    saved = workspace.action(request)["ticket"]
    assert list(saved["changes"]) == ["acceptance_criteria"]
    task, = parse_backlog(path).values()
    assert task.task_id == task_id and task.title == "Download reports"
    assert task.description == "Include the current report filters."
    assert task.source_label.startswith("Revised.md · Delivery / Phase 2")
    with pytest.raises(ValueError, match="This ticket changed"):
        workspace.action(request)
    request.update(revision=saved["revision"], decisions={"acceptance_criteria": "roadmap"})
    assert workspace.action(request)["ticket"]["changes"] == {}
    assert parse_backlog(path)[task_id].acceptance_criteria == ["Both formats download successfully."]
    assert preview(moved, "Revised.md")["queued_task"] == task_id


def test_roadmap_batch_resolves_forward_and_already_queued_prerequisites(tmp_path):
    git(tmp_path, "init")
    workspace = Workspace(tmp_path)
    path = tmp_path / read_config(tmp_path).backlog_file
    plan = """# Milestones
## Phase 1
- [ ] Display results <!-- harbor-id: ui --> <!-- harbor-depends: data -->
  Acceptance criteria: Results appear
- [ ] Populate data <!-- harbor-depends: SCHEMA --> <!-- harbor-id: data -->
  Acceptance criteria: Existing accounts are populated
- [ ] Update schema <!-- harbor-id: schema -->
  Acceptance criteria: Field exists
"""

    def preview(markdown):
        return workspace.action({"action": "preview-roadmap", "filename": "Planning.md", "markdown": markdown})

    result = preview(plan)
    ui, data, schema = result["tickets"]
    assert ui["title"] == "Display results"
    assert ui["references"] == [{"name": "data", "title": "Populate data", "candidate": data["id"], "queued_task": None}]
    request = {"action": "queue-roadmap", "preview": result["preview"], "tickets": [ui, data]}
    with pytest.raises(ValueError, match="Include or import Update schema"):
        workspace.action(request)
    assert not path.exists()
    schema_id = workspace.action({**request, "tickets": [schema]})["task"]
    result = preview(plan.replace("- [ ] Update schema <!-- harbor-id: schema -->\n  Acceptance criteria: Field exists", ""))
    ui, data = result["tickets"]
    assert data["references"][0]["queued_task"] == schema_id and data["references"][0]["candidate"] is None
    ui_id = workspace.action({**request, "preview": result["preview"], "tickets": [ui, data]})["task"]
    stored = parse_backlog(path)
    data_id = stored[ui_id].dependencies[0]
    assert stored[data_id].dependencies == [schema_id]
    assert workspace.snapshot(ui_id)["detail"]["waiting_for"] == [data_id, schema_id]

    update = preview(plan.replace("harbor-depends: data", "harbor-depends: schema"))
    changed = update["tickets"][0]
    assert changed["changes"]["dependencies"]["incoming"] == [schema_id]
    action = {"action": "update-roadmap-ticket", "preview": update["preview"], "id": changed["id"],
              "revision": changed["revision"], "decisions": {"dependencies": "roadmap"}}
    workspace.action(action)
    assert parse_backlog(path)[ui_id].dependencies == [schema_id]

    removed = preview(plan.replace(" <!-- harbor-depends: data -->", ""))
    changed = removed["tickets"][0]
    assert changed["changes"]["dependencies"]["incoming"] == []
    workspace.action({**action, "preview": removed["preview"], "revision": changed["revision"]})
    assert not parse_backlog(path)[ui_id].dependencies


def test_roadmap_rejects_cyclic_batch_without_writing(tmp_path):
    git(tmp_path, "init")
    workspace = Workspace(tmp_path)
    result = workspace.action({"action": "preview-roadmap", "filename": "Plan.md", "markdown": """# Roadmap
- [ ] First <!-- harbor-id: first --> <!-- harbor-depends: second -->
  Acceptance criteria: First works
- [ ] Second <!-- harbor-id: second --> <!-- harbor-depends: first -->
  Acceptance criteria: Second works
"""})
    with pytest.raises(ValueError, match="dependency cycle"):
        workspace.action({"action": "queue-roadmap", "preview": result["preview"], "tickets": result["tickets"]})
    assert not (tmp_path / read_config(tmp_path).backlog_file).exists()
