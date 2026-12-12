"""MCP tool: delete_transcription, registered only when the operator enables delete tools."""

from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...replies import DeleteTranscriptionReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext
from ...tasks.admin import delete_transcription as delete


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    if not context.config.mxt.enable_delete_tools:
        return

    @context.tool(
        mcp,
        output=DeleteTranscriptionReply,
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def delete_transcription(
        ref: Annotated[str, Field(description="The transcription to delete: transcription:<id>")],
        confirm_ref: Annotated[
            str, Field(description="The same ref again, after the user agreed to delete it")
        ],
    ) -> ToolResult:
        """
        Destructive: delete a finished transcription and all of its files, after the user agreed

        confirm_ref must repeat the ref exactly. The backend refuses to delete a running job:
        cancel it first. Every client of the backend loses it; this can't be undone.
        """
        with tool_errors(
            "delete_transcription", unknown_outcome_check=f"get_work_status(ref={ref!r})"
        ) as call:
            async with context.backend.session() as api:
                result = await delete(api, ref, confirm_ref)
            lines = [f"Deleted {result['deleted']}."]
            call.result = reply(DeleteTranscriptionReply, lines, result, "Nothing more to do.")
        return tool_result(call)
