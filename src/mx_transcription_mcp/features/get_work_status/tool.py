"""MCP tool: get_work_status."""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...backend.models import TranscriptionJob
from ...replies import GetWorkStatusReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext, WaitSeconds
from ...tasks.status import work_status


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=GetWorkStatusReply,
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    async def get_work_status(
        ref: Annotated[str, Field(description="A transcription ref: transcription:<job id>")],
        ctx: Context,
        wait_s: WaitSeconds = 0,
    ) -> ToolResult:
        """
        Report a transcription's status, stage and progress, waiting up to 60 s for it to finish

        Works with refs from this or any earlier session: the backend holds the state. Follows
        the job's event stream (falling back to polling) and reports progress while waiting;
        returns within about wait_s + 1 s with waited_out=true if it is still running. A
        failed job comes with its error code and what to do about it.
        """

        async def on_update(job: TranscriptionJob) -> None:
            await ctx.report_progress(job.progress, 1.0, f"{job.status}: {job.stage}")

        with tool_errors("get_work_status") as call:
            async with context.backend.session() as api:
                fields = await work_status(api, ref, wait_s=wait_s, on_update=on_update)
            next_action = fields.pop("next_action")
            line = f"{fields['ref']}: {fields['status']}"
            if "stage" in fields and fields["status"] in ("queued", "running"):
                line += f" ({fields['stage']}, {fields['progress']:.0%})"
            if fields.get("error"):
                line += f". Error {fields['error']['code']}: {fields['error']['message']}"
            if fields.get("result"):
                result = fields["result"]
                line += (
                    f". Language {result.get('language')}, {result.get('segment_count')} segments, "
                    f"{result.get('duration_seconds')} s"
                )
            call.result = reply(GetWorkStatusReply, [line + "."], fields, next_action)
        return tool_result(call)
