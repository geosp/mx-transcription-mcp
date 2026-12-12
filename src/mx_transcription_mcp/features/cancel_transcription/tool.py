"""MCP tool: cancel_transcription."""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...backend.models import TranscriptionJob
from ...backend.sse import wait_for_job
from ...replies import CancelTranscriptionReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext, WaitSeconds
from ...tasks import refs
from ...tasks.status import next_action, waited_view


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=CancelTranscriptionReply,
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def cancel_transcription(
        ref: Annotated[str, Field(description="A transcription ref: transcription:<job id>")],
        ctx: Context,
        wait_s: WaitSeconds = 0,
    ) -> ToolResult:
        """
        Cancel a queued or running transcription, optionally waiting until it has stopped

        Cancellation is best effort: a job whose last step is already finishing may still
        complete. A job that already finished can't be cancelled.
        """
        with tool_errors(
            "cancel_transcription", unknown_outcome_check=f"get_work_status(ref={ref!r})"
        ) as call:
            job_id = refs.parse(ref)
            async with context.backend.session() as api:
                job = await api.cancel_job(job_id)

                async def on_update(current: TranscriptionJob) -> None:
                    await ctx.report_progress(current.progress, 1.0, current.status)

                waited = await wait_for_job(
                    api, job_id, wait_s=wait_s, on_update=on_update, first=job
                )
            fields = waited_view(waited.job, waited.timed_out)
            status = waited.job.status
            if status == "cancelled":
                line, action = f"{fields['ref']} is cancelled.", next_action(waited.job)
            elif status == "complete":
                line = f"{fields['ref']} finished before the cancellation reached it."
                action = next_action(waited.job)
            else:
                line = f"Cancellation requested; {fields['ref']} is {status} ({waited.job.stage})."
                action = f"Check it stopped with get_work_status(ref={fields['ref']!r}, wait_s=30)."
            call.result = reply(CancelTranscriptionReply, [line], fields, action)
        return tool_result(call)
