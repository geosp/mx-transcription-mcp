"""MCP tool: get_artifact."""

from __future__ import annotations

from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...backend.errors import Category
from ...results import reply, tool_errors
from ...service import ServiceContext
from ...tasks.artifacts import artifact_target, save_artifact
from ...tasks.common import TaskError


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    # Not read-only over stdio: it writes the file under the output folder.
    @context.tool(
        mcp,
        annotations=ToolAnnotations(
            read_only_hint=context.http, destructive_hint=False, open_world_hint=False
        ),
    )
    async def get_artifact(
        ref: Annotated[str, Field(description="A transcription ref: transcription:<job id>")],
        format: Annotated[
            Literal["json", "txt", "srt", "vtt"],
            Field(description="json (canonical transcript), txt (text), srt or vtt (subtitles)"),
        ],
        save_as: Annotated[
            str | None,
            Field(description="Local server only: file name inside the server's output folder"),
        ] = None,
        overwrite: Annotated[
            bool, Field(description="Local server only: replace an existing file")
        ] = False,
    ) -> ToolResult:
        """
        Save a transcript or subtitle file (json, txt, srt, vtt), or get a download link

        A local server saves it under its output folder, checks its size and SHA-256 against
        the backend's listing, and returns the path; it never overwrites a file unless
        overwrite=true. A remote server returns a short-lived download link (with range
        support) instead. File contents are never returned in the reply; use get_transcript
        to read the text.
        """
        with tool_errors("get_artifact"):
            async with context.backend.session() as api:
                if context.http:
                    if save_as or overwrite:
                        raise TaskError(
                            Category.INVALID,
                            "save_as and overwrite apply to a local server; a remote one "
                            "returns a download link",
                        )
                    target = await artifact_target(api, ref, format)
                    link = context.download_link(
                        target.path, target.default_name, target.artifact.content_type
                    )
                    linked = {**target.view(), **link}
                    return reply(
                        [
                            f"Download {link['filename']} ({target.artifact.size_bytes} bytes): "
                            f"{link['download_url']} (valid for {link['expires_in_s'] // 60} min)."
                        ],
                        linked,
                        "Give the user the link; it needs no token, so share it with care.",
                    )
                saved = await save_artifact(
                    api,
                    ref,
                    format,
                    context.config.mxt.output_dir,
                    save_as=save_as,
                    overwrite=overwrite,
                )
        lines = [
            f"Saved {saved['format']} of {saved['ref']} to {saved['path']} "
            f"({saved['size_bytes']} bytes, SHA-256 verified)."
        ]
        return reply(lines, saved, "Give the user the path.")
