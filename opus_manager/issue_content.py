"""Normalize tracker content into editable ticket text."""
from __future__ import annotations

import re
from html.parser import HTMLParser

from .models import IssueReference

_BLOCKS = frozenset({"div", "p", "ul", "ol", "blockquote", "pre", "tr", "section"})
_HEADINGS = frozenset(f"h{level}" for level in range(1, 7))
_CRITERIA = re.compile(r"^\s*(?:#{1,6}\s+)?(?:acceptance criteria|success criteria)\s*(?::\s*(.*))?$", re.I)
_BULLET = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
_FENCE = re.compile(r"^\s*(\x60{3,}|~{3,})")
_HEADING = re.compile(r"^\s*#{1,6}\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


class _IssueHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"} and self.hidden is None:
            self.hidden = tag
        if self.hidden:
            return
        if tag in _HEADINGS:
            self.parts.append("\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in _BLOCKS or tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None
        elif not self.hidden and (tag in _BLOCKS or tag in _HEADINGS):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def issue_text(value, *, html=False) -> str:
    if not isinstance(value, str):
        return ""
    if not html or not re.search(r"</?[A-Za-z][^<>]*>", value):
        return value.strip()
    parser = _IssueHTML()
    parser.feed(value)
    parser.close()
    text = re.sub(r"\n[ \t]*-[ \t]*\n[ \t]*", "\n- ", "".join(parser.parts))
    return "\n".join(line.strip() for line in text.splitlines()).strip()


def adf_text(node, depth=0) -> str:
    if depth >= 40 or not isinstance(node, dict):
        return ""
    kind = node.get("type")
    if kind == "text":
        return node["text"] if isinstance(node.get("text"), str) else ""
    if kind == "hardBreak":
        return "\n"
    children = node.get("content")
    if not isinstance(children, list):
        return ""
    parts = [adf_text(child, depth + 1) for child in children]
    if kind == "heading":
        return "\n## " + "".join(parts) + "\n"
    if kind in {"listItem", "taskItem"}:
        return "\n- " + " ".join(part.strip() for part in parts)
    if kind == "codeBlock":
        return "\n~~~\n" + "".join(parts) + "\n~~~\n"
    return "".join(parts) + ("\n" if kind in {"paragraph", "blockquote", "tableRow"} else "")


def _criterion_lines(description: str) -> list[str]:
    criteria = []
    active = False
    paragraph = False
    list_started = False
    fence = None
    description = re.sub(r"<!--.*?(?:-->|$)", "", description, flags=re.S)
    for line in description.splitlines():
        if marker := _FENCE.match(line):
            delimiter = marker[1]
            if fence is None:
                fence = delimiter
                active = False
            elif delimiter.startswith(fence) and not line.strip()[len(delimiter):].strip():
                fence = None
            continue
        if fence:
            continue
        stripped = line.strip().replace("**", "").replace("__", "")
        if label := _CRITERIA.fullmatch(stripped):
            active = True
            paragraph = bool(label[1])
            list_started = False
            if label[1]:
                criteria.append(label[1].strip())
            continue
        if not active:
            continue
        if not stripped:
            if paragraph:
                active = False
            continue
        if bullet := _BULLET.match(line):
            criteria.append(line[bullet.end():].strip())
            list_started = True
        elif list_started or _HEADING.match(line) or stripped.startswith(("---", ">")) or stripped.endswith(":"):
            active = False
        else:
            criteria.append(line.strip())
            paragraph = True
    return criteria


def issue_draft(issue: IssueReference) -> dict:
    title = " ".join(_CONTROL.sub("", issue.title).split())
    details = _CONTROL.sub("", issue.description)
    explicit = [_BULLET.sub("", line).strip() for line in _CONTROL.sub("", issue.acceptance).splitlines()]
    criteria = list(dict.fromkeys(line for line in [*explicit, *_criterion_lines(details)] if line))
    bounded = [line for line in criteria if len(line) <= 500][:20]
    return {
        "title": title[:300],
        "description": details[:10000].rstrip(),
        "criteria": bounded,
        "shortened": len(title) > 300 or len(details) > 10000 or len(bounded) != len(criteria),
    }
