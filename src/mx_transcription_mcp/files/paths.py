"""Local file rules for stdio: read only inside the file roots, write only in the output dir.

Copied from mx-tts-mcp `src/mx_tts_mcp/files/paths.py` (fa2fd6c); only the setting's name in
the messages changed.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path, PurePosixPath, PureWindowsPath


class PathRefused(ValueError):
    """A local path the server won't read or write. The message is safe to show the caller."""


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def resolve_input(value: str, roots: Sequence[Path]) -> Path:
    """The real path of a readable file inside one of `roots`; `..` and symlinks can't escape."""
    if not roots:
        raise PathRefused(
            "this server reads no local files: set MX_TRANSCRIPTION_MCP_FILE_ROOTS to allow a "
            "folder"
        )
    if not value.strip():
        raise PathRefused("the path is empty")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise PathRefused(f"{value!r} is not an absolute path")
    real = Path(os.path.realpath(candidate))
    real_roots = [Path(os.path.realpath(root)) for root in roots]
    if not any(_inside(real, root) for root in real_roots):
        raise PathRefused(f"{value!r} is outside the folders this server may read")
    if not real.is_file():
        raise PathRefused(f"{value!r} is not a file")
    return real


def resolve_output(save_as: str, output_dir: Path) -> Path:
    """A path for `save_as` inside `output_dir`; `..`, absolute paths and drives fail."""
    if not save_as.strip():
        raise PathRefused("save_as is empty")
    if PurePosixPath(save_as).is_absolute() or PureWindowsPath(save_as).is_absolute():
        raise PathRefused("save_as must be a relative name inside the output folder")
    parts = PurePosixPath(save_as.replace("\\", "/")).parts
    if any(part in ("..", "") for part in parts):
        raise PathRefused("save_as must not contain '..'")
    root = Path(os.path.realpath(output_dir))
    target = root.joinpath(*parts)
    existing = target.parent
    while not existing.exists() and existing != root and _inside(existing, root):
        existing = existing.parent
    if not _inside(Path(os.path.realpath(existing)), root):
        raise PathRefused("save_as must stay inside the output folder")
    if target.is_symlink():
        raise PathRefused("save_as names a symbolic link")
    return target
