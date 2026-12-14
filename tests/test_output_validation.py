"""The kit's output validator, observed through this server's own app.

A typed tool whose reply breaks its own schema comes back as an error result with
`error.code == "output_validation_failed"` and the rejected reply under
`error.details.structured_content`, in both discovery modes, in process and over a stdio
subprocess. Clients and the contract docs rely on that key (see the plan's notes, D6). That holds
for a reply of the wrong type and for one carrying another branch's key, which only the schema's
branch clauses catch (notes.md#d4).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from .broken_tool_server import (
    BROKEN,
    BROKEN_TOOL,
    RUNS,
    WRONG_BRANCH,
    WRONG_BRANCH_TOOL,
    BrokenToolService,
)
from .conftest import Discovery, LiveServer, asgi_service_for, mcp_client_for, server_env
from .fake_backend.app import FakeBackend
from .test_guards import StdioSession

MODES: list[Discovery] = ["eager", "dynamic"]
REJECTED = {BROKEN_TOOL: BROKEN, WRONG_BRANCH_TOOL: WRONG_BRANCH}  # tool: the reply it returns


def request(mode: Discovery, tool: str) -> dict[str, Any]:
    """`tools/call` params for a broken tool: direct in eager mode, proxied in dynamic mode."""
    if mode == "dynamic":
        return {"name": "call_tool", "arguments": {"name": tool, "arguments": {}}}
    return {"name": tool, "arguments": {}}


def assert_rejected(result: dict[str, Any], tool: str) -> None:
    """A raw `tools/call` result: the validator's error, keeping the rejected reply."""
    assert result["isError"] is True, result
    error = result["structuredContent"]["error"]
    assert error["code"] == "output_validation_failed"
    assert tool in error["message"]
    assert result["content"] == [{"type": "text", "text": error["message"]}]
    assert error["details"] == {"structured_content": REJECTED[tool]}


@pytest.mark.parametrize("tool", list(REJECTED))
async def test_in_process(fake: FakeBackend, tmp_path: Path, roots: Path, tool: str) -> None:
    """Both modes give the same result, and the tool ran once each time: the error comes after
    the tool's side effects, so a client must not retry blindly."""
    results: dict[str, dict[str, Any]] = {}
    for mode in MODES:
        service = asgi_service_for(fake, tmp_path, BrokenToolService, tool_discovery=mode)
        runs = len(RUNS)
        async with mcp_client_for(service) as mcp:
            params = request(mode, tool)
            result = await mcp.call_tool_mcp(params["name"], params["arguments"])
        assert RUNS[runs:] == [tool], mode
        results[mode] = result.model_dump(by_alias=True, exclude_none=True)
        assert_rejected(results[mode], tool)
    assert results["eager"] == results["dynamic"]


@pytest.mark.parametrize("tool", list(REJECTED))
@pytest.mark.parametrize("mode", MODES)
def test_over_stdio(fake: FakeBackend, live_fake: LiveServer, mode: Discovery, tool: str) -> None:
    env = server_env(live_fake.url, fake.api_key, discovery=mode)
    session = StdioSession(env, module="tests.broken_tool_server")
    try:
        session.initialize()
        result = session.request("tools/call", request(mode, tool))
    finally:
        session.close()
    assert_rejected(result, tool)
