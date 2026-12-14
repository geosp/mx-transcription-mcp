"""`describe_backend`, and the capability pre-check every submission passes before any upload.

The pre-check mirrors the backend's submission gate (mx-transcription
`transcription/capabilities.py::check_request` and `api/transcriptions.py::parse_fields` at
7b50f16) against the engine's live capabilities from `GET /api/v1/engines`, so a request the
backend would refuse is reported `invalid` (or `engine_disabled` / `engine_unavailable`)
before a byte of media moves. The backend checks again; this is only the early answer.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..backend.client import BackendClient
from ..backend.errors import BackendError, Category, scrub
from ..backend.models import (
    ARTIFACT_FORMATS,
    Capabilities,
    EngineCapabilities,
    EngineOut,
    EnginesOut,
    OptionSpec,
    SubmitFields,
)
from ..backend.sse import MAX_WAIT_S
from ..config import AppConfig
from .common import TaskError
from .transcripts import DEFAULT_CHARS, MAX_CHARS, MAX_SEGMENTS

# The backend's own filename rules (mx-transcription `media/sniff.py::check_filename`).
_UNSAFE_NAME_CHARS = ("/", "\\", "\x00")


@dataclass
class Checked:
    """A request that passed the pre-check, with what the backend said about it."""

    fields: SubmitFields
    engine: EngineOut
    capabilities: Capabilities


def normalize_language(language: str | None) -> str | None:
    value = (language or "").strip().lower() or None
    if value == "auto":
        return None
    if value is not None and not (2 <= len(value) <= 3 and value.isalpha()):
        raise TaskError(
            Category.INVALID, "language must be an ISO 639-1 code such as 'es', or 'auto'"
        )
    return value


def normalize_formats(formats: Sequence[str] | None, offered: Sequence[str]) -> list[str]:
    """The backend's order (json, txt, srt, vtt), with json always in it."""
    wanted = {f.strip().lower() for f in (formats or []) if f.strip()}
    unknown = sorted(wanted - set(ARTIFACT_FORMATS))
    if unknown:
        raise TaskError(
            Category.INVALID,
            f"unknown format(s) {unknown}; choose from {', '.join(ARTIFACT_FORMATS)}",
        )
    missing = sorted(wanted - set(offered))
    if missing:
        raise TaskError(Category.INVALID, f"the backend doesn't produce {missing}")
    wanted = wanted or set(ARTIFACT_FORMATS)
    return [f for f in ARTIFACT_FORMATS if f in wanted or f == "json"]


def _check_option(name: str, spec: OptionSpec, value: Any) -> None:
    def fail(reason: str) -> TaskError:
        return TaskError(Category.INVALID, f"option {name!r} {reason}")

    if spec.type == "boolean":
        if not isinstance(value, bool):
            raise fail("must be a boolean")
        return
    if spec.type == "string":
        if not isinstance(value, str):
            raise fail("must be a string")
        if spec.max_length is not None and len(value) > spec.max_length:
            raise fail(f"must be at most {spec.max_length} characters")
        return
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise fail(f"must be a{'n integer' if spec.type == 'integer' else ' number'}")
    if spec.type == "integer" and not isinstance(value, int):
        raise fail("must be an integer")
    if spec.minimum is not None and value < spec.minimum:
        raise fail(f"must be at least {spec.minimum:g}")
    if spec.maximum is not None and value > spec.maximum:
        raise fail(f"must be at most {spec.maximum:g}")


def check_request(engine: str, caps: EngineCapabilities, fields: SubmitFields) -> None:
    """Refuse what the engine can't do, naming the first unsupported part."""
    if fields.language is None:
        if not caps.language_detection:
            raise TaskError(
                Category.INVALID,
                f"engine {engine!r} cannot detect the language; set language to one of its "
                "languages (describe_backend lists them)",
            )
    elif fields.language not in caps.languages:
        raise TaskError(
            Category.INVALID,
            f"engine {engine!r} does not support language {fields.language!r}; "
            "describe_backend lists its languages",
        )
    if fields.word_timestamps and not caps.word_timestamps:
        raise TaskError(Category.INVALID, f"engine {engine!r} does not produce word timestamps")
    unknown = sorted(set(fields.options) - set(caps.options))
    if unknown:
        allowed = ", ".join(sorted(caps.options)) or "none"
        raise TaskError(
            Category.INVALID,
            f"engine {engine!r} does not support options {unknown}; allowed: {allowed}",
        )
    for name, value in fields.options.items():
        _check_option(name, caps.options[name], value)


def resolve_engine(engines: EnginesOut, requested: str | None) -> EngineOut:
    """The named engine, or the default; it must be enabled and running now."""
    name = (requested or "").strip() or engines.default_engine
    engine = engines.get(name)
    if engine is None:
        installed = ", ".join(e.name for e in engines.engines)
        raise TaskError(Category.INVALID, f"unknown engine {name!r}; installed: {installed}")
    if not engine.enabled:
        raise TaskError(
            Category.ENGINE_DISABLED,
            f"engine {name!r} is disabled; enabled: {', '.join(engines.enabled_engines)}",
        )
    if engine.state != "running":
        raise TaskError(
            Category.ENGINE_UNAVAILABLE,
            f"engine {name!r} is not answering its health check; nothing was sent",
        )
    return engine


def check_media_name(name: str, extensions: Sequence[str]) -> None:
    """The file name the backend will see: no separators or `..`, and an allowed extension."""
    if (
        not name
        or len(name) > 255
        or ".." in name
        or any(c in name for c in _UNSAFE_NAME_CHARS)
        or any(c in name for c in '"\r\n')
    ):
        raise TaskError(Category.INVALID, f"{name[:80]!r} isn't a file name the backend accepts")
    allowed = tuple(e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions)
    if not name.lower().endswith(allowed):
        raise TaskError(
            Category.INVALID,
            f"{name[:80]!r} isn't a supported audio or video file; extensions: "
            f"{', '.join(sorted(allowed))}",
        )


async def check_submission(
    api: BackendClient,
    *,
    engine: str | None,
    language: str | None,
    word_timestamps: bool,
    formats: Sequence[str] | None,
    options: Mapping[str, Any] | None,
    before_engine: Callable[[Capabilities], None] | None = None,
) -> Checked:
    """Read capabilities and engines, normalize the request as the backend does, and check it.

    `before_engine`, if given, runs on the capabilities right after they are read and before the
    engine is chosen, so a submission whose route the backend can't serve is refused first (R5, R6).
    """  # fmt: skip
    if options is not None and not isinstance(options, Mapping):
        raise TaskError(Category.INVALID, "options must be a JSON object")
    capabilities, engines = await asyncio.gather(api.capabilities(), api.engines())
    if before_engine is not None:
        before_engine(capabilities)
    chosen = resolve_engine(engines, engine)
    fields = SubmitFields(
        engine=chosen.name,
        language=normalize_language(language),
        word_timestamps=bool(word_timestamps),
        formats=normalize_formats(formats, capabilities.artifact_formats),
        options=dict(options or {}),
    )
    check_request(chosen.name, chosen.capabilities, fields)
    return Checked(fields, chosen, capabilities)


def engine_view(engine: EngineOut) -> dict[str, Any]:
    caps = engine.capabilities
    return {
        "name": engine.name,
        "state": engine.state,
        "enabled": engine.enabled,
        "default": engine.default,
        "description": engine.description,
        "model": engine.model,
        "model_version": engine.model_version,
        "health_error": scrub(engine.health_error) if engine.health_error else None,
        "capabilities_source": engine.capabilities_source,
        "capabilities": {
            "languages": caps.languages,
            "language_detection": caps.language_detection,
            "word_timestamps": caps.word_timestamps,
            "segment_timestamps": caps.segment_timestamps,
            "speaker_diarization": caps.speaker_diarization,
            "translation": caps.translation,
            "progress_events": caps.progress_events,
            "max_audio_seconds": caps.max_audio_seconds,
            "options": {
                name: spec.model_dump(exclude_defaults=True) for name, spec in caps.options.items()
            },
        },
    }


def server_view(config: AppConfig, http: bool) -> dict[str, Any]:
    """This server's own settings, as describe_backend reports them."""
    mxt = config.mxt
    return {
        "transport": config.server.transport,
        "files": (
            "upload links (transcribe_media file_names) and download links"
            if http
            else f"local paths inside {len(mxt.file_roots)} configured root folder(s); "
            "artifacts saved under the output folder"
        ),
        "max_wait_s": int(MAX_WAIT_S),
        "transcript_limits": {
            "max_segments_per_reply": MAX_SEGMENTS,
            "default_chars_per_reply": DEFAULT_CHARS,
            "max_chars_per_reply": MAX_CHARS,
        },
        "delete_tool": mxt.enable_delete_tools,
        "admin_tool": mxt.enable_admin_tools,
        "shared_visibility": "every client of this server shares one backend key and sees "
        "every transcription",
    }


async def describe_backend(api: BackendClient) -> dict[str, Any]:
    """Versions, readiness, limits and every engine, read in parallel."""
    version, capabilities, engines = await asyncio.gather(
        api.version(), api.capabilities(), api.engines()
    )
    try:
        readiness = await api.readiness()
        ready: dict[str, Any] = {"status": readiness.status, "checks": readiness.checks}
    except BackendError:
        ready = {"status": "unknown", "checks": {}}
    ingestion = capabilities.url_ingestion
    return {
        "version": version.version,
        "api_version": version.api_version,
        "transcript_schema_version": version.transcript_schema_version,
        "ready": ready,
        "default_engine": engines.default_engine,
        "enabled_engines": engines.enabled_engines,
        "artifact_formats": capabilities.artifact_formats,
        "upload": {
            "max_bytes": capabilities.upload.max_bytes,
            "max_duration_seconds": capabilities.upload.max_duration_seconds,
            "extensions": capabilities.upload.extensions,
        },
        "url_ingestion": (
            None
            if ingestion is None
            else {
                "enabled": ingestion.enabled,
                "max_bytes": ingestion.max_bytes,
                "max_duration_seconds": ingestion.max_duration_seconds,
            }
        ),
        "engines": [engine_view(e) for e in engines.engines],
    }
