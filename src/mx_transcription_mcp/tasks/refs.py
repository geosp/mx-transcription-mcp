"""Work refs: `transcription:<job id>`, built only from backend ids and parsed strictly.

A job id is 32 lowercase hex characters (mx-transcription `storage/keys.py`). Workflow ids are
the backend's internals and never appear in a ref.

Adapted from mx-tts-mcp `src/mx_tts_mcp/tasks/refs.py` (fa2fd6c), for one kind.
"""

from __future__ import annotations

import re

KIND = "transcription"
_JOB_ID = re.compile(r"^[0-9a-f]{32}$")


class RefError(ValueError):
    """A malformed ref. The message is safe to show the caller."""


def make(job_id: str) -> str:
    if not _JOB_ID.match(job_id):
        raise RefError(f"{job_id!r} is not a transcription id")
    return f"{KIND}:{job_id}"


def parse(value: object) -> str:
    """The job id of a `transcription:<32 hex>` ref; anything else is refused."""
    if not isinstance(value, str):
        raise RefError("a ref is a string such as transcription:<job id>")
    kind, sep, job_id = value.strip().partition(":")
    if not sep or kind != KIND:
        raise RefError(f"{value[:80]!r} is not a work ref such as transcription:<job id>")
    if not _JOB_ID.match(job_id):
        raise RefError("a transcription ref holds a 32-character lowercase hex job id")
    return job_id
