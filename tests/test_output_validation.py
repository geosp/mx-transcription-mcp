"""The kit's output validator, observed through this server's own app.

A typed tool whose reply breaks its own schema comes back as an error result with
`error.code == "output_validation_failed"` and the rejected reply under
`error.details.structured_content`, in both discovery modes, in process and over a stdio
subprocess. Clients and the contract docs rely on that key (see the plan's notes, D6).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import mcp_types
import pytest

from .broken_tool_server import BROKEN, BROKEN_TOOL, BrokenToolService
from .conftest import Discovery, LiveServer, asgi_service_for, clean_env, mcp_client_for
from .fake_backend.app import FakeBackend
from .test_guards import StdioSession

MODES: list[Discovery] = ["eager", "dynamic"]


def request(mode: Discovery) -> dict[str, Any]:
    """`tools/call` params for the broken tool: direct in eager mode, proxied in dynamic mode."""
    if mode == "dynamic":
        return {"name": "call_tool", "arguments": {"name": BROKEN_TOOL, "arguments": {}}}
    return {"name": BROKEN_TOOL, "arguments": {}}


def assert_rejected(result: dict[str, Any]) -> None:
    """A raw `tools/call` result: the validator's error, keeping the rejected reply."""
    assert result["isError"] is True, result
    error = result["structuredContent"]["error"]
    assert error["code"] == "output_validation_failed"
    assert BROKEN_TOOL in error["message"]
    assert error["details"] == {"structured_content": BROKEN}


@pytest.mark.parametrize("mode", MODES)
async def test_in_process(fake: FakeBackend, tmp_path: Path, roots: Path, mode: Discovery) -> None:
    service = asgi_service_for(fake, tmp_path, BrokenToolService, tool_discovery=mode)
    async with mcp_client_for(service) as mcp:
        params = request(mode)
        result = await mcp.call_tool_mcp(params["name"], params["arguments"])
    assert_rejected(result.model_dump(by_alias=True, exclude_none=True))


@pytest.mark.parametrize("mode", MODES)
def test_over_stdio(fake: FakeBackend, live_fake: LiveServer, mode: Discovery) -> None:
    session = StdioSession(clean_env() | {
        "MX_TRANSCRIPTION_MCP_BACKEND_URL": live_fake.url,
        "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY": fake.api_key,
        "MCP_TOOL_DISCOVERY": mode,
    }, module="tests.broken_tool_server")  # fmt: skip
    try:
        session.request("initialize", {
            "protocolVersion": mcp_types.LATEST_PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "stdio-test", "version": "0"},
        })  # fmt: skip
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        result = session.request("tools/call", request(mode))
    finally:
        session.close()
    assert_rejected(result)
