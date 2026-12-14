# Notes · Typed, discoverable MCP tool contracts

## audit · Contract inventory (2026-12-12, `main` @ 479c476)

**How replies are built today.** Every tool returns `fastmcp.tools.ToolResult` from
`results.reply(lines, structured, next_action)`: one text block (the summary lines, then
`Next action: …`) and `structured_content = {**structured, "message": <that text>,
"next_action": <next action>}`. Because the handlers are annotated `-> ToolResult`, FastMCP derives
no `outputSchema`. Verified live with an eager in-process client, stdio, admin and delete tools on:
all 9 tools report `outputSchema=None` (the 10th, `check_upload`, is HTTP-only and built the same
way). In dynamic mode the catalog sits behind `search_tools` / `call_tool`; their entries carry the
same `None`.

**Structured fields per tool** (key presence exactly as the code produces it; `message` and
`next_action` are always present and omitted below):

| Tool | Always present | Present only when… |
| --- | --- | --- |
| `describe_backend` | `version`, `api_version`, `transcript_schema_version`, `ready{status, checks}`, `default_engine`, `enabled_engines`, `artifact_formats`, `upload{max_bytes, max_duration_seconds, extensions}`, `engines[]` (each: `name`, `state`, `enabled`, `default`, `description`, `model` (nullable), `model_version` (nullable), `health_error` (nullable), `capabilities_source`, `capabilities{languages, language_detection, word_timestamps, segment_timestamps, speaker_diarization, translation, progress_events, max_audio_seconds (nullable), options{name: spec}}`), `server{transport, files, max_wait_s, transcript_limits{…}, delete_tool, admin_tool, shared_visibility}` | `ready.status` is `unknown` with empty `checks` when readiness can't be read |
| `transcribe_media` (stdio) | job view (full, below), `reused`, `replayed`, `uploads`, `waited_out` | `resubmitted_after` (resubmission), `warnings` (file changed while uploading) |
| `transcribe_media` (HTTP) | `upload_url`, `upload_id`, `file_names`, `expires_in_s`, `expires_at`, `max_bytes`, `curl[]`, `request{engine, language (nullable), word_timestamps, formats, options}` | — |
| `get_work_status` (job known) | job view (full), `waited_out`, `checked_at` | as the job view |
| `get_work_status` (gone) | `ref`, `status` (`not_found` or `deleted`), `waited_out` (false), `checked_at` | — |
| `list_transcriptions` | `total`, `offset`, `limit`, `next_offset` (nullable), `items[]` (compact job view) | — |
| `get_transcript` (both modes) | `summary{ref, source{filename, duration_seconds, has_video}}`, `mode`, `total_segments`, `chars`, `max_chars` | summary, only when the job has a result summary (`job.result` can be `null` on a complete job: the pin doesn't require it): `engine`, `warning_count`, and each result key the backend set (`language`, `language_source`, `language_probability`, `duration_seconds`, `segment_count`, `word_count`, `character_count`, `model`, `model_version`, `inference_seconds`), `warnings` (first 5, when any), `features`; `time_range{start_seconds, end_seconds}` (a range was asked); `next_cursor` (more to read) |
| `get_transcript` (`segments`) | `offset`, `returned`, `segments[]` (each: `index`, `start_seconds`, `end_seconds`, `text`) | per segment: `speaker` (set), `words[]` (`include_words`; each `text`, `start_seconds`, `end_seconds`, `probability` when set) |
| `get_transcript` (`text`) | `text`, `char_start`, `char_end`, `start_seconds`, `end_seconds` (all four nullable when the piece is empty) | — |
| `get_artifact` (stdio) | `ref`, `format`, `content_type`, `size_bytes`, `sha256`, `path`, `verified` (true) | — |
| `get_artifact` (HTTP) | `ref`, `format`, `content_type`, `size_bytes`, `sha256`, `download_url`, `filename`, `expires_in_s`, `expires_at` | — |
| `check_upload` (HTTP) | `upload_id`, `status`, `results{file name: result}`, `waiting_for[]` | per result, `done`: `ref`, `job_status`, then `replayed`, `size_bytes`, `reused`/`uploads` (spooled), `resubmitted_after`, or `settled` (true, after an unknown outcome was settled); `failed`: `category`, `detail`, `code` (backend code), `sha256` + `size_bytes` (unknown outcome) |
| `cancel_transcription` | job view (full), `waited_out` | as the job view |
| `delete_transcription` | `deleted` (the ref) | — |
| `configure_engines` | `before`, `after` (each `default_engine`, `enabled_engines`, `states{name: state}`) | — |

**Job view** (`tasks/status.py::job_view`). Always: `ref`, `status`, `stage`, `progress`, `engine`,
`language` (`auto` when none), `source{filename, size_bytes, duration_seconds (nullable)}`,
`created_at`. When set: `error{code, message}`. Compact view (lists) adds `detected_language` when
the result has one. Full view adds, always: `source.sha256`, `source.has_video` (nullable),
`word_timestamps`, `formats`, `cancel_requested`, `updated_at`; when set: `options`,
`progress_detail{processed_seconds?, total_seconds?}`, `completed_at`, `result` (the summary keys
listed under `get_transcript`).

**Vocabularies.** Enforced by the backend client's models, so safe to enumerate: job `status`
(`queued`, `running`, `complete`, `failed`, `cancelled`), engine `state` (`disabled`, `running`,
`unavailable`), `capabilities_source` (`engine`, `declared`), option spec `type`. Open strings in the
pinned contract: job `stage` (documented `queued`, `preparing`, `transcribing`, `finalizing`,
`done`), job `error.code` (the nine failure codes in `FAILURE_ACTIONS`), readiness `status` and
`checks` values. This server's own sets: `check_upload` `status` (`waiting`, `receiving`, `partial`,
`done`, `failed`, `partly_failed`, `expired`, `partly_expired`; `files/links.py::UploadGrant.status`),
per-file `status` (`done`, `failed`), `get_work_status` adds `not_found` and `deleted`.

**Errors today.** All tool failures go through `results.tool_errors`, which raises
`ToolError("[<category>] <detail>\nNext action: <action>")`: `TaskError` (this server's refusals),
`BackendError` (the backend's, with a per-code next action in `CODE_ACTIONS`), `PathRefused` and
`RefError` (both `invalid`); anything else becomes `ToolError("<tool> failed (<Class>)")`. A raise
reaches the client as `isError: true` with that text and no `structuredContent`. No tool raises
`ToolError` itself. A **job failure** is a successful reply (`status: failed`, `error.code`).

**What the issue asks that the audit shows missing.** No `outputSchema` anywhere; no
machine-readable error code (only the `[category]` text prefix); no tests of discovery parity,
schema validity or error parity; no programmatic-client example; no contract docs; kit pinned at
v0.3.0; no release tag. Everything else the issue names (bounded pieces, cursors, idempotency,
transport-dependent artifact delivery, scopes, optional tools) exists and only needs pinning by
tests and docs.

## D1 · Kit v0.4.0 adoption evidence

- Tag `v0.4.0` = `a90a076f83bff1ff1390afca984d27df0310e3fb` (`~/develop/mcp-service-kit`, fetched
  2026-12-12). Its `pyproject.toml` requires `fastmcp>=4.1.3,<4.3`, `jsonschema>=4.20`,
  `referencing>=0.28.4`.
- `git diff v0.3.0 v0.4.0 -- src`: `server.py` (+16: `create_mcp_app()` adds
  `OutputValidationMiddleware` last), `discovery.py` (+34: exact-name search), new `validation.py`.
  `MxtMCPServer` overrides `run_http_transport` and `create_asgi_app`; both use
  `create_mcp_app()`, so the validator is in both HTTP paths. No API this repo calls changed.
- Today's lock: `fastmcp 4.2.8`, `mcp-service-kit 0.3.0 @ 8db0ecb`, `jsonschema 4.26.0` (dev).
  4.2.8 is the version the kit's CONTRACT.md says passes its whole suite. The provider keeps its own
  minimum `4.2.6`, so the range becomes `fastmcp>=4.2.6,<4.3`.
- Migration steps (kit `docs/CONTRACT.md`, "Migrating from 0.3"): (1) eager pre-check, which here
  proves the untyped upgrade behavior-neutral because no tool has a schema yet; (2) flush response
  caches: none exist (`grep -rni "middleware\|cach" src/` finds no middleware and no cache).
- Adopted 2026-12-12 (phase 01): `uv lock --check` passes with kit `0.4.0 @ a90a076` and
  `fastmcp 4.2.8`; `grep -rniE "middleware|cach" src/` still finds nothing. The untyped upgrade
  changes nothing the suite observes: 271 passed on kit 0.3.0 and on 0.4.0 (eager). That
  comparison ran in eager mode only. Kit 0.4.0's other change acts in dynamic mode: `search_tools`
  now lists an exactly named tool first. It is intended, and R5's tests (phase 02) pin it.
- Phase 01's suite, 2026-12-12: 275 passed in each mode after task 2.1 (4 harness smoke tests);
  279 in each after task 3.1; 278 in each after the impl-review round 1 fixes (the two in-process
  validator tests became one that compares the modes).
- CI on PR #2, run 49012698320 (`d0c1e45`): both pytest steps (eager, then dynamic) green on
  Python 3.12 and 3.13; `ci-ok` passed. After the review fixes, run 49016723965 (`d64cbee`):
  the same, every job green.
- The `[project]` dependency carries `mcp-service-kit>=0.4.0,<0.5`, which reaches the wheel's
  `Requires-Dist` for pip installs. uv doesn't check a git source against it (checked: a `>=0.5`
  range still locks 0.4.0), so the tag and `uv.lock` remain the pin for uv.
- Observed while tightening the error assertions: a schema refusal (`limit=201`) has the same
  text direct and through `call_tool`, but a hidden or unknown tool's does not: direct
  `Unknown tool: 'x'`, proxied `Error calling tool 'call_tool': Unknown tool: 'x'`. The text
  comes from FastMCP, not a service tool, so the parity tests compare service-tool replies only.

## D2 · Why explicit `output_schema=` with `ToolResult` handlers

Checked in the installed FastMCP 4.2.8:

- `tools/function_tool.py` (~l. 391-415): an explicit `output_schema=` replaces the derived one and
  must pass `is_object_schema` (root `type: object`, or `properties`, or a `$ref` to one). A
  `ToolResult`-annotated handler derives none, so explicit schema plus `ToolResult` is the
  supported pairing; the kit's CONTRACT.md "Explicit schemas" says the same.
- Returning a model instead would make FastMCP build the content block from the JSON dump, losing
  the summary text (`Next action: …` included) that LLM clients read today, and would emit every
  declared field, nulls included, changing key presence.
- `mcp_service_kit/validation.py`: plain successes of any tool with a schema are validated; error
  results pass through untouched, so a returned error envelope is never checked against the
  success schema.

The reference implementation (scanscribe-mcp PR #20, ADR-0008) made the same choice for the same
reasons.

## D3 · Reply-model mechanics

- Builders pass exactly the fields the current branch sets and dump
  `model_dump(mode="json", exclude_unset=True)`: absent keys stay absent; always-passed nullable
  keys (`health_error`, `next_offset`, text-mode `char_start`…) stay present as `null`.
- Schema side: always-set fields are required; nullable-but-always-set fields are required with
  `X | None`; conditional fields are optional. Every field has a `Field(description=…)`.
- Text and structure come from the same fields: a tool assembles the reply's fields (itself, or
  from the builders below), writes the summary lines from them, and `reply()` validates the
  fields through the model, sets `message` / `next_action` and keeps the text block equal to
  `message`. Validation is strict and the dump uses `exclude_unset`, so the structured content
  equals the fields the text was written from (phase 02 impl-review I31).
- The module is `src/mx_transcription_mcp/replies.py`, so it can't be confused with
  `backend/models.py` (the backend contract's models).
- Models set `extra="forbid"`, so a builder can't emit an undeclared key; the schema generator then
  drops the `additionalProperties: false` this adds to the advertised schema (D4: schemas stay
  open). The model test checks the stray-key refusal.
- Numbers copied from the backend (`duration_seconds`, `progress_detail`, result values) are typed
  `int | float` (JSON `number`), never `float`: Pydantic would turn `60` into `60.0` and the text
  would read "60.0 s". The parity fixtures include integer-valued numbers.
- A shape more than one reply uses has one builder (the job view, a transcript piece, an upload
  file's result, `server_view`, `submitted_view`, `waited_view`, `linked_view`). A tool may
  assemble its own top-level fields, but every reply goes through `reply()` and its model.
- R4's parity check: before converting a tool, record its replies from the existing fake-backend
  scenarios (both transports), then assert key-for-key and text equality after.

## D4 · Branch-dependent shapes

- **By transport** (fixed when the server starts): `transcribe_media` and `get_artifact` register
  with the schema of the shape their transport returns (`context.http` is known at registration,
  as `get_artifact`'s `read_only_hint` already uses). `check_upload` exists only over HTTP.
- **By argument or state** (varies per call): `get_transcript` by `mode`, `get_work_status` by
  `status` (`not_found` / `deleted` replies carry only `ref`, `status`, `waited_out`, `checked_at`),
  `check_upload` results by per-file `status`. One flat model each, all properties listed, plus
  JSON Schema `if`/`then` clauses (via `json_schema_extra`) that require the branch's keys and
  forbid the other branches' keys, e.g. `if mode == "text" then {required: [text, char_start,
  char_end, start_seconds, end_seconds], not: {anyOf: [{required: [segments]}, {required:
  [returned]}, …]}}`. The kit's validator then rejects a wrong-branch reply on the server, and a
  client reading only `properties` still sees every field.
- **Open objects.** Advertised schemas don't set `additionalProperties: false`. The kit's
  versioning rule calls a new optional output field additive; a closed schema would make every
  such field break clients that validate against a pinned copy. Undeclared keys are stopped at
  the model instead (D3).
- Rejected: a root `oneOf` (FastMCP's `is_object_schema` refuses a root without `type: object`, and
  generated clients handle root unions unevenly); a merged all-optional model alone (the
  scanscribe-mcp choice: its schema can't catch a wrong-branch reply, so it needed separate
  key-set tests).
- **Checked 2026-12-12.** The kit's `validation.py` (v0.4.0) picks its validator with
  `jsonschema.validators.validator_for(schema)`, which gives `Draft202012Validator` for a schema
  without `$schema`. With jsonschema 4.26 and the clause above: a text reply with `text` passes;
  without `text` it fails; with `segments` added it fails; a segments reply passes. FastMCP passes
  an explicit schema through unchanged (`tools/base.py` `to_mcp_tool`). Phase 02 task 2.1 confirms
  it end to end. Fallback if it doesn't hold there: one merged model per tool, as scanscribe-mcp
  did, plus key-set tests per branch.

## D5 · Schemas no stricter than the backend client

The kit turns a schema-breaking success into `output_validation_failed`, which reads as this
server's bug. So a reply schema enumerates only what the backend client already enforces (see
the audit's vocabularies); open backend vocabularies stay `string` with the known values in the
description.

**The result summary.** The pin declares a job's `result` as an open object
(`tests/contract/openapi.json`, `TranscriptionJobOut.result`: `additionalProperties: true`, not
required), and `backend/models.py` keeps it `dict[str, Any] | None`. It stays that way: typing it
at the backend would make one job with an odd result fail the parse of a whole `list_jobs` page
(`backend/client.py::parse_reply`), silently stop `find_identical`'s reuse scan (it returns `None`
on any `BackendError`), and make the SSE reader skip that job's events (`backend/sse.py`), so a
wait would run to its deadline. Instead the reply model types each summary field as
mx-transcription writes it (`workers/cpu_activities.py::_summary` at `8c229eb`: `language`
str|null, `language_probability` number|null, counts integer, `features{…}` object, …), and the
builder keeps a value only when its type fits, as `result_summary` already does for `features`
(`isinstance(..., dict)`), and keeps turning warnings into strings (`str(w)`). A dropped value is
logged by field name only. The summary always names an engine, so a result `engine` of another
type, `null` included, is replaced by the job's own engine (as an absent one always was), and the
replacement is logged (phase 02 impl-review I35); before phase 02 a `null` passed through.
`warnings` are checked as a list, not with `fits`: the model types the scrubbed strings, not the
raw list.

Inherently open maps stay open objects with descriptions: engine `options` values (their types
are in `describe_backend`'s option specs), `ready.checks`, `features`.

## D6 · Error envelope

Error result of a mapped failure:

```json
{
  "isError": true,
  "content": [{"type": "text", "text": "[conflict] the job is still running\nNext action: It is still running: cancel it with …"}],
  "structuredContent": {
    "error": {
      "code": "conflict",
      "message": "[conflict] the job is still running\nNext action: It is still running: cancel it with …",
      "details": {"next_action": "It is still running: cancel it with …", "backend_code": "job_active"}
    }
  }
}
```

- `code`: one of the 11 `Category` values, or `server_error` for an unexpected exception (text
  stays `"<tool> failed (<Class>)"`, never the exception message; `details.next_action`: "This is
  a server fault, not a problem with the request. Try once more; if it fails again, report it to
  the operator. After transcribe_media or cancel_transcription, check list_transcriptions or
  get_work_status before retrying."). Owner decision 2026-12-12: category, not the finer backend
  code.
- `message` equals the text block, so a client shown only `structuredContent` (some do) still gets
  the next action.
- `details.backend_code` only when the backend gave one; `details.next_action` always.
- Mechanism: today every tool builds its reply *after* its `with tool_errors(...)` block (e.g.
  `features/get_transcript/tool.py`: the block, then the summary and `reply()`), so a fault while
  building escapes to FastMCP, whose default (`mask_error_details` off) sends
  `Error calling tool '<name>': <exception text>`. Each tool is restructured so the whole body,
  reply building included, runs inside the block: `with tool_errors(name, …) as call:` …
  `call.result = reply(...)`, then `return tool_result(call, name)`. `tool_errors` records the
  exception instead of raising; `tool_result()` returns the success `ToolResult` or builds the
  error one. A raise can't carry `structuredContent`, so failures are returned. (Named
  `tool_result`, not `finish`, because `files/transfer_routes.py` already has a local `finish`.)
- The FastMCP client still raises `ToolError` with the same text for an `isError` result, so
  `tests/conftest.py::call_error` and LLM clients see no difference (checked in phase 02).
- Clients must check `isError` before reading `error`: a job failure's success reply also has an
  `error{code, message}` (the job view's), and `engine_unavailable` is both a category and a job
  failure code. `docs/tool-contracts.md` says so.
- Framework failures stay FastMCP's: invalid arguments (input schema), unknown tool, a scope
  refusal (hidden tool) are text-only `isError`; an HTTP bearer rejection is 401. The docs list
  them as "no code: not from a tool body".
- The kit's validator error, observed 2026-12-12 (phase 01 task 3.1,
  `tests/test_output_validation.py`): identical in eager (direct) and dynamic (`call_tool`), in
  process and over stdio. The rejected reply is under **`error.details.structured_content`**;
  `message` equals the text block and names the tool and the failing path:

  ```json
  {"isError": true,
   "content": [{"type": "text", "text": "Tool 'broken_reply' returned structured content that breaks its outputSchema at $.count: 'three' is not of type 'integer'"}],
   "structuredContent": {"error": {"code": "output_validation_failed",
     "message": "Tool 'broken_reply' returned structured content that breaks its outputSchema at $.count: 'three' is not of type 'integer'",
     "details": {"structured_content": {"count": "three"}}}}}
  ```

  It has no `details.next_action`, unlike this server's own errors. The tool already ran, so a
  client must not retry blindly.

## D7 · Test shape

- **Mode switch.** A `--tool-discovery {eager,dynamic}` pytest option (default `eager`) sets the
  default of `tests/conftest.py::make_config` and `tests/test_http.py::http_config`. `call()` and
  `call_error()` route by the *server's* mode, not the option: they go through `call_tool` only
  when the connected server advertises it (the kit's own mode test), and never wrap a call to
  `search_tools`, `call_tool` or `get_instructions`. So tests pinned to a mode
  (`tests/test_http.py::test_no_auth_serves_only_read_tools` pins eager; `tests/test_http.py:210`
  calls `call_tool` itself) keep working in both runs. Tests that only check that some error
  happened (`tests/test_http.py:183`, `tests/test_tools.py:446`, `tests/test_sse.py:104`) assert
  the category, so a misrouted call can't pass them. `tests/test_tool_discovery.py` keeps pinning
  `dynamic`. The subprocess harnesses (`tests/test_guards.py::StdioSession`,
  `tests/test_http_process.py`) get the mode through `MCP_TOOL_DISCOVERY` in the child's
  environment, except `test_stdout_carries_only_mcp`, which checks the shipped default and leaves
  it unset.
- **CI.** The `checks` job runs `pytest -q` and `pytest -q --tool-discovery dynamic`.
- **Contract tests** (`tests/test_tool_contracts.py`): per tool, exact-name `search_tools` finds it
  first; its search entry equals its eager `tools/list` entry, `outputSchema` included; a proxied
  call equals a direct one (`content`, `structuredContent`, `isError`, `_meta`); every edge reply
  validates with `jsonschema`; a mutated reply (missing key, wrong-branch key) fails against the
  advertised schema, and a stray key fails at the model. Transports: in-process client, HTTP under
  uvicorn (`LiveServer`), and a stdio subprocess. Extend the existing parity and scope tests
  (`tests/test_tool_discovery.py:84`, `tests/test_http.py:193-212`) rather than duplicate them.
  The full submit-to-artifact lifecycle per transport and mode lives in the contract client's
  test (phase 03); the contract tests only check each harness cell starts and answers.
- **Edge replies:** both transcript modes; first, middle and last piece; empty range; words on and
  off; a cut inside a long segment; job statuses queued, running, complete, failed (each failure
  code), cancelled, not_found, deleted, waited out; reused, replayed and resubmitted submissions;
  `check_upload` in each status, including a settled unknown outcome and spooled uploads; saved and
  linked artifacts; `describe_backend` with an unavailable engine and unknown readiness; admin and
  delete tools when enabled; a complete job whose `result` is `null` (a new fake-backend switch;
  the pin allows it); integer-valued backend numbers.
- **Recorded fixtures** (phase 02 task 1.1) normalize generated job ids, link tokens, times, the
  random ports in upload/download URLs and curl commands, and pytest temp paths (which hold the
  local username; commit 479c476 removed such paths from demo records).
- **Evidence (phase 02, 2026-12-12).**
  - The fixtures match the untyped replies: `test_reply_parity.py` and the fixtures from `c81ca4a`,
    run against the phase's base `4932b30` (the helper that reads `outputSchema` tolerating its
    absence), pass on both transports, the `*.no_result` scenarios included.
  - Renaming one reply key (`delete_transcription`'s `deleted`, in its model and builder) fails
    the parity test on both transports.
  - Review fixes added five scenarios (`rarer_scenarios`, `check_upload.spooled.resubmitted`),
    recorded last so no earlier ref moved: the 103 earlier entries are unchanged.
  - `uv lock --check`, ruff, `ruff format --check` and mypy (72 files) are clean; the suite passes
    497/497 with `--tool-discovery eager` (79.6 s) and with `dynamic` (77.5 s).
  - An exact-name `search_tools` query for a tool the token can't see returns the visible tools
    ranked by relevance, not an empty list; the scope test asserts the tool isn't among them.
  - CI run 49066287450 on `6ab3569` (after both review rounds) is green in both discovery modes
    on Python 3.12 and 3.13, with the secret scan and container build.

## D8 · Docs generated from the models

`docs/tool-contracts.md` holds a generated part (one table per reply model: field, type, required,
description; the error-code table from `Category` plus `server_error`) between markers, and a
written part (representative payloads, the error envelope, artifacts and links, cursors, the
programmatic recipe, versioning, migration). `scripts/gen_contract_docs.py` writes the generated
part; `tests/test_contract_docs.py` regenerates it in memory and fails on any difference.
`docs/tools.md` stays the human guide and links to the contracts page.

## D9 · Release

No tag or GitHub release exists yet (`git tag`, `gh release list`: none). The untagged baseline
reports `0.1.0` as `serverInfo.version` (`__init__.py` reads the installed metadata). Owner
decision 2026-12-12: release `v0.2.0`. The version becomes `0.2.0` at the end of phase 02, so a
build of `main` that advertises schemas never reports `0.1.0`, even if phases merge separately. Outward steps (push, PR, merge, tag, GitHub release) each
wait for the owner's confirmation; merging stays the owner's.

## live · Live check runbook (owner-run, decision 2026-12-12)

The live check reuses the existing demo setup (`docs/demos/README.md`: the stack from
mx-transcription's `deploy/`, synthetic speech media, the key read from the stack's `deploy/.env`
into the environment only). Phase 03 adds the contract client's run commands for stdio and HTTP in
both modes and a record template; the owner runs it and commits the record. The client redacts its
record as `docs/demos/real_backend_demo.py::redact` does (link tokens in `/uploads/…` and
`/files/…` URLs and curl commands, the backend key, the local media and output paths), so the
committed record holds no token, key or local path.
