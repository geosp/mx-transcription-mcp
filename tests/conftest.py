"""Shared fixtures: the fake backend (in process or under uvicorn) and an MCP client on the server.

Secrets are generated per test run, so no literal key is committed.
Adapted from mx-tts-mcp `tests/conftest.py` (fa2fd6c).
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import threading
import time
import weakref
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import ToolError
from pydantic import SecretStr

from mx_transcription_mcp.auth import TOOL_SCOPES
from mx_transcription_mcp.backend.client import BackendClient
from mx_transcription_mcp.config import AppConfig, MxtMcpConfig, ServerConfig
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService

from .fake_backend.app import FakeBackend

ASGI_BASE = "http://fake-backend.test"
Discovery = Literal["dynamic", "eager"]
# The kit's own tools in dynamic mode: call() and call_error() never route these through call_tool.
DISCOVERY_TOOLS = frozenset({"search_tools", "call_tool", "get_instructions"})
_discovery: Discovery = "eager"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--tool-discovery", choices=("eager", "dynamic"), default="eager",
        help="The discovery mode of every server a test doesn't pin to a mode (default: eager).",
    )  # fmt: skip


def pytest_report_header(config: pytest.Config) -> str:
    return f"tool discovery: {config.getoption('--tool-discovery')}"


def pytest_configure(config: pytest.Config) -> None:
    global _discovery
    _discovery = config.getoption("--tool-discovery")


def discovery_mode() -> Discovery:
    """The `--tool-discovery` mode: the default of every server config the tests build."""
    return _discovery


def assert_serves(mode: Discovery, listed: set[str]) -> None:
    """A server's `tools/list` matches `mode`: only the kit's search interface, or the catalog.

    Each harness's smoke test calls this with `discovery_mode()`; CI runs the suite in both modes,
    so a harness that ignores the option fails one of the two runs.
    """
    if mode == "dynamic":
        assert listed == DISCOVERY_TOOLS, listed
    else:
        assert "describe_backend" in listed and not listed & DISCOVERY_TOOLS, listed


def clean_env() -> dict[str, str]:
    """This process's environment without the server's settings, for a server subprocess."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("MCP_", "MX_TRANSCRIPTION"))}


def all_tools_env(admin_key: str) -> dict[str, str]:
    """The environment that turns on the admin and delete tools of a server subprocess, as
    `test_http.all_tools` does for one in process."""
    return {
        "MX_TRANSCRIPTION_MCP_ENABLE_ADMIN_TOOLS": "true",
        "MX_TRANSCRIPTION_MCP_ENABLE_DELETE_TOOLS": "true",
        "MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY": admin_key,
    }


def server_env(
    backend_url: str,
    api_key: str | None = None,
    discovery: Discovery | Literal["shipped"] | None = None,
) -> dict[str, str]:
    """The environment for a server subprocess on the backend at `backend_url`.

    `MCP_TOOL_DISCOVERY` is the `--tool-discovery` mode unless `discovery` pins one; "shipped"
    leaves it unset to check the shipped default. (The server loads a repo-root `.env`, so one
    that sets the variable still applies then.)
    """
    env = clean_env() | {"MX_TRANSCRIPTION_MCP_BACKEND_URL": backend_url}
    if api_key is not None:
        env["MX_TRANSCRIPTION_MCP_BACKEND_API_KEY"] = api_key
    if discovery != "shipped":
        env["MCP_TOOL_DISCOVERY"] = discovery or discovery_mode()
    return env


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
    tool_discovery: Discovery | None = None,
    transport: Literal["stdio", "http"] = "stdio",
    **mxt: Any,
) -> AppConfig:
    """A server config; its discovery mode is `--tool-discovery` unless the test pins one."""
    mxt.setdefault("file_roots", [tmp_path / "inputs"])
    mxt.setdefault("output_dir", tmp_path / "out")
    return AppConfig(
        server=ServerConfig(transport=transport, tool_discovery=tool_discovery or discovery_mode()),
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


def older_backend(fake: FakeBackend) -> Callable[[], httpx.AsyncBaseTransport]:
    """A transport over `fake.app` that hides `url_ingestion` from capabilities replies.

    It stands in for a backend before mx-transcription `c173370`: the fake's own recorded reply
    still matches the pin, but the bytes on the wire carry no `url_ingestion`.
    """

    async def app(scope: Any, receive: Any, send: Any) -> None:
        if (
            scope["type"] == "http"
            and scope["path"] == "/api/v1/capabilities"
            and scope["method"] == "GET"
        ):
            captured: dict[str, Any] = {"status": 0, "headers": [], "body": bytearray()}

            async def rewrite(message: Any) -> None:
                kind = message["type"]
                if kind == "http.response.start":
                    captured["status"] = message["status"]
                    captured["headers"] = list(message.get("headers", []))
                    return
                if kind == "http.response.body":
                    captured["body"].extend(message.get("body", b""))
                    if message.get("more_body"):
                        return
                    data = json.loads(bytes(captured["body"]))
                    data.pop("url_ingestion", None)
                    payload = json.dumps(data).encode()
                    headers = [
                        (k, v) for k, v in captured["headers"] if k.lower() != b"content-length"
                    ]
                    headers.append((b"content-length", str(len(payload)).encode()))
                    await send(
                        {
                            "type": "http.response.start",
                            "status": captured["status"],
                            "headers": headers,
                        }  # fmt: skip
                    )
                    await send({"type": "http.response.body", "body": payload})
                    return
                await send(message)

            await fake.app(scope, receive, rewrite)
        else:
            await fake.app(scope, receive, send)

    return lambda: httpx.ASGITransport(app=app)


@pytest.fixture
async def api(fake: FakeBackend) -> AsyncIterator[BackendClient]:
    async with asgi_api_for(fake) as client:
        yield client


@pytest.fixture
def live_fake(fake: FakeBackend) -> Iterator[LiveServer]:
    with LiveServer(fake.app) as server:
        yield server


def asgi_service_for(
    fake: FakeBackend,
    tmp_path: Path,
    service_class: type[MxtMCPService] = MxtMCPService,
    **mxt: Any,
) -> MxtMCPService:
    """A service talking to `fake` in process: plain request and reply only."""
    config = make_config(ASGI_BASE, fake.api_key, tmp_path, **mxt)
    return service_class(config, transport_factory=lambda: httpx.ASGITransport(app=fake.app))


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


_proxies: weakref.WeakKeyDictionary[Client[Any], bool] = weakref.WeakKeyDictionary()


async def proxies(client: Client[Any]) -> bool:
    """Whether the connected server serves its tools through `call_tool` (dynamic discovery).

    Asks the server, not the option, so a test pinned to a mode routes correctly in either run.
    """
    if client not in _proxies:
        _proxies[client] = "call_tool" in {t.name for t in await client.list_tools()}
    return _proxies[client]


async def invoke(
    client: Client[Any], tool: str, args: dict[str, Any], **options: Any
) -> CallToolResult:
    """Call a service tool the way the connected server serves it: directly in eager mode, through
    the kit's `call_tool` in dynamic mode. The kit's own tools are always called directly.

    `options` go to `Client.call_tool` (`progress_handler`, `raise_on_error`, ...). Tests call
    service tools through this, not `client.call_tool`, so the dynamic run takes the proxy path.
    """
    if tool not in DISCOVERY_TOOLS and await proxies(client):
        return await client.call_tool("call_tool", {"name": tool, "arguments": args}, **options)
    return await client.call_tool(tool, args, **options)


def search_hits(structured: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The tool entries in a `search_tools` result's structured content."""
    hits: list[dict[str, Any]] = (structured or {}).get("result", [])
    return hits


def search_hit(structured: dict[str, Any] | None, name: str) -> dict[str, Any]:
    """The entry `search_tools` returns for a tool's exact name: its first hit, which must be
    that tool (plan R5)."""
    hits = search_hits(structured)
    assert hits and hits[0]["name"] == name, [hit["name"] for hit in hits]
    return hits[0]


async def visible_tools(client: Client[Any]) -> dict[str, dict[str, Any]]:
    """The service tools a client can find, by name, as raw entries: listed in eager mode; in
    dynamic mode, every hit `search_tools` returns for any tool's exact name."""
    if await proxies(client):
        found: dict[str, dict[str, Any]] = {}
        for name in TOOL_SCOPES:
            result = await client.call_tool("search_tools", {"query": name})
            found |= {hit["name"]: hit for hit in search_hits(result.structured_content)}
        return found
    listed = (await client.list_tools_mcp()).model_dump(by_alias=True, mode="json")
    return {t["name"]: t for t in listed["tools"] if t["name"] not in DISCOVERY_TOOLS}


async def call(client: Client[Any], tool: str, **args: Any) -> dict[str, Any]:
    """Call a tool that must succeed; return its structured content."""
    result = await invoke(client, tool, args)
    assert result.structured_content is not None, result
    return result.structured_content


async def call_error(client: Client[Any], tool: str, **args: Any) -> str:
    """Call a tool that must fail; return the error text."""
    with pytest.raises(ToolError) as info:
        await invoke(client, tool, args)
    return str(info.value)


@pytest.fixture
async def client(asgi_service: MxtMCPService) -> AsyncIterator[Client[Any]]:
    async with mcp_client_for(asgi_service) as mcp:
        yield mcp


@pytest.fixture
async def admin_client(
    fake: FakeBackend, tmp_path: Path, roots: Path, admin_key: str
) -> AsyncIterator[Client[Any]]:
    """A stdio-transport client with the admin and delete tools on."""
    service = asgi_service_for(
        fake, tmp_path, enable_admin_tools=True, enable_delete_tools=True,
        backend_admin_key=SecretStr(admin_key),
    )  # fmt: skip
    async with mcp_client_for(service) as mcp:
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
