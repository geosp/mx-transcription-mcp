"""The reply models against the contract inventory (notes.md#audit).

Each model's required keys are the ones the audit lists as always present; its optional keys are
the ones present only in some replies. The rest pins the mechanics: undeclared keys refused,
strict values, numbers kept as they came, and advertised schemas that are self-contained, open and
enforce their branches.
"""

from __future__ import annotations

import json
from typing import Any, get_args, get_type_hints

import pytest
from jsonschema.validators import validator_for
from pydantic import BaseModel, Field, ValidationError

from mx_transcription_mcp import replies as r
from mx_transcription_mcp.backend.errors import Category
from mx_transcription_mcp.backend.models import EngineOut, JobStatus, OptionSpec
from mx_transcription_mcp.files.links import UploadGrant
from mx_transcription_mcp.results import reply
from mx_transcription_mcp.tasks.status import RESULT_KEYS

REPLIED = {"message", "next_action"}
JOB_ALWAYS = {"ref", "status", "stage", "progress", "engine", "language", "source", "created_at"}
FULL_JOB_ALWAYS = JOB_ALWAYS | {
    "word_timestamps", "formats", "cancel_requested", "updated_at",
}  # fmt: skip
FULL_JOB_WHEN = {"error", "options", "progress_detail", "completed_at", "result"}
RESULT_WHEN = {*RESULT_KEYS, "warnings", "features"}
SEGMENTS = {"offset", "returned", "segments"}
TEXT = {"text", "char_start", "char_end", "start_seconds", "end_seconds"}

# model: (always present, present only when…), transcribed from notes.md#audit.
AUDIT: dict[type[BaseModel], tuple[set[str], set[str]]] = {
    r.DescribeBackendReply: (
        REPLIED
        | {
            "version",
            "api_version",
            "transcript_schema_version",
            "ready",
            "default_engine",
            "enabled_engines",
            "artifact_formats",
            "upload",
            "engines",
            "server",
        },
        {"url_ingestion"},
    ),  # fmt: skip
    r.Readiness: ({"status", "checks"}, set()),
    r.UploadLimitsView: ({"max_bytes", "max_duration_seconds", "extensions"}, set()),
    r.UrlIngestionView: ({"enabled", "max_bytes", "max_duration_seconds"}, set()),
    r.EngineView: (
        {
            "name",
            "state",
            "enabled",
            "default",
            "description",
            "model",
            "model_version",
            "health_error",
            "capabilities_source",
            "capabilities",
        },
        set(),
    ),  # fmt: skip
    r.EngineCapabilitiesView: (
        {
            "languages",
            "language_detection",
            "word_timestamps",
            "segment_timestamps",
            "speaker_diarization",
            "translation",
            "progress_events",
            "max_audio_seconds",
            "options",
        },
        set(),
    ),  # fmt: skip
    r.OptionSpecView: ({"type"}, {"description", "minimum", "maximum", "max_length"}),
    r.ServerInfo: (
        {
            "transport",
            "files",
            "max_wait_s",
            "transcript_limits",
            "delete_tool",
            "admin_tool",
            "shared_visibility",
        },
        set(),
    ),  # fmt: skip
    r.TranscriptLimits: (
        {"max_segments_per_reply", "default_chars_per_reply", "max_chars_per_reply"},
        set(),
    ),
    r.TranscribeMediaLocalReply: (
        REPLIED | FULL_JOB_ALWAYS | {"reused", "replayed", "uploads", "waited_out"},
        FULL_JOB_WHEN | {"resubmitted_after", "warnings"},
    ),
    r.TranscribeMediaLinkReply: (
        REPLIED
        | {
            "upload_url",
            "upload_id",
            "file_names",
            "expires_in_s",
            "expires_at",
            "max_bytes",
            "curl",
            "request",
        },
        set(),
    ),  # fmt: skip
    r.SubmitRequest: ({"engine", "language", "word_timestamps", "formats", "options"}, set()),
    r.TranscribeUrlReply: (
        REPLIED | FULL_JOB_ALWAYS | {"reused", "replayed", "waited_out"},
        FULL_JOB_WHEN | {"resubmitted_after"},
    ),  # fmt: skip
    # Flat over both branches: a known job's keys are optional here and required by the
    # schema's `if status is a job status` clause.
    r.GetWorkStatusReply: (
        REPLIED | {"ref", "status", "waited_out", "checked_at"},
        (FULL_JOB_ALWAYS | FULL_JOB_WHEN) - {"ref", "status"},
    ),
    r.ListTranscriptionsReply: (
        REPLIED | {"total", "offset", "limit", "next_offset", "items"},
        set(),
    ),
    r.CompactJob: (JOB_ALWAYS, {"error", "detected_language"}),
    r.FullJob: (FULL_JOB_ALWAYS, FULL_JOB_WHEN),
    r.JobSource: ({"filename", "size_bytes", "duration_seconds"}, {"url"}),
    r.FullJobSource: (
        {"filename", "size_bytes", "duration_seconds", "sha256", "has_video"},
        {"url"},
    ),
    r.JobErrorView: ({"code", "message"}, set()),
    r.ProgressDetail: (set(), {"processed_seconds", "total_seconds"}),
    r.ResultSummary: ({"engine", "warning_count"}, RESULT_WHEN),
    r.GetTranscriptReply: (
        REPLIED | {"summary", "mode", "total_segments", "chars", "max_chars"},
        {"time_range", "next_cursor"} | SEGMENTS | TEXT,
    ),
    r.TranscriptSummary: ({"ref", "source"}, {"engine", "warning_count"} | RESULT_WHEN),
    r.TranscriptSource: ({"filename", "duration_seconds", "has_video"}, {"url"}),
    r.TimeRange: ({"start_seconds", "end_seconds"}, set()),
    r.SegmentOut: ({"index", "start_seconds", "end_seconds", "text"}, {"speaker", "words"}),
    r.WordOut: ({"text", "start_seconds", "end_seconds"}, {"probability"}),
    r.GetArtifactSavedReply: (
        REPLIED | {"ref", "format", "content_type", "size_bytes", "sha256", "path", "verified"},
        set(),
    ),
    r.GetArtifactLinkReply: (
        REPLIED
        | {
            "ref",
            "format",
            "content_type",
            "size_bytes",
            "sha256",
            "download_url",
            "filename",
            "expires_in_s",
            "expires_at",
        },
        set(),
    ),  # fmt: skip
    r.CheckUploadReply: (REPLIED | {"upload_id", "status", "results", "waiting_for"}, set()),
    r.UploadFileResult: (
        {"status"},
        {
            "ref",
            "job_status",
            "replayed",
            "size_bytes",
            "reused",
            "uploads",
            "resubmitted_after",
            "settled",
            "category",
            "detail",
            "code",
            "sha256",
        },
    ),  # fmt: skip
    r.CancelTranscriptionReply: (
        REPLIED | FULL_JOB_ALWAYS | {"waited_out"},
        FULL_JOB_WHEN,
    ),
    r.DeleteTranscriptionReply: (REPLIED | {"deleted"}, set()),
    r.EngineConfig: ({"default_engine", "enabled_engines", "states"}, set()),
    r.ConfigureEnginesReply: (REPLIED | {"before", "after"}, set()),
}

REPLY_MODELS = [m for m in AUDIT if issubclass(m, r._Replied)]


def every_model() -> list[type[BaseModel]]:
    return [
        value
        for value in vars(r).values()
        if isinstance(value, type) and issubclass(value, r._Model) and value is not r._Model
    ]


@pytest.mark.parametrize("model", list(AUDIT), ids=lambda m: m.__name__)
def test_keys_match_the_audit(model: type[BaseModel]) -> None:
    always, when = AUDIT[model]
    fields = model.model_fields
    assert {n for n, f in fields.items() if f.is_required()} == always
    assert {n for n, f in fields.items() if not f.is_required()} == when


def test_the_audit_covers_every_public_model() -> None:
    public = {m for m in every_model() if not m.__name__.startswith("_")}
    assert public == set(AUDIT)
    assert len(REPLY_MODELS) == 13  # eleven tools, two of them with a shape per transport


@pytest.mark.parametrize("model", every_model(), ids=lambda m: m.__name__)
def test_an_undeclared_key_is_refused(model: type[BaseModel]) -> None:
    with pytest.raises(ValidationError) as caught:
        model.model_validate({"undeclared": 1})
    assert any(e["type"] == "extra_forbidden" for e in caught.value.errors())


@pytest.mark.parametrize("model", every_model(), ids=lambda m: m.__name__)
def test_every_field_is_described(model: type[BaseModel]) -> None:
    assert [n for n, f in model.model_fields.items() if not f.description] == []


def test_vocabularies_match_their_sources() -> None:
    assert set(get_args(r.CategoryName)) == {str(c) for c in Category}
    assert set(get_args(r.WorkStatus)) == {*get_args(JobStatus), "not_found", "deleted"}
    upload_status = r.CheckUploadReply.model_fields["status"].annotation
    assert upload_status == get_type_hints(UploadGrant.status)["return"]
    assert get_args(r.EngineState) == get_args(EngineOut.model_fields["state"].annotation)
    assert get_args(r.CapabilitiesSource) == get_args(
        EngineOut.model_fields["capabilities_source"].annotation
    )
    assert get_args(r.OptionType) == get_args(OptionSpec.model_fields["type"].annotation)


def test_numbers_keep_their_type_and_values_are_not_coerced() -> None:
    source = {"filename": "a.mp3", "size_bytes": 10, "duration_seconds": 60}
    dumped = r.JobSource.model_validate(source).model_dump(mode="json", exclude_unset=True)
    assert json.dumps(dumped) == json.dumps(source)  # 60, not 60.0
    for wrong in ("60", True):
        with pytest.raises(ValidationError):
            r.JobSource.model_validate({**source, "duration_seconds": wrong})
    with pytest.raises(ValidationError):
        r.JobSource.model_validate({**source, "size_bytes": 10.0})


def test_absent_keys_stay_absent_and_are_never_null() -> None:
    assert r.dump(r.ProgressDetail, {"total_seconds": 60}) == {"total_seconds": 60}
    with pytest.raises(ValidationError, match="leave total_seconds out rather than null"):
        r.dump(r.ProgressDetail, {"total_seconds": None})
    nullable = {"char_start": None, "char_end": None, "start_seconds": None, "end_seconds": None}
    assert r.dump(r.GetTranscriptReply, {**TEXT_PIECE, **nullable}) == {**TEXT_PIECE, **nullable}


@pytest.mark.parametrize(
    ("name", "value", "fits"),
    [
        ("segment_count", 12, True),
        ("segment_count", 12.0, False),
        ("segment_count", True, False),
        ("duration_seconds", 60, True),
        ("duration_seconds", 60.5, True),
        ("duration_seconds", "60", False),
        ("language", "es", True),
        ("language", 3, False),
        ("language", None, False),
        ("features", {"word_timestamps": "present"}, True),
        ("features", ["present"], False),
    ],
)
def test_fits_checks_a_result_value_without_coercing_it(name: str, value: Any, fits: bool) -> None:
    assert r.fits(r.ResultSummary, name, value) is fits


def test_a_reply_goes_through_its_model() -> None:
    model, deleted = r.DeleteTranscriptionReply, {"deleted": "transcription:x"}
    done = reply(model, ["Deleted it."], deleted, "No.")
    assert done.structured_content == {
        **deleted, "message": "Deleted it.\nNext action: No.", "next_action": "No.",
    }  # fmt: skip
    with pytest.raises(ValidationError, match="undeclared"):
        reply(model, [], {**deleted, "undeclared": 1}, "No.")


def walk(node: Any) -> Any:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


@pytest.mark.parametrize("model", REPLY_MODELS, ids=lambda m: m.__name__)
def test_advertised_schemas_are_self_contained_and_open(model: type[BaseModel]) -> None:
    schema = r.output_schema(model)
    assert schema["type"] == "object"
    validator_for(schema).check_schema(schema)
    nodes = [n for n in walk(schema) if isinstance(n, dict)]
    assert not [n for n in nodes if "$ref" in n or "$defs" in n]
    assert not [n for n in nodes if n.get("additionalProperties") is False]
    assert not [n for n in nodes if "default" in n and n["default"] is None]
    absent_and_null = [
        name
        for name, f in model.model_fields.items()
        if not f.is_required() and {"type": "null"} in schema["properties"][name].get("anyOf", [])
    ]
    # An open time bound is null; url_ingestion is null on a backend that can't take links at all.
    assert set(absent_and_null) <= {
        "char_start",
        "char_end",
        "start_seconds",
        "end_seconds",
        "url_ingestion",
    }


def segment(i: int) -> dict[str, Any]:
    return {"index": i, "start_seconds": i * 5.0, "end_seconds": i * 5.0 + 4.5, "text": "hi"}


TRANSCRIPT: dict[str, Any] = {
    "summary": {"ref": "transcription:x", "source": {
        "filename": "a.mp3", "duration_seconds": 60, "has_video": False,
    }},
    "total_segments": 2, "chars": 2, "max_chars": 6000, "message": "m", "next_action": "n",
}  # fmt: skip
SEGMENTS_PIECE: dict[str, Any] = {
    **TRANSCRIPT, "mode": "segments", "offset": 0, "returned": 1, "segments": [segment(0)],
}  # fmt: skip
TEXT_PIECE: dict[str, Any] = {
    **TRANSCRIPT, "mode": "text", "text": "hi", "char_start": 0, "char_end": 2,
    "start_seconds": 0.0, "end_seconds": 4.5,
}  # fmt: skip


@pytest.mark.parametrize(
    ("reply", "valid"),
    [
        (SEGMENTS_PIECE, True),
        (TEXT_PIECE, True),
        (
            {
                **TEXT_PIECE,
                "char_start": None,
                "char_end": None,
                "start_seconds": None,
                "end_seconds": None,
                "text": "",
            },
            True,
        ),  # fmt: skip
        ({k: v for k, v in TEXT_PIECE.items() if k != "char_end"}, False),
        ({**TEXT_PIECE, "returned": 1}, False),
        ({k: v for k, v in SEGMENTS_PIECE.items() if k != "segments"}, False),
        ({**SEGMENTS_PIECE, "text": "hi"}, False),
    ],
    ids=[
        "segments",
        "text",
        "empty-text",
        "text-missing-key",
        "text-plus-segments-key",
        "segments-missing-key",
        "segments-plus-text-key",
    ],  # fmt: skip
)
def test_the_transcript_schema_enforces_its_branches(reply: dict[str, Any], valid: bool) -> None:
    r.GetTranscriptReply.model_validate(reply)  # the model is flat: every branch passes it
    schema = r.output_schema(r.GetTranscriptReply)
    assert validator_for(schema)(schema).is_valid(reply) is valid


def test_the_upload_result_schema_enforces_its_branches() -> None:
    schema = r.output_schema(r.CheckUploadReply)
    validator = validator_for(schema)(schema)

    def check(result: dict[str, Any]) -> bool:
        return validator.is_valid({
            "upload_id": "u", "status": "done", "results": {"a.mp3": result},
            "waiting_for": [], "message": "m", "next_action": "n",
        })  # fmt: skip

    done = {"status": "done", "ref": "transcription:x", "job_status": "queued"}
    failed = {"status": "failed", "category": "invalid", "detail": "empty"}
    assert check(done) and check(failed)
    assert check({**done, "settled": True})
    assert not check({**done, "category": "invalid"})
    assert not check({**failed, "ref": "transcription:x"})
    assert not check({"status": "done", "ref": "transcription:x"})
    assert not check({"status": "failed", "category": "invalid"})


class WiderPiece(r.GetTranscriptReply):
    words_total: int | r.Absent = Field(None, description="Segments mode: the words that came")


class WiderResult(r.UploadFileResult):
    note: str | r.Absent = Field(None, description="Done: a note")


FAILED = {"status": "failed", "category": "invalid", "detail": "empty"}


@pytest.mark.parametrize(
    ("model", "other_branch", "key"),
    [(WiderPiece, TEXT_PIECE, "words_total"), (WiderResult, FAILED, "note")],
    ids=["transcript", "upload-result"],
)
def test_a_key_added_to_one_branch_is_forbidden_in_the_other(
    model: type[BaseModel], other_branch: dict[str, Any], key: str
) -> None:
    schema = r.output_schema(model)
    check = validator_for(schema)(schema)
    assert check.is_valid(other_branch)
    assert not check.is_valid({**other_branch, key: 3 if key == "words_total" else "x"})


def test_the_work_status_schema_enforces_its_branches() -> None:
    schema = r.output_schema(r.GetWorkStatusReply)
    validator = validator_for(schema)(schema)
    gone: dict[str, Any] = {
        "ref": "transcription:x", "status": "not_found", "waited_out": False,
        "checked_at": "t", "message": "m", "next_action": "n",
    }  # fmt: skip
    assert validator.is_valid(gone)
    assert not validator.is_valid({**gone, "stage": "queued"})
    assert not validator.is_valid({**gone, "status": "queued"})  # a job's keys are missing
