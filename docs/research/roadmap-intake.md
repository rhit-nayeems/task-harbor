# Roadmap intake research

## Documented workflows

| Product | Intake and revision |
| --- | --- |
| GitHub Issues | A Markdown checklist item in an issue body can become an issue. Linked issues can mark their checklist entries complete when closed. GitHub retired the separate tasklist blocks feature in favor of sub-issues. A parent can create or attach existing sub-issues and show their progress. Each issue has an editable title and description. [Tasklists](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/about-tasklists) · [Sub-issues](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/adding-sub-issues) · [Editing issues](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/editing-an-issue) |
| Linear | Highlight text or bullets in a project document or description to create project issues. Issues created from a milestone description inherit that milestone. An issue can move to another milestone and its title and description are editable inline. [Text conversion](https://linear.app/changelog/2024-05-02-the-next-generation-of-linear-projects#turn-text-into-issues-and-documents) · [Project milestones](https://linear.app/docs/project-milestones) · [Editing issues](https://linear.app/docs/creating-issues#editing-issues) |
| Confluence and Jira Cloud | Create one Jira work item from selected text or multiple items from a published Confluence table. Confluence places the resulting references in the page or table. Jira automatically links back to Confluence pages that reference the item through the Jira work items macro. Readers with permission can edit Jira work items directly from a Smart Link list. [Creating work items](https://support.atlassian.com/confluence-cloud/docs/use-jira-and-confluence-together/) · [Automatic page links](https://support.atlassian.com/jira-software-cloud/docs/use-jira-cloud-with-confluence/) · [Smart Link list editing](https://support.atlassian.com/platform-experiences/docs/smart-link-list-view/) |

## Near-term direction for Task Harbor

Task Harbor already previews local Markdown, lets operators edit and select candidates, queues them in bulk, and skips known sources on reimport. The parser derives the source key from the file name, heading path, and original title. Line shifts and edits to ticket details keep the match. A different file name or substantive upstream heading or title change can produce a new key. [Roadmap parser](../../opus_manager/roadmap.py) · [Import tests](../../tests/test_roadmap.py)

The product comparison suggests keeping the work item editable and giving its source a durable reference. For Task Harbor, finish that loop locally first.

1. Keep the preview as the bulk intake step. After queueing, let operators edit the queued ticket's title, details, and acceptance criteria in place. Preserve its ticket ID and import key. Show the original file name, section, and line at import alongside the editable fields. If available, show a repository-relative path or revision that helps the operator find the source.
2. On reimport, let a matched candidate open the existing ticket. Preserve local edits. If the next iteration detects changed source details, show the difference and let the operator choose which changes to apply. An explicit item ID in Markdown could later match items across title changes and section moves.

Acceptance check. Queue a roadmap item, edit all three ticket fields in Task Harbor, and reimport the same file. The preview should identify the existing ticket, the queue should contain one entry with the edited content, and the ticket should still show its original roadmap location.
