"""Times in replies: this server's UTC clock, formatted like the backend's.

Adapted from mx-tts-mcp `src/mx_tts_mcp/tasks/times.py` (fa2fd6c).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_at(moment: datetime) -> str:
    """ISO 8601 to the second, in UTC: `2026-12-10T18:05:00+00:00`."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def at_offset(seconds: float, now: Clock = utc_now) -> str:
    """The time `seconds` from now, formatted like `checked_at` (link expiry times)."""
    return format_at(now() + timedelta(seconds=seconds))
