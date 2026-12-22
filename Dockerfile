# Stage 1: Build Vue 3 + Vite frontend
FROM node:22-slim AS frontend-builder

WORKDIR /build/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build


# Stage 2: Python 3.12 runtime serving API + built frontend
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    PORT=8000 \
    WORKERS=2 \
    AUTO_MIGRATE=true

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY migrations/ ./migrations/
COPY alembic.ini docker-entrypoint.sh ./
COPY sql/ ./sql/
COPY docs/USER_MANUAL.pdf ./docs/USER_MANUAL.pdf
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist

RUN useradd --create-home --shell /bin/sh appuser \
    && chmod +x /app/docker-entrypoint.sh \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/api/health', timeout=3)"

ENTRYPOINT ["/app/docker-entrypoint.sh"]
