## Phase 03 scope review (diff b4809e2..working tree)

One Major finding and some Nits. The CI-side mechanisms hold at their promised scope:
- The docs drift test chains TOOL_MODELS to `reply_models` to what the server advertises.
- `output_schema` inlines `$ref`s, so nested fields get table rows.
- The code table is built from `Category`, `CODE_CATEGORIES` and `CODE_ACTIONS`.
- The client test runs 4 cells (stdio subprocess and HTTP/uvicorn, eager and dynamic) against fresh function-scoped fakes. The new `failing_files` field starts empty for each test.
- R15's `serverInfo.version == "0.2.0"` is already asserted at tests/test_tool_contracts.py:227.

The failure is in the live scope, which the fake doesn't reproduce.

### Major

**M1. The live run will fail its segments check on all four runs (R12; task 3.1)**
- **Where:** docs/demos/2026-12-12-typed-contract-client/contract_client.py:68 (`SEGMENTS_PER_PIECE = 5`) and :226 (`indexes == list(range(total)) and pieces > 1`). The runbook at docs/demos/2026-12-12-typed-contract-client/README.md:60 uses `--media "$MXT_DEMO_MEDIA/mercado.wav"`.
- **Scenario:** a real stack transcribes mercado.wav (22 s of Spanish) into 4 segments. `get_transcript(mode="segments", limit=5)` returns all 4 with no `next_cursor`, so `pieces == 1`. The check fails with "segments: 1 pieces of at most 5 hold all 4 segments" and each run ends "1 failed check(s)". Step 5 of the runbook ("Each of the four runs must end with `0 failed check(s).`") and the sign-off can't be met.
- **Evidence:** docs/demos/2026-12-10-real-backend-run-after-fix.md:77 records "language es, 21.932188 s, 4 segments, 53 words" for this file. The check passes in CI only because the fake defaults to `segment_count: int = 12` (tests/fake_backend/app.py:137), which gives 3 pieces. The property is tested only at the fake's size.
- **Text mode:** the same `pieces > 1` check (:244) passes here only because mercado's text (about 330 characters) is longer than `CHARS_PER_PIECE = 200`. A shorter file fails it the same way.
- **Test that exposes it:** `test_the_client_runs_its_lifecycle` with `fake.segment_count = 4`.
- **Fix options:** check `pieces == max(1, ceil(total / SEGMENTS_PER_PIECE))`, use a piece size of 1 or 2, or run lighthouse.mp3 (13 segments).

### Nits
- **contract_client.py:208:** the `check_upload` loop has no client-side limit; `--wait-limit-s` only covers `wait()`. If a file is never received (a PUT to a name the link refuses), polling continues until the server's 900 s upload TTL expires (files/links.py:75). In CI the 180 s subprocess timeout (tests/test_contract_client.py:61) then raises TimeoutExpired, and no record is written.
- **contract_client.py:182-185:** the per-job deadline is checked only between `wait_s=30` calls. A wait can run up to about 30 s past `--wait-limit-s` (the README says "how long to wait for each job"). Harmless at 900 s; with the test's 30 s limit, the worst case per job is 60 s.
- **contract_client.py:244:** the text-mode check never compares against the transcript's total. `len(joined) == end` uses the last piece's own `char_end`, so a missing final `next_cursor` would still pass as "hold all N characters". Segments mode does compare with `total_segments`, but text mode runs a separate code path (`_text_piece`).
- **contract_client.py:334 vs :317:** the redactor hides only `args.media.parent`, but the server's file roots include `broken_media.parent` too. A broken file in another folder outside home would not be redacted.
- **contract_client.py:111:** `text.replace(home, "~")` runs over the whole record. With `HOME=/` (some containers) every slash becomes `~`. Edge case only.
- **contract_client.py:346-349:** only `ToolFailed`, `LookupError` and `ValidationError` are caught. An `httpx.HTTPError` on a PUT or download, or an `OSError` reading the saved artifact, ends the run with a traceback and no "Result" line in the live record.
- **contract_client.py:57-61 (R12 "every service tool"):** the client finds and uses only 6 tools over stdio and 7 over HTTP. It never touches `cancel_transcription` (always registered), `delete_transcription` or `configure_engines`. Rated Nit because phase 02's contract tests already check exact-name lookup and schemas for all ten.
- **tests/test_contract_client.py:105:** the client's `output_validation_failed` handling is tested only in-process. The task's Verify covers the stdio and HTTP cells for the lifecycle only. Phase 01 showed the validator error is the same over stdio.
- **README.md:46-51 (runbook, unverified):** the claim that the first 4 KiB of mercado.mp4 is accepted and then fails with `media_invalid` has no recorded evidence. If this server or the backend refuses it at submission, the run fails at `transcribe_media` (stdio) or at the per-file check (HTTP).
- **tests/test_contract_docs.py:51 (R13 test scope):** the stale-page test edits the page, not a model description. Because the check is a plain equality this is symmetric, but the code-side path the task's Verify names isn't exercised directly.
- **docs/tool-contracts.md:108 (R13):** "one of the 11 categories" is a hard-coded count outside the generated part. Adding a `Category` updates the table but not this sentence, and no test catches it.
- **docs/tool-contracts.md, written examples (R13 adjacent):** the error example's `next_action` text and the example replies' `message`/`next_action` are checked against the schema only, not against `CODE_ACTIONS` or the builders. Their prose can drift from the code while the page says they are "Real replies".
- **docs/tool-contracts.md:186-190:** "Cursors and bounds" says only `limit` caps a segments piece. `max_chars` also caps it, at 40 characters per word with `include_words` (tasks/transcripts.py:149-156), so `returned < limit` can happen before the end. The generated `chars` description ("Characters of transcript in this piece") is also not literal in segments mode with words.
- **docs/tool-contracts.md:24:** "it differs between call paths" is true only for framework failures. R6 and its tests guarantee equal `content` direct and proxied for service-tool results.
- **CHANGELOG.md:6:** the `0.2.0 · 2026-12-13` date is fixed before the owner tags (task 4.2 is after merge), so it may not match the release date.
- **.github/workflows/ci.yml:** the step name "mypy (strict; src, tests, demos)" doesn't mention `scripts`. Mypy reads `files` from pyproject, so `scripts` is still checked; this is cosmetic.
- **tests/test_contract_client.py:61:** 8 subprocess runs per CI job (4 cells in each of the 2 pytest steps), each with a 180 s timeout, could exceed the job's 20-minute limit if every cell hangs. This only matters when something is already failing.

### Note on the review
I ran one read-only `uv run --offline --no-sync python -I` command to list the keywords in the advertised schemas. It may have refreshed bytecode in `scripts/__pycache__` and `src/.../__pycache__`. Both folders are git-ignored and existed before. No tracked file changed.

The other files I relied on:
- docs/tool-contracts.md
- scripts/gen_contract_docs.py
- tests/test_contract_client.py
- tests/test_contract_docs.py
- src/mx_transcription_mcp/tasks/transcripts.py
