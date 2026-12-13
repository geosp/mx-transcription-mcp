## Phase 03 implementation review (failure lens), diff b4809e2..working tree

I found one Major and ten Nits, and no Blockers. R13 holds: `test_the_page_matches_the_code` re-renders the page from `replies.output_schema`, `Category`, `CODE_CATEGORIES`, `NEXT_ACTIONS`, `SERVER_ERROR` and `SERVER_ERROR_ACTION`, so any drift fails it. R15's version check is already pinned at `tests/test_tool_contracts.py:227` (from phase 02), and `pyproject.toml` reports 0.2.0. R12 holds in CI. The Major is about the live runbook in this diff (task 3.1): with the media it names, it cannot pass.

### Units traced (awaits and side effects, in order)

**1. `contract_client.py` `run()` → `lifecycle()`**
1. Makes a temp output dir and prints the record header.
2. `async with client`: starts the stdio server subprocess, or runs the HTTP initialize.
3. `list_tools`, then one `search_tools` per tool in dynamic mode.
4. `describe_backend`.
5. Submit:
   - stdio: `transcribe_media(path)` twice. Each creates a backend job, or reuses one (`tasks/transcribe.py:241-249`).
   - HTTP: `transcribe_media(file_names)` creates an upload grant in server memory, then two PUTs. Unspooled uploads, the default (`config.py:82-87`), stream to the backend under a per-link key (`transfer_routes.py:320`, `transcribe.py:67-73`). Then a `check_upload` loop, bounded only by link expiry (`links.py:72-80`).
6. `get_work_status(wait_s=30)` loop, bounded by `--wait-limit-s`.
7. `list_transcriptions`.
8. Two cursor loops over `get_transcript`.
9. `get_artifact`: over stdio the server writes the SRT into the temp dir; over HTTP it makes a download grant and the client GETs it.
10. `wait` on the broken job.
11. `get_transcript` on the broken job (`not_ready`, `tasks/transcripts.py:95-97`).
12. Leaves the client (stops the server), prints the Result line, removes the temp dir.

**2. Live runbook** (demo `README.md` step 3)
1. Truncates the record and writes the header.
2. Two stdio runs, each appended through `sed`.
3. `mkdir`, exports the token, writes `tokens.json`.
4. Per mode: starts the server in the background, polls with curl, appends the client run, kills the server.

**3. `gen_contract_docs.main`**
- Reads the page, finds the generated part by regex, renders, compares, then `write_text`.

**4. `test_the_client_runs_its_lifecycle`**
- Starts the fake under uvicorn, starts `serve_http` (HTTP case), then runs the client with `subprocess.run(timeout=180)`.

### Major

**M1. The live check cannot reach "0 failed check(s)" with mercado.wav, because the segments check needs more than 5 segments.**
- **Where:** `docs/demos/2026-12-12-typed-contract-client/contract_client.py:68` (`SEGMENTS_PER_PIECE = 5`) and `:226` (`pieces > 1`); demo `README.md:60,65,104`.
- **Concerns:** task 3.1, R12 (its live check), notes.md#live.
- **Scenario:**
  1. The owner runs step 3 with `--media $MXT_DEMO_MEDIA/mercado.wav`.
  2. The real backend transcribed this file into 4 segments last time: `docs/demos/2026-12-10-real-backend-run-after-fix.md:77`, "language es, 21.932188 s, 4 segments, 53 words". That run used `language=es` with word timings; detecting the language of the same 22 s of audio should not push the count past 5.
  3. `get_transcript(mode="segments", limit=5)` returns all 4 segments with no `next_cursor`, so `pieces == 1`.
  4. "segments: 1 pieces … hold all 4 segments" is marked FAIL in all four cells.
  5. Step 5 ("Each of the four runs must end with `0 failed check(s).`") can't be met. The owner has to edit the client or change the media, and the committed record then no longer matches the code that was reviewed.
- **Also:** the flag help asks for "a short audio or video file" (`:365`; README `:31`), but the checks quietly need more than 5 segments and more than 200 characters.
- **Test that exposes it:** run `test_the_client_runs_its_lifecycle` with `fake.segment_count = 4`, the live media's count. It fails today. A smaller first-piece limit (for example 2) would make the check independent of media length.

### Nits (location, what, why)

- **Job reuse on re-runs.** `tasks/transcribe.py:241-249` (`find_or_submit` returns an identical job with `reused=True`) means the stdio-dynamic cell, and both stdio cells on any re-run of the runbook (likely after M1), never submit or wait: they only read finished jobs. The record doesn't flag `reused True`. It's a Nit because HTTP cells still submit fresh jobs (per-link key, unspooled by default), and they use the same job-view models.
- **Crash path.** `contract_client.py:346-350` catches only `ToolFailed`, `LookupError` and `ValidationError`. A stdio server that exits at startup, an HTTP 401, or an httpx error during a PUT or download escapes `run()`. The record then has no FAIL line and no Result line, and an unredacted traceback goes to stderr. The runbook pipes through `sed` without `pipefail` (README `:71,87`), so the exit status 1 is lost. It's a Nit because step 5 makes the owner look for the final line.
- **Stale HTTP server.** README `:80-88`: after a Ctrl-C, the background server can stay on port 8331. On a re-run:
  - the new server fails to bind, and the error goes only to the log file;
  - the curl readiness loop (`:84`, no `-f`) accepts the old server;
  - the old server reloads the new `tokens.json` (`auth.py:82-91`) and serves old code while the header names the new HEAD.
  
  It isn't silent, because the client's mode check fails the other mode's cell. But the runbook has no trap and no check that the port is free.
- **Upload loop with no deadline.** `contract_client.py:207-209` ignores `--wait-limit-s`. A PUT refused before the name is used up (413 on Content-Length at `transfer_routes.py:300`, 409 busy, a spooled disconnect) keeps the name pending. The client then polls until the link expires (900 s) and stops on a `KeyError`. The cursor loops (`:220-225`, `:234-243`) have no iteration bound either. In CI this shows up as the 180 s subprocess timeout with no record.
- **Non-atomic page write.** `scripts/gen_contract_docs.py` `main()` uses `PAGE.write_text`. A kill mid-write truncates the page; the re-run then says "no generated part between the markers" and exits 1 instead of repairing it. It's a Nit because the page is tracked in git.
- **Redaction edge cases.** `contract_client.py:102` redacts `folder.resolve()`, so a server-reported path that wasn't resolved (a symlinked TMPDIR, macOS `/var` → `/private/var`) leaks. `:111` with `HOME=/` would replace every `/`. Linux CI is unaffected.
- **Temp paths checked in stdout only.** `tests/test_contract_client.py:100-104` checks stdout for temp paths but stderr only for secrets and link tokens. Task 1.1 says "finds no token, key or temp path in its output". It's a Nit because the record is stdout.
- **Tool coverage.** R12 says "every service tool", but the client discovers and calls 7 (`:57-61`) and never calls `cancel_transcription`, `delete_transcription` or `configure_engines`. R12's scenario doesn't require them, and phase 02's contract tests cover them.
- **Release date.** `CHANGELOG.md` "## 0.2.0 · 2026-12-13" dates a release whose tag (task 4.2) waits for the merge, so the date goes stale if it's tagged later.
- **Example port.** `contract_client.py:28,364` use port 8090; demo `README.md:30,81` use 8331.

### Files referenced
- docs/demos/2026-12-12-typed-contract-client/contract_client.py
- docs/demos/2026-12-12-typed-contract-client/README.md
- docs/demos/2026-12-10-real-backend-run-after-fix.md
- tests/test_contract_client.py
- scripts/gen_contract_docs.py
- src/mx_transcription_mcp/tasks/transcribe.py
- src/mx_transcription_mcp/files/transfer_routes.py
- src/mx_transcription_mcp/files/links.py
- src/mx_transcription_mcp/auth.py
- src/mx_transcription_mcp/config.py
- CHANGELOG.md
