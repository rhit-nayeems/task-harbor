"""Offline ticket readiness, roadmap dedupe, orphan detection, ID write-back, and queueing.

Everything here is deterministic and makes no model calls, so roadmap import stays
free, offline, and reproducible. Readiness follows ticket-quality research: work that
fits one PR, has testable criteria, names a location and an approach, and needs no
outside setup is the work coding agents finish and reviewers accept.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from .backlog import backlog_lock, write_task_intent
from .gitops import git
from .models import BacklogTask, TaskStatus
from .onboarding import append_tasks_locked, existing_tasks, new_task
from .roadmap import HEADING, MAX_FILE_BYTES, RoadmapTicket, parse_roadmap, source_fingerprint, stable_roadmap_id

READY, NEEDS_DETAIL, HUMAN_ONLY = "ready", "needs_detail", "human_only"
VAGUE = re.compile(
    r"\b(?:better|improved?|improves|improving|nicer?|cleaner|faster|smoother|works?(?: well| properly| correctly)?"
    r"|as expected|user[- ]friendly|intuitive|robust|polish(?:ed)?|clean(?:ed)?[- ]?up|optimi[sz]ed?|modern(?:ize)?)\b", re.I)
OBSERVABLE = re.compile(
    r"\d|\b(?:shows?|returns?|displays?|downloads?|rejects?|raises?|fails?|passes?|exits?|contains?|includes?|logs?"
    r"|creates?|saves?|redirects?|responds?|matches?|lists?|sends?|prints?|opens?|closes?|appears?|disappears?"
    r"|errors?|accepts?|blocks?|allows?|prevents?|keeps?|removes?|deletes?|stores?|loads?|renders?|validates?"
    r"|when|given|then|shall|must|under|within|at most|at least|no longer|is (?:shown|hidden|disabled|enabled))\b", re.I)
LARGE = re.compile(
    r"\b(?:epic|redesign|re-?architect(?:ure)?|rewrite|overhaul|revamp|migrate (?:all|every|the entire)|platform"
    r"|end[- ]to[- ]end|across (?:all|every)|framework|v2|from scratch)\b", re.I)
EXTERNAL = re.compile(
    r"\b(?:api keys?|credentials?|secrets?|passwords?|legal|compliance review|approvals?|sign[- ]off|procure(?:ment)?"
    r"|vendor contract|production (?:data|database|deploy(?:ment)?)|deploy(?:ment)? to production|dns"
    r"|app store|play store|design review|mock-?ups?|figma|customer interviews?|pricing decision)\b", re.I)
LOCATION = re.compile(
    r"`[^`]+`|(?<![\w/])[\w.-]+/[\w./-]+|\b[\w-]+\.(?:py|pyi|ts|tsx|js|jsx|mjs|go|rs|java|kt|rb|php|cs|swift|c|h|cpp"
    r"|md|json|toml|ya?ml|css|scss|html|sql|sh|ps1)\b", re.I)
VERB = re.compile(
    r"^(?:add|fix|remove|delete|rename|update|replace|refactor|extract|move|show|hide|support|handle|validate|reject"
    r"|allow|prevent|log|document|test|cover|upgrade|bump|pin|drop|deprecate|expose|return|raise|cache|retry|limit"
    r"|paginate|sort|filter|export|import|parse|convert|translate|enable|disable|report|warn|guard|escape|split)\b", re.I)
STOP = {"a", "an", "the", "to", "of", "for", "in", "on", "and", "or", "with", "from", "by", "at", "is", "be", "as",
        "into", "when", "add", "fix", "update", "support", "make", "new", "page", "screen", "feature", "ticket", "task"}
QUESTIONS = {
    "external": "Does this need credentials, approvals, or outside setup that an agent cannot do?",
    "criteria": "How will we know it's done?",
    "testable": "Which observable result proves “{criterion}”?",
    "size": "This looks bigger than one pull request. Which part should go first?",
    "location": "Which module or file should change?",
    "direction": "What approach should the agent take?",
}
DUPLICATE_THRESHOLD = 0.72
MAX_SUGGESTIONS = 20
# Ticket kinds in precedence order. Agent pull requests for docs, CI, build, and dependency
# work merge most often; bug fixes less, and performance work least (arXiv 2601.15195).
KINDS = (
    ("docs", re.compile(r"\b(?:readme|docs?|documentation|typo|docstrings?|changelog|guide|comments?)\b", re.I)),
    ("ci", re.compile(r"\b(?:ci|workflows?|github actions|pipelines?|pre-commit|build|lint(?:er|ing)? config)\b", re.I)),
    ("dependencies", re.compile(r"\b(?:bump|upgrade|dependenc(?:y|ies)|pin|requirements|lockfile|deprecat\w*)\b", re.I)),
    ("tests", re.compile(r"\b(?:tests?|coverage|flaky|fixtures?)\b", re.I)),
    ("performance", re.compile(r"\b(?:slow|performance|latency|speed up|faster|optimi[sz]\w*|memory usage)\b", re.I)),
    ("bug", re.compile(r"\b(?:fix(?:es|ed)?|bugs?|crash\w*|errors?|exceptions?|regressions?|broken|fails?|failing)\b", re.I)),
)
FIT_FIRST, FIT_GOOD, FIT_CLOSE = "first", "good", "close"


@dataclass
class Readiness:
    status: str
    size: str
    checks: list[dict] = field(default_factory=list)
    question: str | None = None
    reason: str | None = None
    kind: str = "feature"
    fit: str = FIT_GOOD

    def to_dict(self) -> dict:
        return asdict(self)


def repo_terms(repo: Path) -> set[str]:
    """File and directory stems from the repository, for recognizing location hints offline."""
    try:
        listed = git(repo, "ls-files", "-z", check=False).stdout
    except Exception:
        return set()
    terms = set()
    for name in listed.split("\0")[:20000]:
        for part in Path(name).parts:
            stem = Path(part).stem.casefold()
            if len(stem) >= 5 and stem.isascii() and stem not in STOP:
                terms.add(stem)
    return terms


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9_]+", text.casefold())}


def assess(title: str, criteria: list[str], details: list[str] | str | None = None, *,
           terms: set[str] | None = None) -> Readiness:
    """Five offline checks; the first unmet one becomes the single question to ask."""
    detail_lines = details.splitlines() if isinstance(details, str) else list(details or [])
    body = "\n".join([title, *detail_lines, *criteria])
    score = len(criteria) + len([line for line in detail_lines if line.strip()]) // 3 + title.casefold().count(" and ")
    large = LARGE.search(body)
    score += 4 if large else 0
    size = "S" if score <= 2 else "M" if score <= 5 else "L"
    vague = next((c for c in criteria if len(c.split()) < 3 or (VAGUE.search(c) and not OBSERVABLE.search(c))), None)
    external = EXTERNAL.search(body)
    located = bool(LOCATION.search(body)) or bool(terms and _words(body) & terms)
    directed = bool(VERB.match(title.strip())) or any(line.strip() for line in detail_lines)
    checks = [
        {"name": "size", "label": "Fits one pull request", "ok": size != "L",
         "hint": f"Mentions “{large[0]}”." if large else None},
        {"name": "testable", "label": "Testable acceptance criteria", "ok": bool(criteria) and vague is None,
         "hint": None if criteria else "No acceptance criteria yet."},
        {"name": "location", "label": "Names a module or file", "ok": located, "hint": None},
        {"name": "direction", "label": "Says what to change", "ok": directed, "hint": None},
        {"name": "external", "label": "No outside setup needed", "ok": not external,
         "hint": f"Mentions “{external[0]}”." if external else None},
    ]
    if external:
        status, reason, question = HUMAN_ONLY, f"Mentions {external[0]}", QUESTIONS["external"]
    elif not criteria:
        status, reason, question = NEEDS_DETAIL, "No acceptance criteria", QUESTIONS["criteria"]
    elif vague is not None:
        status, reason, question = NEEDS_DETAIL, "A criterion is hard to test", QUESTIONS["testable"].format(criterion=vague)
    elif size == "L":
        status, reason, question = NEEDS_DETAIL, "Too large for one pull request", QUESTIONS["size"]
    else:
        # Location and approach are strong predictors but not blockers; ask about the first one missing.
        status, reason = READY, None
        question = QUESTIONS["location"] if not located else QUESTIONS["direction"] if not directed else None
    kind = next((name for name, pattern in KINDS if pattern.search(title)), None) \
        or next((name for name, pattern in KINDS if pattern.search(body)), "feature")
    if status != READY or size == "L" or kind == "performance":
        fit = FIT_CLOSE
    elif kind in {"docs", "ci", "dependencies", "tests"} or (kind == "bug" and size == "S"):
        fit = FIT_FIRST
    else:
        fit = FIT_GOOD
    return Readiness(status, size, checks, question, reason, kind, fit)


def assess_task(task: BacklogTask, terms: set[str] | None = None) -> Readiness:
    return assess(task.title, task.acceptance_criteria, task.description or "", terms=terms)


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.casefold())
    return {word[:-1] if word.endswith("s") and len(word) > 3 else word for word in words if word not in STOP}


def similarity(left: str, right: str) -> float:
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return 0.0
    overlap = len(a & b) / len(a | b)
    ratio = difflib.SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio()
    return round(max(overlap, ratio), 2)


def possible_duplicate(title: str, tasks: dict[str, BacklogTask], exclude: set[str] = frozenset()) -> dict | None:
    best = None
    for task in tasks.values():
        if task.task_id in exclude:
            continue
        score = similarity(title, task.title)
        if score >= DUPLICATE_THRESHOLD and (best is None or score > best["score"]):
            best = {"task_id": task.task_id, "title": task.title, "status": str(task.status), "score": score}
    return best


def suggest_criteria(config, tickets: list[RoadmapTicket]) -> dict[str, list[str]]:
    """Ask once for 1-3 observable criteria per item that has none. Suggestions are never queued unreviewed."""
    from .agent import extract_json
    from .capture import draft_call
    missing = [ticket for ticket in tickets if not ticket.criteria][:MAX_SUGGESTIONS]
    if not missing:
        return {}
    items = [{"id": ticket.id[:16], "title": ticket.title, "section": ticket.section, "details": ticket.details[:12]}
             for ticket in missing]
    prompt = (
        "Propose acceptance criteria for roadmap items that have none. For each item, write one to three "
        "observable criteria a test or reviewer could check, such as WHEN <condition> THE SYSTEM SHALL <behavior>. "
        "Use only facts in the item; do not invent scope. Use no tools. Produce only a JSON object "
        '{"items": [{"id": "<id>", "criteria": ["..."]}]} with the ids given.\n\n'
        + json.dumps({"items": items}, ensure_ascii=False))
    reply = extract_json(draft_call(config, prompt))
    by_prefix = {ticket.id[:16]: ticket.id for ticket in missing}
    suggestions = {}
    for item in reply.get("items", []) if isinstance(reply.get("items"), list) else []:
        identity = by_prefix.get(item.get("id")) if isinstance(item, dict) else None
        criteria = item.get("criteria") if identity else None
        if not isinstance(criteria, list):
            continue
        lines = [" ".join(c.split()) for c in criteria if isinstance(c, str) and c.strip() and len(c) <= 300][:3]
        if lines:
            suggestions[identity] = lines
    return suggestions


def accepted_items(filename: str, tickets: list[RoadmapTicket], tasks: dict[str, BacklogTask], outcomes: dict[str, str]) -> list[RoadmapTicket]:
    """Unchecked roadmap items whose ticket a human accepted."""
    sources = {task.source_id: task for task in tasks.values() if task.source_id}
    return [ticket for ticket in tickets
            if (task := roadmap_match(sources, ticket)) and outcomes.get(task.task_id) == "accepted"]


def plan_mark_done(filename: str, markdown: str, done: list[RoadmapTicket]) -> WriteBack:
    """Tick `- [ ]` for accepted items. Only checkbox items change; status follows human acceptance."""
    bom = "\ufeff" if markdown.startswith("\ufeff") else ""
    lines = markdown[len(bom):].splitlines(keepends=True)
    changed, skipped = [], []
    for ticket in done:
        raw = lines[ticket.line - 1]
        updated = re.sub(r"^(\s*(?:[-+*]|\d+[.)])\s+)\[ \]", r"\1[x]", raw, count=1)
        if updated == raw:
            skipped.append(ticket)
            continue
        lines[ticket.line - 1] = updated
        changed.append((ticket, "done"))
    return WriteBack(bom + "".join(lines), changed, skipped)


def roadmap_match(sources: dict[str, BacklogTask], candidate: RoadmapTicket) -> BacklogTask | None:
    return sources.get(f"roadmap:{candidate.id}") or (
        sources.get(f"roadmap:{candidate.legacy_id}") if candidate.legacy_id else None
    )


def roadmap_references(candidate, candidates, sources):
    references = []
    for name in candidate.requires:
        identity = stable_roadmap_id(name)
        related = candidates.get(identity)
        queued = roadmap_match(sources, related) if related else sources.get(f"roadmap:{identity}")
        references.append({
            "name": name, "title": queued.title if queued else related.title if related else name,
            "candidate": identity if related else None, "queued_task": queued.task_id if queued else None,
        })
    return references


def orphaned(filename: str, candidates: list[RoadmapTicket], tasks: dict[str, BacklogTask]) -> list[dict]:
    """Tickets imported from this file whose item no longer appears in it. Never deleted automatically."""
    known = {f"roadmap:{c.id}" for c in candidates} | {f"roadmap:{c.legacy_id}" for c in candidates if c.legacy_id}
    rows = []
    for task in tasks.values():
        label = (task.source_label or "").split(" · ")[0]
        if (task.source_id and task.source_id.startswith("roadmap:") and label == filename
                and task.source_id not in known and task.status != TaskStatus.COMPLETE):
            rows.append({"task_id": task.task_id, "title": task.title, "status": str(task.status),
                         "started": task.status != TaskStatus.UNPLANNED})
    return rows


def _slug(title: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:40].strip("-") or "item"
    slug, number = base, 2
    while slug in taken:
        suffix = f"-{number}"
        slug, number = base[:40 - len(suffix)].strip("-") + suffix, number + 1
    taken.add(slug)
    return slug


@dataclass
class WriteBack:
    markdown: str
    assigned: list[tuple[RoadmapTicket, str]]
    skipped: list[RoadmapTicket]

    def diff(self, original: str, name: str) -> str:
        return "".join(difflib.unified_diff(original.splitlines(keepends=True), self.markdown.splitlines(keepends=True),
                                            f"a/{name}", f"b/{name}", n=0))


def plan_write_back(filename: str, markdown: str) -> WriteBack:
    """Append `<!-- harbor-id: … -->` to items without one. Table rows keep their title-based identity."""
    tickets = parse_roadmap(filename, markdown)
    bom = "﻿" if markdown.startswith("﻿") else ""
    lines = markdown[len(bom):].splitlines(keepends=True)
    taken = {match.casefold() for match in re.findall(r"harbor-id:\s*([A-Za-z0-9][A-Za-z0-9_-]*)", markdown, re.I)}
    assigned, skipped = [], []
    for ticket in tickets:
        if ticket.legacy_id is not None:
            continue
        raw = lines[ticket.line - 1]
        text = raw.rstrip("\r\n")
        ending = raw[len(text):]
        if "|" in text and not HEADING.match(text):
            skipped.append(ticket)
            continue
        slug = _slug(ticket.title, taken)
        body = text.rstrip()
        closing = re.search(r"\s+#+$", body) if HEADING.match(body) else None
        if closing:
            body = body[:closing.start()]
        lines[ticket.line - 1] = f"{body} <!-- harbor-id: {slug} -->{closing[0] if closing else ''}{ending}"
        assigned.append((ticket, slug))
    updated = bom + "".join(lines)
    if assigned:
        check = {ticket.id: ticket for ticket in parse_roadmap(filename, updated)}
        for ticket, slug in assigned:
            moved = check.get(stable_roadmap_id(slug))
            if moved is None or moved.legacy_id != ticket.id or moved.title != ticket.title:
                raise ValueError(f"Could not add a Harbor ID to line {ticket.line} safely. Add it by hand.")
        if len(check) != len(tickets):
            raise ValueError("Adding Harbor IDs would change which items are found. Add them by hand.")
    return WriteBack(updated, assigned, skipped)


def locate_roadmap(repo: Path, filename: str, markdown: str) -> Path | None:
    """Find the one repository file with this name and exactly this content, so write-back edits the right file."""
    listed = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", check=False).stdout
    expected = markdown.lstrip("﻿")
    found = []
    for name in dict.fromkeys(listed.split("\0")):
        if not name or Path(name).name != filename:
            continue
        path = repo / name
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                continue
            if path.read_bytes().decode("utf-8").lstrip("﻿") == expected:
                found.append(path)
        except (OSError, UnicodeDecodeError):
            continue
    return found[0] if len(found) == 1 else None


def write_roadmap_file(path: Path, expected: str, updated: str) -> None:
    current = path.read_bytes().decode("utf-8")
    if current.lstrip("﻿") != expected.lstrip("﻿"):
        raise ValueError(f"{path.name} changed since the preview. Preview it again.")
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(updated.encode("utf-8"))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def link_written_ids(repo: Path, backlog: Path, assigned, editable) -> list[str]:
    """Point queued, not-yet-started tickets at their new stable IDs so later renames keep matching."""
    linked = []
    with backlog_lock(repo, "dispatch.lock"), backlog_lock(repo):
        tasks = existing_tasks(backlog)
        sources = {task.source_id: task for task in tasks.values() if task.source_id}
        for ticket, slug in assigned:
            task = sources.get(f"roadmap:{ticket.id}")
            if task is None or not editable(task):
                continue
            write_task_intent(backlog, replace(task, source_id=f"roadmap:{stable_roadmap_id(slug)}"), update_roadmap=True)
            linked.append(task.task_id)
    return linked


def next_roadmap_ids(tasks, count: int) -> list[str]:
    ids, number = [], 1
    while len(ids) < count:
        candidate = f"RM-{number:03}"
        if candidate not in tasks:
            ids.append(candidate)
        number += 1
    return ids


def build_roadmap_tasks(filename: str, candidates: dict[str, RoadmapTicket], edits: list) -> dict[str, BacklogTask]:
    if not isinstance(edits, list) or not 0 < len(edits) <= len(candidates):
        raise ValueError("Select at least one ticket from the preview.")
    tasks = {}
    for edit in edits:
        identity = edit.get("id") if isinstance(edit, dict) else None
        if not isinstance(identity, str) or identity not in candidates or identity in tasks:
            raise ValueError("Select distinct tickets from the preview.")
        criteria = edit.get("criteria")
        if (not isinstance(criteria, list) or not criteria
                or any(not isinstance(line, str) or not line.strip() or line.splitlines() != [line] for line in criteria)):
            raise ValueError("Enter acceptance criteria, one nonempty line at a time.")
        # A placeholder ID; readable RM-### IDs are allocated under the backlog lock.
        task = new_task(f"ROADMAP-{identity[:16]}", edit.get("title"), [line.strip() for line in criteria])
        description = edit.get("description", "")
        if not isinstance(description, str):
            raise ValueError("Enter ticket details as text.")
        candidate = candidates[identity]
        task.source_id = f"roadmap:{identity}"
        task.source_label = candidate.source_values(filename)["source_label"]
        task.roadmap_baseline = candidate.fingerprints(filename)
        task.description = description.strip() or None
        tasks[identity] = task
    return tasks


def queue_roadmap_tasks(repo: Path, backlog: Path, candidates: dict[str, RoadmapTicket],
                        tasks: dict[str, BacklogTask]) -> list[tuple[str, bool]]:
    with backlog_lock(repo):
        existing = existing_tasks(backlog)
        sources = {task.source_id: task for task in existing.values() if task.source_id}
        fresh = [identity for identity in tasks if not roadmap_match(sources, candidates[identity])]
        for identity, task_id in zip(fresh, next_roadmap_ids(existing, len(fresh))):
            tasks[identity].task_id = task_id
        for identity in fresh:
            task, candidate = tasks[identity], candidates[identity]
            for ref in roadmap_references(candidate, candidates, sources):
                prerequisite = ref["queued_task"]
                if prerequisite is None and ref["candidate"] in tasks:
                    prerequisite = tasks[ref["candidate"]].task_id
                if prerequisite is None:
                    raise ValueError(f"Include or import {ref['title']} before adding {candidate.title}.")
                if prerequisite not in task.dependencies:
                    task.dependencies.append(prerequisite)
            if task.dependencies:
                task.roadmap_baseline["dependencies"] = source_fingerprint(task.dependencies)
        return append_tasks_locked(backlog, list(tasks.values()), existing, source_aliases={
            f"roadmap:{identity}": f"roadmap:{candidates[identity].legacy_id}"
            for identity in tasks if candidates[identity].legacy_id
        })


def preview_rows(filename: str, tickets: list[RoadmapTicket], existing: dict[str, BacklogTask],
                 terms: set[str] | None = None) -> tuple[dict, list[dict], dict]:
    """Per-candidate readiness and duplicate hints, the orphan list, and a one-line summary count."""
    sources = {task.source_id: task for task in existing.values() if task.source_id}
    extra = {}
    counts = {"found": len(tickets), "ready": 0, "needs_detail": 0, "human_only": 0, "duplicates": 0, "queued": 0}
    for ticket in tickets:
        queued = roadmap_match(sources, ticket)
        readiness = assess(ticket.title, ticket.criteria, ticket.details, terms=terms)
        duplicate = None if queued else possible_duplicate(ticket.title, existing)
        if queued:
            counts["queued"] += 1
        else:
            counts[readiness.status] += 1
            counts["duplicates"] += bool(duplicate)
        extra[ticket.id] = {"readiness": readiness.to_dict(), "possible_duplicate": duplicate}
    return extra, orphaned(filename, tickets, existing), counts


def summary_line(counts: dict) -> str:
    parts = [f"{counts['found']} found", f"{counts['ready']} ready"]
    for key, label in (("needs_detail", "need detail"), ("human_only", "human-only"),
                       ("duplicates", "possible duplicate" if counts["duplicates"] == 1 else "possible duplicates"),
                       ("queued", "already queued")):
        if counts[key]:
            parts.append(f"{counts[key]} {label}")
    return " · ".join(parts)
