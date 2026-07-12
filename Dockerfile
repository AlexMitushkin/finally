# syntax=docker/dockerfile:1
# FinAlly — AI Trading Workstation
#
# Multi-stage build (PLAN §11): Node builds the Next.js static export, Python
# runs FastAPI and serves that export as static files. One image, one process,
# one port (8000).
#
#   docker build -t finally:latest .
#   docker run -d --name finally -p 8000:8000 -v finally-data:/app/db --env-file .env finally:latest
#
# Build context is the REPO ROOT (this file copies both frontend/ and backend/).

# =============================================================================
# Stage 1 — build the frontend static export
# =============================================================================
FROM node:20-slim AS frontend

WORKDIR /build

# Dependency manifests first: this layer is cached and only busts when the
# lockfile changes, so source edits don't trigger a fresh npm install.
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

# Now the source. node_modules/.next/out are excluded by .dockerignore, so this
# never clobbers the installed dependencies above.
COPY frontend/ ./

# Belt and braces. .dockerignore already keeps local env files out of the
# context, but NEXT_PUBLIC_* is inlined at build time: if a stray .env.local
# carrying NEXT_PUBLIC_API_URL=http://localhost:8000 ever slipped in, the export
# would call an absolute localhost URL instead of its own origin, and production
# would break in a way that only shows up at runtime. Delete every file
# `next build` would read, unconditionally.
#
# The API base must resolve to "" (same origin) — FastAPI serves this export.
RUN rm -f .env .env.* && test -z "$(ls -A .env* 2>/dev/null)"

ENV NEXT_TELEMETRY_DISABLED=1

# `output: 'export'` in next.config.ts => the site is emitted to /build/out.
RUN npm run build && test -f out/index.html

# =============================================================================
# Stage 2 — Python runtime (FastAPI + the static export)
# =============================================================================
FROM python:3.12-slim AS runtime

# uv, pinned. The lockfile targets requires-python >=3.12 and uv resolves
# universally across that range, so 3.12 is a valid target for uv.lock.
COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /uvx /usr/local/bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# --- Dependencies (cached layer) ---
# Only the manifests, so `uv sync` is not re-run every time app code changes.
# --frozen  : install exactly what uv.lock pins; never re-resolve.
# --no-dev  : production only (pytest/ruff/httpx are in the `dev` extra).
# --no-install-project : the app is served from the source tree copied below;
#             skipping the wheel build keeps this layer independent of the
#             source, and leaves exactly ONE importable copy of `app` at
#             /app/app (no site-packages duplicate with a different __file__).
#
# Note: no dependency list is hardcoded here. Anything added to
# backend/pyproject.toml + uv.lock (e.g. litellm for the chat endpoint) is
# picked up automatically.
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# --- Application source ---
COPY backend/app ./app

# --- Frontend build output ---
# STATIC_DIR points here; FastAPI mounts it at "/" with an SPA fallback.
COPY --from=frontend /build/out ./static

# Container paths. These override config.py's repo-relative defaults, which are
# meaningless inside the image.
ENV STATIC_DIR=/app/static \
    DB_PATH=/app/db/finally.db

# --- Non-root user ---
# /app/db is the volume mount point. Docker seeds a NEW named volume from the
# image's content at that path — including its ownership — so creating it here,
# owned by `app`, is what lets the non-root process write finally.db into a
# fresh volume. Without this the container would start as root-owned and the
# unprivileged process could not create the database.
RUN groupadd --system app \
    && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && mkdir -p /app/db \
    && chown -R app:app /app/db

USER app

EXPOSE 8000

# python:3.12-slim ships no curl/wget, so probe with the interpreter we know is here.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"]

# `python -m uvicorn` (not the console script) so sys.path[0] is the working
# directory /app and `app.main` resolves to the source tree copied above.
#
# SINGLE WORKER, deliberately: the price cache, the market-data background task
# and the SSE fan-out are in-process. Multiple workers would each run their own
# simulator and hand different clients different prices.
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
