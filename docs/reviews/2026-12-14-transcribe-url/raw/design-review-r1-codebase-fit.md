## Review: docs/plans/2026-12-14-transcribe-url (plan.md, phase 01, notes.md)

I checked the code claims against the repo at /home/geo/develop/mx-transcription-mcp. The breakage the notes describe is accurate:
- `Source` requires `filename`, `size_bytes` and `sha256` (src/mx_transcription_mcp/backend/models.py:138-144).
- `parse_reply` turns a validation failure into `backend_incompatible` (backend/client.py:358-366).
- `find_identical` swallows `BackendError` and returns None (tasks/transcribe.py:118-121).
- The SSE loop skips events that don't validate (backend/sse.py:109-112).
- The reply models assume a file source (replies.py:178-189, 498).
- `default_name` uses `source.filename` (tasks/artifacts.py:53).

`CODE_CATEGORIES`, `FAILURE_ACTIONS`, `TOOL_SCOPES`, `TOOL_MODELS` (scripts/gen_contract_docs.py:47), `wait_for_job`, `check_submission`, `scrub` and the named tests all exist and behave as the plan says. I could not check the backend at `c173370` from inside this repo, so I took the notes' description of it as given.

### Major

**M1. Phase 01 › 1.2 contradicts itself on "url_ingestion absent", and R4's first scenario can't pass the fake's teardown check.**
- The notes say the new pin makes `Capabilities.url_ingestion` required ("`Capabilities.url_ingestion` became required", notes.md › Breakage).
- Every reply the fake makes is checked against the pin after every test (tests/conftest.py:120-127, `validate_reply` over `backend.replies`).
- Task 1.2 asks for "`url_ingestion` on, off or absent" and also "its replies are checked against the pin as the others are … Verify: the fake's teardown validation passes on every new route". An "absent" capabilities reply breaks the pin, so R4's "Given capabilities without `url_ingestion`" fails at teardown.
- Fix: the plan needs to say how an older backend's reply is simulated. Either use a transport stub as in tests/test_backend_client.py, or add an explicit opt-out from recording for that one reply.

**M2. Decisions › D2 and Assumptions: normalization drift can cause a permanent `idempotency_conflict`, not "only a second job". The key claim is also tested only against our own fake.**
- Assumptions says: "a later change there would only cost a second job, never a wrong one." That holds only when our normalization is no more aggressive than the backend's.
- If ours merges two links the backend keeps apart, both get the same key with different fingerprints, and the backend answers `409 idempotency_conflict`.
- `resubmit=true` doesn't escape that. Without a reuse scan, `after` starts as None, so the first key is the same conflicting one. The chain only advances on a *replayed failed* job (tasks/transcribe.py:280).
- The existing `CODE_ACTIONS["idempotency_conflict"]` then tells the agent to "call transcribe_media again with resubmit=true" (results.py:77-80), which is wrong for a link. Decision-log D2 also claims "no `idempotency_conflict` in practice" (docs/decision-log.md:24), which would no longer hold.
- R2's first scenario (capitals plus `#fragment` gives one job) depends on the backend fingerprinting the *normalized* URL. The notes only say "with the resolved engine and parsed fields" (notes.md › D2) and never state it outright.
- Task 3.1 says to test "against the backend's cases in notes.md#d2", but notes.md#d2 lists rules, not cases or examples.
- The only end-to-end test is the fake this plan writes. The live run (notes.md › Live; task 5.1) repeats the *same* link, not a variant.
- Fix:
  - Correct the Assumption.
  - Add a link-specific `idempotency_conflict` next action.
  - Record the backend's actual test cases in the notes.
  - Have the live run repeat with a variant (host in capitals, fragment added).

**M3. Assumptions ("Not `security`") vs R9: signed-link secrets go to every read-scope client.**
- R9 treats a link's query as secret ("signed links carry secrets in the query"), and the live record must never hold it (notes.md › Live).
- D3 and R6 put `source.url`, "the link as submitted" with its query, into every job view, including `list_transcriptions`' compact items.
- Over HTTP every client shares one backend key and sees every transcription (tasks/discovery.py:232-233, `shared_visibility`; auth.py:32-43 gives `list_transcriptions` only `read` scope). Any read-only token can therefore read another client's signed URL, which is a bearer credential to the media.
- Filenames are shown the same way, but they don't grant access.
- Fix: decide this explicitly, e.g. show the link without its query or userinfo in views, or keep the full link only in the reply to the submitter. Reconsider whether the `security` trigger applies.

**M4. Requirements › R4 (scenarios 2-3) needs mechanisms no task names.**
- R4 wants a pre-send `enabled: false` refusal to be `conflict` with backend code `ingestion_disabled` and a `transcribe_media` next action. A backend `409 ingestion_disabled` must give "the same" reply.
- `TaskError` carries no backend code (tasks/common.py:15-21). `tool_errors` only sets `backend_code` for a `BackendError` (results.py:150-156).
- A backend 409 with no `CODE_ACTIONS` entry gets the generic "Read the message, then call again." (results.py:43, 153).
- Task 1.1 only adds `ingestion_disabled` to `CODE_CATEGORIES`. Task 3.2 says only "the capability refusals".
- Fix: name an `ingestion_disabled` entry in `CODE_ACTIONS` (which also appears in the generated code table, scripts/gen_contract_docs.py:197). Raise the pre-send refusal as a `BackendError(CONFLICT, code="ingestion_disabled")`, or extend `TaskError`.

**M5. Decisions › D6 contradicts the published versioning rules.**
- D6 rejects `0.2.1` because "it adds a tool". docs/tool-contracts.md:224 says the opposite: "A patch release (`0.2.x`) adds or fixes: a new tool, a new optional output key, or a fix".
- The real reason for a minor release is the nullable `filename`/`size_bytes`/`sha256`, which "What changes" marks **BREAKING**. The rules at docs/tool-contracts.md:227-228 list "a tightened type" as breaking but not a widened output type, and say "A fix may loosen a schema" in a patch.
- For a public-contract plan, D6 should give the widened output types as its reason. Task 4.1/4.2 should also update the Versioning section so a nullable output field is listed as minor (breaking).

### Nits

- Phase 01 › 2.1 / R6: `list_transcriptions` builds its text line from a dict, `({item['source']['filename']})` (features/list_transcriptions/tool.py:48). A downloading URL job prints "(None)", and strict mypy won't catch it because the item is `dict[str, Any]`, which weakens the Risks mitigation "strict mypy over the nullable types".
- R6: no scenario covers `get_transcript` (`TranscriptSource.filename`, tasks/transcripts.py:113) or `get_artifact` (`default_name`, tasks/artifacts.py:53) on a complete URL job. These are the two filename users after completion, and both rest on an unverified backend claim ("the backend names the file from the media's title").
- Phase 01 › 3.1: sharing the resend and chain rules means refactoring `_submit_file`/`find_or_submit` (tasks/transcribe.py:139-285), which are tied to multipart uploads and spooled HTTP uploads. The resend error also hard-codes "Call transcribe_media again" (line 181). The task's Verify should rerun the existing transcribe_media and spool tests.
- Requirements › R7: the plan doesn't say how `resubmit_hint` (tasks/status.py:39-43), which says "the same file", becomes URL-aware. The other `FAILURE_ACTIONS` texts (e.g. `media_invalid` "convert it, then submit the fixed file") stay file-centric for URL jobs.
- Phase 01 › 2.1: "`url_ingestion` in `describe_backend`" doesn't say whether the key is null or omitted against an older backend; `DescribeBackendReply` (replies.py:372-384) needs one shape.
- Notes › Breakage: the 503 from `from-url` has no code named. tests/test_backend_client.py:138-142 forces every pinned `ErrorCode` into `CODE_CATEGORIES`, but task 1.1 names only `ingestion_disabled`. An unmapped new code defaults to `conflict` (backend/errors.py:110).
- Phase 01 › 4.2: docs/decision-log.md isn't updated. Its convention records each plan's decisions (decision-log.md:3-5), and its D2/D3 text becomes partly outdated for links.
- Plan › Phases table: "0/10" tasks, but the phase lists 12 (1.1-5.2).
- Phase 01 › 1.1: "every place that names `7b50f16`" includes `PIN_SHA256` in tests/test_contract.py:24 and docs/reference-extraction.md:10,21, which also need the new pin. docs/baseline-status.md is a historical record and should stay as is.

### Files referenced
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/plan.md
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/phases/01-url-jobs-and-transcribe-url.md
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/notes.md
- /home/geo/develop/mx-transcription-mcp/tests/conftest.py
- /home/geo/develop/mx-transcription-mcp/tests/fake_backend/app.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/transcribe.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/status.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/common.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/results.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/backend/errors.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/discovery.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/list_transcriptions/tool.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/artifacts.py
- /home/geo/develop/mx-transcription-mcp/docs/tool-contracts.md
- /home/geo/develop/mx-transcription-mcp/docs/decision-log.md
