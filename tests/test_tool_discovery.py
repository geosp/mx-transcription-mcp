"""Dynamic tool discovery: the shipped mcp-service-kit default.

The suite runs in the `--tool-discovery` mode (see conftest); these pin what a client sees in
dynamic mode, and that eager mode still advertises the catalog. That a search entry equals the
eager entry, and a proxied call the direct one, is checked on every transport in
`test_tool_contracts.py`.
Adapted from mx-tts-mcp `tests/test_tool_discovery.py` (fa2fd6c).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.tools import Tool

from mx_transcription_mcp.auth import TOOL_SCOPES
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService

from .conftest import DISCOVERY_TOOLS, asgi_service_for, mcp_client_for
from .fake_backend.app import FakeBackend


def dynamic_service(fake: FakeBackend, tmp_path: Path) -> MxtMCPService:
    return asgi_service_for(fake, tmp_path, tool_discovery="dynamic")


@pytest.fixture
async def dynamic_client(
    fake: FakeBackend, tmp_path: Path, roots: Path
) -> AsyncIterator[Client[Any]]:
    async with mcp_client_for(dynamic_service(fake, tmp_path)) as mcp:
        yield mcp


def found_names(result: Any) -> list[str]:
    data = result.structured_content
    items = data.get("result", []) if isinstance(data, dict) else json.loads(result.content[0].text)
    return [tool["name"] for tool in items]


async def test_the_dynamic_client_sees_only_the_discovery_interface(
    dynamic_client: Client[Any],
) -> None:
    assert {t.name for t in await dynamic_client.list_tools()} == DISCOVERY_TOOLS


async def test_initialize_carries_short_guidance_not_the_details(
    dynamic_client: Client[Any],
) -> None:
    guidance = dynamic_client.instructions or ""
    assert "get_instructions" in guidance and "search_tools" in guidance
    assert "next_cursor" in guidance and "same job" in guidance  # rules that always apply
    assert "check_upload" not in guidance  # the detail stays behind get_instructions


async def test_get_instructions_returns_the_detailed_rules(dynamic_client: Client[Any]) -> None:
    result = await dynamic_client.call_tool("get_instructions", {})
    text = "".join(c.text for c in result.content if hasattr(c, "text"))
    assert "describe_backend" in text and "file roots" in text


@pytest.mark.parametrize(
    ("query", "tool"),
    [
        ("transcribe audio file", "transcribe_media"),
        ("transcribe a video link", "transcribe_url"),
        ("read transcript text", "get_transcript"),
        ("download subtitles srt", "get_artifact"),
        ("job status wait", "get_work_status"),
        ("engines languages capabilities", "describe_backend"),
    ],
)
async def test_search_finds_hidden_tools(
    dynamic_client: Client[Any], query: str, tool: str
) -> None:
    result = await dynamic_client.call_tool("search_tools", {"query": query})
    assert tool in found_names(result)


async def test_a_video_link_search_returns_transcribe_url_first(
    dynamic_client: Client[Any],
) -> None:
    result = await dynamic_client.call_tool("search_tools", {"query": "transcribe a video link"})
    assert found_names(result)[0] == "transcribe_url"


async def test_the_instructions_send_links_to_transcribe_url(
    dynamic_client: Client[Any],
) -> None:
    assert "transcribe a video link" in (dynamic_client.instructions or "")
    result = await dynamic_client.call_tool("get_instructions", {})
    text = "".join(c.text for c in result.content if hasattr(c, "text"))
    assert "transcribe_url" in text


async def test_eager_mode_still_advertises_the_catalog(
    fake: FakeBackend, tmp_path: Path, roots: Path
) -> None:
    async with mcp_client_for(asgi_service_for(fake, tmp_path, tool_discovery="eager")) as mcp:
        assert "describe_backend" in {t.name for t in await mcp.list_tools()}
        assert "file roots" in (mcp.instructions or "")
        assert "transcribe_url" in (mcp.instructions or "")


async def test_a_reserved_tool_name_refuses_start_up(
    fake: FakeBackend, tmp_path: Path, roots: Path
) -> None:
    service = dynamic_service(fake, tmp_path)
    app = MxtMCPServer(service.config.server, service).create_mcp_app()
    app.add_tool(Tool.from_function(lambda: "shadow", name="call_tool"))
    with pytest.raises(Exception, match="reserves the tool name"):
        async with Client(app):
            pass


def test_no_service_tool_shadows_the_discovery_interface() -> None:
    assert not set(TOOL_SCOPES) & DISCOVERY_TOOLS
