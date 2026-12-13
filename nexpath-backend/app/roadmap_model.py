"""Optional local Ollama text drafting, bounded to copy fields in a deterministic plan."""

from __future__ import annotations

import json
import os
import re
from urllib.error import URLError
from urllib.request import Request, urlopen
from typing import Any


_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["steps"],
    "properties": {"steps": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["stepId", "title", "objective", "completionCriteria"],
        "properties": {
            "stepId": {"type": "string"}, "title": {"type": "string"},
            "objective": {"type": "string"}, "completionCriteria": {"type": "string"},
        },
    }}}
}
_URL = re.compile(r"https?://|www\.", re.IGNORECASE)


def draft_step_text(steps: list[dict[str, Any]]) -> list[dict[str, str]] | None:
    """Return validated text fields, or None when the local model is unavailable/invalid."""
    if os.getenv("NEXPATH_ENABLE_LOCAL_MODEL", "0").casefold() not in {"1", "true", "yes"}:
        return None
    base_url = os.getenv("OLLAMA_BASE_URL", "").rstrip("/")
    model = os.getenv("NEXPATH_MODEL", "qwen3:4b")
    if not base_url:
        return None

    contract = [{"stepId": s["stepId"], "title": s["title"], "objective": s["objective"],
                 "completionCriteria": s["completionCriteria"], "skillIds": s["skillIds"]} for s in steps]
    prompt = (
        "Rewrite only the learner-facing title, objective, and completionCriteria for each roadmap step. "
        "Keep every stepId in the same order, preserve skill meaning, use clear concise language, "
        "and do not add skills, estimates, resources, or URLs. Return only the requested JSON.\n"
        + json.dumps({"steps": contract}, ensure_ascii=False)
    )
    request = Request(
        f"{base_url}/api/generate",
        data=json.dumps({"model": model, "prompt": prompt, "stream": False, "format": _SCHEMA,
                         "options": {"temperature": 0.2}}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            decoded = json.loads(response.read())
        result = json.loads(decoded["response"])
        drafted = result["steps"]
        expected = [step["stepId"] for step in steps]
        if [item.get("stepId") for item in drafted] != expected:
            return None
        clean: list[dict[str, str]] = []
        for item in drafted:
            fields = {key: item.get(key) for key in ("title", "objective", "completionCriteria")}
            if any(not isinstance(value, str) or not value.strip() or len(value) > limit
                   for value, limit in ((fields["title"], 200), (fields["objective"], 500),
                                        (fields["completionCriteria"], 500))):
                return None
            if any(_URL.search(value) for value in fields.values()):
                return None
            clean.append({key: value.strip() for key, value in fields.items()})
        return clean
    except (OSError, URLError, TimeoutError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
