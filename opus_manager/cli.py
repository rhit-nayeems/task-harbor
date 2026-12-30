from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .backlog import backlog_lock, parse_backlog
from .config import Config
from .gitops import ensure_repo, git
from .orchestrator import ManagerError, Orchestrator, validate_tasks
from .state import load_state, atomic_write_json
from .reporting import run_report, write_html
from .models import TaskStatus


def _repo(value: str) -> Path:
    p = Path(value).expanduser().resolve()
    if not p.exists():
        raise argparse.ArgumentTypeError(f"Path does not exist: {p}")
    return p


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="task-harbor",
        description="Run a coding backlog with Claude or GPT. With no command, open the workspace.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Quick start (inside your Git repository):
  task-harbor demo           Try a scripted example without a provider
  task-harbor setup          Guided setup: provider, checks, and call limit

Then:
  task-harbor add-task       Add a task with acceptance criteria
  task-harbor validate       Check tasks without model calls
  task-harbor manage         Start work (uses model calls)
  task-harbor                Open the workspace to follow runs and review results

Help: task-harbor guide | task-harbor COMMAND --help
Python fallback: python -m task_harbor
""",
    )
    p.add_argument("--version", action="version", version="%(prog)s 0.10.0")
    p.add_argument("--repo", type=_repo, default=Path.cwd(), help="Target Git repository (default: current directory)")
    sub = p.add_subparsers(dest="command")
    p.set_defaults(command="workspace", run_id=None, demo=False, browser=False, no_open=False, port=0, implicit=True)
    sub.add_parser("guide", help="Show setup, usage, and troubleshooting instructions")
    demo = sub.add_parser("demo", help="Try a scripted bug fix with real tests; no provider or account needed")
    demo.add_argument("--output", type=Path, help="New directory for the sample repository (default: a temporary directory)")
    setup = sub.add_parser("setup", help="Configure a first run with required checks and call limits; no model calls")
    setup.add_argument("--provider", choices=["claude", "codex"])
    setup.add_argument("--model", help="Model identifier available in your provider account")
    setup.add_argument("--check", action="append", help="Verification command; repeat for multiple checks")
    setup.add_argument("--profile", choices=["python", "typescript"], help="Use a project verification recipe")
    setup.add_argument("--setup-command", action="append", help="Setup command to run before verification; repeat as needed")
    setup.add_argument("--max-agent-calls", type=int, help="Run-wide call limit (20 for a new configuration)")
    for command in (setup, sub.add_parser("add-task", help="Create a task with observable acceptance criteria; no model calls")):
        command.add_argument("--task-id", help="Unique task ID, such as BUG-001")
        command.add_argument("--title", help="One small change to implement")
        command.add_argument("--accept", action="append", help="Observable acceptance criterion; repeat for multiple criteria")
    issue = sub.add_parser("import-issue", help="Add an issue by URL, or every open GitHub issue with a label")
    issue.add_argument("url", nargs="?", help="Full issue URL")
    issue.add_argument("--accept", action="append",
                       help="Observable acceptance criterion; repeat for multiple criteria (required with a URL)")
    issue.add_argument("--label", help="Queue open issues with this label whose body lists acceptance criteria")
    issue.add_argument("--tracker", choices=["github", "linear"], default="github",
                       help="Where to find labeled issues (Linear needs LINEAR_API_KEY)")
    issue.add_argument("--limit", type=int, default=50, help="Most labeled issues to read (default 50)")
    roadmap = sub.add_parser("roadmap", help="Preview roadmap tickets with readiness and duplicates; optionally add IDs or queue")
    roadmap.add_argument("file", help="Markdown roadmap file")
    roadmap.add_argument("--write-ids", action="store_true", help="Show a diff, then add harbor-id markers to items")
    roadmap.add_argument("--queue-ready", action="store_true", help="Queue ready, non-duplicate items and their prerequisites")
    roadmap.add_argument("--suggest", action="store_true",
                         help="Ask the agent once for acceptance criteria for items that have none (one model call)")
    roadmap.add_argument("--mark-done", action="store_true", help="Show a diff, then tick items whose ticket you accepted")
    roadmap.add_argument("--yes", action="store_true", help="Confirm without prompting")
    ledger = sub.add_parser("ledger", help="Human minutes, agent calls, and cost per accepted change; no model calls")
    ledger.add_argument("--json", action="store_true")
    nudges = sub.add_parser("nudges", help="Show stalled agents and tickets waiting on you too long; no model calls")
    nudges.add_argument("--json", action="store_true", help="Print machine-readable nudges")
    watch = sub.add_parser("watch", help="Poll for newly labeled issues and queue them; optionally delegate Ready ones")
    watch.add_argument("--label", required=True, help="Issue label to watch")
    watch.add_argument("--tracker", choices=["github", "linear"], default="github")
    watch.add_argument("--interval", type=int, default=300, help="Seconds between polls (default 300, minimum 60)")
    watch.add_argument("--limit", type=int, default=50, help="Most labeled issues to read per poll (default 50)")
    watch.add_argument("--once", action="store_true", help="Poll once and exit, for cron or Task Scheduler")
    watch.add_argument("--delegate", action="store_true",
                       help="Also run each newly queued ticket the readiness lint calls Ready (uses agent calls)")
    lint = sub.add_parser("lint", help="Check unplanned tickets for agent readiness; no model calls")
    lint.add_argument("--strict", action="store_true", help="Exit 1 unless every unplanned ticket is ready")
    project = sub.add_parser("project-issues", help="List repository issues from a GitHub Projects board")
    project.add_argument("url", help="GitHub Projects board URL")
    project.add_argument("--query", help="GitHub Projects filter, such as 'status:Ready'")
    project.add_argument("--limit", type=int, default=30, help="Maximum project items to scan (default: 30)")
    project.add_argument("--json", action="store_true", help="Print machine-readable issue links and titles")
    delegation = sub.add_parser("delegate", help="Run one queued task with required verification")
    delegation.add_argument("--task", required=True, help="Queued task ID from the project's backlog")
    delegation.add_argument("--preview", action="store_true", help="Show the task brief without starting work")
    delegation.add_argument("--draft-pr", metavar="BASE", help="Authorize a GitHub draft PR to this base branch after verification")
    delegation.add_argument("--remote", default="origin", help="Git push remote used for draft publication")
    delegation.add_argument("--confirmation", help=argparse.SUPPRESS)
    workspace = sub.add_parser("workspace", help="Open the graphical desktop workspace")
    workspace.add_argument("--browser", action="store_true", help="Use your browser instead of a native window")
    workspace.add_argument("--no-open", action="store_true", help="Print the local browser URL without opening it")
    workspace.add_argument("--port", type=int, default=0, help="Loopback port for browser preview")
    workspace.add_argument("--demo", action="store_true", help="Explore the workspace with sample data")
    workspace.set_defaults(implicit=False)

    sub.add_parser("doctor", help="Validate Git, backlog, configuration, and agent CLI connectivity")
    sub.add_parser("validate", help="Validate backlog structure and dependency graph without running agents")
    check = sub.add_parser("check", help="Read-only readiness audit; no model calls or project commands")
    check.add_argument("--json", action="store_true", help="Print machine-readable readiness results")
    check.add_argument("--connections", action="store_true",
                       help="Also check agent, GitHub, and tracker sign-ins with each CLI's local status command")
    runs = sub.add_parser("runs", help="List saved run snapshots without calling agents")
    runs.add_argument("--json", action="store_true", help="Print machine-readable run summaries")
    runs.add_argument("--status", choices=["unfinished", "paused", "complete"], help="Filter saved run status")

    manage = sub.add_parser("manage", help="Start a new autonomous manager run")
    manage.add_argument("--backlog", type=Path, default=None, help="Backlog path (default: config backlog_file)")

    resume = sub.add_parser("resume", help="Resume an existing manager run")
    resume.add_argument("--run-id", required=True)

    status = sub.add_parser("status", help="Show persisted state for a run")
    status.add_argument("--run-id", required=True)

    cleanup = sub.add_parser("cleanup", help="Remove linked worktrees for a finished/abandoned run; branches are retained")
    cleanup.add_argument("--run-id", required=True)
    for name, description in (
        ("takeover", "Claim a stopped task and show its worktree and handoff packet"),
        ("handback", "Checkpoint edits and return a task to Harbor for resume"),
    ):
        command = sub.add_parser(name, help=description)
        command.add_argument("--run-id", required=True)
        command.add_argument("--task", required=True)
    switch = sub.add_parser("switch-agent", help="Transfer a paused delegated task to a fresh session on another provider")
    switch.add_argument("--run-id", required=True)
    switch.add_argument("--provider", choices=["claude", "codex"], required=True)
    switch.add_argument("--model", required=True)
    switch.add_argument("--effort", default="medium")
    for name in ("stop", "report", "retry"):
        command = sub.add_parser(name, help={"stop": "Stop at the next agent boundary", "report": "Offline JSON or HTML run report", "retry": "Explicitly retry a blocked task"}[name])
        command.add_argument("--run-id", required=True)
        if name == "report":
            command.add_argument("--html", type=Path, help="Write an offline HTML dashboard")
        if name == "retry":
            command.add_argument("--task", required=True)
    preflight = sub.add_parser("preflight", help="Suggest checks, or execute the approved recipe in a disposable worktree")
    preflight_mode = preflight.add_mutually_exclusive_group()
    preflight_mode.add_argument("--run-checks", action="store_true", help="Execute configured shell commands; no model calls")
    preflight_mode.add_argument("--profile", choices=["python", "typescript"], help="Preview a verification recipe without running it")
    contract = sub.add_parser("contract", help="Import an operator-owned task agreement for future runs")
    contract.add_argument("--task", required=True)
    contract.add_argument("--file", type=Path, required=True)
    questions = sub.add_parser("questions", help="List unanswered questions from a saved run")
    questions.add_argument("--run-id", required=True)
    answer = sub.add_parser("answer", help="Record an answer; resume explicitly to continue")
    answer.add_argument("--run-id", required=True)
    answer.add_argument("--task", required=True)
    answer.add_argument("--question", required=True)
    answer.add_argument("--text", required=True)
    answer.add_argument("--expected-question", help=argparse.SUPPRESS)
    plan = sub.add_parser("approve-plan", help="Approve a task's plan, or request changes; resume to continue")
    plan.add_argument("--run-id", required=True)
    plan.add_argument("--task", required=True)
    plan.add_argument("--note", default="", help="Guidance for the implementer")
    plan.add_argument("--changes", action="store_true", help="Request a new plan instead of approving")
    review = sub.add_parser("review", help="Show acceptance evidence, review flags, and full task diffs without model calls")
    review.add_argument("--run-id", required=True)
    review.add_argument("--task")
    review.add_argument("--html", type=Path)
    draft = sub.add_parser("draft-pr", help="Export a completed task as a local Markdown pull request draft")
    draft.add_argument("--run-id", required=True)
    draft.add_argument("--task", required=True)
    draft.add_argument("--output", type=Path, help="Write Markdown to this path instead of stdout")
    publish = sub.add_parser("publish-pr", help="Verify and push a completed task, then open a GitHub draft PR")
    publish.add_argument("--run-id", required=True)
    publish.add_argument("--task", required=True)
    publish.add_argument("--base", required=True, help="Target GitHub branch at the saved run's starting commit")
    publish.add_argument("--remote", default="origin", help="Configured GitHub push remote (default: origin)")
    feedback = sub.add_parser("feedback", help="Record human review outcome and active review minutes")
    feedback.add_argument("--run-id", required=True)
    feedback.add_argument("--task", required=True)
    feedback.add_argument("--outcome", choices=["accepted", "rejected", "needs_changes"], required=True)
    feedback.add_argument("--minutes", type=float, required=True)
    feedback.add_argument("--supervision-minutes", type=float, help="Active time preparing/guiding this task, excluding review and repair")
    feedback.add_argument("--repair-minutes", type=float, help="Active time fixing this task, excluding review and supervision")
    feedback.add_argument("--note", default="")
    feedback.add_argument("--expected-checkpoint", help=argparse.SUPPRESS)
    revise = sub.add_parser("revise", help="Prepare a local revision from the current request for changes")
    revise.add_argument("--run-id", required=True)
    revise.add_argument("--task", required=True)
    revise.add_argument("--checkpoint", required=True)
    revise.add_argument("--review-time", required=True)
    pilot = sub.add_parser("pilot", help="Pilot measurement: direct-agent versus Task Harbor comparison trials")
    trials = pilot.add_subparsers(dest="pilot_command", required=True)
    compare = trials.add_parser("compare", help="Prepare or run an opt-in direct-agent versus Task Harbor comparison")
    compare.add_argument("--manifest", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)
    compare.add_argument("--live", action="store_true", help="Consumes model usage in both arms")
    compare.add_argument("--repetitions", type=int, default=1)
    outcome = trials.add_parser("feedback", help="Record human outcome and effort for one comparison trial; no model calls")
    outcome.add_argument("--experiment", type=Path, required=True)
    outcome.add_argument("--trial", required=True, help="Trial directory name, e.g. SEARCH-1-0-direct")
    outcome.add_argument("--outcome", choices=["accepted", "needs_changes", "rejected", "abandoned"], required=True)
    outcome.add_argument("--minutes", type=float, required=True, help="Active review minutes")
    outcome.add_argument("--supervision-minutes", type=float, required=True)
    outcome.add_argument("--repair-minutes", type=float, required=True)
    outcome.add_argument("--regressions", type=int, required=True, help="Regressions observed during human review")
    outcome.add_argument("--note", default="")
    summary = trials.add_parser("report", help="Summarize human acceptance, total effort, quality, and usage across both arms")
    summary.add_argument("--experiment", type=Path, required=True)
    summary.add_argument("--json", action="store_true")
    summary.add_argument("--html", type=Path, help="Write a standalone HTML report")
    return p


def load_config(repo: Path) -> Config:
    path = repo / ".manager" / "config.json"
    return Config.load(path)


def cmd_validate(repo: Path, cfg: Config) -> int:
    ensure_repo(repo)
    tasks = parse_backlog(repo / cfg.backlog_file)
    validate_tasks(tasks)
    blocked = []
    for t in tasks.values():
        missing = [d for d in t.dependencies if tasks[d].status.value != "COMPLETE"]
        if missing:
            blocked.append((t.task_id, missing))
    print(f"Valid backlog: {len(tasks)} task(s)")
    if blocked:
        print("Currently dependency-blocked:")
        for tid, deps in blocked:
            print(f"  {tid}: {', '.join(deps)}")
    return 0


def cmd_doctor(repo: Path, cfg: Config) -> int:
    cmd_validate(repo, cfg)
    # A transient throwaway run object is unnecessary; invoke Claude through a small temporary run context.
    from .providers import create_client
    hooks = repo / cfg.manager_dir / "doctor-hooks"
    client = create_client(cfg, hooks)
    result = client.probe(repo)
    if result.text.strip().upper() != "OK":
        raise ManagerError(f"Agent probe failed: {result.text}")
    print(f"{cfg.provider} CLI: OK (model={cfg.model}, effort={cfg.effort})")
    print(f"Git branch: {git(repo, 'branch', '--show-current').stdout}")
    print("Doctor checks passed.")
    return 0


def cmd_status(repo: Path, cfg: Config, run_id: str) -> int:
    state_file = repo / cfg.manager_dir / "runs" / run_id / "state.json"
    if not state_file.exists():
        raise ManagerError(f"Run not found: {run_id}")
    state = load_state(state_file)
    print(f"Run: {state.run_id}")
    print(f"Integration branch: {state.integration_branch}")
    print(f"QA passes since review: {state.qa_passes_since_review}")
    print(f"Paused: {state.paused}")
    if state.stop_reason:
        print(f"Stop reason: {state.stop_reason}")
    print("Usage: " + json.dumps(run_report(state_file.parent)["usage"]))
    print("Tasks:")
    for t in state.tasks.values():
        blocked = f" | blocked: {t.blocked_reason}" if t.blocked_reason else ""
        print(f"  {t.task_id:16} {t.status.value:12} {t.priority.value:14}{blocked}")
    return 0


def cmd_cleanup(repo: Path, cfg: Config, run_id: str) -> int:
    state_file = repo / cfg.manager_dir / "runs" / run_id / "state.json"
    if not state_file.exists():
        raise ManagerError(f"Run not found: {run_id}")
    manager = Orchestrator.resume(repo, cfg, run_id)
    manager._acquire_run_lock()
    try:
        state = manager.state = load_state(state_file)
        manager._require_agent_ownership()
        from .gitops import worktree_remove
        root = manager.paths.worktrees_root.resolve()
        candidates = [Path(t.worktree_path) for t in state.tasks.values() if t.worktree_path]
        candidates.append(Path(state.integration_worktree))
        for path in candidates:
            if not path.resolve().is_relative_to(root):
                raise ManagerError(f"Refusing cleanup outside run worktree root: {path}")
        for path in candidates:
            worktree_remove(repo, path, force=True)
    finally:
        manager._release_run_lock()
    print("Linked worktrees removed. Local branches and run artifacts were retained.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = args.repo.resolve()
    try:
        if args.command == "guide":
            from .help import GUIDE
            print(GUIDE)
            return 0
        if args.command == "demo":
            from .onboarding import demo
            return demo(args.output)
        if args.command == "setup":
            from .onboarding import setup
            return setup(repo, args)
        if args.command == "add-task":
            from .onboarding import add_task
            return add_task(repo, args)
        if args.command == "import-issue":
            from .tracker_issues import import_issue, import_labeled_issues
            if bool(args.url) == bool(args.label):
                raise ValueError("Provide either an issue URL or --label, not both.")
            if args.label:
                return import_labeled_issues(repo, args.label, limit=args.limit, tracker=args.tracker)
            if not args.accept:
                raise ValueError("Provide at least one --accept criterion with an issue URL.")
            return import_issue(repo, args.url, args.accept)
        if args.command == "roadmap":
            from .roadmap_cli import roadmap_command
            return roadmap_command(repo, args)
        if args.command == "ledger":
            from .ledger import ledger_command
            return ledger_command(repo, args)
        if args.command == "nudges":
            from .desktop import nudges_command
            return nudges_command(repo, args)
        if args.command == "watch":
            from .watch import watch
            return watch(repo, args.label, tracker=args.tracker, interval=args.interval, limit=args.limit,
                         once=args.once, delegate_new=args.delegate)
        if args.command == "lint":
            from .roadmap_cli import lint_command
            return lint_command(repo, args)
        if args.command == "project-issues":
            from .github_issues import project_issues
            return project_issues(repo, args)
        if args.command == "delegate":
            from .delegation import delegate
            return delegate(repo, args)
        if args.command == "pilot" and args.pilot_command in {"feedback", "report"}:
            from .pilot_reporting import run_command
            return run_command(args)
        if getattr(args, "run_id", None) is not None and (not args.run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in args.run_id)):
            raise ValueError("Invalid run ID")
        if args.command == "workspace":
            from .desktop import open_workspace
            target = None if args.demo else repo
            if getattr(args, "implicit", False) and git(repo, "rev-parse", "--is-inside-work-tree", check=False).stdout != "true":
                target = None  # Outside a repository, open the workspace and let the user choose a project.
            return open_workspace(target, browser=args.browser or args.no_open,
                                  auto_open=not args.no_open, port=args.port)
        if args.command == "pilot":
            from .comparison import compare
            result = compare(args.manifest.resolve(), args.output.resolve(), live=args.live, repetitions=args.repetitions)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"check", "runs"}:
            from .offline import run_offline
            return run_offline(args, repo)
        if args.command == "draft-pr":
            from .offline import read_config
            from .reporting import draft_pr_body
            from .state import atomic_write_text
            run_dir = repo / read_config(repo).manager_dir / "runs" / args.run_id
            body = draft_pr_body(run_report(run_dir), args.task)
            if args.output:
                atomic_write_text(args.output, body)
                print(f"Draft PR body: {args.output.resolve()}")
            else:
                print(body, end="")
            return 0
        if args.command == "publish-pr":
            from .publishing import publish_pr
            return publish_pr(repo, args)
        if args.command == "preflight" and args.profile:
            from dataclasses import asdict
            from .preflight import project_recipe
            print(json.dumps(asdict(project_recipe(repo, args.profile)), indent=2))
            return 0
        cfg = load_config(repo)
        if args.command in {"preflight", "contract", "questions", "answer", "approve-plan", "review", "feedback", "takeover",
                            "handback", "switch-agent", "revise"}:
            from .operator_commands import run_operator_command
            return run_operator_command(args, repo, cfg)
        if args.command in {"report", "stop", "retry"}:
            run_dir = repo / cfg.manager_dir / "runs" / args.run_id
            if not (run_dir / "state.json").exists():
                raise ManagerError(f"Run not found: {args.run_id}")
            if args.command == "report":
                report = run_report(run_dir)
                if args.html:
                    write_html(report, args.html)
                    print(f"Report: {args.html.resolve()}")
                else:
                    print(json.dumps(report, indent=2))
                return 0
            if args.command == "stop":
                atomic_write_json(run_dir / "stop-request.json", {"requested": True})
                print("Stop requested. In-flight calls finish; no new calls will start.")
                return 0
            manager = Orchestrator.resume(repo, cfg, args.run_id)
            manager._acquire_run_lock()
            try:
                manager.state = load_state(run_dir / "state.json")
                manager._require_agent_ownership()
                task = manager.state.tasks.get(args.task)
                if task is None or not task.blocked:
                    raise ManagerError("retry requires an existing blocked task")
                manager._recover_interrupted_tasks()
                task.blocked_reason = None
                task.blocked_kind = None
                task.failure_signature = None
                task.identical_failures = 0
                task.qa_failures = 0
                task.generation = 0
                task.implementer_session_id = None
                task.status = TaskStatus.READY if task.worktree_path else TaskStatus.UNPLANNED
                task.resume_mode = "implementation"
                manager._event("OPERATOR_RETRY", task_id=task.task_id)
                manager._sync_backlog()
            finally:
                manager._release_run_lock()
            print("Task retry recorded. Resume the run to continue; usage budgets remain cumulative.")
            return 0
        if args.command == "validate":
            return cmd_validate(repo, cfg)
        if args.command == "doctor":
            return cmd_doctor(repo, cfg)
        if args.command == "manage":
            backlog = args.backlog
            if backlog is not None and not backlog.is_absolute():
                backlog = repo / backlog
            with backlog_lock(repo, "dispatch.lock"):
                manager = Orchestrator.start(repo, cfg, backlog)
            print(f"Run ID: {manager.state.run_id}")
            print(f"Integration branch: {manager.state.integration_branch}")
            manager.run()
            print(f"Stopped: {manager.state.stop_reason}")
            return 0 if not manager.state.paused else 2
        if args.command == "resume":
            manager = Orchestrator.resume(repo, cfg, args.run_id)
            manager.run()
            print(f"Stopped: {manager.state.stop_reason}")
            if manager.state.draft_pr_url:
                print(f"Draft PR: {manager.state.draft_pr_url}")
            if manager.state.draft_pr_error:
                print(f"Draft PR: {manager.state.draft_pr_error}")
            task = manager.state.tasks.get(manager.state.delegated_task)
            return 0 if not manager.state.paused and (task is None or task.status == TaskStatus.COMPLETE) else 2
        if args.command == "status":
            return cmd_status(repo, cfg, args.run_id)
        if args.command == "cleanup":
            return cmd_cleanup(repo, cfg, args.run_id)
        raise ManagerError(f"Unknown command: {args.command}")
    except (ManagerError, OSError, ValueError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
