"""Replies and errors as the agent sees them: a summary, structured content and a next action.

Some clients give the model only the structured content, so the summary goes into it as
`message`. Errors become `ToolError`s whose text starts with the category and ends with the next
action. Logs carry the tool and the category only, never the backend's detail, which may hold
the user's content.

Adapted from mx-tts-mcp `src/mx_tts_mcp/results.py` (fa2fd6c): next actions for
mx-transcription's categories and, where one code needs its own advice, for that code.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastmcp import Context
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from mcp_types import TextContent

from .backend.errors import BackendError, Category
from .files.paths import PathRefused
from .tasks.common import TaskError
from .tasks.refs import RefError

logger = logging.getLogger(__name__)

NEXT_ACTIONS: dict[Category, str] = {
    Category.INVALID: "Fix the request and call again; nothing was changed.",
    Category.NOT_FOUND: (
        "Check the ref with list_transcriptions; the transcription may have been deleted."
    ),
    Category.NOT_READY: (
        "Wait for the transcription with get_work_status(ref, wait_s=60), then call again."
    ),
    Category.CONFLICT: "Read the message, then call again.",
    Category.ENGINE_DISABLED: (
        "Pick an enabled engine from describe_backend, or ask the operator to enable this one."
    ),
    Category.ENGINE_UNAVAILABLE: (
        "Try again later; nothing was stored. describe_backend shows when the engine is running."
    ),
    Category.TOO_LARGE: "Use a smaller file; describe_backend lists the upload limits.",
    Category.BACKEND_AUTH: (
        "The server's operator must fix its backend key or proxy; the agent can't fix this."
    ),
    Category.BACKEND_UNAVAILABLE: "Try again later; nothing was changed by this call.",
    Category.BACKEND_INCOMPATIBLE: (
        "The operator must run mx-transcription at commit 7b50f16 or a compatible later version."
    ),
    Category.OUTCOME_UNKNOWN: (
        "Check what happened with get_work_status or list_transcriptions before trying again."
    ),
}

CODE_ACTIONS: dict[str, str] = {
    "unsupported_capability": (
        "Check the engine's languages, options and features with describe_backend, change the "
        "request, and call again; nothing was stored."
    ),
    "unsupported_media": (
        "Send a supported audio or video file; describe_backend lists the extensions. Nothing "
        "was stored."
    ),
    "job_terminal": "Nothing to do: the transcription already finished; get_work_status shows how.",
    "job_active": (
        "It is still running: cancel it with cancel_transcription, wait until get_work_status "
        "shows it cancelled, then delete it."
    ),
    "idempotency_conflict": (
        "The backend holds a different request under this request's key, which shouldn't "
        "happen; call transcribe_media again with resubmit=true, and tell the operator."
    ),
    "config_conflict": "Someone changed the engine configuration at the same time; call again.",
    "forbidden": (
        "The backend refused the admin operation: the operator must set "
        "MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY to a backend admin key."
    ),
}


def error_text(category: Category, detail: str, next_action: str) -> str:
    return f"[{category}] {detail}\nNext action: {next_action}"


@contextmanager
def tool_errors(tool: str, *, unknown_outcome_check: str | None = None) -> Iterator[None]:
    """Turn known failures into ToolErrors with a category and a next action."""
    try:
        yield
    except ToolError:
        raise
    except TaskError as exc:
        logger.info("tool %s refused (%s)", tool, exc.category)
        raise ToolError(
            error_text(exc.category, exc.message, exc.next_action or NEXT_ACTIONS[exc.category])
        ) from None
    except BackendError as exc:
        logger.info("tool %s: backend error (%s, %s)", tool, exc.category, exc.code or exc.status)
        next_action = CODE_ACTIONS.get(exc.code or "", NEXT_ACTIONS[exc.category])
        if exc.category is Category.OUTCOME_UNKNOWN and unknown_outcome_check:
            next_action = f"Check what happened with {unknown_outcome_check} before trying again."
        raise ToolError(error_text(exc.category, exc.detail, next_action)) from None
    except (PathRefused, RefError) as exc:
        logger.info("tool %s refused (%s)", tool, type(exc).__name__)
        raise ToolError(
            error_text(Category.INVALID, str(exc), NEXT_ACTIONS[Category.INVALID])
        ) from None
    except Exception as exc:
        logger.warning("tool %s failed (%s)", tool, type(exc).__name__)
        raise ToolError(f"{tool} failed ({type(exc).__name__})") from None


PROGRESS_STEP = 4 * 1024 * 1024


class UploadProgress:
    """Reports upload bytes as MCP progress, every 4 MiB, from the upload's file reads."""

    def __init__(self, ctx: Context) -> None:
        self._ctx = ctx
        self._loop = asyncio.get_running_loop()
        self._reported = 0
        self._pending: set[asyncio.Task[None]] = set()

    def __call__(self, done: int, total: int) -> None:
        if done < self._reported:  # a resend starts again from zero
            self._reported = 0
        if done - self._reported >= PROGRESS_STEP or done == total:
            self._reported = done
            task = self._loop.create_task(self._ctx.report_progress(done, total, "uploading"))
            self._pending.add(task)
            task.add_done_callback(self._pending.discard)

    async def flush(self) -> None:
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)


def reply(lines: list[str], structured: dict[str, Any], next_action: str) -> ToolResult:
    """A summary text block plus structured content holding `message` and `next_action`."""
    message = "\n".join([*lines, f"Next action: {next_action}"])
    return ToolResult(
        content=[TextContent(type="text", text=message)],
        structured_content={**structured, "message": message, "next_action": next_action},
    )
