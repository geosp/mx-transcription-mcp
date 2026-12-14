"""Bounded waits over a real socket: SSE to a terminal status, the polling fallback, the time
bound, deletion while waiting, progress notifications and cancellation with a wait."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

import mx_transcription_mcp.backend.sse as sse
from mx_transcription_mcp.tasks import refs

from .conftest import call, invoke
from .fake_backend.app import FakeBackend, fake_audio

EVENTS = ("GET", "/api/v1/transcriptions/{job_id}/events")
GET_JOB = ("GET", "/api/v1/transcriptions/{job_id}")


async def test_transcribe_and_wait_follows_sse_to_complete(
    live_client: Client[Any], fake: FakeBackend, roots: Path
) -> None:
    fake.auto_run_s = 0.6
    path = roots / "talk.mp3"
    path.write_bytes(fake_audio(2))
    seen: list[tuple[float, str | None]] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        seen.append((progress, message))

    result = await invoke(
        live_client, "transcribe_media", {"path": str(path), "wait_s": 10},
        progress_handler=on_progress,
    )  # fmt: skip
    out = result.structured_content
    assert out is not None and out["status"] == "complete" and out["waited_out"] is False
    assert EVENTS in fake.requests
    assert fake.requests.count(GET_JOB) == 0  # the stream carried every state
    assert any(m and m.startswith("running: transcribing") for _, m in seen)


async def test_a_wait_returns_within_its_bound(live_client: Client[Any], fake: FakeBackend) -> None:
    fake.keepalive_s = 0.1  # keepalives do not extend the wait
    ref = refs.make(fake.add_job())
    started = time.monotonic()
    out = await call(live_client, "get_work_status", ref=ref, wait_s=1)
    elapsed = time.monotonic() - started
    assert out["status"] == "queued" and out["waited_out"] is True
    assert 0.9 <= elapsed < 2.0
    assert "wait_s=60" in out["next_action"]


async def test_a_broken_stream_falls_back_to_polling(
    live_client: Client[Any], fake: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sse, "POLL_INTERVAL_S", 0.1)
    fake.break_streams = True
    fake.auto_run_s = 0.5
    job = fake.add_job()
    fake.jobs[job]["auto"] = 0.5
    out = await call(live_client, "get_work_status", ref=refs.make(job), wait_s=10)
    assert out["status"] == "complete" and not out["waited_out"]
    assert EVENTS in fake.requests and fake.requests.count(GET_JOB) >= 2


async def test_deletion_while_waiting(live_client: Client[Any], fake: FakeBackend) -> None:
    job = fake.add_job()

    async def delete_soon() -> None:
        await asyncio.sleep(0.3)
        fake.delete_job(job)

    task = asyncio.create_task(delete_soon())
    out = await call(live_client, "get_work_status", ref=refs.make(job), wait_s=10)
    await task
    assert out["status"] == "deleted"


async def test_a_failure_while_waiting_carries_its_next_action(
    live_client: Client[Any], fake: FakeBackend
) -> None:
    fake.auto_failure = ("engine_unavailable", "the engine stopped")
    job = fake.add_job()
    fake.jobs[job]["auto"] = 0.3
    out = await call(live_client, "get_work_status", ref=refs.make(job), wait_s=10)
    assert out["status"] == "failed" and out["error"]["code"] == "engine_unavailable"
    assert "describe_backend" in out["next_action"]


async def test_cancel_and_wait(live_client: Client[Any], fake: FakeBackend) -> None:
    job = fake.add_job()
    fake.jobs[job]["auto"] = 30.0  # a long job: cancellation lands at its next tick
    out = await call(live_client, "cancel_transcription", ref=refs.make(job), wait_s=10)
    assert out["status"] == "cancelled" and not out["waited_out"]


async def test_wait_s_is_capped_by_the_schema(live_client: Client[Any], fake: FakeBackend) -> None:
    from .conftest import call_error

    ref = refs.make(fake.add_job())
    text = await call_error(live_client, "get_work_status", ref=ref, wait_s=61)
    assert text.startswith("1 validation error for call[get_work_status]\nwait_s"), text
