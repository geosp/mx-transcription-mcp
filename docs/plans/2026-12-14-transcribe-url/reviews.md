# Reviews · Transcribe a link the backend downloads

## 2026-12-14 · design-review · whole plan · round 1 · passed
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (round 1, rigorous: `public-contract`; reports in `docs/reviews/2026-12-14-transcribe-url/raw/design-review-r1-*.md`)
Structure check: 0 errors, 0 warnings.

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Blocker | fresh reader | D2, R2: the tool's arguments and the key's material aren't in plan.md, so the main-risk mechanism can't be checked from it | fixed: D1 lists the arguments; D2 says what the key is made of |
| F2 | Major | zoom out, codebase fit, fresh reader | D2, Assumptions, Risks: a normalization that merges links the backend keeps apart gives a permanent `409 idempotency_conflict`, not "a second job"; nothing checks it against the real backend; the conflict's next action names `transcribe_media` | fixed: D2 (the key uses the link as given, no normalization of ours, so no lasting 409), notes.md#d2; task 1.1 makes the `idempotency_conflict` action name the tool called |
| F3 | Major | zoom out, fresh reader | D2, R3: with no scan, the resubmit chain always starts from the base key and stops after 3 replays, so a link that failed 3 times can never be resubmitted | fixed: D2 keeps a reuse scan matching `source.url` exactly, so a chain starts from the newest failed job; R3's scenario covers three failures |
| F4 | Major | codebase fit, zoom out | R6, R7, R9, D3: the full link, query included, is shown in every job view to any read-scope token, while R9 treats the query as secret; `security` may apply | fixed: D6 (owner: links shown as given, the tool description and docs warn, never logged); `security` trigger added |
| F5 | Major | codebase fit | R4: no task makes the pre-send refusal carry backend code `ingestion_disabled`, or gives that code a next action (`TaskError` has no code; `CODE_ACTIONS` has no entry) | fixed: D4 and task 1.1 (`CODE_ACTIONS` entry; the refusal raised as a backend error with the code); task 3.2 |
| F6 | Major | codebase fit, fresh reader | D6: says a new tool needs a minor release, but docs/tool-contracts.md says a patch adds a tool; the real reason, widened output types, isn't given, and the Versioning section doesn't cover it | fixed: D7 gives the widened output types as the reason; task 4.1 adds the rule to the Versioning section |
| F7 | Major | zoom out, fresh reader | Rollout: no deploy order while v0.2.0 runs against a backend that can already make URL jobs (fetcher off until 0.3.0), and rollback doesn't say to turn the fetcher off | fixed: Rollout & rollback (fetcher off until 0.3.0; rollback turns it off first) |
| F8 | Major | codebase fit, zoom out | 1.2, R4: an "absent `url_ingestion`" reply from the fake breaks the pin it is validated against at teardown | fixed: task 1.2 (an older backend is a transport stub) |
| F9 | Major | fresh reader | Summary, What changes: leave out the quieter failures, that rollback is one-way, the BREAKING change, and `transcribe_media` refusing links | fixed: Summary and What changes |
| F10 | Major | fresh reader | Terms: transports, discovery modes, `check_submission`, `wait_s`/`waited_out`, ref, scope, fake backend, contract client and contracts page aren't defined | fixed: Terms |
| F11 | Major | fresh reader | Phases: plan.md neither lists the tasks nor links the phase file | fixed: the Phases table links the phase file |
| F12 | Major | fresh reader | R5 and R8 each hold several rules | fixed: R5, R6 (backend 422), R9 (search), R10 (`transcribe_media` refuses links), R11 (scope) |
| F13 | Nit | codebase fit, zoom out | Phases table says 0/10; the phase has 12 tasks | fixed: Phases table 0/12 |
| F14 | Nit | codebase fit | 2.1: `list_transcriptions` builds its line from `item['source']['filename']` (tool.py:48), printing "(None)"; mypy can't see it | fixed: task 2.1 (text lines read the typed job); R7 |
| F15 | Nit | codebase fit | R6: no scenario for `get_transcript` or `get_artifact` on a complete URL job | fixed: R7's last scenario |
| F16 | Nit | codebase fit | 3.1: sharing the resend and chain rules refactors code that spooled uploads use; Verify should rerun those tests; the resend error names `transcribe_media` | fixed: task 3.1 (generalized, not copied; existing transcribe_media and spool tests pass unchanged; the resend error names the tool) |
| F17 | Nit | codebase fit | R7: `resubmit_hint` and file-centric texts (`media_invalid`) need wording per source kind | fixed: task 2.2, R8 |
| F18 | Nit | codebase fit | 2.1: `describe_backend`'s `url_ingestion` against an older backend: null or left out? | fixed: D4 (null when the backend has none) |
| F19 | Nit | codebase fit | 1.1: every new pinned `ErrorCode` must be in `CODE_CATEGORIES` (test_backend_client.py:138-142), not only `ingestion_disabled` | fixed: task 1.1 (`ingestion_disabled` is the pin's only new code, notes.md#breakage; `test_every_documented_error_code_is_mapped` is its Verify) |
| F20 | Nit | codebase fit | 4.2: docs/decision-log.md isn't updated with this plan's lasting decisions | fixed: task 4.2 adds D2, D3 and D6 to the decision log |
| F21 | Nit | codebase fit, zoom out | 1.1: the pin also lives in `PIN_SHA256` and docs/reference-extraction.md; the generic `backend_incompatible` minimum should stay `7b50f16`, only `transcribe_url` names `c173370` | fixed: task 1.1 names `PIN_SHA256` and the docs, keeps docs/baseline-status.md, and keeps `7b50f16` as the general minimum |
| F22 | Nit | fresh reader | Readability: long sentences in Summary and Why, "the reuse scan files use", "the floor", "upload link" vs "link", R7's "that code's", facts repeated 4-5 times | fixed: Summary, Why, Terms (link vs upload link), D2, D3, R8 rewritten |
| F23 | Nit | fresh reader | Unstated: where 2048 comes from, whether the backend's 422 reason is scrubbed, why `url_ingestion` limits are shown | fixed: R5 (2048 is the backend's limit), R6 (`scrub`), Terms (`url_ingestion` limits are shown by `describe_backend`) |

After fixes: every Blocker and Major fixed; the owner chose links shown as given (F4) and asked for round 2. Structure check: 0 errors, 1 warning (plan.md 254 body lines, budget 250), kept: the extra lines are the Terms F10 asked for.

## 2026-12-14 · design-review · whole plan · round 2 · passed
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅ (round 2, rigorous: every lens; reports in `docs/reviews/2026-12-14-transcribe-url/raw/design-review-r2-*.md`)
Structure check: 0 errors, 1 warning (kept, see round 1).

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F24 | Major | codebase fit | 1.1: its Verify can't pass before 1.2; the new pin requires `url_ingestion`, which the fake's capabilities lack, and every fake reply is checked against the pin | fixed: task 1.1 gives the fake's capabilities `url_ingestion` in the same change; notes.md#brief 1.1 |
| F25 | Major | codebase fit, fresh reader | D7: misreads docs/tool-contracts.md, whose patch rule allows a new tool and a loosened schema; the page's header, patch rule and fix-forward section would contradict a minor bump | fixed: D7 (owner: `0.2.1`, per the page's patch rules; no page rewrite) |
| F26 | Major | codebase fit | R4: a code-less `backend_incompatible` gets the general action naming `7b50f16`, the version without links | fixed: R5, D4 (own next action naming `c173370`; a `TaskError`, notes.md#brief 3.2) |
| F27 | Major | zoom out | Rollout: stdio servers are separate checkouts on the same backend; turning the fetcher on breaks every user still on v0.2.0 | fixed: Rollout step 1 (every stdio checkout too), Risks, task 4.2 (docs/deployment.md) |
| F28 | Major | zoom out | R4, D4, 3.2: the order of the `url_ingestion` check and the engine checks is unstated; with both down the agent hears `engine_unavailable` | fixed: R5, R6 (before any engine check; scenario with the engine down), D4, notes.md#brief 3.2 |
| F29 | Major | fresh reader, codebase fit | Summary, Why: the three v0.2.0 failures aren't explained in plan.md, and "waits run out" is wrong: a wait on a URL job fails at once (`wait_for_job` reads the job first) | fixed: Summary, Why (each failure in one line; a wait fails at once), notes.md#breakage |
| F30 | Major | fresh reader | R3, Summary diagram: a failed or cancelled job with `resubmit=false` isn't specified | fixed: R4 (a failed job without `resubmit` is returned), diagram |
| F31 | Major | fresh reader | D2, R3: why a link failed 3 times couldn't be resubmitted without a scan needs notes.md | fixed: D2 (3 chain keys per call; the scan starts at the newest failure), Terms |
| F32 | Major | fresh reader | D2: "salted as file keys are" isn't defined | fixed: D2 (the file-key function: fixed salt, SHA-256, `mxtm1-`), notes.md#d2 |
| F33 | Major | fresh reader | R7 holds four rules; two are behaviour, not showing a job | fixed: R9 (shown), R10 (reuse scan), R11 (waits), R12 (reading) |
| F34 | Nit | fresh reader | R3, R4, R5, R11, R13 each hold two or three rules; R3 has no cancelled scenario | fixed: R3/R4, R5/R6 split; R3 has a cancelled scenario; R7, R16 and R18 are one rule each |
| F35 | Nit | fresh reader | Terms: pin, spooled submission, uncoded 5xx, live run, next action, `file_names`, text vs structured reply, who runs the backend's fetcher, `TranscribeMediaLocalReply`, the owner | fixed: Terms (owner, pin, reply, next action, backend code, resend, live run, upload link and `file_names`); D5 no longer names the model |
| F36 | Nit | fresh reader | Readability: long sentences in D1, D2, D4, D6, D7 and the Summary; D4 repeats R4; repeated facts; Risks cites "task 3.1" without the phase | fixed: D1, D2, D4, D6, D7 and the Summary rewritten; D4 no longer repeats R5/R6; Risks cites phase 01 |
| F37 | Nit | fresh reader, codebase fit, zoom out | R5, R2: who trims and whether 2048 applies after trimming; a blank link; R2's "retried" means the server's own resend | fixed: R7 (after trimming, 1–2048, blank), R2 (the server's own resend) |
| F38 | Nit | codebase fit, zoom out | 3.3, R10: the link check must come before `refuse_local_path` and `check_media_name` | fixed: R15 (before its other checks), notes.md#brief 3.3 |
| F39 | Nit | codebase fit, zoom out | 3.1, D5: `find_identical`'s third caller `check_upload`; `Outcome.found()` adds `uploads`; a complete URL job with identical bytes can be reused by the file scan (intended?) | fixed: task 3.1 (`check_upload` tests), notes.md#brief 3.1 (`Outcome.found()` adds `uploads` only for files); reuse of a matching URL job: accepted as intended (Assumptions) |
| F40 | Nit | codebase fit | R4: "the same reply" should be the same `error.code`, `backend_code` and `next_action` | fixed: R6's second scenario (same error code, backend code and next action) |
| F41 | Nit | codebase fit, zoom out | Tests: `FromUrlRequest` and the URL key against the pin; extend the existing DEBUG leak tests; `TOOL_MODELS` is in scripts/gen_contract_docs.py, plus `reply_models()` and the tool set in tests; an example reply on the contracts page | fixed: notes.md#brief 1.1, 3.2, 4.1 and task 0.1 (R17 at DEBUG for every logger) |
| F42 | Nit | codebase fit | `SERVER_ERROR_ACTION` and the generated `CODE_ACTIONS` table must cover `transcribe_url`; `uv.lock` holds the version too | fixed: notes.md#brief 1.1 (`SERVER_ERROR_ACTION`, `CODE_ACTIONS`), task 4.2 (`uv.lock`) |
| F43 | Nit | codebase fit, fresh reader | notes.md doesn't back `media_unavailable`/`media_too_large` (mx-transcription docs/api.md does); R8 lists `media_invalid` without saying it exists today | fixed: notes.md#breakage (mx-transcription docs/api.md); R13 says `media_invalid` exists today |
| F44 | Nit | zoom out | D1: `open_world_hint` should be true; D6 is an accepted risk, not a mitigated one; Rollback can delete URL jobs or wait out the scan window; the list text line should shorten long links; D2 should say a backend normalization change could make a lasting `409` for an old key, as for files | fixed: D1 (open world), D6 and Risks (accepted risk), Rollback (delete URL jobs; the 200-job window), R9 (links shortened in lists), Risks (normalization change) |

After fixes: every Major fixed; the owner chose `0.2.1` (F25) and no third round. The phase file gained task 0.1 (failing tests first) and notes.md an implementation brief, at the owner's request. Structure check: 0 errors, 1 warning (plan.md 284 body lines, budget 250), kept: the extra lines are the requirement splits and terms F33–F35 asked for.

## 2026-12-14 · approved · whole plan
Approved by the owner after design review round 2 passed. Phase 01 is approved with it (its design review passed).
