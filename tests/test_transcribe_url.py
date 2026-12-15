"""`transcribe_url`: one job per link and settings (R2-R6), and links never logged (R17).

The server only forwards the link to the backend's `from-url` route; it never opens the link. A
repeat returns the same job (the reuse scan by `source.url`, or a backend replay by the key),
`resubmit=true` replaces a failed or cancelled job, and an older or links-disabled backend is
refused before anything is sent.

Task 0.1's specification for the transcribe_url plan; later tasks add to it but never change it
(notes.md#test-rule).
"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from fastmcp import Client

from mx_transcription_mcp.service import MxtMCPService
from mx_transcription_mcp.tasks import refs

from .conftest import (
    ASGI_BASE,
    call,
    call_error,
    invoke,
    make_config,
    mcp_client_for,
    older_backend,
)
from .fake_backend.app import FakeBackend

URL = "https://example.org/talk.mp3"


# -- R2 · the same link and settings give one job ---------------------------------------------


async def test_a_repeat_returns_the_same_job(client: Client[Any], fake: FakeBackend) -> None:
    first = await call(client, "transcribe_url", url=URL)
    assert first["status"] == "queued" and not first["reused"]

    again = await call(client, "transcribe_url", url=URL)
    assert again["ref"] == first["ref"] and again["reused"]
    assert len(fake.jobs) == 1 and fake.uploads == 0
    assert fake.url_submissions and fake.url_submissions[0]["url"] == URL


async def test_a_lost_reply_is_resent_and_replayed(client: Client[Any], fake: FakeBackend) -> None:
    fake.lose_replies = 1
    out = await call(client, "transcribe_url", url=URL)
    assert out["replayed"] and len(fake.jobs) == 1
    assert len(fake.url_submissions) == 2  # resent under the same key after the lost reply
    assert len({s["key"] for s in fake.url_submissions}) == 1


# -- R3 · resubmitting replaces a failed or cancelled job ---------------------------------------


async def test_resubmit_after_three_failures_makes_a_new_job(
    client: Client[Any], fake: FakeBackend
) -> None:
    a = await call(client, "transcribe_url", url=URL)
    fake.fail(refs.parse(a["ref"]), "media_unavailable", "gone")

    b = await call(client, "transcribe_url", url=URL, resubmit=True)
    assert b["resubmitted_after"] == a["ref"]
    fake.fail(refs.parse(b["ref"]), "media_unavailable", "gone")

    c = await call(client, "transcribe_url", url=URL, resubmit=True)
    assert c["resubmitted_after"] == b["ref"]
    fake.fail(refs.parse(c["ref"]), "media_unavailable", "gone")

    # A fourth call with resubmit follows the chain from the newest failed job to a new one.
    d = await call(client, "transcribe_url", url=URL, resubmit=True)
    assert d["resubmitted_after"] == c["ref"]
    assert len(fake.jobs) == 4


async def test_resubmit_after_a_cancel_makes_a_new_job(
    client: Client[Any], fake: FakeBackend
) -> None:
    first = await call(client, "transcribe_url", url=URL)
    await call(client, "cancel_transcription", ref=first["ref"])

    again = await call(client, "transcribe_url", url=URL, resubmit=True)
    assert again["ref"] != first["ref"] and again["resubmitted_after"] == first["ref"]


# -- R4 · otherwise the existing job is returned ----------------------------------------------


async def test_a_failed_job_is_returned_without_resubmit(
    client: Client[Any], fake: FakeBackend
) -> None:
    job = fake.add_url_job(URL, status="running")
    fake.fail(job, "media_unavailable", "gone")

    again = await call(client, "transcribe_url", url=URL)
    assert again["ref"] == refs.make(job) and again["status"] == "failed"
    assert "resubmit" in again["next_action"]


async def test_a_complete_job_is_returned_even_with_resubmit(
    client: Client[Any], fake: FakeBackend
) -> None:
    job = fake.add_url_job(URL, status="complete")

    again = await call(client, "transcribe_url", url=URL, resubmit=True)
    assert again["ref"] == refs.make(job) and again["status"] == "complete"


# -- R5 · an older backend is refused before anything is sent -------------------------------


async def test_an_older_backend_is_refused_before_anything_is_sent(
    fake: FakeBackend, tmp_path: Any
) -> None:
    service = MxtMCPService(
        make_config(ASGI_BASE, fake.api_key, tmp_path), transport_factory=older_backend(fake)
    )
    async with mcp_client_for(service) as mcp:
        text = await call_error(mcp, "transcribe_url", url=URL)
    assert text.startswith("[backend_incompatible]")
    assert "c173370" in text
    assert ("POST", "/api/v1/transcriptions/from-url") not in fake.requests


# -- R6 · a backend with links turned off is refused before sending -------------------------


async def test_links_turned_off_are_refused_before_the_engine_checks(
    client: Client[Any], fake: FakeBackend
) -> None:
    fake.url_ingestion = False
    fake.unavailable.add(fake.default_engine)  # the refusal comes first, even with the engine down

    text = await call_error(client, "transcribe_url", url=URL)
    result = await invoke(client, "transcribe_url", {"url": URL}, raise_on_error=False)
    assert result.structured_content is not None
    error = result.structured_content["error"]
    assert text.startswith("[conflict]")
    assert error["details"]["backend_code"] == "ingestion_disabled"
    assert "transcribe_media" in error["details"]["next_action"]


async def test_a_409_ingestion_disabled_reads_like_links_turned_off(
    client: Client[Any], fake: FakeBackend
) -> None:
    fake.fail_next.append(
        (
            "/api/v1/transcriptions/from-url",
            409,
            {"detail": "URL ingestion is turned off", "code": "ingestion_disabled"},
        )  # fmt: skip
    )
    result = await invoke(client, "transcribe_url", {"url": URL}, raise_on_error=False)
    assert result.structured_content is not None
    error = result.structured_content["error"]
    assert error["code"] == "conflict"
    assert error["details"]["backend_code"] == "ingestion_disabled"
    assert "transcribe_media" in error["details"]["next_action"]


# -- R17 · a link never reaches the server's logs ---------------------------------------------


async def test_the_link_never_reaches_the_logs(
    client: Client[Any], fake: FakeBackend, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    marker = "SECRET-QUERY-MARKER"
    link = f"https://example.org/media.mp3?token={marker}"

    out = await call(client, "transcribe_url", url=link)
    await call(client, "get_work_status", ref=out["ref"])

    # The server's own records: the test's MCP client logs the reply it received, which shows
    # the link as every client would (D6); those are not the logs under test.
    server_records = [
        r for r in caplog.records
        if not r.name.startswith("mcp.client") and not r.name.startswith(("httpx", "httpcore"))
    ]  # fmt: skip
    logs = "\n".join(r.getMessage() for r in server_records)
    assert marker not in logs
    assert "example.org/media.mp3" not in logs


# -- R7 · only http(s) links of 1–2048 characters are sent ---------------------------------------

# Task 0.1 did not cover these; task 3.2 adds them (it adds to the spec, never changes it).

FROM_URL = "/api/v1/transcriptions/from-url"


@pytest.mark.parametrize(
    "bad",
    ["ftp://example.org/talk.mp3", "https:///talk.mp3", "", "https://example.org/" + "a" * 2029],
)
async def test_an_unforwardable_link_is_refused_before_anything_is_sent(
    client: Client[Any], fake: FakeBackend, bad: str
) -> None:
    assert (await call_error(client, "transcribe_url", url=bad)).startswith("[invalid]")
    assert ("POST", FROM_URL) not in fake.requests  # nothing reached the backend


async def test_a_link_at_the_limit_with_spaces_around_it_is_sent(
    client: Client[Any], fake: FakeBackend
) -> None:
    trimmed = "https://example.org/" + "a" * (2048 - len("https://example.org/"))
    out = await call(client, "transcribe_url", url=f"  {trimmed}  ")
    assert len(trimmed) == 2048 and out["status"] == "queued"
    assert fake.url_submissions and fake.url_submissions[-1]["url"] == trimmed


# -- R8 · a link the backend refuses at submission makes no job -------------------------------


async def test_a_link_the_backend_refuses_makes_no_job_and_loses_its_secret(
    client: Client[Any], fake: FakeBackend
) -> None:
    fake.fail_next.append(
        (
            FROM_URL,
            422,
            {
                "detail": "cannot fetch https://media.invalid/SECRET-QUERY-MARKER",
                "code": "validation_error",
            },
        )  # fmt: skip
    )
    result = await invoke(client, "transcribe_url", {"url": URL}, raise_on_error=False)
    assert result.structured_content is not None
    error = result.structured_content["error"]
    assert error["code"] == "invalid"
    assert "SECRET-QUERY-MARKER" not in error["message"]  # the reason is scrubbed
    assert not fake.jobs


# -- R1 · the server only forwards the link, never opens it --------------------------------------


async def test_the_server_never_connects_to_the_link(
    client: Client[Any], fake: FakeBackend
) -> None:
    import socket

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.listen(1)
    try:
        result = await invoke(
            client, "transcribe_url", {"url": f"http://127.0.0.1:{port}/media.mp3"},
            raise_on_error=False,
        )  # fmt: skip
        assert result.is_error  # the backend refuses a private address: the link is never fetched
    finally:
        listener.setblocking(False)
        connected = True
        try:
            listener.accept()
        except OSError:
            connected = False
        listener.close()
    assert ("POST", FROM_URL) in fake.requests  # the link was handed to the backend
    assert not connected  # and the server never dialed the link's host
