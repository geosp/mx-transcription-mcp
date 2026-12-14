"""MCP tool: describe_backend."""

from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations

from ...replies import DescribeBackendReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext
from ...tasks.discovery import describe_backend as describe
from ...tasks.discovery import server_view


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    @context.tool(
        mcp,
        output=DescribeBackendReply,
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
        with tool_errors("describe_backend") as call:
            async with context.backend.session() as api:
                info = await describe(api)
            info["server"] = server_view(context.config, context.http)
            running = [e["name"] for e in info["engines"] if e["state"] == "running"]
            lines = [
                f"mx-transcription {info['version']} (API {info['api_version']}, transcript schema "
                f"{info['transcript_schema_version']}), {info['ready']['status']}.",
                f"Default engine {info['default_engine']}; "
                f"running: {', '.join(running) or 'none'}.",
                f"Uploads up to {info['upload']['max_bytes']} bytes and "
                f"{int(info['upload']['max_duration_seconds'])} s of media.",
            ]
            call.result = reply(
                DescribeBackendReply,
                lines,
                info,
                "Call transcribe_media with a file and, if needed, a language the engine supports.",
            )
        return tool_result(call)
