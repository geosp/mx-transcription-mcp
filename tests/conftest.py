"""Shared fixtures: the fake backend (in process or under uvicorn) and an MCP client on the server.

Secrets are generated per test run, so no literal key is committed.
Adapted from mx-tts-mcp `tests/conftest.py` (fa2fd6c).
"""

from __future__ import annotations

import secrets
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import SecretStr

from mx_transcription_mcp.backend.client import BackendClient
from mx_transcription_mcp.config import AppConfig, MxtMcpConfig, ServerConfig
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService

from .fake_backend.app import FakeBackend

ASGI_BASE = "http://fake-backend.test"


@pytest.fixture
def api_key() -> str:
    return secrets.token_hex(16)


@pytest.fixture
def admin_key() -> str:
    return secrets.token_hex(16)


@pytest.fixture
def fake(api_key: str, admin_key: str) -> Iterator[FakeBackend]:
    backend = FakeBackend(api_key=api_key, admin_key=admin_key)
    yield backend
    # Contract check over every test: each JSON reply the fake made matches the pin.
    from .contract_helpers import validate_reply

    for reply in backend.replies:
        validate_reply(reply.method, reply.route, reply.status, reply.body)


@pytest.fixture
def roots(tmp_path: Path) -> Path:
    folder = tmp_path / "inputs"
    folder.mkdir()
    return folder


def make_config(
    base_url: str,
    api_key: str,
    tmp_path: Path,
    tool_discovery: Literal["dynamic", "eager"] = "eager",
    transport: Literal["stdio", "http"] = "stdio",
    **mxt: Any,
) -> AppConfig:
    mxt.setdefault("file_roots", [tmp_path / "inputs"])
    mxt.setdefault("output_dir", tmp_path / "out")
    return AppConfig(
        # Catalog tests read the advertised list, so they run eager mode;
        # tests/test_tool_discovery.py covers the dynamic default separately.
        server=ServerConfig(transport=transport, tool_discovery=tool_discovery),
        mxt=MxtMcpConfig(backend_url=base_url, backend_api_key=SecretStr(api_key), **mxt),
    )


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port: int = sock.getsockname()[1]
    sock.close()
    return port


class LiveServer:
    """A uvicorn server in a thread, for anything that streams (SSE, uploads, downloads)."""

    def __init__(self, app: Any, port: int | None = None) -> None:
        self.port = port or free_port()
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> LiveServer:
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("uvicorn did not start")
            time.sleep(0.02)
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)


def asgi_api_for(fake: FakeBackend, **kwargs: Any) -> BackendClient:
    """A backend client on `fake` in process: plain request and reply, no waiting."""
    return BackendClient(
        ASGI_BASE, fake.api_key, transport=httpx.ASGITransport(app=fake.app), **kwargs
    )


@pytest.fixture
async def api(fake: FakeBackend) -> AsyncIterator[BackendClient]:
    async with asgi_api_for(fake) as client:
        yield client


@pytest.fixture
def live_fake(fake: FakeBackend) -> Iterator[LiveServer]:
    with LiveServer(fake.app) as server:
        yield server


def asgi_service_for(fake: FakeBackend, tmp_path: Path, **mxt: Any) -> MxtMCPService:
    """A service talking to `fake` in process: plain request and reply only."""
    config = make_config(ASGI_BASE, fake.api_key, tmp_path, **mxt)
    return MxtMCPService(config, transport_factory=lambda: httpx.ASGITransport(app=fake.app))


@pytest.fixture
def asgi_service(fake: FakeBackend, tmp_path: Path, roots: Path) -> MxtMCPService:
    return asgi_service_for(fake, tmp_path)


@pytest.fixture
def live_service(live_fake: LiveServer, api_key: str, tmp_path: Path, roots: Path) -> MxtMCPService:
    """A service talking to the fake over a real socket: streaming works."""
    return MxtMCPService(make_config(live_fake.url, api_key, tmp_path))


def mcp_client_for(service: MxtMCPService, **client_kwargs: Any) -> Client[Any]:
    server = MxtMCPServer(service.config.server, service)
    return Client(server.create_mcp_app(), **client_kwargs)


async def call(client: Client[Any], tool: str, **args: Any) -> dict[str, Any]:
    """Call a tool that must succeed; return its structured content."""
    result = await client.call_tool(tool, args)
    assert result.structured_content is not None, result
    return result.structured_content


async def call_error(client: Client[Any], tool: str, **args: Any) -> str:
    """Call a tool that must fail; return the error text."""
    with pytest.raises(ToolError) as info:
        await client.call_tool(tool, args)
    return str(info.value)


@pytest.fixture
async def client(asgi_service: MxtMCPService) -> AsyncIterator[Client[Any]]:
    async with mcp_client_for(asgi_service) as mcp:
        yield mcp


@pytest.fixture
async def live_client(live_service: MxtMCPService) -> AsyncIterator[Client[Any]]:
    async with mcp_client_for(live_service) as mcp:
        yield mcp


@pytest.fixture
def write_file(roots: Path) -> Callable[[str, bytes], Path]:
    def write(name: str, data: bytes) -> Path:
        path = roots / name
        path.write_bytes(data)
        return path

    return write
