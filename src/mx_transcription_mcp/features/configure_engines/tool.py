"""MCP tool: configure_engines, registered only when the operator enables admin tools."""

from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp_types import ToolAnnotations
from pydantic import Field

from ...replies import ConfigureEnginesReply
from ...results import reply, tool_errors, tool_result
from ...service import ServiceContext
from ...tasks.admin import configure_engines as configure


def register_tool(mcp: FastMCP, context: ServiceContext) -> None:
    if not context.config.mxt.enable_admin_tools:
        return

    @context.tool(
        mcp,
        output=ConfigureEnginesReply,
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def configure_engines(
        enabled_engines: Annotated[
            list[str] | None, Field(description="The engines to enable; replaces the list")
        ] = None,
        default_engine: Annotated[
            str | None, Field(description="The engine used when a request names none")
        ] = None,
    ) -> ToolResult:
        """
        Administrative: change which installed engines are enabled and the default engine

        Affects every client of the backend and needs the backend admin key. Ask the user
        before calling it. Work already accepted keeps its engine.
        """
        with tool_errors("configure_engines", unknown_outcome_check="describe_backend()") as call:
            async with context.backend.session(admin=True) as api:
                result = await configure(api, enabled_engines, default_engine)
            after = result["after"]
            lines = [
                f"Enabled: {', '.join(after['enabled_engines'])}. "
                f"Default: {after['default_engine']}."
            ]
            call.result = reply(
                ConfigureEnginesReply, lines, result, "Check engine state with describe_backend."
            )
        return tool_result(call)
