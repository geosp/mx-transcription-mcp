## Phase 03 review: contract client, docs and release (R12, R13, R15)

I found no Blocker, one Major and a set of Nits. The client, the doc generator and its drift test do what the phase promises.

What I checked without running tests or builds:
- Every relative link and anchor in the eight changed docs resolves.
- Every reply example in `docs/tool-contracts.md` ends its `message` with its `next_action`.
- The text-mode example is consistent: `len(text) == chars == char_end - char_start` (200).
- For every one of the 12 reply models, the generator's row count equals the schema's property count. This used the venv Python with `-B`, so no bytecode was written.

### Promise inventory (where each is enforced, and which test fails without it)

| Promise | Enforced at | Test that fails without it |
|---|---|---|
| R12: find each tool by exact name | `contract_client.py:129-148` | `test_contract_client.py:65-106` fails only if the kit stops ranking the exact name first; removing the client's own check fails nothing (Nit 1) |
| R12: validate successes | `contract_client.py:168` | none; the kit's validator blocks invalid successes before the client sees them (Nit 1) |
| R12: check `isError` first, then `error.code` | `contract_client.py:159-167`, `:298-312` | `test_contract_client.py:97-98`; a client that branched on the presence of `error` would turn the failed job into a FAIL |
| R12 scenario 1 (stdio and HTTP × both modes) | `lifecycle` at `contract_client.py:264-312` | `test_contract_client.py:65-106`, four cells; the backend side is checked at `:94-96` |
| R12 scenario 2 (failed job is a reply) | `contract_client.py:298-303` | `test_contract_client.py:97` |
| Task 1.1: on `output_validation_failed`, keep the reply, don't retry | `contract_client.py:163-167` | `test_contract_client.py:109-127` |
| Task 1.1: redacted record | `contract_client.py:100-113` | `test_contract_client.py:100-106` covers link tokens and the output folder; secrets and the media folder are never printed in a passing run (Nit 2) |
| R13: reply tables generated from the models | `gen_contract_docs.py:147-199` uses `replies.output_schema`, the same function the server advertises with (`service.py:124`) | `test_contract_docs.py:29-34`, `:54-66` |
| R13: every `Category` plus `server_error` | `gen_contract_docs.py:166-190` | `test_contract_docs.py:29-34`, `:48-51` |
| The script's tool table matches what the server advertises | `TOOL_MODELS` at `gen_contract_docs.py:43-56` | `test_contract_docs.py:37-45`, which compares it to `reply_models()`; that in turn is checked against the server at `test_tool_contracts.py:217-220` |
| R15: `serverInfo.version` is 0.2.0 | `pyproject.toml:3` (phase 02) | `test_tool_contracts.py:227` |
| R15: release links the contracts page and migration notes | `CHANGELOG.md:4,9,45,55` | no test; the GitHub release itself is task 4.2, still open and owner-run |
| D8: page generated, drift-tested, payloads written by hand | as above, plus `test_contract_docs.py:69-92` (examples meet schema and model) | the same tests |
| D9: `CHANGELOG.md` for 0.2.0, tag after merge | `CHANGELOG.md` | the tag is pending (task 4.2) |
| D1, D2, D6 in the decision log, numbered after the last entry | `docs/decision-log.md` D13–D15; the last earlier entry is D12 | none (docs) |

### Findings

**Major: the contract client uses 7 of the 10 service tools, but R12 says "every service tool"**
- Location: `docs/demos/2026-12-12-typed-contract-client/contract_client.py:57-61`. `TOOLS` and `HTTP_TOOLS` cover describe_backend, transcribe_media, get_work_status, list_transcriptions, get_transcript, get_artifact and check_upload (HTTP only).
- Requirement: R12 reads "A program must be able to use every service tool from its advertised contract alone: find it by exact name, validate successes, and branch on `isError` first".
- Failure scenario: `cancel_transcription`, `delete_transcription` and `configure_engines` are never found by name, called, validated or error-branched by the client, in any cell. Yet `docs/tool-contracts.md:27-28` presents the client to consumers (mx-knowledge#9) as "A tested client that does all of this". Cancel is a write tool whose `server_error` and `outcome_unknown` guidance ("check … before retrying") a program most needs a tested pattern for, and the client gives none.
- What already covers it: phase 02's `test_tool_contracts.py` checks, per tool, the exact-name search, proxied vs direct calls, validation of every edge reply and the error codes. So the capability holds across the suite; only the R12 client misses these tools.
- Fix options: add a cancel step to the lifecycle (a third file, cancel, wait for `cancelled`), plus delete and configure when `describe_backend` reports `server.delete_tool` / `server.admin_tool`. Or narrow R12's wording to the lifecycle tools.
- Test that would expose it: assert in `test_contract_client.py` that the record shows each tool from `reply_models(http)` validated at least once, with delete and admin turned on in the HTTP cell.

**Nit 1: two client-side promises are untested** (`contract_client.py:139-140`, `:168`; R12, task 1.1)
- If you delete `jsonschema.validate`, or swap the first-hit check for "any hit with that name", every test still passes, because the kit already guarantees both.
- Setups that would catch it: call `ContractClient.call` with `schemas[tool]` patched to a stricter schema and expect a `ValidationError`; or use a fake `search_tools` that ranks another tool first and expect a `LookupError`.

**Nit 2: redaction of secrets and the media folder is never exercised** (`contract_client.py:100-113`; task 1.1)
- No passing run prints a key, the bearer token or a media path, so the asserts at `test_contract_client.py:100-104` pass whether or not the redactor works.
- The link-token assert reuses the client's own regex (`test_contract_client.py:30` is the same as `contract_client.py:106`), so it can't catch a token format the regex misses.
- A unit test of `redactor()`, plus asserting that the real tokens are absent, would observe it.

**Remaining Nits, one line each:**
- `gen_contract_docs.py:96-107` (R13): `nested()` doesn't look inside `anyOf` for arrays or maps. A future `list[Obj] | None` or `dict[str, Obj] | None` field would lose its inner rows from the page, and the drift test would still pass. No such field exists today (all 12 models matched). A guard that row count equals property count would close it.
- `contract_client.py:334`: only `args.media.parent` is labelled `<media>`. A `--broken-media` in a different folder outside home is not redacted if any reply or error echoes its path.
- `docs/demos/2026-12-12-typed-contract-client/README.md:95-96`: the leak check doesn't grep for `MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY`, which step 3 of the demos README exports (the client does redact it).
- `test_contract_client.py:100-104`: stderr is checked for secrets and link tokens but not for temp or home paths. Task 1.1 says "its output"; only stdout goes into the record, so this is acceptable.
- `contract_client.py:205`: `path.name` is not percent-encoded in the PUT URL. A file name containing `#` or `?` would go to the wrong path, and this client is the reference for consumers.
- `contract_client.py:208-209, 220-225, 234-243`: the check_upload and cursor loops have no deadline or piece cap. A server that never settles, or always returns `next_cursor`, makes the client hang until the test's 180 s timeout instead of recording a FAIL.
- `contract_client.py:244`: the text check proves the pieces are contiguous, not complete. It never compares the joined text against an independent total, so a final piece that dropped `next_cursor` too early would still PASS (segments mode does compare against `total_segments`).
- `docs/tool-contracts.md:67-68` says "A key typed `X | null` is always there". That's wrong for `char_start`, `char_end`, `start_seconds` and `end_seconds`, which are absent in segments mode (`:1007-1010` shows Required "no").
- `docs/tool-contracts.md:24` says the text "differs between call paths". That contradicts `:48-49` and R6; only framework-failure text differs (`:123`).
- `docs/tool-contracts.md:186`: the segments-mode bound omits the `max_chars` budget that `transcripts.py:153` also applies. A piece can hold fewer than `limit` segments, or exceed `max_chars` with its first one.
- Generated code table (`docs/tool-contracts.md:1137`, from `gen_contract_docs.py:177`): it doesn't say that an unknown backend code falls back to `conflict` (`backend/errors.py:110`), so `details.backend_code` under `conflict` is open.
- The `details.next_action` column (`gen_contract_docs.py:179`) is not always the value sent: `TaskError.next_action` and `unknown_outcome_check` override it (`results.py:149`, `:154-155`).
- `docs/tool-contracts.md:122-127`: "invalid arguments … no `structuredContent`" is not pinned by any test. `test_tool_contracts.py:417-434` covers unknown tools only; the argument tests (`test_tools.py:410`, `:530`) check text only.
- Hand-written facts in the page drift silently: "11 categories" (`:108`), "ten tools" (`:33`), the bounds and the 900 s TTLs (`:169`, `:177`, `:186-198`). They duplicate `Category`, `MAX_SEGMENTS`, `LIST_MAX` and the `config.py:61-62` defaults, and `docs/tools.md`.
- Reuse: `Record`, `redactor`, `out` and `check` (`contract_client.py:83-113`) copy `real_backend_demo.py:46-60`, and the token regex now exists in three places. If the link format changes, the copies can be updated unevenly and one would leak. Sharing a helper isn't easy, because `real_backend_demo.py` reads the environment when imported.
- Reuse: the tool-to-model mapping now exists in three places: `gen_contract_docs.py:43-56`, `test_tool_contracts.py:60-75`, and the `output=` arguments in `features/*/tool.py`. The tests link all three, so drift fails CI; it is still triplicated.
- Reuse: the example payloads (`docs/tool-contracts.md:258-700`) are hand-normalized copies of `tests/fixtures/replies/{stdio,http}.json` entries, e.g. `get_transcript.text.middle` and `get_work_status.failed.media_invalid`. They're checked against schema and model but not against the fixtures, so a builder text change leaves them stale. D8 allows hand-written payloads.
- `test_contract_client.py:42-49`: the `media` fixture builds `tmp_path/media` by hand next to the existing `roots` fixture (`conftest.py:120-124`). Its comment "an MP4 head the backend can't decode" is misleading: the failure comes from `failing_files`, not from the bytes.
- R15 scenario 2: the GitHub release notes aren't drafted anywhere. Task 4.2 will presumably reuse the `CHANGELOG.md` section, but no artifact pins their content.
- `CHANGELOG.md:6` is dated 2026-12-13, before the merge and tag, so it may be stale at release.
- Task 2.2's "every relative link resolves" was a one-time check. No test guards it, so links can break later; all resolve today.
- The example port is `8090` in `contract_client.py:27,364` and `8331` in the demo README `:30,81`.

### Relevant files
- `docs/demos/2026-12-12-typed-contract-client/contract_client.py`
- `docs/demos/2026-12-12-typed-contract-client/README.md`
- `tests/test_contract_client.py`
- `scripts/gen_contract_docs.py`
- `tests/test_contract_docs.py`
- `docs/tool-contracts.md`
- `CHANGELOG.md`
- `docs/demos/real_backend_demo.py` (the redaction it duplicates)
- `tests/test_tool_contracts.py` (`reply_models`, the version assert)
- `src/mx_transcription_mcp/backend/errors.py`, `src/mx_transcription_mcp/results.py`
