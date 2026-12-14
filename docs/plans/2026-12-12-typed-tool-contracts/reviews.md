# Reviews · Typed, discoverable MCP tool contracts

## 2026-12-12 · design-review · whole plan · round 1 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅
Reports: `docs/reviews/2026-12-12-typed-tool-contracts/raw/design-review-01-*.md`

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Major | codebase fit, zoom out | D6, P02 3.1, R8: replies are built after the `tool_errors` block, so builder faults skip `server_error` and leak text; record-instead-of-raise leaves locals unbound | fixed: D6, R8 (builder scenario), notes.md#d6, P02 3.1 |
| F2 | Major | codebase fit, zoom out, fresh reader | D4, R3, P02 4.3: open schemas and require-only `then` clauses can't fail the stray-key and wrong-branch mutations; openness is undecided | fixed: D3, D4, R3, notes.md#d3/#d4 (open schemas, branch clauses forbid other keys, stray key refused at the model), P02 1.2, 2.1, 4.3 |
| F3 | Major | codebase fit, zoom out, fresh reader | D5, P02 1.2, R4: a typed backend `result` is stricter than the pin; one off job breaks list pages, the reuse scan and SSE waits, and today's successes can become errors | fixed: D5 (result stays open at the backend; typed in the reply model only), notes.md#d5, P02 1.2, 1.3 |
| F4 | Major | codebase fit | notes.md#audit, P02 1.2: `summary.engine` and `warning_count` exist only with a result; a complete job with `result: null` is contract-legal and untested | fixed: notes.md#audit (get_transcript row), notes.md#d7 (result: null edge case), P02 1.2 |
| F5 | Major | codebase fit, zoom out | D7, P01 2.1: routing helpers by the pytest option breaks eager-pinned tests, double-wraps explicit `call_tool`, hollows scope tests, and breaks the shipped-default stdout test | fixed: D7, notes.md#d7 (route by server mode, no wrapping of kit tools, category asserts, default-mode test unset), P01 2.1 |
| F6 | Major | codebase fit | P03 1.1, 3.1: the client and live record ignore the redaction convention (link tokens, local paths; 479c476) | fixed: notes.md#live (redact as real_backend_demo.py does), P03 1.1, 3.1 |
| F7 | Major | zoom out | Rollout & rollback: rollback breaks the only consumer; no fix-forward path; HTTP redeploy drops open links | fixed: Rollout & rollback (fix-forward v0.2.x, re-pin target, redeploy with no upload in flight), Risks |
| F8 | Major | fresh reader | Terms, R7, R9, R12: `error.code` is a category in error results but a job failure code in successes; nothing says to branch on `isError` first | fixed: Terms (job failure), R12, notes.md#d6, P03 2.2 |
| F9 | Major | fresh reader | Summary vs R8, R9: the Summary omits `server_error` and that job failures stay successes | fixed: Summary |
| F10 | Major | fresh reader | Terms, R1: the ten tools aren't listed; unclear whether the kit's discovery tools count | fixed: Terms (service tools), R1 |
| F11 | Major | fresh reader | R2: "every edge reply" is defined only in notes.md; transports not named | fixed: R2 (both transports and modes), Terms (edge reply lists the classes) |
| F12 | Major | fresh reader | D4, Assumptions: `if`/`then` support unverified and no fallback | fixed: D4 (checked: kit uses Draft 2020-12), notes.md#d4 (evidence and fallback); assumption removed |
| F13 | Major | fresh reader | Phases: the table maps no requirements to phases | fixed: Phases table (Delivers column) |
| F14 | Major | fresh reader | D7: the rejected alternative is unreadable without notes.md | fixed: D7 (rejected alternative reworded) |
| F15 | Major | fresh reader | Terms: which discovery mode the server ships in is not stated | fixed: Terms (eager / dynamic discovery: ships dynamic) |
| F16 | Major | fresh reader | R14: its scenario tests a rule the requirement doesn't state | fixed: R14 (adoption changes nothing by itself); pins stay in D1 and P01 1.1 |
| F17 | Major | fresh reader | Terms, R1, R10: scopes, enable flags, tokens, `--no-auth`, stdio trust undefined | fixed: Terms (access rules), R10 |
| F18 | Major | fresh reader | Summary, D3, Risks: "builder", the main safeguard, is undefined | fixed: Terms (reply model and builder, result summary) |
| F19 | Nit | codebase fit, zoom out | D6: `server_error` has no next action though `details.next_action` is "always" | fixed: notes.md#d6 (server_error next action) |
| F20 | Nit | zoom out | D6: `finish()` clashes with `files/transfer_routes.py` `finish` | fixed: D6, notes.md#d6, P02 3.1 (tool_result) |
| F21 | Nit | zoom out | P02 1.1: fixture normalization misses ports and pytest temp paths (would commit the username) | fixed: notes.md#d7 (recorded fixtures), P02 1.1 |
| F22 | Nit | zoom out | P02 4.1 vs P03 1.1: two overlapping lifecycle tests | fixed: notes.md#d7, P02 4.1 (harness check only) |
| F23 | Nit | zoom out | D9: `main` reports 0.1.0 with schemas between phase merges | fixed: D9, notes.md#d9, P02 5.1 (version at the end of phase 02) |
| F24 | Nit | codebase fit, zoom out | P03 2.1: `scripts/` is outside mypy `files` | fixed: P03 2.1 (scripts added to mypy files) |
| F25 | Nit | codebase fit | P03 2.2: decision log already uses D1–D12 | fixed: P03 2.2 (numbered after the log's last entry) |
| F26 | Nit | codebase fit | Impact: omits `service.py` and `files/` | fixed: Impact (service.py, files/) |
| F27 | Nit | codebase fit | D3, R4: `float` fields turn backend ints into floats ("60.0 s") | fixed: D3, notes.md#d3 (int | float), notes.md#d7 (integer-valued case) |
| F28 | Nit | codebase fit | P02 4.2, 4.4: extend the existing parity and scope tests rather than duplicate | fixed: notes.md#d7, P02 4.2, 4.4 (extend existing tests) |
| F29 | Nit | codebase fit | notes.md#audit: `describe_backend` `model`, `model_version`, `max_audio_seconds` are nullable, not marked | fixed: notes.md#audit (describe_backend nullables) |
| F30 | Nit | fresh reader | Summary: "both" twice, "verified live" unexplained, diagram names undefined types and lacks `server_error` | fixed: Summary and diagram |
| F31 | Nit | fresh reader | Terms: job view, gone job, transcript mode, mutation check undefined; "owner token" vs the owner | fixed: Terms (job view, gone job, transcript mode; all-scopes token) |
| F32 | Nit | fresh reader | Requirements: R1, R5, R7, R8, R10–R12, R14, R15 hold more than one rule | fixed: R1, R5 (exact-name first moved to R12), R7, R8, R10, R11, R14, R15 reworded |
| F33 | Nit | fresh reader | Readability: Risk 2 reads inverted; "for no reader"; D6 compressed; "BREAKING (additive)" unexplained; "migration" twofold; Why "needs prose" | fixed: Risks, D3, D6, What changes (BREAKING explained), Assumptions and Links (upgrade vs migration), Why |
| F34 | Nit | fresh reader | Risks: "~40 s per Python" implies a CI matrix not mentioned | fixed: Risks (Python 3.12, 3.13) |
| F35 | Nit | fresh reader | R13: how the code list is generated isn't said | fixed: R13 scenario |
| F36 | Nit | fresh reader | R15: the scenario checks only the version, not the notes | fixed: R15 second scenario |
| F37 | Nit | fresh reader | Assumptions: the last bullet is a process decision, not an assumption | contested: impl-plan requires the review-depth and trigger reasoning under Assumptions |

## 2026-12-12 · approved · plan
Approved by the owner after design-review round 1 (passed: every Blocker and Major fixed or contested). The owner declined the optional round 2. Phases 01, 02 and 03 are approved with the plan: each one's design review passed.

## 2026-12-12 · impl-review · phase 01 · round 1 · passed
Diff base: `0461b2e` (phase `base:`), working tree included.
Reviewers: contract ✅ · failure ✅ · scope ✅ (reports in `docs/reviews/2026-12-12-typed-tool-contracts/raw/impl-review-phase01-r1-*.md`)

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| I1 | Major | contract, failure, scope | R11, D7: `test_sse.py:35`, `test_guards.py:97`, `test_http.py:515` call tools directly, so progress and the secrets checks never go through `call_tool` in the dynamic run | fixed: `tests/conftest.py::invoke` passes call options; `test_sse.py`, `test_guards.py`, `test_http.py` call through it (a broken proxy branch fails all three in the dynamic run) |
| I2 | Major | contract | R11, D7: nothing fails in the dynamic run if `invoke()` stops routing through `call_tool` | fixed: `tests/test_tools.py::test_the_in_process_server_serves_the_option_mode` (records the name sent per mode); `tests/test_http.py::test_tools_need_their_scope` (exact refusal per mode); both fail with routing removed |
| I3 | Nit | contract, failure, scope | R14: notes.md#d1 "changes nothing" compared eager only; kit 0.4.0's exact-name search changes dynamic search | fixed: notes.md#d1 (eager-only comparison; exact-name search is the intended dynamic change, R5) |
| I4 | Nit | contract, failure, scope | 2.2: the recorded 275/275 predates task 3.1; the final 279 is unrecorded | fixed: notes.md#d1 (counts after 2.1, 3.1 and these fixes) |
| I5 | Nit | contract, failure, scope | 2.3: the CI evidence is not recorded | fixed: notes.md#d1 (run 49012698320) |
| I6 | Nit | contract, scope | 2.1: smoke tests compare with `discovery_mode()`, not the option itself | fixed: `test_the_in_process_server_serves_the_option_mode` asserts the stored mode equals the option (fails when the option isn't stored) |
| I7 | Nit | contract, scope | D7: `StdioSession` has no mode default; stdio env built twice, handshake three times | fixed: `tests/conftest.py::server_env` sets the option's mode by default ("shipped" opts out); `StdioSession.initialize()`; used by every server subprocess |
| I8 | Nit | contract | D7: "never wrap the kit's tools" is tested for `call_tool` only | fixed: by I2's test (`search_tools` and `get_instructions` go direct; fails when they are wrapped) |
| I9 | Nit | contract, failure, scope | D7: `test_tools_need_their_scope`'s listing check is vacuous in the dynamic run | fixed: by I2's exact refusal per mode; hiding from search stays in the pinned dynamic scope test |
| I10 | Nit | contract | D7: `test_tools.py:367` `"50" in text` also matches the echoed `500` | fixed: `tests/test_tools.py::test_list_is_bounded` asserts the `limit` refusal and its bound |
| I11 | Nit | contract | D7: says "assert the category", but framework refusals carry none | accepted: framework refusals carry no category (notes.md#d6); the assertions pin which refusal |
| I12 | Nit | contract, failure, scope | D6, 3.1: the validator test doesn't pin message == text block, cross-mode identity, or a single tool run | fixed: `tests/test_output_validation.py` (text equals `message`; modes compared; one tool run each, fails when the tool runs twice) |
| I13 | Nit | contract, scope | D2, 3.1: the broken tool isn't D2-shaped or scoped; its docstring overstates what it shows | fixed: `tests/broken_tool_server.py` docstring; accepted: a tool shaped like the real ones is phase 02 task 2.1 |
| I14 | Nit | contract, scope | R10: `--no-auth` is checked in eager mode only | accepted: R10 (phase 02) covers the access rules in both modes |
| I15 | Nit | contract | 2.1: `test_guards.py:229` hardcodes the discovery tool set | fixed: `tests/test_guards.py` uses `DISCOVERY_TOOLS` |
| I16 | Nit | contract | 3.1: `request(mode)` re-implements the `call_tool` wrapping | accepted: it builds raw JSON-RPC params for the stdio session; `invoke()` needs a FastMCP client |
| I17 | Nit | contract | D1: getting-started still says kit v0.3.0; docs show only the eager pytest run | fixed: `docs/getting-started.md` (v0.4.0, dynamic run), `README.md` (dynamic run) |
| I18 | Nit | contract, failure, scope | R11: the dynamic CI step is skipped when the eager step fails | fixed: `.github/workflows/ci.yml` dynamic step `if: ${{ !cancelled() }}` |
| I19 | Nit | contract, scope | 2.1: `test_a_refused_start_exits_non_zero` gets no `MCP_TOOL_DISCOVERY` | fixed: `tests/test_http_process.py::test_a_refused_start_exits_non_zero` uses `server_env` |
| I20 | Nit | failure | R11: `test_deletion_while_waiting` timing in dynamic mode (extra list and catalog scan inside the 0.3 s window) | accepted: the extra work is milliseconds against a 300 ms window; both CI runs green |
| I21 | Nit | failure | D7: the stdout test's "stays unset" comment is wrong when a repo-root `.env` sets it (`load_dotenv`) | fixed: `tests/conftest.py::server_env` docstring states the `.env` caveat |
| I22 | Nit | failure | `StdioSession.close()` timeout masks the test's assertion; `request()` times out without stderr (pre-existing) | accepted: pre-existing harness behavior, not changed by this phase |
| I23 | Nit | failure | `free_port` race between two concurrent local runs (pre-existing) | accepted: pre-existing; a clash fails with a 401, never a false pass |
| I24 | Nit | failure | D7: exact pydantic-text prefixes are brittle to a wording change | accepted: the lock and the `<4.3` cap pin the wording; a change fails loudly on upgrade |
| I25 | Nit | failure | D1: the `[project]` dependency `mcp-service-kit` has no version range; `[tool.uv.sources]` applies only at the root | fixed: `pyproject.toml` `mcp-service-kit>=0.4.0,<0.5` (in the wheel's Requires-Dist; uv itself relies on the tag and lock, notes.md#d1) |
| I26 | Nit | failure | 2.1: no report header names the mode; `--lf` is shared across modes | fixed: `tests/conftest.py::pytest_report_header` names the mode |

## 2026-12-12 · impl-review · phase 02 · round 1 · passed
Diff base: `4932b30` (phase `base:`), committed range `4932b30..c81ca4a` (working tree clean).
Reviewers: contract ✅ · failure ✅ · scope ✅ (reports in `docs/reviews/2026-12-12-typed-tool-contracts/raw/impl-review-phase02-r1-*.md`)

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| I27 | Major | failure, scope, contract | R8, D3: the upload routes and `check_upload`'s settle step now validate per-file results after the backend write and inside except handlers, with nothing containing a builder fault: the job ref is lost (a re-upload makes a second job), the result vanishes (`waiting` with no `waiting_for`), or `check_upload` returns `server_error` until the result expires | fixed: `tests/test_http.py::test_a_result_its_model_refuses_keeps_the_ref`, `::test_a_refusal_its_model_refuses_is_still_recorded`, `tests/test_spool.py::test_a_settled_result_its_model_refuses_still_settles`; `files/transfer_routes.py::_file_result` leaves out the refused keys and logs them by name (all three fail with the fallback removed) |
| I28 | Nit | contract, failure, scope | D6, R7: `tool_errors` still re-raises `ToolError`, so one raised in a tool body reaches the client with no code | fixed: `tests/test_tool_errors.py::test_a_tool_error_from_a_body_is_a_server_error`; `results.py::tool_errors` no longer re-raises `ToolError` (fails with it restored) |
| I29 | Nit | contract, scope | R3, D4: the open HTTP schemas accept stdio-only keys (`path`, `ref`); only the server-side model refuses them | fixed: plan R3 says a transport's branch is its own open schema and the model refuses another transport's key (D4); wording only, the required behavior is unchanged |
| I30 | Nit | contract | D5, R2: `WorkStatus` and `UploadStatus` copy their status lists by hand, and no test pins them to `JobStatus` and the upload grant's statuses | fixed: `tests/test_replies.py::test_vocabularies_match_their_sources`; `WorkStatus` is built from `JobStatus`, `UploadStatus` moved to `files/links.py` as `UploadGrant.status`'s return type (mypy checks each status) |
| I31 | Nit | contract, scope | D3: summary text is written from the builder's dict and the job object, and `check_upload` and `describe_backend` assemble their dicts in the tool; the notes say "from the same instance" and "tools never construct replies" | fixed: notes.md#d3 and plan Terms › reply model (text and content come from the same validated fields; shared shapes have builders, every reply goes through `reply()`) |
| I32 | Nit | contract, scope | R8: body and builder faults are injected into 2 of 10 tools; a future tool that builds its reply outside the block isn't caught | fixed: `tests/test_tool_errors.py::test_every_tool_builds_its_reply_inside_the_error_handling` (9 tools over stdio) and `::test_every_http_reply_is_built_inside_the_error_handling` (the 3 HTTP-shaped tools); a reply built outside the block fails its case |
| I33 | Nit | failure, scope | D6: `server_error`'s "Try once more" misleads after a side effect (artifact saved, job deleted, link grant created) | accepted: D6 fixes the text, and it follows only a builder bug, which the log now names (I34) |
| I34 | Nit | failure | D3, Risks: a model mismatch at build time becomes `server_error` with only the exception class logged; the plan says drift becomes `output_validation_failed`, which only branch drift does | fixed: `tests/test_tool_errors.py::test_a_reply_builder_that_raises_is_a_server_error` checks the log names the model and the refused key, never the value; `results.py` logs them via `replies.refused_keys`; plan Summary and Risks corrected |
| I35 | Nit | contract, failure, scope | R4, D5: a result `engine: null` is replaced by the job's engine without a log line; `engine` and `warnings` are checked with `isinstance`, not `fits` | fixed: `tests/test_tools.py::test_a_null_result_engine_is_replaced_by_the_jobs` and the updated left-out test; `tasks/status.py` checks `engine` with `fits` and logs the replacement; notes.md#d5 |
| I36 | Nit | contract, failure, scope | R4, 1.1: fixtures and code arrive in one commit, so nothing shows the fixtures match the unchanged code; the 1.1 mutation, mypy and lock-check evidence isn't recorded | fixed: notes.md#d7 evidence: the fixtures pass against the base commit's code on both transports; a renamed key fails the parity test; lock, ruff, mypy clean |
| I37 | Nit | contract, scope | R2: no recorded reply carries a segment `speaker`, job `options`, `transcribe_media` `warnings`, a `check_upload` `resubmitted_after`, or `waited_out: true` on `transcribe_media` or `cancel_transcription` | fixed: `tests/reply_scenarios.py::rarer_scenarios` and `check_upload.spooled.resubmitted`; 5 fixtures added (speaker, options, warnings, resubmitted_after, waited_out on transcribe_media and cancel), every earlier entry unchanged; the contract tests validate them |
| I38 | Nit | contract, scope | R10: no test calls a scope-hidden tool directly with `tools/call` on a dynamic HTTP server using a lesser token | fixed: `tests/test_http.py::test_scopes_hold_through_dynamic_call_tool` makes a direct `tools/call` with each lesser token; it passes on the phase's code (the same per-tool check also hides the tool, so no mutation isolates this path) |
| I39 | Nit | contract | R10: the scenario says "nothing is found"; the test checks only that `transcribe_media` isn't among the hits | fixed: R10's scenario now says the hidden tool isn't among the hits (the kit ranks the visible tools; owner's decision); `tests/test_http.py::test_scopes_hold_through_dynamic_call_tool` asserts it |
| I40 | Nit | contract | 4.1, 4.2: three test helpers find a tool's entry (`visible_tools`, `advertised_schema`, `Cell.entries`) and already differ; `Cell.entries` takes the first hit unchecked | fixed: `tests/conftest.py::search_hits` and `::search_hit` (first hit must be the tool), used by `visible_tools`, `reply_scenarios.advertised_schema` and `Cell.entries` |
| I41 | Nit | contract | 4.1, 4.3: the HTTP owner-server setup is repeated three times; `put`, `job_id` and the `admin` fixture repeat existing helpers | fixed: `tests/test_http.py::serve_http` and `::all_tools` used by `http_server`, the spool fixture, the expired-link and no-auth tests, `reply_scenarios.http_owner` and the contract cells; `admin_client` moved to conftest and replaces the error tests' `admin`; the recorder uses `test_http.put` and `refs.parse` |
| I42 | Nit | contract | D3: the outcome-to-result mapping (`reused`, `replayed`, `uploads`, `resubmitted_after`) is written twice (`tasks/transcribe.py`, `files/transfer_routes.py`) | fixed: `tasks/transcribe.py::Outcome.found`, used by `submitted_view` and the spooled route; pinned by the parity fixtures, `check_upload.spooled.resubmitted` included |
| I43 | Nit | contract | D4: the transcript and upload-result branch clauses list their keys by hand; `_JOB_KEYS` is derived from the model | fixed: `tests/test_replies.py::test_a_key_added_to_one_branch_is_forbidden_in_the_other`; `replies.py::_branches` reads each branch's keys from the field descriptions when the schema is built (every advertised schema byte-identical) |
| I44 | Nit | contract | 1.3: `server_view` hardcodes `max_wait_s: 60` while `backend/sse.py` `MAX_WAIT_S` sets the limit (moved code) | fixed: `tests/test_tools.py::test_describe_backend_reports_the_wait_limit_it_enforces`; `server_view` uses `int(MAX_WAIT_S)` |
| I45 | Nit | contract | 4.2: the in-process proxied-vs-direct test was deleted from `test_tool_discovery.py` and replaced by the contract-cell test, not extended | accepted: the replacement runs the same check on all three transports |
| I46 | Nit | scope | R11: the parity and edge-reply tests follow `--tool-discovery`, so one run checks one mode; the contract file's docstring says every cell runs both modes | fixed: `tests/test_tool_contracts.py` docstring says which replies follow `--tool-discovery` |
| I47 | Nit | scope | R2: edge replies are validated in process and over HTTP, not through the stdio subprocess | accepted: the in-process client runs the same handlers with stdio settings; the subprocess cells cover R5–R7 |
| I48 | Nit | scope | Risks: mode-pinned grids run identically in both CI steps; the suite went from ~67 s to ~98 s per mode, past the "~40 s" Risks line | accepted: Risks states the measured time (~80 s per mode, 497 tests; ~67 s before phase 02) |

## 2026-12-12 · impl-review · phase 02 · round 2 · passed
Diff base: `4932b30` (phase `base:`), committed range `4932b30..8e285ea`.
Reviewers: failure ✅ (later round: the only lens that raised a Major in round 1; report in `docs/reviews/2026-12-12-typed-tool-contracts/raw/impl-review-phase02-r2-failure.md`)

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| I49 | Nit | failure | R8, I27: `_file_result` would also leave out a branch-required key (`ref`, `job_status`, `category`, `detail`) or `status`; `check_upload` then fails on `r["ref"]` until the result expires, and a refused `status` still raises | accepted: those keys come from values typed where they are made (`refs.make`, `JobStatus`, `Category`) and pinned by tests, so a drift fails CI first; `_file_result`'s docstring now states the limit |
| I50 | Nit | failure | R4, 1.1: with `MXT_RECORD_REPLIES=1` the parity test writes the fixture, then compares against it, so a recording run always passes; a run that fails partway re-records one transport only | fixed: `tests/test_reply_parity.py::check` skips after recording ("run again without MXT_RECORD_REPLIES to compare"), so a recording never reads as a pass; a partial recording shows as one skip, not two |

## 2026-12-12 · design-review waived · plan (R10 scenario)
Waived by the owner. The R10 scenario changed from "nothing is found" to "`transcribe_media` isn't among the hits" during phase 02 impl-review I39, because the kit's exact-name search returns the visible tools ranked instead of nothing. It narrows the wording to what the kit gives; no behavior or code changed, and `tests/test_http.py::test_scopes_hold_through_dynamic_call_tool` pins it. Overrode: `design_review: changes-requested` on the plan and phase 02, which would have rerun all three lenses (each raised a Major in round 1). Both are set to `waived`.

## 2026-12-13 · impl-review · phase 03 · round 1 · passed
Diff base: `b4809e2` (phase `base:`), committed range `b4809e2..d5313ae` (working tree clean).
Reviewers: contract ✅ · failure ✅ · scope ✅ (reports in `docs/reviews/2026-12-12-typed-tool-contracts/raw/impl-review-phase03-r1-*.md`)
Mechanical check: plan check clean; tasks 3.1 (owner's live run) and 4.2 (tag after merge) unticked; R12, R13, R15 defined, each with scenarios.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| I51 | Major | failure, scope | 3.1, R12: the live run can't pass: `mercado.wav` makes 4 segments on the real stack (2026-12-10 record), so 5 per piece is one piece and the `pieces > 1` check fails every run; text passes only because the file has more than 200 characters | fixed: `test_a_four_segment_transcript_still_reads_by_cursor` (tests/test_contract_client.py); the client reads 2 segments per piece |
| I52 | Major | contract (failure, scope: Nit) | R12 says every service tool; the client uses 7 of 10 and never calls `cancel_transcription`, `delete_transcription` or `configure_engines`, yet the contracts page offers it as the tested client | fixed: the lifecycle test asserts the cancel, delete and engines requests and their record lines; `cancel_delete_configure` in contract_client.py; the test cells and the runbook turn the tools on, and the runbook's token has every scope |
| I53 | Nit | contract | R12: the client's own first-hit check and its `jsonschema.validate` are untested; the kit guarantees both first, so removing either passes every test | fixed: `test_a_search_that_ranks_another_tool_first_is_refused`, `test_a_reply_its_schema_refuses_is_a_failure` (tests/test_contract_client.py) |
| I54 | Nit | contract, failure, scope | 1.1: redaction of secrets and the media folder is never exercised by a passing run; the test reuses the client's link regex; a broken file in another folder isn't redacted; `folder.resolve()` misses unresolved paths; `HOME=/` replaces every slash | fixed: `test_the_record_hides_secrets_link_tokens_and_folders`, `test_a_home_folder_of_slash_is_left_alone`; `redactor` matches each folder as given and resolved, longest first, and labels both media folders |
| I55 | Nit | contract, failure, scope | 1.1: the `check_upload` and cursor loops have no deadline or piece cap, and `wait` can overrun `--wait-limit-s` by a 30 s call; a stuck server ends in the test's 180 s timeout with no record | fixed: `test_polling_stops_at_the_limit`, `test_a_cursor_that_never_ends_is_cut_off`; `poll` bounds both waits, `pieces` caps the cursor loops |
| I56 | Nit | failure, scope | 1.1: only three exception types are caught, so a startup failure, an httpx error or an unreadable artifact ends in a traceback with no Result line; the runbook's `sed` pipe loses the exit status | fixed: `test_a_failure_outside_a_tool_still_ends_in_a_result`; `run` records any exception as a FAIL; the runbook sets `pipefail` and prints FAILED |
| I57 | Nit | contract, scope | R12: the text check proves the pieces are contiguous, not complete: it never compares with an independent total | fixed: `test_text_shorter_than_the_summary_says_fails`; `read_text` compares with `summary.character_count` |
| I58 | Nit | contract, scope | 2.2: the page says an `X \| null` key is always there (text-mode keys are absent in segments mode), says text differs between call paths (only framework failures do), and omits `max_chars` capping a segments piece | fixed: docs/tool-contracts.md (key presence, text blocks, the segments bound) |
| I59 | Nit | contract, scope | 2.2: written facts drift silently: "11 categories", "ten tools", the bounds and 900 s link lifetimes | fixed: docs/tool-contracts.md drops the counts, bounds and lifetimes, and points to the `inputSchema`, tools.md and the settings |
| I60 | Nit | contract | R13: the code table doesn't say an unknown backend code becomes `conflict`, and its next action is a default that `TaskError` and unknown-outcome checks replace | fixed: `test_the_code_table_says_where_an_unknown_backend_code_goes` (tests/test_contract_docs.py); the generator asks `classify_response` for the fallback |
| I61 | Nit | contract | 2.2: "invalid arguments carry no `structuredContent`" isn't pinned by a test | fixed: `test_invalid_arguments_fail_without_a_code` (tests/test_tool_contracts.py) |
| I62 | Nit | contract | 1.1: `Record` and `redactor` copy `real_backend_demo.py`, and the link-token regex is in three places | accepted: `real_backend_demo.py` reads the environment on import, so it can't be imported for its helpers |
| I63 | Nit | contract | R13: the tool-to-model mapping is in three places (script, contract tests, `output=`), linked by tests | accepted: tests already tie the three copies together |
| I64 | Nit | contract, scope | D8: example payloads are hand-normalized fixture copies; checked against schema and model, not against the fixtures or builders | accepted: D8 allows written payloads; each is checked against its schema and model |
| I65 | Nit | contract | 1.1: the `media` fixture rebuilds a folder next to `roots`, and its comment credits the bytes with a failure that `failing_files` causes | fixed: the `media` fixture uses `roots`, and its comment credits `failing_files` |
| I66 | Nit | contract, failure, scope | R15, D9: the GitHub release notes aren't drafted, and `CHANGELOG.md` is dated 2026-12-13, before the merge and tag | accepted: 4.2 makes the release notes from the CHANGELOG section; the owner sets the date at merge |
| I67 | Nit | contract | 2.2: "every relative link resolves" was checked once; no test guards it | accepted: the link check is 2.2's Verify, and it passed |
| I68 | Nit | contract, failure, scope | 1.1, 3.1: the example port is 8090 in the client and 8331 in the runbook | fixed: port 8331 in the client's docstring and `--url` help |
| I69 | Nit | contract, failure, scope | 3.1: the runbook's leak check skips the admin key; the test checks stderr for secrets but not for temp paths | fixed: the leak check greps for the admin key; stderr isn't part of the record |
| I70 | Nit | failure | 3.1: on re-runs the stdio cells reuse finished jobs (`reused True`), so they read rather than submit and wait | accepted: reusing a job is the documented idempotency; the HTTP cells and the cancel step submit fresh jobs |
| I71 | Nit | failure | 3.1: a server left on port 8331 after Ctrl-C passes the readiness loop on a re-run and serves old code | fixed: the runbook checks port 8331 is free before each server, and Ctrl-C stops it |
| I72 | Nit | failure | R13: the generator writes the page in place; a kill mid-write leaves no markers, and the re-run refuses to repair it | accepted: the page is tracked in git, so a torn write is restored from it |
| I73 | Nit | scope | 1.1: `output_validation_failed` handling is tested in process only | accepted: the handling doesn't depend on transport; phase 01 showed the same error over stdio |
| I74 | Nit | scope | 3.1: that a 4 KiB MP4 head is accepted and then fails `media_invalid` is unverified on a real stack | accepted: only the live run (3.1) can verify it |
| I75 | Nit | scope | R13: the stale-page test edits the page, not a model description | accepted: the check is a plain equality, and the model-side edit failed it |
| I76 | Nit | scope | 2.1: the CI step name "mypy (strict; src, tests, demos)" leaves out `scripts` | fixed: the CI step name lists `scripts` |
| I77 | Nit | scope | 1.1: 8 client runs per CI job with a 180 s timeout each could pass the job's limit when every cell hangs | accepted: it only matters when every cell already fails |
| I78 | Nit | contract | R13: `nested()` doesn't look inside `anyOf` for arrays or maps, so a future `list[Model] \| None` field would lose its rows unnoticed | fixed: `test_rows_reach_objects_inside_nullable_lists_and_maps` (tests/test_contract_docs.py); `nested()` looks through `anyOf` |
| I79 | Nit | contract | 1.1: the PUT URL doesn't percent-encode the file name | fixed: the lifecycle test's media is `talk #1.mp3`; `submit_remote` escapes the name |

## 2026-12-13 · impl-review · phase 03 · round 2 · passed
Diff base: `b4809e2` (phase `base:`), committed range `b4809e2..a9d1e18` (working tree clean apart from the reports).
Reviewers: contract ✅ · failure ✅ · scope ✅ (later round: each lens raised a Major in round 1; reports in `docs/reviews/2026-12-12-typed-tool-contracts/raw/impl-review-phase03-r2-*.md`)
Mechanical check: plan check clean; tasks 3.1 (owner's live run) and 4.2 (tag after merge) unticked; R12, R13, R15 defined, each with scenarios.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| I80 | Major | failure | R12, 3.1 (new evidence on I70): the stdio main submission sends no `resubmit`, so a re-run reuses an earlier run's failed or cancelled job and reports that failure again; re-running never converges | fixed: `test_a_rerun_replaces_a_job_an_earlier_run_left_failed` (tests/test_contract_client.py); the main submission sends `resubmit=true` |
| I81 | Nit | failure, scope | R12, 3.1 (new evidence on I70): the third submission reuses a job an interrupted earlier run left; a complete one gets `conflict`, recorded as a pass, and the client deletes a job it didn't make | fixed: `test_a_job_an_earlier_run_left_is_reported_and_left_alone`; a reused or replayed third job is a FAIL naming it, neither cancelled nor deleted; the runbook says so |
| I82 | Nit | contract, failure, scope | R12, 3.1: the text check's `character_count == len(text)` is tied only by the fake; unverified on the real backend | contested: mx-transcription sets `character_count=len(text)` (`domain/transcript.py:354`), and that text is the single-space join of segment texts that `get_transcript` rebuilds |
| I83 | Nit | contract, scope | R12, R10: the client reads the server-wide `delete_tool`/`admin_tool` flags as "offered to this caller"; a read+write token on a server with deletes on fails discovery | accepted: the runbook and CI give the token every scope |
| I84 | Nit | contract, scope | 2.2: the contracts page says an edited cursor is refused as `invalid`; cursors are unsigned, so a valid edit for the same job is accepted | fixed: docs/tool-contracts.md (cursors aren't signed; an edited cursor for the same job is read as it says) |
| I85 | Nit | contract, scope | 2.2: the page says every `wait_s` tool returns `waited_out`; `check_upload` has none, its status just stays waiting, receiving or partial | fixed: docs/tool-contracts.md (the tools with `waited_out`; `check_upload`'s status when its wait runs out) |
| I86 | Nit | contract, scope | R15, 4.1: CHANGELOG and the page say successes keep their keys, values and text and errors keep their text; D5 drops wrong-typed values, and a fault building a reply now reads `<tool> failed (<Class>)` | fixed: docs/tool-contracts.md and CHANGELOG.md (values kept except in the result summary; the errors a tool reports keep their text) |
| I87 | Nit | contract | 2.2: the page says invalid-argument text differs between direct and proxied calls; notes D1 shows it's the same, only unknown or hidden tools differ | fixed: docs/tool-contracts.md (only an unknown or hidden tool's text differs by call path) |
| I88 | Nit | contract | 2.2: `test_invalid_arguments_fail_without_a_code` only asserts the text is non-empty, so an "Unknown tool" failure also passes | fixed: `test_invalid_arguments_fail_without_a_code` asserts the text names `limit` and isn't an unknown-tool failure |
| I89 | Nit | scope | R12: the lifecycle test accepts `conflict` for the cancel, so a cell can pass without validating a cancel success; the "from N tools" count is never asserted | accepted: phase 02's contract tests validate cancel replies in both modes, and the lifecycle test asserts the cancel reached the backend; holding the fake's job running would need a special case for one test |
| I90 | Nit | failure | R12: `configure_engines` re-sends the default read at the start of the run; a change made meanwhile on a shared backend is reverted | fixed: `test_the_engine_setting_is_read_again_just_before_it_is_sent`; the client reads `describe_backend` again before `configure_engines` |
| I91 | Nit | failure | 1.1: the client's `Client` has no per-call timeout; a server that never answers hangs the live run with no Result line | fixed: `test_a_call_that_never_answers_ends_in_a_result` (over HTTP); both transports' clients get `CALL_TIMEOUT_S` |
| I92 | Nit | failure | 3.1: the runbook's INT trap can outlive a pasted block after Ctrl-C and later signal a stale PID | fixed: the runbook's HTTP loop runs in a subshell, so its Ctrl-C trap ends with it |
| I93 | Nit | failure | 3.1: `mkdir -p -m 700 /tmp/mxt-contract` keeps an existing folder's owner and mode | fixed: the runbook makes its token folder with `mktemp -d`, and the leak check covers it |
| I94 | Nit | failure | 2.2: the page doesn't say a retried HTTP submission (new link, new upload) makes a new job, or to check `list_transcriptions` first | fixed: docs/tool-contracts.md (a new link and upload make a new job; look with `list_transcriptions` first) |
| I95 | Nit | failure | 3.1 (I74): the broken file goes with the good one, so a backend refusing it at upload stops every check in the cell | contested: the backend's upload check reads only the extension and leading bytes (`media/sniff.py`, `api/uploads.py:102-110`), which the 4 KiB head passes; FFprobe fails it later, as the runbook expects |
| I96 | Nit | scope | 1.1: the cancel always waits 30 s, outside `--wait-limit-s` | fixed: `test_the_cancel_waits_no_longer_than_the_wait_limit`; the cancel waits at most `--wait-limit-s` |
| I97 | Nit | scope | 1.1: the four-segment test's docstring says the live media makes about 190 characters; the 53-word file makes about 300 | fixed: the four-segment test's docstring |
| I98 | Nit | scope | R13: the page's job failure codes come from a hand-written description, not `FAILURE_ACTIONS`; a new code leaves it stale with no test failing | fixed: `test_the_job_failure_codes_listed_are_the_ones_with_next_actions` (tests/test_contract_docs.py) |
| I99 | Nit | contract | R13: the generator renders `oneOf` as `any` and leaves out constraints such as `ge` and `pattern` | accepted: no reply model uses `oneOf` or output constraints today |
| I100 | Nit | contract | R13: the unknown-code doc test computes its expectation with the generator's own probe | fixed: `test_the_code_table_says_where_an_unknown_backend_code_goes` pins `conflict` |
| I101 | Nit | contract | D8 (as I64): the example error results aren't checked against `CODE_ACTIONS` | accepted: as I64, D8 allows written payloads, and each is checked against its schema and model |
| I102 | Nit | contract | 1.1: `client_env` repeats `conftest.server_env` and the tool-enabling settings | fixed: `conftest.all_tools_env`, used by `client_env` (now built on `server_env`) and the contract tests |
| I103 | Nit | contract | 1.1 (new evidence on I62): the link-token regex is in four places, and `tests/reply_scenarios.py` uses `{30,}` where the rest use `{20,}`; the `validator_for` idiom repeats | fixed: `tests/reply_scenarios.py` matches link tokens with `{20,}` like the rest; the copies stay (I62) |

## 2026-12-14 · done · phase 03 · waived
`gate done` failed on one unticked task: 4.2 (tag `v0.2.0` on the merge commit and publish the release). Waived by the owner, so the plan's done and close land in PR #2 with the work: the tag has to sit on the merge commit, so 4.2 can only run after the merge, and it runs right after it, on the owner's confirmation. Everything else is complete: tasks 1.1, 2.1, 2.2, 3.1 (the owner's signed-off live run, `docs/demos/2026-12-12-typed-contract-client/2026-12-14-live-run.md`) and 4.1; ruff, mypy and 529 tests in each discovery mode pass, and CI is green.

## 2026-12-14 · ADR review
The project keeps its lasting decisions in `docs/decision-log.md` (it has no ADR folder). Reviewed in force: D1–D15. D1, D2 and D6 were already recorded in phase 03 (task 2.2) as D13–D15.

Created, each confirmed by the owner: D16 (from D4: reply schemas per transport, with branch clauses, left open), D17 (from D5: reply schemas never stricter than the backend client), D18 (from D8: a contracts page generated from the reply models).

Not recorded: D3 (one reply-model module) and D7 (the discovery switch and contract tests) are structure the code and CI already enforce; D9 (release `v0.2.0`) is a one-time step.

## 2026-12-14 · task 4.2 done after the waiver
PR #2 merged as `5bd5d16`. `v0.2.0` is tagged on that commit and published as a GitHub release whose notes are the changelog's 0.2.0 section, linking the contracts page, its Upgrading section and fix-forward and rollback: https://github.com/geosp/mx-transcription-mcp/releases/tag/v0.2.0. `gh release view v0.2.0` shows the notes on the merge commit. The waiver logged at phase 03's done step no longer stands for anything.
