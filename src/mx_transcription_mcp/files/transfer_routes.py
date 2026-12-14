"""The HTTP file routes: `PUT /uploads/<token>/<name>`, `GET /uploads/<token>` (a small upload
page) and `GET /files/<token>/<name>`.

An upload link is the only credential for its routes, so they take no bearer token. Uploads go
one of two ways:

- **Streamed** (the default). The body is wrapped, chunk by chunk, into the multipart submission
  the link is bound to, after its form fields, with an `Idempotency-Key` derived from the link,
  the file name and the request; nothing is stored here. Repeats converge within a link.
- **Spooled** (`MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS=true`). The body is written to a private
  temporary file (0600) and hashed first, then submitted like a local file over stdio: an
  identical recent job is returned without uploading, otherwise the key comes from the bytes'
  SHA-256 and the request, and a lost reply is resent from the file. The same file through any
  link converges on one job. The file is deleted when the request ends, whatever happens; a
  failure before the backend is reached leaves the name open for another try on the same link.

Either way bytes are counted against the backend's limit while they arrive. Logs carry the upload
id, sizes and status codes only, never file names or tokens.

Adapted from mx-tts-mcp `src/mx_tts_mcp/files/transfer_routes.py` (fa2fd6c).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import logging
import os
import tempfile
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError
from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from ..backend.errors import BackendError, Category
from ..backend.models import TranscriptionJob
from ..backend.transfer import MultipartUpload, TooLarge
from ..replies import UploadFileResult, dump, refused_keys
from ..tasks import refs
from ..tasks.common import Backend, TaskError
from ..tasks.transcribe import Source, content_type_for, find_or_submit, upload_key
from .links import DownloadLinks, UploadGrant, UploadLinks

logger = logging.getLogger(__name__)

PASS_HEADERS = (
    "content-type",
    "content-length",
    "content-range",
    "accept-ranges",
    "etag",
    "last-modified",
)
STATUS_FOR = {
    Category.INVALID: 422,
    Category.NOT_FOUND: 404,
    Category.TOO_LARGE: 413,
    Category.CONFLICT: 409,
    Category.ENGINE_DISABLED: 409,
    Category.ENGINE_UNAVAILABLE: 503,
    Category.BACKEND_UNAVAILABLE: 503,
}
UPLOAD_PAGE = (Path(__file__).parent / "upload_page.html").read_text()
SPOOL_WRITE = 1024 * 1024
GONE_PAGE = (
    "<!doctype html><meta charset=utf-8><title>Link expired</title><p>This upload link is "
    "invalid, used or expired. Ask the assistant for a new one.</p>"
)


@dataclass(frozen=True)
class Spool:
    """Spooling is on: where the files go (None for the system temporary folder), and how many
    recent jobs to check for an identical one."""

    directory: Path | None
    scan_limit: int


async def spool_body(
    stream: AsyncIterator[bytes], directory: Path | None, limit: int
) -> tuple[Path, int, str]:
    """Write an upload to a new private file, hashing it; returns the path, size and SHA-256.

    Writes and hashing run in a worker thread, a megabyte at a time. The file is removed if
    anything goes wrong, including the size passing `limit`.
    """
    fd, name = tempfile.mkstemp(prefix=".mxtm-upload-", dir=directory)  # 0600, O_EXCL
    path = Path(name)
    digest = hashlib.sha256()
    size = 0
    pending = bytearray()

    def write(out: Any, data: bytes) -> None:
        out.write(data)
        digest.update(data)

    try:
        with os.fdopen(fd, "wb") as out:
            async for chunk in stream:
                size += len(chunk)
                if size > limit:
                    raise TooLarge()
                pending += chunk
                if len(pending) >= SPOOL_WRITE:
                    data = bytes(pending)
                    pending.clear()
                    await asyncio.to_thread(write, out, data)
            if pending:
                await asyncio.to_thread(write, out, bytes(pending))
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, size, digest.hexdigest()


def file_done(job: TranscriptionJob, **fields: Any) -> dict[str, Any]:
    """An uploaded file's result when it started, or found, a transcription."""
    return _file_result(
        {"status": "done", "ref": refs.make(job.id), "job_status": job.status, **fields}
    )


def file_failed(category: Category, detail: str, **fields: Any) -> dict[str, Any]:
    """An uploaded file's result when it started none, and why."""
    return _file_result({"status": "failed", "category": str(category), "detail": detail, **fields})


def _file_result(fields: dict[str, Any]) -> dict[str, Any]:
    """A file's result through its model; a key the model refuses is left out and logged by name.

    Results are recorded after the backend may have acted, and inside the handlers that report
    its failures, so a model that drifted from its builder must cost an optional key, never the
    result or its ref: losing either would send the user to upload again and make a second job.
    The keys a result always carries (`status`, `ref`, `job_status`, `category`, `detail`) come
    from values typed where they are made (`refs.make`, the backend client's `JobStatus`,
    `Category`) and pinned by tests, so a drift there fails CI rather than reaching this fallback.
    """
    try:
        return dump(UploadFileResult, fields)
    except ValidationError as exc:
        refused = refused_keys(exc)
        logger.warning(
            "left out %s from an upload result: its model refused it", ", ".join(refused)
        )
        return dump(UploadFileResult, {k: v for k, v in fields.items() if k not in refused})


def register_routes(
    mcp: Any,
    backend: Backend,
    uploads: UploadLinks,
    downloads: DownloadLinks,
    spool: Spool | None = None,
) -> None:
    def finish(
        grant: UploadGrant,
        file_name: str,
        result: dict[str, Any],
        status_code: int,
        size: int,
        started: float,
    ) -> Response:
        grant.results[file_name] = result
        logger.info(
            "upload %s for %s: %s, %d bytes in %.1f s (%s)",
            grant.upload_id,
            grant.client,
            result["status"],
            size,
            time.monotonic() - started,
            status_code,
        )
        public = {k: v for k, v in result.items() if k in ("status", "ref", "category", "detail")}
        return JSONResponse(public, status_code=status_code)

    async def spooled(
        request: Request, grant: UploadGrant, file_name: str, content_type: str, spool: Spool
    ) -> Response:
        grant.busy = True
        started = time.monotonic()
        path: Path | None = None
        size = 0
        result: dict[str, Any]
        try:
            # Nothing reaches the backend until the whole file is here, so a failure in this
            # part leaves the name open for another try on the same link.
            try:
                path, size, sha = await spool_body(
                    request.stream(), spool.directory, grant.limit_bytes
                )
            except TooLarge:
                result = file_failed(
                    Category.TOO_LARGE,
                    f"the file passed the backend's {grant.limit_bytes}-byte limit",
                )
                return finish(grant, file_name, result, 413, grant.limit_bytes, started)
            except ClientDisconnect:
                result = file_failed(
                    Category.INVALID,
                    "the upload stopped before it finished; nothing was sent to the backend. "
                    "Upload it again with the same link",
                )
                return finish(grant, file_name, result, 400, size, started)
            except OSError as exc:
                logger.warning("upload %s: spooling failed (%s)", grant.upload_id, exc.strerror)
                result = file_failed(
                    Category.BACKEND_UNAVAILABLE,
                    "this server couldn't store the upload (its disk may be full); nothing was "
                    "sent to the backend. Try again later with the same link",
                )
                return finish(grant, file_name, result, 503, size, started)
            if size == 0:
                result = file_failed(Category.INVALID, "the upload is empty")
                return finish(grant, file_name, result, 400, 0, started)
            grant.remaining.discard(file_name)
            source = Source(path, file_name, content_type, size, sha)
            try:
                async with backend.session() as api:
                    outcome = await find_or_submit(
                        api,
                        grant.fields,
                        source,
                        grant.limit_bytes,
                        resubmit=grant.resubmit,
                        scan_limit=spool.scan_limit,
                    )
                result = file_done(outcome.job, **outcome.found(), size_bytes=size)
                status_code = 200
            except (TaskError, BackendError) as exc:
                category = exc.category
                detail = exc.message if isinstance(exc, TaskError) else exc.detail
                if category is Category.BACKEND_UNAVAILABLE and isinstance(exc, TaskError):
                    # Resent and never answered: the job may exist. The key is the bytes' own,
                    # so check_upload or another upload of the same file settles it.
                    category = Category.OUTCOME_UNKNOWN
                failed: dict[str, Any] = {}
                if isinstance(exc, BackendError) and exc.code:
                    failed["code"] = exc.code
                if category is Category.OUTCOME_UNKNOWN:
                    failed.update(sha256=sha, size_bytes=size)
                result = file_failed(category, detail, **failed)
                status_code = STATUS_FOR.get(category, 502)
            except Exception as exc:  # anything else may still have reached the backend
                logger.warning("upload %s failed (%s)", grant.upload_id, type(exc).__name__)
                result = file_failed(
                    Category.OUTCOME_UNKNOWN,
                    "the upload failed; the backend may or may not have it",
                    sha256=sha,
                    size_bytes=size,
                )
                status_code = 502
            return finish(grant, file_name, result, status_code, size, started)
        finally:
            grant.busy = False
            if path is not None:
                path.unlink(missing_ok=True)

    async def upload_form(request: Request) -> Response:
        grant = uploads.for_token(request.path_params["token"])
        if grant is None:
            return HTMLResponse(GONE_PAGE, status_code=404)
        names = ", ".join(html.escape(n) for n in sorted(grant.remaining))
        minutes = max(1, int((grant.expires_at - uploads.clock()) / 60))
        multiple = "multiple" if len(grant.remaining) > 1 else ""
        page = UPLOAD_PAGE.replace("__NAMES__", names).replace("__MINUTES__", str(minutes))
        return HTMLResponse(page.replace("__MULTIPLE__", multiple))

    async def upload(request: Request) -> Response:
        grant = uploads.for_token(request.path_params["token"])
        if grant is None:
            return JSONResponse(
                {"error": "this upload link is invalid, used or expired"}, status_code=404
            )
        file_name = request.path_params["file_name"]
        if file_name not in grant.remaining:
            return JSONResponse(
                {"error": f"this link takes only: {', '.join(sorted(grant.remaining))}"},
                status_code=400,
            )
        if grant.busy:
            return JSONResponse(
                {"error": "another upload on this link is in progress"}, status_code=409
            )
        try:
            declared = (
                int(request.headers["content-length"])
                if "content-length" in request.headers
                else None
            )
        except ValueError:
            return JSONResponse({"error": "invalid Content-Length"}, status_code=400)
        if declared is not None and declared > grant.limit_bytes:
            return JSONResponse(
                {"error": f"too large: the backend takes at most {grant.limit_bytes} bytes"},
                status_code=413,
            )
        if declared == 0:
            return JSONResponse({"error": "the upload is empty"}, status_code=400)
        content_type = (request.headers.get("content-type") or "").split(";")[0].strip()
        if not content_type.startswith(("audio/", "video/")):
            content_type = content_type_for(file_name)
        if spool is not None:
            return await spooled(request, grant, file_name, content_type, spool)
        body = MultipartUpload(
            grant.fields.form(),
            file_name,
            content_type,
            request.stream(),
            grant.limit_bytes,
            declared_size=declared,
        )
        key = upload_key(grant.fields, grant.upload_id, file_name)
        grant.busy = True
        # From here the attempt may reach the backend, so the name is used up whatever happens.
        grant.remaining.discard(file_name)
        started = time.monotonic()
        result: dict[str, Any]
        try:
            async with backend.session() as api:
                submitted = await api.submit(key, body.stream(), body.headers)
            result = file_done(submitted.job, replayed=submitted.replayed, size_bytes=body.sent)
            status_code = 200
        except TooLarge:
            result = file_failed(
                Category.TOO_LARGE,
                f"the file passed the backend's {grant.limit_bytes}-byte limit",
            )
            status_code = 413
        except ClientDisconnect:
            result = file_failed(
                Category.INVALID,
                "the upload stopped before it finished; nothing was stored. Ask for a new link "
                "and upload it again",
            )
            status_code = 400
        except BackendError as exc:
            failed: dict[str, Any] = {}
            if exc.code:
                failed["code"] = exc.code
            if exc.category is Category.OUTCOME_UNKNOWN and declared in (None, body.sent):
                # check_upload can settle it from the bytes' hash and the request.
                failed.update(sha256=body.sha256, size_bytes=body.sent)
            result = file_failed(exc.category, exc.detail, **failed)
            status_code = STATUS_FOR.get(exc.category, 502)
        except Exception as exc:  # anything else may still have reached the backend
            logger.warning("upload %s failed (%s)", grant.upload_id, type(exc).__name__)
            result = file_failed(
                Category.OUTCOME_UNKNOWN, "the upload failed; the backend may or may not have it"
            )
            status_code = 502
        finally:
            grant.busy = False
        return finish(grant, file_name, result, status_code, body.sent, started)

    async def download(request: Request) -> Response:
        grant = downloads.for_token(request.path_params["token"])
        if grant is None or request.path_params["filename"] != grant.url_name:
            return JSONResponse(
                {"error": "this download link is invalid or expired"}, status_code=404
            )
        headers = {"Range": request.headers["range"]} if "range" in request.headers else None
        session = backend.session()
        context = session.stream("artifact", grant.path, headers=headers)
        try:
            response = await context.__aenter__()
        except BackendError as exc:
            await session.__aexit__(None, None, None)
            status = 416 if exc.status == 416 else 502  # a bad Range is the caller's to fix
            return JSONResponse(
                {"error": exc.detail, "category": str(exc.category)}, status_code=status
            )

        async def body() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes(64 * 1024):
                    yield chunk
            finally:
                await context.__aexit__(None, None, None)
                await session.__aexit__(None, None, None)

        try:
            out_headers = {k: v for k, v in response.headers.items() if k.lower() in PASS_HEADERS}
            # An ASCII fallback plus the real name in RFC 5987 form: any name, never a 500.
            out_headers["Content-Disposition"] = (
                f'attachment; filename="{grant.url_name}"; '
                f"filename*=UTF-8''{quote(grant.filename, safe='')}"
            )
            return StreamingResponse(body(), status_code=response.status_code, headers=out_headers)
        except Exception:
            await context.__aexit__(None, None, None)
            await session.__aexit__(None, None, None)
            raise

    mcp.custom_route("/uploads/{token}", methods=["GET"], include_in_schema=False)(upload_form)
    mcp.custom_route("/uploads/{token}/{file_name}", methods=["PUT"], include_in_schema=False)(
        upload
    )
    mcp.custom_route("/files/{token}/{filename}", methods=["GET"], include_in_schema=False)(
        download
    )
