"""Backend request and reply models: the subset of the contract pin this server uses
(`tests/contract/openapi.json`, mx-transcription c173370).

Reply models ignore unknown fields, so a newer backend's additions don't break the client, but
every field the pin requires is required here, so a reply that drops one is
`backend_incompatible`. Request models forbid unknown fields, so a typo fails here.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ARTIFACT_FORMATS: tuple[str, ...] = ("json", "txt", "srt", "vtt")
TERMINAL_STATUSES = frozenset({"complete", "failed", "cancelled"})
JobStatus = Literal["queued", "running", "complete", "failed", "cancelled"]


class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


# -- System --------------------------------------------------------------------------------


class Health(_Reply):
    status: str
    version: str


class Readiness(_Reply):
    status: str
    checks: dict[str, str]


class VersionOut(_Reply):
    version: str
    api_version: str
    transcript_schema_version: str


class UploadLimits(_Reply):
    max_bytes: int
    max_duration_seconds: float
    extensions: list[str]


class UrlIngestion(_Reply):
    enabled: bool
    max_bytes: int
    max_duration_seconds: float


class Capabilities(_Reply):
    api_version: str
    version: str
    transcript_schema_version: str
    engines: list[str]
    enabled_engines: list[str]
    default_engine: str
    artifact_formats: list[str]
    upload: UploadLimits
    url_ingestion: UrlIngestion | None = None


# -- Engines -------------------------------------------------------------------------------


class OptionSpec(_Reply):
    type: Literal["integer", "number", "boolean", "string"]
    description: str = ""
    minimum: float | None = None
    maximum: float | None = None
    max_length: int | None = None


class EngineCapabilities(_Reply):
    languages: list[str]
    language_detection: bool
    segment_timestamps: bool
    word_timestamps: bool
    speaker_diarization: bool = False
    translation: bool = False
    tasks: list[str] = Field(default_factory=list)
    input_formats: list[str] = Field(default_factory=list)
    options: dict[str, OptionSpec] = Field(default_factory=dict)
    progress_events: bool = False
    max_audio_seconds: float | None = None


class EngineOut(_Reply):
    name: str
    provider: str
    description: str
    enabled: bool
    default: bool
    state: Literal["disabled", "running", "unavailable"]
    health_error: str | None = None
    model: str | None = None
    model_version: str | None = None
    capabilities: EngineCapabilities
    capabilities_source: Literal["engine", "declared"]


class EnginesOut(_Reply):
    default_engine: str
    enabled_engines: list[str]
    engines: list[EngineOut]

    def get(self, name: str) -> EngineOut | None:
        return next((e for e in self.engines if e.name == name), None)


class EnginesPatch(_Request):
    enabled_engines: list[str] | None = None
    default_engine: str | None = None

    def body(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


# -- Transcriptions ------------------------------------------------------------------------


class JobError(_Reply):
    code: str
    message: str


class JobLinks(_Reply):
    self: str
    events: str
    transcript: str | None = None
    segments: str | None = None
    artifacts: str | None = None


class Source(_Reply):
    filename: str | None
    content_type: str | None
    size_bytes: int | None
    sha256: str | None
    duration_seconds: float | None
    has_video: bool | None = None
    url: str | None = None


class TranscriptionJob(_Reply):
    id: str
    status: JobStatus
    stage: str
    progress: float
    progress_detail: dict[str, Any] | None = None
    engine: str
    language: str | None
    word_timestamps: bool
    options: dict[str, Any]
    formats: list[str]
    source: Source
    result: dict[str, Any] | None = None
    error: JobError | None = None
    cancel_requested: bool
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    links: JobLinks

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES


class TranscriptionJobList(_Reply):
    total: int
    limit: int
    offset: int
    items: list[TranscriptionJob]


class Word(_Reply):
    text: str
    start_seconds: float
    end_seconds: float
    probability: float | None = None


class Segment(_Reply):
    id: str
    index: int
    start_seconds: float
    end_seconds: float
    text: str
    char_start: int
    char_end: int
    speaker: str | None
    words: list[Word] | None


class SegmentPage(_Reply):
    total: int
    offset: int
    limit: int
    next_offset: int | None
    items: list[Segment]


class Artifact(_Reply):
    format: str
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime
    url: str


class SubmitFields(_Request):
    """The form fields of `POST /api/v1/transcriptions`, normalized as the backend does.

    The backend fingerprints the resolved engine, the normalized language, word timestamps,
    the normalized format list and the options; `fingerprint_material` is that same object.
    """

    engine: str
    language: str | None
    word_timestamps: bool
    formats: list[str]
    options: dict[str, Any]

    def form(self) -> dict[str, str]:
        """The fields in the order they are sent: all of them before the file."""
        fields = {
            "engine": self.engine,
            "word_timestamps": "true" if self.word_timestamps else "false",
            "formats": ",".join(self.formats),
        }
        if self.language is not None:
            fields["language"] = self.language
        if self.options:
            fields["options"] = json.dumps(self.options, sort_keys=True, separators=(",", ":"))
        return fields

    def fingerprint_material(self, source_sha256: str) -> str:
        return json.dumps(
            {
                "engine": self.engine,
                "formats": self.formats,
                "language": self.language,
                "options": self.options,
                "source": source_sha256,
                "word_timestamps": self.word_timestamps,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    def matches(self, job: TranscriptionJob) -> bool:
        """The job was made from the same request (its source is compared separately)."""
        return (
            job.engine == self.engine
            and job.language == self.language
            and job.word_timestamps == self.word_timestamps
            and list(job.formats) == list(self.formats)
            and job.options == self.options
        )


class FromUrlRequest(_Request):
    """The JSON body of `POST /api/v1/transcriptions/from-url`: the request minus the file."""

    url: str
    engine: str | None = None
    language: str | None = None
    word_timestamps: bool = False
    formats: list[str] | None = None
    options: dict[str, Any] | None = None

    @classmethod
    def for_url(cls, fields: SubmitFields, url: str) -> FromUrlRequest:
        return cls(
            url=url,
            engine=fields.engine,
            language=fields.language,
            word_timestamps=fields.word_timestamps,
            formats=fields.formats,
            options=fields.options,
        )

    def body(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)
