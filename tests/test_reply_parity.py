"""Success replies don't change on the wire (R4 of the typed-contracts plan).

The fixtures were recorded from `tests/reply_scenarios.py` before the replies were typed: text
and structured content of every edge scenario, normalized. Re-record them only for a change
that is meant to alter a reply: `MXT_RECORD_REPLIES=1 uv run pytest tests/test_reply_parity.py`.
"""

from __future__ import annotations

import getpass
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from .conftest import LiveServer
from .fake_backend.app import FakeBackend
from .reply_scenarios import http_replies, normalize, stdio_replies

FIXTURES = Path(__file__).parent / "fixtures" / "replies"
RECORD = os.environ.get("MXT_RECORD_REPLIES") == "1"


def check(replies: dict[str, Any], path: Path) -> None:
    if RECORD:  # a recording is not a check: compare in a run without the variable
        path.write_text(json.dumps(replies, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
        pytest.skip(f"recorded {path.name}; run again without MXT_RECORD_REPLIES to compare")
    expected = json.loads(path.read_text())
    assert sorted(replies) == sorted(expected)
    for name, reply in expected.items():
        assert replies[name] == reply, name


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_replies_match_the_recorded_ones(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, transport: str,
) -> None:  # fmt: skip
    record = stdio_replies if transport == "stdio" else http_replies
    replies = await record(fake, live_fake, admin_key, tmp_path, monkeypatch)
    check(normalize(replies, tmp_path), FIXTURES / f"{transport}.json")


@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_fixtures_hold_no_local_detail(transport: str) -> None:
    text = (FIXTURES / f"{transport}.json").read_text()
    user = re.escape(getpass.getuser())
    assert not re.search(rf"pytest-of-|/home/|/{user}/|127\.0\.0\.1:\d", text)
