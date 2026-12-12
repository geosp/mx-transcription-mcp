## Review: docs/plans/2026-12-12-typed-tool-contracts (plan.md, phases 01–03, notes.md)

**Verdict:** I found no Blockers, six Majors and eight Nits. Almost every claim the plan makes about the code is accurate, and the phase order builds. The Majors are about the mechanism: the error envelope (D6), branch enforcement (D4), the typed result model (D5), one fact in the audit, the discovery-mode test harness (D7), and the committed live record.

### Major

**M1 · Decisions › D6, phase 02 task 3.1, notes.md#d6 "Mechanism": the reply is built outside `tool_errors` in every tool, so R8 isn't met and "record instead of raise" leaves locals unbound.**
- In all ten tools the reply is built after the `with tool_errors(...)` block closes:
  - `cancel_transcription/tool.py:41` (block) then `:54–65`
  - `transcribe_media/tool.py:168–191`
  - `get_transcript/tool.py:96–127`
  - `describe_backend/tool.py:36–63`
  - `get_work_status/tool.py:52`
  - the same pattern in list, delete, configure, check_upload and stdio `get_artifact`
- D3's Pydantic builders will run in that post-block code. An exception there skips `tool_errors` and reaches FastMCP. FastMCP replies `Error calling tool {name!r}: {e}` (`.venv/.../fastmcp/server/server.py:1951–1952`; `mask_error_details` defaults to False, `fastmcp/settings.py:207–220`). That reply has no `server_error` code and contains the exception text, which R8 forbids.
- Separately, if `tool_errors` records the exception instead of raising, execution continues after the block and reads locals that were never set (`waited`, `info`, `result`, …).
- Fix: state that the whole body, reply building included, runs inside the guarded region, or that `finish()` takes the builder as a callable. Make 3.1's R8 test raise inside a builder.

**M2 · Decisions › D4, notes.md#d4, phase 02 task 4.3, R3: the schemas as described can't fail the "stray key" and "wrong-branch key" mutations that 4.3 expects.**
- D4 says each branch's model is "one flat model …, all properties listed, plus `if`/`then` clauses … that **require** the branch's keys". That only catches a *missing* key.
- Example: a text-mode reply with `segments` added still validates, because `segments` is a listed property.
- The plan never says reply models set `extra="forbid"`. Pydantic's default emits no `additionalProperties: false`, so a stray key also passes.
- Yet 4.3 says "mutate replies (stray key, missing key, wrong-branch key) and expect failure", and R3 says a reply "holding another branch's shape fails validation".
- Fix: in D3/D4, require `extra="forbid"` (closed objects) except for the open maps D5 names. Have each `then` also forbid the other branch's keys (e.g. `"properties": {"segments": false}`).

**M3 · Decisions › D5, notes.md#d5, phase 02 task 1.2: the typed `result` model is stricter than the pinned contract, and the plan doesn't say where it applies.**
- The pin declares `result` as an open object: `tests/contract/openapi.json:2095–2106`, `additionalProperties: true`, "Summary once complete: …". It is not in `required`.
- `backend/models.py:1–7` says its models mirror the pin. D5's fields come instead from mx-transcription source at `8c229eb`, while the pin is `7b50f16`. `test_contract.py` therefore can't check the fake's hand-written result (`fake_backend/app.py:329–339`). The Assumption that "each [fake reply] is checked against the pinned OpenAPI contract" doesn't cover these fields.
- If `TranscriptionJob.result` is typed when the reply is parsed ("at the backend boundary"):
  - one drifted job fails the whole `list_jobs` page (`backend/client.py:257–263`, `parse_reply` at `:358–366`), so `list_transcriptions` breaks even though its compact view only uses `result.language`;
  - SSE silently skips events that fail validation (`backend/sse.py:105–108`), so a terminal event is dropped and `get_work_status(wait_s=60)` waits the full 60 s before polling and failing.
- If it is typed later, inside `result_summary`, the `ValidationError` occurs in `job_view`. Cancel and transcribe call `job_view` outside `tool_errors` (`cancel_transcription/tool.py:54`, `transcribe_media/tool.py:168`), so it never becomes `backend_incompatible` (see M1).
- Today's `str(w)` tolerance of non-string warnings (`tasks/status.py:105`) would also be lost.
- Fix: say exactly where the model is validated. Consider keeping the backend model open, as the pin is, and typing only the reply schema loosely.

**M4 · notes.md#audit (the `get_transcript` row), phase 02 task 1.2, R2: the audit says `summary.engine` and `summary.warning_count` are always present, but they aren't.**
- `tasks/transcripts.py:108–109` builds the summary from `result_summary(job) or {}`, and `tasks/status.py:100` returns None when `job.result is None`. `engine` (`:104`) and `warning_count` (`:106`) exist only when there is a result.
- The pin allows a complete job with `result: null` (see M3).
- Task 1.2's verify step checks each model's required keys "against the audit table", so this error would be built into the schema. A contract-legal backend reply would then become `output_validation_failed`.
- The fake always sets a result on completion (`fake_backend/app.py:226–229`), and D7's edge list has no "complete, result null" case, so no test would catch it.

**M5 · Decisions › D7, phase 01 task 2.1: routing `call()` / `call_error()` by the pytest option breaks or hollows out tests pinned to a mode.**
- `call()` / `call_error()` are free functions (`tests/conftest.py:154–167`). If they route through `call_tool` whenever the *option* is dynamic, then tests pinned to eager break under `--tool-discovery dynamic`:
  - `test_no_auth_serves_only_read_tools` (`tests/test_http.py:240`) reads the eager catalog and calls `call()`. On an eager server, `call_tool` doesn't exist, so the test fails.
  - `test_tools_need_their_scope` (`:176–184`) only asserts `error`. The error "Unknown tool: 'call_tool'" satisfies it, so the scope check passes vacuously. That is a silent loss of R10 coverage.
  - `:210` already calls `call_error(mcp, "call_tool", …)` and would be wrapped twice.
- Also, `test_stdout_carries_only_mcp` (`tests/test_guards.py:194–230`) strips `MCP_*` and asserts the *shipped default* is dynamic. Injecting `MCP_TOOL_DISCOVERY` from the option into `StdioSession` breaks it in the eager run.
- Fix: route by the server's actual mode (per client or per config), never wrap an explicit `call_tool` call, and leave the shipped-default test unset.

**M6 · Phase 03 tasks 1.1 and 3.1: the contract client and the committed live record don't follow the repo's redaction convention.**
- `docs/demos/real_backend_demo.py:46–50` redacts link tokens (`/uploads|files/<token>`), keys and the local media path. Commit `479c476` was made specifically to "Keep local paths out of demo records".
- The new client validates and records replies that contain `upload_url`, `curl[]`, `download_url` (link tokens) and stdio `path` (an absolute local path). The plan only says "secrets come only from the environment".
- Fix: reuse or port `redact()`, and add "no tokens or local paths" to 3.1's verify step.

### Nits
- notes.md#audit, `describe_backend` row: engine `model`, `model_version` and `capabilities.max_audio_seconds` are nullable (`backend/models.py`: `EngineOut`, `EngineCapabilities`) but not marked so. The fake emits nulls, so tests would catch it.
- Decisions › D3 / R4: Pydantic turns an int into a float (`60` becomes `60.0`), so raw-dict values (`job.result`, `progress_detail`) would print as "60.0 s" instead of "60 s". The fake only emits floats, so the 1.1 parity test can't see it.
- Impact: it omits `service.py` (`upload_link`/`download_link` build reply dicts, `service.py:77,97`) and `files/` (`transfer_routes.py`, which task 1.3 names).
- Phase 03 task 2.1: `scripts/` is outside mypy's `files` (`pyproject.toml:57`) and isn't importable from tests. Either add it to mypy or put the generator in `src`.
- Phase 03 task 2.2: `docs/decision-log.md` already uses D1–D12 for other decisions, so "add the D1, D2, D6 decisions" would collide. Number them D13 and up.
- Decisions › D6: `details.next_action` is "always" present, but `server_error` has no next action today (`results.py:115`). Define one.
- Phase 02 task 4.2 / 4.4: extend the existing tests rather than duplicate them. These are the proxied-vs-direct test (`tests/test_tool_discovery.py:84`) and the reader scope test through `call_tool` (`tests/test_http.py:193–212`).
- R9 / docs: a successful failed-job reply also has a top-level `error{code,message}` (`tasks/status.py:131`), the same key as the error envelope. `tool-contracts.md` should say to branch on `isError` first.

### Checked and accurate
- The audit's reply shapes match the code, apart from M4 and the nullability Nit.
- The 11 categories, `FAILURE_ACTIONS` (9), the `UploadGrant.status` values (8) and the enforced literals are all correct.
- The audit's "outputSchema=None today" claim is consistent with `ToolResult`-annotated handlers. I didn't run a live check.
- D2's FastMCP claims hold (`function_tool.py:391–402`, `is_object_schema`). An explicit schema is passed through unchanged (`tools/base.py` `to_mcp_tool`).
- The MCP SDK client validates only non-error results (`mcp/client/session.py:1101`), which supports D6. The FastMCP client raises `ToolError(content[0].text)` on `isError` (`client/mixins/tools.py:430–435`).
- The dynamic `call_tool` proxy runs middleware for the inner call (`transforms/search/base.py:364–386`; `server.py:1777–1783`). Hidden tools stay directly callable.
- `make_config` / `http_config` already take a discovery argument. `MCP_TOOL_DISCOVERY` is read by kit config. `src/` has no middleware or cache. No git tags exist. The lock has fastmcp 4.2.8 and kit 0.3.0 @ 8db0ecb. `__version__` comes from package metadata.

### Not verifiable from inside this repo
- Only kit v0.3.0 is installed (`uv.lock:666–668`). I couldn't check these kit v0.4.0 claims:
  - the tag SHA `a90a076`
  - its fastmcp, jsonschema and referencing ranges
  - `validation.py` passing error results through
  - the `error.details` key that holds the rejected payload
  - exact-name search
  - proxied validation
- Also unchecked: scanscribe-mcp PR #20, mx-knowledge `main` having no adapter, and any non-Python client's handling of `structuredContent` on `isError` results that doesn't match the success schema. Worth confirming for mx-knowledge#9.

Files cited: /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/results.py, /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/*/tool.py, /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/status.py, /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/transcripts.py, /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/backend/models.py, /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/backend/client.py, /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/backend/sse.py, /home/geo/develop/mx-transcription-mcp/tests/contract/openapi.json, /home/geo/develop/mx-transcription-mcp/tests/conftest.py, /home/geo/develop/mx-transcription-mcp/tests/test_http.py, /home/geo/develop/mx-transcription-mcp/tests/test_guards.py, /home/geo/develop/mx-transcription-mcp/tests/test_tool_discovery.py, /home/geo/develop/mx-transcription-mcp/docs/demos/real_backend_demo.py, /home/geo/develop/mx-transcription-mcp/docs/decision-log.md, /home/geo/develop/mx-transcription-mcp/pyproject.toml
