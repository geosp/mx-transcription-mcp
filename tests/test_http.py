"""Streamable HTTP: tokens, scopes, --no-auth, Host/Origin, upload and download links.

The real server app runs under uvicorn, the fake backend on its own port, and a FastMCP client
connects with a bearer token, as a remote agent would.
Adapted from mx-tts-mcp `tests/test_http.py` (fa2fd6c).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import shlex
import time
import tracemalloc
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastmcp import Client
from pydantic import Field, SecretStr, create_model

from mx_transcription_mcp.auth import TOOL_SCOPES, hash_token
from mx_transcription_mcp.config import AppConfig, MxtMcpConfig, ServerConfig
from mx_transcription_mcp.files import transfer_routes
from mx_transcription_mcp.replies import Absent, UploadFileResult
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService
from mx_transcription_mcp.tasks import refs

from .conftest import (
    DISCOVERY_TOOLS,
    Discovery,
    LiveServer,
    assert_serves,
    call,
    call_error,
    discovery_mode,
    free_port,
    invoke,
    proxies,
    search_hits,
    visible_tools,
)
from .fake_backend.app import FakeBackend, fake_audio

SCOPES = {
    "owner": ["read", "write", "admin", "delete"],
    "writer": ["read", "write"],
    "reader": ["read"],
    "writeonly": ["write"],
}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


@dataclass
class HttpServer:
    url: str
    tokens: dict[str, str]
    tokens_file: Path
    config: AppConfig
    service: MxtMCPService

    def client(self, who: str = "owner", **kwargs: Any) -> Client[Any]:
        return Client(f"{self.url}/mcp", auth=self.tokens[who], **kwargs)


def write_tokens(path: Path) -> dict[str, str]:
    tokens = {name: secrets.token_urlsafe(24) for name in SCOPES}
    path.write_text(json.dumps(
        [{"name": n, "sha256": hash_token(t), "scopes": SCOPES[n]} for n, t in tokens.items()]
    ))  # fmt: skip
    return tokens


def http_config(
    tmp_path: Path,
    backend: str,
    api_key: str,
    port: int,
    *,
    auth: bool = True,
    discovery: Discovery | None = None,
    **mxt: Any,
) -> AppConfig:
    """An HTTP server config; its discovery mode is `--tool-discovery` unless the test pins one."""
    mxt.setdefault("tokens_file", tmp_path / "tokens.json" if auth else None)
    mxt.setdefault("public_base_url", f"http://127.0.0.1:{port}")
    return AppConfig(
        server=ServerConfig(
            transport="http", auth_enabled=auth, host="127.0.0.1", port=port,
            tool_discovery=discovery or discovery_mode(),
        ),
        mxt=MxtMcpConfig(
            backend_url=backend, backend_api_key=SecretStr(api_key), output_dir=tmp_path / "out",
            **mxt,
        ),
    )  # fmt: skip


@contextmanager
def serve_http(backend: str, api_key: str, root: Path, **settings: Any) -> Iterator[HttpServer]:
    """The real server app under uvicorn on a free port, with a token per entry of `SCOPES`.
    `settings` are `http_config`'s: `discovery`, `auth` and any `MxtMcpConfig` field."""
    port = free_port()
    tokens = write_tokens(root / "tokens.json")
    config = http_config(root, backend, api_key, port, **settings)
    service = MxtMCPService(config)
    app = MxtMCPServer(config.server, service).create_asgi_app()
    with LiveServer(app, port=port) as live:
        yield HttpServer(live.url, tokens, root / "tokens.json", config, service)


def all_tools(admin_key: str) -> dict[str, Any]:
    """The settings that turn on the admin and delete tools."""
    return {
        "enable_admin_tools": True, "enable_delete_tools": True,
        "backend_admin_key": SecretStr(admin_key),
    }  # fmt: skip


@pytest.fixture
def http_server(
    fake: FakeBackend, live_fake: LiveServer, api_key: str, admin_key: str, tmp_path: Path,
    request: Any,
) -> Iterator[HttpServer]:  # fmt: skip
    settings = all_tools(admin_key) | dict(getattr(request, "param", {}))
    with serve_http(live_fake.url, api_key, tmp_path, **settings) as server:
        yield server


@pytest.fixture
async def owner(http_server: HttpServer) -> AsyncIterator[Client[Any]]:
    async with http_server.client("owner") as mcp:
        yield mcp


def put(url: str, data: Any, **headers: str) -> httpx.Response:
    return httpx.put(url, content=data, headers=headers, timeout=60)


async def link_for(mcp: Client[Any], *names: str, **args: Any) -> dict[str, Any]:
    return await call(mcp, "transcribe_media", file_names=list(names), **args)


def drift(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    """Make the per-file upload result's model refuse `key`, as a model that drifted from what
    its builder sends would (plan Risks)."""
    # Only None, which a key that is set may never be: every value is refused.
    field: dict[str, Any] = {key: (Absent, Field(None, description="refuses every value"))}
    drifted = create_model("Drifted", __base__=UploadFileResult, **field)
    monkeypatch.setattr(transfer_routes, "UploadFileResult", drifted)


def left_out(caplog: pytest.LogCaptureFixture) -> set[str]:
    return {r.getMessage() for r in caplog.records if "upload result" in r.getMessage()}


# -- Start-up -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("auth", "mxt", "host", "message"),
    [
        (True, {"tokens_file": None}, "127.0.0.1", "TOKENS_FILE"),
        (True, {"public_base_url": None}, "127.0.0.1", "PUBLIC_BASE_URL"),
        (False, {}, "0.0.0.0", "loopback"),
    ],
)
def test_http_start_up_refusals(
    tmp_path: Path, auth: bool, mxt: dict[str, Any], host: str, message: str
) -> None:
    write_tokens(tmp_path / "tokens.json")
    config = http_config(tmp_path, "http://b", "k", 9999, auth=auth, **mxt)
    config.server.host = host
    with pytest.raises(ValueError, match=message):
        MxtMCPServer(config.server, MxtMCPService(config)).validate_configuration()


@pytest.mark.parametrize("content", ["{nope", "[]"])
def test_a_bad_token_file_refuses_start_up(tmp_path: Path, content: str) -> None:
    config = http_config(tmp_path, "http://b", "k", 9999)
    (tmp_path / "tokens.json").write_text(content)
    with pytest.raises(ValueError, match="token file"):
        MxtMCPServer(config.server, MxtMCPService(config)).validate_configuration()


# -- Tokens and scopes ----------------------------------------------------------------------


async def test_the_http_server_serves_the_option_mode(owner: Client[Any]) -> None:
    assert_serves(discovery_mode(), {t.name for t in await owner.list_tools()})


async def test_a_wrong_token_is_refused(http_server: HttpServer) -> None:
    with pytest.raises(Exception):  # noqa: B017 - the client raises on the 401
        async with Client(f"{http_server.url}/mcp", auth="not-a-token") as mcp:
            await mcp.list_tools()
    response = httpx.post(f"{http_server.url}/mcp", json=LIST,
                          headers={**MCP_HEADERS, "Authorization": "Bearer x"})  # fmt: skip
    assert response.status_code == 401
    anonymous = httpx.post(f"{http_server.url}/mcp", json=LIST, headers=MCP_HEADERS)
    assert anonymous.status_code == 401


SCOPE_CASES = [
    ("reader", "transcribe_media", {"file_names": ["a.mp3"]}),
    ("reader", "transcribe_url", {"url": "https://example.org/a.mp3"}),
    ("reader", "cancel_transcription", {"ref": "transcription:" + "a" * 32}),
    ("writer", "delete_transcription", {"ref": "transcription:" + "a" * 32,
                                        "confirm_ref": "transcription:" + "a" * 32}),
    ("writer", "configure_engines", {"default_engine": "faster-whisper"}),
    ("writeonly", "describe_backend", {}),
    ("writeonly", "get_transcript", {"ref": "transcription:" + "a" * 32}),
]  # fmt: skip


@pytest.mark.parametrize(("who", "tool", "args"), SCOPE_CASES)
async def test_tools_need_their_scope(
    http_server: HttpServer, fake: FakeBackend, who: str, tool: str, args: dict[str, Any]
) -> None:
    async with http_server.client(who) as mcp:
        names = set(await visible_tools(mcp))
        error = await call_error(mcp, tool, **args)
        result = await invoke(mcp, tool, args, raise_on_error=False)
        refused = f"Unknown tool: '{tool}'"
        if await proxies(mcp):  # the refusal came back through call_tool
            refused = f"Error calling tool 'call_tool': {refused}"
    assert tool not in names  # hidden from a client that can't call it, listed or searched
    assert error == refused
    assert result.is_error and result.structured_content is None  # not from a tool body: no code
    assert fake.writes() == [] and set(fake.requests) <= {("GET", "/api/v1/version")}


async def searched(mcp: Client[Any], tool: str) -> set[str]:
    """The tool names search_tools returns for a query naming `tool`."""
    found = await mcp.call_tool("search_tools", {"query": tool.replace("_", " ")})
    return {t["name"] for t in (found.structured_content or {}).get("result", [])}


@pytest.mark.parametrize(("who", "tool", "args"), SCOPE_CASES)
async def test_scopes_hold_through_dynamic_call_tool(
    fake: FakeBackend, live_fake: LiveServer, api_key: str, admin_key: str, tmp_path: Path,
    who: str, tool: str, args: dict[str, Any],
) -> None:  # fmt: skip
    """The kit's default discovery proxies calls through call_tool: scopes still apply, to
    searches, to call_tool and to a direct tools/call of a tool the listing hides."""
    settings = all_tools(admin_key) | {"discovery": "dynamic"}
    with serve_http(live_fake.url, api_key, tmp_path, **settings) as server:
        async with server.client(who) as mcp:
            listed = {t.name for t in await mcp.list_tools()}
            assert {"search_tools", "call_tool"} <= listed and tool not in listed
            assert tool not in await searched(mcp, tool)
            exact = await mcp.call_tool("search_tools", {"query": tool})
            error = await call_error(mcp, "call_tool", name=tool, arguments=args)
            direct = await mcp.call_tool(tool, args, raise_on_error=False)  # no proxy
        async with server.client("owner") as mcp:
            assert tool in await searched(mcp, tool)
    # Searched by its exact name, it isn't found; the kit ranks the visible tools instead.
    assert tool not in {hit["name"] for hit in search_hits(exact.structured_content)}
    assert f"Unknown tool: '{tool}'" in error and fake.writes() == []
    assert direct.is_error and direct.structured_content is None
    assert [getattr(block, "text", None) for block in direct.content] == [f"Unknown tool: '{tool}'"]


async def test_a_reader_can_read_and_a_writer_can_write(
    http_server: HttpServer, fake: FakeBackend
) -> None:
    async with http_server.client("reader") as mcp:
        info = await call(mcp, "describe_backend")
        assert info["default_engine"] == "faster-whisper" and info["server"]["transport"] == "http"
    async with http_server.client("writer") as mcp:
        out = await link_for(mcp, "a.mp3")
    assert out["upload_url"].startswith(http_server.url + "/uploads/")


async def test_a_revoked_token_stops_working(http_server: HttpServer) -> None:
    async with http_server.client("writer") as mcp:
        await call(mcp, "describe_backend")
    entries = json.loads(http_server.tokens_file.read_text())
    http_server.tokens_file.write_text(json.dumps([e for e in entries if e["name"] != "writer"]))
    os.utime(http_server.tokens_file, ns=(time.time_ns(), time.time_ns() + 10**9))
    response = httpx.post(
        f"{http_server.url}/mcp", json=LIST,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {http_server.tokens['writer']}"},
    )  # fmt: skip
    assert response.status_code == 401


@pytest.mark.parametrize("discovery", ["eager", "dynamic"])
async def test_no_auth_serves_only_read_tools(
    fake: FakeBackend, live_fake: LiveServer, api_key: str, tmp_path: Path, discovery: Discovery
) -> None:
    settings = {"auth": False, "discovery": discovery, "enable_delete_tools": True}
    with serve_http(live_fake.url, api_key, tmp_path, **settings) as server:
        async with Client(f"{server.url}/mcp") as mcp:
            names = set(await visible_tools(mcp))
            assert (await call(mcp, "describe_backend"))["api_version"] == "v1"
            error = await call_error(mcp, "transcribe_media", file_names=["a.mp3"])
    assert names == {"describe_backend", "get_work_status", "list_transcriptions",
                     "get_transcript", "get_artifact", "check_upload"}  # fmt: skip
    assert "Unknown tool: 'transcribe_media'" in error and fake.writes() == []


# -- Host and Origin ------------------------------------------------------------------------


def test_foreign_host_and_origin_are_refused(http_server: HttpServer) -> None:
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {http_server.tokens['owner']}"}
    host = httpx.post(f"{http_server.url}/mcp", json=LIST,
                      headers={**headers, "Host": "evil.example"})  # fmt: skip
    assert host.status_code == 421
    origin = httpx.post(f"{http_server.url}/mcp", json=LIST,
                        headers={**headers, "Origin": "http://evil.example"})  # fmt: skip
    assert origin.status_code == 403


# -- Upload links ---------------------------------------------------------------------------


async def test_a_file_through_an_upload_link(owner: Client[Any], fake: FakeBackend) -> None:
    refused = await call_error(owner, "transcribe_media", path="/etc/passwd")
    assert refused.startswith("[invalid]") and "remote" in refused
    out = await link_for(owner, "talk.mp3", language="es", formats=["srt"])
    link = out["upload_url"]
    assert shlex.split(out["curl"][0]) == ["curl", "-T", "talk.mp3", link + "/"]
    assert out["request"]["formats"] == ["json", "srt"] and fake.uploads == 0
    page = httpx.get(link)
    assert page.status_code == 200 and "talk.mp3" in page.text
    assert put(f"{link}/other.mp3", b"x").status_code == 400  # names are bound
    data = fake_audio(4)
    good = put(f"{link}/talk.mp3", data)
    assert good.status_code == 200, good.text
    assert put(f"{link}/talk.mp3", data).status_code == 404  # used up
    assert httpx.get(link).status_code == 404  # so is its page
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    assert status["status"] == "done"
    ref = status["results"]["talk.mp3"]["ref"]
    job = fake.jobs[refs.parse(ref)]
    assert job["sha256"] == hashlib.sha256(data).hexdigest() and job["language"] == "es"
    assert job["formats"] == ["json", "srt"]
    [sent] = fake.submissions
    assert list(sent["fields"]) == ["engine", "word_timestamps", "formats", "language"]


async def test_one_link_for_several_files(owner: Client[Any], fake: FakeBackend) -> None:
    out = await link_for(owner, "a.mp3", "b.wav")
    link = out["upload_url"]
    assert put(f"{link}/a.mp3", fake_audio(1, b"a")).status_code == 200
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    assert status["status"] == "partial" and status["waiting_for"] == ["b.wav"]
    wav = b"RIFF\x00\x00\x00\x00WAVEfmt " + bytes(64)
    assert put(f"{link}/b.wav", wav).status_code == 200
    status = await call(owner, "check_upload", upload_id=out["upload_id"], wait_s=1)
    assert status["status"] == "done" and len(fake.jobs) == 2


@pytest.mark.parametrize("name", ["../a.mp3", "a/b.mp3", "notes.txt", 'a".mp3', ""])
async def test_unsafe_or_unsupported_names_are_refused(owner: Client[Any], name: str) -> None:
    assert (await call_error(owner, "transcribe_media", file_names=[name])).startswith("[invalid]")


async def test_a_link_goes_to_transcribe_url(owner: Client[Any], fake: FakeBackend) -> None:
    for name in ("https://example.com/talk.mp4", "http://example.com/watch"):
        text = await call_error(owner, "transcribe_media", file_names=[name])
        assert text.startswith("[invalid]") and "transcribe_url" in text
    text = await call_error(owner, "transcribe_media", path="https://example.com/talk.mp4")
    assert text.startswith("[invalid]") and "transcribe_url" in text and "file_names" not in text
    assert fake.writes() == []


async def test_requests_are_checked_before_a_link_is_made(
    owner: Client[Any], fake: FakeBackend
) -> None:
    text = await call_error(owner, "transcribe_media", file_names=["a.mp3"], language="xx")
    assert text.startswith("[invalid]")
    text = await call_error(owner, "transcribe_media", file_names=["a.mp3"],
                            options={"beam_size": 99})  # fmt: skip
    assert text.startswith("[invalid]")


async def test_backend_refusals_reach_check_upload(owner: Client[Any], fake: FakeBackend) -> None:
    out = await link_for(owner, "fake.mp3")
    refused = put(f"{out['upload_url']}/fake.mp3", b"plain text, not audio, sorry" * 4)
    assert refused.status_code == 422
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["fake.mp3"]
    assert status["status"] == "failed" and result["code"] == "unsupported_media"
    assert "new link" in status["next_action"]


async def test_a_result_its_model_refuses_keeps_the_ref(
    owner: Client[Any], fake: FakeBackend, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    caplog.set_level(logging.WARNING, logger="mx_transcription_mcp")
    drift(monkeypatch, "replayed")
    out = await link_for(owner, "a.mp3")
    assert put(f"{out['upload_url']}/a.mp3", fake_audio(2)).status_code == 200
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["a.mp3"]
    assert status["status"] == "done" and "replayed" not in result
    assert refs.parse(result["ref"]) in fake.jobs and len(fake.jobs) == 1
    assert left_out(caplog) == {"left out replayed from an upload result: its model refused it"}


async def test_a_refusal_its_model_refuses_is_still_recorded(
    owner: Client[Any], fake: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    drift(monkeypatch, "code")
    out = await link_for(owner, "fake.mp3")
    refused = put(f"{out['upload_url']}/fake.mp3", b"plain text, not audio, sorry" * 4)
    assert refused.status_code == 422
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["fake.mp3"]
    assert status["status"] == "failed" and status["waiting_for"] == []
    assert result["status"] == "failed" and "code" not in result and result["detail"]


async def test_uploads_stop_at_the_backends_limit(owner: Client[Any], fake: FakeBackend) -> None:
    fake.max_bytes = 1000
    out = await link_for(owner, "a.mp3")
    declared = put(f"{out['upload_url']}/a.mp3", fake_audio(8))
    assert declared.status_code == 413  # refused on Content-Length, before the backend
    out = await link_for(owner, "b.mp3")

    def chunks() -> Iterator[bytes]:
        yield fake_audio(1)[:300]
        for _ in range(10):
            yield b"y" * 300

    streamed = httpx.put(f"{out['upload_url']}/b.mp3", content=chunks(), timeout=30)
    assert streamed.status_code == 413  # counted while streaming
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    assert status["results"]["b.mp3"]["category"] == "too_large"
    assert not fake.jobs  # the backend's request was aborted, so nothing was stored


async def test_an_empty_upload_is_refused(owner: Client[Any], fake: FakeBackend) -> None:
    out = await link_for(owner, "a.mp3")
    assert put(f"{out['upload_url']}/a.mp3", b"").status_code == 400
    assert fake.uploads == 0


async def test_an_expired_link_takes_nothing(
    fake: FakeBackend, live_fake: LiveServer, api_key: str, tmp_path: Path
) -> None:
    ref = refs.make(fake.add_job(status="complete"))
    short = {"upload_link_ttl_s": 0.3, "download_link_ttl_s": 0.3}
    with serve_http(live_fake.url, api_key, tmp_path, **short) as server:
        async with server.client("writer") as mcp:
            out = await link_for(mcp, "a.mp3")
            got = await call(mcp, "get_artifact", ref=ref, format="txt")
            time.sleep(0.5)
            assert put(f"{out['upload_url']}/a.mp3", fake_audio()).status_code == 404
            status = await call(mcp, "check_upload", upload_id=out["upload_id"])
            assert httpx.get(got["download_url"]).status_code == 404
    assert status["status"] == "expired" and "new link" in status["next_action"]
    assert fake.uploads == 0


async def test_another_clients_upload_is_invisible(http_server: HttpServer) -> None:
    async with http_server.client("writer") as mcp:
        out = await link_for(mcp, "a.mp3")
    async with http_server.client("owner") as mcp:
        text = await call_error(mcp, "check_upload", upload_id=out["upload_id"])
    assert text.startswith("[not_found]")


async def test_a_lost_reply_is_settled_by_check_upload(
    owner: Client[Any], fake: FakeBackend
) -> None:
    fake.lose_replies = 1
    out = await link_for(owner, "a.mp3")
    lost = put(f"{out['upload_url']}/a.mp3", fake_audio(2))
    assert lost.status_code == 502
    status = await call(owner, "check_upload", upload_id=out["upload_id"])
    result = status["results"]["a.mp3"]
    assert result["status"] == "done" and result["settled"] is True
    assert refs.parse(result["ref"]) in fake.jobs and len(fake.jobs) == 1


async def test_a_large_upload_streams_in_bounded_memory(
    owner: Client[Any], fake: FakeBackend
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
    assert peak < 16 * 1024 * 1024, peak  # the file never sits in memory whole


# -- Download links -------------------------------------------------------------------------


async def test_downloads_through_links(owner: Client[Any], fake: FakeBackend) -> None:
    job = fake.add_job(status="complete", filename="My talk (final).mp3")
    ref = refs.make(job)
    refused = await call_error(owner, "get_artifact", ref=ref, format="srt", save_as="x.srt")
    assert refused.startswith("[invalid]")
    out = await call(owner, "get_artifact", ref=ref, format="srt")
    body = fake.jobs[job]["artifacts"]["srt"][0]
    got = httpx.get(out["download_url"])
    assert got.status_code == 200 and got.content == body
    assert got.headers["content-type"].startswith("application/x-subrip")
    assert "filename*=UTF-8''" in got.headers["content-disposition"]
    assert out["sha256"] == hashlib.sha256(body).hexdigest()
    part = httpx.get(out["download_url"], headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == body[:10]
    assert part.headers["content-range"] == f"bytes 0-9/{len(body)}"
    wrong = out["download_url"].rsplit("/", 1)[0] + "/other.srt"
    assert httpx.get(wrong).status_code == 404


async def test_an_artifact_link_for_unfinished_work_is_refused(
    owner: Client[Any], fake: FakeBackend
) -> None:
    ref = refs.make(fake.add_job(status="running"))
    assert (await call_error(owner, "get_artifact", ref=ref, format="txt")).startswith(
        "[not_ready]"
    )


# -- Admin over HTTP ------------------------------------------------------------------------


async def test_delete_and_configure_with_their_scopes(
    owner: Client[Any], fake: FakeBackend
) -> None:
    ref = refs.make(fake.add_job(status="complete"))
    out = await call(owner, "delete_transcription", ref=ref, confirm_ref=ref)
    assert out["deleted"] == ref and not fake.jobs
    out = await call(owner, "configure_engines", enabled_engines=["faster-whisper"])
    assert fake.enabled == ["faster-whisper"]


# -- Secrets stay out -----------------------------------------------------------------------


async def test_no_secret_in_replies_or_logs(
    http_server: HttpServer, fake: FakeBackend, api_key: str, admin_key: str,
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    caplog.set_level(logging.DEBUG)
    marker = "UNIQUE-TRANSCRIPT-MARKER"
    fake.segment_text = marker + " {i}"
    texts: list[str] = []
    structured: dict[str, Any] = {}
    async with http_server.client("owner") as mcp:
        out = await link_for(mcp, "talk.mp3")
        upload_token = out["upload_url"].rsplit("/", 1)[1]
        put(f"{out['upload_url']}/talk.mp3", fake_audio(2))
        status = await call(mcp, "check_upload", upload_id=out["upload_id"])
        ref = status["results"]["talk.mp3"]["ref"]
        fake.complete(refs.parse(ref))
        for tool, args in [
            ("get_work_status", {"ref": ref}),
            ("get_transcript", {"ref": ref}),
            ("get_artifact", {"ref": ref, "format": "txt"}),
            ("configure_engines", {"default_engine": "faster-whisper"}),
            ("describe_backend", {}),
        ]:
            result = await invoke(mcp, tool, args)
            structured[tool] = result.structured_content
            texts.append(json.dumps(result.structured_content))
            texts.extend(getattr(block, "text", "") for block in result.content)
        texts.append(await call_error(mcp, "get_work_status", ref="bad"))
    download_token = structured["get_artifact"]["download_url"].split("/")[-2]
    everything = "\n".join(texts)
    for secret in (api_key, admin_key, *http_server.tokens.values()):
        assert secret not in everything
    # The test's own MCP client and its httpx calls to the server log what they send; the
    # server's records are the ones under test.
    server_records = [
        r for r in caplog.records
        if not r.name.startswith("mcp.client")
        and not (r.name.startswith(("httpx", "httpcore")) and http_server.url in r.getMessage())
    ]  # fmt: skip
    logs = "\n".join(r.getMessage() for r in server_records)
    for secret in (api_key, admin_key, upload_token, download_token, *http_server.tokens.values()):
        assert secret not in logs
    assert marker not in logs and "talk.mp3" not in logs


async def test_every_tool_over_http(owner: Client[Any], fake: FakeBackend) -> None:
    """Each of the ten tools answers over Streamable HTTP with a reply and a next action."""
    listed = {t.name for t in await owner.list_tools()}
    assert listed == (DISCOVERY_TOOLS if discovery_mode() == "dynamic" else set(TOOL_SCOPES))
    seen: dict[str, dict[str, Any]] = {}
    seen["describe_backend"] = await call(owner, "describe_backend")
    seen["transcribe_url"] = await call(owner, "transcribe_url", url="https://example.org/talk.mp3")
    link = await link_for(owner, "talk.mp3", language="en", word_timestamps=True)
    seen["transcribe_media"] = link
    assert put(f"{link['upload_url']}/talk.mp3", fake_audio(2)).status_code == 200
    seen["check_upload"] = await call(owner, "check_upload", upload_id=link["upload_id"])
    ref = seen["check_upload"]["results"]["talk.mp3"]["ref"]
    fake.complete(refs.parse(ref))
    seen["get_work_status"] = await call(owner, "get_work_status", ref=ref, wait_s=1)
    seen["list_transcriptions"] = await call(owner, "list_transcriptions")
    seen["get_transcript"] = await call(owner, "get_transcript", ref=ref, include_words=True)
    seen["get_artifact"] = await call(owner, "get_artifact", ref=ref, format="json")
    queued = refs.make(fake.add_job())
    seen["cancel_transcription"] = await call(owner, "cancel_transcription", ref=queued)
    seen["delete_transcription"] = await call(
        owner, "delete_transcription", ref=queued, confirm_ref=queued
    )
    seen["configure_engines"] = await call(owner, "configure_engines",
                                           default_engine="faster-whisper")  # fmt: skip
    assert set(seen) == set(TOOL_SCOPES)
    for tool, out in seen.items():
        assert out["message"] and out["next_action"], tool
    assert seen["get_transcript"]["segments"][0]["words"]
    assert seen["cancel_transcription"]["status"] == "cancelled"
