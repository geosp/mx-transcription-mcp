## Scope review: phase 01 (Adopt kit v0.4.0 in both discovery modes), diff `0461b2e..working tree`

I found 1 Major and 9 Nits, and no Blockers. The diff changes nothing under `src/`. All ten service tools still return `ToolResult` and have no derived schema, so before schemas land the new validator only checks the kit's own `get_instructions`. The kit pin covers every documented install path: README `uv sync` and Dockerfile `uv sync --frozen`. `jsonschema` was already a runtime dependency through `mcp`, so the kit's new dependencies don't change what gets installed. I didn't run anything; claims about passing runs come from notes.md.

### Major

**M1. In the dynamic run, three tests still call tools directly, so progress notifications and the secrets checks are never tested through `call_tool`.** (R11, D7, task 2.1)
- **Where:**
  - `tests/test_sse.py:35`: `live_client.call_tool("transcribe_media", ..., progress_handler=on_progress)`
  - `tests/test_guards.py:97`: `live_client.call_tool(tool, args, raise_on_error=False)`
  - `tests/test_http.py:515`: `mcp.call_tool(tool, args)`
- **Why they stay direct:** `invoke()` (`tests/conftest.py:214`) only routes calls made through `call()`/`call_error()`. FastMCP's search transform still lets hidden tools be called directly (`fastmcp/server/transforms/search/base.py`: "Hidden tools remain callable"). The proxy is a separate path: `call_tool` re-enters `ctx.fastmcp.call_tool(name, arguments)` (base.py:386), which runs the middleware a second time, logs `Error calling tool 'call_tool'` on failure, and wraps some error text differently (notes.md D1).
- **Failure scenario:** with `--tool-discovery dynamic`, a client follows the bootstrap instructions and calls `transcribe_media` through `call_tool` with a progress token and `wait_s=10`. If the proxied inner call dropped the request's progress token, or leaked the `initial_prompt` marker into the logs on the proxy path, CI's dynamic step would still pass. These three tests take the direct path, which is not how a dynamic-mode client calls.
- **Contract:**
  - D7 says call helpers "route by the server's actual mode".
  - D7 rejected a contract-test-only design because it "leaves cancellation, retry and upload tests eager-only".
  - `test_sse.py:35` is the only test that checks progress notifications.
- **Test that would expose it:** let `invoke()` pass through client kwargs (`progress_handler`, `raise_on_error`), route these three calls through it, and run them with `--tool-discovery dynamic`.

### Nits
- `tests/test_tools.py:48`, `tests/test_http.py:164`, `tests/test_guards.py:252`, `tests/test_http_process.py:86`: the four smoke tests check each harness against `discovery_mode()`, the same global the harnesses read (`conftest.py:48-55`, `:115`). That catches a harness that ignores `discovery_mode()`, but not an option that never reaches `_discovery`. For example, if the `pytest_configure` hook later moves to a root conftest, the "dynamic" CI step silently runs eager and all four smoke tests still pass. Comparing against `request.config.getoption("--tool-discovery")` would close the gap (task 2.1's "fails if the option is ignored"). Currently wired correctly, so this is latent.
- `tests/test_guards.py:237-252`: `StdioSession` has no mode default; each caller builds its own env. The stdio smoke test checks the env dict it built itself, so it can't catch a future stdio test that forgets `MCP_TOOL_DISCOVERY` and runs the shipped dynamic default in both runs. There's no such caller today (task 2.1, D7).
- `docs/plans/.../notes.md:84`: "eager 275 passed, dynamic 275 passed" predates task 3.1. The final suite has 4 more tests (`test_output_validation.py`: 2 modes × in-process and stdio), so about 279 per mode, and that final suite has no recorded both-mode run (task 2.2 verify, R14).
- `notes.md:81-84`, R14: the claim that the upgrade changes nothing compares kit 0.3.0 and 0.4.0 in eager mode only. Kit 0.4.0's source changes outside the validator are in `discovery.py` (`ExactNameSearchTransform`), which only acts in dynamic mode, and dynamic mode has no 0.3.0 baseline. `search_tools` results for exact-name queries also change in the shipped default. This is intended (R5 needs it) but strictly contradicts "must not change any behavior". The mode-pinned `test_tool_discovery.py` tests did run on both kits.
- `tests/broken_tool_server.py:38`, task 3.1: the broken tool is added with `mcp.add_tool`, not the service's `tool()` helper (`src/mx_transcription_mcp/service.py:111-121`), so it has no `auth=scope_check`. The validator is only observed on stdio, where real tools have no `auth=` either. Over HTTP, the validator's `get_tool` lookup also applies per-tool auth (`_component_auth_allows`), and that path is never exercised. Not required in phase 01; the docstring's "as it will wrap every typed tool" overstates it.
- `tests/test_output_validation.py:37`: notes.md D6 records that `message` equals the text block and that eager and dynamic results are identical. The test only checks `BROKEN_TOOL in error["message"]` and checks each mode separately, so neither recorded property is pinned, though clients and docs are told to rely on them.
- `tests/test_http_process.py:127-136`: `test_a_refused_start_exits_non_zero` starts a server subprocess without `MCP_TOOL_DISCOVERY`, so it always runs the shipped default. Task 2.1 makes only the stdout test an exception. Harmless, because the start is refused before discovery matters.
- `.github/workflows/ci.yml:43-46`: both pytest runs are sequential steps in one job, so the dynamic step is skipped when the eager step fails. A dynamic-only regression is hidden in any run where eager also fails (R11). I couldn't verify task 2.3's "CI green on the PR on 3.12 and 3.13" without querying GitHub.
- `tests/test_http.py:259`: `test_no_auth_serves_only_read_tools` is pinned to eager, so no-auth access rules are never checked in dynamic mode. This was already eager-only before the diff, and it is R10 (phase 02), not this phase.

### Checked and held
- **Lock and pins:** the `v0.4.0` pin with its commit, the FastMCP cap `<4.3` and `uv.lock` agree with D1. The installed kit is 0.4.0 @ `a90a076`.
- **Config defaults:** `make_config`/`http_config` fall back to the option. Every in-process, uvicorn and spool harness goes through them.
- **Routing:** `invoke()` never wraps `search_tools`/`call_tool`/`get_instructions`. Its proxy decision is cached per `Client`, and no `Client` object is reused across servers.
- **Error checks:** the tightened assertions (`Unknown tool: '…'`, `1 validation error for call[<tool>]\n<field>`) can't be passed by a misrouted call.
- **Validator test:** the broken-tool test covers both modes, in process and over stdio, and pins `error.details == {"structured_content": …}`.

Key files:
- tests/conftest.py
- tests/test_sse.py
- tests/test_guards.py
- tests/test_http.py
- tests/test_http_process.py
- tests/test_output_validation.py
- tests/broken_tool_server.py
- .github/workflows/ci.yml
- docs/plans/2026-12-12-typed-tool-contracts/notes.md
