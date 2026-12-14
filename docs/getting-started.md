# Getting started

You need a running mx-transcription (commit `7b50f16` or a compatible later one) and its API key.
With its default Docker Compose stack the API is at `http://127.0.0.1:8020` and the key is
`API_KEY` in its `deploy/.env`.

## Install

```bash
git clone <this repository> mx-transcription-mcp
cd mx-transcription-mcp
uv sync                     # Python 3.12; mcp-service-kit comes from its v0.4.0 tag
uv run pytest -q            # optional: the suite runs against a fake backend, no stack needed
uv run pytest -q --tool-discovery dynamic   # the same suite in the shipped discovery mode
```

## Use it locally over stdio

The client launches the server and talks to it over stdin and stdout. Tell it:

| Setting | Value |
|---|---|
| `MX_TRANSCRIPTION_MCP_BACKEND_URL` | `http://127.0.0.1:8020` |
| `MX_TRANSCRIPTION_MCP_BACKEND_API_KEY` | the backend's API key |
| `MX_TRANSCRIPTION_MCP_FILE_ROOTS` | folders the server may read media from, comma-separated (none by default: no file can be read) |
| `MX_TRANSCRIPTION_MCP_OUTPUT_DIR` | where transcripts and subtitles are saved (default `~/.local/share/mx-transcription-mcp/output`) |

The key sits in the client's configuration file, so keep that file private to your user.

### Claude Code

```bash
claude mcp add mx-transcription \
  -e MX_TRANSCRIPTION_MCP_BACKEND_URL=http://127.0.0.1:8020 \
  -e MX_TRANSCRIPTION_MCP_BACKEND_API_KEY=<key> \
  -e MX_TRANSCRIPTION_MCP_FILE_ROOTS=$HOME/Recordings,$HOME/Videos \
  -e MX_TRANSCRIPTION_MCP_OUTPUT_DIR=$HOME/Transcripts \
  -- uv --directory /path/to/mx-transcription-mcp run mx-transcription-mcp
```

### Claude Desktop

In `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "mx-transcription": {
      "command": "uv",
      "args": ["--directory", "/path/to/mx-transcription-mcp", "run", "mx-transcription-mcp"],
      "env": {
        "MX_TRANSCRIPTION_MCP_BACKEND_URL": "http://127.0.0.1:8020",
        "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY": "<key>",
        "MX_TRANSCRIPTION_MCP_FILE_ROOTS": "/home/me/Recordings,/home/me/Videos",
        "MX_TRANSCRIPTION_MCP_OUTPUT_DIR": "/home/me/Transcripts"
      }
    }
  }
}
```

Use absolute paths: Claude Desktop does not expand `~` or `$HOME`. If `uv` isn't on the PATH the
app sees, give its full path as `command`.

### First conversation

Ask, for example, "Transcribe ~/Recordings/interview.mp3 and save Spanish subtitles". The agent
will typically:

1. find the tools with `search_tools` (the server's default discovery shows only `search_tools`,
   `call_tool` and `get_instructions` at first);
2. call `describe_backend` to check the engine, languages and options;
3. call `transcribe_media(path=..., language="es", wait_s=60)`, then `get_work_status(ref,
   wait_s=60)` until it completes;
4. read the text with `get_transcript(ref)` in pieces, or save `get_artifact(ref, format="srt")`.

Calling `transcribe_media` again with the same file and settings returns the same transcription,
so a timeout or a lost reply never makes a duplicate. Refs (`transcription:<id>`) stay valid across
sessions; `list_transcriptions` finds earlier work.

### A link instead of a file

Ask, for example, "Transcribe https://example.org/talk.mp3 and get me the subtitles". The agent
finds `transcribe_url` the same way and calls it (`transcribe_url(url=..., wait_s=60)`): the
backend downloads the media, so this server never opens the link. The job's stage is
`downloading` until the media lands, then it runs like a file job, and a repeat call returns the
same transcription. `transcribe_media` refuses a link and points at this tool instead.

Everyone using the server shares one backend account, so the link shows in `list_transcriptions`
and in job replies for every client: send only links that are safe to share, and never one that
carries an access token.

## Use it over HTTP on your own machine

```bash
mkdir -m 700 secrets
uv run mx-transcription-mcp-token --name laptop --scopes read,write
# prints the token once, and a JSON entry: put the entry in a list in secrets/tokens.json

export MX_TRANSCRIPTION_MCP_BACKEND_URL=http://127.0.0.1:8020
export MX_TRANSCRIPTION_MCP_BACKEND_API_KEY=<key>
export MX_TRANSCRIPTION_MCP_TOKENS_FILE=$PWD/secrets/tokens.json
export MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL=http://127.0.0.1:8330
uv run mx-transcription-mcp --mode http --port 8330
```

The client connects to `http://127.0.0.1:8330/mcp` with `Authorization: Bearer <token>`. Over
HTTP the server reads no local paths: `transcribe_media(file_names=["talk.mp3"])` returns an upload
link (a browser page and a `curl -T` command), and `check_upload(upload_id, wait_s=60)` returns the
transcription ref. `get_artifact` returns a download link.

For a quick read-only look without tokens, `--no-auth` serves only the read tools, and only on a
loopback address.

For a server other machines reach, see [deployment.md](deployment.md).
