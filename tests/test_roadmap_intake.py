import json
from dataclasses import replace

import pytest

from opus_manager.backlog import parse_backlog, write_task_intent
from opus_manager.cli import main
from opus_manager.config import Config
from opus_manager.models import TaskStatus
from opus_manager.desktop import Workspace
from opus_manager.gitops import git
from opus_manager.offline import read_config
from opus_manager.roadmap import parse_roadmap, stable_roadmap_id
from opus_manager.roadmap_intake import HUMAN_ONLY, NEEDS_DETAIL, READY, assess, plan_write_back, similarity

PLAN = """# Roadmap

## Phase 1
- [ ] Export invoices
  Add export to `billing/export.py`.
  Acceptance criteria:
  - Download returns a CSV with a header row
- [ ] Improve search
- [ ] Rotate API keys for billing
  Acceptance criteria:
  - Old keys are rejected

### Task: Show account status ##
#### Acceptance criteria
- Active accounts show an active badge

| Deliverable | Acceptance criteria |
| --- | --- |
| Archive old reports | Reports older than a year are hidden |
"""


def project(tmp_path, roadmap=PLAN, name="docs/roadmap.md"):
    git(tmp_path, "init", "-q")
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(roadmap.encode("utf-8"))
    return Workspace(tmp_path), path, tmp_path / read_config(tmp_path).backlog_file


def preview(workspace, markdown, filename="roadmap.md"):
    return workspace.action({"action": "preview-roadmap", "filename": filename, "markdown": markdown})


def queue(workspace, result, titles):
    tickets = [ticket for ticket in result["tickets"] if ticket["title"] in titles]
    return workspace.action({"action": "queue-roadmap", "preview": result["preview"], "tickets": [
        {"id": ticket["id"], "title": ticket["title"], "criteria": ticket["criteria"] or ["It works for one case"],
         "description": "\n".join(ticket["details"])} for ticket in tickets]})


@pytest.mark.parametrize("title,criteria,details,status", [
    ("Fix crash in opus_manager/backlog.py", ["An empty backlog shows a message instead of crashing"], [], READY),
    ("Improve search", [], [], NEEDS_DETAIL),
    ("Make search better", ["Search is faster"], [], NEEDS_DETAIL),
    ("Rotate API keys", ["Old keys are rejected"], [], HUMAN_ONLY),
    ("Redesign the billing platform", ["Invoices render", "Taxes compute"], [], NEEDS_DETAIL),
])
def test_readiness_checks_ask_one_question(title, criteria, details, status):
    result = assess(title, criteria, details)
    assert result.status == status
    assert [check["name"] for check in result.checks] == ["size", "testable", "location", "direction", "external"]
    if status != READY:
        assert result.question
    assert assess("Fix the export", ["Download returns a CSV"], [], terms={"export"}).question is None


def test_similarity_flags_near_duplicates_only():
    assert similarity("Export invoices", "Export invoice history") >= 0.72
    assert similarity("Improve search", "Show account status") < 0.72


def test_preview_reports_readiness_duplicates_and_counts(tmp_path):
    workspace, path, backlog = project(tmp_path)
    first = preview(workspace, PLAN)
    queue(workspace, first, {"Show account status"})
    edited = PLAN.replace("Show account status", "Show account state")
    result = preview(workspace, edited.replace("Archive old reports", "Archive old reports"), "Other.md")
    rows = {ticket["title"]: ticket for ticket in result["tickets"]}
    assert rows["Export invoices"]["readiness"]["status"] == READY
    assert rows["Improve search"]["readiness"]["question"] == "How will we know it's done?"
    assert rows["Rotate API keys for billing"]["readiness"]["status"] == HUMAN_ONLY
    assert rows["Show account state"]["possible_duplicate"]["task_id"] == "RM-001"
    assert result["counts"]["duplicates"] == 1
    assert result["summary"].startswith("5 found · ")


def test_queue_uses_readable_ids_and_keeps_hash_as_source(tmp_path):
    workspace, path, backlog = project(tmp_path)
    result = preview(workspace, PLAN)
    queue(workspace, result, {"Export invoices", "Show account status"})
    tasks = parse_backlog(backlog)
    assert list(tasks) == ["RM-001", "RM-002"]
    assert tasks["RM-001"].source_id == f"roadmap:{result['tickets'][0]['id']}"
    queue(workspace, preview(workspace, PLAN), {"Archive old reports"})
    assert "RM-003" in parse_backlog(backlog)


def test_write_back_handles_lists_headings_and_skips_tables():
    plan = plan_write_back("roadmap.md", PLAN)
    assert [slug for _, slug in plan.assigned] == [
        "export-invoices", "improve-search", "rotate-api-keys-for-billing", "show-account-status"]
    assert [ticket.title for ticket in plan.skipped] == ["Archive old reports"]
    assert "### Task: Show account status <!-- harbor-id: show-account-status --> ##" in plan.markdown
    after = {ticket.title: ticket for ticket in parse_roadmap("roadmap.md", plan.markdown)}
    before = {ticket.title: ticket for ticket in parse_roadmap("roadmap.md", PLAN)}
    assert after["Export invoices"].legacy_id == before["Export invoices"].id
    assert after["Export invoices"].id == stable_roadmap_id("export-invoices")
    assert plan_write_back("roadmap.md", plan.markdown).assigned == []
    crlf = plan_write_back("roadmap.md", "﻿" + PLAN.replace("\n", "\r\n")).markdown
    assert crlf.startswith("﻿") and "\r\n" in crlf and "\n" not in crlf.replace("\r\n", "")


def test_rename_after_writing_ids_keeps_one_ticket_and_local_edits(tmp_path):
    workspace, path, backlog = project(tmp_path)
    result = preview(workspace, PLAN)
    assert result["write_ids"] == {"path": "docs/roadmap.md", "missing": 5}
    queue(workspace, result, {"Export invoices"})
    diff = workspace.action({"action": "preview-roadmap-ids", "preview": result["preview"]})
    assert diff["count"] == 4 and diff["skipped"] == 1
    assert "+- [ ] Export invoices <!-- harbor-id: export-invoices -->" in diff["diff"]
    written = workspace.action({"action": "write-roadmap-ids", "preview": result["preview"]})
    assert "Linked 1 queued ticket" in written["message"]
    assert path.read_text(encoding="utf-8") == written["markdown"]
    task = parse_backlog(backlog)["RM-001"]
    assert task.source_id == f"roadmap:{stable_roadmap_id('export-invoices')}"
    write_task_intent(backlog, replace(task, description="Keep the current filters."))

    renamed = written["markdown"].replace("## Phase 1", "## Phase 2").replace("- [ ] Export invoices", "- [ ] Export invoice CSV")
    again = preview(workspace, renamed)
    row = next(ticket for ticket in again["tickets"] if ticket["title"] == "Export invoice CSV")
    assert row["queued_task"] == "RM-001" and not row["link_id"]
    assert row["changes"]["title"]["incoming"] == "Export invoice CSV"
    assert "description" not in row["changes"]  # Only roadmap-side edits are offered; local edits stay.
    assert row["possible_duplicate"] is None
    assert len(parse_backlog(backlog)) == 1
    assert parse_backlog(backlog)["RM-001"].description == "Keep the current filters."


def test_write_ids_refuses_unknown_or_changed_files(tmp_path):
    workspace, path, backlog = project(tmp_path)
    elsewhere = preview(workspace, PLAN.replace("Improve search", "Improve lookup"))
    assert elsewhere["write_ids"]["path"] is None
    with pytest.raises(ValueError, match="could not find"):
        workspace.action({"action": "write-roadmap-ids", "preview": elsewhere["preview"]})
    result = preview(workspace, PLAN)
    path.write_text(PLAN + "- [ ] Late addition\n", encoding="utf-8")
    with pytest.raises(ValueError, match="changed since the preview"):
        workspace.action({"action": "write-roadmap-ids", "preview": result["preview"]})
    assert "harbor-id" not in path.read_text(encoding="utf-8")


def test_removed_items_are_reported_not_deleted(tmp_path):
    workspace, path, backlog = project(tmp_path)
    queue(workspace, preview(workspace, PLAN), {"Export invoices", "Show account status"})
    trimmed = PLAN.split("### Task:")[0]
    result = preview(workspace, trimmed)
    assert [row["task_id"] for row in result["orphans"]] == ["RM-002"]
    assert preview(workspace, trimmed, "Unrelated.md")["orphans"] == []
    assert len(parse_backlog(backlog)) == 2


def test_cli_roadmap_writes_ids_queues_ready_items_and_lints(tmp_path, monkeypatch, capsys):
    workspace, path, backlog = project(tmp_path)
    monkeypatch.chdir(tmp_path)
    args = ["--repo", str(tmp_path), "roadmap", "docs/roadmap.md"]
    assert main(args + ["--write-ids", "--queue-ready"]) == 2
    assert "Pass --yes" in capsys.readouterr().err
    assert "harbor-id" not in path.read_text(encoding="utf-8")
    assert main(args + ["--write-ids", "--queue-ready", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "Needs detail" in out and "Human-only" in out and "Queued 3 tickets: RM-001, RM-002, RM-003." in out
    assert "<!-- harbor-id: export-invoices -->" in path.read_text(encoding="utf-8")
    titles = [task.title for task in parse_backlog(backlog).values()]
    assert titles == ["Export invoices", "Show account status", "Archive old reports"]
    assert main(["--repo", str(tmp_path), "lint", "--strict"]) == 0
    assert "-> Which module or file should change?" in capsys.readouterr().out
    queue(workspace, preview(workspace, path.read_text(encoding="utf-8")), {"Improve search"})
    assert main(["--repo", str(tmp_path), "lint"]) == 0
    assert main(["--repo", str(tmp_path), "lint", "--strict"]) == 1
    assert "Needs detail" in capsys.readouterr().out


def test_suggestions_cover_only_items_without_criteria_and_are_bounded(tmp_path, monkeypatch, capsys):
    workspace, path, backlog = project(tmp_path)
    tickets = parse_roadmap("roadmap.md", PLAN)
    search = next(t for t in tickets if t.title == "Improve search")
    prompts = []

    def fake_call(config, prompt):
        prompts.append(prompt)
        return json.dumps({"items": [
            {"id": search.id[:16], "criteria": ["WHEN a query is empty THE SYSTEM SHALL show a message", "Case is ignored",
                                                 "Results are sorted", "A fourth is dropped"]},
            {"id": "not-a-real-id", "criteria": ["ignored"]},
        ]})

    monkeypatch.setattr("opus_manager.capture.draft_call", fake_call)
    from opus_manager.roadmap_intake import suggest_criteria
    suggestions = suggest_criteria(Config(), tickets)
    assert suggestions == {search.id: ["WHEN a query is empty THE SYSTEM SHALL show a message", "Case is ignored",
                                       "Results are sorted"]}
    assert "Improve search" in prompts[0] and "Export invoices" not in prompts[0]

    result = preview(workspace, PLAN)
    answer = workspace.action({"action": "suggest-roadmap-criteria", "preview": result["preview"]})
    assert answer["suggestions"] == {search.id: suggestions[search.id]}
    assert not backlog.exists()  # Suggestions never queue anything.

    monkeypatch.chdir(tmp_path)
    capsys.readouterr()
    assert main(["--repo", str(tmp_path), "roadmap", "docs/roadmap.md", "--suggest"]) == 0
    out = capsys.readouterr().out
    assert "suggested for Improve search: Case is ignored" in out and "are not queued" in out


def test_accepted_tickets_are_ticked_done_and_not_reported_as_orphans(tmp_path, monkeypatch, capsys):
    workspace, path, backlog = project(tmp_path)
    queue(workspace, preview(workspace, PLAN), {"Export invoices", "Archive old reports"})
    outcomes = {"RM-001": "accepted", "RM-002": "accepted"}
    monkeypatch.setattr("opus_manager.desktop.ticket_ledger", lambda runs: {k: {"outcome": v} for k, v in outcomes.items()})
    monkeypatch.setattr("opus_manager.roadmap_cli.ticket_ledger", lambda runs: {k: {"outcome": v} for k, v in outcomes.items()})
    result = preview(workspace, PLAN)
    assert result["mark_done"] == 2
    diff = workspace.action({"action": "preview-roadmap-done", "preview": result["preview"]})
    assert diff["count"] == 1  # The table row has no checkbox to tick.
    assert "+- [x] Export invoices" in diff["diff"]
    done = workspace.action({"action": "mark-roadmap-done", "preview": result["preview"]})
    assert "- [x] Export invoices" in path.read_text(encoding="utf-8") == done["markdown"]

    tasks = parse_backlog(backlog)
    for task in tasks.values():
        task.status = TaskStatus.COMPLETE
    from opus_manager.roadmap_intake import orphaned
    assert orphaned("roadmap.md", parse_roadmap("roadmap.md", done["markdown"]), tasks) == []

    monkeypatch.chdir(tmp_path)
    capsys.readouterr()
    assert main(["--repo", str(tmp_path), "roadmap", "docs/roadmap.md", "--mark-done", "--yes"]) == 0
    assert "No unchecked items with an accepted ticket." in capsys.readouterr().out
