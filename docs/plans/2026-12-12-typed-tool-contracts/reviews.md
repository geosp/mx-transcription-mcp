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
