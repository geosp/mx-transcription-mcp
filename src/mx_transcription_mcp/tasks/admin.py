"""`configure_engines` and `delete_transcription`: off unless the operator turns them on.

Adapted from mx-tts-mcp `src/mx_tts_mcp/tasks/admin.py` (fa2fd6c).
"""

from __future__ import annotations

from typing import Any

from ..backend.client import BackendClient
from ..backend.errors import Category
from ..backend.models import EnginesOut, EnginesPatch
from . import refs
from .common import TaskError


def _view(engines: EnginesOut) -> dict[str, Any]:
    return {
        "default_engine": engines.default_engine,
        "enabled_engines": engines.enabled_engines,
        "states": {e.name: e.state for e in engines.engines},
    }


async def configure_engines(
    api: BackendClient, enabled_engines: list[str] | None, default_engine: str | None
) -> dict[str, Any]:
    if enabled_engines is None and default_engine is None:
        raise TaskError(Category.INVALID, "give enabled_engines, default_engine or both")
    if enabled_engines is not None and not enabled_engines:
        raise TaskError(Category.INVALID, "enabled_engines must name at least one engine")
    before = await api.engines()
    installed = {e.name for e in before.engines}
    unknown = sorted({*(enabled_engines or []), *([default_engine] if default_engine else [])})
    unknown = [name for name in unknown if name not in installed]
    if unknown:
        raise TaskError(
            Category.INVALID,
            f"unknown engine(s) {unknown}; installed: {', '.join(sorted(installed))}",
        )
    after = await api.patch_engines(
        EnginesPatch(enabled_engines=enabled_engines, default_engine=default_engine)
    )
    return {"before": _view(before), "after": _view(after)}


async def delete_transcription(
    api: BackendClient, ref_value: str, confirm_ref: str
) -> dict[str, Any]:
    job_id = refs.parse(ref_value)
    ref = refs.make(job_id)
    if confirm_ref.strip() != ref:
        raise TaskError(
            Category.INVALID,
            "confirm_ref must repeat the ref being deleted exactly; nothing was deleted",
            f"Call again with confirm_ref={ref!r} once the user has agreed.",
        )
    await api.delete_job(job_id)
    return {"deleted": ref}
