# Container image for scheduled/unattended runs. Run as:
#   docker run --rm --env-file .env -v "$(pwd)/output:/app/output" research-agents
# Optional args pass through to main.py, e.g.:
#   docker run --rm --env-file .env research-agents --prompts-dir prompts-mumblingpundit
#   docker run --rm --env-file .env research-agents --topic "test" --dry-run
FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.7 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY research_agents/ research_agents/
COPY prompts/ prompts/
# Per-persona fallback prompts, selected with --prompts-dir (e.g. the punditry
# voice for the mumblingpundit backend). Only used when a run resolves its own
# prompt (no --topic / --brief-* / --manual) and the backend's queue is empty.
COPY prompts-mumblingpundit/ prompts-mumblingpundit/
COPY prompts-howto/ prompts-howto/
COPY main.py ./

ENTRYPOINT ["uv", "run", "--no-sync", "python", "main.py"]
