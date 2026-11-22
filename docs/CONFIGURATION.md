# Configuration

Settings live in `.manager/config.json` in the repository being managed. Stop
the manager before editing them. Missing settings use the defaults in
[`config.py`](../opus_manager/config.py).

## Common settings

| Setting | Default | Purpose |
| --- | --- | --- |
| `provider` | `claude` | `claude` for Claude Code, `codex` for GPT through Codex |
| `model` | `opus` | Model identifier passed to the selected CLI |
| `effort` | `medium` | Reasoning effort; supported values depend on the model |
| `claude_bin` / `codex_bin` | `claude` / `codex` | CLI executable name or path |
| `verification_commands` | `[]` | Shell commands to run before task QA |
| `verification_timeout_seconds` | `300` | Timeout for each verification command |
| `agent_timeout_seconds` | `3600` | Timeout for each agent invocation |
| `max_agent_calls` | `null` | Total calls allowed for the run |
| `max_task_agent_calls` | `null` | Calls allowed for an individual task |
| `max_run_cost_usd` / `max_call_cost_usd` | `null` | Estimated Claude spending caps |
| `qa_passes_per_code_review` | `null` | Run a cumulative code review after this many merged tasks; `null` turns it off |
| `final_code_review` | `false` | Review a remaining partial batch when the run ends |
| `keep_task_worktrees` | `true` | Keep task worktrees for inspection |
| `agent_cli_memory` | `false` | Let launched agents use the CLI's own self-written memory |
| `plan_approval` | `high_risk` | Pause for your approval of the implementer's plan: `never`, `high_risk` (task agreement `"risk": "high"`), or `always` |
| `stall_minutes` | `45` | Show a **Stalled** nudge when a running agent logs nothing for this many minutes; `null` turns it off |
| `stale_after_hours` | `24` | Nudge when a ticket waits on you (review, question, plan, takeover) this long; `null` turns it off |
| `review_queue_limit` | `3` | Stop starting new tasks while this many completed changes await human review; `null` turns it off |

Priorities, in order: `blocker`, `critical_bug`, `high_risk`, `core`, `low_risk`,
`polish`. Dependencies must be complete before a task can start.

## Provider differences

| Control | Claude Code | Codex / GPT |
| --- | --- | --- |
| Call limits and process timeouts | Supported | Supported |
| Turn limits (`max_turns_*`) | Supported | Not supported |
| Estimated dollar caps | Supported | Rejected; use `null` |
| Analysis | Plan mode | Read-only sandbox |
| QA | Disposable worktree, no editor tools | Disposable worktree, read-only sandbox |
| Implementation | Edit permissions | Workspace-write sandbox, shell network disabled |
| Repair sessions | Resume the exact session | Resume the exact thread |
| CLI memory (default off) | `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` | `--disable memories` |

Agents Harbor launches still read checked-in `CLAUDE.md` and `AGENTS.md` files.
By default they do not read or write the CLI's own memory. Claude Code shares
auto memory across every worktree of a repository, so an implementer's notes
could otherwise reach independent QA or a clean restart. Those notes would also
skip Harbor's lesson approval and appear in your own sessions in that
repository. Put lasting facts in `CLAUDE.md`, `AGENTS.md`, or approved Harbor
lessons. Set `agent_cli_memory` to `true` to turn CLI memory on.

Codex uses `--ignore-user-config` and saved authentication, with approval policy
`never`. Project and managed configuration still follow the CLI's rules. Use a
current CLI supporting these options. On Windows, npm installations invoke the
Codex JavaScript entry point through Node; a native executable also works.

Model availability depends on your account. See the [Codex model list](https://learn.chatgpt.com/docs/models)
and [non-interactive CLI guide](https://learn.chatgpt.com/docs/non-interactive-mode).

## Verification commands

These are trusted shell commands that run automatically in a disposable
worktree. Add dependency installation if the worktree needs it. A failed command
stops the sequence and skips model QA. Output is bounded by `evidence_max_chars`
(default: 12000).

Checks that modify Git-visible files cause verification to be rejected. For
Codex, run checks that need filesystem writes here rather than relying on the
read-only QA agent. QA receives the command results and checks each acceptance
criterion. Review fixes run the same configured checks before model QA.

## Issue trackers

Run `task-harbor import-issue URL --accept "Expected behavior"`. Repeat
`--accept` for additional criteria. For GitHub, `task-harbor import-issue --label
LABEL` queues every open issue with that label whose body lists acceptance
criteria, using the signed-in GitHub CLI in the repository's directory. Schedule
it with cron or Task Scheduler, or run `task-harbor watch --label LABEL` to poll
continuously, to pick up newly labeled issues; both are read-only on GitHub. Import reads the title and stable ID,
adds the source link to the local backlog, and preserves any existing task for
that issue. The command leaves issue status and comments under your control.

The desktop import fetches the issue for review before it writes to the local
backlog. Harbor converts rich tracker descriptions to editable text and copies
criteria from a dedicated field or an explicit acceptance section. Jira Cloud
uses Atlassian Document Format for rich descriptions. Azure Boards exposes
acceptance criteria as a rich-text field. [Jira document format](https://developer.atlassian.com/cloud/jira/platform/apis/document/structure/) · [Azure Boards fields](https://learn.microsoft.com/en-us/azure/devops/boards/queries/titles-ids-descriptions?view=azure-devops)

| Tracker | Issue URL | Local authentication |
| --- | --- | --- |
| GitHub | `https://github.com/OWNER/REPO/issues/123` | Install `gh` and run `gh auth login`. [GitHub CLI](https://cli.github.com/manual/gh_auth_login) |
| Linear | `https://linear.app/WORKSPACE/issue/ENG-123` | Set `LINEAR_API_KEY` to a personal API key with access to the workspace. [Linear API](https://linear.app/developers/graphql) |
| Jira Cloud | `https://SITE.atlassian.net/browse/ENG-123` | Set `JIRA_URL` to `https://SITE.atlassian.net`, `JIRA_EMAIL` to your account email, and `JIRA_API_TOKEN` to an API token for direct site access. [Jira local script authentication](https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/) |
| GitLab | `https://gitlab.com/GROUP/PROJECT/-/work_items/123` or `/-/issues/123` for a project issue | Set `GITLAB_TOKEN` for issues that require authentication. For self-managed GitLab, set `GITLAB_URL` to the HTTPS origin at the root of the host. When set, it selects that host for this command. [GitLab Issues API](https://docs.gitlab.com/api/issues/#retrieve-a-project-issue) |
| Azure Boards | `https://dev.azure.com/ORG/PROJECT/_workitems/edit/123` | Set `AZURE_DEVOPS_ORG` to the organization slug. Set `AZURE_DEVOPS_TOKEN` to a Microsoft Entra access token for Azure DevOps, or `AZURE_DEVOPS_PAT` to a PAT with work item read access. [Azure DevOps REST authentication](https://learn.microsoft.com/en-us/azure/devops/integrate/how-to/call-rest-api) |
| ServiceNow Agile Development | `https://INSTANCE.service-now.com/rm_story.do?sys_id=STORY_SYS_ID` | Set `SERVICENOW_URL` to the HTTPS instance origin and `SERVICENOW_TOKEN` to an OAuth access token with read access to `rm_story`. Direct links and classic navigator links are supported. [ServiceNow Table API](https://www.servicenow.com/docs/r/api-reference/rest-apis/c_TableAPI.html) |
| Shortcut | `https://app.shortcut.com/WORKSPACE/story/123` | Set `SHORTCUT_API_TOKEN` to a v4 token with read access for the workspace. [Shortcut API v4](https://developer.shortcut.com/api/rest/v4) |
| Asana | `https://app.asana.com/1/WORKSPACE/task/TASK_ID` | Set `ASANA_ACCESS_TOKEN` to an access token with permission to read the task. [Asana Tasks API](https://developers.asana.com/reference/gettask) |

Set credentials in your shell environment. Imported tasks from any tracker can
use the GitHub draft PR flow when the code repository is hosted on GitHub.

For **Browse GitHub Projects** in the desktop app, use a board link from a
personal or organization project. Links copied from a specific view open the
parent board. Enter a GitHub filter to narrow what Harbor fetches. The last
successful board URL and GitHub filter are saved per local repository and
prefilled the next time you open the board picker. Use **Load
more items** to expand the fetch up to 200 board items. [GitHub CLI project item-list](https://cli.github.com/manual/gh_project_item-list)

To select work from GitHub Projects, sign in with GitHub CLI using the
`read:project` scope, then list repository issues from the board:

```sh
task-harbor project-issues https://github.com/orgs/OWNER/projects/1 --query "status:Ready is:issue"
```

Copy an issue URL from the output into `import-issue`. `--query` uses GitHub's
Projects filter syntax and requires a GitHub CLI version and host that support
it. `--limit` defaults to 30 scanned items, and `--json` returns links and titles
for scripting. [GitHub CLI reference](https://cli.github.com/manual/gh_project_item-list)

## Verification profiles

`task-harbor preflight --profile python` and `--profile typescript` preview
commands without running them or creating configuration. `task-harbor setup
--profile PROFILE` saves the selected recipe. `preflight --run-checks` runs
the saved setup and verification in a disposable worktree at the current commit.

- **Python** uses pytest when `pytest.ini`, `.pytest.ini`, or a pytest section
  in `pyproject.toml` is present. Otherwise it discovers unittest tests under
  `tests/` if present, or from the repository root. If `requirements.txt` or
  `requirements-dev.txt` is present, the recipe installs from those files into
  a virtual environment in the disposable worktree. Include pytest in the
  requirements when using it. Without requirements, use a Python environment
  with the project's test dependencies already available.
- **TypeScript** uses `npm ci` with a committed npm lockfile and runs any
  declared `test`, `typecheck`, and `lint` scripts. If none are available, it
  uses `build` when declared. Keep generated outputs and `node_modules/`
  ignored. Configure other package managers with explicit
  commands. [npm ci documentation](https://docs.npmjs.com/cli/v11/commands/npm-ci/)

Repeat `--check` to replace the profile's verification commands, or repeat
`--setup-command` to replace its setup commands. Setup preserves the existing
recipe when no profile or command changes are requested.

## Usage and spending

Call counts persist across stops, retries, and resumes. Task limits apply to
calls associated with that task; scheduling and cumulative review use the run
limit. Increase a limit explicitly if you want a run to continue past it.

Calls reserve their budget before starting. If a
call is interrupted without reporting cost, its reservation stays in place.
Missing cost is unknown, not zero. Codex reports tokens but no dollar cost.

Claude dollar caps use CLI estimates. A request can overshoot a cap, and estimates
can differ from billing. See the [Claude CLI reference](https://code.claude.com/docs/en/cli-reference).

## Run files

Each `.manager/runs/<run-id>/` directory contains:

- `state.json`: task states and session IDs
- `usage.json`: call reservations and reported usage
- `events.jsonl`: workflow and operator events
- `plans/`, `qa/`, `reviews/`, `diagnostics/`, `logs/`: supporting evidence

Worktrees live in `.<repo-name>-opus-worktrees/<run-id>/` beside the repository.
The old directory name is retained for compatibility. A run lock prevents two
managers from advancing the same run. Cleanup also respects that lock.

`retry` requires a stopped run and a blocked task. It resets task retry counters
and starts a new implementer session. Rejected plans still need review, and
dependencies remain enforced. `resume` clears an explicit stop request.

## Verification and task agreements

See [the verification guide](VERIFICATION.md) for environment recipes, strict
checks, retained artifacts, clarification, and high-risk focused review.
