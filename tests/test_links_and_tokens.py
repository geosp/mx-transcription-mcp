"""Link registries and the token file, as units.

Adapted from mx-tts-mcp `tests/test_links_and_tokens.py` (fa2fd6c).
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

import pytest

from mx_transcription_mcp.auth import TokenFile, TokenFileError, hash_token, scope_check
from mx_transcription_mcp.backend.models import SubmitFields
from mx_transcription_mcp.files.links import (
    DownloadLinks,
    UploadLinks,
    check_upload_name,
    url_safe_name,
)
from mx_transcription_mcp.tasks.common import TaskError
from mx_transcription_mcp.token_cli import main as token_main

FIELDS = SubmitFields(engine="faster-whisper", language=None, word_timestamps=False,
                      formats=["json", "txt"], options={})  # fmt: skip


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_upload_links_expire_get_used_up_and_keep_results() -> None:
    clock = Clock()
    links = UploadLinks(ttl_s=60, result_ttl_s=3600, per_client=5, total=20, clock=clock)
    token, grant = links.create("a", FIELDS, ["x.mp3", "y.mp3"], 100)
    assert links.for_token(token) is grant and links.for_token("other") is None
    grant.remaining.discard("x.mp3")
    assert links.for_token(token) is grant  # one name left
    grant.remaining.discard("y.mp3")
    assert links.for_token(token) is None  # used up
    token2, grant2 = links.create("a", FIELDS, ["z.mp3"], 100)
    clock.now += 61
    assert links.for_token(token2) is None  # expired
    assert grant2.status(clock.now) == "expired"
    assert links.by_id(grant2.upload_id, "a") is grant2  # results outlive the link
    assert links.by_id(grant2.upload_id, "b") is None  # other clients can't read them
    clock.now += 3600
    assert links.by_id(grant2.upload_id, "a") is None


def test_upload_link_caps() -> None:
    links = UploadLinks(ttl_s=60, result_ttl_s=60, per_client=2, total=3, clock=Clock())
    links.create("a", FIELDS, ["1.mp3"], 1)
    links.create("a", FIELDS, ["2.mp3"], 1)
    with pytest.raises(TaskError, match="this client"):
        links.create("a", FIELDS, ["3.mp3"], 1)
    links.create("b", FIELDS, ["4.mp3"], 1)
    with pytest.raises(TaskError, match="too many"):
        links.create("c", FIELDS, ["5.mp3"], 1)


@pytest.mark.parametrize(
    "names", [[], [f"{i}.mp3" for i in range(11)], ["a.mp3", "a.mp3"], ["../a.mp3"], ['a".mp3']]
)
def test_upload_link_names_are_checked(names: list[str]) -> None:
    links = UploadLinks(ttl_s=60, result_ttl_s=60, per_client=5, total=5, clock=Clock())
    with pytest.raises(TaskError):
        links.create("a", FIELDS, names, 1)


@pytest.mark.parametrize("name", ["", ".", "..", "a/b.mp3", "a\\b.mp3", "a\nb.mp3", "x" * 201])
def test_plain_names_only(name: str) -> None:
    with pytest.raises(TaskError):
        check_upload_name(name)


def test_url_safe_names() -> None:
    assert url_safe_name("my talk (2).srt") == "my_talk_2_.srt"
    assert url_safe_name("...") == "download"
    assert url_safe_name("ünï.vtt") == "n_.vtt"


def test_tokens_are_never_kept_in_clear() -> None:
    links = UploadLinks(ttl_s=60, result_ttl_s=60, per_client=5, total=5, clock=Clock())
    token, _ = links.create("a", FIELDS, ["1.mp3"], 1)
    assert token not in repr(links.__dict__)
    downloads = DownloadLinks(ttl_s=60, clock=Clock())
    dtoken = downloads.create({"job_id": "j", "fmt": "srt"}, "a.srt", "a.srt")
    assert dtoken not in repr(downloads.__dict__) and downloads.for_token(dtoken) is not None


def test_download_links_expire() -> None:
    clock = Clock()
    downloads = DownloadLinks(ttl_s=10, clock=clock)
    token = downloads.create({"job_id": "j", "fmt": "srt"}, "f.srt", "f.srt")
    clock.now += 11
    assert downloads.for_token(token) is None


def write_tokens(path: Path, **scopes: list[str]) -> dict[str, str]:
    tokens = {name: secrets.token_urlsafe(16) for name in scopes}
    entries = [{"name": n, "sha256": hash_token(t), "scopes": scopes[n]} for n, t in tokens.items()]
    path.write_text(json.dumps(entries))
    return tokens


def test_token_file_lookup_reload_and_revoke(tmp_path: Path) -> None:
    path = tmp_path / "tokens.json"
    tokens = write_tokens(path, laptop=["read", "write"], owner=["read", "delete", "admin"])
    file = TokenFile(path)
    entry = file.lookup(tokens["laptop"])
    assert entry is not None and entry.name == "laptop" and entry.scopes == ["read", "write"]
    assert file.lookup("wrong") is None
    new = write_tokens(path, owner=["read"])
    os.utime(path, ns=(time.time_ns(), time.time_ns() + 10**9))
    assert file.lookup(tokens["laptop"]) is None  # revoked without a restart
    assert file.lookup(new["owner"]) is not None
    path.write_text("broken")
    os.utime(path, ns=(time.time_ns(), time.time_ns() + 2 * 10**9))
    assert file.lookup(new["owner"]) is None  # a broken file accepts nothing
    path.unlink()
    assert file.lookup(new["owner"]) is None  # a deleted file revokes everything


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        '[{"name": "x", "sha256": "short", "scopes": ["read"]}]',
        '[{"name": "x", "sha256": "' + "a" * 64 + '", "scopes": ["root"]}]',
        '[{"name": "x", "sha256": "' + "a" * 64 + '", "scopes": []}]',
    ],
)
def test_bad_token_files_are_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "tokens.json"
    path.write_text(content)
    with pytest.raises(TokenFileError) as info:
        TokenFile(path)
    assert "a" * 64 not in str(info.value)
    with pytest.raises(TokenFileError):
        TokenFile(tmp_path / "missing.json")


def test_scope_check_and_no_auth() -> None:
    from fastmcp.server.auth import AccessToken

    class Ctx:
        def __init__(self, token: AccessToken | None) -> None:
            self.token = token
            self.component = None

    reader = AccessToken(token="t", client_id="r", scopes=["read"])
    assert scope_check("read", no_auth=False)(Ctx(reader))  # type: ignore[arg-type]
    assert not scope_check("write", no_auth=False)(Ctx(reader))  # type: ignore[arg-type]
    assert not scope_check("delete", no_auth=False)(Ctx(reader))  # type: ignore[arg-type]
    assert not scope_check("read", no_auth=False)(Ctx(None))  # type: ignore[arg-type]
    assert scope_check("read", no_auth=True)(Ctx(None))  # type: ignore[arg-type]
    assert not scope_check("write", no_auth=True)(Ctx(None))  # type: ignore[arg-type]


def test_token_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert token_main(["--name", "laptop", "--scopes", "read,write"]) == 0
    out = capsys.readouterr().out.splitlines()
    token = out[0].rsplit(" ", 1)[1]
    entry = json.loads(out[-1])
    assert entry == {"name": "laptop", "sha256": hash_token(token), "scopes": ["read", "write"]}
    with pytest.raises(SystemExit):
        token_main(["--name", "x", "--scopes", "root"])
