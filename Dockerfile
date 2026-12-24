FROM python:3.15-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.15-slim-trixie
# Links the GHCR package to this repo.
LABEL org.opencontainers.image.source=https://github.com/potluck-labs/kitty-telegram-bot
RUN useradd --system --no-create-home kitty
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
# Empty, so Python reads time zones only from the pinned tzdata package, never from the system.
ENV PYTHONTZPATH=
USER kitty
# Fails when Telegram has answered no poll for 90 seconds (src/kitty_bot/health.py).
HEALTHCHECK --interval=15s --timeout=5s --retries=2 --start-period=60s --start-interval=2s \
  CMD ["kitty-bot-healthy"]
CMD ["kitty-bot"]
