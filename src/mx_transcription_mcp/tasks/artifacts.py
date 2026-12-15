"""`get_artifact`: a finished transcript file, saved (stdio) or linked (HTTP), never inline.

The backend lists each artifact's format, content type, size and SHA-256; a saved file is
checked against that listing before it is put in place.

Adapted from mx-tts-mcp `src/mx_tts_mcp/tasks/artifacts.py` (fa2fd6c).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..backend.client import BackendClient
from ..backend.errors import BackendError, Category
from ..backend.models import ARTIFACT_FORMATS, Artifact, TranscriptionJob
from ..backend.transfer import download_to
from ..files.links import url_safe_name
from ..files.paths import resolve_output
from . import refs
from .common import TaskError
from .transcripts import require_complete


@dataclass
class Target:
    job: TranscriptionJob
    artifact: Artifact
    default_name: str

    @property
    def path(self) -> dict[str, str]:
        return {"job_id": self.job.id, "fmt": self.artifact.format}

    def view(self) -> dict[str, Any]:
        return {
            "ref": refs.make(self.job.id),
            "format": self.artifact.format,
            "content_type": self.artifact.content_type,
            "size_bytes": self.artifact.size_bytes,
            "sha256": self.artifact.sha256,
        }


def linked_view(target: Target, link: dict[str, Any]) -> dict[str, Any]:
    """get_artifact's remote reply: the artifact and its download link."""
    return {**target.view(), **link}


def default_name(job: TranscriptionJob, fmt: str) -> str:
    """`<source stem>-<job id prefix>.<format>`, safe in a path and a URL.

    A URL job names its download, so it has a file name here too; before one lands there is none,
    and the fallback keeps the name valid (D3, 2.1).
    """
    stem = (job.source.filename or "").rsplit(".", 1)[0] or "transcript"
    return f"{url_safe_name(stem)[:80]}-{job.id[:8]}.{fmt}"


async def artifact_target(api: BackendClient, ref_value: str, fmt: str) -> Target:
    """The listed artifact of a complete job in `fmt`."""
    job_id = refs.parse(ref_value)
    fmt = (fmt or "").strip().lower()
    if fmt not in ARTIFACT_FORMATS:
        raise TaskError(Category.INVALID, f"format must be one of {', '.join(ARTIFACT_FORMATS)}")
    job = await api.get_job(job_id)
    require_complete(job)
    listing = await api.artifacts(job_id)
    artifact = next((a for a in listing if a.format == fmt), None)
    if artifact is None:
        made = ", ".join(a.format for a in listing) or "none"
        raise TaskError(
            Category.INVALID,
            f"this transcription has no {fmt} file: it was not requested (made: {made})",
            "Ask for one of the formats it has; json is always made.",
        )
    return Target(job, artifact, default_name(job, fmt))


async def save_artifact(
    api: BackendClient,
    ref_value: str,
    fmt: str,
    output_dir: Path,
    *,
    save_as: str | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    target = await artifact_target(api, ref_value, fmt)
    destination = resolve_output(save_as or target.default_name, output_dir)
    try:
        saved = await download_to(
            api,
            "artifact",
            target.path,
            destination,
            expected_size=target.artifact.size_bytes,
            expected_sha256=target.artifact.sha256,
            overwrite=overwrite,
        )
    except BackendError as exc:
        if exc.category is Category.INVALID and "already exists" in exc.detail:
            raise TaskError(
                Category.INVALID,
                f"{destination.name} already exists in the output folder; nothing was written",
                "Call again with overwrite=true to replace it, or choose another save_as.",
            ) from None
        raise
    return {
        **target.view(),
        "path": str(saved.path),
        "verified": True,
    }
