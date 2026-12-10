"""MCP tool: describe_backend."""

from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations

from ...results import reply, tool_errors
from ...service import ServiceContext
from ...tasks.discovery import describe_backend as describe
from ...tasks.transcripts import DEFAULT_CHARS, MAX_CHARS, MAX_SEGMENTS


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=False
        ),
    )
    async def describe_backend() -> ToolResult:
        """
        Describe the transcription backend: engines, languages, options, formats and limits

        Shows the backend's versions and readiness, the default and enabled engines, and for
        each engine its state, model, supported languages, language detection, word
        timestamps and engine options with their bounds; the artifact formats (json, txt, srt,
        vtt); and the upload limits (bytes, duration, file extensions). Call it before choosing
        an engine, a language or options for transcribe_media.
        """
        with tool_errors("describe_backend"):
            async with context.backend.session() as api:
                info = await describe(api)
        mxt = context.config.mxt
        info["server"] = {
            "transport": context.config.server.transport,
            "files": (
                "upload links (transcribe_media file_names) and download links"
                if context.http
                else f"local paths inside {len(mxt.file_roots)} configured root folder(s); "
                "artifacts saved under the output folder"
            ),
            "max_wait_s": 60,
            "transcript_limits": {
                "max_segments_per_reply": MAX_SEGMENTS,
                "default_chars_per_reply": DEFAULT_CHARS,
                "max_chars_per_reply": MAX_CHARS,
            },
            "delete_tool": mxt.enable_delete_tools,
            "admin_tool": mxt.enable_admin_tools,
            "shared_visibility": "every client of this server shares one backend key and sees "
            "every transcription",
        }
        running = [e["name"] for e in info["engines"] if e["state"] == "running"]
        lines = [
            f"mx-transcription {info['version']} (API {info['api_version']}, transcript schema "
            f"{info['transcript_schema_version']}), {info['ready']['status']}.",
            f"Default engine {info['default_engine']}; running: {', '.join(running) or 'none'}.",
            f"Uploads up to {info['upload']['max_bytes']} bytes and "
            f"{int(info['upload']['max_duration_seconds'])} s of media.",
        ]
        return reply(
            lines,
            info,
            "Call transcribe_media with a file and, if needed, a language the engine supports.",
        )
