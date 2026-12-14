"""`transcribe_media`: check, find or submit, idempotently.

Calling it again with the same file and settings must return the same job, after a timeout, a
lost reply or a restart, and never start a second one. Three things make that so, all derived
from backend state:

1. **The key.** The `Idempotency-Key` is derived from the file's SHA-256 and exactly what the
   backend fingerprints (resolved engine, normalized language, word timestamps, normalized
   formats, options), so the same request always carries the same key, and the backend
   returns the original job for it (200, `Idempotent-Replayed: true`).
2. **A look before the upload.** The backend only answers a replay after receiving the whole
   upload again, so the newest `reuse_scan_limit` jobs are checked first for one with the same
   source SHA-256 and settings; an active or complete one is returned without uploading.
3. **Resubmitting after a failure.** A failed or cancelled job keeps its key for life. With
   `resubmit=true` the next key is derived from the failed job's id as well, which is just as
   deterministic: a lost reply to the resubmission converges on the new job.

A submission is resent whole (the file is re-read) when the connection drops or the backend
answers an uncoded 5xx: the key makes that safe, so submissions never end `outcome_unknown`.

`find_or_submit` is shared with spooled HTTP uploads (`files/transfer_routes.py`), which reach it
with the upload saved to a temporary file and hashed, so they converge the same way.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from ..backend.client import BackendClient, Submitted
from ..backend.errors import BackendError, Category
from ..backend.models import SubmitFields, TranscriptionJob
from ..backend.transfer import MultipartUpload, file_chunks, sha256_file
from . import refs
from .common import TaskError
from .discovery import Checked, check_media_name
from .status import job_view

logger = logging.getLogger(__name__)

T = TypeVar("T")

KEY_PREFIX = "mxtm1-"
_KEY_SALT = "mx-transcription-mcp/idempotency/v1\n"
SUBMIT_ATTEMPTS = 3
RESUBMIT_CHAIN = 3
BACKOFF_S = (1.0, 2.0)
FAILED = frozenset({"failed", "cancelled"})


async def resend(
    send: Callable[[], Awaitable[T]], tool: str, sleep: Callable[[float], Any]
) -> tuple[T, int]:
    """Run one submission, resending it whole on a lost connection or an uncoded 5xx.

    The key makes a resend safe, so the job is never duplicated; returns the value and how many
    tries it took. The giving-up message names `tool`, the one the caller should call again.
    """
    last: BackendError | None = None
    for attempt in range(SUBMIT_ATTEMPTS):
        try:
            value = await send()
            return value, attempt + 1
        except BackendError as exc:
            resendable = exc.category is Category.OUTCOME_UNKNOWN or (
                exc.category is Category.BACKEND_UNAVAILABLE and exc.code is None
            )
            if not resendable:
                raise
            last = exc
            logger.info("submission attempt %d got no answer; resending", attempt + 1)
            if attempt + 1 < SUBMIT_ATTEMPTS:
                await sleep(BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)])
    assert last is not None
    raise TaskError(
        Category.BACKEND_UNAVAILABLE,
        f"the backend didn't answer the submission after {SUBMIT_ATTEMPTS} attempts",
        f"Call {tool} again with the same arguments when the backend is back: the submission "
        "carries the same Idempotency-Key, so the backend returns the job if one was created "
        "and creates it only once if not.",
    )


def _key(material: str) -> str:
    return KEY_PREFIX + hashlib.sha256((_KEY_SALT + material).encode()).hexdigest()


def idempotency_key(fields: SubmitFields, source_sha256: str, after: str | None = None) -> str:
    """The key for this file and request; `after` names a failed job being resubmitted."""
    material = fields.fingerprint_material(source_sha256)
    if after is not None:
        material += f"\nresubmit-after:{after}"
    return _key(material)


def upload_key(fields: SubmitFields, upload_id: str, file_name: str) -> str:
    """The key of one file of an upload link: the link's id, the name and the request.

    Over HTTP without spooling the bytes stream through, so the key must be known before their
    SHA-256 is. With spooling, uploads use `idempotency_key` like local files.
    """
    return _key(f"upload:{upload_id}\nname:{file_name}\n{fields.fingerprint_material('')}")


def content_type_for(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


@dataclass
class Outcome:
    job: TranscriptionJob
    reused: bool = False  # found among recent jobs, nothing uploaded
    replayed: bool = False  # the backend recognised the key and returned the original job
    resubmitted_after: str | None = None
    uploads: int = 0
    warnings: list[str] = field(default_factory=list)
    is_file: bool = True  # an upload counted bytes; a link job sends none, so it reports none

    def found(self) -> dict[str, Any]:
        """How the submission found or made the job, as transcribe_media and an upload's result
        both state it. A link job never uploads, so it carries no `uploads`."""
        found: dict[str, Any] = {"reused": self.reused, "replayed": self.replayed}
        if self.is_file:
            found["uploads"] = self.uploads
        if self.resubmitted_after:
            found["resubmitted_after"] = refs.make(self.resubmitted_after)
        return found


def submitted_view(outcome: Outcome, job: TranscriptionJob, timed_out: bool) -> dict[str, Any]:
    """transcribe_media's local reply: the job now, and how the submission found or made it."""
    view = job_view(job)
    view.update(outcome.found(), waited_out=timed_out)
    if outcome.warnings:
        view["warnings"] = outcome.warnings
    return view


def by_sha256(sha: str) -> Callable[[TranscriptionJob], bool]:
    """A `find_identical` source match for a file's SHA-256."""
    return lambda job: job.source.sha256 == sha


async def find_identical(
    api: BackendClient,
    fields: SubmitFields,
    match: Callable[[TranscriptionJob], bool],
    scan_limit: int,
) -> TranscriptionJob | None:
    """The newest recent job made from the same source and request, if one is in view.

    `match` says how the source compares (a file's SHA-256, a link's URL); the request is
    compared here. Best effort: if the listing fails, the submission's key still converges.
    """  # fmt: skip
    if scan_limit <= 0:
        return None
    try:
        page = await api.list_jobs(limit=scan_limit)
    except BackendError:
        return None
    for job in page.items:  # newest first
        if match(job) and fields.matches(job):
            return job
    return None


@dataclass
class Source:
    """A file on this machine to submit: a confined local file, or a spooled upload.

    `name` and `content_type` are what the backend is told; `path` is where the bytes are.
    """

    path: Path
    name: str
    content_type: str
    size: int
    sha256: str


async def _submit_file(
    api: BackendClient,
    key: str,
    source: Source,
    fields: SubmitFields,
    limit: int,
    on_progress: Callable[[int, int], Any] | None,
    sleep: Callable[[float], Any],
) -> tuple[Submitted, str, int]:
    """Send the file, resending it whole on a lost connection or an uncoded 5xx."""

    async def attempt() -> tuple[Submitted, str]:
        upload = MultipartUpload(
            fields.form(),
            source.name,
            source.content_type,
            file_chunks(source.path, on_progress),
            limit,
            declared_size=source.size,
        )
        submitted = await api.submit(key, upload.stream(), upload.headers)
        return submitted, upload.sha256

    (submitted, sent_sha), attempts = await resend(attempt, "transcribe_media", sleep)
    return submitted, sent_sha, attempts


async def submit_local(
    api: BackendClient,
    checked: Checked,
    path: Path,
    *,
    resubmit: bool = False,
    scan_limit: int = 200,
    on_progress: Callable[[int, int], Any] | None = None,
    on_stage: Callable[[str], Any] | None = None,
    sleep: Callable[[float], Any] | None = None,
) -> Outcome:
    """Find or submit the transcription of a local file (already confined to the roots)."""
    fields = checked.fields
    upload_limits = checked.capabilities.upload
    check_media_name(path.name, upload_limits.extensions)
    size = path.stat().st_size
    if size == 0:
        raise TaskError(Category.INVALID, "the file is empty")
    if size > upload_limits.max_bytes:
        raise TaskError(
            Category.TOO_LARGE,
            f"the file is {size} bytes; the backend takes at most {upload_limits.max_bytes}",
        )
    if on_stage is not None:
        await on_stage("hashing")
    sha, _ = await sha256_file(path)
    source = Source(path, path.name, content_type_for(path.name), size, sha)
    return await find_or_submit(
        api,
        fields,
        source,
        upload_limits.max_bytes,
        resubmit=resubmit,
        scan_limit=scan_limit,
        on_progress=on_progress,
        on_stage=on_stage,
        sleep=sleep,
    )


async def find_or_submit(
    api: BackendClient,
    fields: SubmitFields,
    source: Source,
    limit: int,
    *,
    resubmit: bool = False,
    scan_limit: int = 200,
    on_progress: Callable[[int, int], Any] | None = None,
    on_stage: Callable[[str], Any] | None = None,
    sleep: Callable[[float], Any] | None = None,
) -> Outcome:
    """Return an identical recent job, or submit the hashed file under its derived key.

    Shared by local files over stdio and spooled uploads over HTTP, so both converge on the
    same job for the same bytes and request.
    """
    sleep = sleep or asyncio.sleep
    sha = source.sha256

    async def send(key: str) -> tuple[Submitted, int, list[str]]:
        submitted, sent_sha, attempts = await _submit_file(
            api, key, source, fields, limit, on_progress, sleep
        )
        warnings = (
            [
                "the file changed between hashing and uploading; the backend has the bytes "
                "that were sent"
            ]
            if sent_sha != sha
            else []
        )
        return submitted, attempts, warnings

    return await find_or_submit_shared(
        api,
        fields,
        match=by_sha256(sha),
        key_for=lambda after: idempotency_key(fields, sha, after),
        send=send,
        tool="transcribe_media",
        is_file=True,
        resubmit=resubmit,
        scan_limit=scan_limit,
        on_stage=on_stage,
    )


async def find_or_submit_shared(
    api: BackendClient,
    fields: SubmitFields,
    *,
    match: Callable[[TranscriptionJob], bool],
    key_for: Callable[[str | None], str],
    send: Callable[[str], Awaitable[tuple[Submitted, int, list[str]]]],
    tool: str,
    is_file: bool,
    resubmit: bool = False,
    scan_limit: int = 200,
    on_stage: Callable[[str], Any] | None = None,
) -> Outcome:
    """Find an identical recent job, or make one; the chain both the file and link paths run.

    `match` compares the source, `key_for` derives the idempotency key for a resubmit-after id,
    and `send(key)` performs one (possibly resent) submission, returning the reply, how many
    tries it took and any warnings. No logging here takes a link or a path.
    """
    existing = await find_identical(api, fields, match, scan_limit)
    after: str | None = None
    if existing is not None:
        if existing.status not in FAILED or not resubmit:
            logger.info("transcribe: reusing job %s (%s)", existing.id, existing.status)
            return Outcome(existing, reused=True, is_file=is_file)
        after = existing.id
    if on_stage is not None:
        await on_stage("uploading")
    uploads = 0
    outcome: Outcome | None = None
    for _ in range(RESUBMIT_CHAIN):
        submitted, attempts, warnings = await send(key_for(after))
        uploads += attempts
        outcome = Outcome(
            submitted.job,
            replayed=submitted.replayed,
            resubmitted_after=after,
            uploads=uploads,
            warnings=warnings,
            is_file=is_file,
        )
        job = submitted.job
        logger.info(
            "transcribe: job %s %s (replayed=%s, uploads=%d)",
            job.id,
            job.status,
            submitted.replayed,
            uploads,
        )
        if resubmit and submitted.replayed and job.status in FAILED and job.id != after:
            after = job.id  # that key already failed: follow the chain to the next one
            continue
        return outcome
    assert outcome is not None
    return outcome
