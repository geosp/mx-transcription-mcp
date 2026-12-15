## Review: transcribe_url plan (`/home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/`)

**Overall:** The plan fixes the root cause, and new code goes where similar code already lives. I found four Major problems and three Nits. None is a Blocker.

- **Root cause:** Fixed at the source. The breakage comes from the strict `Source` model (`src/mx_transcription_mcp/backend/models.py:132-138`) and the reply models that copy it (`replies.py:178-188`, `replies.py:498`). D3 widens both, and the tool goes into `tasks/` and `features/` next to `transcribe.py`.
- **Weak spots:** The link normalization, the resubmit chain, and what Rollout leaves out.

### Major

**M1. Without a reuse scan, `resubmit=true` stops working after three failures, and the next action keeps telling the agent to resubmit**
- **Where:** Decisions › D2, Requirements › R3, Requirements › R7; phase task 3.1.
- **Problem:** Task 3.1 reuses `tasks/transcribe.py`'s chain rules. In `find_or_submit` (`src/mx_transcription_mcp/tasks/transcribe.py:240-283`) the chain for a file starts from the newest failed job that the reuse scan finds (`after = existing.id`, line 246). With D2's "no reuse scan for links", `after` always starts as `None`. Each call therefore walks from the base key, and the walk stops after `RESUBMIT_CHAIN = 3` (line 50):
  - The base key replays failed J0.
  - `after:J0` replays failed J1.
  - `after:J1` replays failed J2.
  - The loop ends and returns J2 with `replayed: true` (line 279-283).
- **Effect:** After a link fails three times, `resubmit=true` never makes a new job. `media_unavailable` can be transient, so three failures in a row is realistic. R7's hint still says "submits a new job", so an agent following it loops forever. Every resubmit also costs up to three POSTs. D2's stated cost ("a job another client made with a different key isn't reused") doesn't mention this.
- **Fix:** Find the newest failed job for the link another way, for example a scan matching `source.url` plus `fields.matches`. Or document the cap and change the hint once the chain is exhausted.

**M2. Mirroring the backend's URL normalization is the plan's main risk, nothing checks it against the real backend, and when it drifts the result is a 409, not "a second job"**
- **Where:** Summary, Assumptions, Risks (first bullet), Decisions › D2, Requirements › R2.
- **What the plan says:** Assumptions says drift "would only cost a second job, never a wrong one". Risks says "Mitigation: one function mirroring `normalize_submission_url`, tested against the backend's cases".
- **The other direction is worse.** The plan only covers our function separating what the backend merges. If it merges what the backend keeps apart, two different requests get the same key with different fingerprints, and the backend answers `409 idempotency_conflict` (notes.md#d2). That code's next action tells the agent to "call transcribe_media again with resubmit=true" (`src/mx_transcription_mcp/results.py:79-82`), which is the wrong tool, and the plan doesn't change it.
- **The mitigation doesn't test the backend:**
  - The unit tests check our function against cases copied by hand into notes.md.
  - The fake backend's normalization is written by the same author.
  - The live run (notes.md#live) only repeats the identical link, not R2's capitalised-host / `#fragment` variant.
  - Nothing confirms the backend fingerprints the *normalized* URL. notes.md only says "with the resolved engine and parsed fields".
- **Simpler option:** Derive the key from `url.strip()`, the same string the backend stores as `source_url`.
  - An identical repeat or a lost-reply retry still converges on one job.
  - A different spelling of the link makes a second job, but never a 409.
  - The whole normalization function, its tests and the main risk go away.
  - Cost: R2's capitalised-host / `#fragment` case would make two jobs. That case is a need the plan invents; agents repeat the string they were given.
- **Either way:** Update the `idempotency_conflict` action so it names the tool that was actually called.

**M3. Rollout doesn't say what to do while v0.2.0 is still deployed against a backend that can already make URL jobs**
- **Where:** Rollout & rollback.
- **What the plan says:** "the same backend change also breaks v0.2.0 as soon as one URL job exists" (Summary). Rollout only says "Deploy `0.3.0` against mx-transcription `c173370` or later".
- **Problem:** The backend has already shipped. Any client with the backend key can create a URL job now. One such job breaks v0.2.0's `list_transcriptions`, quietly stops its reuse scan, and makes its waits run to the deadline (notes.md#breakage).
- **Fix:** Rollout should state the order:
  1. Keep the backend's fetcher off (`url_ingestion.enabled: false`) until 0.3.0 is deployed, and turn it on afterwards.
  2. If the fetcher is already on, deploy 0.3.0 before anyone submits a link.
- **Rollback:** "fix forward" is honest. It should also say that rolling back means switching the fetcher off again, and that v0.2.0 stays broken while any URL job is still on the backend.

**M4. Signed-link secrets: hidden from logs, but shown to every reader**
- **Where:** Requirements › R9, Requirements › R6, Requirements › R7, Decisions › D3.
- **Contradiction:** R9's reason is "signed links carry secrets in the query", and the live record "never holds the link's query" (notes.md#live). Yet:
  - D3 and R6 put the full `source.url` into every job view, including `list_transcriptions`' compact view.
  - R7 puts "the same link" into the next-action text.
- **Exposure:** Any HTTP token with only read scope then sees other users' signed-link tokens. `discovery.py:225-226` already says all clients share one backend account and see every transcription; that doesn't reach credentials.
- **Fix:** Pick one and write it down as a decision.
  - Option 1: show the link without its query in replies; the hint can say "the same link" without repeating it.
  - Option 2: accept the exposure explicitly.

### Nits

- **Phase 01 task 1.2 / R4 – an absent `url_ingestion` fails the fake's own check.** Every fake reply is validated against the single pin when each test finishes (`tests/conftest.py:119-127`), and at `c173370` `Capabilities.url_ingestion` is required (notes.md#breakage). So the "absent" case can't pass task 1.2's "teardown validation passes" check. It needs an opt-out or a separate route.
- **Phase 01 task 1.1 – moving every `7b50f16` mention changes the generic message.** Rewriting "every place that names `7b50f16` as the minimum" would change the generic `backend_incompatible` next action (`results.py:57-59`) to `c173370` for all tools. That contradicts Rollout's "Against an older backend every tool keeps working". Only `transcribe_url`'s refusal should name `c173370`.
- **plan.md › Phases – task count is wrong.** The table says "0/10", but the phase file lists 12 tasks (1.1–5.2).

### Rollout coverage

- **Deploy order:** Missing (M3).
- **Data migration and backfill:** Correctly none; the server keeps no state.
- **Undo path:** Stated ("fix forward" once a URL job exists). It should add switching the fetcher off.
- **Risk mitigations:** Risk 1's doesn't work as written (M2). Risks 2 and 3 are reasonable: `scrub` drops URLs (`backend/errors.py:81-85`), and `job.error.message` is already scrubbed (`tasks/status.py:156`).
