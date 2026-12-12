"""A test-only server: this server's own app plus one typed tool whose reply breaks its schema.

It is built exactly as the real server is (`create_main_with_modes` over `MxtMCPServer`, whose
`create_mcp_app()` adds the kit's output validator after the service's tools), so the validator
wraps the broken tool as it will wrap every typed tool. Run it as
`python -m tests.broken_tool_server --mode stdio` for the stdio probe.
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


def broken_reply() -> dict[str, Any]:
    """Return a reply that breaks this tool's own output schema."""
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
