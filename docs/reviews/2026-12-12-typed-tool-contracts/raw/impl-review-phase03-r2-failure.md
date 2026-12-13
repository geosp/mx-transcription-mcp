## Phase 03 implementation review (failure lens), diff b4809e2..a9d1e18

**Verdict: 1 Major, 8 Nits, no Blockers.** Under this lens R13 and R15 hold. R12's client recovers from most interruptions. The exception: over stdio it reuses jobs an earlier run left behind, and two of those cases break a re-run. Nothing in CI runs the client twice against the same backend, so no test reaches any re-run path.

### Units traced (awaits and side effects, in order)

**1. `contract_client.py` `run()` → `lifecycle()` → `cancel_delete_configure()`**
1. Makes a temp output folder and the redactor (`:430-435`).
2. Builds the `Client` with no per-request timeout (`:437,439`).
3. `async with client` (`:442`): over stdio it starts the server as a subprocess (`:414-426`); over HTTP it initializes the session.
4. `discover` (`:151-173`): `list_tools`, plus one `search_tools` per tool in dynamic mode.
5. `describe_backend` (`:371`). `default_engine` comes from `api.engines()` (`tasks/discovery.py:244,256`).
6. Submit the good and the broken file:
   - stdio: two `transcribe_media(path)` calls (`:223-230`). Each goes through `find_or_submit` (`transcribe.py:225-285`), which takes the newest identical job of any status (`:122-124`) and returns it unless it failed and `resubmit` is set (`:247-249`). Otherwise it submits under a key built from the SHA-256 and the settings (`:59-64`).
   - HTTP: `transcribe_media(file_names)` puts a link in server memory (`links.py:122-161`). Two PUTs follow, each under a per-link key (`transcribe.py:67-73`). Then `poll(check_upload)`, whose server-side loop is bounded by `wait_s` and the link's expiry (`check_upload/tool.py:59-66`).
7. `wait` → `poll` (`:205-220`) → `get_work_status`, bounded by `wait_for_job` (`sse.py:43-86`).
8. `list_transcriptions`, then the segments and text cursor loops (`:256-299`, capped at 1000 pieces).
9. `get_artifact`: over stdio the server writes the SRT into the temp folder; over HTTP it makes a download link and the client GETs it.
10. `wait` on the broken job, then `get_transcript` on it (`not_ready`).
11. `cancel_delete_configure` (`:317-358`):
    - finds the optional tools;
    - submits a third job (`formats=["json"], resubmit=True`);
    - `cancel_transcription(wait_s=30)`: `cancel_job`, then `wait_for_job`;
    - `delete_transcription`, a DELETE;
    - `get_work_status`, where a 404 reads as `not_found` (`status.py:232-236`);
    - `configure_engines`: a GET of the engines, then a PATCH with no compare (`admin.py:33-45`).
12. Leaves the client, prints the Result line and removes the temp folder.

**2. Live runbook** (demo `README.md:67-128`)
1. Truncates `$REC`.
2. Two stdio runs.
3. `mkdir /tmp/mxt-contract`, exports the token, writes `tokens.json`.
4. `trap INT`, then per mode: port check, server in the background, readiness loop, client run, `kill` and `wait`.
5. `trap - INT`, then the leak check.

**3. `gen_contract_docs.main`** (`:217-233`): reads the page, renders, compares, `write_text`. The non-atomic write is already accepted as I72.

**4. `test_the_client_runs_its_lifecycle`**: a fresh fake and an in-process HTTP server per test (`test_http.py:109-118`), and the client as a subprocess with a 180 s timeout.

### Checked and holding
- **A key whose job was deleted.** A stdio re-run sends the third job under the same key after the previous run deleted that job. Both the real backend and the fake make a new job then (`docs/baseline-status.md:140`; `tests/fake_backend/app.py:723`).
- **The gone job reads `not_found` on the real backend too.** The client reads it with `wait_s=0`, so a 404 reads as `not_found` (`status.py:232-236`), never `deleted`. `deleted` comes only from a wait.
- **`poll` can't spin.** `check_upload` and `get_work_status` both honor `wait_s`.
- **Segment indexes start at 0 on the real backend** (`docs/demos/2026-12-10-real-backend-run-after-fix.md:83`).
- **Links don't pile up.** Only open links count toward `links_per_client` (`links.py:139-145`), and each runbook HTTP cell starts a fresh server.
- **`scripts/` isn't in the wheel** (`pyproject.toml:40-41`, `uv_build` with `module-name` set).
- **Failures are recorded.**
  - A failure before any state exists ends in a FAIL line and the Result line (`:450-451`), and a test covers it (`test_contract_client.py:161-167`).
  - A death after the last write leaves no Result line, and `pipefail` prints FAILED.
  - A lost PATCH, cancel or delete reply comes back as `outcome_unknown` and is recorded as a FAIL.

### Major

**M1. Over stdio, a failed or cancelled main job from an earlier run is reused, so re-running the client reports the old failure again instead of transcribing.**
- **Where:** `docs/demos/2026-12-12-typed-contract-client/contract_client.py:379` and `:226`. The main submission passes no `resubmit`.
- **Concerns:** R12, task 3.1, and new evidence on I70.
- **Scenario:**
  1. In a runbook run, a cell's `mercado.wav` job fails for a passing reason: a worker restart, or `engine_unavailable` while the model loads. Take the http-dynamic cell, the last one to make a main job.
  2. The owner re-runs the runbook to get a clean record.
  3. stdio-eager calls `transcribe_media(path=mercado.wav)`. `find_identical` returns the newest job with the same bytes and settings, whatever its status (`src/mx_transcription_mcp/tasks/transcribe.py:122-124`). Here that is the failed HTTP job, which hides older complete ones.
  4. Without `resubmit` it is reused (`transcribe.py:247-249`).
  5. `wait` returns `failed`, giving "FAIL: <ref> is failed". Then `get_transcript` gives `not_ready` and the cell stops (`:380-388`). No artifact, cancel, delete or configure check runs. stdio-dynamic does the same.
- **Wrong outcome:**
  - The re-run's record charges a previous run's failure to this run.
  - Re-running only the stdio loop never recovers.
  - A full re-run recovers on the run after next, and only because its HTTP cells make newer complete jobs.
  - The runbook doesn't say how to clear the failed job.
  - The client is offered as the tested recipe (`docs/tool-contracts.md:28-30`), yet it shows the trap that `docs/tools.md:118-121` documents: a failed job is replaced only with `resubmit=true`.
- **New evidence on I70:** I70 was accepted because "reusing a job is the documented idempotency". The reuse also covers failed and cancelled jobs, so re-runs don't converge.
- **Severity:** Major because it is the one case where re-running the client doesn't converge. It needs an earlier job failure; downgrade it if you judge that unlikely on the live stack.
- **Test that exposes it:** in `tests/test_contract_client.py`, run the stdio client against one fake with `fake.failing_files = {MEDIA: ("engine_timeout", "…"), "broken.mp4": …}`. Then drop the `MEDIA` entry and run again. Today the second run fails with "is failed". Passing `resubmit=True` on the main submission makes it pass; a complete job is still reused.

### Nits
- **`contract_client.py:327-343`, demo `README.md:20-23,59-60` (I70, new evidence):** over stdio, the cancel step reuses a third job that an interrupted earlier run left queued, running or complete. `resubmit` replaces only failed or cancelled jobs (`transcribe.py:247`). A complete one gets `conflict`, which is recorded as PASS "it had finished" with no cancellation tried. The client then deletes a job this run didn't make, though the README says "the job it deletes is the one it just cancelled". I70's acceptance assumed "the cancel step submit[s] fresh jobs". Fix: treat `reused` on the third submission as a FAIL, or delete it and submit again.
- **`contract_client.py:352-353` vs `:371`:** `configure_engines` sends the `default_engine` read at the start of the run. The tool PATCHes it with no compare (`tasks/admin.py:42-44`). If the backend's default changes during the run (up to three 900 s waits live), this "changes nothing" call puts the old default back on a shared backend. The check FAILs, but only after the write. Calling `describe_backend` again just before would narrow the window.
- **`contract_client.py:437,439`:** `Client(...)` has no `timeout`, and FastMCP's default is none (`.venv/lib/python3.12/site-packages/fastmcp/client/client.py:457,535-536`). A server that takes a call and never answers hangs the live run with no Result line; in CI the 180 s kill leaves no record. I55's fix bounds the loops, not single calls.
- **`contract_client.py:286,294`, unverified:** the text check needs `summary.character_count == len(joined)`. Only the fake ties the two (`tests/fake_backend/app.py:340`). The 2026-12-10 record compares the rebuilt text with the backend's text (line 159), not with `result.character_count`. If mx-transcription counts another way, every live cell fails this check, the way I51 did. Its `_summary` is outside this repo, so I couldn't check.
- **Demo `README.md:94-110`, unverified, depends on how the block is pasted:** with the INT trap set, a Ctrl-C during an HTTP cell runs the trap and aborts to the top level (bash breaks a loop on a trapped SIGINT). If the block was pasted as one input, the rest is dropped, so `trap - INT` never runs. The trap then stays in the owner's shell, and each later Ctrl-C sends SIGTERM to a stale, possibly reused PID. Running the HTTP loop in a `( … )` subshell would contain it.
- **Demo `README.md:90-93`:** `mkdir -p -m 700 /tmp/mxt-contract` leaves an existing folder's owner and mode as they are. The server re-reads `tokens.json` whenever it changes (`src/mx_transcription_mcp/auth.py:82-93`), so on a shared machine whoever owns a pre-made folder can add an all-scopes token during the run. `mktemp -d` avoids that.
- **`docs/tool-contracts.md:161-184` (task 2.2):** the page never says what a retried submission does. `docs/tools.md:227-231` does: over streamed HTTP, the default, a new link and a new upload of the same file make a new job. Say a program loses a `check_upload` result to a restart (links live in memory, `:183-184`) and uploads again through a new link: it duplicates the job. The page should say to check `list_transcriptions` first, as the `not_found` next action does (`check_upload/tool.py:52-56`).
- **`contract_client.py:252-253,375-379` (blast radius of I74):** the broken file is sent with the good one, and both refs are read. If the real backend refuses the 4 KiB MP4 head at upload, every cell stops at submit (`KeyError` or `ToolFailed`), and none of the reading, artifact, cancel, delete or configure checks run. Submitting the broken file after the main lifecycle would keep the rest of the record. A related case: two stdio runs at once share the third job's key, so one deletes it and the other's delete fails with `not_found`. The runbook runs its cells in order, so only manual parallel runs hit this.

### Files referenced
- docs/demos/2026-12-12-typed-contract-client/contract_client.py
- docs/demos/2026-12-12-typed-contract-client/README.md
- tests/test_contract_client.py
- tests/fake_backend/app.py
- scripts/gen_contract_docs.py
- docs/tool-contracts.md
- docs/tools.md
- docs/baseline-status.md
- src/mx_transcription_mcp/tasks/transcribe.py
- src/mx_transcription_mcp/tasks/status.py
- src/mx_transcription_mcp/tasks/admin.py
- src/mx_transcription_mcp/tasks/discovery.py
- src/mx_transcription_mcp/backend/sse.py
- src/mx_transcription_mcp/features/check_upload/tool.py
- src/mx_transcription_mcp/files/links.py
- src/mx_transcription_mcp/auth.py
