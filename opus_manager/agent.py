"""Provider-neutral result and error types, and JSON extraction from agent replies."""
import json
import re
from dataclasses import dataclass
from typing import Any


class AgentError(RuntimeError):
    def __init__(self, message: str, raw: dict | None = None):
        super().__init__(message)
        self.raw = raw


@dataclass
class AgentResult:
    text: str
    session_id: str | None
    raw: dict[str, Any]
    returncode: int


def extract_json(text: str) -> dict[str, Any]:
    """Extract a single JSON object from an agent response without trusting prose around it."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[idx:])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise AgentError(f"Expected a JSON object from the agent, got: {text[:1500]}")
