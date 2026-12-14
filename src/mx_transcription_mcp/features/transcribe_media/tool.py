"""MCP tool: transcribe_media."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastmcp import Context, FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...backend.errors import Category
from ...backend.models import TranscriptionJob
from ...backend.sse import wait_for_job
from ...files.paths import resolve_input
from ...replies import TranscribeMediaLinkReply, TranscribeMediaLocalReply
from ...results import UploadProgress, reply, tool_errors, tool_result
from ...service import ServiceContext, WaitSeconds
from ...tasks.common import TaskError
from ...tasks.discovery import check_media_name, check_submission
from ...tasks.status import next_action
from ...tasks.transcribe import submit_local, submitted_view

Format = Literal["json", "txt", "srt", "vtt"]


def refuse_links(path: str | None, file_names: list[str] | None) -> None:
    """A link is transcribe_url's input, not a file: refuse it before every other check (R15)."""
    for value in (path, *(file_names or [])):
        if value is not None and value.lower().startswith(("http://", "https://")):
            raise TaskError(
                Category.INVALID,
                f"'{value}' is a link, not a file",
                "Call transcribe_url with this link; nothing was submitted.",
            )


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=TranscribeMediaLinkReply if context.http else TranscribeMediaLocalReply,
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def transcribe_media(
        ctx: Context,
        path: Annotated[
            str | None,
            Field(
                description="Local server only: absolute path of an audio or video file "
                "inside the server's file roots"
            ),
        ] = None,
        file_names: Annotated[
            list[str] | None,
            Field(
                description="Remote server only: names of the files the user will upload "
                "(1-10); returns an upload link"
            ),
        ] = None,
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
                description="If the same file and settings already failed or were cancelled, "
                "submit a new job instead of returning that one"
            ),
        ] = False,
        wait_s: WaitSeconds = 0,
    ) -> ToolResult:
        """
        Transcribe an audio or video file (speech to text, with timestamps and subtitles)

        Checks the language, word timestamps, formats and options against the engine's live
        capabilities before sending anything, then submits the file with an idempotency key.
        Calling it again with the same file and settings returns the same transcription,
        never a second one; that is safe after a timeout or a lost reply. Waits up to wait_s
        (0-60) for it to finish, not counting the upload. Returns a transcription:<id> ref
        for get_work_status, get_transcript and get_artifact. Over a remote server it returns
        an upload link instead, for the user to upload the files.
        """
        with tool_errors("transcribe_media") as call:
            refuse_links(path, file_names)
            context.refuse_local_path(path)
            async with context.backend.session() as api:
                checked = await check_submission(
                    api,
                    engine=engine,
                    language=language,
                    word_timestamps=word_timestamps,
                    formats=formats,
                    options=options,
                )
                fields = checked.fields
                if context.http:
                    if not file_names:
                        raise TaskError(
                            Category.INVALID, "give file_names: the files the user will upload"
                        )
                    for name in file_names:
                        check_media_name(name, checked.capabilities.upload.extensions)
                    link = context.upload_link(
                        fields,
                        list(file_names),
                        checked.capabilities.upload.max_bytes,
                        resubmit=resubmit,
                    )
                    lines = [
                        f"Upload {', '.join(file_names)} at {link['upload_url']} (a browser "
                        f"page) within {link['expires_in_s'] // 60} min, or with curl:",
                        *link["curl"],
                        f"Engine {fields.engine}, language {fields.language or 'auto'}, "
                        f"formats {', '.join(fields.formats)}.",
                    ]
                    call.result = reply(
                        TranscribeMediaLinkReply,
                        lines,
                        link,
                        "Give the user the link or the curl command; it needs no token, so share "
                        "it with care. Then call check_upload(upload_id="
                        f"{link['upload_id']!r}, wait_s=60).",
                    )
                    return tool_result(call)
                if file_names:
                    raise TaskError(
                        Category.INVALID,
                        "file_names is for a remote server; a local one takes path",
                    )
                if not path:
                    raise TaskError(Category.INVALID, "give path: the audio or video file")
                local = resolve_input(path, context.config.mxt.file_roots)
                progress = UploadProgress(ctx)

                async def on_stage(stage: str) -> None:
                    await ctx.report_progress(0, None, stage)

                outcome = await submit_local(
                    api,
                    checked,
                    local,
                    resubmit=resubmit,
                    scan_limit=context.config.mxt.reuse_scan_limit,
                    on_progress=progress,
                    on_stage=on_stage,
                )
                await progress.flush()

                async def on_update(job: TranscriptionJob) -> None:
                    await ctx.report_progress(job.progress, 1.0, f"{job.status}: {job.stage}")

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
            call.result = reply(
                TranscribeMediaLocalReply, [line + "."], fields_out, next_action(job)
            )
        return tool_result(call)
