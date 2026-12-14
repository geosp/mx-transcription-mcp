"""docs/tool-contracts.md's reply tables and error codes are generated from the code (plan R13).

The page's generated part must equal what `scripts/gen_contract_docs.py` writes now, so a
changed model field, description or error code fails here until the page is regenerated. The
written part's example replies and error results must still be ones the server could send.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from jsonschema.validators import validator_for
from pydantic import BaseModel, Field

from mx_transcription_mcp import replies as r
from mx_transcription_mcp.backend.errors import Category
from mx_transcription_mcp.results import SERVER_ERROR
from mx_transcription_mcp.tasks.status import FAILURE_ACTIONS
from scripts import gen_contract_docs as gen

from .test_tool_contracts import reply_models

EXAMPLE_REPLY = re.compile(r"<!-- reply: (\w+) -->\n```json\n(.*?)\n```", re.DOTALL)
EXAMPLE_ERROR = re.compile(r"<!-- error result -->\n```json\n(.*?)\n```", re.DOTALL)


def test_the_page_matches_the_code() -> None:
    page = gen.PAGE.read_text()
    assert gen.generated_part(page) == gen.render(), (
        "run: uv run python scripts/gen_contract_docs.py"
    )
    assert gen.main(["--check"]) == 0


def test_every_tool_is_documented_with_the_model_it_advertises() -> None:
    """The script's tool table is the one the contract tests check against the server."""
    documented: dict[tuple[str, bool], type[BaseModel]] = {}
    for tool, transport, model in gen.TOOL_MODELS:
        for http in {gen.BOTH: (False, True), gen.STDIO: (False,), gen.HTTP: (True,)}[transport]:
            documented[(tool, http)] = model
    advertised = {(tool, http): model for http in (False, True)
                  for tool, model in reply_models(http).items()}  # fmt: skip
    assert documented == advertised


def test_the_code_table_lists_every_code() -> None:
    codes = gen.generated_part(gen.PAGE.read_text()).split("### Error codes", 1)[1]
    for code in [*(str(c) for c in Category), SERVER_ERROR]:
        assert f"\n| `{code}` |" in codes, code


def test_the_code_table_says_where_an_unknown_backend_code_goes() -> None:
    """The fallback is pinned here, not asked of the classifier the generator asks, so changing
    it is a decision this test makes visible (I100)."""
    codes = gen.generated_part(gen.PAGE.read_text()).split("### Error codes", 1)[1]
    assert "A backend code not listed here becomes `conflict`" in codes
    assert "is the default" in codes  # a tool or a backend code can give a more specific one


def test_the_job_failure_codes_listed_are_the_ones_with_next_actions() -> None:
    """The page lists the job failure codes from a written description: it must name exactly
    the codes the server has a next action for, so a new code can't leave the page stale (I98)."""
    description = r.JobErrorView.model_fields["code"].description or ""
    listed = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", description.split("(open", 1)[0]))
    assert listed == set(FAILURE_ACTIONS)


def test_rows_reach_objects_inside_nullable_lists_and_maps() -> None:
    """A future `list[Model] | None` or `dict[str, Model] | None` keeps its fields' rows."""

    class Inner(BaseModel):
        x: int = Field(description="An x")

    class Outer(BaseModel):
        items: list[Inner] | None = Field(None, description="Items")
        by_name: dict[str, Inner] | None = Field(None, description="By name")

    paths = [row.path for row in gen.rows(r.output_schema(Outer))]
    assert paths == ["items", "items[].x", "by_name", "by_name.<name>.x"]


def test_check_fails_on_a_stale_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A description edited in the code but not on the page (here, the other way round)."""
    page = gen.PAGE.read_text()
    stale = page.replace("| What to do next |", "| What to do after this |", 1)
    assert stale != page
    copy = tmp_path / "tool-contracts.md"
    copy.write_text(stale)
    monkeypatch.setattr(gen, "PAGE", copy)
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    assert gen.main(["--check"]) == 1
    assert copy.read_text() == stale  # --check never writes
    assert gen.main([]) == 0
    assert copy.read_text() == page


def test_every_example_reply_meets_its_schema_and_model() -> None:
    examples = EXAMPLE_REPLY.findall(gen.PAGE.read_text())
    assert {name for name, _ in examples} == {model.__name__ for _, _, model in gen.TOOL_MODELS}
    for name, text in examples:
        model, payload = getattr(r, name), json.loads(text)
        schema = r.output_schema(model)
        assert [e.message for e in validator_for(schema)(schema).iter_errors(payload)] == [], name
        assert r.dump(model, payload) == payload, name


def test_every_example_error_is_an_error_envelope() -> None:
    examples = EXAMPLE_ERROR.findall(gen.PAGE.read_text())
    assert len(examples) == 2
    for text in examples:
        result = json.loads(text)
        error = result["structuredContent"]["error"]
        assert result["isError"] is True
        assert result["content"] == [{"type": "text", "text": error["message"]}]
        assert error["code"] in {
            *(str(c) for c in Category),
            SERVER_ERROR,
            "output_validation_failed",
        }
        assert ("next_action" in error["details"]) is (error["code"] != "output_validation_failed")
