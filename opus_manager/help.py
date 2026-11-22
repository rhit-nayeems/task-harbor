GUIDE = """TASK HARBOR — GETTING STARTED

Try task-harbor demo first: a separate sample repository, a scripted fix,
real tests, and an offline review report. No provider account or model calls.
For guided configuration in your own repository, run task-harbor setup.
It requires checks and defaults to a 20-call run limit.
For a new backlog, setup asks for your first task and acceptance criteria.
Use task-harbor add-task to add another task, or New ticket in the workspace.
Use task-harbor import-issue URL --accept "Expected behavior" to queue a tracker
item, or task-harbor import-issue --label harbor to queue every open GitHub
issue with that label. Use task-harbor project-issues BOARD_URL to find issues
on a GitHub board.
Use task-harbor roadmap FILE to preview roadmap tickets with readiness and
duplicates; add --suggest, --write-ids, --queue-ready, or --mark-done to act. task-harbor lint checks
queued tickets for agent readiness without model calls.
Choose Review and delegate in the workspace to run a single queued task. In
the terminal, use task-harbor delegate --task TASK_ID --preview.
Use preflight --profile python or preflight --profile typescript to preview a
verification recipe. Pass the same --profile to setup to save it.

1. Open a terminal in your Git repository (with at least one commit).
   task-harbor setup
2. Enter your provider, model, checks, call limit, and first task when prompted.
   Sign in with the provider's CLI before running real work.
3. Commit project changes, then check and run:
   task-harbor check        (read-only readiness; no model calls or project commands)
   task-harbor preflight    (suggests checks; no model calls)
   task-harbor preflight --run-checks
   task-harbor validate
   task-harbor doctor       (makes a model call)
   task-harbor manage       (starts paid/subscription agent work)
4. Follow the run and review results in the workspace:
   task-harbor

You can also edit BACKLOG.md and .manager/config.json directly.
For Codex, use a gpt-* model and leave both dollar caps null.

MONITOR AND CONTROL
List saved runs with task-harbor runs (or runs --status paused).
Use check --json and runs --json for machine-readable results.
Use check --connections to see which agent, GitHub, and tracker sign-ins work.
Insights in the workspace shows usage, cost, cache reuse, and connections.
Saved run status is a snapshot, not proof that a process is running.
The workspace refreshes while open. Viewing does not call models.
Stop pauses after in-flight calls. Launch output: .manager/launch-logs/.
Closing the workspace does not stop a run. Use:
   task-harbor stop --run-id RUN_ID
   task-harbor resume --run-id RUN_ID
Stop waits for in-flight calls to finish. Resume keeps existing usage counts.
Review results on manager/integration/RUN_ID. Nothing is automatically pushed.

EVIDENCE AND QUESTIONS
Open a task in the workspace to inspect its evidence, or use:
   task-harbor review --run-id RUN_ID --html review.html
   task-harbor draft-pr --run-id RUN_ID --task TASK_ID --output pr-body.md
   task-harbor publish-pr --run-id RUN_ID --task TASK_ID --base main
   task-harbor questions --run-id RUN_ID
   task-harbor answer --run-id RUN_ID --task TASK_ID --question Q-1 --text "Your answer"
   task-harbor approve-plan --run-id RUN_ID --task TASK_ID   (add --changes --note "..." to ask for a new plan)
   task-harbor resume --run-id RUN_ID
To edit an in-flight task, stop the run and wait for it to pause.
   task-harbor takeover --run-id RUN_ID --task TASK_ID
Edit the printed worktree, then checkpoint the changes and resume.
   task-harbor handback --run-id RUN_ID --task TASK_ID
   task-harbor resume --run-id RUN_ID
To transfer a paused delegation at a saved checkpoint to a fresh agent session:
   task-harbor switch-agent --run-id RUN_ID --provider codex --model MODEL
   task-harbor resume --run-id RUN_ID
Record your review outcome separately from model QA:
   task-harbor feedback --run-id RUN_ID --task TASK_ID --outcome accepted --minutes 5
Add --supervision-minutes and --repair-minutes to measure total active effort.
Omitted values are unknown. Avoid counting the same minutes in multiple entries.
   task-harbor ledger   (minutes, calls, and cost per accepted change)
   task-harbor nudges   (stalled agents and tickets waiting on you too long)
   task-harbor watch --label harbor   (poll for newly labeled issues; add --delegate to run Ready ones)
New tasks wait while review_queue_limit changes (default 3) await your decision.
Compare against a direct agent with an operator-written task manifest:
   task-harbor pilot compare --manifest comparison.json --output prepared
Preparation calls no models. Add --live with a new output folder to run both arms.
Record a comparison trial's human outcome with pilot feedback, then use
pilot report --experiment PATH (or --html comparison.html) to inspect both arms.
These commands call no providers. See EVALUATION.md for the full command examples.

TROUBLESHOOTING
Command not found? Use python -m task_harbor with the same arguments.
No runs? Run setup, then validate, then manage.
A run is one execution of a backlog.
Different directory? Put --repo "path/to/app" BEFORE the command.
Unknown cost? The provider did not report it; it is not a zero-cost call.
Blocked task? Inspect task details and saved logs, fix the cause, then use
retry --run-id RUN_ID --task TASK_ID followed by resume --run-id RUN_ID.

Run task-harbor COMMAND --help for command options.
Documentation: https://github.com/rhit-nayeems/task-harbor
"""
