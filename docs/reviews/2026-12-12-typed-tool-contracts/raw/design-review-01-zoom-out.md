## Review: typed-tool-contracts plan

**Verdict:** the plan fixes the real cause. Issue #1 and mx-knowledge#9 need advertised schemas, coded errors and the same contract in both discovery modes, and the plan delivers all three. There are no Blockers. Four Major problems should be fixed in the plan before implementation starts.

I could not check claims about kit v0.4.0 itself, because only v0.3.0 is installed under `.venv` and the brief limited me to this repo. Those claims are that the validator skips error results, where the rejected payload goes in `error.details`, and how exact-name search works. Phase 01 task 3.1 tests them, which is the right place.

### Major

**M1. Error handling (D6, Phase 02 task 3.1, R8): most tools build their reply outside `tool_errors`, so builder failures skip the envelope and leak the exception message.**
- **Where the reply is built today.** In 9 of 10 tools, the reply is built after the `with tool_errors(...)` block, in code that maps no errors:
  - `/home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/get_transcript/tool.py`: `with` at line 82; summary, text and `reply()` at lines 96-127.
  - `transcribe_media/tool.py`: line 97, then `job_view(job)` at lines 167-191.
  - `cancel_transcription/tool.py`: lines 41 → 54-65.
  - The same pattern holds in `get_work_status`, `list_transcriptions`, `describe_backend`, `configure_engines`, `delete_transcription`, `check_upload`, and stdio `get_artifact`.
- **D3 makes this worse.** It puts Pydantic model construction (which validates) exactly in that unguarded code.
- **FastMCP's default exposes the message.** FastMCP 4.2.8 re-raises a raw `PydanticValidationError` (`.venv/lib/python3.12/site-packages/fastmcp/server/server.py:1905-1912`). Other exceptions become `ToolError(f"Error calling tool {name!r}: {e}")` (lines 1950-1952). Masking is off by default (`fastmcp/settings.py:206-215`) and the kit does not set it (`mcp_service_kit/server.py:246-253`).
- **Result.** A builder failure gets no `server_error` code and may expose input values. R8 says "never the exception's message".
- **The mechanism also needs every tool restructured.** notes.md#d6 says `tool_errors` "records the exception instead of raising". Code after the `with` reads names bound inside it (`result`, `waited`, `info`), so it would hit `UnboundLocalError`. Task 3.1 never mentions restructuring the tools.
- **The test cannot catch this.** R8's test (a tool raising `KeyError("secret")`) raises inside the guarded body.
- **Fix:** state that each reply is built inside the guarded block, or that the guard wraps the whole handler. Add a test where a reply builder raises, expecting `server_error` and no leaked value.

**M2. Result summary (D5, Phase 02 task 1.2): typing it in the backend client is stricter than the pinned backend contract, and one off-shape job can break list pages.**
- **The pinned contract leaves `result` open.** It declares `TranscriptionJobOut.result` as `{"additionalProperties": true, "type": "object"}` (`/home/geo/develop/mx-transcription-mcp/tests/contract/openapi.json`). The client parses it as `dict[str, Any]` (`backend/models.py:156`).
- **"Fails at the backend boundary as `backend_incompatible`" means the parse of every job fails.** That includes list pages:
  - **`list_transcriptions`:** one historic or off-shape job fails the whole page. The list is parsed in one call (`tasks/status.py:210`), and `parse_reply` rejects the whole body (`backend/client.py:358-366`).
  - **Reuse scan:** `find_identical` lists up to 200 jobs and silently returns `None` on any `BackendError` (`tasks/transcribe.py:95-100`). The re-upload-avoiding scan in `transcribe_media`, spooled uploads and `check_upload` settling would quietly stop working.
  - **Waits:** live updates (SSE events) that fail validation are skipped (`backend/sse.py:105-108`), so a wait falls back to polling and then fails.
- **Today's code is deliberately tolerant.** `result_summary` keeps only listed non-null keys and keeps `features` only if it is a dict (`tasks/status.py:97-111`).
- **It contradicts D5's own rule.** D5 says "Schemas never stricter than the backend client".
- **Fix:** keep `result: dict[str, Any]` at the backend layer. Type the summary only in the reply model, and have the builder drop values of an unexpected type per key, as it already does for `features`.

**M3. Mutation tests (D4, Phase 02 tasks 2.1 and 4.3, R3): two of the planned mutations cannot fail with the mechanism as described.**
- **Wrong-branch key.** D4 only adds `if`/`then` clauses that "require the branch's keys" (the notes.md#d4 example: `if mode == "text" then required [...]`). The flat model declares every branch's properties, so adding `text` to a segments-mode reply still validates.
- **Stray key.** Nothing in the plan makes reply schemas closed. A grep of the plan folder finds no `additionalProperties` or `forbid`, and Pydantic leaves objects open by default. A stray key therefore validates too.
- **Closing the schemas is a contract decision the plan has not made:**
  - Backend-sourced dicts passed through as-is, like `features` (`tasks/status.py:110-111`), would make the builders raise.
  - D5 wants open maps to stay open.
  - A consumer that pins the v0.2.0 schema would reject later additive keys.
- **Fix:** decide it explicitly. One option: closed top-level reply objects, open sub-objects for backend maps, and `then` clauses that also forbid the other branches' keys (for example `"not": {"anyOf": [{"required": ["text"]}, ...]}`). Otherwise drop those two mutations and narrow R3's wording.

**M4. Rollback (Rollout & rollback) would break the only consumer and leaves out deploy details.**
- **It breaks the consumer this change is for.** "Rollback: re-pin kit v0.3.0 and revert the schema commits; clients must tolerate a missing `outputSchema` and `error.code`" contradicts Why. mx-knowledge#9 validates `structuredContent` against `outputSchema` and branches on codes.
- **It doesn't say what a rollback ships as.** The `v0.2.0` tag is immutable once consumers pin it, and the untyped baseline has no tag to fall back to (notes.md#d9).
- **It doesn't separate the two kinds of deployment:**
  - **stdio consumers:** they pin a tag, so rollback means the consumer re-pins.
  - **The HTTP container:** the operator redeploys. A restart "only drops open upload and download links" (`/home/geo/develop/mx-transcription-mcp/docs/deployment.md:3-4`), so deploy and roll back when no uploads are in flight.
- **It offers no fix-forward.** The most likely production failure is a real reply the fake backend never produced, turning a success into `output_validation_failed` after the tool already ran. A `v0.2.x` patch that loosens the model is the realistic response.
- **Fix:** name the fix-forward path and the consumer re-pin target.

### Nits
- **Error envelope (D6, notes.md#d6):** "`details.next_action` always" clashes with R8's `server_error` text `<tool> failed (<Class>)`, which has no next action (`results.py:118-119`). The `server_error` envelope needs a defined `next_action`.
- **Naming (D6, Phase 02 task 3.1):** a new `results.finish()` would sit alongside the existing local `finish()` in `files/transfer_routes.py:128` (used at lines 170-243 and 355), a file task 1.3 also edits. Pick another name.
- **The `error` key (Terms, R9):** the job view's `error.code` (a success reply) and the envelope's `error.code` (a failure) share a key. `engine_unavailable` is both a category (`backend/errors.py:24`) and a job failure code (`tasks/status.py` `FAILURE_ACTIONS`). A client that reads only `structuredContent` can't tell them apart without `isError`. Say so in `tool-contracts.md`.
- **Fixture normalization (Phase 02 task 1.1):** the list covers "ids, tokens and times". Replies also carry the random port (`free_port`, used in upload and download URLs and curl commands) and pytest temp paths (`/tmp/pytest-of-<user>/pytest-N/…` in stdio `get_artifact`). Fixtures would be flaky and would commit the local username, which commit 479c476 just removed from demo records.
- **Test routing (Phase 01 task 2.1):** routing `call_error` through `call_tool` in dynamic mode would double-wrap explicit discovery calls (`tests/test_http.py:210`). Several error tests only check that some error happened (`test_http.py:183`, `test_tools.py:446-447`, `test_sse.py:104`), so a mis-routed call passes them for the wrong reason. Route by the client's actual mode and never wrap the discovery tools.
- **Duplicate tests (Phase 02 task 4.1 vs Phase 03 task 1.1):** both run submit → wait → read → artifact over stdio and HTTP in both modes. One is enough.
- **Version window (D9, phases):** if each phase merges separately (Phase 01 task 2.3 mentions "the phase's PR"), `main` serves typed schemas as `0.1.0` between the phase 02 and phase 03 merges. That undercuts D9's "tells typed builds apart". Bump the version in phase 02 or merge the phases together.
- **Type checking (Phase 03 task 2.1):** `scripts/gen_contract_docs.py` is outside `[tool.mypy] files = ["src", "tests", "docs/demos"]` (`pyproject.toml`), so CI's strict mypy won't check it.

### Brief questions
1. **Root cause:** addressed. Schemas, a code in every error and the same contract in both discovery modes are exactly what Why names.
2. **Simplicity:** mostly proportionate. The `if`/`then` complexity in D4 buys less than claimed (M3), the backend-side summary model in D5 isn't needed (M2), and two lifecycle tests overlap.
3. **Placement:** consistent. `replies.py` sits next to `results.py`, `finish` next to `tool_errors`, and backend models stay in `backend/models.py`; only the name clash needs fixing.
4. **Failure modes:** M1 and M2. Writes that hit `output_validation_failed` are covered: the Terms note that "the tool already ran" and the client doesn't retry. Validation cost is bounded, since replies are capped at 200 segments, 50 with words, and 20 000 characters (`tasks/transcripts.py:35-40`).
5. **Rollout:** the phase order and "no stored state" are right, but the rollback needs rewriting (M4).
