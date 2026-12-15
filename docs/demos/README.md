# Demos

Recorded runs of the server against a real mx-transcription stack.

| Record | What it shows |
|---|---|
| [2026-12-10-real-backend-run.md](2026-12-10-real-backend-run.md) | Every scenario of the brief's real-backend validation, over stdio and Streamable HTTP, against mx-transcription `7b50f16`: 36 checks, 0 failed. A cancel while queued is recorded as an observation: the backend then ignored it (mx-transcription#1) |
| [2026-12-10-real-backend-run-after-fix.md](2026-12-10-real-backend-run-after-fix.md) | The same run after the backend's workers were rebuilt with the fix for mx-transcription#1 (`8c229eb`): 38 checks, 0 failed, including a job cancelled while queued ending `cancelled` |
| [2026-12-12-typed-contract-client/](2026-12-12-typed-contract-client/README.md) | A client that uses the tools from their advertised contract alone, with no LLM: it validates every reply against its `outputSchema` and branches on `isError` and `error.code`. Its live runbook for stdio and HTTP in both discovery modes, and the owner's record once run |
| [2026-12-12-typed-contract-client/2026-12-14-live-run.md](2026-12-12-typed-contract-client/2026-12-14-live-run.md) | The contract client's live run against mx-transcription `c173370`, over stdio and HTTP in both discovery modes: 70 replies from up to 10 tools validated against their `outputSchema`, 0 failed checks, signed off by the owner |
| [2026-12-12-typed-contract-client/2026-12-14-live-run-with-links.md](2026-12-12-typed-contract-client/2026-12-14-live-run-with-links.md) | The same live run against mx-transcription `f189bae` with the new `transcribe_url` Link step on: a public link transcribed, its 171-segment transcript read by cursor, and a repeat returning the same job, over stdio and HTTP in both discovery modes; up to 109 replies from 11 tools validated against their `outputSchema`, 0 failed checks, signed off by the owner |

## Re-running

The driver is [real_backend_demo.py](real_backend_demo.py). It starts the servers as subprocesses
the way a client would (stdio, then HTTP with a temporary token file) and drives them through the
kit's `call_tool`, so it exercises dynamic discovery too.

1. Start mx-transcription from its own repository (`docker compose -f deploy/docker-compose.yml
   --env-file deploy/.env up -d`). Its API is then at `http://127.0.0.1:8020`.
2. Make the media (synthetic speech, so no recording of a person is needed). It needs `espeak-ng`
   and `ffmpeg`:

   ```bash
   mkdir -p /tmp/mxt-media && cd /tmp/mxt-media
   # en.txt: about 170 words of English; es.txt: about 50 words of Spanish (any text will do)
   espeak-ng -v en-us -s 150 -f en.txt -w en.wav
   espeak-ng -v es -s 145 -f es.txt -w es.wav
   ffmpeg -i en.wav -codec:a libmp3lame -q:a 4 lighthouse.mp3            # ~64 s
   ffmpeg -i es.wav -ar 16000 mercado.wav                                # ~22 s
   ffmpeg -f lavfi -i testsrc=size=320x240:rate=10 -i es.wav -shortest \
          -c:v libx264 -pix_fmt yuv420p -c:a aac mercado.mp4
   ffmpeg -f lavfi -i testsrc=size=320x240:rate=10 -i en.wav -shortest \
          -c:v libvpx -b:v 200k -c:a libopus lighthouse.webm
   # long.mp3: en.wav 8 times (~8.5 min); verylong.mp3: long.mp3 5 times (~43 min)
   printf 'This is a plain text note, not audio.\n' > notes.mp3
   ```

3. Run it with the backend key in the environment only (read from the stack's `deploy/.env`,
   never typed into a command line or a file in this repository):

   ```bash
   export MX_TRANSCRIPTION_MCP_BACKEND_URL=http://127.0.0.1:8020
   export MX_TRANSCRIPTION_MCP_BACKEND_API_KEY="$(grep -E '^API_KEY=' ../mx-transcription/deploy/.env | cut -d= -f2- | cut -d, -f1)"
   export MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY="$(grep -E '^ADMIN_API_KEY=' ../mx-transcription/deploy/.env | cut -d= -f2- | cut -d, -f1)"
   export MXT_DEMO_MEDIA=/tmp/mxt-media
   uv run python docs/demos/real_backend_demo.py > /tmp/run.md
   ```

The record redacts link tokens and never contains a key. The run leaves its completed
transcriptions on the backend and deletes the cancelled ones it made.
