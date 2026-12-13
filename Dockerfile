FROM node:22-bookworm-slim AS web
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/tsconfig*.json web/vite.config.ts ./
COPY web/src ./src
COPY web/public ./public
RUN npm run build

FROM python:3.13-slim-bookworm AS dependencies
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN python -m pip install --no-cache-dir uv==0.8.17 \
    && uv sync --locked --extra screener --no-dev --no-install-project --no-cache

FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    QUANTDESK_HOST=0.0.0.0 \
    QUANTDESK_HOSTED=1 \
    QUANTDESK_CACHE_DIR=/data/cache \
    XDG_CACHE_HOME=/data/cache
RUN groupadd --gid 10001 disclosed \
    && useradd --uid 10001 --gid disclosed --create-home disclosed \
    && install -d -o disclosed -g disclosed /data /data/cache
COPY --from=dependencies /app/.venv /app/.venv
COPY quantdesk/ /app/quantdesk/
COPY --from=web /build/web/dist /app/web/dist
USER disclosed
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD ["python", "-c", "import os, urllib.request; port = os.getenv('PORT') or os.getenv('QUANTDESK_PORT', '8765'); urllib.request.urlopen('http://127.0.0.1:' + port + '/api/health', timeout=3).close()"]
CMD ["python", "-m", "quantdesk"]
