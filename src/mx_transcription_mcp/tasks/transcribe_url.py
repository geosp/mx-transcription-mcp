"""`transcribe_url`: one job per link and settings, idempotently.

The server never opens the link; it hands the link to the backend's `from-url` route, which
downloads it. The same link and request carry the same key and reuse the same job exactly as a
file does, so this is the link path over `find_or_submit_shared`: the reuse scan compares
`source.url` instead of a file hash, and nothing is uploaded. No log line holds the link.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from urllib.parse import urlsplit

from ..backend.client import BackendClient, Submitted
from ..backend.errors import Category
from ..backend.models import FromUrlRequest, SubmitFields
from .common import TaskError
from .discovery import Checked
from .transcribe import Outcome, _key, find_or_submit_shared, resend

MAX_LINK = 2048


def check_link(url: str) -> str:
    """The trimmed link to hand the backend. The server never fetches it (R7).

    The refusal never repeats the link, so a link with a secret query never reaches a log.
    """
    link = (url or "").strip()
    if not link:
        raise TaskError(Category.INVALID, "give url: a link to a media file the backend downloads")
    if not link.lower().startswith(("http://", "https://")):
        raise TaskError(Category.INVALID, "url must be an http:// or https:// link")
    if not urlsplit(link).hostname:
        raise TaskError(Category.INVALID, "the link must name a host to fetch")
    if len(link) > MAX_LINK:
        raise TaskError(Category.INVALID, f"the link is longer than {MAX_LINK} characters")
    return link


def url_key(fields: SubmitFields, link: str, after: str | None = None) -> str:
    """The key for this link and request; `after` names a failed job being resubmitted."""
    material = json.dumps(
        {
            "engine": fields.engine,
            "formats": fields.formats,
            "language": fields.language,
            "options": fields.options,
            "url": link,
            "word_timestamps": fields.word_timestamps,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    if after is not None:
        material += f"\nresubmit-after:{after}"
    return _key(material)


async def submit_url(
    api: BackendClient,
    checked: Checked,
    link: str,
    *,
    resubmit: bool = False,
    scan_limit: int = 200,
    sleep: Callable[[float], object] | None = None,
) -> Outcome:
    """Find an identical recent link job, or make one through `from-url` under its derived key."""
    fields = checked.fields
    body = FromUrlRequest.for_url(fields, link)
    sleep = sleep or asyncio.sleep

    async def send(key: str) -> tuple[Submitted, int, list[str]]:
        submitted, attempts = await resend(
            lambda: api.submit_url(key, body), "transcribe_url", sleep
        )
        return submitted, attempts, []  # no upload, so no file-changed warning

    return await find_or_submit_shared(
        api,
        fields,
        match=lambda j: j.source.url == link,
        key_for=lambda after: url_key(fields, link, after),
        send=send,
        tool="transcribe_url",
        is_file=False,
        resubmit=resubmit,
        scan_limit=scan_limit,
    )
