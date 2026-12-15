"""The backend client: one `httpx.AsyncClient`, the route table, retries and timeouts.

Every request goes through `ROUTES`, which the contract tests check against the pin. A `GET` is
retried at most twice with backoff on a transport error, a 502 or 504, or an uncoded 503. A
write is resent only when the connection never opened; any other failure of a write is
`outcome_unknown`. A submission is the exception the caller handles: it carries an
`Idempotency-Key`, so `tasks/transcribe.py` may resend it whole.

The backend key travels only in the `Authorization` header, never in a URL, a log or an error.

Adapted from mx-tts-mcp `src/mx_tts_mcp/backend/client.py` (fa2fd6c): same retry rules and
`Deadline`, mx-transcription's routes, Bearer auth instead of `X-API-Key`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import TracebackType
from typing import Any, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from .errors import BackendError, Category, classify_response, transport_error
from .models import (
    Artifact,
    Capabilities,
    EngineOut,
    EnginesOut,
    EnginesPatch,
    FromUrlRequest,
    Health,
    Readiness,
    SegmentPage,
    TranscriptionJob,
    TranscriptionJobList,
    VersionOut,
)

ROUTES: dict[str, tuple[str, str]] = {
    "health": ("GET", "/healthz"),
    "ready": ("GET", "/readyz"),
    "version": ("GET", "/api/v1/version"),
    "capabilities": ("GET", "/api/v1/capabilities"),
    "engines": ("GET", "/api/v1/engines"),
    "get_engine": ("GET", "/api/v1/engines/{name}"),
    "patch_engines": ("PATCH", "/api/v1/engines"),
    "submit": ("POST", "/api/v1/transcriptions"),
    "submit_url": ("POST", "/api/v1/transcriptions/from-url"),
    "list_jobs": ("GET", "/api/v1/transcriptions"),
    "get_job": ("GET", "/api/v1/transcriptions/{job_id}"),
    "delete_job": ("DELETE", "/api/v1/transcriptions/{job_id}"),
    "cancel_job": ("POST", "/api/v1/transcriptions/{job_id}/cancel"),
    "job_events": ("GET", "/api/v1/transcriptions/{job_id}/events"),
    "transcript": ("GET", "/api/v1/transcriptions/{job_id}/transcript"),
    "segments": ("GET", "/api/v1/transcriptions/{job_id}/segments"),
    "artifacts": ("GET", "/api/v1/transcriptions/{job_id}/artifacts"),
    "artifact": ("GET", "/api/v1/transcriptions/{job_id}/artifacts/{fmt}"),
}

READ_RETRIES = 2
BACKOFF_S = (0.5, 1.0)

M = TypeVar("M", bound=BaseModel)
T = TypeVar("T")


class Deadline:
    """The time left for a call that must finish by a point in time."""

    def __init__(self, seconds: float | None, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.end = None if seconds is None else clock() + seconds

    def remaining(self) -> float | None:
        return None if self.end is None else max(0.0, self.end - self.clock())

    def expired(self) -> bool:
        remaining = self.remaining()
        return remaining is not None and remaining <= 0


def _retryable(status: int, code: str | None) -> bool:
    return status in (502, 504) or (status == 503 and code is None)


def route_url(name: str, path: Mapping[str, str] | None = None) -> tuple[str, str]:
    """The method and the URL path of a named route, with path parameters escaped."""
    method, template = ROUTES[name]
    for value in (path or {}).values():
        if not str(value).strip("."):
            # `.` and `..` survive escaping and would be removed as dot segments.
            raise ValueError(f"{value!r} is not a valid id")
    escaped = {key: quote(str(value), safe="") for key, value in (path or {}).items()}
    return method, template.format(**escaped)


@dataclass
class Submitted:
    job: TranscriptionJob
    replayed: bool


class BackendClient:
    """An open connection to the backend; use `async with`."""

    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        admin_key: str | None = None,
        connect_timeout: float = 10.0,
        request_timeout: float = 30.0,
        idle_timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.base_url = base_url
        self.connect_timeout = connect_timeout
        self.request_timeout = request_timeout
        self.idle_timeout = idle_timeout
        self._admin_key = admin_key
        self._sleep = sleep
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            transport=transport,
            timeout=httpx.Timeout(request_timeout, connect=connect_timeout),
        )

    async def __aenter__(self) -> BackendClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._http.aclose()

    def timeout(self, deadline: Deadline | None = None, *, idle: bool = False) -> httpx.Timeout:
        """Per-request timeouts, cut to what is left of `deadline`."""
        total = self.idle_timeout if idle else self.request_timeout
        remaining = deadline.remaining() if deadline else None
        if remaining is not None:
            total = max(0.05, min(total, remaining))
        return httpx.Timeout(total, connect=min(self.connect_timeout, total))

    async def send(
        self,
        name: str,
        *,
        path: Mapping[str, str] | None = None,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        headers: Mapping[str, str] | None = None,
        deadline: Deadline | None = None,
        accept: tuple[int, ...] = (),
    ) -> httpx.Response:
        """Send one request with the retry rules; raise `BackendError` on failure.

        A status in `accept` is returned as an answer, not raised or retried.
        """
        method, url = route_url(name, path)
        write = method != "GET"
        attempts = 1 + READ_RETRIES if not write else 2
        for attempt in range(attempts):
            last = attempt == attempts - 1
            if deadline is not None and deadline.expired():
                raise BackendError(
                    Category.BACKEND_UNAVAILABLE, "time ran out waiting for the backend"
                )
            try:
                response = await self._http.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    headers=headers,
                    timeout=self.timeout(deadline),
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if last:
                    raise transport_error(write=write, sent=False) from exc
                await self._backoff(attempt, deadline)
                continue
            except httpx.TransportError as exc:
                if write or last:
                    raise transport_error(write=write, sent=True) from exc
                await self._backoff(attempt, deadline)
                continue
            if response.status_code < 400 or response.status_code in accept:
                return response
            error = classify_response(response.status_code, _json_or_none(response), write=write)
            if not write and not last and _retryable(response.status_code, error.code):
                await self._backoff(attempt, deadline)
                continue
            raise error
        raise AssertionError("unreachable")  # pragma: no cover

    async def _backoff(self, attempt: int, deadline: Deadline | None) -> None:
        delay = BACKOFF_S[min(attempt, len(BACKOFF_S) - 1)]
        remaining = deadline.remaining() if deadline else None
        if remaining is not None:
            delay = min(delay, remaining)
        await self._sleep(delay)

    async def _model(self, model: type[M], name: str, **kwargs: Any) -> M:
        response = await self.send(name, **kwargs)
        return parse_reply(model, response)

    # -- System ---------------------------------------------------------------------------

    async def health(self, deadline: Deadline | None = None) -> Health:
        return await self._model(Health, "health", deadline=deadline)

    async def readiness(self, deadline: Deadline | None = None) -> Readiness:
        """Readiness answers 503 with the same body while a dependency is down."""
        response = await self.send("ready", deadline=deadline, accept=(503,))
        return parse_reply(Readiness, response)

    async def version(self, deadline: Deadline | None = None) -> VersionOut:
        return await self._model(VersionOut, "version", deadline=deadline)

    async def capabilities(self, deadline: Deadline | None = None) -> Capabilities:
        return await self._model(Capabilities, "capabilities", deadline=deadline)

    async def engines(self, deadline: Deadline | None = None) -> EnginesOut:
        return await self._model(EnginesOut, "engines", deadline=deadline)

    async def engine(self, name: str) -> EngineOut:
        return await self._model(EngineOut, "get_engine", path={"name": name})

    async def patch_engines(self, body: EnginesPatch) -> EnginesOut:
        """Needs the admin key; it is sent in place of the service key for this call only."""
        if not self._admin_key:
            raise BackendError(
                Category.BACKEND_AUTH,
                "this server has no backend admin key (MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY)",
                write=True,
            )
        return await self._model(
            EnginesOut,
            "patch_engines",
            json=body.body(),
            headers={"Authorization": f"Bearer {self._admin_key}"},
        )

    # -- Transcriptions -------------------------------------------------------------------

    async def list_jobs(
        self, *, limit: int = 50, offset: int = 0, status: str | None = None
    ) -> TranscriptionJobList:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if status:
            params["status"] = status
        return await self._model(TranscriptionJobList, "list_jobs", params=params)

    async def get_job(self, job_id: str, deadline: Deadline | None = None) -> TranscriptionJob:
        return await self._model(
            TranscriptionJob, "get_job", path={"job_id": job_id}, deadline=deadline
        )

    async def cancel_job(self, job_id: str) -> TranscriptionJob:
        return await self._model(TranscriptionJob, "cancel_job", path={"job_id": job_id})

    async def delete_job(self, job_id: str) -> None:
        await self.send("delete_job", path={"job_id": job_id})

    async def segments(
        self,
        job_id: str,
        *,
        offset: int = 0,
        limit: int = 100,
        start_seconds: float | None = None,
        end_seconds: float | None = None,
        include_words: bool = False,
    ) -> SegmentPage:
        params: dict[str, Any] = {
            "offset": offset,
            "limit": limit,
            "include_words": "true" if include_words else "false",
        }
        if start_seconds is not None:
            params["start_seconds"] = start_seconds
        if end_seconds is not None:
            params["end_seconds"] = end_seconds
        return await self._model(SegmentPage, "segments", path={"job_id": job_id}, params=params)

    async def artifacts(self, job_id: str) -> list[Artifact]:
        response = await self.send("artifacts", path={"job_id": job_id})
        return parse_reply(list[Artifact], response)

    async def submit(
        self,
        key: str,
        content: AsyncIterator[bytes],
        headers: Mapping[str, str],
    ) -> Submitted:
        """One streamed submission attempt; `content` is the whole multipart body.

        The caller decides about resending: the `Idempotency-Key` makes that safe.
        """
        method, url = route_url("submit")
        try:
            response = await self._http.request(
                method,
                url,
                content=content,
                headers={**headers, "Idempotency-Key": key},
                timeout=self.timeout(idle=True),
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise transport_error(write=True, sent=False) from exc
        except httpx.TransportError as exc:
            raise transport_error(write=True, sent=True) from exc
        if response.status_code >= 400:
            raise classify_response(response.status_code, _json_or_none(response), write=True)
        job = parse_reply(TranscriptionJob, response)
        replayed = response.headers.get("idempotent-replayed", "").lower() == "true"
        return Submitted(job, replayed)

    async def submit_url(self, key: str, body: FromUrlRequest) -> Submitted:
        """One `from-url` submission attempt: the backend downloads the link itself.

        The same key makes a resend safe, and the reply handling is `submit`'s.
        """
        method, url = route_url("submit_url")
        try:
            response = await self._http.request(
                method,
                url,
                json=body.body(),
                headers={"Idempotency-Key": key},
                timeout=self.timeout(),
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise transport_error(write=True, sent=False) from exc
        except httpx.TransportError as exc:
            raise transport_error(write=True, sent=True) from exc
        if response.status_code >= 400:
            raise classify_response(response.status_code, _json_or_none(response), write=True)
        job = parse_reply(TranscriptionJob, response)
        replayed = response.headers.get("idempotent-replayed", "").lower() == "true"
        return Submitted(job, replayed)

    # -- Streams --------------------------------------------------------------------------

    @asynccontextmanager
    async def stream(
        self,
        name: str,
        path: Mapping[str, str],
        deadline: Deadline | None = None,
        idle: bool = True,
        headers: Mapping[str, str] | None = None,
    ) -> AsyncIterator[httpx.Response]:
        """Open a streamed `GET` (SSE or a download); raise `BackendError` on a failure status."""
        method, url = route_url(name, path)
        assert method == "GET"
        try:
            async with self._http.stream(
                "GET", url, timeout=self.timeout(deadline, idle=idle), headers=headers
            ) as response:
                if response.status_code >= 400:
                    await response.aread()
                    raise classify_response(
                        response.status_code, _json_or_none(response), write=False
                    )
                yield response
        except httpx.TransportError as exc:
            raise transport_error(write=False, sent=True) from exc


def parse_reply(model: type[T], response: httpx.Response) -> T:
    """Validate a 2xx body; a body that doesn't fit the contract is `backend_incompatible`."""
    try:
        return TypeAdapter(model).validate_python(response.json())
    except (ValueError, ValidationError):
        raise BackendError(
            Category.BACKEND_INCOMPATIBLE,
            "the backend's reply doesn't match its contract (a proxy, or another version?)",
        ) from None


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None
