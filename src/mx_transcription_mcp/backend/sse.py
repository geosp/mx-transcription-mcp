"""Bounded waits on a transcription job.

Reads the job once, then follows `GET /api/v1/transcriptions/{id}/events` (`snapshot`, `update`,
`deleted`) until a terminal status or the deadline. If the stream fails, or closes before a
terminal status, it polls the job's `GET` every `poll_interval` seconds instead. A wait never
lasts longer than `wait_s` (capped at 60 s); a wait that runs out is not an error.

The backend sends `: keepalive` every 15 s and closes the stream after a terminal status; each
reconnect starts with a fresh `snapshot`, so falling back to polling loses nothing.

Adapted from mx-tts-mcp `src/mx_tts_mcp/backend/sse.py` (fa2fd6c), for one job kind.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from httpx_sse import EventSource
from pydantic import ValidationError

from .client import BackendClient, Deadline
from .errors import BackendError, Category
from .models import TranscriptionJob

MAX_WAIT_S = 60.0
POLL_INTERVAL_S = 2.0

OnUpdate = Callable[[TranscriptionJob], Awaitable[None]]


@dataclass
class WaitResult:
    job: TranscriptionJob
    deleted: bool = False
    timed_out: bool = False


async def wait_for_job(
    client: BackendClient,
    job_id: str,
    *,
    wait_s: float,
    on_update: OnUpdate | None = None,
    first: TranscriptionJob | None = None,
    clock: Callable[[], float] = time.monotonic,
    poll_interval: float | None = None,
) -> WaitResult:
    """Wait up to `wait_s` for a terminal status; return the last state seen.

    `first` is a state the caller already holds (say, a submission's reply); without it the
    job is read once first. With `wait_s` 0 that read is the whole call.
    """
    wait_s = max(0.0, min(float(wait_s), MAX_WAIT_S))
    interval = POLL_INTERVAL_S if poll_interval is None else poll_interval
    deadline = Deadline(wait_s, clock)
    job = first or await client.get_job(job_id, deadline if wait_s > 0 else None)
    state = WaitResult(job)
    if wait_s == 0 or job.terminal:
        return state
    try:
        async with asyncio.timeout(deadline.remaining() or 0.0):
            if await _follow_stream(client, job_id, deadline, state, on_update):
                return state
            while True:
                await asyncio.sleep(interval)
                try:
                    state.job = await client.get_job(job_id, deadline)
                except BackendError as exc:
                    if exc.category is Category.NOT_FOUND:
                        state.deleted = True
                        return state
                    if deadline.expired():  # the poll lost the race with the deadline
                        raise TimeoutError from None
                    raise
                if on_update is not None:
                    await on_update(state.job)
                if state.job.terminal:
                    return state
    except TimeoutError:
        state.timed_out = True
        return state


async def _follow_stream(
    client: BackendClient,
    job_id: str,
    deadline: Deadline,
    state: WaitResult,
    on_update: OnUpdate | None,
) -> bool:
    """Follow the SSE stream; True when it settled the wait, False to fall back to polling."""
    try:
        async with client.stream("job_events", {"job_id": job_id}, deadline=deadline) as response:
            async for event in EventSource(response).aiter_sse():
                if event.event == "deleted":
                    state.deleted = True
                    return True
                if event.event not in ("snapshot", "update"):
                    continue
                try:
                    state.job = TranscriptionJob.model_validate(json.loads(event.data))
                except (ValueError, ValidationError):
                    continue
                if on_update is not None:
                    await on_update(state.job)
                if state.job.terminal:
                    return True
    except BackendError as exc:
        if exc.category is Category.NOT_FOUND:
            state.deleted = True
            return True
        return False
    except httpx.HTTPError:
        return False
    return False
