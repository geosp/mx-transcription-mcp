"""A stateful fake mx-transcription for tests, answering like the contract pin (7b50f16).

It models what the MCP server relies on: the job lifecycle (`queued` -> `running` with stages
`preparing`, `transcribing`, `finalizing` -> `complete` | `failed` | `cancelled`) with `progress`
and a `revision`; SSE (`retry`, `snapshot`, `update`, `: keepalive`, `deleted`, closing at a
terminal status); idempotency replays (200, `Idempotent-Replayed: true`) and conflicts;
the submission gate (fields before the file, engine state, live capabilities, extension and
leading bytes, byte limit) read from a streamed multipart body; cancellation; deletion; paged and
time-ranged segments; artifacts with SHA-256, ETag and ranges; and every error code.

Tests move jobs with `advance()`, `complete()` and `fail()`, or let them run on a clock with
`auto_run_s`. Every JSON reply, and every SSE frame's data, is recorded so that the contract
tests can validate them against the pinned schemas.

Written for this project; its shape follows mx-tts-mcp `tests/fake_backend/app.py` (fa2fd6c).
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import threading
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

PREFIX = "/api/v1/transcriptions"
TERMINAL = {"complete", "failed", "cancelled"}
FORMATS = ("json", "txt", "srt", "vtt")
CONTENT_TYPES = {
    "json": "application/json",
    "txt": "text/plain; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
}
EXTENSIONS = (
    ".wav", ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".mp4", ".m4v", ".mov",
    ".webm", ".mkv", ".avi", ".wma", ".wmv", ".aiff", ".aif",
)  # fmt: skip
WHISPER_LANGUAGES = ["de", "en", "es", "fr", "it", "ja", "pt", "zh"]
WHISPER_OPTIONS = {
    "beam_size": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Beam width."},
    "temperature": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Temp."},
    "vad_filter": {"type": "boolean", "description": "Skip non-speech."},
    "initial_prompt": {"type": "string", "max_length": 1000, "description": "Context text."},
}
ENGINE_CAPS: dict[str, dict[str, Any]] = {
    "faster-whisper": {
        "languages": WHISPER_LANGUAGES,
        "language_detection": True,
        "segment_timestamps": True,
        "word_timestamps": True,
        "speaker_diarization": False,
        "translation": False,
        "tasks": ["transcribe"],
        "input_formats": ["flac", "wav", "mp3", "ogg"],
        "options": WHISPER_OPTIONS,
        "progress_events": True,
        "max_audio_seconds": None,
    },
    "english-only": {
        "languages": ["en"],
        "language_detection": False,
        "segment_timestamps": True,
        "word_timestamps": False,
        "options": {},
    },
}
ENGINE_URLS = {
    "faster-whisper": "http://faster-whisper.internal:8191",
    "english-only": "http://english-only.internal:8192",
}


def now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def media_kind(head: bytes) -> str | None:
    """The backend's leading-byte check (mx-transcription `media/sniff.py`)."""
    if head[:4] == b"RIFF" and head[8:12] in (b"WAVE", b"AVI "):
        return "riff"
    if head[:4] in (b"fLaC", b"OggS", b"\x1a\x45\xdf\xa3") or head[4:8] == b"ftyp":
        return "media"
    if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    if head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "mp3"
    return None


def fake_audio(seconds: float = 1.0, tag: bytes = b"") -> bytes:
    """Bytes that pass the leading-byte check (an ID3 header), unique per `tag`."""
    return b"ID3\x04\x00\x00\x00\x00\x00\x00" + tag + bytes(range(256)) * max(1, int(seconds))


def fake_video(tag: bytes = b"") -> bytes:
    return b"\x00\x00\x00\x18ftypmp42" + tag + bytes(range(256)) * 4


@dataclass
class Recorded:
    method: str
    route: str  # the OpenAPI path template
    status: int
    body: Any


class _Rejected(Exception):
    def __init__(self, status: int, code: str, detail: str) -> None:
        self.status, self.code, self.detail = status, code, detail


@dataclass
class FakeBackend:
    api_key: str
    admin_key: str = ""
    default_engine: str = "faster-whisper"
    enabled: list[str] = field(default_factory=lambda: ["faster-whisper", "english-only"])
    unavailable: set[str] = field(default_factory=set)
    max_bytes: int = 50 * 1024 * 1024
    max_duration_seconds: float = 21600.0
    url_ingestion: bool = True
    segment_count: int = 12
    segment_text: str = "This is sentence number {i} of the recording"
    auto_run_s: float | None = None  # jobs run on their own and complete after this long
    auto_failure: tuple[str, str] | None = None  # (code, message) auto-run jobs end with
    # file name -> (code, message) its auto-run jobs end with, before auto_failure applies
    failing_files: dict[str, tuple[str, str]] = field(default_factory=dict)
    cancel_completes: bool = False  # cancellation arrives too late: the job completes
    keepalive_s: float = 15.0
    sse_poll_s: float = 0.02
    break_streams: bool = False  # SSE streams die right after their snapshot
    lose_replies: int = 0  # submissions that store the job, then answer an uncoded 500
    drop_before_store: int = 0  # submissions answered with an uncoded 502 before storing
    corrupt_artifacts: bool = False  # artifact downloads differ from their listed SHA-256
    jobs: dict[str, dict[str, Any]] = field(default_factory=dict)
    keys: dict[str, str] = field(default_factory=dict)  # idempotency key -> job id
    requests: list[tuple[str, str]] = field(default_factory=list)
    replies: list[Recorded] = field(default_factory=list)
    submissions: list[dict[str, Any]] = field(default_factory=list)  # each received upload
    url_submissions: list[dict[str, Any]] = field(default_factory=list)  # each received from-url
    fail_next: list[tuple[str, int, Any]] = field(default_factory=list)  # (route, status, body)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- Test controls --------------------------------------------------------------------

    def writes(self) -> list[tuple[str, str]]:
        return [r for r in self.requests if r[0] != "GET"]

    @property
    def uploads(self) -> int:
        """Submissions whose file part started arriving."""
        return len(self.submissions)

    def add_job(
        self,
        *,
        status: str = "queued",
        source_sha256: str | None = None,
        filename: str = "talk.mp3",
        engine: str = "faster-whisper",
        language: str | None = None,
        word_timestamps: bool = False,
        formats: list[str] | None = None,
        options: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> str:
        data = fake_audio(tag=uuid.uuid4().bytes)
        job_id = self._insert(
            filename=filename,
            content_type="audio/mpeg",
            size=len(data),
            sha256=source_sha256 or hashlib.sha256(data).hexdigest(),
            engine=engine,
            language=language,
            word_timestamps=word_timestamps,
            formats=formats or list(FORMATS),
            options=options or {},
            key=key,
            fingerprint=None,
        )
        if status == "complete":
            self.complete(job_id)
        elif status == "failed":
            self.fail(job_id, "media_invalid", "no audio stream")
        elif status == "cancelled":
            self.jobs[job_id]["cancel_requested"] = True
            self.advance(job_id, "cancelled", "done")
        elif status == "running":
            self.advance(job_id, "running", "transcribing", 0.4)
        return job_id

    def add_url_job(
        self,
        url: str,
        *,
        status: str = "running",
        landed: bool = False,
        filename: str = "talk.mp3",
        engine: str = "faster-whisper",
        language: str | None = None,
        word_timestamps: bool = False,
        formats: list[str] | None = None,
        options: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> str:
        """A job made through `from-url`: its file fields are null until the download lands.

        `complete` implies landed (a finished job has a download the fetcher named).
        """
        if status == "complete":
            landed = True
        job_id = self._insert(
            filename=filename if landed else None,
            content_type="audio/mpeg" if landed else None,
            size=1024 if landed else None,
            sha256=hashlib.sha256(filename.encode()).hexdigest() if landed else None,
            url=url.strip()[:2048],
            engine=engine,
            language=language,
            word_timestamps=word_timestamps,
            formats=formats or list(FORMATS),
            options=options or {},
            key=key,
            fingerprint=None,
        )
        if status == "complete":
            self.complete(job_id)
        elif status == "failed":
            self.fail(job_id, "media_unavailable", "the download failed")
        elif status == "cancelled":
            self.jobs[job_id]["cancel_requested"] = True
            self.advance(job_id, "cancelled", "done")
        elif status == "running":
            self.advance(job_id, "running", "downloading" if not landed else "transcribing", 0.4)
        return job_id

    def land(self, job_id: str, filename: str = "talk.mp3") -> str:
        """Fill a URL job's file fields the way a landed download does; stage `preparing`."""
        job = self.jobs[job_id]
        job["filename"] = filename
        job["content_type"] = "audio/mpeg"
        job["size"] = 1024
        job["sha256"] = hashlib.sha256(filename.encode()).hexdigest()
        if job["status"] == "running":
            self.advance(job_id, "running", "preparing")
        return job_id

    def advance(
        self,
        job_id: str,
        status: str,
        stage: str | None = None,
        progress: float | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            job = self.jobs[job_id]
            job["status"] = status
            job["stage"] = stage or job["stage"]
            if progress is not None:
                job["progress"] = progress
            job["progress_detail"] = detail
            if status == "running" and job["started_at"] is None:
                job["started_at"] = now()
            if status in TERMINAL:
                job["completed_at"] = now()
                job["auto"] = None
            self._touch(job)

    def complete(self, job_id: str, segments: int | None = None, *, result: bool = True) -> None:
        """Finish the job; `result=False` leaves its `result` null, which the pin allows."""
        job = self.jobs[job_id]
        self._build_transcript(job, segments if segments is not None else self.segment_count)
        if not result:
            job["result"] = None
        self.advance(job_id, "complete", "done", 1.0)

    def fail(self, job_id: str, code: str, message: str) -> None:
        self.jobs[job_id]["error"] = {"code": code, "message": message}
        self.advance(job_id, "failed", "done")

    def delete_job(self, job_id: str) -> None:
        with self._lock:
            self.jobs.pop(job_id, None)

    # -- State ----------------------------------------------------------------------------

    def _touch(self, job: dict[str, Any]) -> None:
        job["revision"] += 1
        job["updated_at"] = now()

    def _insert(self, **kw: Any) -> str:
        job_id = uuid.uuid4().hex
        stamp = now()
        job = {
            "id": job_id, "status": "queued", "stage": "queued", "progress": 0.0,
            "progress_detail": None, "engine": kw["engine"], "language": kw["language"],
            "word_timestamps": kw["word_timestamps"], "options": kw["options"],
            "formats": kw["formats"], "filename": kw["filename"],
            "content_type": kw["content_type"], "size": kw["size"], "sha256": kw["sha256"],
            "url": kw.get("url"),
            "duration": None, "has_video": None, "result": None, "error": None,
            "cancel_requested": False, "created_at": stamp, "updated_at": stamp,
            "started_at": None, "completed_at": None, "revision": 0,
            "fingerprint": kw["fingerprint"], "auto": self.auto_run_s, "born": time.monotonic(),
            "segments": [], "text": "", "artifacts": {},
        }  # fmt: skip
        with self._lock:
            self.jobs[job_id] = job
            if kw["key"] is not None:
                self.keys[kw["key"]] = job_id
        return job_id

    def _tick(self, job: dict[str, Any]) -> None:
        """Move an auto-running job along by the time since it was submitted."""
        if job["auto"] is None or job["status"] in TERMINAL:
            return
        if job["cancel_requested"] and not self.cancel_completes:
            self.advance(job["id"], "cancelled", "done")
            return
        share = (time.monotonic() - job["born"]) / job["auto"]
        if job.get("url") is not None and job["filename"] is None:  # the link is still downloading
            if share < 0.3:
                target = ("running", "downloading", round(share / 0.3, 2))
                if (job["status"], job["stage"]) != target[:2]:
                    self.advance(job["id"], target[0], target[1], target[2])
                return
            self.land(job["id"])  # the download landed, so the file stages follow
        if share >= 1:
            failure = self.failing_files.get(job["filename"], self.auto_failure)
            if failure is not None:
                self.fail(job["id"], *failure)
            else:
                self.complete(job["id"])
            return
        if share < 0.1:
            target = ("queued", "queued", 0.0)
        elif share < 0.2:
            target = ("running", "preparing", 0.05)
        elif share < 0.9:
            target = ("running", "transcribing", round(0.1 + 0.8 * (share - 0.2) / 0.7, 2))
        else:
            target = ("running", "finalizing", 0.95)
        current = (job["status"], job["stage"], job["progress"])
        if target != current:
            detail = None
            if target[1] == "transcribing":
                detail = {"processed_seconds": round(60 * share, 2), "total_seconds": 60.0}
            self.advance(job["id"], target[0], target[1], target[2], detail=detail)

    def _build_transcript(self, job: dict[str, Any], count: int) -> None:
        segments: list[dict[str, Any]] = []
        text = ""
        for i in range(count):
            piece = self.segment_text.format(i=i + 1) + "."
            if text:
                text += " "
            start = len(text)
            text += piece
            words = None
            if job["word_timestamps"]:
                words, t = [], i * 5.0
                for w in piece.split(" "):
                    words.append({"text": w, "start_seconds": round(t, 3),
                                  "end_seconds": round(t + 0.4, 3), "probability": 0.9})  # fmt: skip
                    t += 0.45
            segments.append({
                "id": f"seg-{i + 1:06d}", "index": i, "start_seconds": i * 5.0,
                "end_seconds": i * 5.0 + 4.5, "text": piece, "char_start": start,
                "char_end": len(text), "speaker": None, "words": words,
            })  # fmt: skip
        duration = count * 5.0
        job["segments"], job["text"], job["duration"] = segments, text, duration
        stem = job["filename"] or ""
        job["has_video"] = stem.endswith((".mp4", ".webm", ".mkv", ".mov"))
        language = job["language"] or "en"
        transcript = {
            "schema_version": "1.0", "transcription_id": job["id"],
            "source": {"filename": job["filename"], "sha256": job["sha256"]},
            "engine": {"name": job["engine"], "provider": "http-stt-v1", "model": "base",
                       "model_version": "rev-1"},
            "language": language, "text": text, "segments": segments,
            "stats": {"segment_count": count, "word_count": len(text.split()),
                      "character_count": len(text)},
        }  # fmt: skip
        job["result"] = {
            "schema_version": "1.0", "language": language,
            "language_source": "requested" if job["language"] else "detected",
            "language_probability": None if job["language"] else 0.98,
            "duration_seconds": duration, "segment_count": count,
            "word_count": len(text.split()), "character_count": len(text),
            "engine": job["engine"], "model": "base", "model_version": "rev-1",
            "inference_seconds": 1.5,
            "features": {"segment_timestamps": "present",
                         "word_timestamps": "present" if job["word_timestamps"] else "not_requested",
                         "speaker_labels": "unsupported"},
            "warnings": ["the final segment ends 0.4 s after the audio"],
        }  # fmt: skip
        rendered = {
            "json": json.dumps(transcript, ensure_ascii=False),
            "txt": text + "\n",
            "srt": "".join(
                f"{n + 1}\n{_ts(s['start_seconds'])} --> {_ts(s['end_seconds'])}\n{s['text']}\n\n"
                for n, s in enumerate(segments)
            ),
            "vtt": "WEBVTT\n\n"
            + "".join(
                f"{s['id']}\n{_ts(s['start_seconds'], '.')} --> {_ts(s['end_seconds'], '.')}\n"
                f"{s['text']}\n\n"
                for s in segments
            ),
        }
        job["artifacts"] = {
            fmt: (body.encode(), now()) for fmt, body in rendered.items() if fmt in job["formats"]
        }

    def job_out(self, job: dict[str, Any]) -> dict[str, Any]:
        base = f"{PREFIX}/{job['id']}"
        complete = job["status"] == "complete"
        return {
            "id": job["id"], "status": job["status"], "stage": job["stage"],
            "progress": job["progress"], "progress_detail": job["progress_detail"],
            "engine": job["engine"], "language": job["language"],
            "word_timestamps": job["word_timestamps"], "options": job["options"],
            "formats": job["formats"],
            "source": {"filename": job["filename"], "content_type": job["content_type"],
                       "size_bytes": job["size"], "sha256": job["sha256"],
                       "duration_seconds": job["duration"], "has_video": job["has_video"],
                       "url": job.get("url")},
            "result": job["result"] if complete else None,
            "error": job["error"] if job["status"] == "failed" else None,
            "cancel_requested": job["cancel_requested"],
            "created_at": iso(job["created_at"]), "updated_at": iso(job["updated_at"]),
            "started_at": iso(job["started_at"]), "completed_at": iso(job["completed_at"]),
            "links": {"self": base, "events": f"{base}/events",
                      "transcript": f"{base}/transcript" if complete else None,
                      "segments": f"{base}/segments" if complete else None,
                      "artifacts": f"{base}/artifacts" if complete else None},
        }  # fmt: skip

    def _engine_out(self, name: str) -> dict[str, Any]:
        enabled = name in self.enabled
        state = (
            "disabled" if not enabled else "unavailable" if name in self.unavailable else "running"
        )
        return {
            "name": name, "provider": "http-stt-v1", "description": f"{name} (fake)",
            "enabled": enabled, "default": name == self.default_engine, "state": state,
            "health_error": f"connect to {ENGINE_URLS[name]} refused" if state == "unavailable" else None,
            "model": "base" if state == "running" else None,
            "model_version": "rev-1" if state == "running" else None,
            "capabilities": ENGINE_CAPS[name],
            "capabilities_source": "engine" if state == "running" else "declared",
        }  # fmt: skip

    # -- Helpers --------------------------------------------------------------------------

    def _reply(
        self, method: str, route: str, status: int, body: Any, headers: dict[str, str] | None = None
    ) -> JSONResponse:
        self.replies.append(Recorded(method, route, status, body))
        return JSONResponse(body, status_code=status, headers=headers)

    def _error(self, method: str, route: str, status: int, code: str, detail: str) -> JSONResponse:
        return self._reply(method, route, status, {"detail": detail, "code": code})

    def _guard(self, request: Request, route: str, *, admin: bool = False) -> Response | None:
        self.requests.append((request.method, route))
        for index, (failing, status, body) in enumerate(self.fail_next):
            if failing == route:
                del self.fail_next[index]
                if body is None:
                    return Response(status_code=status)
                return JSONResponse(body, status_code=status)
        presented = request.headers.get("x-api-key")
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            presented = auth[7:]
        if admin:
            if presented == self.admin_key and self.admin_key:
                return None
            if presented == self.api_key:
                return self._error(request.method, route, 403, "forbidden", "admin key required")
            return self._error(
                request.method, route, 401, "unauthorized", "missing or invalid API key"
            )
        if presented != self.api_key:
            return self._error(
                request.method, route, 401, "unauthorized", "missing or invalid API key"
            )
        return None

    def _job(self, request: Request, route: str) -> tuple[dict[str, Any] | None, Response | None]:
        job_id = request.path_params["job_id"]
        if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
            return None, self._reply(request.method, route, 422, {"detail": [
                {"loc": ["path", "job_id"], "msg": "String should match pattern", "type": "string_pattern_mismatch"}]})  # fmt: skip
        job = self.jobs.get(job_id)
        if job is None:
            return None, self._error(
                request.method, route, 404, "not_found", f"transcription {job_id} not found"
            )
        self._tick(job)
        return job, None

    def _completed(
        self, request: Request, route: str
    ) -> tuple[dict[str, Any] | None, Response | None]:
        job, refused = self._job(request, route)
        if refused is not None:
            return None, refused
        assert job is not None
        if job["status"] != "complete":
            return None, self._error(request.method, route, 409, "not_complete",
                                     f"transcription {job['id']} is {job['status']}")  # fmt: skip
        return job, None

    # -- Routes ---------------------------------------------------------------------------

    @property
    def app(self) -> Starlette:
        return Starlette(
            routes=[
                Route("/healthz", self.healthz, methods=["GET"]),
                Route("/readyz", self.readyz, methods=["GET"]),
                Route("/api/v1/version", self.version, methods=["GET"]),
                Route("/api/v1/capabilities", self.capabilities, methods=["GET"]),
                Route("/api/v1/engines", self.engines, methods=["GET", "PATCH"]),
                Route("/api/v1/engines/{name}", self.engine, methods=["GET"]),
                Route(PREFIX, self.transcriptions, methods=["GET", "POST"]),
                Route(PREFIX + "/from-url", self.from_url, methods=["POST"]),
                Route(PREFIX + "/{job_id}", self.job, methods=["GET", "DELETE"]),
                Route(PREFIX + "/{job_id}/cancel", self.cancel, methods=["POST"]),
                Route(PREFIX + "/{job_id}/events", self.events, methods=["GET"]),
                Route(PREFIX + "/{job_id}/transcript", self.transcript, methods=["GET"]),
                Route(PREFIX + "/{job_id}/segments", self.segments, methods=["GET"]),
                Route(PREFIX + "/{job_id}/artifacts", self.artifacts, methods=["GET"]),
                Route(PREFIX + "/{job_id}/artifacts/{fmt}", self.artifact, methods=["GET"]),
            ]
        )

    async def healthz(self, request: Request) -> Response:
        self.requests.append(("GET", "/healthz"))
        return self._reply("GET", "/healthz", 200, {"status": "ok", "version": "0.1.0"})

    async def readyz(self, request: Request) -> Response:
        self.requests.append(("GET", "/readyz"))
        return self._reply("GET", "/readyz", 200, {
            "status": "ready", "checks": {"database": "ok", "storage": "ok", "temporal": "ok"}})  # fmt: skip

    async def version(self, request: Request) -> Response:
        route = "/api/v1/version"
        self.requests.append(("GET", route))
        return self._reply("GET", route, 200, {
            "version": "0.1.0", "api_version": "v1", "transcript_schema_version": "1.0"})  # fmt: skip

    async def capabilities(self, request: Request) -> Response:
        route = "/api/v1/capabilities"
        if (refused := self._guard(request, route)) is not None:
            return refused
        return self._reply("GET", route, 200, {
            "api_version": "v1", "version": "0.1.0", "transcript_schema_version": "1.0",
            "engines": sorted(ENGINE_CAPS), "enabled_engines": list(self.enabled),
            "default_engine": self.default_engine, "artifact_formats": list(FORMATS),
            "upload": {"max_bytes": self.max_bytes,
                       "max_duration_seconds": self.max_duration_seconds,
                       "extensions": list(EXTENSIONS)},
            "url_ingestion": {"enabled": self.url_ingestion, "max_bytes": self.max_bytes,
                              "max_duration_seconds": self.max_duration_seconds},
        })  # fmt: skip

    async def engines(self, request: Request) -> Response:
        route = "/api/v1/engines"
        if (refused := self._guard(request, route, admin=request.method == "PATCH")) is not None:
            return refused
        if request.method == "PATCH":
            body = await request.json()
            unknown = set(body) - {"enabled_engines", "default_engine"}
            if unknown:
                return self._error(
                    "PATCH", route, 422, "validation_error", f"unknown fields {sorted(unknown)}"
                )
            enabled = body.get("enabled_engines") or list(self.enabled)
            default = body.get("default_engine") or self.default_engine
            if not set(enabled) <= set(ENGINE_CAPS) or default not in enabled:
                return self._error("PATCH", route, 422, "validation_error",
                                   "the default engine must be installed and enabled")  # fmt: skip
            self.enabled, self.default_engine = list(enabled), default
        out = {
            "default_engine": self.default_engine,
            "enabled_engines": list(self.enabled),
            "engines": [self._engine_out(name) for name in sorted(ENGINE_CAPS)],
        }
        return self._reply(request.method, route, 200, out)

    async def engine(self, request: Request) -> Response:
        route = "/api/v1/engines/{name}"
        if (refused := self._guard(request, route)) is not None:
            return refused
        name = request.path_params["name"]
        if name not in ENGINE_CAPS:
            return self._error("GET", route, 404, "not_found", f"engine {name} not found")
        return self._reply("GET", route, 200, self._engine_out(name))

    async def transcriptions(self, request: Request) -> Response:
        if (refused := self._guard(request, PREFIX)) is not None:
            return refused
        if request.method == "POST":
            return await self._submit(request)
        try:
            limit = int(request.query_params.get("limit", 50))
            offset = int(request.query_params.get("offset", 0))
        except ValueError:
            limit = -1
        status = request.query_params.get("status")
        if not 1 <= limit <= 200 or offset < 0 or (status is not None and status not in
                                                   ("queued", "running", "complete", "failed", "cancelled")):  # fmt: skip
            return self._reply("GET", PREFIX, 422, {"detail": [
                {"loc": ["query", "limit"], "msg": "invalid query", "type": "value_error"}]})  # fmt: skip
        for job in list(self.jobs.values()):
            self._tick(job)
        jobs = sorted(self.jobs.values(), key=lambda j: j["created_at"], reverse=True)
        if status:
            jobs = [j for j in jobs if j["status"] == status]
        items = [self.job_out(j) for j in jobs[offset : offset + limit]]
        return self._reply("GET", PREFIX, 200, {"total": len(jobs), "limit": limit,
                                                "offset": offset, "items": items})  # fmt: skip

    def _gate(self, fields: dict[str, str]) -> dict[str, Any]:
        """The submission gate, run when the file part starts (fields before the file)."""
        allowed = {"engine", "language", "word_timestamps", "formats", "options"}
        if set(fields) - allowed:
            raise _Rejected(
                422, "validation_error", f"unknown form field(s) {sorted(set(fields) - allowed)}"
            )
        language = (fields.get("language") or "").strip().lower() or None
        language = None if language == "auto" else language
        wt = fields.get("word_timestamps", "false").strip().lower() in ("true", "1", "yes", "on")
        raw = [f.strip().lower() for f in (fields.get("formats") or "").split(",") if f.strip()]
        if set(raw) - set(FORMATS):
            raise _Rejected(
                422, "validation_error", f"unknown format(s) {sorted(set(raw) - set(FORMATS))}"
            )
        wanted = set(raw) or set(FORMATS)
        formats = [f for f in FORMATS if f in wanted or f == "json"]
        options = json.loads(fields["options"]) if fields.get("options", "").strip() else {}
        engine = (fields.get("engine") or "").strip() or self.default_engine
        if engine not in ENGINE_CAPS:
            raise _Rejected(422, "validation_error", f"unknown engine {engine!r}")
        if engine not in self.enabled:
            raise _Rejected(409, "engine_disabled", f"engine {engine!r} is disabled")
        if engine in self.unavailable:
            raise _Rejected(503, "engine_unavailable",
                            f"engine {engine!r} is unavailable: connect to {ENGINE_URLS[engine]} refused")  # fmt: skip
        caps = ENGINE_CAPS[engine]
        if language is None and not caps["language_detection"]:
            raise _Rejected(
                422,
                "unsupported_capability",
                f"engine {engine!r} cannot detect the language; set language",
            )
        if language is not None and language not in caps["languages"]:
            raise _Rejected(
                422,
                "unsupported_capability",
                f"engine {engine!r} does not support language {language!r}",
            )
        if wt and not caps["word_timestamps"]:
            raise _Rejected(
                422, "unsupported_capability", f"engine {engine!r} does not produce word timestamps"
            )
        if set(options) - set(caps["options"]):
            raise _Rejected(
                422, "unsupported_capability", f"engine {engine!r} does not support options"
            )
        return {"engine": engine, "language": language, "word_timestamps": wt,
                "formats": formats, "options": options}  # fmt: skip

    async def _submit(self, request: Request) -> Response:
        """A streamed multipart parse, like the backend's: fields first, then the file."""
        key = request.headers.get("idempotency-key")
        if self.drop_before_store > 0:
            self.drop_before_store -= 1
            async for _ in request.stream():
                pass
            return Response("Bad Gateway", status_code=502)
        content_type, params = parse_options_header(request.headers.get("content-type"))
        boundary = params.get(b"boundary")
        if content_type != b"multipart/form-data" or not boundary:
            return self._error(
                "POST", PREFIX, 422, "validation_error", "expected a multipart/form-data body"
            )
        state: dict[str, Any] = {"fields": {}, "headers": {}, "part": None, "buf": b"", "file": False,
                                 "head": b"", "size": 0, "hash": hashlib.sha256(), "accepted": None,
                                 "error": None, "done": False, "filename": None, "hf": b"", "hv": b"",
                                 "file_done": False}  # fmt: skip

        def on_part_begin() -> None:
            state["headers"], state["buf"], state["file"] = {}, b"", False

        def on_header_field(data: bytes, start: int, end: int) -> None:
            state["hf"] += data[start:end]

        def on_header_value(data: bytes, start: int, end: int) -> None:
            state["hv"] += data[start:end]

        def on_header_end() -> None:
            state["headers"][state["hf"].lower()] = state["hv"]
            state["hf"], state["hv"] = b"", b""

        def on_headers_finished() -> None:
            _, p = parse_options_header(state["headers"].get(b"content-disposition"))
            state["part"] = p.get(b"name", b"").decode()
            if state["file_done"]:
                raise _Rejected(422, "validation_error", "send form fields before the file part")
            if b"filename" in p:
                name = p[b"filename"].decode("utf-8", "replace")
                if not name or "/" in name or "\\" in name or ".." in name:
                    raise _Rejected(422, "unsupported_media", "unsafe upload filename")
                if not name.lower().endswith(EXTENSIONS):
                    raise _Rejected(
                        422, "unsupported_media", "file name must end with a media extension"
                    )
                state["filename"], state["file"] = name, True
                state["accepted"] = self._gate(dict(state["fields"]))
                state["ctype"] = (state["headers"].get(b"content-type") or b"").decode() or None
                self.submissions.append({"fields": dict(state["fields"]), "filename": name,
                                         "key": key, "size": 0})  # fmt: skip

        def on_part_data(data: bytes, start: int, end: int) -> None:
            chunk = data[start:end]
            if not state["file"]:
                state["buf"] += chunk
                return
            state["size"] += len(chunk)
            self.submissions[-1]["size"] = state["size"]
            if state["size"] > self.max_bytes:
                raise _Rejected(
                    413, "payload_too_large", f"upload exceeds the {self.max_bytes}-byte limit"
                )
            if len(state["head"]) < 16:
                state["head"] += chunk[: 16 - len(state["head"])]
                if len(state["head"]) >= 16 and media_kind(state["head"]) is None:
                    raise _Rejected(
                        422, "unsupported_media", "file is not a supported audio or video format"
                    )
            state["hash"].update(chunk)

        def on_part_end() -> None:
            if state["file"]:
                state["file_done"] = True
            elif state["part"]:
                state["fields"][state["part"]] = state["buf"].decode()

        def on_end() -> None:
            state["done"] = True

        parser = MultipartParser(boundary, {
            "on_part_begin": on_part_begin, "on_part_data": on_part_data, "on_part_end": on_part_end,
            "on_header_field": on_header_field, "on_header_value": on_header_value,
            "on_header_end": on_header_end, "on_headers_finished": on_headers_finished,
            "on_end": on_end})  # fmt: skip
        try:
            async for chunk in request.stream():
                parser.write(chunk)
            parser.finalize()
            if not state["file_done"] or not state["done"]:
                raise _Rejected(422, "unsupported_media", "missing file field 'file'")
            if 0 < len(state["head"]) < 16 and media_kind(state["head"]) is None:
                raise _Rejected(
                    422, "unsupported_media", "file is not a supported audio or video format"
                )
        except _Rejected as exc:
            return self._error("POST", PREFIX, exc.status, exc.code, exc.detail)
        accepted = state["accepted"]
        sha = state["hash"].hexdigest()
        fingerprint = json.dumps({**accepted, "source": sha}, sort_keys=True, separators=(",", ":"))
        if key is not None and key in self.keys and self.keys[key] in self.jobs:
            job = self.jobs[self.keys[key]]
            if job["fingerprint"] != fingerprint:
                return self._error("POST", PREFIX, 409, "idempotency_conflict",
                                   "this Idempotency-Key was already used for a different request")  # fmt: skip
            self._tick(job)
            return self._reply("POST", PREFIX, 200, self.job_out(job),
                               headers={"Idempotent-Replayed": "true", "Location": f"{PREFIX}/{job['id']}"})  # fmt: skip
        job_id = self._insert(filename=state["filename"], content_type=state.get("ctype"),
                              size=state["size"], sha256=sha, key=key, fingerprint=fingerprint,
                              **accepted)  # fmt: skip
        if self.lose_replies > 0:
            self.lose_replies -= 1
            return Response("Internal Server Error", status_code=500)
        return self._reply("POST", PREFIX, 202, self.job_out(self.jobs[job_id]),
                           headers={"Location": f"{PREFIX}/{job_id}"})  # fmt: skip

    @staticmethod
    def _validate_url(url: str) -> str:
        """The backend's `normalize_submission_url`: the canonical link, or a rejection (422)."""
        stripped = url.strip()
        if not 1 <= len(stripped) <= 2048:
            raise _Rejected(422, "validation_error", "the url must be 1-2048 characters")
        try:
            parts = urlsplit(stripped)
        except ValueError as exc:
            raise _Rejected(422, "validation_error", f"the url is not parseable: {exc}") from exc
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise _Rejected(422, "validation_error", "the url scheme must be http or https")
        if parts.username or parts.password:
            raise _Rejected(422, "validation_error", "the url must not carry credentials")
        host = parts.hostname
        if not host:
            raise _Rejected(422, "validation_error", "the url must have a host")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
            or (
                address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10")
            )  # fmt: skip
        ):
            raise _Rejected(422, "validation_error", "the url must not name a private address")
        port = f":{parts.port}" if parts.port else ""
        netloc = f"{host.lower()}{port}"  # the scheme and host are lowercased, the fragment dropped
        path = parts.path or "/"
        return f"{scheme}://{netloc}{path}" + (f"?{parts.query}" if parts.query else "")

    async def from_url(self, request: Request) -> Response:
        """`POST /from-url`: the backend downloads the link itself; mirrors the pin's checks."""
        route = PREFIX + "/from-url"
        if (refused := self._guard(request, route)) is not None:
            return refused
        if self.drop_before_store > 0:
            self.drop_before_store -= 1
            await request.body()
            return Response("Bad Gateway", status_code=502)
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("url"), str):
            return self._error("POST", route, 422, "validation_error", "url is required")
        unknown = set(body) - {"url", "engine", "language", "word_timestamps", "formats", "options"}
        if unknown:
            return self._error("POST", route, 422, "validation_error",
                               f"unknown field(s) {sorted(unknown)}")  # fmt: skip
        if not self.url_ingestion:
            return self._error("POST", route, 409, "ingestion_disabled",
                               "URL ingestion is turned off on this backend")  # fmt: skip
        try:
            normalized = self._validate_url(body["url"])
        except _Rejected as exc:
            return self._error("POST", route, exc.status, exc.code, exc.detail)
        form: dict[str, str] = {
            "word_timestamps": "true" if body.get("word_timestamps") else "false"
        }
        for name in ("engine", "language"):
            if body.get(name) is not None:
                form[name] = str(body[name])
        if body.get("formats") is not None:
            form["formats"] = ",".join(str(f) for f in body["formats"])
        if body.get("options") is not None:
            form["options"] = json.dumps(body["options"])
        try:
            accepted = self._gate(form)
        except _Rejected as exc:
            return self._error("POST", route, exc.status, exc.code, exc.detail)
        fingerprint = json.dumps({**accepted, "url": normalized}, sort_keys=True,
                                 separators=(",", ":"))  # fmt: skip
        key = request.headers.get("idempotency-key")
        # Count every received submission (the insert and a replayed resend alike), like the file path.
        self.url_submissions.append({"url": body["url"].strip(), **accepted, "key": key})
        if key is not None and key in self.keys and self.keys[key] in self.jobs:
            job = self.jobs[self.keys[key]]
            if job["fingerprint"] != fingerprint:
                return self._error("POST", route, 409, "idempotency_conflict",
                                   "this Idempotency-Key was already used for a different request")  # fmt: skip
            self._tick(job)
            return self._reply("POST", route, 200, self.job_out(job),
                               headers={"Idempotent-Replayed": "true",
                                        "Location": f"{PREFIX}/{job['id']}"})  # fmt: skip
        job_id = self._insert(filename=None, content_type=None, size=None, sha256=None,
                               url=body["url"].strip()[:2048], key=key, fingerprint=fingerprint,
                               **accepted)  # fmt: skip
        if self.lose_replies > 0:
            self.lose_replies -= 1
            return Response("Internal Server Error", status_code=500)
        return self._reply("POST", route, 202, self.job_out(self.jobs[job_id]),
                           headers={"Location": f"{PREFIX}/{job_id}"})  # fmt: skip

    async def job(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._job(request, route)
        if refused is not None:
            return refused
        assert job is not None
        if request.method == "DELETE":
            if job["status"] not in TERMINAL:
                return self._error(
                    "DELETE",
                    route,
                    409,
                    "job_active",
                    f"transcription {job['id']} is {job['status']}",
                )
            self.delete_job(job["id"])
            return Response(status_code=204)
        return self._reply("GET", route, 200, self.job_out(job))

    async def cancel(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}/cancel"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._job(request, route)
        if refused is not None:
            return refused
        assert job is not None
        if job["status"] in TERMINAL:
            return self._error(
                "POST", route, 409, "job_terminal", f"transcription {job['id']} is {job['status']}"
            )
        job["cancel_requested"] = True
        self._touch(job)
        if job["auto"] is None:  # a manually driven job stops at once (unless it was too late)
            if self.cancel_completes:
                self.complete(job["id"])
            else:
                self.advance(job["id"], "cancelled", "done")
        return self._reply("POST", route, 202, self.job_out(job))

    async def events(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}/events"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._job(request, route)
        if refused is not None:
            return refused
        assert job is not None
        job_id = job["id"]

        def frame(event: str, body: dict[str, Any], revision: int) -> str:
            # Each frame's data is the GET body: record it for the contract check.
            self.replies.append(Recorded("GET", PREFIX + "/{job_id}", 200, body))
            return f"id: {revision}\nevent: {event}\ndata: {json.dumps(body)}\n\n"

        async def frames() -> AsyncIterator[str]:
            yield "retry: 3000\n\n"
            current = self.jobs.get(job_id)
            if current is None:
                yield f'event: deleted\ndata: {{"id": "{job_id}"}}\n\n'
                return
            revision = current["revision"]
            yield frame("snapshot", self.job_out(current), revision)
            if current["status"] in TERMINAL:
                return
            if self.break_streams:
                raise RuntimeError("the stream broke")  # uvicorn drops the connection
            quiet = time.monotonic()
            while True:
                await asyncio.sleep(self.sse_poll_s)
                current = self.jobs.get(job_id)
                if current is None:
                    yield f'event: deleted\ndata: {{"id": "{job_id}"}}\n\n'
                    return
                self._tick(current)
                if current["revision"] != revision:
                    revision, quiet = current["revision"], time.monotonic()
                    yield frame("update", self.job_out(current), revision)
                    if current["status"] in TERMINAL:
                        return
                elif time.monotonic() - quiet >= self.keepalive_s:
                    quiet = time.monotonic()
                    yield ": keepalive\n\n"

        return StreamingResponse(frames(), media_type="text/event-stream")

    async def transcript(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}/transcript"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._completed(request, route)
        if refused is not None:
            return refused
        assert job is not None
        body = job["artifacts"].get("json", (json.dumps({"text": job["text"]}).encode(), None))[0]
        return Response(body, media_type="application/json")

    async def segments(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}/segments"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._completed(request, route)
        if refused is not None:
            return refused
        assert job is not None
        q = request.query_params
        offset, limit = int(q.get("offset", 0)), int(q.get("limit", 100))
        start = float(q["start_seconds"]) if "start_seconds" in q else None
        end = float(q["end_seconds"]) if "end_seconds" in q else None
        words = q.get("include_words", "true").lower() in ("true", "1")
        if not 1 <= limit <= 1000 or offset < 0:
            return self._reply("GET", route, 422, {"detail": [
                {"loc": ["query", "limit"], "msg": "out of range", "type": "value_error"}]})  # fmt: skip
        if start is not None and end is not None and end <= start:
            return self._error(
                "GET",
                route,
                422,
                "validation_error",
                "end_seconds must be greater than start_seconds",
            )
        chosen = [
            s for s in job["segments"]
            if (start is None or s["end_seconds"] > start) and (end is None or s["start_seconds"] < end)
        ]  # fmt: skip
        page = chosen[offset : offset + limit]
        items = [{**s, "words": s["words"] if words else None} for s in page]
        next_offset = offset + len(page) if offset + len(page) < len(chosen) else None
        return self._reply("GET", route, 200, {"total": len(chosen), "offset": offset,
                                               "limit": limit, "next_offset": next_offset,
                                               "items": items})  # fmt: skip

    async def artifacts(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}/artifacts"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._completed(request, route)
        if refused is not None:
            return refused
        assert job is not None
        out = [
            {"format": fmt, "content_type": CONTENT_TYPES[fmt], "size_bytes": len(body),
             "sha256": hashlib.sha256(body).hexdigest(), "created_at": iso(made),
             "url": f"{PREFIX}/{job['id']}/artifacts/{fmt}"}
            for fmt, (body, made) in job["artifacts"].items()
        ]  # fmt: skip
        return self._reply("GET", route, 200, out)

    async def artifact(self, request: Request) -> Response:
        route = PREFIX + "/{job_id}/artifacts/{fmt}"
        if (refused := self._guard(request, route)) is not None:
            return refused
        job, refused = self._completed(request, route)
        if refused is not None:
            return refused
        assert job is not None
        fmt = request.path_params["fmt"]
        if fmt not in FORMATS:
            return self._reply("GET", route, 422, {"detail": [
                {"loc": ["path", "fmt"], "msg": "bad format", "type": "enum"}]})  # fmt: skip
        if fmt not in job["artifacts"]:
            return self._error("GET", route, 404, "not_found", f"no {fmt} artifact")
        body = job["artifacts"][fmt][0]
        if self.corrupt_artifacts:
            body = body[:-1] + b"#"
        headers = {
            "ETag": f'"{hashlib.sha256(body).hexdigest()}"',
            "Accept-Ranges": "bytes",
            "Content-Disposition": f'attachment; filename="{job["filename"].rsplit(".", 1)[0]}.{fmt}"',
        }
        wanted = request.headers.get("range", "")
        if wanted.startswith("bytes="):
            start_s, _, end_s = wanted[6:].partition("-")
            start = int(start_s or 0)
            end = min(int(end_s) if end_s else len(body) - 1, len(body) - 1)
            if start >= len(body):
                return Response(status_code=416, headers={"Content-Range": f"bytes */{len(body)}"})
            headers["Content-Range"] = f"bytes {start}-{end}/{len(body)}"
            return Response(
                body[start : end + 1],
                status_code=206,
                media_type=CONTENT_TYPES[fmt],
                headers=headers,
            )
        return Response(body, media_type=CONTENT_TYPES[fmt], headers=headers)


def _ts(seconds: float, sep: str = ",") -> str:
    ms = round(seconds * 1000)
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"
