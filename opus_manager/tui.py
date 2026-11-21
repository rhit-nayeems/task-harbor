"""Terminal dashboard with explicit project and run controls."""
from __future__ import annotations

import json
import asyncio
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.screen import ModalScreen
from textual.containers import Horizontal, VerticalScroll, Vertical
from textual.widgets import Button, DataTable, Footer, Select, Static, ProgressBar, Input, TextArea

from .config import Config
from .reporting import run_report
from .help import GUIDE
from .desktop_actions import launch_run
from .reporting import review_text
from .state import load_state


class ProjectSetup(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ProjectSetup { align: center middle; background: #000000 70%; }
    #setup-panel { width: 88%; height: 92%; border: round #66e3c4; padding: 1 2; background: #111e2c; }
    #setup-panel Static { height: auto; margin-top: 1; }
    #setup-panel Input, #setup-panel Select { margin-bottom: 1; }
    #setup-panel TextArea { height: 5; }
    #setup-fields { height: 1fr; }
    #setup-buttons { height: 3; margin-top: 1; }
    #setup-error { color: #ff9c9c; }
    """

    def __init__(self, repo):
        super().__init__()
        self.repo = repo
        from .offline import read_config
        self.cfg = read_config(repo)

    def compose(self):
        with Vertical(id="setup-panel"):
            with VerticalScroll(id="setup-fields"):
                yield from self.fields()
            yield Static("", id="setup-error", markup=False)
            with Horizontal(id="setup-buttons"):
                yield Button("Save setup", id="setup-save", variant="success")
                yield Button("Cancel", id="setup-cancel")

    def fields(self):
        yield Static("Set up your project. No model calls or checks run here.")
        yield Static("Provider")
        yield Select([("Claude Code", "claude"), ("Codex", "codex")], value=self.cfg.provider, allow_blank=False, id="setup-provider")
        yield Static("Model available in your account")
        yield Input(self.cfg.model, id="setup-model")
        yield Static("Verification commands (one per line; required)")
        yield TextArea("\n".join(self.cfg.verification_commands), id="setup-checks")
        yield Static("Maximum calls per run (not a token or dollar limit)")
        yield Input(str(self.cfg.max_agent_calls or 20), id="setup-limit")
        yield Static("Add a task. Required for a new backlog; leave title blank to keep an existing backlog.")
        from .onboarding import next_task_id
        yield Input(next_task_id(self.repo / self.cfg.backlog_file), placeholder="Unique task ID", id="setup-task-id")
        yield Input(placeholder="One small change to implement", id="setup-task-title")
        yield Static("Acceptance criteria (one observable result per line)")
        yield TextArea(id="setup-criteria")

    def action_cancel(self):
        self.dismiss(None)

    def on_select_changed(self, event):
        event.stop()
        model = self.query_one("#setup-model", Input)
        if str(event.value) != self.cfg.provider and model.value == self.cfg.model:
            model.value = ""

    def on_button_pressed(self, event):
        event.stop()
        if event.button.id == "setup-cancel":
            self.action_cancel()
        elif event.button.id == "setup-save":
            import contextlib
            import io
            from types import SimpleNamespace
            from .onboarding import existing_tasks, setup
            try:
                title = self.query_one("#setup-task-title", Input).value.strip()
                if not title and not existing_tasks(self.repo / self.cfg.backlog_file):
                    raise ValueError("Add your first task title and acceptance criteria.")
                checks = [c.strip() for c in self.query_one("#setup-checks", TextArea).text.splitlines() if c.strip()]
                if not checks:
                    raise ValueError("Add at least one verification command.")
                args = SimpleNamespace(provider=str(self.query_one("#setup-provider", Select).value),
                    model=self.query_one("#setup-model", Input).value.strip(), check=checks,
                    max_agent_calls=int(self.query_one("#setup-limit", Input).value),
                    task_id=self.query_one("#setup-task-id", Input).value.strip() if title else None,
                    title=title or None, accept=self.query_one("#setup-criteria", TextArea).text.splitlines() if title else None)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    setup(self.repo, args, interactive=False)
                self.dismiss(output.getvalue())
            except (OSError, ValueError, RuntimeError) as exc:
                self.query_one("#setup-error", Static).update(str(exc))


class ConfirmRun(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ConfirmRun { align: center middle; background: #000000 70%; }
    #confirm-panel { width: 80%; height: 78%; border: round #66e3c4; padding: 1 2; background: #111e2c; }
    #confirm-body { height: 1fr; }
    #confirm-text { height: auto; margin-bottom: 1; }
    #confirm-buttons { height: 3; }
    """

    def __init__(self, description: str):
        super().__init__()
        self.description = description

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-panel"):
            with VerticalScroll(id="confirm-body"):
                yield Static(self.description, id="confirm-text", markup=False)
            with Horizontal(id="confirm-buttons"):
                yield Button("Start agent work", id="confirm-start", variant="success")
                yield Button("Cancel", id="cancel-start")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-start")


class SelectTask(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    SelectTask { align: center middle; background: #000000 70%; }
    #delegate-panel { width: 90%; height: auto; max-height: 90%; border: round #66e3c4; padding: 1 2; background: #111e2c; }
    #delegate-panel Static { height: auto; margin-top: 1; }
    """

    def __init__(self, tasks):
        super().__init__()
        self.tasks = tasks

    def compose(self):
        with VerticalScroll(id="delegate-panel"):
            yield Static("Choose one backlog task")
            yield Select([(f"{task.task_id} — {task.title}", task.task_id) for task in self.tasks], id="delegate-task")
            yield Static("GitHub base branch for a draft PR (optional, uses origin)")
            yield Input(placeholder="Leave blank for local review", id="delegate-base")
            yield Static("", id="delegate-error", markup=False)
            with Horizontal(classes="modal-buttons"):
                yield Button("Review brief", id="delegate-next", variant="primary")
                yield Button("Cancel", id="delegate-cancel")

    def action_cancel(self):
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        if event.button.id == "delegate-cancel":
            self.action_cancel()
        elif event.button.id == "delegate-next":
            selected = self.query_one("#delegate-task", Select).value
            if selected == Select.BLANK:
                self.query_one("#delegate-error", Static).update("Select a task first.")
                return
            self.dismiss((str(selected), self.query_one("#delegate-base", Input).value.strip() or None))


class HelpScreen(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close"), ("f1", "dismiss", "Close")]
    DEFAULT_CSS = """
    HelpScreen { align: center middle; background: #000000 70%; }
    #help-panel { width: 85%; height: 90%; border: round #66e3c4; padding: 1 2; background: #111e2c; }
    #help-text { height: auto; }
    """

    def __init__(self, content: str = GUIDE):
        super().__init__()
        self.content = content

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help-panel"):
            yield Button("Close (Esc)", id="close-help", variant="primary")
            yield Static(self.content, id="help-text", markup=False)

    def on_button_pressed(self) -> None:
        self.dismiss()


def runs_directory(repo: Path) -> Path:
    # Config.load migrates files; monitoring must remain read-only.
    path = repo / ".manager" / "config.json"
    raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return repo / Config(manager_dir=raw.get("manager_dir", ".manager")).manager_dir / "runs"


def event_tail(path: Path) -> str:
    """Bound reads even for runs with large event logs; ignore partial last writes."""
    if not path.exists():
        return "No events recorded yet."
    with path.open("rb") as stream:
        stream.seek(0, 2)
        start = max(0, stream.tell() - 16384)
        stream.seek(start)
        lines = stream.read().decode("utf-8", errors="replace").splitlines()
    if start:
        lines = lines[1:]
    events = []
    for line in lines:
        try:
            item = json.loads(line)
            events.append(f'{str(item.get("time", ""))[11:19]}  {item.get("kind", "event")}  {item.get("task_id", "")}')
        except (ValueError, AttributeError):
            continue
    return "\n".join(events[-8:]) or "No events recorded yet."


class HarborApp(App):
    TITLE = "Task Harbor"
    BINDINGS = [("f1", "help", "Help"), ("e", "evidence", "Evidence"), ("p", "preflight", "Preflight"), ("q", "quit", "Quit"), ("r", "reload", "Refresh"), ("tab", "focus_next", "Next pane")]
    CSS = """
    Screen { background: #0b111b; color: #d9e4ef; }
    #brand { height: 5; padding: 1 2; background: #111e2c; color: #66e3c4; text-style: bold; }
    #workspace { height: 1; margin: 0 2; color: #8295aa; }
    #actions { height: 3; margin: 1 2 0 2; }
    #actions Button { min-width: 9; width: 1fr; margin-right: 1; }
    #action-result { height: auto; max-height: 5; margin: 0 2; color: #f2c777; }
    #welcome { height: auto; padding: 1 2; margin: 1 2; border: round #66e3c4; background: #111e2c; }
    #completion { height: 1; margin: 0 2; }
    #run-picker { background: #111e2c; }
    #run-picker { margin: 1 2 0 2; }
    #summary { height: 5; margin: 0 2; }
    .metric { width: 1fr; border: round #294158; padding: 0 1; margin-right: 1; }
    #body { height: 1fr; margin: 0 2; }
    #tasks { width: 2fr; height: 1fr; border: round #294158; background: #101b29; }
    #tasks, #details-pane, #events { border-title-color: #66e3c4; }
    #details-pane { width: 1fr; min-width: 25; border: round #294158; margin-left: 1; padding: 0 1; }
    #details { height: auto; }
    #events { height: 11; margin: 0 2; padding: 0 1; border: round #294158; color: #8295aa; }
    #notice { height: auto; max-height: 4; margin: 0 2; color: #f2c777; }
    DataTable > .datatable--cursor { background: #214c52; color: #ffffff; }
    DataTable > .datatable--header { background: #152638; color: #66e3c4; }
    Footer { background: #111e2c; }
    .compact #body { layout: vertical; }
    .compact #brand { height: 3; padding: 0 2; }
    .compact #summary { height: 4; }
    .compact #tasks { width: 1fr; height: 1fr; }
    .compact #details-pane { width: 1fr; height: 6; margin-left: 0; }
    .compact #events { height: 6; }
    """

    def __init__(self, repo: Path, run_id: str | None = None):
        super().__init__()
        self.repo = repo
        self.runs = runs_directory(repo)
        self.selected_run = run_id
        self.report: dict | None = None
        self.run_names: list[str] = []
        self.launched_process = None
        self.launch_log: Path | None = None
        self.action_busy = False
        self.resume_target: str | None = None
        self.awaiting_new_run: set[str] | None = None

    def compose(self) -> ComposeResult:
        yield Static("▰ ▰ ▰  TASK HARBOR\n       Plan → Build → Verify → Review", id="brand")
        yield Static(str(self.repo), id="workspace", markup=False)
        with Horizontal(id="actions"):
            yield Button("Set up", id="setup")
            yield Button("Validate", id="validate")
            yield Button("New run", id="start", variant="success")
            yield Button("Delegate", id="delegate")
            yield Button("Resume", id="resume")
            yield Button("Stop", id="stop", variant="warning")
            yield Button("Review", id="review")
        yield Static("", id="action-result", markup=False)
        yield Static("No runs yet.\nClick Set up to configure checks and your first task.\nPress F1 for help or try task-harbor demo in a terminal.", id="welcome", markup=False)
        yield Select([], prompt="Choose a run", id="run-picker")
        with Horizontal(id="summary"):
            for name in ("progress", "provider", "calls", "cost"):
                yield Static("—", id=name, classes="metric", markup=False)
        yield ProgressBar(total=1, show_eta=False, id="completion")
        with Horizontal(id="body"):
            yield DataTable(id="tasks", cursor_type="row")
            with VerticalScroll(id="details-pane"):
                yield Static("", id="details", markup=False)
        yield Static("", id="events", markup=False)
        yield Static("", id="notice", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Task", "State", "Title")
        table.border_title = "TASKS"
        self.query_one("#details-pane").border_title = "TASK DETAILS"
        self.query_one("#events").border_title = "RECENT EVENTS"
        self.action_reload()
        self.set_interval(2, self.action_reload)
        table.focus()

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def setup_finished(self, message):
        if message:
            self.runs = runs_directory(self.repo)
            self.action_message(message)
            self.action_reload()

    def action_evidence(self) -> None:
        if self.report and self.report["tasks"]:
            row = self.query_one(DataTable).cursor_row
            task = self.report["tasks"][min(row, len(self.report["tasks"]) - 1)]
            self.push_screen(HelpScreen(review_text(self.report, task["id"])))
        else:
            self.action_message("Select a saved run and task to inspect its evidence.")

    def action_preflight(self) -> None:
        from .preflight import suggestions
        suggested = suggestions(self.repo)
        self.push_screen(HelpScreen("PROJECT PREFLIGHT\n\nSuggested checks (not executed):\n"
                                    + "\n".join(suggested or ["No known commands detected."])
                                    + "\n\nReview verification_commands, setup_commands, required_env and required_executables in .manager/config.json.\n"
                                    "Then run: task-harbor preflight --run-checks\n\n"
                                    "Set require_verification to true to pause before model calls when baseline checks do not pass."))

    def action_message(self, message: str) -> None:
        self.screen_stack[0].query_one("#action-result", Static).update(message)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        action = event.button.id
        if action == "review":
            event.stop()
            self.action_evidence()
            return
        if action not in {"setup", "validate", "start", "resume", "stop", "delegate"}:
            return
        event.stop()
        if self.action_busy:
            return
        if action == "setup":
            try:
                self.push_screen(ProjectSetup(self.repo), self.setup_finished)
            except (OSError, ValueError, TypeError) as exc:
                self.action_message(str(exc))
            return
        if action == "delegate":
            if self.launched_process and self.launched_process.poll() is None:
                self.action_message("A run launched here is still running. Stop it or wait before launching another.")
                return
            from .backlog import parse_backlog
            from .models import TaskStatus
            from .offline import read_config
            try:
                tasks = parse_backlog(self.repo / read_config(self.repo).backlog_file)
                queued = [task for task in tasks.values() if task.status != TaskStatus.COMPLETE and task.acceptance_criteria]
                if not queued:
                    raise ValueError("Add or import a task with acceptance criteria first.")
                self.push_screen(SelectTask(queued), self.review_delegation)
            except (OSError, ValueError, TypeError) as exc:
                self.action_message(str(exc))
            return
        if action in {"start", "resume"}:
            if self.launched_process and self.launched_process.poll() is None:
                self.action_message("A run launched here is still running. Stop it or wait before launching another.")
                return
            try:
                path = self.repo / ".manager" / "config.json"
                if not path.exists():
                    raise ValueError("Use Set up first to configure your checks and tasks.")
                raw = json.loads(path.read_text(encoding="utf-8"))
                cfg = Config(**{k: v for k, v in raw.items() if k in Config.__dataclass_fields__})
                self.resume_target = self.selected_run if action == "resume" else None
                if action == "resume" and not self.resume_target:
                    raise ValueError("Select a saved run to resume.")
                if self.resume_target:
                    state = load_state(self.runs / self.resume_target / "state.json")
                    if state.human_takeover:
                        raise ValueError("Hand the task back to Harbor before resuming.")
                    if state.agent_override:
                        cfg = replace(cfg, **state.agent_override)
                verb = f"Resume {self.resume_target}" if self.resume_target else "Start a new run"
                self.push_screen(ConfirmRun(
                    f"{verb}\n\nProject: {self.repo}\nProvider: {cfg.provider}\nModel: {cfg.model}\n"
                    f"Agent call limit: {cfg.max_agent_calls or 'Unlimited'}\n\n"
                    "This starts model calls and changes code in isolated Git worktrees. "
                    "Review your backlog and configuration first.\n\n"
                    "Work continues if you close the dashboard. Stop waits for in-flight calls."
                ), self.confirm_launch)
            except (OSError, ValueError, TypeError) as exc:
                self.action_message(str(exc))
            return
        command = action
        args = [sys.executable, "-m", "task_harbor", "--repo", str(self.repo), command]
        if action == "stop":
            if not self.selected_run:
                self.action_message("Select a run to stop.")
                return
            args += ["--run-id", self.selected_run]
        self.action_busy = True
        self.action_message(f"Running {command}…")
        try:
            process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            output, _ = await process.communicate()
            self.action_message(output.decode("utf-8", errors="replace")[-1600:])
            self.runs = runs_directory(self.repo)
        except (OSError, ValueError) as exc:
            self.action_message(str(exc))
        finally:
            self.action_busy = False
            self.action_reload()

    def confirm_launch(self, confirmed: bool) -> None:
        if not confirmed:
            return
        try:
            self.runs = runs_directory(self.repo)
            self.launched_process, self.launch_log = launch_run(self.repo, self.runs, self.resume_target)
            if not self.resume_target:
                self.awaiting_new_run = set(self.run_names)
            self.action_message(f"Agent work launched. Closing this window won't stop it.\nLaunch output: {self.launch_log}")
        except (OSError, ValueError) as exc:
            self.action_message(f"Could not launch: {exc}")

    def review_delegation(self, selected):
        if selected is None:
            return
        from .delegation import delegation_brief
        task_id, base = selected
        try:
            brief = delegation_brief(self.repo, task_id, base)
        except (OSError, ValueError, RuntimeError) as exc:
            self.action_message(str(exc))
            return
        command = ["--task", task_id, "--confirmation", brief.confirmation]
        if base:
            command.extend(["--draft-pr", base])
        self.push_screen(ConfirmRun(brief.text), lambda confirmed: self.confirm_delegation(confirmed, command))

    def confirm_delegation(self, confirmed: bool, command: list[str]) -> None:
        if not confirmed:
            return
        try:
            self.runs = runs_directory(self.repo)
            self.launched_process, self.launch_log = launch_run(self.repo, self.runs, delegation=command)
            self.awaiting_new_run = set(self.run_names)
            self.action_message(f"Task delegated. Work continues if you close the dashboard.\nLaunch output: {self.launch_log}")
        except (OSError, ValueError) as exc:
            self.action_message(f"Could not launch: {exc}")

    def on_resize(self) -> None:
        self.screen.set_class(self.size.width < 95, "compact")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value != Select.BLANK:
            self.selected_run = str(event.value)
            self.action_reload()

    def action_reload(self) -> None:
        if isinstance(self.screen, ModalScreen):
            return
        try:
            if self.launched_process and self.launched_process.poll() is not None:
                code = self.launched_process.returncode
                detail = ""
                if code and self.launch_log and self.launch_log.exists():
                    with self.launch_log.open("rb") as stream:
                        stream.seek(0, 2)
                        stream.seek(max(0, stream.tell() - 1000))
                        detail = "\n" + stream.read().decode("utf-8", errors="replace")
                self.action_message(f"Launched process finished (exit {code}). Output: {self.launch_log}{detail}")
                self.launched_process = None
            names = sorted((p.parent.name for p in self.runs.glob("*/state.json")), reverse=True)
            if self.awaiting_new_run is not None:
                created = [name for name in names if name not in self.awaiting_new_run]
                if created:
                    self.selected_run = created[0]
                    self.awaiting_new_run = None
            self.query_one("#run-picker").display = bool(names)
            for button in ("resume", "stop"):
                self.query_one(f"#{button}", Button).disabled = not bool(names)
            if names != self.run_names:
                if self.selected_run in self.run_names and self.selected_run not in names:
                    self.selected_run = names[0] if names else None
                self.run_names = names
                picker = self.query_one(Select)
                picker.set_options([(name, name) for name in names])
                if self.selected_run is None and names:
                    self.selected_run = names[0]
                if self.selected_run in names:
                    picker.value = self.selected_run
            if not self.selected_run:
                config_exists = (self.repo / ".manager" / "config.json").exists()
                self.query_one("#welcome", Static).update(
                    "No runs yet. A run is one execution of your backlog.\n\n"
                    + ("1  Click Set up to choose a provider, checks, limits, and your first task.\n" if not config_exists else "1  Use Set up to review configuration or add another task.\n")
                    + "2  Commit project changes; run task-harbor preflight --run-checks.\n"
                    "3  Click Validate to check task requirements.\n4  Click New run to review settings and start.\n\n"
                    f"Looking for runs in: {self.runs}\nPress F1 for help."
                )
                self.query_one("#welcome").display = True
                for selector in ("#body", "#events", "#summary", "#completion"):
                    self.query_one(selector).display = False
                self.clear_run("No runs yet.\nClick Set up, or use task-harbor setup.\nTry task-harbor demo in a terminal without using a provider.")
                return
            self.query_one("#welcome").display = False
            for selector in ("#body", "#events", "#summary", "#completion"):
                self.query_one(selector).display = True
            self.query_one("#events").display = self.size.height >= 36
            run_dir = self.runs / self.selected_run
            report = run_report(run_dir)
            events = event_tail(run_dir / "events.jsonl")
            updated = datetime.fromtimestamp((run_dir / "state.json").stat().st_mtime).strftime("%H:%M:%S")
            self.query_one("#events", Static).update(events)
            if report["paused"]:
                state = "Paused"
            elif report["draft_pr_ready"] and (not report["draft_pr_url"] or report.get("draft_pr_update_pending")):
                state = "Draft PR pending"
            else:
                state = "Complete" if report["completed"] == report["total"] else "Saved state"
            result = report.get("draft_pr_error") or report.get("draft_pr_url") or report["stop_reason"]
            self.query_one("#notice", Static).update(f'{state} · saved {updated} · refreshes every 2s · {result or "Viewing saved progress. F1 for help."}')
            if report == self.report:
                return
            table = self.query_one(DataTable)
            row = table.cursor_row
            selected = self.report["tasks"][row]["id"] if self.report and row < len(self.report["tasks"]) else None
            self.report = report
            self.query_one(ProgressBar).update(total=max(1, report["total"]), progress=report["completed"])
            usage = report["usage"]
            for name, value in {
                "progress": f'TASKS\n{report["completed"]} / {report["total"]} complete',
                "provider": f'PROVIDER\n{report["provider"].upper()}',
                "calls": f'AGENT CALLS\n{usage["agent_calls"]}',
                "cost": f'REPORTED COST\n${usage["reported_cost_usd"]:.2f}' + (" + unknown" if usage["calls_without_cost"] else ""),
            }.items():
                self.query_one(f"#{name}", Static).update(value)
            table.clear()
            for task in report["tasks"]:
                status = "BLOCKED" if task["blocked_reason"] else task["status"]
                color = "#66e3c4" if status == "COMPLETE" else "#f2c777" if status in {"BLOCKED", "QA_FAIL"} else "#8cbaff"
                table.add_row(Text(task["id"]), Text(status.replace("_", " "), style=color), Text(task["title"]), key=task["id"])
            row = next((i for i, t in enumerate(report["tasks"]) if t["id"] == selected), 0)
            table.move_cursor(row=row)
            self.show_task(row)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            self.clear_run(f"Cannot read run data: {exc}\nRetrying in 2s. Press r to retry now.")

    def clear_run(self, message: str) -> None:
        self.report = None
        self.query_one(ProgressBar).update(total=1, progress=0)
        self.query_one(DataTable).clear()
        for name in ("progress", "provider", "calls", "cost"):
            self.query_one(f"#{name}", Static).update("—")
        self.query_one("#details", Static).update(message)
        self.query_one("#events", Static).update("")
        self.query_one("#notice", Static).update("Viewing is free of model calls. New run / Resume starts agent work after confirmation.")

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.show_task(event.cursor_row)

    def show_task(self, row: int) -> None:
        if not self.report or row >= len(self.report["tasks"]):
            return
        task = self.report["tasks"][row]
        tokens = task["usage"]["tokens"]
        claim = self.report.get("human_takeover")
        takeover = (f'Human takeover\nWorktree: {claim["worktree"]}\nHandoff packet: {claim["packet"]}\n\n'
                    if claim and claim["task"] == task["id"] else "")
        self.query_one("#details", Static).update(
            f'{task["id"]}\n{task["title"]}\n\n'
            f'Status: {task["status"]}\nDependencies: {", ".join(task["dependencies"]) or "None"}\n'
            f'Generation: {task["generation"]}\n\n'
            f'{takeover}'
            f'Next: {task["next_action"] or "—"}\n'
            f'Blocked: {task["blocked_reason"] or "No"}\n\n'
            f'Checkpoint: {task["checkpoint"] or "—"}\n\n'
            f'Verification: {task.get("evidence", {}).get("verification_level", "not recorded")}\nPress E for evidence and diff.\n\n'
            + "\n".join(f'{key}: {value:,}' for key, value in tokens.items())
        )
