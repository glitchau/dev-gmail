# syntax=docker/dockerfile:1
# dev-gmail: one image that serves the API and the built React app (D-003). It builds and runs on
# its own: `docker compose up --build` (compose.yaml) runs it with its own PostgreSQL.
#
# No secrets or mail go into the image: settings come from the environment at run time, and the
# archive lives in /data (a volume).

# --- Stage 1: the frontend ---------------------------------------------------------------------
FROM node:24-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- Stage 2: the API, serving that build --------------------------------------------------------
FROM python:3.12-slim-bookworm AS app
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    APP_ENV=production \
    APP_HOST=0.0.0.0 \
    PORT=8000 \
    DATA_DIR=/data

# Same layout as the repository, so app/config.py finds frontend/dist two levels up.
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
COPY --from=frontend /app/frontend/dist /app/frontend/dist
COPY deploy/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod 0755 /usr/local/bin/docker-entrypoint.sh \
    && useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin app \
    && mkdir -p /data && chown app:app /data

USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os,sys,urllib.request; h=os.environ.get('APP_HOST','0.0.0.0'); h='127.0.0.1' if h in ('0.0.0.0','') else h; sys.exit(0 if urllib.request.urlopen(f'http://{h}:{os.environ.get(\"PORT\",\"8000\")}/api/health', timeout=4).status == 200 else 1)"]
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["serve"]
