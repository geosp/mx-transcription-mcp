"""`get_work_status` and `list_transcriptions`: a job's state from the backend alone.

The backend is authoritative: this module reads, waits within bounds and describes; it keeps
nothing. A job that failed carries `error.code`; each code gets its own next action.

Adapted from mx-tts-mcp `src/mx_tts_mcp/tasks/status.py` (fa2fd6c): one job kind, no deck
context, and next actions for mx-transcription's failure codes.
"""

from __future__ import annotations

import logging
from typing import Any

from ..backend.client import BackendClient
from ..backend.errors import BackendError, Category, scrub
from ..backend.models import TranscriptionJob
from ..backend.sse import MAX_WAIT_S, OnUpdate, wait_for_job
from ..replies import CompactJob, ProgressDetail, ResultSummary, fits
from . import refs, times
from .common import TaskError

logger = logging.getLogger(__name__)

LIST_MAX = 50
STATUSES = ("queued", "running", "complete", "failed", "cancelled")
RESULT_KEYS = (
    "language", "language_source", "language_probability", "duration_seconds",
    "segment_count", "word_count", "character_count", "model", "model_version",
    "inference_seconds",
)  # fmt: skip
WARNINGS_SHOWN = 5


def again(ref: str, wait_s: int = 60) -> str:
    return f"get_work_status(ref={ref!r}, wait_s={wait_s})"


def resubmit_hint(ref: str, url: str | None = None) -> str:
    if url is not None:
        return (
            "call transcribe_url again with the same link and resubmit=true; it submits a new "
            f"job and leaves {ref} as it is"
        )
    return (
        "call transcribe_media again with the same file and settings and resubmit=true; it "
        f"submits a new job and leaves {ref} as it is"
    )


FAILURE_ACTIONS: dict[str, str] = {
    "media_invalid": (
        "The file isn't readable audio or video. Check that it plays, or convert it, then "
        "submit the fixed file; resubmitting the same bytes fails the same way."
    ),
    "media_too_long": (
        "The media is longer than the backend allows (describe_backend: "
        "upload.max_duration_seconds). Split it, then submit the parts."
    ),
    "media_unavailable": (
        "The link couldn't be fetched or didn't finish downloading. Check it opens, or download "
        "the file and {resubmit}."
    ),
    "media_too_large": (
        "The media behind the link is bigger than the backend allows (describe_backend: "
        "url_ingestion.max_bytes). Find a smaller link, or {resubmit}."
    ),
    "engine_rejected": (
        "The engine refused the request. Read the message, change the language or options, "
        "and submit again."
    ),
    "engine_unavailable": (
        "The engine stayed unreachable through the backend's retries. When describe_backend "
        "shows it running, {resubmit}."
    ),
    "engine_timeout": "The engine took too long. Try a shorter file, or {resubmit}.",
    "engine_invalid_response": (
        "The engine gave an answer the backend couldn't use; the operator should check the "
        "engine. Meanwhile you can {resubmit}."
    ),
    "transcript_invalid": (
        "The engine's timestamps didn't form a valid transcript; the operator should check the "
        "engine. Meanwhile you can {resubmit}."
    ),
    "workflow_lost": "The backend lost the job's workflow (a restart?). {Resubmit}.",
    "internal_error": (
        "The backend failed internally; the operator should check its logs. You can {resubmit}."
    ),
}

# Codes whose file wording reads oddly for a link job get a link wording instead (R13); the rest of
# FAILURE_ACTIONS already speak about links or name the engine, so they stand for a link job too.
LINK_FAILURE_ACTIONS: dict[str, str] = {
    "media_invalid": (
        "The link didn't lead to readable audio or video. Check that it opens and points at a "
        "media file, or {resubmit}."
    ),
    "media_too_long": (
        "The media behind the link is longer than the backend allows (describe_backend: "
        "url_ingestion.max_duration_seconds). Find a shorter link, or {resubmit}."
    ),
}


def failure_action(job: TranscriptionJob) -> str:
    """The next action for a failed or cancelled job, worded for its source (file or link)."""
    ref = refs.make(job.id)
    url = job.source.url
    hint = resubmit_hint(ref, url)
    if job.status == "cancelled":
        return f"The transcription was cancelled. To transcribe it anyway, {hint}."
    code = job.error.code if job.error else "internal_error"
    fallback = FAILURE_ACTIONS["internal_error"]
    if url is not None:
        template = LINK_FAILURE_ACTIONS.get(code) or FAILURE_ACTIONS.get(code, fallback)
    else:
        template = FAILURE_ACTIONS.get(code, fallback)
    return template.format(resubmit=hint, Resubmit=hint[0].upper() + hint[1:])


def next_action(job: TranscriptionJob) -> str:
    ref = refs.make(job.id)
    if job.status == "complete":
        return (
            f"Read it with get_transcript(ref={ref!r}), or save a file with "
            f"get_artifact(ref={ref!r}, format='srt'|'vtt'|'txt'|'json')."
        )
    if job.status in ("failed", "cancelled"):
        return failure_action(job)
    return f"Wait for it with {again(ref)}."


def left_out(names: list[str]) -> None:
    """Log values of the backend's open `result` that a reply left out: field names only."""
    if names:
        logger.info("left out %s from a reply: unexpected type", ", ".join(names))


def result_summary(job: TranscriptionJob) -> dict[str, Any] | None:
    """The backend's result summary, cut to what an agent needs; None before completion.

    The backend's `result` is an open object, so a value of another type than the reply model's
    is left out rather than failing the reply (notes.md#d5).
    """
    if job.result is None:
        return None
    result = job.result
    summary: dict[str, Any] = {}
    dropped: list[str] = []
    for key in RESULT_KEYS:
        if result.get(key) is not None:
            if fits(ResultSummary, key, result[key]):
                summary[key] = result[key]
            else:
                dropped.append(key)
    # The summary always names an engine, so one of another type (null included) can't be left
    # out: the job's own engine stands in, as it does when the result names none.
    if fits(ResultSummary, "engine", result.get("engine")):
        summary["engine"] = result["engine"]
    else:
        summary["engine"] = job.engine
        if "engine" in result:
            logger.info("replaced engine with the job's in a reply: unexpected type")
    raw = result.get("warnings") or []
    if not isinstance(raw, list):
        dropped.append("warnings")
        raw = []
    warnings = [scrub(str(w)) for w in raw]
    summary["warning_count"] = len(warnings)
    if warnings:
        summary["warnings"] = warnings[:WARNINGS_SHOWN]
    if fits(ResultSummary, "features", result.get("features")):
        summary["features"] = result["features"]
    elif result.get("features") is not None:
        dropped.append("features")
    left_out(dropped)
    return summary


def job_view(job: TranscriptionJob, *, compact: bool = False) -> dict[str, Any]:
    """A job as an agent sees it. File names are shown to the agent but never logged."""
    view: dict[str, Any] = {
        "ref": refs.make(job.id),
        "status": job.status,
        "stage": job.stage,
        "progress": round(job.progress, 3),
        "engine": job.engine,
        "language": job.language or "auto",
        "source": {
            "filename": job.source.filename,
            "size_bytes": job.source.size_bytes,
            "duration_seconds": job.source.duration_seconds,
        },
        "created_at": times.format_at(job.created_at),
    }
    if job.source.url is not None:
        view["source"]["url"] = job.source.url
    if job.error is not None:
        view["error"] = {"code": job.error.code, "message": scrub(job.error.message)}
    if compact:
        language = (job.result or {}).get("language")
        if language and fits(CompactJob, "detected_language", language):
            view["detected_language"] = language
        elif language:
            left_out(["detected_language"])
        return view
    view["source"]["sha256"] = job.source.sha256
    view["source"]["has_video"] = job.source.has_video
    view["word_timestamps"] = job.word_timestamps
    view["formats"] = job.formats
    if job.options:
        view["options"] = job.options
    if job.progress_detail:
        detail = {
            k: job.progress_detail[k]
            for k in ("processed_seconds", "total_seconds")
            if fits(ProgressDetail, k, job.progress_detail.get(k))
        }
        if detail:
            view["progress_detail"] = detail
    view["cancel_requested"] = job.cancel_requested
    view["updated_at"] = times.format_at(job.updated_at)
    if job.completed_at is not None:
        view["completed_at"] = times.format_at(job.completed_at)
    summary = result_summary(job)
    if summary is not None:
        view["result"] = summary
    return view


def waited_view(job: TranscriptionJob, timed_out: bool) -> dict[str, Any]:
    """A job after a wait, as get_work_status and cancel_transcription reply with it."""
    return {**job_view(job), "waited_out": timed_out}


def gone(ref: str, status: str, now: times.Clock = times.utc_now) -> dict[str, Any]:
    """Work the backend doesn't have: deleted while waiting, or never seen."""
    message = (
        "The transcription was deleted."
        if status == "deleted"
        else "The backend has no such transcription: it was deleted, or the ref is wrong. "
        "list_transcriptions shows the ones it has."
    )
    return {
        "ref": ref,
        "status": status,
        "waited_out": False,
        "checked_at": times.format_at(now()),
        "next_action": message,
    }


async def work_status(
    api: BackendClient,
    ref_value: str,
    *,
    wait_s: float = 0,
    on_update: OnUpdate | None = None,
    now: times.Clock = times.utc_now,
) -> dict[str, Any]:
    """The ref's state after waiting up to `wait_s` (0-60 s) for a terminal status."""
    job_id = refs.parse(ref_value)
    ref = refs.make(job_id)
    asked = max(0.0, min(float(wait_s), MAX_WAIT_S))
    try:
        result = await wait_for_job(api, job_id, wait_s=asked, on_update=on_update)
    except BackendError as exc:
        if exc.category is Category.NOT_FOUND:
            return gone(ref, "not_found", now)
        raise
    if result.deleted:
        return gone(ref, "deleted", now)
    fields = waited_view(result.job, result.timed_out)
    fields["checked_at"] = times.format_at(now())
    fields["next_action"] = next_action(result.job)
    return fields


async def list_transcriptions(
    api: BackendClient, *, limit: int = 20, offset: int = 0, status: str | None = None
) -> dict[str, Any]:
    if status is not None and status not in STATUSES:
        raise TaskError(Category.INVALID, f"status must be one of {', '.join(STATUSES)}")
    limit = max(1, min(int(limit), LIST_MAX))
    page = await api.list_jobs(limit=limit, offset=max(0, int(offset)), status=status)
    items = [job_view(job, compact=True) for job in page.items]
    end = page.offset + len(page.items)
    return {
        "total": page.total,
        "offset": page.offset,
        "limit": limit,
        "next_offset": end if end < page.total else None,
        "items": items,
    }
