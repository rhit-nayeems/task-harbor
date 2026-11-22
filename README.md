# Task Harbor

Work through your team's Python maintenance backlog with Claude Code or Codex. Task Harbor has one
agent session plan and implement each task in a Git worktree, has a separate agent verify it, runs your checks, and collects the results
on a local branch for review. It does not push changes.

## Install

Requires Python 3.11+ and Git. To run agent tasks, install and sign in to
Claude Code or Codex.

```sh
python -m pip install task-harbor
```

Or use `pipx install task-harbor` for an isolated installation.
If the command isn't on PATH, use `python -m task_harbor` with the same arguments.
Upgrade with `python -m pip install --upgrade task-harbor` or `pipx upgrade task-harbor`.

## Quick start

Try a scripted bug fix first. No provider account or model calls are needed;
the demo creates a separate sample repository and runs real local tests:

```sh
task-harbor demo
```

From a Git repository with at least one commit and a configured Git author:

```sh
task-harbor setup
```

The wizard asks for your provider, model, test command, and call limit. For a new
backlog, it also collects your first task and acceptance criteria. It requires
verification and defaults to 20 calls per run. Existing tasks are preserved.
In the workspace, **Set up this project** supports the same flow.

For common Python and npm-based TypeScript projects, the CLI can fill in a
verification recipe. Preview it before saving:

```sh
task-harbor preflight --profile typescript
task-harbor setup --profile typescript
task-harbor preflight --run-checks
```

Use `--profile python` for Python. `setup` saves commands for later execution
in a disposable worktree. [Profile details](docs/CONFIGURATION.md#verification-profiles)

Add another task interactively, without editing Markdown:

```sh
task-harbor add-task
```

Tasks added after a run starts stay queued for a future run.

To queue an issue, work item, story, or task from a supported tracker, supply
its URL and an observable acceptance criterion:

```sh
task-harbor import-issue https://linear.app/WORKSPACE/issue/ENG-123 --accept "An empty search returns a message"
```

The command imports the issue title and source link. It leaves the description
and comments on GitHub. Repeat `--accept` for additional criteria. Importing the
same issue again keeps the existing task and any local edits. See the [tracker
setup guide](docs/CONFIGURATION.md#issue-trackers) for credentials and URL formats.
Use `task-harbor project-issues BOARD_URL --query "status:Ready"` to find issue
links on a GitHub Projects board.

To hand work to Harbor from GitHub without leaving it, label issues and import
every open issue with that label. Each issue needs an "Acceptance criteria" list
in its body; issues without one are reported and skipped. Importing again only
adds newly labeled issues, so you can run it on a schedule:

```sh
task-harbor import-issue --label harbor
task-harbor import-issue --label harbor --tracker linear
```

Linear import needs `LINEAR_API_KEY` and reads open issues (not completed or
canceled) with that label. A draft pull request for an issue from the same GitHub
repository says `Resolves #N`, so GitHub links them and closes the issue when the
pull request merges.

To keep watching instead of scheduling, run `task-harbor watch`. It polls every
five minutes (60 seconds at the least), backs off when a poll fails, and records
its last poll in `.manager/watch.json`. Add `--delegate` to also run each newly
queued ticket the readiness lint calls Ready, one at a time. That uses agent
calls. Tickets that need detail stay queued for you. Nothing is posted back to
the tracker.

```sh
task-harbor watch --label harbor
task-harbor watch --label harbor --delegate
task-harbor watch --label harbor --once      # for cron or Task Scheduler
```

Both forms check open pull requests first. An issue whose title matches an open
pull request is skipped when importing by label and noted when importing by URL,
since duplicate work is a common reason agent pull requests are rejected.

Choose **Review and delegate** in the workspace to run just one queued task.
Use the optional GitHub base branch field to authorize a draft PR after checks.
The CLI supports the same workflow:

```sh
task-harbor delegate --task TASK_ID --preview
task-harbor delegate --task TASK_ID
task-harbor delegate --task TASK_ID --draft-pr main
```

Choose either local review or draft publication when you start a run.
Publication uses the configured `origin` remote by default. If it is blocked,
`resume` retries the saved publication without restarting agent work.

Or edit `BACKLOG.md` directly:

```markdown
## BUG-001 — Fix empty search results
- **Priority:** critical_bug
- **Status:** UNPLANNED
- **Dependencies:** —
- **Acceptance criteria:**
  - An empty search shows a message instead of crashing
  - Existing search tests pass
- **Next action:** Plan the task
```

You can change these settings in `.manager/config.json`. For GPT, use
`"provider": "codex"` and set both dollar-budget fields to `null`.
See [configuration](https://github.com/rhit-nayeems/task-harbor/blob/main/docs/CONFIGURATION.md)
for the fields and provider setup.

For example, add these settings for a Python project:

```json
{
  "verification_commands": ["python -m pytest"],
  "max_agent_calls": 100,
  "max_task_agent_calls": 20
}
```

Check the setup, then start:

```sh
task-harbor check
task-harbor manage
```

`check` reads local configuration without calling a model. Add `--connections`
to also check your Claude Code, Codex, and GitHub sign-ins with each CLI's own
status command, and which issue trackers are configured. `manage` starts agent
work and prints a run ID. Commit your project changes before starting; use
`task-harbor preflight --run-checks` to test your configured checks first.
Open the workspace with `task-harbor`. It shows the ticket queue, saved runs,
task progress, and evidence. It uses a native window when the `desktop` extra is
installed (`python -m pip install "task-harbor[desktop]"`) and your browser
otherwise. Closing the workspace does not stop a run.

Choose **Insights** in the workspace for two views:

- **Usage:** accepted changes, your minutes per accepted change, agent calls,
  reported cost, how much input the provider served from its prompt cache, and
  changes awaiting review. A chart shows agent calls per day for the last two
  weeks, with tables by role and by model.
- **Connections:** whether Claude Code, Codex, and GitHub are installed and
  signed in, which issue trackers are configured, and how to fix anything
  missing. Harbor uses each tool's own sign-in and never displays tokens.

Nothing in Insights calls a model. Costs are the estimates the agent CLIs
report; calls without a reported cost are shown as unknown, not free.

## Review and resume

Replace `RUN_ID` with an ID from `task-harbor runs`:

```sh
task-harbor runs
task-harbor review --run-id RUN_ID --html review.html
task-harbor draft-pr --run-id RUN_ID --task TASK_ID --output pr-body.md
task-harbor stop --run-id RUN_ID
task-harbor resume --run-id RUN_ID
```

The review report contains task evidence and verification results. Inspect the
changes on `manager/integration/RUN_ID` before merging into your own branch.

In the workspace, a ticket ready for review opens with a summary: how many checks
passed, how many acceptance criteria have evidence, how many files changed, and a
list of anything that needs your attention, such as missing evidence, flagged
files, or recorded risks. The diff lists flagged and larger files first. Evidence
is pinned to the verified checkpoint: if the task branch or worktree changes
afterwards, the change is marked stale and cannot be accepted until Harbor
verifies it again. The queue shows how long each change has waited for review.

Unreviewed changes are the bottleneck, so Harbor stops starting new tasks while
`review_queue_limit` completed changes (default 3) wait for your decision. Record
feedback, then resume. Set the limit to `null` to turn this off.

Work that goes quiet gets a nudge. A running agent that logs nothing for
`stall_minutes` (default 45) shows **Stalled**, and so does a ticket that has
waited on you (a review, a question, a plan, or your own takeover) for
`stale_after_hours` (default 24). Nudges appear in the queue and on the ticket.
`task-harbor nudges` lists them. A stalled run can also send a desktop
notification.

Lessons saved from tickets imported from an issue tracker need a second
confirmation, because anyone who can edit the issue wrote part of what the agent
saw. Every lesson is scanned like project memory: secrets and hidden characters
are refused, and lines that read like instructions to override the agent's rules
need the same confirmation.

Record your decision with minutes spent, then see the effort behind each accepted
change, counting attempts that were rejected or abandoned:

```sh
task-harbor feedback --run-id RUN_ID --task TASK_ID --outcome accepted --minutes 5 --supervision-minutes 2 --repair-minutes 0
task-harbor ledger
```

`ledger` ends with agent usage across all runs: calls, tokens, cache reuse, and
reported cost by role and by model. `ledger --json` includes the same data.

For high-risk tasks (`"risk": "high"` in the task agreement), the implementer
first writes a plan without changing anything, and the run waits for you. Choose
**Approve plan** or **Request changes** in the workspace, or use the CLI; the run
resumes, and after approval the same agent session implements its plan. Set
`plan_approval` to `always` to review every plan, or `never` to skip the step.

```sh
task-harbor approve-plan --run-id RUN_ID --task TASK_ID --note "Keep the change small"
task-harbor approve-plan --run-id RUN_ID --task TASK_ID --changes --note "Also update the README"
task-harbor resume --run-id RUN_ID
```

The workspace title shows how many tickets need you. Choose **Notify me** in the
queue to get a desktop notification when a ticket newly needs a decision, is
ready for review, or is blocked; nothing else notifies.

When a task leaves out a decision that would change the result, the implementer
asks one question with up to three suggested answers instead of guessing. The
task waits until you answer with `task-harbor answer` or in the workspace.
`draft-pr` exports Markdown for a completed task with evidence for its saved
checkpoint. Review the body and check the destination PR's head before using it.

To publish, sign in to the GitHub CLI and configure Git push access to the same
GitHub repository. Start from that branch's current commit and use a run with one
uncompleted task to keep the PR focused.

```sh
task-harbor publish-pr --run-id RUN_ID --task TASK_ID --base main
```

This explicitly runs the configured checks on a fresh commit containing the task
patch, pushes a dedicated branch, and opens a draft PR. The PR records both the
original task QA checkpoint and the new PR head. Harbor's backlog changes stay
local. Use `--remote` to select another configured GitHub push remote. Retrying
reuses the publication branch and matching open draft.
`stop` pauses after current calls finish; `resume` uses the saved task requirements.

To take over a task before it integrates, request a stop and wait for the run to
pause. Takeover prints the task worktree and a saved handoff packet with the
implementer's saved plan, acceptance criteria, and last verification evidence. Edit the
task branch in that worktree, then hand it back and resume.

```sh
task-harbor takeover --run-id RUN_ID --task TASK_ID
task-harbor handback --run-id RUN_ID --task TASK_ID
task-harbor resume --run-id RUN_ID
```

Harbor holds one takeover per run and blocks resume and cleanup while it is
active. Handback checkpoints changes locally and verifies a changed revision
before integration. Returning an unchanged checkpoint preserves the saved
continuation.

To move a paused single-ticket delegation to Codex, use a model available in
your account and then resume the run.

```sh
task-harbor switch-agent --run-id RUN_ID --provider codex --model MODEL
task-harbor resume --run-id RUN_ID
```

The same command can switch to Claude with `--provider claude`. Harbor carries
forward the saved plan, checkpoint, and QA evidence in a fresh session. The
provider choice applies to this run. The project defaults and cumulative call
budget stay in place. Use takeover and handback first if the worktree has
uncheckpointed edits. The target provider must support the configured limits.

Run `task-harbor guide` for setup help or `task-harbor --help` for all commands.
To work on another directory, put `--repo "path/to/project"` before the command.

## Graphical workspace

Open the desktop workspace to browse tickets, review check results and diffs,
and stop, resume, take over, or switch agents from the selected ticket.
Expand a check to read its recorded output. Reply to blocking questions in the
ticket, then resume. Completed checkpoints appear in the review queue until
accepted. Each local review decision is saved with its checkpoint and notes.
For a completed single-ticket run, request changes with notes and
choose **Run revision** to continue from the reviewed commit. The returned
revision has fresh verification and a diff against the previous checkpoint.
If the run opened a GitHub draft PR, the verified revision advances the same
draft branch from its last published head. Harbor pauses publication if that
branch or the target base has changed.

```sh
python -m pip install ".[desktop]"
task-harbor-desktop
```

The first launch opens a sample project. Choose **Open project** to select
a local Git repository, then use **Project settings** to choose an agent and
review the verification commands. **New ticket** lets you write a task,
import an issue, or import a Markdown roadmap. The desktop launcher remembers
the last repository.
Use `task-harbor workspace --demo --browser` to preview the sample in a browser.
Git and the selected provider's CLI need to be installed and configured to run
live tasks.

Use **New ticket → Import an issue** to preview a linked tracker ticket.
Review its title and details and confirm the acceptance criteria before
queueing it. Harbor copies criteria from explicit source fields or labeled
sections. When the source has no explicit criteria, add your own in the
preview. Reimporting a known issue opens the existing local ticket.

Choose **New ticket → Browse GitHub Projects** to load a board using your
GitHub CLI sign-in. Use GitHub filter syntax to narrow the fetch, then search
the loaded issues by title, repository, or number. Open an existing ticket or
review a new issue. Saving a reviewed issue returns you to the same results.
To queue several, select up to five issues, choose **Review selected**, and
confirm each draft before adding the batch. Your search and filters stay in place.

Choose **New ticket → Import a Markdown roadmap** to preview tickets from a local
file. Harbor recognizes unchecked checklists, task and phase sections, and tables
with deliverable and acceptance columns. Open any candidate to edit its title,
details, or acceptance criteria. Select the tickets you want to add to the project
queue. Use **Edit ticket** on a queued item to refine it before work starts. Its
original roadmap location stays visible. Reimporting the same item lets you open
the existing ticket with your edits intact. New roadmap tickets get readable IDs
such as `RM-001`.

The preview opens with one line of counts, such as
"12 found · 7 ready · 3 need detail · 1 human-only · 1 possible duplicate".
Each candidate shows a readiness label and a size (S, M or L) from offline
checks that make no model calls:

- **Ready:** fits one pull request, has testable acceptance criteria, and needs no outside setup.
- **Needs detail:** shows the one question to answer first, such as "How will we know it's done?"
- **Human-only:** mentions credentials, approvals, production data, or similar work an agent cannot finish.

Each candidate also gets a type (docs, CI, dependencies, tests, bug, performance,
or feature). Ready docs, CI, dependency, test, and small bug tickets are marked
**Delegate first**: agent pull requests for that work are merged most often.
Large or performance tickets are marked **Review closely**.

Possible duplicates of existing tickets start unselected, with a link to the
match. Tickets imported from the same file whose items have since been removed
appear under **No longer in this roadmap**. Harbor never deletes them.

When the roadmap is a file in the project, **Add IDs to docs/roadmap.md** shows a
diff and then adds a `harbor-id` comment to each item that lacks one. Queued
tickets that have not started are linked to their new IDs, so later renames and
moves keep matching. Table rows keep title-based matching.

The same flow works from the command line, and `lint` checks tickets that are
already in the backlog:

```sh
task-harbor roadmap docs/roadmap.md
task-harbor roadmap docs/roadmap.md --write-ids --queue-ready
task-harbor lint
```

For items without acceptance criteria, **Suggest criteria** in the preview (or
`task-harbor roadmap FILE --suggest`) asks the agent once for one to three
observable criteria per item. Suggestions fill the empty fields for you to edit;
those tickets stay unselected until you choose them. Once you accept a ticket's
change, **Mark done** (or `--mark-done`) shows a diff and ticks its `- [ ]` item
in the roadmap. Roadmap status follows your acceptance, never an agent's claim.

`--queue-ready` queues ready items that are not possible duplicates, plus any
prerequisites with acceptance criteria. Both options show what will change and
ask first; pass `--yes` in scripts. `lint --strict` exits with status 1 unless
every unplanned ticket is ready.

Use **Prerequisites** when creating or editing a ticket to select work that
must finish first. The **Waiting** filter shows tickets with unfinished
prerequisites. Open any related ticket from the **Prerequisites** card to see
its status or the tickets that depend on it. When the required work completes,
the ticket returns to **Queued** and you can review its delegation brief.

For items that may move or be renamed, add a project-wide unique ID at the end
of the roadmap item title. For example:

    - [ ] Export invoices <!-- harbor-id: invoice-export -->

Keep the same ID across revisions or file renames. To link an item that is
already queued, add the ID in its original location and reimport before moving
or renaming it. Choose **Link stable ID** in the preview to confirm the match.
On later imports, **Review source changes** compares the roadmap and ticket
values. Apply a roadmap value, keep the current ticket value, or decide later
for each changed field. Source updates are available before work starts.

Use a second comment, `<!-- harbor-depends: schema, permissions -->`, at the
end of an item title to require other items by their Harbor IDs. Prerequisites
can appear anywhere in the same file or already be queued. The preview shows
what each ticket requires. **Include prerequisites** selects any required items
from the file that you left out, including earlier work in the chain. Add any
missing acceptance criteria before saving the batch. If the roadmap changes a
queued ticket's prerequisites, review that change after the new prerequisites
are queued.

Use **Capture** to write or paste notes. You can edit the draft yourself or send
its text to the configured agent to structure it. Save a local ticket, download
a Markdown document, or confirm the account and destination to publish a GitHub
issue using the signed-in GitHub CLI.

Use **Project settings → Project memory** to save conventions and decisions for
future runs. Delegation shows the exact text that agents will receive. Each run
keeps that version of the memory through resume and agent handoff, and every
agent call in the run starts with it so providers can cache it. Harbor refuses
to save memory that looks like a secret (private keys, tokens, API keys) or
that contains invisible or text-direction characters. It warns about lines that
read like instructions to override the agent's rules. A run started with a
hand-edited memory file that contains a secret stops before any agent call.

Implementers finish with a **Decisions** section that lists cross-cutting
choices, such as an interface, a data format, or a name. When a task merges,
Harbor keeps those lines in the run and adds them to every later implementer's
prompt, listing the task's own dependencies first. They appear in the ticket's
**Context** view and in the agent handoff packet.
Use **Recall** to search saved run evidence and project lessons. After accepting
a checkpoint, use **Save lesson** to capture a decision or technique with its
source. Relevant lessons appear in future delegation briefs. Archiving a
lesson removes it from new briefs while existing runs retain their snapshots.
Each lesson remembers which files its source change touched. When any of those
files changes on your current branch after the lesson's commit, Recall marks the
lesson **Stale** and new briefs skip it. Choose **Still true** to confirm it at
the current commit, or **Archive** to retire it.

Build a native bundle on Windows, macOS, or Linux with
`python scripts/build_desktop.py` after installing `pyinstaller`. The bundle
is written to `dist/desktop`. The **Desktop builds** GitHub Actions workflow
packages each operating system separately.
Windows uses the WebView2 runtime. Linux uses Qt WebEngine and the graphics
and window-system libraries provided by the desktop distribution.

Agents execute local commands. Git worktrees are not a security sandbox.

## Documentation

- [Configuration and providers](https://github.com/rhit-nayeems/task-harbor/blob/main/docs/CONFIGURATION.md)
- [Checks, task agreements, and review](https://github.com/rhit-nayeems/task-harbor/blob/main/docs/VERIFICATION.md)
- [Compare with a direct agent](https://github.com/rhit-nayeems/task-harbor/blob/main/EVALUATION.md)
- [Run a pilot](https://github.com/rhit-nayeems/task-harbor/blob/main/docs/PILOT.md)
- [Architecture](https://github.com/rhit-nayeems/task-harbor/blob/main/ARCHITECTURE.md) · [Changelog](https://github.com/rhit-nayeems/task-harbor/blob/main/CHANGELOG.md)

## Contributing

Bug reports, fixes, and documentation improvements are welcome.
See [CONTRIBUTING.md](https://github.com/rhit-nayeems/task-harbor/blob/main/CONTRIBUTING.md) for development setup and tests.

[MIT License](https://github.com/rhit-nayeems/task-harbor/blob/main/LICENSE)
