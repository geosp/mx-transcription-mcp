"""Every tool's reply as a model: what the builders must produce and what the tools advertise.

A model lists a reply's keys exactly as the builders set them (notes.md#audit):

- A key that is always present is required; one that is always present but may be null is
  required with `X | None`; a key present only in some replies is optional and typed
  `X | Absent`, which keeps `null` out of its schema. Dumps use `exclude_unset`, so an absent
  key stays absent.
- Models forbid undeclared keys and validate strictly, so a builder can't emit a stray key or a
  coerced value: the dump equals what the builder passed (notes.md#d3).
- Numbers copied from the backend are `int | float`: `60` stays `60`, never `60.0`.
- Only vocabularies the backend client already enforces, or this server's own, are enumerated;
  open ones stay strings with the known values in the description (notes.md#d5).
- A shape that varies per call (`get_work_status` by status, `get_transcript` by mode, an upload
  file's result by status) is one flat model plus `if`/`then` clauses that require each
  branch's keys and forbid the other branches' (notes.md#d4). `output_schema()` gives the
  schema a tool advertises: self-contained and open to added keys.

Not to be confused with `backend/models.py`, the backend contract's models.
"""

from __future__ import annotations

from functools import cache
from typing import Any, Literal, TypeAlias, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    ValidationInfo,
    create_model,
    field_validator,
)
from pydantic.json_schema import SkipJsonSchema

from .backend.models import JobStatus
from .files.links import UploadStatus

Absent: TypeAlias = SkipJsonSchema[None]
"""For a key present only in some replies: optional, and never `null` in the schema."""

Number: TypeAlias = int | float
"""A number copied from the backend, kept as it came: `60` stays `60`."""

EngineState = Literal["disabled", "running", "unavailable"]
CapabilitiesSource = Literal["engine", "declared"]
OptionType = Literal["integer", "number", "boolean", "string"]
CategoryName = Literal[
    "invalid", "not_found", "not_ready", "conflict", "engine_disabled", "engine_unavailable",
    "too_large", "backend_auth", "backend_unavailable", "backend_incompatible", "outcome_unknown",
]  # fmt: skip
WorkStatus = Literal[JobStatus, Literal["not_found", "deleted"]]
Mode = Literal["segments", "text"]

TIME = "an ISO 8601 time in UTC"
REF = "the transcription's ref, transcription:<id>, which the other tools take"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    @field_validator("*")
    @classmethod
    def _absent_is_never_null(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None and info.field_name in _absent_fields(cls):
            raise ValueError(f"leave {info.field_name} out rather than null")
        return value


@cache
def _absent_fields(model: type[BaseModel]) -> frozenset[str]:
    """The fields typed `X | Absent`: set or left out, never null."""
    return frozenset(n for n, f in model.model_fields.items() if Absent in get_args(f.annotation))


def dump(model: type[BaseModel], fields: dict[str, Any]) -> dict[str, Any]:
    """`fields` checked against `model` and dumped: exactly the keys given, no value coerced.

    Validation is strict, so the dump equals `fields`: text built from `fields` describes the
    structured content exactly. A stray key, a missing one, a wrong type or a null where a key
    should be left out raises `ValidationError`.
    """
    return model.model_validate(fields).model_dump(mode="json", exclude_unset=True)


def refused_keys(exc: ValidationError) -> list[str]:
    """The top-level keys a model refused, never their values: safe to log, and enough to find
    what drifted. Deeper path parts are left out: they can be names a client chose (file names).
    """
    return sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})


@cache
def _field_adapter(model: type[BaseModel], name: str) -> TypeAdapter[Any]:
    annotation = model.model_fields[name].annotation
    assert annotation is not None
    return TypeAdapter(annotation, config=ConfigDict(strict=True))


def fits(model: type[BaseModel], name: str, value: Any) -> bool:
    """Whether `value` has the type `model` declares for `name`, without coercion.

    Builders use it to leave out a value from the backend's open `result` that the reply model
    wouldn't accept (notes.md#d5), instead of failing the reply.
    """
    if value is None and name in _absent_fields(model):
        return False
    try:
        _field_adapter(model, name).validate_python(value)
    except ValidationError:
        return False
    return True


class _Replied(_Model):
    message: str = Field(
        description="The reply as a person reads it, ending with 'Next action: …'; the same "
        "text as the reply's text block"
    )
    next_action: str = Field(description="What to do next")


def _one_of_keys(keys: list[str]) -> dict[str, Any]:
    return {"anyOf": [{"required": [key]} for key in keys]}


def _branch(key: str, values: list[str], require: list[str], forbid: list[str]) -> dict[str, Any]:
    """`if key is one of values then require these keys and none of those`."""
    test: dict[str, Any] = {"const": values[0]} if len(values) == 1 else {"enum": values}
    then: dict[str, Any] = {}
    if require:
        then["required"] = require
    if forbid:
        then["not"] = _one_of_keys(forbid)
    return {"if": {"properties": {key: test}, "required": [key]}, "then": then}


def _branches(key: str, marks: dict[str, str], require: dict[str, list[str]] | None = None) -> Any:
    """A `json_schema_extra` with one `_branch` clause per value of `key`, from the model's fields.

    `marks` maps each value to the start of the descriptions of the keys only that value's
    replies carry ("Text mode:", "Done:"): those keys are forbidden in every other branch. A
    branch requires its keys in `require`, or else all of them. Read from the fields when the
    schema is built, so a key added to one branch is forbidden in the others.
    """

    def extra(schema: dict[str, Any], model: type[BaseModel]) -> None:
        own = {
            value: [n for n, f in model.model_fields.items() if (f.description or "").startswith(m)]
            for value, m in marks.items()
        }
        schema["allOf"] = [
            _branch(
                key,
                [value],
                (require or {}).get(value, keys),
                [k for other, ks in own.items() if other != value for k in ks],
            )
            for value, keys in own.items()
        ]

    return extra


def _keys(model: type[BaseModel], *, required: bool) -> list[str]:
    return [name for name, f in model.model_fields.items() if f.is_required() == required]


# -- Jobs ------------------------------------------------------------------------------------


class JobSource(_Model):
    """What the backend stored: an uploaded file, or a link whose download may not have landed."""

    filename: str | None = Field(
        description="The file's name as uploaded; null for a link whose download hasn't landed"
    )
    size_bytes: int | None = Field(
        description="Its size in bytes; null for a link whose download hasn't landed"
    )
    duration_seconds: Number | None = Field(
        description="The media's length in seconds; null until the backend has measured it"
    )
    url: str | Absent = Field(
        None, description="The link the job was made from; absent for an uploaded file"
    )


class FullJobSource(JobSource):
    """What the backend stored: an uploaded file, or a link whose download may not have landed."""

    sha256: str | None = Field(
        description="SHA-256 of the file's bytes; null for a link whose download hasn't landed"
    )
    has_video: bool | None = Field(description="Whether the file has video; null until known")


class JobErrorView(_Model):
    """Why a job failed."""

    code: str = Field(
        description="The backend's failure code: media_invalid, media_too_long, "
        "media_unavailable, media_too_large, engine_rejected, engine_unavailable, "
        "engine_timeout, engine_invalid_response, transcript_invalid, workflow_lost or "
        "internal_error (open: a newer backend may add codes)"
    )
    message: str = Field(description="The backend's explanation")


class ProgressDetail(_Model):
    """How far the engine is through the media, when the backend reports it."""

    processed_seconds: Number | Absent = Field(None, description="Seconds of media done")
    total_seconds: Number | Absent = Field(None, description="Seconds of media in all")


class _ResultFields(_Model):
    language: str | Absent = Field(None, description="The transcript's language code")
    language_source: str | Absent = Field(
        None, description="How the language was chosen, e.g. requested or detected"
    )
    language_probability: Number | Absent = Field(
        None, description="The detector's confidence, 0-1, when it detected the language"
    )
    duration_seconds: Number | Absent = Field(None, description="The audio's length in seconds")
    segment_count: int | Absent = Field(None, description="Segments in the transcript")
    word_count: int | Absent = Field(None, description="Words in the transcript")
    character_count: int | Absent = Field(None, description="Characters in the transcript")
    model: str | Absent = Field(None, description="The engine's model")
    model_version: str | Absent = Field(None, description="The model's version")
    inference_seconds: Number | Absent = Field(
        None, description="Seconds the engine spent transcribing"
    )
    warnings: list[str] | Absent = Field(
        None, description="The backend's first 5 warnings, when it gave any"
    )
    features: dict[str, Any] | Absent = Field(
        None,
        description="What the transcript holds, as the backend reports it, e.g. "
        '{"word_timestamps": "present"}',
    )


class ResultSummary(_ResultFields):
    """The finished transcript's summary. A result key the backend didn't set, or set to a value
    of another type, is left out."""

    engine: str = Field(description="The engine that transcribed it")
    warning_count: int = Field(description="How many warnings the backend gave")


class _JobFields(_Model):
    ref: str = Field(description=REF)
    status: JobStatus = Field(description="queued, running, complete, failed or cancelled")
    stage: str = Field(
        description="The step it is at; the backend documents queued, downloading, preparing, "
        "transcribing, finalizing and done"
    )
    progress: Number = Field(description="The share done, 0-1")
    engine: str = Field(description="The engine it runs on")
    language: str = Field(description="The requested language code, or auto to detect it")
    created_at: str = Field(description=f"When it was submitted, {TIME}")
    error: JobErrorView | Absent = Field(None, description="Why it failed, when it did")


class CompactJob(_JobFields):
    """A transcription in a list."""

    source: JobSource = Field(description="The job's source: an uploaded file, or a link")
    detected_language: str | Absent = Field(
        None, description="The transcript's language, once it has one"
    )


class FullJob(_JobFields):
    """A transcription."""

    source: FullJobSource = Field(description="The job's source: an uploaded file, or a link")
    word_timestamps: bool = Field(description="Whether each word is timed")
    formats: list[str] = Field(description="The artifact formats it produces")
    options: dict[str, Any] | Absent = Field(None, description="The engine options it was given")
    progress_detail: ProgressDetail | Absent = Field(
        None, description="Seconds of media done and in all, when the backend reports them"
    )
    cancel_requested: bool = Field(description="Whether a cancellation was asked for")
    updated_at: str = Field(description=f"When it last changed, {TIME}")
    completed_at: str | Absent = Field(None, description=f"When it reached a final status, {TIME}")
    result: ResultSummary | Absent = Field(
        None, description="The transcript's summary, once complete (a backend may omit it)"
    )


# -- describe_backend ------------------------------------------------------------------------


class Readiness(_Model):
    """The backend's readiness check."""

    status: str = Field(
        description="The backend's readiness status, or unknown when it couldn't be read"
    )
    checks: dict[str, str] = Field(description="Each dependency's state; empty when unknown")


class UploadLimitsView(_Model):
    """What the backend accepts."""

    max_bytes: int = Field(description="The largest upload, in bytes")
    max_duration_seconds: Number = Field(description="The longest media, in seconds")
    extensions: list[str] = Field(description="The file extensions it accepts")


class UrlIngestionView(_Model):
    """What the backend accepts as a link; null on a backend that can't take links at all."""

    enabled: bool = Field(description="Whether transcribe_url can submit links")
    max_bytes: int = Field(description="The largest file the backend will download")
    max_duration_seconds: Number = Field(description="The longest link media, in seconds")


class OptionSpecView(_Model):
    """An engine option and its bounds."""

    type: OptionType = Field(description="integer, number, boolean or string")
    description: str | Absent = Field(None, description="What the option does")
    minimum: Number | Absent = Field(None, description="The smallest value allowed")
    maximum: Number | Absent = Field(None, description="The largest value allowed")
    max_length: int | Absent = Field(None, description="The longest string allowed")


class EngineCapabilitiesView(_Model):
    """What an engine can do."""

    languages: list[str] = Field(description="The language codes it supports")
    language_detection: bool = Field(description="Whether it can detect the language")
    word_timestamps: bool = Field(description="Whether it can time each word")
    segment_timestamps: bool = Field(description="Whether it times each segment")
    speaker_diarization: bool = Field(description="Whether it labels speakers")
    translation: bool = Field(description="Whether it can translate")
    progress_events: bool = Field(description="Whether it reports progress while it runs")
    max_audio_seconds: Number | None = Field(
        description="The longest media it takes, in seconds; null for no own limit"
    )
    options: dict[str, OptionSpecView] = Field(
        description="The options transcribe_media's options may set, by name"
    )


class EngineView(_Model):
    """An installed engine."""

    name: str = Field(description="The engine's name, which transcribe_media's engine takes")
    state: EngineState = Field(description="disabled, running or unavailable")
    enabled: bool = Field(description="Whether the operator enabled it")
    default: bool = Field(description="Whether it is the default engine")
    description: str = Field(description="What the engine is")
    model: str | None = Field(description="Its model, when it reports one")
    model_version: str | None = Field(description="The model's version, when it reports one")
    health_error: str | None = Field(description="Why its health check fails, when it does")
    capabilities_source: CapabilitiesSource = Field(
        description="engine (reported by the engine) or declared (configured by the operator)"
    )
    capabilities: EngineCapabilitiesView = Field(description="What it can do")


class TranscriptLimits(_Model):
    """The bounds of one get_transcript reply."""

    max_segments_per_reply: int = Field(description="The most segments in one reply")
    default_chars_per_reply: int = Field(description="Characters per reply unless asked")
    max_chars_per_reply: int = Field(description="The most characters in one reply")


class ServerInfo(_Model):
    """This server's own settings."""

    transport: Literal["stdio", "http"] = Field(description="stdio (local) or http (remote)")
    files: str = Field(description="How files reach the backend and come back")
    max_wait_s: int = Field(description="The longest wait_s any tool takes")
    transcript_limits: TranscriptLimits = Field(description="The bounds of a transcript piece")
    delete_tool: bool = Field(description="Whether delete_transcription is offered")
    admin_tool: bool = Field(description="Whether configure_engines is offered")
    shared_visibility: str = Field(description="Who sees which transcriptions")


class DescribeBackendReply(_Replied):
    """The backend's versions, readiness, engines and limits, and this server's settings."""

    version: str = Field(description="The backend's version")
    api_version: str = Field(description="The backend's API version")
    transcript_schema_version: str = Field(description="The transcript format's version")
    ready: Readiness = Field(description="The backend's readiness")
    default_engine: str = Field(description="The engine used when none is named")
    enabled_engines: list[str] = Field(description="The engines a submission may name")
    artifact_formats: list[str] = Field(description="The formats get_artifact can return")
    upload: UploadLimitsView = Field(description="The upload limits")
    url_ingestion: UrlIngestionView | None = Field(
        None,
        description="What the backend accepts as a link (null on one that can't take links at all)",
    )
    engines: list[EngineView] = Field(description="Every installed engine")
    server: ServerInfo = Field(description="This server's settings")


# -- transcribe_media ------------------------------------------------------------------------


class TranscribeMediaLocalReply(FullJob, _Replied):
    """The transcription a local file started, or the identical one it already has."""

    reused: bool = Field(description="An identical earlier transcription was returned")
    replayed: bool = Field(
        description="The backend recognised the request and returned the original"
    )
    uploads: int = Field(description="How many times the file was sent")
    waited_out: bool = Field(description="wait_s ran out before a final status")
    resubmitted_after: str | Absent = Field(
        None, description="The failed or cancelled transcription this one replaces"
    )
    warnings: list[str] | Absent = Field(
        None, description="What went wrong on the way, e.g. the file changed while uploading"
    )


class SubmitRequest(_Model):
    """The request the uploads will be submitted with."""

    engine: str = Field(description="The engine")
    language: str | None = Field(description="The language code; null to detect it")
    word_timestamps: bool = Field(description="Whether each word is timed")
    formats: list[str] = Field(description="The artifact formats")
    options: dict[str, Any] = Field(description="The engine options")


class TranscribeMediaLinkReply(_Replied):
    """An upload link for the user's files; check_upload reports what each one started."""

    upload_url: str = Field(description="The upload page; it needs no token, so share it with care")
    upload_id: str = Field(description="The id check_upload takes")
    file_names: list[str] = Field(description="The files the link accepts")
    expires_in_s: int = Field(description="Seconds until the link expires")
    expires_at: str = Field(description=f"When the link expires, {TIME}")
    max_bytes: int = Field(description="The largest file the backend accepts, in bytes")
    curl: list[str] = Field(description="A curl command per file, for a shell")
    request: SubmitRequest = Field(description="The settings each file is submitted with")


# -- transcribe_url --------------------------------------------------------------------------


class TranscribeUrlReply(FullJob, _Replied):
    """The transcription a link started, or the identical one it already has."""

    reused: bool = Field(description="An identical earlier link transcription was returned")
    replayed: bool = Field(
        description="The backend recognised the request and returned the original"
    )
    waited_out: bool = Field(description="wait_s ran out before a final status")
    resubmitted_after: str | Absent = Field(
        None, description="The failed or cancelled transcription this one replaces"
    )


# -- get_work_status -------------------------------------------------------------------------


_JOB_REQUIRED = [k for k in _keys(FullJob, required=True) if k not in ("ref", "status")]
_JOB_KEYS = [k for k in FullJob.model_fields if k not in ("ref", "status")]
_GONE = ["not_found", "deleted"]


class _WorkStatusFields(_Replied):
    """A transcription's state, or that the backend no longer has it. A not_found or deleted
    reply carries only ref, status, waited_out and checked_at."""

    model_config = ConfigDict(
        json_schema_extra={
            "allOf": [
                _branch("status", list(get_args(JobStatus)), _JOB_REQUIRED, []),
                _branch("status", _GONE, [], _JOB_KEYS),
            ]
        }
    )

    ref: str = Field(description=REF)
    status: WorkStatus = Field(
        description="queued, running, complete, failed or cancelled; not_found when the "
        "backend has no such transcription, deleted when it was deleted while waiting"
    )
    waited_out: bool = Field(description="wait_s ran out before a final status")
    checked_at: str = Field(description=f"When the state was read, {TIME}")


def _optional_copy(model: type[BaseModel], names: list[str]) -> dict[str, Any]:
    """`names` from `model` as optional fields with the same types and descriptions."""
    fields: dict[str, Any] = {}
    for name in names:
        info = model.model_fields[name]
        annotation = info.annotation if not info.is_required() else info.annotation | Absent
        fields[name] = (annotation, Field(None, description=info.description))
    return fields


GetWorkStatusReply: type[_WorkStatusFields] = create_model(
    "GetWorkStatusReply",
    __base__=_WorkStatusFields,
    __module__=__name__,
    __doc__=_WorkStatusFields.__doc__,
    **_optional_copy(FullJob, _JOB_KEYS),
)


# -- list_transcriptions ---------------------------------------------------------------------


class ListTranscriptionsReply(_Replied):
    """One page of the backend's transcriptions, newest first."""

    total: int = Field(description="How many there are in all")
    offset: int = Field(description="Where this page starts")
    limit: int = Field(description="The page size")
    next_offset: int | None = Field(description="The offset of the next page; null at the end")
    items: list[CompactJob] = Field(description="The transcriptions on this page")


# -- get_transcript --------------------------------------------------------------------------


class TranscriptSource(_Model):
    """The transcribed source: an uploaded file, or a link whose download landed."""

    filename: str | None = Field(
        description="The file's name as uploaded or downloaded; null if the backend gave none"
    )
    duration_seconds: Number | None = Field(description="The media's length; null if unknown")
    has_video: bool | None = Field(description="Whether the file has video; null if unknown")
    url: str | Absent = Field(
        None, description="The link the transcription was made from; absent for an uploaded file"
    )


class TranscriptSummary(_ResultFields):
    """The transcription; the result keys are present only when the backend gave a summary."""

    ref: str = Field(description=REF)
    source: TranscriptSource = Field(description="The transcribed file")
    engine: str | Absent = Field(None, description="The engine that transcribed it")
    warning_count: int | Absent = Field(None, description="How many warnings the backend gave")


class TimeRange(_Model):
    """The time range asked for."""

    start_seconds: Number | None = Field(description="Its start; null for the beginning")
    end_seconds: Number | None = Field(description="Its end; null for the end")


class WordOut(_Model):
    """A timed word."""

    text: str = Field(description="The word")
    start_seconds: Number = Field(description="Where it starts")
    end_seconds: Number = Field(description="Where it ends")
    probability: Number | Absent = Field(None, description="The engine's confidence, 0-1")


class SegmentOut(_Model):
    """A timed segment of the transcript."""

    index: int = Field(description="Its position in the transcript, from 0")
    start_seconds: Number = Field(description="Where it starts")
    end_seconds: Number = Field(description="Where it ends")
    text: str = Field(description="What was said")
    speaker: str | Absent = Field(None, description="The speaker's label, when the engine set one")
    words: list[WordOut] | Absent = Field(None, description="Its words, when include_words is set")


class GetTranscriptReply(_Replied):
    """A summary plus one bounded piece of the transcript, and a cursor while more is left.
    Mode segments carries offset, returned and segments; mode text carries text, char_start,
    char_end, start_seconds and end_seconds."""

    model_config = ConfigDict(
        json_schema_extra=_branches("mode", {"segments": "Segments mode:", "text": "Text mode:"})
    )

    summary: TranscriptSummary = Field(description="The transcription's summary")
    mode: Mode = Field(description="segments or text, as asked")
    total_segments: int = Field(description="Segments in the transcript, or in the time range")
    chars: int = Field(description="Characters of transcript in this piece")
    max_chars: int = Field(description="The piece's character budget")
    time_range: TimeRange | Absent = Field(None, description="The time range, when one was asked")
    next_cursor: str | Absent = Field(
        None, description="Pass it as cursor for the next piece; absent at the end"
    )
    offset: int | Absent = Field(None, description="Segments mode: the first segment's position")
    returned: int | Absent = Field(None, description="Segments mode: how many segments came")
    segments: list[SegmentOut] | Absent = Field(None, description="Segments mode: the segments")
    text: str | Absent = Field(None, description="Text mode: the piece's text")
    char_start: int | None = Field(
        None,
        description="Text mode: the piece's first character in the transcript text; null "
        "for an empty piece",
    )
    char_end: int | None = Field(
        None,
        description="Text mode: where the piece ends in the transcript text; null for an "
        "empty piece",
    )
    start_seconds: Number | None = Field(
        None, description="Text mode: where the piece starts; null for an empty piece"
    )
    end_seconds: Number | None = Field(
        None, description="Text mode: where the piece ends; null for an empty piece"
    )


# -- get_artifact ----------------------------------------------------------------------------


class _ArtifactFields(_Replied):
    ref: str = Field(description=REF)
    format: str = Field(description="json, txt, srt or vtt")
    content_type: str = Field(description="The file's media type")
    size_bytes: int = Field(description="Its size in bytes")
    sha256: str = Field(description="SHA-256 of its bytes")


class GetArtifactSavedReply(_ArtifactFields):
    """A transcript file saved in the output folder."""

    path: str = Field(description="Where it was saved")
    verified: bool = Field(description="The saved bytes matched the size and SHA-256")


class GetArtifactLinkReply(_ArtifactFields):
    """A download link for a transcript file."""

    download_url: str = Field(description="The link; it needs no token, so share it with care")
    filename: str = Field(description="The name the browser saves it under")
    expires_in_s: int = Field(description="Seconds until the link expires")
    expires_at: str = Field(description=f"When the link expires, {TIME}")


# -- check_upload ----------------------------------------------------------------------------


class UploadFileResult(_Model):
    """What one uploaded file started, or why it failed. A done result carries ref and
    job_status; a failed one carries category and detail."""

    model_config = ConfigDict(
        json_schema_extra=_branches(
            "status",
            {"done": "Done:", "failed": "Failed"},
            require={"done": ["ref", "job_status"], "failed": ["category", "detail"]},
        )
    )

    status: Literal["done", "failed"] = Field(description="done or failed")
    ref: str | Absent = Field(None, description=f"Done: {REF}")
    job_status: JobStatus | Absent = Field(None, description="Done: the transcription's status")
    replayed: bool | Absent = Field(
        None, description="Done: the backend recognised the request and returned the original"
    )
    reused: bool | Absent = Field(
        None, description="Done: an identical earlier transcription was returned"
    )
    uploads: int | Absent = Field(None, description="Done: how many times the file was sent")
    resubmitted_after: str | Absent = Field(
        None, description="Done: the failed or cancelled transcription this one replaces"
    )
    settled: bool | Absent = Field(
        None, description="Done: found by its bytes after the upload's outcome was unknown"
    )
    size_bytes: int | Absent = Field(None, description="The bytes received")
    category: CategoryName | Absent = Field(None, description="Failed: the failure's category")
    detail: str | Absent = Field(None, description="Failed: what went wrong")
    code: str | Absent = Field(
        None, description="Failed: the backend's error code, when it gave one"
    )
    sha256: str | Absent = Field(
        None, description="Failed with outcome_unknown: SHA-256 of the bytes, to settle it later"
    )


class CheckUploadReply(_Replied):
    """What arrived through an upload link and what each file started."""

    upload_id: str = Field(description="The upload's id")
    status: UploadStatus = Field(
        description="waiting, receiving, partial, done, failed, partly_failed, expired or "
        "partly_expired"
    )
    results: dict[str, UploadFileResult] = Field(description="Each arrived file's result, by name")
    waiting_for: list[str] = Field(description="The files not uploaded yet")


# -- cancel, delete, configure ---------------------------------------------------------------


class CancelTranscriptionReply(FullJob, _Replied):
    """The transcription after the cancellation was asked for."""

    waited_out: bool = Field(description="wait_s ran out before a final status")


class DeleteTranscriptionReply(_Replied):
    """The transcription that was deleted."""

    deleted: str = Field(description="The deleted transcription's ref")


class EngineConfig(_Model):
    """The engine configuration."""

    default_engine: str = Field(description="The default engine")
    enabled_engines: list[str] = Field(description="The enabled engines")
    states: dict[str, EngineState] = Field(description="Each engine's state, by name")


class ConfigureEnginesReply(_Replied):
    """The engine configuration before and after the change."""

    before: EngineConfig = Field(description="Before the change")
    after: EngineConfig = Field(description="After the change")


# -- Schemas ---------------------------------------------------------------------------------


def output_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The schema a tool advertises: the model's, with every `$ref` inlined, and open.

    Open means no `additionalProperties: false` (an added key must not break a client that
    validates against an older copy; the model stops stray keys instead), and no
    `"default": null` on keys that are absent rather than null. Titles are dropped: they repeat
    the property names.
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})
    opened = _open(schema, defs)
    assert isinstance(opened, dict)
    return opened


def _open(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, list):
        return [_open(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        target = defs[node["$ref"].removeprefix("#/$defs/")]
        return _open({**target, **{k: v for k, v in node.items() if k != "$ref"}}, defs)
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key == "properties":
            out[key] = {name: _open(sub, defs) for name, sub in value.items()}
        elif (
            key == "title"
            or (key == "additionalProperties" and value is False)
            or (key == "default" and value is None)
        ):
            continue
        else:
            out[key] = _open(value, defs)
    return out
