"""Contract tests against the pinned OpenAPI file of mx-transcription (c173370).

(a) the pin is the recorded file; (b) every route the client calls is in the pin; (c) the
submission fields and the engines patch validate against the pinned request schemas; (d) every
JSON reply the fake backend makes validates against the pinned response schema (this runs after
every test in conftest, and here over every route and status at once).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import httpx
import pytest

from mx_transcription_mcp.backend.client import ROUTES, route_url
from mx_transcription_mcp.backend.models import EnginesPatch, FromUrlRequest, SubmitFields

from .contract_helpers import CONTRACT, PIN, spec, submission_schema, validate_reply, validator
from .fake_backend.app import FakeBackend, fake_audio

PIN_SHA256 = "db44c7c87a03d1a0a4dfcc96af99d625dcdcd73f931e13570a98fdf57bbf5002"


def test_pin_is_the_recorded_file() -> None:
    assert hashlib.sha256((CONTRACT / PIN).read_bytes()).hexdigest() == PIN_SHA256


@pytest.mark.parametrize("name", sorted(ROUTES))
def test_every_client_route_is_in_the_pin(name: str) -> None:
    method, path = ROUTES[name]
    assert path in spec()["paths"], f"{path} is not in the contract pin"
    assert method.lower() in spec()["paths"][path], f"{method} {path} is not in the contract pin"


@pytest.mark.parametrize("name", sorted(ROUTES))
def test_built_urls_keep_their_route(name: str) -> None:
    """A path value can't change which route a request reaches."""
    _, template = ROUTES[name]
    params = {part[1:-1]: "id-1" for part in template.split("/") if part.startswith("{")}
    method, url = route_url(name, params)
    built = httpx.Client(base_url="http://backend.test/").build_request(method, url).url.path
    assert built == template.format(**params)


@pytest.mark.parametrize("value", [".", "..", "a/b", "a?b", "a#b"])
def test_odd_path_values_cannot_leave_their_segment(value: str) -> None:
    try:
        method, url = route_url("get_job", {"job_id": value})
    except ValueError:
        return  # dot-only values are refused outright
    built = httpx.Client(base_url="http://backend.test/").build_request(method, url).url
    assert built.raw_path.split(b"?")[0].count(b"/") == 4 and not built.query and not built.fragment


def _as_typed(fields: dict[str, str]) -> dict[str, Any]:
    """The multipart string fields as the JSON types the pinned schema documents."""
    out: dict[str, Any] = {}
    for name, value in fields.items():
        out[name] = value == "true" if name == "word_timestamps" else value
    out["file"] = "<binary>"
    return out


@pytest.mark.parametrize(
    "fields",
    [
        SubmitFields(engine="faster-whisper", language=None, word_timestamps=False,
                     formats=["json", "txt", "srt", "vtt"], options={}),
        SubmitFields(engine="faster-whisper", language="es", word_timestamps=True,
                     formats=["json", "srt"], options={"beam_size": 5, "vad_filter": True}),
    ],
)  # fmt: skip
def test_submission_fields_validate(fields: SubmitFields) -> None:
    form = fields.form()
    schema = submission_schema()
    assert set(form) <= set(schema["properties"]) - {"file"}
    validator(schema).validate(_as_typed(form))
    if fields.options:
        assert json.loads(form["options"]) == fields.options


def test_engines_patch_body_validates() -> None:
    schema = spec()["components"]["schemas"]["EnginesPatch"]
    validator(schema).validate(EnginesPatch(enabled_engines=["faster-whisper"]).body())
    validator(schema).validate(EnginesPatch(default_engine="faster-whisper").body())


def test_the_idempotency_key_fits_the_pinned_header() -> None:
    from mx_transcription_mcp.tasks.transcribe import idempotency_key

    fields = SubmitFields(engine="faster-whisper", language=None, word_timestamps=False,
                          formats=["json"], options={})  # fmt: skip
    key = idempotency_key(fields, "a" * 64, after="b" * 32)
    [param] = spec()["paths"]["/api/v1/transcriptions"]["post"]["parameters"]
    assert len(key) <= param["schema"]["anyOf"][0]["maxLength"]


def test_url_submission_body_validates() -> None:
    schema = spec()["components"]["schemas"]["FromUrlIn"]
    fields = SubmitFields(engine="faster-whisper", language="es", word_timestamps=True,
                          formats=["json", "srt"], options={"beam_size": 5})  # fmt: skip
    body = FromUrlRequest.for_url(fields, "https://example.org/a.mp3").body()
    assert set(body) <= set(schema["properties"])
    assert body["url"] == "https://example.org/a.mp3" and body["language"] == "es"
    validator(schema).validate(body)
    # A request with no language sends no `language` key at all (only what the backend hashes).
    plain = FromUrlRequest.for_url(
        SubmitFields(engine="faster-whisper", language=None, word_timestamps=False,
                     formats=["json"], options={}), "https://example.org/a.mp3")  # fmt: skip
    assert "language" not in plain.body()
    validator(schema).validate(plain.body())


def test_the_url_key_fits_the_pinned_header() -> None:
    """A URL key (notes.md#d2) is a fixed-length digest, even for a full 2048-character link."""
    from mx_transcription_mcp.tasks.transcribe import _key

    fields = SubmitFields(engine="faster-whisper", language=None, word_timestamps=False,
                          formats=["json"], options={})  # fmt: skip
    link = "https://example.org/" + "a" * 2000
    material = "url:" + json.dumps(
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
    key = _key(material)
    [param] = spec()["paths"]["/api/v1/transcriptions/from-url"]["post"]["parameters"]
    assert len(key) <= param["schema"]["anyOf"][0]["maxLength"]


def test_every_documented_error_code_is_mapped() -> None:
    from mx_transcription_mcp.backend.errors import CODE_CATEGORIES

    codes = spec()["components"]["schemas"]["ErrorCode"]["enum"]
    assert [c for c in codes if c not in CODE_CATEGORIES] == []


async def test_every_fake_reply_validates(fake: FakeBackend) -> None:
    """Drive the fake through every route and status the tests use, then check each reply."""
    fake.unavailable.add("english-only")
    transport = httpx.ASGITransport(app=fake.app)
    headers = {"Authorization": f"Bearer {fake.api_key}"}
    done = fake.add_job(status="complete", word_timestamps=True)
    failed = fake.add_job(status="failed")
    queued = fake.add_job()
    async with httpx.AsyncClient(transport=transport, base_url="http://t", headers=headers) as http:
        for path in ("/healthz", "/readyz", "/api/v1/version", "/api/v1/capabilities",
                     "/api/v1/engines", "/api/v1/engines/faster-whisper",
                     "/api/v1/engines/missing", "/api/v1/transcriptions",
                     "/api/v1/transcriptions?limit=0", "/api/v1/transcriptions?status=failed",
                     f"/api/v1/transcriptions/{done}", f"/api/v1/transcriptions/{failed}",
                     f"/api/v1/transcriptions/{'0' * 32}", "/api/v1/transcriptions/bad",
                     f"/api/v1/transcriptions/{done}/segments?limit=3",
                     f"/api/v1/transcriptions/{done}/segments?start_seconds=10&end_seconds=5",
                     f"/api/v1/transcriptions/{queued}/segments",
                     f"/api/v1/transcriptions/{done}/artifacts",
                     f"/api/v1/transcriptions/{done}/artifacts/srt"):  # fmt: skip
            await http.get(path)
        await http.get("/api/v1/capabilities", headers={"Authorization": "Bearer wrong"})
        await http.patch("/api/v1/engines", json={"default_engine": "english-only"})
        await http.patch("/api/v1/engines", json={"enabled_engines": ["faster-whisper"]},
                         headers={"Authorization": f"Bearer {fake.admin_key}"})  # fmt: skip
        files: list[tuple[str, Any]] = [
            ("language", (None, "es")),
            ("file", ("a.mp3", fake_audio(), "audio/mpeg")),
        ]
        created = await http.post("/api/v1/transcriptions", files=files,
                                  headers={"Idempotency-Key": "k1"})  # fmt: skip
        assert created.status_code == 202
        replay = await http.post("/api/v1/transcriptions", files=files,
                                 headers={"Idempotency-Key": "k1"})  # fmt: skip
        assert replay.status_code == 200 and replay.headers["Idempotent-Replayed"] == "true"
        other: list[tuple[str, Any]] = [("language", (None, "en")), files[1]]
        conflict = await http.post("/api/v1/transcriptions", files=other,
                                   headers={"Idempotency-Key": "k1"})  # fmt: skip
        assert conflict.json()["code"] == "idempotency_conflict"
        text_file: tuple[str, Any] = ("file", ("a.mp3", b"not audio at all, no", "audio/mpeg"))
        bad = await http.post("/api/v1/transcriptions", files=[text_file])
        assert bad.json()["code"] == "unsupported_media"
        engine: tuple[str, Any] = ("engine", (None, "english-only"))
        disabled = await http.post("/api/v1/transcriptions", files=[engine, files[1]])
        assert disabled.json()["code"] == "engine_disabled"
        await http.post(f"/api/v1/transcriptions/{queued}/cancel")
        await http.post(f"/api/v1/transcriptions/{queued}/cancel")
        await http.delete(f"/api/v1/transcriptions/{fake.add_job(status='running')}")
        await http.delete(f"/api/v1/transcriptions/{failed}")
        # URL ingestion: the from-url route with a new job, a replay, a conflict and every refusal.
        url_headers = {"Idempotency-Key": "u1"}
        created = await http.post(
            "/api/v1/transcriptions/from-url",
            json={"url": "https://example.org/a.mp3", "language": "es"},
            headers=url_headers,
        )
        assert created.status_code == 202
        replay = await http.post(
            "/api/v1/transcriptions/from-url",
            json={"url": "https://example.org/a.mp3", "language": "es"},
            headers=url_headers,
        )
        assert replay.status_code == 200 and replay.headers["Idempotent-Replayed"] == "true"
        clash = await http.post(
            "/api/v1/transcriptions/from-url",
            json={"url": "https://example.org/b.mp3"},
            headers=url_headers,
        )
        assert clash.json()["code"] == "idempotency_conflict"
        ftp = await http.post("/api/v1/transcriptions/from-url", json={"url": "ftp://e.org/a.mp3"})
        assert ftp.json()["code"] == "validation_error"
        loop = await http.post(
            "/api/v1/transcriptions/from-url", json={"url": "http://127.0.0.1/a.mp3"}
        )
        assert loop.json()["code"] == "validation_error"
        creds = await http.post(
            "/api/v1/transcriptions/from-url", json={"url": "https://u:p@e.org/a.mp3"}
        )
        assert creds.json()["code"] == "validation_error"
        fake.url_ingestion = False
        off = await http.post(
            "/api/v1/transcriptions/from-url", json={"url": "https://e.org/a.mp3"}
        )
        assert off.status_code == 409 and off.json()["code"] == "ingestion_disabled"
        fake.url_ingestion = True
    statuses = {(r.route, r.status) for r in fake.replies}
    assert len(statuses) >= 20
    for reply in fake.replies:
        validate_reply(reply.method, reply.route, reply.status, reply.body)


async def test_fields_after_the_file_are_refused(fake: FakeBackend) -> None:
    """The fake keeps the backend's ordering rule, so a misordered client would fail here."""
    transport = httpx.ASGITransport(app=fake.app)
    headers = {"Authorization": f"Bearer {fake.api_key}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://t", headers=headers) as http:
        files: list[tuple[str, Any]] = [
            ("file", ("a.mp3", fake_audio(), "audio/mpeg")),
            ("language", (None, "es")),
        ]
        refused = await http.post("/api/v1/transcriptions", files=files)
    assert refused.status_code == 422
