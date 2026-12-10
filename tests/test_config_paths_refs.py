"""Configuration defaults, local path rules and transcription refs.

Adapted from mx-tts-mcp `tests/test_config_paths_refs.py` (fa2fd6c).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from mx_transcription_mcp.config import AppConfig, MxtMcpConfig, ServerConfig
from mx_transcription_mcp.files.paths import PathRefused, resolve_input, resolve_output
from mx_transcription_mcp.tasks import refs

PREFIX = "MX_TRANSCRIPTION_MCP_"


def test_server_binds_loopback_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_HOST", raising=False)
    assert ServerConfig().host == "127.0.0.1"
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    assert ServerConfig().host == "0.0.0.0"


def test_config_reads_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(PREFIX + "BACKEND_URL", "http://localhost:8020/")
    monkeypatch.setenv(PREFIX + "BACKEND_API_KEY", "not-shown-anywhere")
    monkeypatch.setenv(PREFIX + "BACKEND_ADMIN_KEY", "admin-not-shown")
    monkeypatch.setenv(PREFIX + "FILE_ROOTS", f"{tmp_path}/a,{tmp_path}/b")
    config = AppConfig()
    assert config.mxt.backend_url == "http://localhost:8020"
    assert config.mxt.file_roots == [tmp_path / "a", tmp_path / "b"]
    assert "not-shown-anywhere" not in repr(config) and "admin-not-shown" not in repr(config)
    assert config.mxt.output_dir.is_absolute()


def test_safe_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("FILE_ROOTS", "ENABLE_ADMIN_TOOLS", "ENABLE_DELETE_TOOLS", "TOKENS_FILE"):
        monkeypatch.delenv(PREFIX + name, raising=False)
    config = MxtMcpConfig(backend_url="http://b")
    assert config.file_roots == []
    assert not config.enable_admin_tools and not config.enable_delete_tools
    assert config.tokens_file is None and config.backend_admin_key is None


def test_missing_or_bad_backend_url_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(PREFIX + "BACKEND_URL", raising=False)
    with pytest.raises(ValueError):
        AppConfig()
    with pytest.raises(ValueError):
        MxtMcpConfig(backend_url="ftp://nope")


def test_input_paths_stay_inside_roots(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    inside = root / "talk.wav"
    inside.write_bytes(b"x")
    outside = tmp_path / "secret.wav"
    outside.write_bytes(b"x")
    (root / "link.wav").symlink_to(outside)
    assert resolve_input(str(inside), [root]) == inside.resolve()
    for bad in (str(outside), str(root / ".." / "secret.wav"), str(root / "link.wav"), "talk.wav"):
        with pytest.raises(PathRefused):
            resolve_input(bad, [root])
    with pytest.raises(PathRefused, match="FILE_ROOTS"):
        resolve_input(str(inside), [])
    with pytest.raises(PathRefused, match="not a file"):
        resolve_input(str(root), [root])


def test_output_names_stay_inside_output_dir(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert resolve_output("a/b.srt", out) == out.resolve() / "a" / "b.srt"
    for bad in ("../x.srt", "/etc/x", "a/../../x", "C:\\x.srt", ""):
        with pytest.raises(PathRefused):
            resolve_output(bad, out)
    out.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, out / "escape")
    with pytest.raises(PathRefused):
        resolve_output("escape/x.srt", out)


def test_refs_round_trip() -> None:
    job = "0123456789abcdef0123456789abcdef"
    assert refs.make(job) == f"transcription:{job}"
    assert refs.parse(f"transcription:{job}") == job
    assert refs.parse(f"  transcription:{job} ") == job


@pytest.mark.parametrize(
    "value",
    [
        "", "abc", "transcription:", "transcription:abc", "transcription:" + "g" * 32,
        "transcription:" + "A" * 32, "transcription:" + "a" * 33, "Transcription:" + "a" * 32,
        "tts:" + "a" * 32, "a" * 32, "transcription:" + "a" * 32 + ":x",
        "transcription:../" + "a" * 29, "transcription-workflow-" + "a" * 32,
    ],
)  # fmt: skip
def test_bad_refs_are_refused(value: str) -> None:
    with pytest.raises(refs.RefError):
        refs.parse(value)
