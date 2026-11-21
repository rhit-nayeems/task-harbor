"""Local operator actions; no model calls."""
import json
import math
from datetime import datetime, timezone

from .backlog import parse_backlog
from .contracts import load_contracts, validate_contract, unanswered
from .gitops import head, ensure_repo
from .handoff import hand_back, switch_agent, take_over
from .models import TaskStatus
from .orchestrator import Orchestrator
from .preflight import baseline, suggestions
from .evidence import evidence_drift
from .reporting import load_feedback, run_report, task_evidence, write_html, review_text
from .revisions import prepare_revision
from .state import atomic_write_json, load_state


def run_operator_command(args, repo, cfg):
    root = repo / cfg.manager_dir
    if args.command == "preflight":
        ensure_repo(repo)
        if not args.run_checks:
            print(json.dumps({"suggestions_not_executed": suggestions(repo), "approved_commands": cfg.verification_commands,
                              "setup_commands": cfg.setup_commands,
                              "next": "Edit .manager/config.json, then preflight --run-checks"}, indent=2))
            return 0
        result = baseline(repo, cfg, head(repo))
        atomic_write_json(root / "preflight.json", result)
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "PASS" else 2
    if args.command == "contract":
        tasks = parse_backlog(repo / cfg.backlog_file)
        if args.task not in tasks:
            raise ValueError("Task not found in backlog")
        contract = validate_contract(json.loads(args.file.read_text(encoding="utf-8")), len(tasks[args.task].acceptance_criteria))
        contracts = load_contracts(repo, cfg.manager_dir)
        contracts[args.task] = contract
        atomic_write_json(root / "contracts.json", contracts)
        print("Agreement saved for future runs. Existing runs keep their saved agreement.")
        return 0
    run_dir = root / "runs" / args.run_id
    if args.command == "review":
        report = run_report(run_dir)
        if args.html:
            if args.task:
                report["tasks"] = [t for t in report["tasks"] if t["id"] == args.task]
                if not report["tasks"]:
                    raise ValueError("Task not found")
            write_html(report, args.html)
            print(f"Review: {args.html.resolve()}")
        else:
            print(review_text(report, args.task))
        return 0
    if args.command == "questions":
        state = load_state(run_dir / "state.json")
        print(json.dumps({t.task_id: unanswered(t.contract) for t in state.tasks.values()
                          if unanswered(t.contract)}, indent=2))
        for t in state.tasks.values():
            for key in unanswered(t.contract):
                if suggestions := t.contract.get("options", {}).get(key):
                    print(f"{t.task_id} {key} suggested answers: " + " | ".join(suggestions))
        return 0
    manager = Orchestrator.resume(repo, cfg, args.run_id)
    manager._acquire_run_lock()
    try:
        manager.state = load_state(run_dir / "state.json")
        if args.command == "switch-agent":
            packet = switch_agent(manager, provider=args.provider, model=args.model, effort=args.effort)
            print(f"{args.provider} selected for this run. Handoff packet: {packet}\nResume the run to continue.")
            return 0
        task = manager.state.tasks.get(args.task)
        if task is None:
            raise ValueError("Task not found")
        if args.command == "revise":
            prepare_revision(manager, task, args.checkpoint, args.review_time)
            print("Revision prepared. Resume the run to start work.")
        elif args.command == "takeover":
            claim = take_over(manager, task)
            print(f'Worktree: {claim["worktree"]}\nBranch: {claim["branch"]}\nHandoff packet: {claim["packet"]}')
        elif args.command == "handback":
            commit = hand_back(manager, task)
            print(f"Returned {task.task_id} at {commit}. Resume the run to continue.")
        elif args.command == "approve-plan":
            if task.plan_status != "awaiting" or task.blocked_kind != "plan_approval":
                raise ValueError("This task has no plan waiting for approval.")
            note = " ".join(args.note.split()) or None
            if args.changes and not note:
                raise ValueError("Describe the changes you want in --note.")
            task.blocked_reason = task.blocked_kind = None
            task.plan_feedback = note
            if args.changes:
                # The next planning call starts fresh with the operator's note.
                task.plan_status = None
                task.implementer_session_id = None
                manager._event("PLAN_CHANGES_REQUESTED", task_id=args.task)
                print("Plan changes requested. Resume the run to get a new plan.")
            else:
                task.plan_status = "approved"
                task.next_action = "Implement the approved plan"
                manager._event("PLAN_APPROVED", task_id=args.task)
                print("Plan approved. Resume the run to implement it.")
            manager._sync_backlog()
        elif args.command == "answer":
            contract = task.contract
            if args.question not in contract.get("questions", {}) or not args.text.strip():
                raise ValueError("Supply a known question ID and a nonempty answer")
            if args.expected_question is not None and unanswered(contract).get(args.question) != args.expected_question:
                raise ValueError("The question changed or was answered. Refresh the ticket before replying.")
            contract.setdefault("answers", {})[args.question] = args.text
            if not unanswered(contract) and task.blocked_kind == "clarification":
                task.blocked_reason = None
                task.blocked_kind = None
            manager._event("OPERATOR_ANSWER", task_id=args.task, question_id=args.question)
            manager._sync_backlog()
            print("Answer saved. Resume the run to continue.")
        else:
            expected = args.expected_checkpoint
            if expected is not None and (
                not expected or task.status != TaskStatus.COMPLETE or task.checkpoint_commit != expected
                or task_evidence(run_dir, task).get("checkpoint_commit") != expected
            ):
                raise ValueError("This review needs the current completed checkpoint and its evidence. Refresh the ticket.")
            if not math.isfinite(args.minutes) or args.minutes < 0:
                raise ValueError("Review minutes must be finite and nonnegative")
            if args.outcome == "accepted" and (drift := evidence_drift(repo, task, manager.state.integration_branch, cfg)):
                raise ValueError("The verified evidence is stale, so it cannot be accepted: " + " ".join(drift)
                                 + " Request changes, or hand the edits back to Harbor for verification.")
            supervision = getattr(args, "supervision_minutes", None)
            repair = getattr(args, "repair_minutes", None)
            if any(value is not None and (not math.isfinite(value) or value < 0) for value in (supervision, repair)):
                raise ValueError("Supervision and repair minutes must be finite and nonnegative")
            entries = load_feedback(run_dir)
            entries.append({"task": args.task, "outcome": args.outcome, "active_review_minutes": args.minutes,
                            "active_supervision_minutes": supervision, "active_repair_minutes": repair,
                            "active_engineer_minutes": args.minutes + supervision + repair
                            if supervision is not None and repair is not None else None,
                            "note": args.note, "checkpoint": task.checkpoint_commit,
                            "time": datetime.now(timezone.utc).isoformat()})
            atomic_write_json(run_dir / "feedback.json", entries)
            print("Review feedback saved.")
    finally:
        manager._release_run_lock()
    return 0
