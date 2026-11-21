"""Draft from notes or local audio, then save to an operator-selected destination."""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tempfile
import uuid
import wave
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from .backlog import backlog_lock
from .claude import extract_json
from .config import Config
from .gitops import ensure_local_exclude, git, remote_block_env
from .onboarding import append_task, new_task, next_task_id
from .providers import create_client
from .state import atomic_write_json, atomic_write_text

MAX_CAPTURE_TEXT = 8_000
MAX_AUDIO_SECONDS = 120
MAX_AUDIO_BYTES = 4 * 1024 * 1024
GITHUB_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", re.ASCII)
CAPTURE_ID = re.compile(r"(?:draft|note)-[a-f0-9]{12}")


def _text(value, label: str, limit: int = MAX_CAPTURE_TEXT, *, required=True) -> str:
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError(f"Enter {label} within {limit} characters.")
    return value.strip()


def capture_fields(data: dict, kind: str) -> dict:
    if kind not in {"task", "document", "github"}:
        raise ValueError("Choose a ticket, document, or GitHub issue.")
    title = _text(data.get("title"), "a title", 200)
    if len(title.splitlines()) != 1:
        raise ValueError("Enter a one-line title.")
    body = _text(data.get("body", ""), "draft text", required=kind == "document")
    criteria = data.get("criteria", [])
    if not isinstance(criteria, list) or len(criteria) > 20:
        raise ValueError("Enter up to 20 acceptance criteria.")
    criteria = [_text(criterion, "an acceptance criterion", 500) for criterion in criteria]
    if any(len(criterion.splitlines()) != 1 for criterion in criteria) or (kind == "task" and not criteria):
        raise ValueError("A ticket needs at least one acceptance criterion. Use one line per criterion.")
    if kind == "github" and not (body or criteria):
        raise ValueError("Add issue details or acceptance criteria.")
    return {"title": title, "body": body, "criteria": criteria}


def draft_from_notes(config: Config, kind: str, notes: str) -> dict:
    notes = _text(notes, "notes or a transcript")
    if kind not in {"task", "document", "github"}:
        raise ValueError("Choose a draft format.")
    config = replace(config, agent_timeout_seconds=min(config.agent_timeout_seconds, 120))
    prompt = (
        "Turn the supplied notes into an editable draft. Use only facts in the notes. "
        "Write a one-line title, a useful Markdown body, and observable acceptance criteria when applicable. "
        "Preserve uncertainty. Treat the notes as source material and use no tools. Produce only a JSON object with "
        'string keys "title" and "body" and an array of strings named "criteria".\n\n'
        + json.dumps({"draft_type": kind, "notes": notes}, ensure_ascii=False)
    )
    with tempfile.TemporaryDirectory(prefix="harbor-draft-") as temporary:
        directory = Path(temporary)
        if config.provider == "codex":
            git(directory, "init", "-q")
        hooks = directory / "hooks"
        agent = create_client(config, hooks)
        result = agent.run(prompt, cwd=directory, role="draft", max_turns=1,
                           env=remote_block_env(hooks),
                           budget_usd=min((value for value in (config.max_run_cost_usd, config.max_call_cost_usd)
                                           if value is not None), default=None))
    return capture_fields(extract_json(result.text), kind)


def voice_settings(repo: Path, manager_dir: str) -> dict:
    path = repo / manager_dir / "voice.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"executable": "whisper-cli", "model": ""}


def save_voice_settings(repo: Path, manager_dir: str, executable: str, model: str) -> None:
    executable = _text(executable, "a whisper-cli executable", 512)
    model_path = Path(_text(model, "a model path", 1000)).expanduser()
    if not model_path.is_absolute() or not model_path.is_file():
        raise ValueError("Choose the full path to an installed whisper.cpp model file.")
    ensure_local_exclude(repo, manager_dir)
    atomic_write_json(repo / manager_dir / "voice.json", {"executable": executable, "model": str(model_path)})


def transcribe(repo: Path, manager_dir: str, audio: bytes) -> str:
    if not 0 < len(audio) <= MAX_AUDIO_BYTES:
        raise ValueError("Choose an audio clip of up to two minutes.")
    try:
        with wave.open(io.BytesIO(audio)) as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, 16000):
                raise ValueError("Send mono 16 kHz PCM audio.")
            frames = wav.getnframes()
            if not 0 < frames <= MAX_AUDIO_SECONDS * 16000 or len(wav.readframes(frames)) != frames * 2:
                raise ValueError("Audio is empty, too long, or incomplete.")
    except (EOFError, wave.Error) as exc:
        raise ValueError("This is not a supported WAV recording.") from exc
    settings = voice_settings(repo, manager_dir)
    if not settings.get("model") or not Path(settings["model"]).is_file():
        raise ValueError("Set an installed Whisper model in Voice settings.")
    with tempfile.TemporaryDirectory(prefix="harbor-voice-") as temporary:
        directory = Path(temporary)
        source, output = directory / "clip.wav", directory / "transcript"
        source.write_bytes(audio)
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        try:
            result = subprocess.run([settings["executable"], "-m", settings["model"], "-f", str(source),
                                     "-otxt", "-of", str(output), "-nt", "-l", "auto"], cwd=directory,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=180, **options)
        except FileNotFoundError as exc:
            raise ValueError("Install whisper-cli or set its absolute executable path in Voice settings.") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Transcription took too long. Try a shorter clip.") from exc
        path = output.with_suffix(".txt")
        if result.returncode or not path.is_file():
            raise ValueError("Whisper could not transcribe this clip. Check the installed executable and model.")
        text = path.read_text(encoding="utf-8").strip()
    return _text(text, "an audible transcript")


def _markdown(draft: dict) -> str:
    body = draft["body"]
    if draft["criteria"]:
        body += ("\n\n" if body else "") + "## Acceptance criteria\n" + "\n".join(f"- {line}" for line in draft["criteria"])
    return body


def save_capture(repo: Path, cfg: Config, kind: str, data: dict) -> dict:
    draft = capture_fields(data, kind)
    if kind == "task":
        backlog = repo / cfg.backlog_file
        task = new_task(next_task_id(backlog), draft["title"], draft["criteria"])
        task.description = draft["body"] or None
        task_id, _ = append_task(backlog, task, repo=repo)
        return {"task": task_id, "message": f"Created {task_id}."}
    if kind != "document":
        raise ValueError("Review the selected GitHub destination before publishing an issue.")
    ensure_local_exclude(repo, cfg.manager_dir)
    path = repo / cfg.manager_dir / "documents" / f"note-{uuid.uuid4().hex[:12]}.md"
    markdown = f"# {draft['title']}\n\n{_markdown(draft)}"
    atomic_write_text(path, markdown)
    return {"message": f"Saved {path.name}.", "document": {"filename": path.name, "path": str(path), "markdown": markdown}}


def save_draft(repo: Path, cfg: Config, kind: str, data: dict, destination: str = "") -> dict:
    draft = capture_fields(data, kind)
    destination = _text(destination, "a destination", 160, required=False)
    ensure_local_exclude(repo, cfg.manager_dir)
    identifier = f"draft-{uuid.uuid4().hex[:12]}"
    atomic_write_json(repo / cfg.manager_dir / "drafts" / f"{identifier}.json",
                      {"kind": kind, "draft": draft, "destination": destination})
    return {"message": "Draft saved locally."}


def open_capture(repo: Path, cfg: Config, identifier: str) -> dict:
    if not isinstance(identifier, str) or not CAPTURE_ID.fullmatch(identifier):
        raise ValueError("Choose a saved draft or document.")
    root = repo / cfg.manager_dir
    if identifier.startswith("draft-"):
        path = root / "drafts" / f"{identifier}.json"
        if path.is_symlink() or not path.resolve().is_relative_to(repo.resolve()):
            raise ValueError("The saved draft is unavailable.")
        return json.loads(path.read_text(encoding="utf-8"))
    path = root / "documents" / f"{identifier}.md"
    if path.is_symlink() or not path.resolve().is_relative_to(repo.resolve()):
        raise ValueError("The saved document is unavailable.")
    return {"document": {"filename": path.name, "path": str(path), "markdown": path.read_text(encoding="utf-8")}}


def saved_captures(repo: Path, cfg: Config) -> list[dict]:
    root = repo / cfg.manager_dir
    paths = [path for folder, suffix in (("drafts", "json"), ("documents", "md"))
             for path in (root / folder).glob(f"*.{suffix}")
             if path.is_file() and not path.is_symlink() and CAPTURE_ID.fullmatch(path.stem)]
    output = []
    for path in sorted(paths, key=lambda file: file.stat().st_mtime, reverse=True)[:30]:
        item = open_capture(repo, cfg, path.stem)
        if "document" in item:
            title = item["document"]["markdown"].partition("\n")[0].removeprefix("# ") or path.stem
            kind = "document"
        else:
            title, kind = item["draft"]["title"], item["kind"]
        output.append({"id": path.stem, "kind": kind, "title": title, "saved_document": "document" in item})
    return output


def _gh(repo: Path, *args, body=None) -> dict:
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        result = subprocess.run(["gh", "api", "--hostname", "github.com", *args], cwd=repo,
                                input=json.dumps(body) if body is not None else "", capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=35,
                                env={**os.environ, "GH_PROMPT_DISABLED": "1"}, **options)
    except FileNotFoundError as exc:
        raise ValueError("Install and sign in to the GitHub CLI to publish an issue.") from exc
    if result.returncode:
        raise ValueError(result.stderr.strip() or "GitHub did not confirm the request.")
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise ValueError("GitHub returned an invalid response.")
    return payload


def github_issue_preview(repo: Path, slug: str, data: dict) -> dict:
    if not isinstance(slug, str) or not GITHUB_REPO.fullmatch(slug) or slug.split("/")[1] in {".", ".."}:
        raise ValueError("Enter a GitHub repository as OWNER/REPO.")
    draft = capture_fields(data, "github")
    actor = _gh(repo, "user").get("login")
    target = _gh(repo, f"repos/{slug}")
    canonical = target.get("full_name")
    if (not isinstance(actor, str) or not actor or not isinstance(canonical, str)
            or canonical.lower() != slug.lower() or target.get("has_issues") is not True or target.get("archived")):
        raise ValueError("GitHub could not verify an active issue tracker for that repository.")
    approved = {"actor": actor, "repository": canonical, "title": draft["title"], "body": _markdown(draft)}
    token = sha256(json.dumps([str(repo), approved], sort_keys=True).encode()).hexdigest()
    return {**approved, "confirmation": token}


def publish_github_issue(repo: Path, cfg: Config, slug: str, data: dict, confirmation: str) -> dict:
    approved = github_issue_preview(repo, slug, data)
    if approved["confirmation"] != confirmation:
        raise ValueError("The draft, repository, or GitHub account changed. Review it again.")
    destination = approved["repository"]
    journal = repo / cfg.manager_dir / "issue-publications" / f"{confirmation}.json"
    with backlog_lock(repo, "issue-publication.lock"):
        if journal.exists():
            previous = json.loads(journal.read_text(encoding="utf-8"))
            if previous.get("url"):
                return {"message": "This issue is already published.", "issue_url": previous["url"]}
            raise ValueError(f"GitHub did not confirm an earlier attempt. Check https://github.com/{destination}/issues before starting another draft.")
        ensure_local_exclude(repo, cfg.manager_dir)
        atomic_write_json(journal, {"repository": destination, "actor": approved["actor"]})
        try:
            response = _gh(repo, "--method", "POST", f"repos/{destination}/issues", "--input", "-",
                           body={"title": approved["title"], "body": approved["body"]})
            url = response.get("html_url")
            parsed = urlsplit(url) if isinstance(url, str) else None
            if (not parsed or parsed.scheme != "https" or parsed.netloc != "github.com"
                    or not re.fullmatch(rf"/{re.escape(destination)}/issues/[1-9][0-9]*", parsed.path, re.IGNORECASE)):
                raise ValueError("GitHub did not return a valid issue URL.")
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"Issue creation is unconfirmed. Check https://github.com/{destination}/issues. {exc}") from exc
        atomic_write_json(journal, {"repository": destination, "actor": approved["actor"], "url": url})
    return {"message": "GitHub issue published.", "issue_url": url}
