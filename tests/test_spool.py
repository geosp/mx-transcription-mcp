"""Spooled HTTP uploads (`MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS=true`).

Each upload is saved to a private temporary file and hashed before anything reaches the
backend, then found or submitted like a local file over stdio. These tests pin what that buys
(the same file through any link is one job, sent once; lost replies are resent from the file)
and what it must not cost (leftover files, open permissions, unbounded memory, names in logs).
"""

from __future__ import annotations

import hashlib
import logging
import stat
import tracemalloc
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastmcp import Client
from pydantic import SecretStr
from starlette.requests import ClientDisconnect

from mx_transcription_mcp.backend.transfer import TooLarge
from mx_transcription_mcp.files.transfer_routes import spool_body
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService
from mx_transcription_mcp.tasks import refs, transcribe

from .conftest import LiveServer, call
from .fake_backend.app import FakeBackend, fake_audio
from .test_http import (
    HttpServer,
    drift,
    http_config,
    link_for,
    put,
    serve_http,
    write_tokens,
)


@pytest.fixture
def spool_dir(tmp_path: Path) -> Path:
    path = tmp_path / "spool"
    path.mkdir()
    return path


@pytest.fixture
def spool_server(
    fake: FakeBackend, live_fake: LiveServer, api_key: str, tmp_path: Path, spool_dir: Path,
    request: Any, monkeypatch: pytest.MonkeyPatch,
) -> Iterator[HttpServer]:  # fmt: skip
    monkeypatch.setattr(transcribe, "BACKOFF_S", (0.0, 0.0))
    mxt = {"spool_uploads": True, "spool_dir": spool_dir, **getattr(request, "param", {})}
    with serve_http(live_fake.url, api_key, tmp_path, **mxt) as server:
        yield server


@pytest.fixture
async def owner(spool_server: HttpServer) -> AsyncIterator[Client[Any]]:
    async with spool_server.client("owner") as mcp:
        yield mcp


async def upload(mcp: Client[Any], name: str, data: Any, **args: Any) -> dict[str, Any]:
    """Upload through a new link; the file's result as check_upload reports it."""
    out = await link_for(mcp, name, **args)
    put(f"{out['upload_url']}/{name}", data)
    status = await call(mcp, "check_upload", upload_id=out["upload_id"])
    result: dict[str, Any] = status["results"][name]
    return result


async def test_the_same_file_through_two_links_is_one_job(
    owner: Client[Any], fake: FakeBackend, spool_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="mx_transcription_mcp")
    data = fake_audio(3)
    first = await upload(owner, "talk.mp3", data, language="es")
    assert first["status"] == "done" and first["reused"] is False and fake.uploads == 1
    job = fake.jobs[refs.parse(first["ref"])]
    assert job["sha256"] == hashlib.sha256(data).hexdigest() and job["filename"] == "talk.mp3"
    # Another link, another name, the same bytes and request: found, not sent again.
    second = await upload(owner, "copy of talk.mp3", data, language="es")
    assert second["ref"] == first["ref"] and second["reused"] is True
    assert fake.uploads == 1 and len(fake.jobs) == 1
    # Another request for the same bytes is another job.
    third = await upload(owner, "talk.mp3", data, language="en")
    assert third["ref"] != first["ref"] and fake.uploads == 2
    assert list(spool_dir.iterdir()) == []
    logs = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith("mx_transcription_mcp")
    )
    assert "upload " in logs and "talk.mp3" not in logs and str(spool_dir) not in logs


@pytest.mark.parametrize("spool_server", [{"reuse_scan_limit": 0}], indirect=True)
async def test_without_the_scan_the_key_still_converges(
    owner: Client[Any], fake: FakeBackend
) -> None:
    data = fake_audio(2)
    first = await upload(owner, "a.mp3", data)
    second = await upload(owner, "b.mp3", data)
    assert second["ref"] == first["ref"] and second["replayed"] is True
    assert fake.uploads == 2 and len(fake.jobs) == 1  # sent twice, stored once


async def test_a_lost_reply_is_resent_from_the_spool(
    owner: Client[Any], fake: FakeBackend, spool_dir: Path
) -> None:
    fake.lose_replies = 1
    out = await link_for(owner, "a.mp3")
    response = put(f"{out['upload_url']}/a.mp3", fake_audio(2))
    assert response.status_code == 200, response.text
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["a.mp3"]
    assert result["replayed"] is True and result["uploads"] == 2
    assert len(fake.jobs) == 1 and refs.parse(result["ref"]) in fake.jobs
    assert list(spool_dir.iterdir()) == []


async def test_a_never_answered_upload_is_settled_by_check_upload(
    owner: Client[Any], fake: FakeBackend, spool_dir: Path
) -> None:
    fake.lose_replies = 1  # stored, then no answer; the resends then get gateway errors
    fake.drop_before_store = transcribe.SUBMIT_ATTEMPTS - 1
    data = fake_audio(2)
    out = await link_for(owner, "a.mp3")
    response = put(f"{out['upload_url']}/a.mp3", data)
    assert response.status_code == 502
    assert response.json()["category"] == "outcome_unknown"
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["a.mp3"]
    assert result["status"] == "done" and result["settled"] is True
    assert len(fake.jobs) == 1
    # A new link with the same file finds that job too, without sending it.
    sent = fake.uploads
    again = await upload(owner, "a.mp3", data)
    assert again["ref"] == result["ref"] and fake.uploads == sent
    assert list(spool_dir.iterdir()) == []


async def test_a_settled_result_its_model_refuses_still_settles(
    owner: Client[Any], fake: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    drift(monkeypatch, "settled")
    fake.lose_replies = 1
    fake.drop_before_store = transcribe.SUBMIT_ATTEMPTS - 1
    out = await link_for(owner, "a.mp3")
    assert put(f"{out['upload_url']}/a.mp3", fake_audio(2)).status_code == 502
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["a.mp3"]
    assert result["status"] == "done" and "settled" not in result
    assert refs.parse(result["ref"]) in fake.jobs and len(fake.jobs) == 1


async def test_a_failed_job_is_returned_unless_resubmit(
    owner: Client[Any], fake: FakeBackend
) -> None:
    data = fake_audio(2)
    first = await upload(owner, "a.mp3", data)
    fake.fail(refs.parse(first["ref"]), "engine_failed", "the engine stopped")
    again = await upload(owner, "a.mp3", data)
    assert again["ref"] == first["ref"] and again["job_status"] == "failed"
    renewed = await upload(owner, "a.mp3", data, resubmit=True)
    assert renewed["ref"] != first["ref"] and renewed["resubmitted_after"] == first["ref"]
    assert len(fake.jobs) == 2


async def test_spooled_uploads_stop_at_the_limit_and_keep_the_name(
    owner: Client[Any], fake: FakeBackend, spool_dir: Path
) -> None:
    fake.max_bytes = 1000
    out = await link_for(owner, "a.mp3")

    def chunks() -> Iterator[bytes]:
        yield fake_audio(1)[:300]
        for _ in range(10):
            yield b"y" * 300

    response = httpx.put(f"{out['upload_url']}/a.mp3", content=chunks(), timeout=30)
    assert response.status_code == 413
    assert fake.uploads == 0 and list(spool_dir.iterdir()) == []  # the backend saw nothing
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    assert status["results"]["a.mp3"]["category"] == "too_large"
    assert status["waiting_for"] == ["a.mp3"]  # nothing reached the backend: try again
    assert put(f"{out['upload_url']}/a.mp3", fake_audio(1)[:500]).status_code == 200
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    assert status["status"] == "done" and fake.uploads == 1


async def test_an_empty_spooled_upload_is_refused(owner: Client[Any], fake: FakeBackend) -> None:
    out = await link_for(owner, "a.mp3")

    def nothing() -> Iterator[bytes]:
        yield b""

    # No Content-Length, so the route only learns it's empty once the body has arrived.
    response = httpx.put(f"{out['upload_url']}/a.mp3", content=nothing(), timeout=30)
    assert response.status_code == 400 and fake.uploads == 0


async def test_a_large_spooled_upload_stays_in_bounded_memory(
    owner: Client[Any], fake: FakeBackend, spool_dir: Path
) -> None:
    size = 48 * 1024 * 1024
    fake.max_bytes = size + 1
    out = await link_for(owner, "big.mp3")
    head = fake_audio(1)

    def chunks() -> Iterator[bytes]:
        yield head
        sent = len(head)
        block = b"z" * (256 * 1024)
        while sent < size:
            piece = block[: size - sent]
            sent += len(piece)
            yield piece

    tracemalloc.start()
    try:
        response = httpx.put(f"{out['upload_url']}/big.mp3", content=chunks(), timeout=120)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert response.status_code == 200, response.text
    assert fake.submissions[0]["size"] == size
    assert peak < 16 * 1024 * 1024, peak  # spooled to disk, never held whole
    assert list(spool_dir.iterdir()) == []


# -- The spool itself -------------------------------------------------------------------------


async def test_spool_files_are_private_and_removed_on_failure(spool_dir: Path) -> None:
    seen: list[int] = []

    async def body(fail: BaseException | None) -> AsyncIterator[bytes]:
        yield b"a" * 1000
        [path] = list(spool_dir.iterdir())
        seen.append(stat.S_IMODE(path.stat().st_mode))
        yield b"b" * 1000
        if fail is not None:
            raise fail

    path, size, sha = await spool_body(body(None), spool_dir, 10_000)
    assert size == 2000 and sha == hashlib.sha256(b"a" * 1000 + b"b" * 1000).hexdigest()
    assert path.read_bytes() == b"a" * 1000 + b"b" * 1000
    path.unlink()
    with pytest.raises(ClientDisconnect):
        await spool_body(body(ClientDisconnect()), spool_dir, 10_000)
    with pytest.raises(TooLarge):
        await spool_body(body(None), spool_dir, 1500)
    assert seen == [0o600, 0o600, 0o600]
    assert list(spool_dir.iterdir()) == []


def test_a_missing_spool_dir_refuses_start_up(tmp_path: Path) -> None:
    write_tokens(tmp_path / "tokens.json")
    config = http_config(
        tmp_path, "http://b", "k", 9999, spool_uploads=True, spool_dir=tmp_path / "nowhere"
    )
    with pytest.raises(ValueError, match="SPOOL_DIR"):
        MxtMCPServer(config.server, MxtMCPService(config)).validate_configuration()
    # Off, the folder isn't looked at.
    config = http_config(tmp_path, "http://b", "k", 9999, spool_dir=tmp_path / "nowhere")
    MxtMCPServer(config.server, MxtMCPService(config)).validate_configuration()


def test_spooling_is_off_by_default(tmp_path: Path) -> None:
    config = http_config(tmp_path, "http://b", "k", 9999, backend_admin_key=SecretStr("x"))
    assert config.mxt.spool_uploads is False and config.mxt.spool_dir is None
