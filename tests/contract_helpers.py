"""Validation against the contract pin, shared by the contract tests and the fake's teardown.

Adapted from mx-tts-mcp `tests/contract_helpers.py` (fa2fd6c): one pin only.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

CONTRACT = Path(__file__).parent / "contract"
PIN = "openapi.json"  # mx-transcription c173370c5933df82760acb7a79443ff6b9f8ac4c


@cache
def spec() -> dict[str, Any]:
    result: dict[str, Any] = json.loads((CONTRACT / PIN).read_text())
    return result


def validator(schema: dict[str, Any]) -> Draft202012Validator:
    return Draft202012Validator({**schema, "components": spec()["components"]})


def response_schema(method: str, path: str, status: int) -> dict[str, Any] | None:
    responses = spec()["paths"][path][method.lower()]["responses"]
    entry = responses.get(str(status))
    if entry is None:
        raise AssertionError(f"{method} {path} has no documented {status} response")
    content = entry.get("content", {}).get("application/json")
    return dict(content["schema"]) if content else None


def validate_reply(method: str, path: str, status: int, body: Any) -> None:
    schema = response_schema(method, path, status)
    if schema is not None:
        validator(schema).validate(body)


def submission_schema() -> dict[str, Any]:
    body = spec()["paths"]["/api/v1/transcriptions"]["post"]["requestBody"]
    return dict(body["content"]["multipart/form-data"]["schema"])
