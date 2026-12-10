"""The HTTP file routes: `PUT /uploads/<token>/<name>`, `GET /uploads/<token>` (a small upload
page) and `GET /files/<token>/<name>`.

An upload link is the only credential for its routes, so they take no bearer token. The uploaded
body is wrapped, chunk by chunk, into the multipart submission the link is bound to, after its
form fields, with an `Idempotency-Key` derived from the link, the file name and the request;
nothing is stored here. Bytes are counted against the backend's limit while streaming, and the
backend request is aborted past it. Logs carry the upload id, sizes and status codes only, never
file names or tokens.

Adapted from mx-tts-mcp `src/mx_tts_mcp/files/transfer_routes.py` (fa2fd6c).
"""

from __future__ import annotations

import html
import logging
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.requests import ClientDisconnect, Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from ..backend.errors import BackendError, Category
from ..backend.transfer import MultipartUpload, TooLarge
from ..tasks import refs
from ..tasks.common import Backend
from ..tasks.transcribe import content_type_for, upload_key
from .links import DownloadLinks, UploadLinks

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
GONE_PAGE = (
    "<!doctype html><meta charset=utf-8><title>Link expired</title><p>This upload link is "
    "invalid, used or expired. Ask the assistant for a new one.</p>"
)


def register_routes(
    mcp: Any,
    backend: Backend,
    uploads: UploadLinks,
    downloads: DownloadLinks,
) -> None:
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
            job = submitted.job
            result = {
                "status": "done",
                "ref": refs.make(job.id),
                "job_status": job.status,
                "replayed": submitted.replayed,
                "size_bytes": body.sent,
            }
            status_code = 200
        except TooLarge:
            result = {
                "status": "failed",
                "category": str(Category.TOO_LARGE),
                "detail": f"the file passed the backend's {grant.limit_bytes}-byte limit",
            }
            status_code = 413
        except ClientDisconnect:
            result = {
                "status": "failed",
                "category": str(Category.INVALID),
                "detail": "the upload stopped before it finished; nothing was stored. Ask for a "
                "new link and upload it again",
            }
            status_code = 400
        except BackendError as exc:
            result = {"status": "failed", "category": str(exc.category), "detail": exc.detail}
            if exc.code:
                result["code"] = exc.code
            if exc.category is Category.OUTCOME_UNKNOWN and declared in (None, body.sent):
                # check_upload can settle it from the bytes' hash and the request.
                result["sha256"] = body.sha256
                result["size_bytes"] = body.sent
            status_code = STATUS_FOR.get(exc.category, 502)
        except Exception as exc:  # anything else may still have reached the backend
            logger.warning("upload %s failed (%s)", grant.upload_id, type(exc).__name__)
            result = {
                "status": "failed",
                "category": str(Category.OUTCOME_UNKNOWN),
                "detail": "the upload failed; the backend may or may not have it",
            }
            status_code = 502
        finally:
            grant.busy = False
        grant.results[file_name] = result
        logger.info(
            "upload %s for %s: %s, %d bytes in %.1f s (%s)",
            grant.upload_id,
            grant.client,
            result["status"],
            body.sent,
            time.monotonic() - started,
            status_code,
        )
        public = {k: v for k, v in result.items() if k in ("status", "ref", "category", "detail")}
        return JSONResponse(public, status_code=status_code)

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
