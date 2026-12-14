## Phase 01 implementation review (failure / re-run lens)

**Verdict.** Phase 01 delivers R11 and R14 as the tasks describe them. The kit is pinned at `v0.4.0 @ a90a076` (the installed dist-info reports 0.4.0) and FastMCP is capped at `>=4.2.6,<4.3`. The pytest `--tool-discovery` switch works. `call()` and `call_error()` route by the server's real mode. Subprocess harnesses get `MCP_TOOL_DISCOVERY`, except the stdout test that checks the shipped default. CI runs a second, dynamic step. Task 3.1's validator probe runs in both modes, in process and over stdio. `src/` is unchanged, and grep finds no middleware or cache there. I found no Blocker. There is one Major test-coverage gap and a list of Nits. I ran nothing: no builds and no tests.

### Units walked and the helpers I read
- **CI `checks` job** (`.github/workflows/ci.yml:31-46`): `uv sync --locked` → ruff → format → mypy → `pytest -q` → `pytest -q --tool-discovery dynamic`. Nothing is persisted between steps. A failed step skips every later step (GitHub's default `if: success()`).
- **Stdio subprocess tests** (`test_guards.py:237-252`, `test_output_validation.py:51-66`): Popen → reader threads → `initialize` → `initialized` → `tools/list` or `tools/call` → `close()` (`test_guards.py:172-181`: close stdin, wait 15 s, kill).
  - The child runs the kit's `main()`, which calls `load_dotenv()` before reading config (kit `server.py:576-577`). `find_dotenv` walks up from the caller's file in `.venv/...` to the repo root (dotenv `main.py:361-377`), and it never overrides variables that are already set.
- **HTTP process fixture** (`test_http_process.py:56-80`): `free_port()` → Popen → `wait_for_port` (accepts any listener) → yield → terminate, wait 10 s, kill.
- **In-process and uvicorn harnesses**: on its first call per client, `invoke()` sends an extra `tools/list` (`conftest.py:204-219`). A weak per-client cache avoids stale reuse, and FastMCP `Client` uses identity hashing.
- **Server call path on kit 0.4.0**:
  - The validator is added last, and in dynamic mode it skips `call_tool` (kit `server.py:273-277`, `validation.py:146`).
  - The proxy does an auth-filtered catalog scan, then calls `ctx.fastmcp.call_tool` (FastMCP `transforms/search/base.py:382-386`). That call goes through the middleware again: `get_tool` before the call, then `call_next` (`validation.py:150-151`).
  - Untyped results pass through untouched (`validation.py:153-154`). A typed result is validated only after the tool has run, including its side effects (`validation.py:14-15`).
  - Progress tokens come from the outer request context (FastMCP `server/context.py:480-488`), so proxied waits should still relay progress.
- The kit's discovery and validation modules hold no module-level state. Every test builds a fresh app, so no state carries over between servers in one pytest process.

### Major

**M1 · Three tests bypass `invoke()`, so the wait/progress path never runs through `call_tool` in either CI run** (R11, D7)
- **Where:** `tests/test_sse.py:35-37` (`transcribe_media`, `wait_s=10`, `progress_handler`), `tests/test_guards.py:96-98` and `tests/test_http.py:515` (the two secrets/log-leak tests). All three call `client.call_tool(<service tool>, …)` directly.
- **Scenario:** In the `--tool-discovery dynamic` run, these clients connect to a dynamic server. A direct call still works, because FastMCP resolves an unlisted tool by name (`test_tool_discovery.py:89` relies on this). So the only test that checks progress during a long wait, and the two leak tests, always take the direct path.
  - A regression in which proxied calls stop relaying progress, or start logging or echoing proxied arguments, would pass both runs.
  - A real dynamic client sees only `call_tool`, so it would hit that regression.
- **Why it matters:** D7 rejected the alternative precisely because it "leaves cancellation, retry and upload tests eager-only" (plan.md:217-219). No failure exists today: progress uses the outer request's token (`context.py:480-488`).
- **Fix and the test that exposes it:** add a progress-aware variant of `invoke()` (or pass `progress_handler` through it) and use it in these three places. In the dynamic run, assert that the `running: transcribing` progress messages arrive through `call_tool`.

### Nits
- `ci.yml:45-46` · The dynamic step is skipped whenever the eager step fails, so one CI round can hide dynamic-only failures. Adding `if: ${{ !cancelled() }}` makes the job report both modes.
- `notes.md:84` · Task 2.2's recorded counts (275 and 275) predate task 3.1's 4 tests in `test_output_validation.py`, which should make 279. No run of the final tree in both modes is recorded.
- `phases/01-adopt-kit-040.md` task 2.3 · It is checked, but its Verify step ("CI green on the PR … 3.12 and 3.13") has no recorded evidence. I could not check this read-only.
- `test_sse.py:69-79` · In the dynamic run, the first `call()` adds a `tools/list` plus the proxy's catalog scan inside the 0.3 s delete window. If the delete lands before the first job read, `work_status` returns `not_found`, not `deleted` (`tasks/status.py:189-196`). That is a timing flake that only the dynamic run can hit.
- `test_guards.py:199` · The comment "MCP_TOOL_DISCOVERY stays unset … whatever the option" does not hold when the developer has a repo-root `.env` (`.env.example` invites one). The child's `load_dotenv()` refills whatever `clean_env()` stripped (kit `server.py:576-577`). The new smoke tests are safe because they set the variable explicitly.
- `test_output_validation.py:32-38` · It doesn't pin the property the notes give clients (notes.md:240-241: "the tool already ran … must not retry blindly"). A counter in `broken_reply` asserting exactly one run, direct and proxied, would pin it before phase 02 types the write tools.
- `test_guards.py:172-181` · If the child outlives the 15 s wait, `close()` raises `TimeoutExpired` from the new tests' `finally:` and masks the real assertion. A timeout in `request()` raises a bare `queue.Empty` with no stderr. Both pre-date this phase; the new tests reuse them.
- `test_http_process.py:41-58` · There is a race between `free_port()` and the child binding, and `wait_for_port` accepts any listener. Two local runs in different modes (which the switch invites) can cross-connect. They fail with a 401 rather than passing falsely. This pre-dates the phase.
- `test_http.py:194-197` · In the dynamic run, `assert tool not in names` is vacuous because `names` is always the kit's three tools. Hiding in dynamic mode is covered only by the pinned `test_scopes_hold_through_dynamic_call_tool`.
- `test_sse.py:105` and `test_tools.py:468` · These exact-prefix asserts match Pydantic's `"1 validation error for call[...]"` text. A pydantic or FastMCP wording change breaks them even when behaviour is correct. Framework errors carry no category, so matching the field name plus "validation error" would be sturdier.
- R14 / `notes.md:84` · "The untyped upgrade changes nothing" is slightly too broad. Kit 0.4.0's `ExactNameSearchTransform` (kit `discovery.py:38-61`) now puts an exact-name match first in dynamic `search_tools` results, and that can push the last BM25 hit out of `max_results`. The change is intended and R5 needs it. The current tests only use descriptive queries, so they don't see it.
- `pyproject.toml:14` and `pyproject.toml:45` (D1) · The v0.4.0 pin exists only in `[tool.uv.sources]`. uv honours that table only for the root project, and pip ignores it. The `[project]` dependency is a bare `mcp-service-kit` with no `>=0.4.0,<0.5`, so a non-root install resolves the kit from the package index at any version. The tag can also be moved upstream; `uv.lock` records the commit, so `uv sync --locked` stays safe. Both follow the repo's existing convention.
- `conftest.py:41-55` · Node ids and the `--lf` cache are the same in both modes, and no `pytest_report_header` names the mode. `pytest --lf --tool-discovery dynamic` after an eager failure therefore reruns the eager failures in dynamic mode. This affects local workflow only; CI step names tell the runs apart.

### Relevant files
- tests/conftest.py
- tests/test_sse.py
- tests/test_guards.py
- tests/test_http.py
- tests/test_http_process.py
- tests/test_output_validation.py
- tests/broken_tool_server.py
- .github/workflows/ci.yml
- pyproject.toml
- docs/plans/2026-12-12-typed-tool-contracts/notes.md
- .venv/lib/python3.12/site-packages/mcp_service_kit/validation.py
- .venv/lib/python3.12/site-packages/mcp_service_kit/server.py
- .venv/lib/python3.12/site-packages/mcp_service_kit/discovery.py
- .venv/lib/python3.12/site-packages/fastmcp/server/transforms/search/base.py
