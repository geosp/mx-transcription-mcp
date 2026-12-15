# Contract client

[contract_client.py](contract_client.py) uses mx-transcription-mcp from its advertised contract
alone, the way a program such as mx-knowledge's adapter would, with no LLM and no text parsing.
[tool-contracts.md](../../tool-contracts.md) is the contract it follows.

It detects the discovery mode and finds each tool by its exact name, asserting that a search
returns it first. It keeps each tool's `outputSchema` and validates every success against it,
and it checks `isError` before `error.code`. One run:

1. calls `describe_backend`;
2. submits a file that transcribes and one that can't be decoded: a path over stdio, an upload
   link and `check_upload` over HTTP;
3. waits with `get_work_status` and lists jobs with `list_transcriptions`;
4. with `--link`: hands a media URL to `transcribe_url`, waits for the download and the job,
   reads its segments, and submits the same link again, checking the same job comes back;
5. reads every piece of the transcript by cursor, in segments mode and in text mode;
6. gets the SRT file and checks its size and SHA-256: a saved file over stdio, a download link
   over HTTP;
7. reads the failed job, which is a successful reply holding the job's `error.code`;
8. asks for the failed job's transcript and gets a coded error, `not_ready`;
9. submits a third job and cancels it at once with `cancel_transcription`. When
   `describe_backend` says the server offers them, it deletes that job with
   `delete_transcription`, and calls `configure_engines` with the default engine already in use,
   which changes nothing.

On `output_validation_failed` it keeps the rejected reply and doesn't retry. It prints a
Markdown record, exits 1 if any check fails, and replaces keys, tokens, link tokens and the media
and output folders with placeholders. `tests/test_contract_client.py` runs it against the fake
backend over stdio and HTTP, in both discovery modes, with every optional tool on, on every CI
run.

| Flag | What it sets |
|---|---|
| `--transport stdio\|http` | stdio starts the server as a subprocess; http connects to `--url` |
| `--mode eager\|dynamic` | stdio: the started server's mode; http: the mode the server must be in |
| `--url` | http: the MCP endpoint, such as `http://127.0.0.1:8331/mcp` |
| `--media`, `--broken-media` | a short file that transcribes, and one that starts like media but can't be decoded |
| `--link` | a public media URL for the backend to download; without it the Link step is skipped |
| `--wait-limit-s` | how long to wait for each job or upload (default 900) |

Secrets come only from the environment: over stdio the server reads
`MX_TRANSCRIPTION_MCP_BACKEND_URL`, `MX_TRANSCRIPTION_MCP_BACKEND_API_KEY` and, for
`configure_engines`, `MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY`. Over HTTP the client sends
`MXT_MCP_TOKEN` as its bearer token.

## Live run (owner)

This runs the client against a real mx-transcription stack, over stdio and HTTP, each in both
modes, and writes one record to commit.

1. Start the stack and make the media as [the demos README](../README.md) says (steps 1 and 2),
   then add the broken file: the first 4 KiB of an MP4 keep its `ftyp` head, which the backend
   accepts, but not its index, so the backend's media probe fails the job with `media_invalid`.

   ```bash
   head -c 4096 /tmp/mxt-media/mercado.mp4 > /tmp/mxt-media/broken.mp4
   ```

2. Put the backend URL and both keys in the environment as step 3 of the demos README does.
   Then set the media folder and turn on the delete and admin tools, so the run covers every
   tool. Its `configure_engines` call sets the default engine already in use, read again just
   before the call. The only job it deletes is the one it submitted and cancelled in the same
   run. If that submission returns a job an earlier, interrupted run left, the run records a
   FAIL naming it and leaves it alone: delete it, then run again.

   ```bash
   export MXT_DEMO_MEDIA=/tmp/mxt-media
   export MX_TRANSCRIPTION_MCP_ENABLE_DELETE_TOOLS=true MX_TRANSCRIPTION_MCP_ENABLE_ADMIN_TOOLS=true
   # A public media URL for the Link step, with no access token in it: every client of the
   # server sees the link a run submits, and the committed record shows it.
   export MXT_DEMO_LINK=https://example.org/talk.ogg  # replace with a public media URL
   ```

3. Run the client four times, from the repository root. The record starts from the template
   below and takes each run's output in turn:

   ```bash
   set -o pipefail  # a failed run fails its pipeline, not only sed
   DEMO=docs/demos/2026-12-12-typed-contract-client
   REC=$DEMO/$(date +%F)-live-run.md
   FILES=(--media "$MXT_DEMO_MEDIA/mercado.wav" --broken-media "$MXT_DEMO_MEDIA/broken.mp4"
          --link "$MXT_DEMO_LINK")
   {
     echo "# Contract client: live run, $(date +%F)"
     echo
     echo "- mx-transcription-mcp $(git rev-parse --short HEAD), mx-transcription $(git -C ../mx-transcription rev-parse --short HEAD)"
     echo "- Media: mercado.wav (22 s of synthetic Spanish speech), and broken.mp4 (the first 4 KiB of mercado.mp4), made as [the demos README](../README.md) says"
   } > "$REC"

   for mode in eager dynamic; do
     echo >> "$REC"
     uv run python $DEMO/contract_client.py --transport stdio --mode $mode "${FILES[@]}" \
       | sed 's/^#/##/' >> "$REC" || echo "FAILED: stdio $mode; see $REC"
   done

   # HTTP: a token made in the environment only, and a token file holding its hash. The token
   # has every scope, so the delete and admin tools aren't hidden from it. mktemp makes a new
   # folder that only you can open, so nobody else can add a token to the file.
   SECRETS=$(mktemp -d)
   export MXT_MCP_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
   uv run python -c 'import json, os; from mx_transcription_mcp.auth import hash_token; print(json.dumps([{"name": "contract-client", "sha256": hash_token(os.environ["MXT_MCP_TOKEN"]), "scopes": ["read", "write", "delete", "admin"]}]))' \
     > "$SECRETS/tokens.json"
   (  # a subshell, so the Ctrl-C trap that stops the server ends with the loop
     trap 'kill $server 2> /dev/null' INT
     for mode in eager dynamic; do
       if curl -so /dev/null http://127.0.0.1:8331/; then
         echo "port 8331 is in use, maybe by a server from an earlier run: stop it first"; break
       fi
       MCP_TOOL_DISCOVERY=$mode MX_TRANSCRIPTION_MCP_TOKENS_FILE="$SECRETS/tokens.json" \
         MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL=http://127.0.0.1:8331 \
         uv run mx-transcription-mcp --mode http --port 8331 2> "$SECRETS/http-$mode.log" &
       server=$!
       for _ in $(seq 60); do curl -so /dev/null http://127.0.0.1:8331/mcp && break; sleep 0.5; done
       echo >> "$REC"
       uv run python $DEMO/contract_client.py --transport http --mode $mode \
         --url http://127.0.0.1:8331/mcp "${FILES[@]}" | sed 's/^#/##/' >> "$REC" \
         || echo "FAILED: http $mode; see $REC"
       kill $server; wait $server || true  # a stopped server exits 143
     done
   )
   ```

4. Check the record for leaks. The check must print `no token, key or local path`:

   ```bash
   if grep -nF -e "$MX_TRANSCRIPTION_MCP_BACKEND_API_KEY" -e "$MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY" \
        -e "$MXT_MCP_TOKEN" -e "$HOME" -e "$MXT_DEMO_MEDIA" -e "$SECRETS" -e /tmp/ "$REC" \
      || grep -nE '/(uploads|files)/[A-Za-z0-9_-]{20,}' "$REC"; then
     echo "LEAK: fix the record before committing it"
   else
     echo "no token, key or local path"
   fi
   ```

5. Read the record. Each of the four runs must end with `0 failed check(s).`, and none may have
   printed `FAILED`. Then add the
   sign-off from the template, put your name and the date in it, and commit the record with a row
   in [the demos README](../README.md). Delete the token folder afterwards: `rm -r "$SECRETS"`.

### Record template

Step 3 writes the header and the four runs; step 5 adds the sign-off.

```markdown
# Contract client: live run, <date>

- mx-transcription-mcp <commit>, mx-transcription <commit>
- Media: mercado.wav (22 s of synthetic Spanish speech), and broken.mp4 (the first 4 KiB of mercado.mp4), made as [the demos README](../README.md) says

## Contract client: stdio, eager mode
…
## Contract client: stdio, dynamic mode
…
## Contract client: http, eager mode
…
## Contract client: http, dynamic mode
…

## Sign-off

I ran the four runs above against a real mx-transcription stack. Each ends with 0 failed checks,
so every reply was validated against its tool's outputSchema, over stdio and HTTP, in both
discovery modes. The leak check found no token, key or local path in this record.

Signed off: <name>, <date>
```
