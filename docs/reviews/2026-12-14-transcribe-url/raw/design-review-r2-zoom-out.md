## Review: Transcribe a link the backend downloads (plan.md, phase 01, notes.md)

I checked the plan's claims about current code against `backend/models.py`, `backend/client.py`, `backend/errors.py`, `backend/sse.py`, `tasks/transcribe.py`, `tasks/status.py`, `tasks/discovery.py`, `tasks/artifacts.py`, `features/transcribe_media/tool.py`, `features/list_transcriptions/tool.py`, `features/check_upload/tool.py`, `service.py`, `results.py`, the tests and `docs/deployment.md`. The breakage analysis in notes.md#breakage is accurate:
- `Source` requires `filename`, `size_bytes` and `sha256` (models.py:138-144).
- `parse_reply` turns a mismatch into `backend_incompatible` (client.py:358-366).
- `find_identical` swallows `BackendError` (transcribe.py:118-121).
- SSE skips events that fail to validate (sse.py:105-108).

I could not check the new pin or mx-transcription `c173370` itself, because the brief kept me inside this repo. Claims about the backend's normalization, fingerprint and the `downloading` stage are taken from notes.md as written.

**1. Root cause.** It is fixed at the cause. v0.2.0 breaks because its backend client and reply models require file fields that a URL job lacks. D3 widens both layers, and R7 tests every tool that shows a job. The new tool forwards the link and does not download it, which matches issue #3.

### Findings

**Major: Rollout covers only one deployment, but stdio servers are separate copies that share the same backend.** (plan.md › Rollout & rollback, steps 1-2; Risks)
- The plan says "One URL job, from any client, breaks v0.2.0" and then only "Deploy `0.3.0`, then turn the fetcher on."
- Stdio servers are not deployed by the operator. Each user runs one from their own checkout: `uv --directory $PWD run mx-transcription-mcp` (README.md quick start). docs/deployment.md covers only the HTTP container.
- Every stdio user points at the same backend account (D6, and `server_view` "every client of this server shares one backend key", discovery.py:236).
- So after step 2, the first link submitted through the upgraded HTTP server breaks every user still on a v0.2.0 checkout:
  - `list_transcriptions` fails.
  - The file reuse scan silently stops.
  - Waits on URL jobs run out.
- Nothing in Rollout, Risks or task 4.2 (CHANGELOG "with the rollout order") says that every stdio checkout must be updated before the fetcher is turned on, or how the operator would know they have been.
- Fix: add that step to Rollout, and list "a stdio user on v0.2.0" as a risk with a mitigation. The mitigation can be "tell users and update checkouts first", or accept the risk explicitly.

**Major: R4 and D4 are not "refused before sending" in all cases, and the plan never says which check runs first.** (Requirements › R4; Decisions › D4; phase 01 › 3.2)
- The plan asks for three checks:
  - capabilities without `url_ingestion` gives `backend_incompatible`;
  - `enabled: false` gives `conflict`;
  - a live `409 ingestion_disabled` gives the same reply as `enabled: false`.
- But `check_submission` reads capabilities and engines together, and then `resolve_engine` refuses a disabled or unhealthy engine (discovery.py:176-177, 125-142).
- With the fetcher off and the engine down, the agent is told `engine_unavailable`, "Try again later". The real problem is that links can't be used at all.
- R4's scenarios don't say whether the `url_ingestion` check runs before or after the engine checks.
- Fix: in task 3.2, state that `url_ingestion` is checked on `checked.capabilities` before the engine checks (or that `check_submission` takes a hook for it), and add a test where both the fetcher and the engine are unavailable.

### Nits
- **phase 01 › 3.3 (R10):** over HTTP, `context.refuse_local_path(path)` runs first (transcribe_media/tool.py:99; service.py:69-76). A link given as `path` then gets "pass file_names instead to get an upload link", not `transcribe_url`. The link check must come before that line, which the task doesn't say.
- **Requirements › R5 / phase 01 › 3.1:** the plan doesn't say whether length is checked before or after trimming. The backend strips, then allows 1-2048 characters (notes.md#d2). Checking the raw value would wrongly refuse a 2048-character link that has surrounding spaces. A blank link is also not listed as `invalid`.
- **Decisions › D1 / phase 01 › 3.2:** tool annotations aren't specified. `transcribe_media` uses `open_world_hint=False` (tool.py:35), but `transcribe_url` makes the backend fetch from the open internet. This is part of the public contract, so the plan should set it (probably `True`).
- **Decisions › D6 / Risks bullet 2:** the plan calls a warning in the description and docs a "mitigation", but it can't stop a pre-signed URL from being shown. Read-scope tokens also see it through `list_transcriptions` and `get_work_status`. Risks should say this is an accepted risk (the owner's decision), not a mitigated one.
- **Rollout & rollback › Rollback:** it says "fix forward" once a URL job exists. There is also a way back: delete the URL jobs (`delete_transcription`, which needs the delete tools enabled). For the reuse scan alone, the problem also ends once 200 newer jobs push the URL jobs out of view. It's worth saying so.
- **phase 01 › 3.1:** generalizing `find_identical` also affects `features/check_upload/tool.py:76`, which calls it with a sha. Task 3.1 lists only the transcribe_media and spool tests as unchanged, not check_upload's.
- **phase 01 › 1.1 Verify:** there is no check that `FromUrlRequest` validates against the pin's request schema, or that URL keys fit the from-url route's `Idempotency-Key` header. Today's equivalents are `test_submission_fields_validate` and `test_the_idempotency_key_fits_the_pinned_header` (tests/test_contract.py:76, 91).
- **phase 01 › 2.1:** the `list_transcriptions` text line will print the full link, up to 2048 characters × 50 items (tool.py:48 pattern). Cutting the link short in the text line, while keeping it whole in structured content, would keep replies small.
- **Decisions › D2 (notes.md#d2):** the claim "the same text always gives ... the same fingerprint" holds only while the backend's normalization stays the same. If a later backend changes it, the same key would carry a new fingerprint. Older jobs outside the scan window would then get a lasting `409 idempotency_conflict`. Files have the same exposure through their field fingerprint, so this only needs a sentence.

**Points 2, 3 and 5:**
- **Simplicity:** no extra machinery. The URL reuse scan is justified: without it a link that failed three times could not be resubmitted, which matches transcribe.py:255-285.
- **Placement:** follows the codebase. There is a `features/<tool>/tool.py`, a task module that shares `tasks/transcribe.py`, `TOOL_SCOPES` in auth.py, and `TOOL_MODELS` in scripts/gen_contract_docs.py:47.
- **Rollout:** there is no data migration or backfill. Rollback is covered apart from the stdio gap above.

Files referenced:
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/plan.md
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/phases/01-url-jobs-and-transcribe-url.md
- /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/notes.md
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/discovery.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/tasks/transcribe.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/transcribe_media/tool.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/service.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/check_upload/tool.py
- /home/geo/develop/mx-transcription-mcp/src/mx_transcription_mcp/features/list_transcriptions/tool.py
- /home/geo/develop/mx-transcription-mcp/README.md
- /home/geo/develop/mx-transcription-mcp/docs/deployment.md
- /home/geo/develop/mx-transcription-mcp/tests/test_contract.py
