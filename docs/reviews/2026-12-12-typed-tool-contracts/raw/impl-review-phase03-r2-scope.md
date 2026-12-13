## Phase 03 scope review (diff b4809e2..a9d1e18)

I found no Blockers and no Majors, and 10 Nits. The CI-side mechanisms hold at the scope the plan promises. Four of the Nits are pairs of mechanisms that are each correct alone but break together, or properties tested only at the fake's scope; they affect the live run (3.1) or reuse of the client, not CI.

**Mechanisms checked that hold at their promised scope:**
- **`poll` deadline:** a fresh deadline for each job and each upload, as the `--wait-limit-s` help says (contract_client.py:205-215).
- **`MAX_PIECES`:** a cap per transcript read (:256-264).
- **Schema cache and `validated` counter:** one of each per run, per `ContractClient`.
- **Test isolation:** every fixture (`fake`, `live_fake`, `roots`, `serve_http`) is function-scoped, so `failing_files` starts empty in each cell.
- **Drift test:** it covers every `TOOL_MODELS` entry, ties that list to `reply_models`, and renders through the same `replies.output_schema` the tools register with (service.py:124).
- **R15:** `serverInfo.version` is asserted at tests/test_tool_contracts.py:227.
- **HTTP uploads:** they aren't spooled by default (config.py:82-87), so the HTTP cells submit fresh jobs on a re-run, as I70 assumed.
- **HTTP read timeout:** FastMCP 4.2.8's is 300 s (`.venv/.../fastmcp/client/transports/http.py:153`), well above the client's 30 s waits.

### Nits
1. **contract_client.py:286,294 with tests/fake_backend/app.py:333,340 (R12, 3.1):** the text check needs the joined text to have exactly `summary.character_count` characters.
   - **Why it is tested only at the fake's scope:** the fake sets `character_count = len(text)`, so the equality always holds there. The CI cells and `test_text_shorter_than_the_summary_says_fails` never test it against real data.
   - **No real evidence:** no record shows how mx-transcription counts characters. The 2026-12-10 run compared the pieces with the backend's transcript `text` (docs/demos/real_backend_demo.py:207-210), not with `character_count`.
   - **Effect:** if the backend counts differently (without the spaces between segments, say), all four live runs fail their text check, as I51 did.
   - **Rated Nit** only because this repo can't show the backend's definition.
   - **Test:** a fake whose result `character_count` differs from `len(text)`, or a real-stack record showing the two are equal.

2. **contract_client.py:67,323-326 (R12, R10):** the client takes the server-wide flags `server.delete_tool` and `server.admin_tool` to mean the tool is offered to this caller. Those flags come from config (tasks/discovery.py:234-235), but over HTTP what a caller sees depends on its token's scopes.
   - **Scenario:** a `read`+`write` token on a server with deletes on. `discover(("delete_transcription",))` raises LookupError (eager: not in `tools/list`; dynamic: the search ranks another tool first), and the run ends in a FAIL. The server is behaving as the contract page's Access section says it should.
   - **Rated Nit:** CI and the runbook both use all-scopes tokens.
   - **Test:** an HTTP cell with a `read`+`write` token and `all_tools` on.

3. **tests/test_contract_client.py:133 (R12, "every service tool"):** the test also accepts `error.code conflict` for the cancel.
   - **Why that path can happen:** the fake completes an auto-run job once 0.3 s have passed since submission, and `_job` advances jobs on every request (app.py:271-283, :451). A slow runner then gets `job_terminal`.
   - **Effect:** a cell can pass without ever validating a `cancel_transcription` success. The "from N tools" count in the Result line (contract_client.py:454) is never asserted either.
   - **Rated Nit:** phase 02's contract tests already validate cancel replies.
   - **Test:** assert "from 9 tools" over stdio and "from 10 tools" over HTTP.

4. **contract_client.py:329-347 and README.md:59-60 (R12, re-run scope):** the third submission is idempotent: `find_or_submit` reuses an identical job that didn't fail (tasks/transcribe.py:247). The client then deletes whatever ref comes back, without checking `reused` or `replayed`.
   - **Scenario:** an earlier stdio run with deletes off, whose cancel came too late, leaves a complete `mercado.wav` job with formats `["json"]`. The next run reuses it, gets `conflict` on the cancel, and deletes that older job. Because every client shares one backend key, it could be another client's job.
   - **Contradicts:** the README's "the job it deletes is the one it just cancelled".
   - **Rated Nit:** in the runbook every run deletes its own job.
   - **Test:** two runs against one fake, the first with `cancel_completes=True` and deletes off.

5. **contract_client.py:335 (1.1):** the cancel always asks for `wait_s=30`, outside `--wait-limit-s` ("how long to wait for each job or upload"). If that wait runs out, the check fails, the delete raises `conflict` (`job_active`), and `configure_engines` is skipped. Rated Nit because the real stack cancelled in 1-6 s (2026-12-10-real-backend-run-after-fix.md:238,279).

6. **docs/tool-contracts.md:201-202 (2.2):** the page says an edited cursor "is refused as `invalid`". The cursor is unsigned base64 JSON (tasks/transcripts.py:61-77), so a valid edit, such as `o` from 4 to 0 or `c` within 200-20000, is accepted. Only a malformed edit or another job's cursor is refused. Rated Nit: the page overclaims.

7. **docs/tool-contracts.md:207-208 (2.2):** the page says that on every tool taking `wait_s`, a wait that runs out is a success with `waited_out: true`. `CheckUploadReply` (replies.py:648-657) and `TranscribeMediaLinkReply` have no `waited_out`. A `check_upload` wait that runs out only leaves `status` at waiting, receiving or partial. Rated Nit: a program that follows the page reads a key that isn't there.

8. **CHANGELOG.md:37 (R15, 4.1):** "error results keep their text" holds only for failures inside `tool_errors`. A fault while building a reply used to send `Error calling tool '<name>': <message>` and now sends `<tool> failed (<Class>)`. Rated Nit: the Changed section two bullets earlier names this.

9. **tests/test_contract_client.py:152,158:** the docstring says the live media makes "about 190 characters". The record shows 53 words for mercado.wav (2026-12-10-real-backend-run-after-fix.md:77), probably about 300 characters, so the live text read takes 2 or more pieces, not the 1 the test asserts. Rated Nit: harmless, because the main lifecycle test covers the several-piece path.

10. **replies.py:194-198, as rendered in docs/tool-contracts.md (R13 adjacent):** the list of job failure codes on the page comes from a hand-written description, not from `FAILURE_ACTIONS` (tasks/status.py:46). Adding a failure code leaves the page stale and no test fails. Rated Nit: R13 covers only the categories plus `server_error`, and the two lists match today.
