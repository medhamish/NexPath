"""Small per-process limits for expensive local inference endpoints."""

from __future__ import annotations

from collections import defaultdict, deque
import os
import threading
import time
from uuid import UUID

from app.errors import ApiError


_lock = threading.Lock()
_events: dict[tuple[str, UUID], deque[float]] = defaultdict(deque)


def enforce_limit(bucket: str, session_id: UUID, *, env_name: str, default: int) -> None:
    try:
        limit = min(60, max(1, int(os.getenv(env_name, str(default)))))
    except ValueError:
        limit = default
    now = time.monotonic()
    key = (bucket, session_id)
    with _lock:
        events = _events[key]
        while events and now - events[0] >= 60:
            events.popleft()
        if len(events) >= limit:
            raise ApiError(429, "rate_limited", "This feature is temporarily rate limited. Wait a minute, then retry.",
                           headers={"Retry-After": "60"})
        events.append(now)
        if len(_events) > 2_000:
            for old_key, history in list(_events.items()):
                while history and now - history[0] >= 60:
                    history.popleft()
                if not history:
                    _events.pop(old_key, None)
