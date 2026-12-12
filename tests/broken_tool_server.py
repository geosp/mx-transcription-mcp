"""A test-only server: this server's own app plus two typed tools whose replies break their
schemas.

It starts as the real server does (`create_main_with_modes` over `MxtMCPServer`, whose
`create_mcp_app()` adds the kit's output validator after the service's tools), so the validator
sits where it does for this server's tools.

- `broken_reply` is minimal: a plain function with an explicit `output_schema`.
- `wrong_branch_reply` is shaped like the real tools: a `ToolResult` handler built with
  `results.reply()` through its reply model, advertising `replies.output_schema()` of
  `get_transcript`'s model. Its reply is a text piece that also carries a segments key: the flat
  model accepts it, only the schema's branch clause refuses it (notes.md#d4).

Both are added without a scope check (the service context's scope table lists only the real
tools). Run it as `python -m tests.broken_tool_server --mode stdio` for the stdio probe.
"""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.tools import Tool, ToolResult
from mcp_service_kit import create_main_with_modes

from mx_transcription_mcp.config import AppConfig
from mx_transcription_mcp.replies import GetTranscriptReply, output_schema
from mx_transcription_mcp.results import reply
from mx_transcription_mcp.server import MxtMCPServer
from mx_transcription_mcp.service import MxtMCPService

BROKEN_TOOL = "broken_reply"
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"count": {"type": "integer"}},
    "required": ["count"],
}
BROKEN: dict[str, Any] = {"count": "three"}  # a string where the schema wants an integer
RUNS: list[str] = []  # one entry per run of a tool, in this process

WRONG_BRANCH_TOOL = "wrong_branch_reply"
WRONG_BRANCH_LINES = ["2 characters of text (0-4.5 s) are in `text`."]
WRONG_BRANCH_NEXT = "That is the end."
WRONG_BRANCH_FIELDS: dict[str, Any] = {
    "summary": {
        "ref": "transcription:" + "0" * 32,
        "source": {"filename": "talk.mp3", "duration_seconds": 60, "has_video": False},
    },
    "mode": "text", "total_segments": 1, "chars": 2, "max_chars": 6000, "text": "hi",
    "char_start": 0, "char_end": 2, "start_seconds": 0, "end_seconds": 4.5,
    "segments": [],  # a segments-mode key in a text piece
}  # fmt: skip
WRONG_BRANCH: dict[str, Any] = {
    **WRONG_BRANCH_FIELDS,
    "message": "\n".join([*WRONG_BRANCH_LINES, f"Next action: {WRONG_BRANCH_NEXT}"]),
    "next_action": WRONG_BRANCH_NEXT,
}


def broken_reply() -> dict[str, Any]:
    """Return a reply that breaks this tool's own output schema."""
    RUNS.append(BROKEN_TOOL)
    return dict(BROKEN)


async def wrong_branch_reply() -> ToolResult:
    """Return a text piece of a transcript that also carries a segments-mode key."""
    RUNS.append(WRONG_BRANCH_TOOL)
    return reply(GetTranscriptReply, WRONG_BRANCH_LINES, WRONG_BRANCH_FIELDS, WRONG_BRANCH_NEXT)


class BrokenToolService(MxtMCPService):
    def register_mcp_tools(self, mcp: FastMCP) -> None:
        super().register_mcp_tools(mcp)
        mcp.add_tool(Tool.from_function(broken_reply, name=BROKEN_TOOL, output_schema=SCHEMA))
        mcp.tool(name=WRONG_BRANCH_TOOL, output_schema=output_schema(GetTranscriptReply))(
            wrong_branch_reply
        )


main = create_main_with_modes(
    MxtMCPServer, BrokenToolService, AppConfig, "broken-tool-server", "test-only server"
)

if __name__ == "__main__":
    main()
