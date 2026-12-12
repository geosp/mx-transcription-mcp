"""A test-only server: this server's own app plus one typed tool whose reply breaks its schema.

It starts as the real server does (`create_main_with_modes` over `MxtMCPServer`, whose
`create_mcp_app()` adds the kit's output validator after the service's tools), so the validator
sits where it will for this server's typed tools. The tool itself is minimal: a plain function
with an explicit `output_schema`, added without a scope check; tools shaped like the real ones
(`ToolResult` handlers registered through the service context) come with the typed replies.
Run it as `python -m tests.broken_tool_server --mode stdio` for the stdio probe.
"""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.tools import Tool
from mcp_service_kit import create_main_with_modes

from mx_transcription_mcp.config import AppConfig
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService

BROKEN_TOOL = "broken_reply"
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"count": {"type": "integer"}},
    "required": ["count"],
}
BROKEN: dict[str, Any] = {"count": "three"}  # a string where the schema wants an integer
RUNS: list[str] = []  # one entry per run of the tool, in this process


def broken_reply() -> dict[str, Any]:
    """Return a reply that breaks this tool's own output schema."""
    RUNS.append(BROKEN_TOOL)
    return dict(BROKEN)


class BrokenToolService(MxtMCPService):
    def register_mcp_tools(self, mcp: FastMCP) -> None:
        super().register_mcp_tools(mcp)
        mcp.add_tool(Tool.from_function(broken_reply, name=BROKEN_TOOL, output_schema=SCHEMA))


main = create_main_with_modes(
    MxtMCPServer, BrokenToolService, AppConfig, "broken-tool-server", "test-only server"
)

if __name__ == "__main__":
    main()
