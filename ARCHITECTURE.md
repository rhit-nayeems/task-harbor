# Architecture notes

## Control plane vs reasoning plane

**Control plane (Python):** state transitions, dependency gates, priority ordering, local Git isolation, session persistence, QA independence, retry counters, clean-context boundary, post-merge review accounting, interruption recovery, protected paths, atomic state persistence, and stopping conditions.

**Reasoning plane (the coding agent):** repository analysis, planning, implementation strategy, clarifying questions, QA evidence selection, failure diagnosis, and code-review severity.

The harness intentionally avoids reducing engineering tasks to line-by-line generated instructions.

## One session plans and implements

Earlier versions ran up to four parallel planners, a separate plan reviewer, and
a plan re-review whenever another task merged first. Each was a cold start that
re-read the repository, so a task cost at least four model calls before any
repair. Coding depends on shared context, which fits a single agent better than
handoffs between agents. The implementer now inspects, plans, and implements in
one session, and either asks questions without editing or reports its plan and
acceptance mapping, which the harness saves under `plans/`. Independent QA is the
only other call on the happy path.

Tasks run one at a time, each from the current integration branch, so no plan can
go stale. Parallel write-capable agents remain a separate problem: branches from
diverging snapshots can create semantic conflicts that Git cannot detect. Adding
them safely needs conflict-risk decisions, overlap signals, an integration queue,
and first-class conflict repair, not a larger thread pool.

## Clean restart semantics

"Poisoned context" means conversation/reasoning context, not automatically poisoned repository state. The replacement implementer sees the current code because the current repo state is evidence. It does not receive the prior implementer's transcript or recommended fix.

## Durable transition semantics

Agent calls are not treated as atomic. Before a long-running implementation or QA call, the manager persists the transition and relevant checkpoint. On resume, transient states are converted into idempotent recovery work: resume/freshen implementation, repeat QA at the exact checkpoint, continue a repair from persisted evidence, or retry a QA-passed merge. QA pass accounting is keyed by checkpoint so replay cannot double-count it.

An OS-held per-run lock prevents two manager processes from advancing the same state and event stream concurrently. The operating system releases the lock if the owning process exits, so a service supervisor can safely restart and resume the run.

Operational blocks such as repeated QA generations and integration conflicts are distinct from derived dependency/acceptance blocks. Recomputing dependencies cannot accidentally erase a human-escalation condition.

Recovery depends on typed task fields rather than a free-form dictionary:
`resume_mode`, `blocked_kind`, `review_revision`, `implementation_base`, the
handoff commits and packet, the failure signature, and the counted QA commit.
They are listed in `RUN_FIELDS` and reset when a new run starts. Run files saved
by earlier versions, which kept these values under `metadata`, load into the same
fields.

## Shared prompt prefix

The run stores one snapshot of the operator's project memory. Every agent call
in the run starts with that same block, followed by the role prompt and the task,
so providers can reuse their prompt cache instead of reprocessing the memory on
each call. Recalled lessons are chosen per task and follow the shared block.

## Review cadence

Cumulative review is opt-in. `qa_passes_since_review` is durable state. When `qa_passes_per_code_review` is set and reached, the reviewer examines the cumulative integration-branch diff since `last_review_commit`. Blocking findings go through a separate review-fix → QA recheck → re-review loop before the checkpoint advances.

## Source of truth

`state.json` is the runtime source of truth for an active run. `BACKLOG.md` is the human task board and is synchronized by the manager. On a new run, durable task intent is imported from `BACKLOG.md`; on resume, the exact persisted run state is used.

## v0.3 usage and verification

Scheduling uses Python priority ordering. Configured checks run before
model task QA, with checkpoint IDs, exit codes, timeouts, and bounded output.
QA must cover distinct acceptance IDs; criterion-text matching remains supported
for older responses only when it unambiguously identifies a single criterion.

Usage reservations live in a separate atomic JSON ledger guarded by a thread
lock; production calls run under the supervisor process lock. Each call is
reserved before dispatch. Unknown interrupted costs retain their reservation.
Dollar controls are estimates and can overshoot at request boundaries. Task
budgets count task-specific prompts; scheduling and cumulative review count only
against the run. Reports read persisted state and usage without calling a model.

Resume reloads and reconciles state after acquiring the run lock. Repair and
fresh-restart intent are saved before calls. Review-fix work is still recovered
by repeating cumulative review; individual review-fix turns are not exactly-once.
A hard crash can leave child processes alive. Stop them before resuming.

## Provider adapters (v0.4)

`providers.py` selects Claude Code or Codex using `Config.provider`. Both adapters
return `AgentResult` with response text, a resumable session ID, and normalized
usage metadata.

Codex JSONL must include a thread, final message, and completed turn. Error,
failed-turn, mismatched-session, malformed, and incomplete responses fail closed.
Provider identity is persisted with the run and checked again after locking on
resume. Historical states default to Claude. Codex costs remain unknown rather
than zero; call counts and process timeouts work for both providers. Claude's
per-call turn and dollar controls are not claimed for Codex.
