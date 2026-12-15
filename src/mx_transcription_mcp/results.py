"""Replies and errors as the agent sees them: a summary, structured content and a next action.

Some clients give the model only the structured content, so the summary goes into it as
`message`. A failure is an `isError` result whose text starts with the category and ends with
the next action, and whose structured content is the error envelope: `error.code` (the category,
or `server_error` for an unexpected fault), `error.message` (the same text) and
`error.details` (`next_action`, and `backend_code` when the backend gave one). Logs carry the
tool and the category, plus the keys a reply's model refused; never the backend's detail or a
value, which may hold the user's content.

Adapted from mx-tts-mcp `src/mx_tts_mcp/results.py` (fa2fd6c): next actions for
mx-transcription's categories and, where one code needs its own advice, for that code.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from fastmcp import Context
from fastmcp.tools import ToolResult
from mcp_types import TextContent
from pydantic import BaseModel, ValidationError

from .backend.errors import BackendError, Category
from .files.paths import PathRefused
from .replies import dump, refused_keys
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
        "happen; call transcribe_media or transcribe_url again with resubmit=true, and tell "
        "the operator."
    ),
    "config_conflict": "Someone changed the engine configuration at the same time; call again.",
    "ingestion_disabled": (
        "This backend has link ingestion turned off. Download the media and use "
        "transcribe_media with the file; nothing was stored."
    ),
    "forbidden": (
        "The backend refused the admin operation: the operator must set "
        "MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY to a backend admin key."
    ),
}


SERVER_ERROR = "server_error"
SERVER_ERROR_ACTION = (
    "This is a server fault, not a problem with the request. Try once more; if it fails again, "
    "report it to the operator. After transcribe_media, transcribe_url or cancel_transcription, "
    "check list_transcriptions or get_work_status before retrying."
)


def error_text(category: Category, detail: str, next_action: str) -> str:
    return f"[{category}] {detail}\nNext action: {next_action}"


def error_result(
    code: str, message: str, next_action: str, backend_code: str | None = None
) -> ToolResult:
    """An `isError` result: the text, and the error envelope holding the same text."""
    details = {"next_action": next_action}
    if backend_code:
        details["backend_code"] = backend_code
    return ToolResult(
        content=[TextContent(type="text", text=message)],
        structured_content={"error": {"code": code, "message": message, "details": details}},
        is_error=True,
    )


def mapped_error(category: Category, detail: str, next_action: str, **details: Any) -> ToolResult:
    """The error result of a known failure: the category is its code."""
    text = error_text(category, detail, next_action)
    return error_result(str(category), text, next_action, **details)


def server_error(tool: str, cause: str) -> ToolResult:
    """The error result of an unexpected fault; the text never holds the exception's message."""
    return error_result(SERVER_ERROR, f"{tool} failed ({cause})", SERVER_ERROR_ACTION)


@dataclass
class ToolCall:
    """One tool call's outcome: the reply its body built, or the failure `tool_errors` caught."""

    tool: str
    result: ToolResult | None = None
    failure: ToolResult | None = None


@contextmanager
def tool_errors(tool: str, *, unknown_outcome_check: str | None = None) -> Iterator[ToolCall]:
    """Run a tool's whole body, reply building included, and record how it failed, if it did.

    The body sets `call.result`; the tool returns `tool_result(call)`. A known failure becomes
    an error result with its category and next action; anything else becomes `server_error`.
    """
    call = ToolCall(tool)
    try:
        yield call
    except TaskError as exc:
        logger.info("tool %s refused (%s)", tool, exc.category)
        next_action = exc.next_action or NEXT_ACTIONS[exc.category]
        call.failure = mapped_error(exc.category, exc.message, next_action)
    except BackendError as exc:
        logger.info("tool %s: backend error (%s, %s)", tool, exc.category, exc.code or exc.status)
        next_action = CODE_ACTIONS.get(exc.code or "", NEXT_ACTIONS[exc.category])
        if exc.category is Category.OUTCOME_UNKNOWN and unknown_outcome_check:
            next_action = f"Check what happened with {unknown_outcome_check} before trying again."
        call.failure = mapped_error(exc.category, exc.detail, next_action, backend_code=exc.code)
    except (PathRefused, RefError) as exc:
        logger.info("tool %s refused (%s)", tool, type(exc).__name__)
        call.failure = mapped_error(Category.INVALID, str(exc), NEXT_ACTIONS[Category.INVALID])
    except Exception as exc:
        cause = type(exc).__name__
        if isinstance(exc, ValidationError):  # a model drifted from its builder: name what
            refused = ", ".join(refused_keys(exc))
            logger.warning("tool %s failed (%s: %s refused %s)", tool, cause, exc.title, refused)
        else:
            logger.warning("tool %s failed (%s)", tool, cause)
        call.failure = server_error(tool, cause)


def tool_result(call: ToolCall) -> ToolResult:
    """The call's reply, or its error result."""
    if call.failure is not None:
        return call.failure
    if call.result is None:  # the body ended without a reply: a bug in the tool
        logger.warning("tool %s failed (no reply)", call.tool)
        return server_error(call.tool, "no reply")
    return call.result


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


def reply(
    model: type[BaseModel], lines: list[str], structured: dict[str, Any], next_action: str
) -> ToolResult:
    """A summary text block plus `model`'s structured content, with `message` and `next_action`.

    The lines are written from `structured`, and `dump` keeps exactly what it validated, so the
    text and the structured content describe the same reply.
    """
    message = "\n".join([*lines, f"Next action: {next_action}"])
    return ToolResult(
        content=[TextContent(type="text", text=message)],
        structured_content=dump(
            model, {**structured, "message": message, "next_action": next_action}
        ),
    )
