"""MCP tool: list_transcriptions."""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...replies import ListTranscriptionsReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext
from ...tasks.status import LIST_MAX
from ...tasks.status import list_transcriptions as listing

LINK_MAX = 80  # how long a link shown in a list line gets before it's cut with …


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=ListTranscriptionsReply,
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=False
        ),
    )
    async def list_transcriptions(
        status: Annotated[
            Literal["queued", "running", "complete", "failed", "cancelled"] | None,
            Field(description="Only transcriptions with this status"),
        ] = None,
        limit: Annotated[
            int, Field(ge=1, le=LIST_MAX, description=f"How many to list (1-{LIST_MAX})")
        ] = 20,
        offset: Annotated[int, Field(ge=0, description="How many newer ones to skip")] = 0,
    ) -> ToolResult:
        """
        List recent transcriptions, newest first, with their refs and status

        Use it to find a ref from an earlier session, or to settle what happened after an
        unclear outcome. Every client of this server sees the same transcriptions.
        """
        with tool_errors("list_transcriptions") as call:
            async with context.backend.session() as api:
                result = await listing(api, limit=limit, offset=offset, status=status)
            lines = [f"{len(result['items'])} of {result['total']} transcription(s)."]
            for item in result["items"]:
                source = item["source"]
                name = source["filename"]
                if name is None:
                    link = source.get("url") or "?"
                    name = link if len(link) <= LINK_MAX else link[: LINK_MAX - 1] + "…"
                lines.append(f"{item['ref']}: {item['status']} ({name})")
            if result["next_offset"] is not None:
                next_action = f"Call list_transcriptions(offset={result['next_offset']}) for more."
            else:
                next_action = (
                    "Follow one with get_work_status(ref) or read it with get_transcript(ref)."
                )
            call.result = reply(ListTranscriptionsReply, lines, result, next_action)
        return tool_result(call)
