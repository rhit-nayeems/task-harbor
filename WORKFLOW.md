# Implemented workflow

```mermaid
flowchart TD
    START([Run loop]) --> ELIG[Eligible tasks\ndependencies complete, criteria present, questions answered]
    ELIG --> PICK[Pick the highest-priority task\none task at a time]
    PICK --> WT[Create task worktree and branch\nfrom the current integration branch]
    WT --> IMPL[Implementer session\ninspects, plans, implements]
    IMPL -- Material decision missing --> ASK[Questions saved\ntask blocked until answered]
    ASK --> START
    IMPL --> CKPT[Harness checkpoint commit\nplan saved as an artifact]
    CKPT --> CHECK[Harness runs configured checks\nin a disposable worktree]
    CHECK -- FAIL --> FC
    CHECK -- PASS --> QA[Independent QA agent\ndisposable worktree, no implementer plan]
    QA --> QAV{QA verdict}

    QAV -- PASS --> MERGE[Merge into local integration branch]
    MERGE --> CRON{Cumulative review enabled\nand due?}
    CRON -- No --> COMPLETE[COMPLETE]
    CRON -- Yes --> CR[Cumulative code review]
    CR --> CRV{Blocking finding?}
    CRV -- No --> COMPLETE
    CRV -- Yes --> CRFIX[Review fix, QA recheck, re-review]
    CRFIX --> CRV

    QAV -- FAIL/UNVERIFIED --> FC{Failures in current generation}
    FC -- 1 or 2 --> SAME[Resume the SAME implementer session]
    SAME --> CKPT
    FC -- 3 --> PACKET[Clean restart packet\ntask, criteria, repo state, failure evidence]
    PACKET --> FRESH[Fresh implementer session\nno previous conversation or plan]
    FRESH --> CKPT

    COMPLETE --> START
```

Typical cost: two model calls per task, one implementer session and one
independent QA call. Configured checks run before QA; when they fail, QA is
skipped and the evidence goes straight back to the implementer.

## Design choices

1. **The implementer plans in its own session.** A separate planner, plan
   reviewer, and plan revalidation each started from a cold context and re-read
   the repository. Coding work depends on shared context, so splitting it across
   agents cost tokens without improving the result. The implementer's plan and
   acceptance mapping are saved under `plans/` for human review.
2. **One clear question instead of a guess.** When a material decision is
   missing, the implementer returns questions without editing files. The task is
   blocked until an operator answers, then a new session starts with the answers.
3. **Tasks run one at a time from the current integration branch.** There are no
   stale plans to revalidate and no cross-task integration races.
4. **QA stays independent.** It runs in a disposable worktree, sees the task and
   evidence but not the implementer's plan or reasoning, and must cite evidence
   for every acceptance criterion.
5. **The third-strike replacement gets evidence, not inherited reasoning.** The
   old session ID is retired; the restart packet holds the task, current
   repository state, and failure evidence only.
6. **Blocking is a condition, not a lifecycle state.** A task keeps its status
   and gets a concrete blocked reason.
7. **Autonomy is bounded.** Repairs, clean restarts, and review-fix loops have
   configurable ceilings so a pathological task cannot consume calls forever.
8. **Cumulative review is opt-in.** Set `qa_passes_per_code_review` to review
   merged work periodically; `final_code_review` reviews the remainder at the end.
   Passes count only after merge, and replay is idempotent per checkpoint.
9. **Interrupted transitions are recoverable.** Resume converts in-flight states
   into the smallest safe repeatable action.
