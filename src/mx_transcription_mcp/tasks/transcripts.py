"""`get_transcript`: a summary plus one bounded piece of the transcript, with a cursor.

Nothing here ever returns a whole long transcript. Each reply carries at most
`MAX_SEGMENTS` segments (`MAX_SEGMENTS_WITH_WORDS` with word timings) and at most `max_chars`
characters of transcript text (`MAX_CHARS` at most), and a `next_cursor` for the next piece,
or none at the end. Two modes:

- `segments`: timestamped segments from `GET .../segments`, a page at a time, optionally
  limited to a time range (segments that overlap it, as the backend defines it).
- `text`: plain text, rebuilt from the segments with their character offsets, so it is
  exactly the canonical transcript's `text` (one space where the engine put one between
  segments) and a cursor can stop inside a long segment.

Cursors are opaque strings bound to one transcription; they are parsed strictly.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..backend.client import BackendClient
from ..backend.errors import Category
from ..backend.models import Segment, TranscriptionJob
from . import refs
from .common import TaskError
from .status import result_summary

Mode = Literal["segments", "text"]

DEFAULT_SEGMENTS = 50
MAX_SEGMENTS = 200
MAX_SEGMENTS_WITH_WORDS = 50
DEFAULT_CHARS = 6000
MAX_CHARS = 20000
MIN_CHARS = 200
BACKEND_PAGE = 200  # segments per backend read in text mode
MAX_BACKEND_READS = 5
WORD_CHARS = 40  # what one word's timing costs against the character budget


class Cursor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: Literal[1] = 1
    j: str = Field(pattern=r"^[0-9a-f]{32}$")  # the job it belongs to
    m: Mode
    o: int = Field(ge=0)  # segment offset within the (time-filtered) list
    k: int = Field(default=0, ge=0)  # characters of that segment already returned (text mode)
    s: float | None = Field(default=None, ge=0)
    e: float | None = Field(default=None, ge=0)
    w: bool = False
    n: int = Field(default=DEFAULT_SEGMENTS, ge=1, le=MAX_SEGMENTS)  # segments per piece
    c: int = Field(default=DEFAULT_CHARS, ge=MIN_CHARS, le=MAX_CHARS)  # characters per piece


def encode_cursor(cursor: Cursor) -> str:
    raw = json.dumps(cursor.model_dump(exclude_defaults=True), separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(value: str, job_id: str) -> Cursor:
    try:
        padded = value.strip() + "=" * (-len(value.strip()) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        cursor = Cursor.model_validate_json(raw)
    except (ValueError, ValidationError, UnicodeDecodeError):
        raise TaskError(
            Category.INVALID, "the cursor is not one this server issued; start without a cursor"
        ) from None
    if cursor.j != job_id:
        raise TaskError(Category.INVALID, "the cursor belongs to another transcription")
    return cursor


@dataclass
class Request:
    mode: Mode
    offset: int
    skip: int
    start: float | None
    end: float | None
    words: bool
    limit: int
    max_chars: int


def require_complete(job: TranscriptionJob) -> None:
    if job.status != "complete":
        ref = refs.make(job.id)
        if job.status in ("failed", "cancelled"):
            raise TaskError(
                Category.NOT_READY,
                f"{ref} is {job.status}; it has no transcript",
                f"get_work_status(ref={ref!r}) shows why and what to do.",
            )
        raise TaskError(
            Category.NOT_READY,
            f"{ref} is {job.status} ({job.stage}, {job.progress:.0%})",
            f"Wait for it with get_work_status(ref={ref!r}, wait_s=60), then call again.",
        )


def summary(job: TranscriptionJob) -> dict[str, Any]:
    result = result_summary(job) or {}
    source: dict[str, Any] = {
        "filename": job.source.filename,
        "duration_seconds": job.source.duration_seconds,
        "has_video": job.source.has_video,
    }
    if job.source.url is not None:
        source["url"] = job.source.url
    return {
        "ref": refs.make(job.id),
        "source": source,
        **result,
    }


def _segment_out(segment: Segment, words: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "index": segment.index,
        "start_seconds": segment.start_seconds,
        "end_seconds": segment.end_seconds,
        "text": segment.text,
    }
    if segment.speaker is not None:
        out["speaker"] = segment.speaker
    if words:
        out["words"] = [w.model_dump(exclude_none=True) for w in segment.words or []]
    return out


def _cost(segment: Segment, words: bool) -> int:
    return len(segment.text) + (WORD_CHARS * len(segment.words or []) if words else 0)


async def _segments_piece(api: BackendClient, job_id: str, req: Request) -> dict[str, Any]:
    limit, max_chars = req.limit, req.max_chars
    page = await api.segments(
        job_id,
        offset=req.offset,
        limit=limit,
        start_seconds=req.start,
        end_seconds=req.end,
        include_words=req.words,
    )
    chosen: list[Segment] = []
    used = 0
    for segment in page.items:
        cost = _cost(segment, req.words)
        if chosen and used + cost > max_chars:
            break
        chosen.append(segment)  # the first always goes, so every reply moves forward
        used += cost
    next_offset = req.offset + len(chosen)
    more = next_offset < page.total
    piece: dict[str, Any] = {
        "mode": "segments",
        "total_segments": page.total,
        "offset": req.offset,
        "returned": len(chosen),
        "segments": [_segment_out(s, req.words) for s in chosen],
        "chars": used,
    }
    if more:
        piece["next_cursor"] = encode_cursor(
            Cursor(
                j=job_id,
                m="segments",
                o=next_offset,
                s=req.start,
                e=req.end,
                w=req.words,
                n=limit,
                c=max_chars,
            )  # fmt: skip
        )
    return piece


async def _text_piece(api: BackendClient, job_id: str, req: Request) -> dict[str, Any]:
    """Text from `req.offset` (skipping `req.skip` characters of that segment) up to the budget.

    Pieces join back exactly: the text of every piece, in order, is the transcript's `text`.
    """
    parts: list[str] = []
    used = 0
    offset, skip, max_chars = req.offset, req.skip, req.max_chars
    first: Segment | None = None
    last: Segment | None = None
    char_start: int | None = None
    char_end: int | None = None
    total = 0
    stop: tuple[int, int] | None = None  # where the next piece starts: (offset, skip)
    done = False
    last_pos = -1
    for _ in range(MAX_BACKEND_READS):
        page = await api.segments(
            job_id, offset=offset, limit=BACKEND_PAGE, start_seconds=req.start,
            end_seconds=req.end,
        )  # fmt: skip
        total = page.total
        for position, segment in enumerate(page.items, start=offset):
            text = segment.text[skip:]
            skip = 0
            gap = " " if last is not None and segment.char_start > last.char_end else ""
            if not text and not gap:
                last, last_pos = segment, position  # a resumed segment with nothing left
                continue
            room = max_chars - used - len(gap)
            if parts and room <= 0:
                # Resume at the end of the previous segment, so the next piece starts with
                # the space between the two, if there is one.
                stop, done = (last_pos, len(last.text) if last else 0), True
                break
            if first is None:
                first, char_start = segment, segment.char_start + len(segment.text) - len(text)
                char_start -= len(gap)
            if len(gap) + len(text) > max_chars - used:  # it goes on in the next piece
                cut = text.rfind(" ", 1, room + 1)
                cut = cut if cut > 0 else max(1, room)
                parts.append(gap + text[:cut])
                used += len(gap) + cut
                done_chars = len(segment.text) - len(text) + cut
                last, char_end = segment, segment.char_start + done_chars
                stop, done = (position, done_chars), True
                break
            parts.append(gap + text)
            used += len(gap) + len(text)
            last, last_pos, char_end = segment, position, segment.char_end
        if done:
            break
        if page.next_offset is None:
            done = True
            break
        offset = page.next_offset
    if not done and last is not None:  # the reads ran out before the budget did
        stop = (last_pos, len(last.text))
    text = "".join(parts)
    piece: dict[str, Any] = {
        "mode": "text",
        "total_segments": total,
        "text": text,
        "chars": len(text),
        "char_start": char_start,
        "char_end": char_end,
        "start_seconds": first.start_seconds if first else None,
        "end_seconds": last.end_seconds if last else None,
    }
    if stop is not None and stop[0] < total:
        piece["next_cursor"] = encode_cursor(
            Cursor(j=job_id, m="text", o=stop[0], k=stop[1], s=req.start, e=req.end, c=max_chars)
        )
    return piece


async def get_transcript(
    api: BackendClient,
    ref_value: str,
    *,
    mode: Mode = "segments",
    offset: int = 0,
    limit: int = DEFAULT_SEGMENTS,
    start_seconds: float | None = None,
    end_seconds: float | None = None,
    include_words: bool = False,
    max_chars: int = DEFAULT_CHARS,
    cursor: str | None = None,
) -> dict[str, Any]:
    job_id = refs.parse(ref_value)
    if cursor:  # the cursor keeps the first reply's mode, range and sizes
        c = decode_cursor(cursor, job_id)
        req = Request(c.m, c.o, c.k, c.s, c.e, c.w, c.n, c.c)
    else:
        if not MIN_CHARS <= max_chars <= MAX_CHARS:
            raise TaskError(Category.INVALID, f"max_chars is {MIN_CHARS}-{MAX_CHARS}")
        cap = MAX_SEGMENTS_WITH_WORDS if include_words else MAX_SEGMENTS
        if not 1 <= limit <= cap:
            words = " with include_words" if include_words else ""
            raise TaskError(Category.INVALID, f"limit is 1-{cap}{words}")
        if mode not in ("segments", "text"):
            raise TaskError(Category.INVALID, "mode must be segments or text")
        if start_seconds is not None and end_seconds is not None and end_seconds <= start_seconds:
            raise TaskError(Category.INVALID, "end_seconds must be greater than start_seconds")
        if (start_seconds is not None and start_seconds < 0) or (
            end_seconds is not None and end_seconds < 0
        ):
            raise TaskError(Category.INVALID, "times are seconds from the start, never negative")
        if mode == "text" and include_words:
            raise TaskError(Category.INVALID, "include_words applies to mode=segments")
        req = Request(
            mode, max(0, int(offset)), 0, start_seconds, end_seconds, include_words, limit,
            max_chars,
        )  # fmt: skip
    job = await api.get_job(job_id)
    require_complete(job)
    if req.mode == "segments":
        piece = await _segments_piece(api, job_id, req)
    else:
        piece = await _text_piece(api, job_id, req)
    if req.start is not None or req.end is not None:
        piece["time_range"] = {"start_seconds": req.start, "end_seconds": req.end}
    return {"summary": summary(job), **piece, "max_chars": req.max_chars}
