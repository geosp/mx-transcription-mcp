"""MCP tool: check_upload, HTTP only."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...backend.errors import BackendError, Category
from ...backend.sse import MAX_WAIT_S
from ...files.transfer_routes import file_done
from ...replies import CheckUploadReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext
from ...tasks.common import TaskError
from ...tasks.transcribe import by_sha256, find_identical

POLL_S = 0.5


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    if not context.http:
        return
    uploads = context.uploads
    assert uploads is not None

    @context.tool(
        mcp,
        output=CheckUploadReply,
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    async def check_upload(
        upload_id: Annotated[str, Field(description="The upload_id an upload link came with")],
        wait_s: Annotated[
            float, Field(ge=0, le=MAX_WAIT_S, description="Seconds to wait for the upload")
        ] = 0,
    ) -> ToolResult:
        """
        Report what arrived through an upload link and the transcription each file started

        Waits up to wait_s for the user to upload. Each file's result carries its
        transcription:<id> ref, or why it failed.
        """
        with tool_errors("check_upload") as call:
            client = context.client()
            grant = uploads.by_id(upload_id, client)
            if grant is None:
                raise TaskError(
                    Category.NOT_FOUND,
                    "no such upload for this client: it expired, the server restarted, or the id "
                    "is wrong",
                    "Check list_transcriptions for the transcription before asking for a new link.",
                )
            loop = asyncio.get_running_loop()
            deadline = loop.time() + wait_s
            # A name is used up as its upload starts, so also wait while one is in flight.
            while (
                (grant.remaining or grant.busy)
                and uploads.clock() < grant.expires_at
                and loop.time() < deadline
            ):
                await asyncio.sleep(POLL_S)
            unsettled = [
                (name, r) for name, r in grant.results.items()
                if r.get("category") == Category.OUTCOME_UNKNOWN and r.get("sha256")
            ]  # fmt: skip
            if unsettled:
                # The bytes' hash and the request settle it: a job made from them exists or not.
                try:
                    async with context.backend.session() as api:
                        for name, result in unsettled:
                            sha = result["sha256"]
                            job = await find_identical(api, grant.fields, by_sha256(sha), 200)
                            if job is not None:
                                grant.results[name] = file_done(job, settled=True)
                except BackendError:
                    pass  # still unknown; the result says so
            results: dict[str, Any] = dict(grant.results)
            status = grant.status(uploads.clock())
            lines = [f"Upload {upload_id}: {status}."]
            for name, r in results.items():
                lines.append(f"{name}: {r.get('status')} {r.get('ref', r.get('detail', ''))}")
            done = [r["ref"] for r in results.values() if r.get("status") == "done"]
            if status in ("expired", "partly_expired"):
                next_action = (
                    f"The link expired before {', '.join(sorted(grant.remaining))} arrived: call "
                    "transcribe_media again for a new link."
                )
            elif grant.remaining:
                next_action = (
                    f"Waiting for: {', '.join(sorted(grant.remaining))}. Remind the user of the "
                    f"link, then call check_upload(upload_id={upload_id!r}, wait_s=60) again."
                )
            elif grant.busy:
                next_action = (
                    f"A file is still uploading: call check_upload(upload_id={upload_id!r}, "
                    "wait_s=60) again."
                )
            elif done:
                next_action = f"Follow each with get_work_status(ref={done[0]!r}, wait_s=60)."
                if any(r.get("status") == "failed" for r in results.values()):
                    next_action = (
                        "Read the failures; call transcribe_media for a new link for those. "
                        + next_action
                    )
            else:
                next_action = "Read the failures; call transcribe_media again for a new link."
            call.result = reply(
                CheckUploadReply,
                lines,
                {
                    "upload_id": upload_id,
                    "status": status,
                    "results": results,
                    "waiting_for": sorted(grant.remaining),
                },
                next_action,
            )
        return tool_result(call)
