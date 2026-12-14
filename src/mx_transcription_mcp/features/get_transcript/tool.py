"""MCP tool: get_transcript."""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...replies import GetTranscriptReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext
from ...tasks.transcripts import (
    DEFAULT_CHARS,
    DEFAULT_SEGMENTS,
    MAX_CHARS,
    MAX_SEGMENTS,
    MIN_CHARS,
)
from ...tasks.transcripts import get_transcript as read


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=GetTranscriptReply,
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=False
        ),
    )
    async def get_transcript(
        ref: Annotated[str, Field(description="A transcription ref: transcription:<job id>")],
        mode: Annotated[
            Literal["segments", "text"],
            Field(description="segments: timestamped segments; text: plain text"),
        ] = "segments",
        cursor: Annotated[
            str | None,
            Field(
                description="next_cursor from the previous reply, to continue where it "
                "stopped; it keeps that reply's mode, time range and sizes"
            ),
        ] = None,
        start_seconds: Annotated[
            float | None, Field(ge=0, description="Only segments that overlap this time on")
        ] = None,
        end_seconds: Annotated[
            float | None, Field(ge=0, description="Only segments that overlap time up to this")
        ] = None,
        offset: Annotated[
            int, Field(ge=0, description="Segments to skip (within the time range, if any)")
        ] = 0,
        limit: Annotated[
            int,
            Field(
                ge=1,
                le=MAX_SEGMENTS,
                description=f"Segments per reply (1-{MAX_SEGMENTS}; 50 at most with include_words)",
            ),
        ] = DEFAULT_SEGMENTS,
        max_chars: Annotated[
            int,
            Field(
                ge=MIN_CHARS,
                le=MAX_CHARS,
                description=f"Transcript characters per reply ({MIN_CHARS}-{MAX_CHARS})",
            ),
        ] = DEFAULT_CHARS,
        include_words: Annotated[
            bool, Field(description="Word timings in segments mode, when the job has them")
        ] = False,
    ) -> ToolResult:
        """
        Read a finished transcript in bounded pieces: summary, timestamped segments or text

        Always returns a summary (language, duration, segment and word counts, engine and
        model, warnings) and one piece of the transcript, never the whole of a long one: a
        page of segments, the segments overlapping a time range, or plain text up to
        max_chars. When there is more, next_cursor continues it. Read the text to summarize,
        quote or answer questions yourself; this server does no analysis.
        """
        with tool_errors("get_transcript") as call:
            async with context.backend.session() as api:
                result = await read(
                    api,
                    ref,
                    mode=mode,
                    offset=offset,
                    limit=limit,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    include_words=include_words,
                    max_chars=max_chars,
                    cursor=cursor,
                )
            summary = result["summary"]
            lines = [
                f"{summary['ref']}: language {summary.get('language')}, "
                f"{summary.get('duration_seconds')} s, {summary.get('segment_count')} segments, "
                f"{summary.get('word_count')} words."
            ]
            if result["mode"] == "segments":
                if result["returned"]:
                    first, last = result["segments"][0], result["segments"][-1]
                    lines.append(
                        f"Segments {result['offset'] + 1}-"
                        f"{result['offset'] + result['returned']} of "
                        f"{result['total_segments']} ({first['start_seconds']}-"
                        f"{last['end_seconds']} s) are in `segments`."
                    )
                else:
                    lines.append("No segments in this range.")
            else:
                lines.append(
                    f"{result['chars']} characters of text ({result['start_seconds']}-"
                    f"{result['end_seconds']} s) are in `text`."
                )
            if result.get("next_cursor"):
                next_action = (
                    f"For the next piece call get_transcript(ref={summary['ref']!r}, "
                    f"cursor={result['next_cursor']!r})."
                )
            else:
                next_action = (
                    "That is the end. Save a file with get_artifact(ref, format='srt'|'vtt'|'txt') "
                    "if the user wants one."
                )
            call.result = reply(GetTranscriptReply, lines, result, next_action)
        return tool_result(call)
