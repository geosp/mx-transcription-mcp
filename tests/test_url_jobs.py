"""Every tool shows URL jobs (R9-R13): the link, its null file fields, its waits and failures.

A URL job is made through the backend's `from-url` route; its file fields are null until the
download lands. These tests drive such jobs through the fake backend's URL helpers and read them
with the existing tools, so every view keeps working when a job has no file name, size or hash.

Task 0.1's specification for the transcribe_url plan; later tasks add to it but never change it
(notes.md#test-rule).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client

from mx_transcription_mcp.tasks import refs

from .conftest import call, invoke
from .fake_backend.app import FakeBackend, fake_audio

URL = "https://example.org/talk.mp3"


# -- R9 · a downloading URL job is listed and shown -------------------------------------------


async def test_a_downloading_url_job_is_listed_and_shown(
    client: Client[Any], fake: FakeBackend
) -> None:
    job = fake.add_url_job(URL, status="running")
    ref = refs.make(job)

    listing = await call(client, "list_transcriptions")
    [item] = [i for i in listing["items"] if i["ref"] == ref]
    assert item["source"]["url"] == URL
    assert item["source"]["filename"] is None and item["source"]["size_bytes"] is None

    listed = await invoke(client, "list_transcriptions", {})
    listed_text = getattr(listed.content[0], "text", "")
    assert "example.org" in listed_text  # the list line names the link

    status = await call(client, "get_work_status", ref=ref)
    assert status["source"]["url"] == URL
    assert status["source"]["sha256"] is None
    assert status["source"]["size_bytes"] is None
    assert status["status"] == "running" and status["stage"] == "downloading"


# -- R10 · URL jobs don't stop the file reuse scan --------------------------------------------


async def test_url_jobs_dont_stop_the_file_reuse_scan(
    client: Client[Any], fake: FakeBackend, write_file: Any
) -> None:
    path = write_file("talk.mp3", fake_audio(2))
    first = await call(client, "transcribe_media", path=str(path))
    # A URL job, still downloading, is now the newest recent job.
    fake.add_url_job("https://example.org/a.mp3", status="running")

    again = await call(client, "transcribe_media", path=str(path))
    assert again["ref"] == first["ref"] and again["reused"]
    assert len(fake.jobs) == 2 and fake.uploads == 1


# -- R11 · a wait follows a URL job to complete ----------------------------------------------


async def test_a_wait_follows_a_url_job_to_complete(
    live_client: Client[Any], fake: FakeBackend
) -> None:
    fake.auto_run_s = 0.4
    job = fake.add_url_job(URL, status="running")
    out = await call(live_client, "get_work_status", ref=refs.make(job), wait_s=10)
    assert out["status"] == "complete" and not out["waited_out"]
    assert out["source"]["url"] == URL


# -- R12 · a complete URL job can be read ----------------------------------------------------


async def test_a_complete_url_job_can_be_read(client: Client[Any], fake: FakeBackend) -> None:
    job = fake.add_url_job(URL, status="complete")
    ref = refs.make(job)

    transcript = await call(client, "get_transcript", ref=ref)
    assert transcript["summary"]["segment_count"] > 0

    artifact = await call(client, "get_artifact", ref=ref, format="srt")
    # Named from the download's file name, like a file job (stem-id, per default_name).
    name = Path(artifact["path"]).name
    assert name.startswith("talk-") and name.endswith(".srt")


# -- R13 · failure guidance on a URL job names transcribe_url -------------------------------


@pytest.mark.parametrize("code", ["media_unavailable", "media_too_large", "media_invalid"])
async def test_failure_guidance_on_a_url_job_names_transcribe_url(
    client: Client[Any], fake: FakeBackend, code: str
) -> None:
    job = fake.add_url_job(URL, status="running")
    fake.fail(job, code, "the download did not work")

    out = await call(client, "get_work_status", ref=refs.make(job))
    assert out["error"]["code"] == code
    assert "transcribe_url" in out["next_action"]
    assert "link" in out["next_action"].lower()
