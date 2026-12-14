"""MCP tool: transcribe_url."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...backend.errors import BackendError, Category
from ...backend.models import Capabilities, TranscriptionJob
from ...backend.sse import wait_for_job
from ...replies import TranscribeUrlReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext, WaitSeconds
from ...tasks.common import TaskError
from ...tasks.discovery import check_submission
from ...tasks.status import next_action
from ...tasks.transcribe import submitted_view
from ...tasks.transcribe_url import check_link, submit_url

Format = Literal["json", "txt", "srt", "vtt"]

OLDER_BACKEND_ACTION = (
    "The backend predicts URL ingestion (mx-transcription c173370): update it to "
    "c173370 or a compatible later version, or download the media and call transcribe_media "
    "with the file."
)


def check_links_supported(capabilities: Capabilities) -> None:
    """Refuse a backend that can't take links, before the engine is resolved (R5, R6)."""
    ingestion = capabilities.url_ingestion
    if ingestion is None:
        raise TaskError(
            Category.BACKEND_INCOMPATIBLE,
            "this backend doesn't accept links, so nothing was sent",
            OLDER_BACKEND_ACTION,
        )
    if not ingestion.enabled:
        raise BackendError(
            Category.CONFLICT,
            "URL ingestion is turned off on this backend",
            code="ingestion_disabled",
        )


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=TranscribeUrlReply,
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=True,
        ),
    )
    async def transcribe_url(
        ctx: Context,
        url: Annotated[
            str,
            Field(
                description="An http(s) link to media the backend will download (YouTube, or any "
                "site it can fetch); not a local file or an upload link"
            ),
        ],
        language: Annotated[
            str | None,
            Field(description="ISO 639-1 code such as 'es'; omit or 'auto' to detect it"),
        ] = None,
        word_timestamps: Annotated[
            bool, Field(description="Also time each word (the engine must support it)")
        ] = False,
        formats: Annotated[
            list[Format] | None,
            Field(
                description="Files to produce from json, txt, srt, vtt (default all; json "
                "is always made)"
            ),
        ] = None,
        engine: Annotated[
            str | None, Field(description="Engine name; omit for the backend's default")
        ] = None,
        options: Annotated[
            dict[str, Any] | None,
            Field(
                description="Engine options listed by describe_backend, e.g. "
                '{"beam_size": 5, "vad_filter": true}'
            ),
        ] = None,
        resubmit: Annotated[
            bool,
            Field(
                description="If the same link and settings already failed or were cancelled, "
                "submit a new job instead of returning that one"
            ),
        ] = False,
        wait_s: WaitSeconds = 0,
    ) -> ToolResult:
        """
        Transcribe a link the backend downloads (a video or audio URL, to text with subtitles)

        The server never opens the link: it hands it to the backend, which fetches the media.
        A link to anything other than media, or one the backend refuses, fails before a job is
        made. Checks the language, word timestamps, formats and options against the engine's live
        capabilities, and a backend that can't take links or has them turned off is refused before
        anything is sent. Then it submits the link with an idempotency key: calling again with the
        same link and settings returns the same transcription, never a second one; safe after a
        timeout or a lost reply. resubmit=true replaces a failed or cancelled job. Waits up to
        wait_s (0-60) for it to finish. Returns a transcription:<id> ref for get_work_status,
        get_transcript and get_artifact. Use transcribe_media for a file on the server instead.
        Every client of this server sees every transcription, so a link is shown to all of them;
        send only links that are safe to share.
        """
        with tool_errors("transcribe_url") as call:
            link = check_link(url)
            async with context.backend.session() as api:
                checked = await check_submission(
                    api,
                    engine=engine,
                    language=language,
                    word_timestamps=word_timestamps,
                    formats=formats,
                    options=options,
                    before_engine=check_links_supported,
                )

                async def on_update(job: TranscriptionJob) -> None:
                    await ctx.report_progress(job.progress, 1.0, f"{job.status}: {job.stage}")

                outcome = await submit_url(
                    api,
                    checked,
                    link,
                    resubmit=resubmit,
                    scan_limit=context.config.mxt.reuse_scan_limit,
                )
                waited = await wait_for_job(
                    api, outcome.job.id, wait_s=wait_s, on_update=on_update, first=outcome.job
                )
            job = waited.job
            fields_out = submitted_view(outcome, job, waited.timed_out)
            how = (
                "an identical earlier transcription"
                if outcome.reused
                else "the original transcription (the backend recognised the request)"
                if outcome.replayed
                else "a new transcription"
            )
            line = f"{fields_out['ref']}: {how}, {job.status}"
            if job.status in ("queued", "running"):
                line += f" ({job.stage}, {job.progress:.0%})"
            if job.error is not None:
                line += f". Error {job.error.code}: {fields_out['error']['message']}"
            call.result = reply(TranscribeUrlReply, [line + "."], fields_out, next_action(job))
        return tool_result(call)
