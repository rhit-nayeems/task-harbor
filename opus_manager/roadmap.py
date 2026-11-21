"""Local Markdown roadmap extraction and stable ticket source identities."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from hashlib import sha256

MAX_FILE_BYTES = 40 * 1024
MAX_TICKETS = 60
HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)(?:\s+#+)?\s*$")
LIST_ITEM = re.compile(r"^(\s*)(?:[-+*]|\d+[.)])\s+(.+)$")
FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})(.*)$")
CHECKBOX = re.compile(r"^\[([ xX])\]\s+(.+)$")
EXPLICIT = re.compile(r"^(?:feature|task|ticket|issue)\s*:\s*(.+)$", re.I)
WORK_SECTION = re.compile(
    r"^(?:(?:planned work|next steps|action items|upcoming|to do)\b"
    r"|(?:tasks?|tickets?|issues?|backlog|now|next|later)$"
    r"|(?:phase|milestone|sprint|stage)\s+(?:\d+|[a-z]\b)|Q[1-4]\b)", re.I,
)
CRITERIA = re.compile(r"^acceptance (?:criteria|checks?)\b\s*:?\s*(.*)$", re.I)
DIVIDER = re.compile(r":?-{3,}:?")
TITLE_COLUMNS = ("deliverable", "task", "ticket", "issue", "feature", "initiative")
CRITERIA_COLUMNS = ("acceptance criteria", "acceptance check", "acceptance checks", "success criteria")
ITEM_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
DIRECTIVE = re.compile(r"\s*<!--\s*harbor-(id|depends):\s*([^<>]*?)\s*-->\s*$", re.I)


@dataclass
class RoadmapTicket:
    title: str
    section: str
    line: int
    id: str
    criteria: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)
    legacy_id: str | None = None
    requires: list[str] = field(default_factory=list)

    def source_values(self, filename: str) -> dict:
        return {
            "title": self.title,
            "description": "\n".join(self.details).strip(),
            "acceptance_criteria": self.criteria,
            "source_label": " · ".join(part for part in (filename, self.section, f"Line {self.line}") if part),
        }

    def fingerprints(self, filename: str) -> dict[str, str]:
        values = self.source_values(filename)
        # Ignore line shifts when deciding whether a source moved.
        values["source_label"] = [filename, self.section]
        return {key: source_fingerprint(value) for key, value in values.items()}


def source_fingerprint(value: str | list[str]) -> str:
    return sha256(json.dumps(value, ensure_ascii=False).encode("utf-8")).hexdigest()


def stable_roadmap_id(name: str) -> str:
    return sha256(f"harbor-id:{name.lower()}".encode("ascii")).hexdigest()


def _key(text: str) -> str:
    return " ".join(text.casefold().split())


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def parse_roadmap(filename: str, markdown: str) -> list[RoadmapTicket]:
    if (not isinstance(filename, str) or not filename.lower().endswith((".md", ".markdown"))
            or len(filename) > 255 or any(c in filename for c in "/\\\0")
            or filename.splitlines() != [filename]):
        raise ValueError("Choose a Markdown file ending in .md or .markdown.")
    if not isinstance(markdown, str) or not markdown.strip():
        raise ValueError("The Markdown file is empty.")
    if len(markdown.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError("Choose a Markdown file up to 40 KB.")

    tickets = {}
    headings = []
    current = None
    item_indent = None
    criteria_indent = None
    fence = None
    columns = None
    lines = markdown.lstrip("\ufeff").splitlines()

    def start(title, number):
        section = " / ".join(label for _, label in headings)
        directives = {}
        while marker := DIRECTIVE.search(title):
            kind = marker[1].lower()
            if kind in directives:
                raise ValueError(f"Use only one harbor-{kind} declaration on line {number}.")
            directives[kind] = marker[2]
            title = title[:marker.start()].strip()
        stable = directives.get("id")
        if re.search(r"<!--\s*harbor-(?:id|depends):", title, re.I) or not title or (
            stable is not None and not ITEM_ID.fullmatch(stable)
        ):
            raise ValueError(f"Use valid Harbor declarations at the end of the item on line {number}.")
        references = [name.strip().lower() for name in directives["depends"].split(",")] if "depends" in directives else []
        if any(not ITEM_ID.fullmatch(name) for name in references):
            raise ValueError(f"Use comma-separated Harbor IDs for prerequisites on line {number}.")
        identity = "\n".join(map(_key, (filename, section, title)))
        legacy = sha256(identity.encode("utf-8")).hexdigest()
        digest = stable_roadmap_id(stable) if stable else legacy
        if digest in tickets:
            if stable:
                raise ValueError(f"Harbor ID {stable} appears more than once. Give each item a unique ID.")
            return None
        if len(tickets) >= MAX_TICKETS:
            raise ValueError("This file contains more than 60 ticket candidates. Import a smaller section.")
        ticket = RoadmapTicket(title, section, number, digest, legacy_id=legacy if stable else None,
                               requires=list(dict.fromkeys(references)))
        tickets[digest] = ticket
        return ticket

    for index, raw in enumerate(lines):
        number = index + 1
        line = raw.strip()
        marker = FENCE.match(raw)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        heading = HEADING.match(raw)
        if heading:
            level, label = len(heading[1]), heading[2]
            criterion = CRITERIA.fullmatch(label)
            if current and criterion:
                criteria_indent = -1
                if criterion[1]:
                    current.criteria.append(criterion[1])
                continue
            while headings and headings[-1][0] >= level:
                headings.pop()
            explicit = EXPLICIT.fullmatch(label)
            current = start(explicit[1], number) if explicit else None
            if explicit:
                # Preserve the original heading prefix used by legacy item identities.
                while marker := DIRECTIVE.search(label):
                    label = label[:marker.start()].rstrip()
            headings.append((level, label))
            item_indent = criteria_indent = columns = None
            continue
        if "|" in line:
            cells = _cells(line)
            if all(DIVIDER.fullmatch(cell) for cell in cells):
                continue
            if columns:
                title_index, criteria_index = columns
                if len(cells) > max(title_index, criteria_index) and cells[title_index]:
                    ticket = start(cells[title_index].replace(r"\|", "|"), number)
                    if ticket:
                        criterion = cells[criteria_index].replace(r"\|", "|")
                        ticket.criteria.extend(part.strip() for part in re.split(r"<br\s*/?>", criterion, flags=re.I)
                                               if part.strip() and part.strip() not in {"-", "—"})
                continue
            if index + 1 < len(lines):
                separators = _cells(lines[index + 1])
                if len(cells) == len(separators) and all(DIVIDER.fullmatch(cell) for cell in separators):
                    keys = [_key(cell) for cell in cells]
                    title_index = next((i for i, key in enumerate(keys) if key in TITLE_COLUMNS), None)
                    criteria_index = next((i for i, key in enumerate(keys) if key in CRITERIA_COLUMNS), None)
                    if title_index is not None and criteria_index is not None:
                        columns = (title_index, criteria_index)
                        current = None
                    continue
        columns = None
        item = LIST_ITEM.match(raw)
        if not line:
            continue
        expanded = raw.expandtabs(4)
        indent = len(expanded) - len(expanded.lstrip())
        content = item[2].strip() if item else line
        checkbox = CHECKBOX.fullmatch(content) if item else None
        criterion = CRITERIA.fullmatch(content.replace("**", ""))
        belongs = current and (item_indent is None or indent > item_indent)
        if belongs and criterion:
            criteria_indent = indent - (1 if not item else 0)
            if criterion[1]:
                current.criteria.append(criterion[1])
            continue
        if belongs:
            if criteria_indent is not None and indent > criteria_indent:
                current.criteria.append(checkbox[2] if checkbox else content)
                continue
            criteria_indent = None
            if not checkbox:
                current.details.append(f"- {content}" if item else content)
                continue
        if item:
            explicit = EXPLICIT.fullmatch(content)
            in_work_section = any(WORK_SECTION.match(label) for _, label in headings)
            title = (checkbox[2] if checkbox[1] == " " else None) if checkbox else (
                explicit[1] if explicit else content if in_work_section and not criterion else None
            )
            current = start(title, number) if title else None
            item_indent = indent
            criteria_indent = None
        elif not belongs:
            current = None
    return list(tickets.values())
