# Changelog

## Unreleased

- Add `task-harbor watch --label LABEL`: poll GitHub or Linear for newly labeled issues, back off on failures, record status in `.manager/watch.json`, and with `--delegate` run each new Ready ticket.
- Nudge quiet work: a **Stalled** tag for running agents with no events for `stall_minutes` (45), and for tickets waiting on you longer than `stale_after_hours` (24). Shown in the queue and ticket, listed by `task-harbor nudges`, and notified for stalled runs.
- Guard lessons from untrusted text: lessons from tickets imported from an issue tracker, or with rule-override phrasing, need an explicit review confirmation; secrets and hidden characters are refused.
- Track where lessons come from: a saved lesson records the files its accepted change touched and the commit it was verified at. Recall marks it **Stale** once those files change on the current branch and leaves it out of new briefs until you choose **Still true** or archive it.
- Share decisions across tasks: implementers list cross-cutting choices under **Decisions**, and when a task merges, later implementers in the run receive them (dependencies first, at most 12). They appear in the ticket's Context view and the handoff packet.
- Scan project memory before it reaches agents: refuse private keys, tokens, API keys and hidden or text-direction characters, warn about rule-override phrasing, and show a character usage line while editing.
- Add plan approval for high-risk tasks: the implementer writes a plan without editing, the run waits, and after **Approve plan** (or `task-harbor approve-plan`) the same session implements it. **Request changes** sends a note for a new plan. `plan_approval` can be `never`, `high_risk` (default), or `always`.
- Show how many tickets need you in the workspace title, and add an opt-in **Notify me** toggle that notifies only when a ticket newly needs a decision, is ready for review, or is blocked.
- Add **Insights** to the workspace. **Usage** shows accepted changes, minutes per accepted change, agent calls, reported cost, prompt-cache reuse, and changes awaiting review, with a chart of calls per day and tables by role and model. **Connections** shows whether Claude Code, Codex, and GitHub are installed and signed in, which trackers are configured, and how to fix what is missing. No model calls; tokens are never displayed.
- Add `task-harbor check --connections`, and end `task-harbor ledger` with agent usage across all runs.
- Suggest acceptance criteria for roadmap items that have none with one agent call, from the preview's **Suggest criteria** button or `task-harbor roadmap FILE --suggest`. Suggestions are never queued unreviewed.
- Tick roadmap checkboxes for items whose ticket a human accepted, after a diff, from the preview or with `--mark-done`. Completed tickets are no longer listed as missing from the roadmap.
- Add `task-harbor import-issue --label LABEL --tracker linear` for open Linear issues with a label.
- Link draft pull requests to the GitHub issue they came from with `Resolves #N` when the issue is in the same repository.
- Add `task-harbor import-issue --label LABEL` to queue every open GitHub issue with a label whose body lists acceptance criteria. Repeated runs add only new issues, so it can run on a schedule as polling intake.
- Check open pull requests during import: skip labeled issues that match an open pull request, and note a match when importing by URL.
- Mark evidence stale when the task branch or worktree changes after verification, or the integration branch loses the verified merge. Stale changes cannot be accepted from the workspace or the CLI.
- Show how long each completed change has waited for review, oldest first, in the workspace queue and `task-harbor ledger`.
- Label roadmap and backlog tickets by type and delegation fit, and mark docs, CI, dependency, test, and small bug work as good first delegations.
- Open review-ready tickets in the workspace with an evidence summary: checks passed, criteria with evidence, files changed, and a list of what needs attention. Show flagged and larger files first in the diff.
- Pause new work while `review_queue_limit` completed changes (default 3) await human review. The workspace queue shows how many are waiting.
- Add `task-harbor ledger`: human minutes, agent calls, and reported cost per accepted change across all runs, counting attempts that were not accepted.
- Have the implementer ask one question with up to three suggested answers. The workspace offers them as one-click answers, and `questions` lists them.
- Store project memory once per run and start every agent call with the same memory block, so providers can reuse their prompt cache. Tasks no longer carry a copy of the memory.
- Replace the free-form task `metadata` dictionary with typed fields for the task agreement, recovery mode, block reason, revision, handoff, and failure tracking. Run files saved by earlier versions still load.
- Plan and implement each task in one agent session. Remove the parallel planners, the plan-review agent, plan rework, and plan re-review after other tasks merge. A task now typically takes two model calls: the implementer and independent QA. The implementer's plan and acceptance mapping are saved under `plans/`.
- The implementer can return questions instead of editing when a material decision is missing; the task is blocked until the questions are answered, and the next session receives the answers.
- QA no longer receives the implementer's plan, and a clean restart after repeated failures is one fresh session with an evidence packet instead of separate classify, diagnose, and restart calls.
- Make cumulative code review opt-in: `qa_passes_per_code_review` now defaults to `null`. Remove the `adaptive` workflow; use `"risk": "high"` in a task agreement for a focused review. Remove the `max_active_planners`, `max_plan_reworks`, `max_turns_manager`, `max_turns_planner`, `max_turns_diagnosis`, and `workflow` settings. Older configuration and run files that contain them still load.
- Remove the Textual terminal dashboard and the `tui` command. `task-harbor` with no command now opens the workspace, in a native window with the `desktop` extra or in your browser otherwise. Textual is no longer a dependency.
- Remove voice capture (whisper.cpp transcription, recording, and Voice settings). Typed notes capture remains.
- Remove `init` (use `setup`), the `opus-harbor` and `opus-manager` command aliases, the model-based `scheduler` setting, and Claude-specific compatibility aliases. Existing configuration files that still set `scheduler` keep loading.
- Move `compare`, `compare-feedback`, and `compare-report` to `task-harbor pilot compare`, `pilot feedback`, and `pilot report`.
- Make `docs/PRODUCT_DIRECTION.md` the current direction; move earlier research to `docs/research/`. Remove the outdated technical and implementation status pages.
- Check ticket readiness offline: fits one pull request, testable criteria, location, approach, and outside setup. Roadmap previews show Ready, Needs detail, or Human-only with one question and a size. Add `task-harbor lint`.
- Flag possible duplicates of existing tickets in roadmap previews and leave them unselected. List tickets whose roadmap items were removed without deleting them.
- Add Harbor IDs to roadmap items after a diff preview, from the desktop or with `task-harbor roadmap FILE --write-ids`, and link queued tickets to the new IDs so renames keep matching.
- Give new roadmap tickets readable `RM-001` IDs. Add `task-harbor roadmap FILE --queue-ready` to queue ready items from the command line.
- Turn off Claude Code auto memory and Codex memories for agents Harbor launches, so notes from one role cannot reach independent QA or clean restarts and every lasting lesson goes through approval. Checked-in `CLAUDE.md` and `AGENTS.md` still load. Set `agent_cli_memory` to `true` to opt back in.

## 0.9.1

- Prevent dashboard setup from falling back to CLI input prompts in a real terminal. Missing acceptance criteria now show a validation error in the form.
- Add a regression test that simulates an attached terminal and rejects any attempt to read from stdin during form submission.
- Preserve tasks queued after a run starts when synchronizing the backlog, without admitting them into that run.
- Serialize task additions and manager updates, and write backlog files atomically to prevent lost or partial updates.

## 0.9.0

- Collect a first task and acceptance criteria during interactive setup; add tasks with `add-task` without editing Markdown.
- Replace dashboard initialization with a setup form for provider, model, checks, limits, and tasks.
- Add `compare-feedback` and `compare-report` for human outcomes and effort across direct-agent and Harbor trials.
- Include unsuccessful effort in comparison metrics; withhold minutes per accepted task when feedback is incomplete.
- Update website and README onboarding and focus the public description on Python maintenance backlogs.

## 0.8.0

- Add a provider-free demo with a scripted fix, real tests, and a review report.
- Add guided setup with required verification and a default 20-call run limit.
- Show changed files, check outcomes, acceptance evidence, and checkpoint-specific human review in reports.
- Record optional supervision and repair time alongside human review time; add pilot instructions.

## 0.7.1

- Publish corrected PyPI installation instructions and absolute documentation links.

## 0.7.0 additions

- Add a read-only `check` command for setup, verification, and usage-limit gaps.
- Add `runs` with status filters and JSON summaries, including corrupt-run diagnostics.
- Both commands work without provider calls or execution of project recipes.

## 0.7.0

- Add preflight recipes and baseline checks before model work.
- Add task agreements, clarification answers, and an opt-in low-risk workflow.
- Record complete diffs, reproduction results, check artifacts, and human feedback.
- Check review fixes deterministically and stop unchanged failure loops.
- Add opt-in direct-agent comparisons with independent graders and failure records.

## 0.6.0 — Project and run controls

- Add setup, validation, confirmed start/resume, and stop controls to the dashboard.
- Hide the run picker until runs exist and explain what a run means.
- Keep launch logs, show launch failures, and select newly launched runs automatically.

## 0.5.0 — Terminal dashboard

- Include the dashboard in standard installs; add setup guide, F1 help, progress,
  first-run instructions, and reproducible terminal screenshots.

- Open the dashboard when no command is given; add `python -m task_harbor`.

- Add an optional terminal dashboard: run picker, task details, recent events,
  usage totals, keyboard navigation, and automatic refresh without model calls.
- Add dashboard interaction tests to the Windows and Linux CI jobs.

## 0.4.0 — Task Harbor

- Add GPT through Codex CLI, including JSONL usage and exact thread resumption.
- Introduce a provider factory and shared result/error types.
- Persist provider identity and reject cross-provider run resumes.
- Use read-only Codex analysis/QA and workspace-write implementation.
- Reject unsupported Codex dollar caps; retain call limits and timeouts.
- Rename the project and primary command; keep both legacy command aliases.
- Add adapter, error handling, Windows launcher, and full GPT workflow tests.

## 0.3.0 — Opus Harbor

- Rename the distribution and primary CLI; retain the original import and CLI alias.
- Default to deterministic scheduling; skip backlog-only plan revalidation.
- Execute configured checks before task QA, retaining bounded evidence and checkpoint IDs.
- Require distinct acceptance coverage, using explicit criterion IDs.
- Persist call reservations, reported usage, and estimated cost across resumes.
- Add run/task call budgets and estimated dollar controls for real Claude invocations.
- Lock resume recovery and cleanup; preserve repair/fresh-session intent before calls.
- Enforce the generation ceiling in integration-conflict recovery.
- Add graceful stop, explicit task retry, JSON reports, and offline HTML snapshots.
- Add optional final cumulative review, config validation, and Windows/Linux CI.
- Add an opt-in independent smoke benchmark; no live quality claim.

## 0.2.0

Original backlog supervisor with isolated Git worktrees, independent QA, clean
context restarts, persisted run state, and periodic cumulative review.
