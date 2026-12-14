## Review of the transcribe-url plan (phase 01)

The plan's claims about this repository hold up. Its central breakage analysis is correct:
- `Source` requires `filename`, `size_bytes` and `sha256` (`backend/models.py:137-143`).
- `parse_reply` turns a mismatch into `backend_incompatible` (`backend/client.py:340-348`).
- `find_identical` swallows `BackendError` and returns `None` (`tasks/transcribe.py:118-121`).
- `list_transcriptions` reads the source as a dict (`features/list_transcriptions/tool.py:48`).
- `default_name` uses `job.source.filename` (`tasks/artifacts.py:53`).
- The reply models `JobSource`, `FullJobSource` and `TranscriptSource` are typed as files (`replies.py:175-188`, `495-498`).
- `ingestion_disabled` is not yet in the pin's `ErrorCode` enum (`tests/contract/openapi.json`).

Reuse is good: the plan shares the scan, resend and chain code in `tasks/transcribe.py` and reads capabilities through `check_submission` (`tasks/discovery.py:200`). There are no ADRs or guidance files, so I judged it against the repository's own conventions. I could not check the notes' claims about mx-transcription `c173370` (the `from-url` route, `normalize_submission_url`, `url_fingerprint`, `FETCHER_URL`) because that code is outside this repository.

### Major

**M1 · Phase 01 › tasks 1.1 → 1.2: task 1.1's own Verify can't pass until task 1.2 is done.**
- Task 1.1 moves the pin and says "Verify: `tests/test_contract.py` ... pass on the new pin".
- The notes say the new pin makes `Capabilities.url_ingestion` required (notes.md#breakage: "`Capabilities.url_ingestion` became required").
- The fake backend's capabilities reply has no `url_ingestion` (`tests/fake_backend/app.py:504-515`).
- Every fake reply is checked against the pin, both in `test_every_fake_reply_validates` (`tests/test_contract.py:150-153`) and when each test ends (`tests/conftest.py:124-127`).
- So after 1.1 alone, every test that reads capabilities fails until task 1.2 updates the fake. If `SourceOut.url` is a required key in the new pin, every job reply fails too.
- Fix: move the fake's `url_ingestion` and `source.url` fields into 1.1, or merge the two tasks' Verify steps.

**M2 · Decisions › D7, and task 4.1: D7 misreads the contracts page, and the page would end up contradicting itself.**
- D7 rejects `0.2.1` because "the page allows a patch to add a tool, but not to widen an output type".
- The page says the opposite. Its patch rule reads: "A fix may loosen a schema so the server stops refusing a real reply" (`docs/tool-contracts.md:224-226`). Its fix-forward section reads: "The fix goes forward in a `0.2.x` patch that loosens the reply model" (`docs/tool-contracts.md:265-267`).
- Task 4.1 only adds "the widened-output rule to its Versioning section". It doesn't change those two passages, so the published contract would call widening both minor and patch.
- The page header also still says "It applies to release `0.2.0` and later `0.2.x` releases" (line 8), and "Upgrading" has no "From 0.2.0" entry. No task updates either.
- Fix: correct D7's rationale, and have task 4.1 amend the patch rule, the fix-forward and rollback section, the header, and add an upgrade note.

**M3 · Requirements › R4 scenario 1, task 3.2, task 1.1: the prescribed error path gives the wrong next action.**
- R4 says the call "fails `backend_incompatible`, naming mx-transcription `c173370`".
- Task 3.2 says the capability refusals are "raised as backend errors". Task 1.1 says "the general `backend_incompatible` action keeps `7b50f16` as the minimum".
- A `BackendError` without a code gets `NEXT_ACTIONS[BACKEND_INCOMPATIBLE]` (`results.py:153`), which says "The operator must run mx-transcription at commit 7b50f16 or a compatible later version" (`results.py:59-61`).
- That tells the operator to run the very version that lacks link support. The plan doesn't say where `c173370` appears, so R4 can't be tested as written.
- Fix: raise a `TaskError` with its own `next_action` naming `c173370`, and state that in task 3.2.

### Nits

- **Phase 01 › task 3.3 / R10:** over HTTP, `refuse_local_path` runs first (`features/transcribe_media/tool.py:111`) and gives a different next action, and `check_media_name` refuses a link in `file_names` because of the `/`. The link check has to come first; the task doesn't say so.
- **Decisions › D5 / task 3.1:** `Outcome.found()` always adds `uploads` (`tasks/transcribe.py:94-101`). If `submitted_view` is reused as is, the forbid-extra `TranscribeUrlReply` will refuse the reply. The plan should say how the shared outcome drops `uploads` and `warnings`.
- **Phase 01 › task 3.1:** `find_identical` has a third caller that the generalization must keep working, `check_upload` (`features/check_upload/tool.py:76`). The Risks section and task 3.1 name only file and spooled submissions.
- **Requirements › R7 scenario 2 / D2:** once a URL job's download lands it has a `sha256`, so the file reuse scan (`tasks/transcribe.py:123`) and `check_upload`'s settle step can return a URL job for identical bytes. The plan doesn't say whether that is intended.
- **Requirements › R4 scenario 3:** "the reply is the same as for `enabled: false`" can't hold word for word, because the backend's 409 detail differs from a local message. It should say the same `error.code`, `backend_code` and `next_action`.
- **Requirements › R2 scenario 2:** "when it is retried" is ambiguous. A retry by the agent hits the scan and returns `reused: true`. Only the server's own resend, or a run with the scan off (as in `tests/test_tools.py:354`), gives `replayed: true`.
- **Requirements › R5:** say that the 2048-character limit applies after trimming, as the backend's does (notes.md#d2). Otherwise a padded link the backend would accept gets refused here.
- **Phase 01 › task 1.1:** add tests modeled on `test_submission_fields_validate` and `test_the_idempotency_key_fits_the_pinned_header` (`tests/test_contract.py:58-100`) for the `FromUrlRequest` body and the `from-url` key.
- **Phase 01 › task 3.1 / R12:** extend the existing leak test, which captures logs at DEBUG for every logger (`tests/test_guards.py:85-117`, `tests/test_http.py:555-597`). A unit-level log capture of the tasks module alone misses other loggers.
- **Phase 01 › task 3.2:** `TOOL_MODELS` lives in `scripts/gen_contract_docs.py:47`, not beside `TOOL_SCOPES` in `auth.py`. `tests/test_tool_contracts.py:58` `reply_models()` and the `tests/test_tools.py:83` tool set also need `transcribe_url`.
- **Phase 01 › tasks 1.1 and 3.1:** `SERVER_ERROR_ACTION` (`results.py:97-101`) names only `transcribe_media` and `cancel_transcription` as calls to check before retrying, and no task adds `transcribe_url`. `CODE_ACTIONS` is also printed as a fixed table (`scripts/gen_contract_docs.py:197`), so a tool-specific `idempotency_conflict` action has to keep that table generating.
- **Impact:** `uv.lock` also records version `0.2.0` (`uv.lock:702`). CI runs `uv sync --locked` (`.github/workflows/ci.yml`), and the 0.2.0 bump changed both files together (commit `c81ca4a`).
- **notes.md#breakage / Summary:** "a wait runs to its deadline" is wrong. `wait_for_job` reads the job with `get_job` first (`backend/sse.py:63`), so a wait on a URL job fails `backend_incompatible` at once rather than running out.
- **notes.md#breakage:** nothing in the notes backs the job failure codes `media_unavailable` and `media_too_large` (tasks 2.1 and 2.2). The notes list only `ingestion_disabled` as new, and the pin's `JobErrorOut` description names only `media_invalid` and `engine_rejected`.
- **Phase 01 › task 4.1:** an example reply for `TranscribeUrlReply` on the contracts page is needed, because `test_every_example_reply_meets_its_schema_and_model` (`tests/test_contract_docs.py:100-102`) requires one per model. The task doesn't list it.

### Files referenced
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/plan.md
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/phases/01-url-jobs-and-transcribe-url.md
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/notes.md
- /home/geo/develop/mx-transcription-mcp/tests/fake_backend/app.py
- /home/geo/develop/mx-transcription-mcp/tests/conftest.py
- /home/geo/develop/mx-transcription-mcp/tests/test_contract.py
- /home/geo/develop/mx-transcription-mcp/docs/tool-contracts.md
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/results.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/transcribe.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/transcribe_media/tool.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/check_upload/tool.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/backend/sse.py
- /home/geo/develop/mx-transcription-mcp/scripts/gen_contract_docs.py
- /home/geo/develop/mx-transcription-mcp/uv.lock
