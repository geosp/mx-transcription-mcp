"""Backend failures as one error category each.

This module knows HTTP and mx-transcription's error codes, never MCP or tool names:
`results.py` turns a category (and, where it matters, the code) into the next action.

Adapted from mx-tts-mcp `src/mx_tts_mcp/backend/errors.py` (fa2fd6c): the categories follow
mx-transcription's codes (`docs/api.md` at 7b50f16) instead of mx-tts-engine's.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

DETAIL_LIMIT = 500


class Category(StrEnum):
    INVALID = "invalid"
    NOT_FOUND = "not_found"
    NOT_READY = "not_ready"
    CONFLICT = "conflict"
    ENGINE_DISABLED = "engine_disabled"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    TOO_LARGE = "too_large"
    BACKEND_AUTH = "backend_auth"
    BACKEND_UNAVAILABLE = "backend_unavailable"
    BACKEND_INCOMPATIBLE = "backend_incompatible"
    OUTCOME_UNKNOWN = "outcome_unknown"


CODE_CATEGORIES: dict[str, Category] = {
    "validation_error": Category.INVALID,
    "unsupported_capability": Category.INVALID,
    "unsupported_media": Category.INVALID,
    "not_found": Category.NOT_FOUND,
    "not_complete": Category.NOT_READY,
    "job_terminal": Category.CONFLICT,
    "job_active": Category.CONFLICT,
    "idempotency_conflict": Category.CONFLICT,
    "config_conflict": Category.CONFLICT,
    "ingestion_disabled": Category.CONFLICT,
    "engine_disabled": Category.ENGINE_DISABLED,
    "engine_unavailable": Category.ENGINE_UNAVAILABLE,
    "payload_too_large": Category.TOO_LARGE,
    "unauthorized": Category.BACKEND_AUTH,
    "forbidden": Category.BACKEND_AUTH,
    "workflow_unavailable": Category.BACKEND_UNAVAILABLE,
    "not_ready": Category.BACKEND_UNAVAILABLE,
}

_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)
# A host:port needs a last name label that starts with a letter, or a dotted IPv4 address, so
# times such as 10:15 or 2026-11-25T10:15 are left alone.
_HOST_PORT = re.compile(
    r"\b(?:(?:[a-z0-9-]+\.)*[a-z][a-z0-9-]*|\d{1,3}(?:\.\d{1,3}){3}):\d{2,5}\b",
    re.IGNORECASE,
)


class BackendError(Exception):
    """A backend failure, classified. `detail` is safe to show the caller, never to log."""

    def __init__(
        self,
        category: Category,
        detail: str,
        *,
        status: int | None = None,
        code: str | None = None,
        write: bool = False,
    ) -> None:
        super().__init__(f"{category}: {detail}")
        self.category = category
        self.detail = detail
        self.status = status
        self.code = code
        self.write = write


def scrub(detail: str) -> str:
    """Drop URLs and host:port pairs, then cut to DETAIL_LIMIT characters."""
    detail = _URL.sub("<url>", detail)
    detail = _HOST_PORT.sub("<host>", detail)
    return detail[:DETAIL_LIMIT]


def _detail_text(body: Any) -> str:
    """The backend's `detail`: a string, or FastAPI's list of validation errors flattened."""
    if not isinstance(body, dict):
        return ""
    detail = body.get("detail")
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = []
        for item in detail:
            if isinstance(item, dict):
                loc = ".".join(str(x) for x in item.get("loc", []) if x != "body")
                parts.append(f"{loc}: {item.get('msg', '')}" if loc else str(item.get("msg", "")))
        return "; ".join(parts)
    return ""


def classify_response(status: int, body: Any, *, write: bool) -> BackendError:
    """Classify a non-2xx backend answer."""
    code = body.get("code") if isinstance(body, dict) else None
    detail = scrub(_detail_text(body))
    if isinstance(code, str):
        category = CODE_CATEGORIES.get(code, Category.CONFLICT)
        if category is Category.ENGINE_UNAVAILABLE:
            detail = detail or "the engine is not answering its health check; nothing was stored"
        if category is Category.BACKEND_UNAVAILABLE:
            detail = detail or "the backend could not start the work; nothing was stored"
        return BackendError(category, detail or code, status=status, code=code, write=write)
    if status == 422:
        return BackendError(
            Category.INVALID, detail or "invalid request", status=status, write=write
        )
    if status in (401, 403):
        return BackendError(
            Category.BACKEND_AUTH,
            "the backend refused this server's credentials",
            status=status,
            write=write,
        )
    if status in (404, 405):
        return BackendError(
            Category.BACKEND_INCOMPATIBLE,
            "the backend lacks this route; it may not be mx-transcription at a compatible version",
            status=status,
            write=write,
        )
    if status == 413:
        return BackendError(
            Category.TOO_LARGE, detail or "upload too large", status=status, write=write
        )
    if status >= 500:
        if write:
            return BackendError(
                Category.OUTCOME_UNKNOWN,
                f"the backend answered {status}; the request may or may not have taken effect",
                status=status,
                write=True,
            )
        return BackendError(
            Category.BACKEND_UNAVAILABLE, f"the backend answered {status}", status=status
        )
    return BackendError(Category.CONFLICT, detail or f"HTTP {status}", status=status, write=write)


def transport_error(*, write: bool, sent: bool) -> BackendError:
    """A failure with no HTTP answer. `sent` is false when the connection never opened."""
    if write and sent:
        return BackendError(
            Category.OUTCOME_UNKNOWN,
            "no answer from the backend; the request may or may not have taken effect",
            write=True,
        )
    return BackendError(Category.BACKEND_UNAVAILABLE, "the backend is unreachable", write=write)
