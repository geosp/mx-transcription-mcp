"""The backend client: retry rules, error categories, scrubbing, the contract check and keys."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from mx_transcription_mcp.backend.client import BackendClient, Deadline
from mx_transcription_mcp.backend.errors import CODE_CATEGORIES, BackendError, Category, scrub

from .fake_backend.app import FakeBackend

Handler = Callable[[httpx.Request], httpx.Response]
JOB = "a" * 32


def client_with(handler: Handler, calls: list[httpx.Request], **kwargs: Any) -> BackendClient:
    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    async def no_sleep(_: float) -> None:
        return None

    return BackendClient(
        "http://backend.test", "secret-key", transport=httpx.MockTransport(record),
        sleep=no_sleep, **kwargs,
    )  # fmt: skip


def failing(exc: Exception, then: httpx.Response | None = None) -> Handler:
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if then is not None and state["n"] > 1:
            return then
        raise exc

    return handler


async def test_the_key_goes_only_in_the_authorization_header() -> None:
    calls: list[httpx.Request] = []
    client = client_with(
        lambda r: httpx.Response(200, json={"status": "ok", "version": "1"}), calls
    )
    async with client:
        await client.health()
    [request] = calls
    assert request.headers["authorization"] == "Bearer secret-key"
    assert "secret-key" not in str(request.url)
    assert "x-api-key" not in request.headers


async def test_reads_are_retried_at_most_twice() -> None:
    calls: list[httpx.Request] = []
    async with client_with(failing(httpx.ReadError("boom")), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.get_job(JOB)
    assert len(calls) == 3 and info.value.category is Category.BACKEND_UNAVAILABLE


async def test_a_read_recovers_on_retry(fake: FakeBackend) -> None:
    job = fake.add_job()
    calls: list[httpx.Request] = []
    good = httpx.Response(200, json=fake.job_out(fake.jobs[job]))
    async with client_with(failing(httpx.ReadError("boom"), then=good), calls) as client:
        assert (await client.get_job(job)).id == job
    assert len(calls) == 2


@pytest.mark.parametrize("status", [502, 503, 504])
async def test_reads_retry_uncoded_gateway_errors(status: int) -> None:
    calls: list[httpx.Request] = []
    async with client_with(lambda r: httpx.Response(status), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.get_job(JOB)
    assert len(calls) == 3 and info.value.category is Category.BACKEND_UNAVAILABLE


async def test_reads_do_not_retry_answers() -> None:
    calls: list[httpx.Request] = []
    body = {"detail": "transcription x not found", "code": "not_found"}
    async with client_with(lambda r: httpx.Response(404, json=body), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.get_job(JOB)
    assert len(calls) == 1 and info.value.category is Category.NOT_FOUND


async def test_a_write_is_resent_only_when_the_connection_never_opened() -> None:
    calls: list[httpx.Request] = []
    async with client_with(failing(httpx.ConnectError("refused")), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.cancel_job(JOB)
    assert len(calls) == 2 and info.value.category is Category.BACKEND_UNAVAILABLE
    calls.clear()
    async with client_with(failing(httpx.ReadError("cut")), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.cancel_job(JOB)
    assert len(calls) == 1 and info.value.category is Category.OUTCOME_UNKNOWN


async def test_a_write_answered_500_is_outcome_unknown() -> None:
    calls: list[httpx.Request] = []
    async with client_with(lambda r: httpx.Response(500), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.delete_job(JOB)
    assert len(calls) == 1 and info.value.category is Category.OUTCOME_UNKNOWN


async def test_a_submission_is_one_attempt() -> None:
    calls: list[httpx.Request] = []

    async def body() -> Any:
        yield b"x"

    async with client_with(failing(httpx.ReadError("cut")), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.submit(
                "key-1", body(), {"Content-Type": "multipart/form-data; boundary=b"}
            )
    assert len(calls) == 1 and info.value.category is Category.OUTCOME_UNKNOWN
    assert calls[0].headers["idempotency-key"] == "key-1"


@pytest.mark.parametrize(("code", "category"), sorted(CODE_CATEGORIES.items()))
async def test_every_backend_code_has_a_category(code: str, category: Category) -> None:
    calls: list[httpx.Request] = []
    body = {"detail": "something", "code": code}
    async with client_with(lambda r: httpx.Response(409, json=body), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.cancel_job(JOB)
    assert info.value.category is category and info.value.code == code


def test_every_documented_error_code_is_mapped() -> None:
    from .contract_helpers import spec

    documented = set(spec()["components"]["schemas"]["ErrorCode"]["enum"])
    assert documented <= set(CODE_CATEGORIES)


@pytest.mark.parametrize(
    "body",
    [
        {"unexpected": True},
        [1, 2, 3],
        {"id": "x", "status": "exploded"},
    ],
)
async def test_a_reply_off_contract_is_backend_incompatible(body: Any) -> None:
    calls: list[httpx.Request] = []
    async with client_with(lambda r: httpx.Response(200, json=body), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.get_job(JOB)
    assert info.value.category is Category.BACKEND_INCOMPATIBLE


async def test_html_from_a_proxy_is_backend_incompatible() -> None:
    calls: list[httpx.Request] = []
    html = httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"})
    async with client_with(lambda r: html, calls) as client:
        with pytest.raises(BackendError) as info:
            await client.capabilities()
    assert info.value.category is Category.BACKEND_INCOMPATIBLE


async def test_a_missing_route_is_backend_incompatible() -> None:
    calls: list[httpx.Request] = []
    async with client_with(lambda r: httpx.Response(404, text="Not Found"), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.capabilities()
    assert info.value.category is Category.BACKEND_INCOMPATIBLE


@pytest.mark.parametrize(
    ("raw", "kept", "dropped"),
    [
        ("connect to http://10.0.0.5:8191/v1 refused", "connect to", "10.0.0.5"),
        ("engine at whisper.internal:8191 timed out", "timed out", "whisper.internal"),
        ("failed at 2026-11-25T10:15:00", "10:15", "<host>"),
        ("x" * 2000, "x" * 10, "x" * 501),
    ],
)
def test_details_are_scrubbed_and_bounded(raw: str, kept: str, dropped: str) -> None:
    out = scrub(raw)
    assert kept in out and dropped not in out and len(out) <= 500


async def test_a_validation_list_is_flattened() -> None:
    calls: list[httpx.Request] = []
    body = {"detail": [{"loc": ["query", "limit"], "msg": "too big", "type": "x"}]}
    async with client_with(lambda r: httpx.Response(422, json=body), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.list_jobs(limit=5000)
    assert info.value.category is Category.INVALID and "query.limit: too big" in info.value.detail


async def test_the_admin_key_is_used_only_for_the_engines_patch(fake: FakeBackend) -> None:
    from mx_transcription_mcp.backend.models import EnginesPatch

    seen: list[httpx.Request] = []
    transport = httpx.ASGITransport(app=fake.app)

    async def spy(request: httpx.Request) -> None:
        seen.append(request)

    client = BackendClient("http://t", fake.api_key, admin_key=fake.admin_key, transport=transport)
    client._http.event_hooks["request"].append(spy)
    async with client:
        await client.engines()
        await client.patch_engines(EnginesPatch(default_engine="faster-whisper"))
    auth = [(r.method, r.headers["authorization"]) for r in seen]
    assert auth == [("GET", f"Bearer {fake.api_key}"), ("PATCH", f"Bearer {fake.admin_key}")]


async def test_without_an_admin_key_the_patch_is_not_sent() -> None:
    from mx_transcription_mcp.backend.models import EnginesPatch

    calls: list[httpx.Request] = []
    async with client_with(lambda r: httpx.Response(200), calls) as client:
        with pytest.raises(BackendError) as info:
            await client.patch_engines(EnginesPatch(default_engine="x"))
    assert info.value.category is Category.BACKEND_AUTH and calls == []


def test_a_deadline_counts_down() -> None:
    now = [100.0]
    deadline = Deadline(5, clock=lambda: now[0])
    assert deadline.remaining() == 5 and not deadline.expired()
    now[0] = 106
    assert deadline.remaining() == 0 and deadline.expired()
    assert Deadline(None).remaining() is None
