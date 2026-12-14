## Phase 03 review (b4809e2..a9d1e18): contract lens, round 2

**Verdict:** no Blocker and no Major. Every R12, R13 and R15 promise that can be met before the owner's steps has code that enforces it and a test that would fail without it. The two open items are owner steps: the live run (3.1) and the tag and GitHub release (4.2). I report 12 Nits below, mostly places where the written docs say more than the code does.

### 1. Promise map

| Promise | Enforced at | Test that fails without it |
|---|---|---|
| R12: find each tool by exact name, first hit in dynamic mode | contract_client.py:151-173 (first-hit check :161-162) | tests/test_contract_client.py:97-146 (lifecycle, 4 cells); :208-218 |
| R12: validate every success | contract_client.py:193 | tests/test_contract_client.py:221-231 |
| R12: check `isError` first, then `error.code`, never the text | contract_client.py:184-192, :199-202 | lifecycle :125-126 (the failed job is read as a reply; `not_ready`). The stubs have no `.content` (:204-205), so reading text would break :221. |
| R12 scenario 1: CI runs stdio and HTTP in both modes | tests/test_contract_client.py:97-116; ci.yml:43-48 | itself |
| R12 scenario 2: a failed job read as a reply | contract_client.py:394-399 | tests/test_contract_client.py:125 |
| 1.1: on `output_validation_failed`, keep the reply and don't retry | contract_client.py:188-192 | tests/test_contract_client.py:170-188 (`RUNS` grows by exactly one) |
| 1.1: secrets only from the environment; the record is redacted | contract_client.py:432-437, :109-131 | tests/test_contract_client.py:138-144, :234-257 |
| 1.1: loops are bounded | contract_client.py:205-215, :256-264 | tests/test_contract_client.py:260-290 |
| R13 / D8: tables and codes generated, drift fails a test | scripts/gen_contract_docs.py:202-208 | tests/test_contract_docs.py:29-34, :37-45, :48-58 |
| D8: written payloads | docs/tool-contracts.md:261-709 | tests/test_contract_docs.py:90-113 |
| R15 scenario 1: version is `0.2.0` | pyproject.toml:3 | tests/test_tool_contracts.py:227 (every cell, all three transports) |
| R15 scenario 2 / D9: release notes and tag | CHANGELOG.md:9, :45, :55 | none; task 4.2 is the owner's (I66) |
| 2.1: mypy covers `scripts` | pyproject.toml:59; ci.yml:41 | — |
| 2.2: links and decision-log entries | README.md:51; docs/tools.md:42, :76; docs/architecture.md:44; docs/decision-log.md D13-D15 | link check is I67 |

**Universal claims, each checked everywhere it applies:**
- "Every service tool": all 10 tools are used over HTTP and 9 over stdio, where `check_upload` doesn't exist.
- "Every success validated": every call goes through `ContractClient.call`, and a tool that wasn't discovered raises `KeyError` at :193.
- "Never text": the client reads only `is_error` and `structured_content`.
- "Every model / every code": the generator's tool table is tied to the server's models through test_contract_docs.py:37-45 and test_tool_contracts.py:219.

**Observability.** The one promise the tests can't observe is the client's `character_count` check against a real backend (Nit 4).

### 2. Findings (all Nit)

1. **CHANGELOG.md:37 and docs/tool-contracts.md:231** (R15, D5): both say successes keep their "keys, values and text". notes.md#d5 says otherwise: since phase 02, a result value of the wrong type is dropped (src/mx_transcription_mcp/tasks/status.py:119-124), and a `null` result `engine` is replaced by the job's own engine (:127-130); "before phase 02 a null passed through". So a backend result with `engine: null` now arrives with a different value than the migration notes promise. A one-line exception in both places would fix it.
2. **docs/tool-contracts.md:202** (2.2): the page says an edited cursor "is refused as `invalid`". `encode_cursor` is unsigned base64 JSON (src/mx_transcription_mcp/tasks/transcripts.py:61-63), and `decode_cursor` checks only its shape and job id (:66-78). Change `o` from 9 to 5 in a valid cursor for the same job and the call succeeds. tests/test_tools.py:534-545 only tests a cursor from another job and malformed cursors.
3. **docs/tool-contracts.md:207-208** (2.2): the page says `wait_s` "waits ... for the job to finish" and a wait that runs out has `waited_out: true`. `check_upload`'s `wait_s` waits for the user's upload (src/mx_transcription_mcp/features/check_upload/tool.py:45), and its reply has no `waited_out` (CheckUploadReply, tool-contracts.md:854-874).
4. **contract_client.py:294** (3.1, R12; can't verify): the text check needs `summary.character_count == len(joined text)`. The fake makes these equal by construction (tests/fake_backend/app.py:340). No real record in the repo has `character_count`: the 2026-12-10 record shows the pieces rebuild the backend text (979 chars) but no count, and it shows `None words` for one job. If mx-transcription counts differently, every live run fails, the same kind of problem as I51. Only the owner's run, or a recorded real `result`, can settle it.
5. **contract_client.py:323-326** (R12): the client takes `server.delete_tool` and `server.admin_tool` to mean "this token can see the tool". Those flags mean "the operator enabled it" (tool-contracts.md:35-36). With a read+write token on an HTTP server that has delete on, `discover` raises `LookupError` and the run ends in FAIL. The page offers this client as the recipe ("A tested client that does all of this", :28). Only all-scope tokens are tested.
6. **docs/tool-contracts.md:125-127** (2.2): the page says failures with no code have text that "differs between direct and proxied calls", and names invalid arguments as an example. notes.md#d1 observed that `limit=201` gives the same text both ways. Only unknown and hidden tools differ. The new test (tests/test_tool_contracts.py:437-453) doesn't compare the texts.
7. **tests/test_tool_contracts.py:453** (2.2): the invalid-arguments test only asserts the text is non-empty. It would still pass if any of the three calls failed for another reason with no code, such as "Unknown tool".
8. **scripts/gen_contract_docs.py:75-121** (R13): the tables render only type, required and description. `type_of` returns `any` for `oneOf`, the shape Pydantic emits for discriminated unions. A future field constraint (`ge=`, `pattern=`) or a discriminated union would change the advertised schema without failing the drift test. Nothing like that exists in src/mx_transcription_mcp/replies.py today, so it is future-only, like I78.
9. **tests/test_contract_docs.py:55 vs scripts/gen_contract_docs.py:41-43** (R13): the test repeats the generator's exact probe (`classify_response(409, …)`), so it can never disagree with it. Beyond the drift test, it only proves the sentence exists. Today the claim is true for every status (src/mx_transcription_mcp/backend/errors.py:110).
10. **docs/tool-contracts.md:93-109** (2.2): the example error results are checked for their envelope shape only (tests/test_contract_docs.py:100-113), not against `CODE_ACTIONS["job_active"]`. If that action's wording changes, the example goes stale and no test notices. This is the error-side version of I64; raise it only if you think I64 doesn't cover it.
11. **Reuse, tests/test_contract_client.py:65-73** (1.1): `client_env` rebuilds `clean_env() | {BACKEND_URL, API_KEY}`, which `tests/conftest.py::server_env` (:80-96) already builds. Its optional-tools block repeats tests/test_tool_contracts.py:173-176. If a setting is renamed, both copies need the edit, though the failure would be loud.
12. **Reuse, tests/test_contract_docs.py:96** (D8): repeats the `validator_for(schema)(schema).iter_errors` idiom from tests/test_tool_contracts.py:316-317 and tests/test_replies.py:373-423 rather than sharing a helper. Separately, on I62: the link-token regex is now in four places (contract_client.py:72, tests/test_contract_client.py:41, docs/demos/real_backend_demo.py:47, tests/reply_scenarios.py:371). The last one uses `{30,}` instead of `{20,}`, so the copies have already diverged. That may count as new evidence for I62.

### 3. Reuse and placement

- **contract_client.py:** its helpers mirror `redact`, `out`, `check`, `show`, `server_env` and `stdio_part` in docs/demos/real_backend_demo.py:46-134. I62 already accepts this: that module reads the environment on import, and the client must stand alone. There is no equivalent in `src`.
- **scripts/gen_contract_docs.py:** the repo has no other schema walker. `branches()` parses the structure that `replies._branch` writes (src/mx_transcription_mcp/replies.py:130-138), so a format change there crashes the drift test loudly rather than drifting. `TOOL_MODELS` is I63.
- **Fake backend:** `failing_files` (tests/fake_backend/app.py:141, :280) extends `auto_failure` in place, where it belongs.
- **Test file:** it reuses `roots`, `clean_env`, `free_port`, `serve_http`, `all_tools` and `asgi_service_for` from the existing harness.
