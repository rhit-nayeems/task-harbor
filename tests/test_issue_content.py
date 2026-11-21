from opus_manager.issue_content import adf_text, issue_draft, issue_text
from opus_manager.models import IssueReference


def test_issue_draft_uses_only_explicit_fields_and_visible_markdown_sections():
    description = """Context
- A background detail
<!--
## Acceptance criteria
- Hidden template text
-->

## Acceptance criteria
- [ ] Download a CSV
1. Open it in a spreadsheet
## Notes
- Keep this out of the criteria
~~~
## Acceptance criteria
- Ignore code examples
~~~
"""
    issue = IssueReference("id", "ISSUE", "Two\nlines", "https://example.com",
                           description, "- Download a CSV\n- Dates use ISO format")
    draft = issue_draft(issue)
    assert draft["title"] == "Two lines"
    assert draft["description"] == description.rstrip()
    assert draft["criteria"] == ["Download a CSV", "Dates use ISO format", "Open it in a spreadsheet"]
    assert not draft["shortened"]
    assert issue_draft(IssueReference("id", "ISSUE", "Title", "https://example.com", "Just context."))["criteria"] == []


def test_rich_tracker_content_recovers_criteria_as_text():
    def element(kind, *children):
        return {"type": kind, "content": list(children)}

    def text(value):
        return {"type": "text", "text": value}

    document = element("doc", element("paragraph", text("The report is stale.")),
                       element("heading", text("Acceptance criteria")),
                       element("bulletList", element("listItem", element("paragraph", text("Refresh recalculates totals.")))))
    draft = issue_draft(IssueReference("id", "JIRA", "A title", "https://example.com", adf_text(document)))
    assert draft["criteria"] == ["Refresh recalculates totals."]
    value = "<h2>Acceptance criteria</h2><ol><li><p>Totals &amp; dates are correct</p></li></ol><script>hidden</script>"
    normalized = issue_text(value, html=True)
    assert "hidden" not in normalized and "<" not in normalized
    assert issue_draft(IssueReference("id", "ADO", "A title", "https://example.com", normalized))["criteria"] == [
        "Totals & dates are correct"
    ]
