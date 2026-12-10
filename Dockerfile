# mx-transcription-mcp over Streamable HTTP, beside an mx-transcription stack.
#
#   docker compose up -d --build        (see docker-compose.yml and docs/deployment.md)
#
# Base images are pinned by digest (the tag is in each comment); bump them by hand. No GPU, ML,
# Temporal, database or media packages: the backend does all of that.
# Adapted from mx-tts-mcp `Dockerfile` (fa2fd6c).

# ghcr.io/astral-sh/uv:0.13.5
FROM ghcr.io/astral-sh/uv@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff AS uv

# python:3.12-slim
FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS build

# git fetches the Git dependency (mcp-service-kit) at its pinned tag; it stays in this stage.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so a change to src/ reuses the dependency layer.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# python:3.12-slim
FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin mxtm
# Owned by root, so the server can't change its own code.
COPY --from=build /app/.venv /app/.venv

# MCP_HOST binds every interface inside the container; compose publishes the port on the host's
# loopback only. The token file's folder is mounted read-only at /run/mx-transcription-mcp, a
# folder rather than the file, so replacing or deleting the file on the host reaches the server
# and revokes tokens without a restart.
ENV PATH="/app/.venv/bin:$PATH" \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8330 \
    MX_TRANSCRIPTION_MCP_TOKENS_FILE=/run/mx-transcription-mcp/tokens.json \
    FASTMCP_SHOW_SERVER_BANNER=false

USER mxtm
EXPOSE 8330
CMD ["mx-transcription-mcp", "--mode", "http"]
