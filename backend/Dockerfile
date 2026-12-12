# Build context is the repository root (see render.yaml / docker-compose.yml),
# because the image bundles both the API and the built frontend.
#   docker build -f backend/Dockerfile -t sentinelops .

# --- frontend build ---------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend ./
# Same origin: the SPA calls /api on whatever host serves it.
ENV VITE_API_BASE_URL=""
RUN npm run build

# --- python wheels ----------------------------------------------------
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt .
RUN pip wheel --wheel-dir /wheels -r requirements.txt

# --- runtime ----------------------------------------------------------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 sentinelops
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/*.whl && rm -rf /wheels
COPY --chown=sentinelops:sentinelops backend/ .
COPY --from=web --chown=sentinelops:sentinelops /web/dist ./frontend_dist
# The mock infrastructure provider reads its scenario catalog from disk. A local
# checkout resolves it from the source tree, which a container does not have, so
# the catalog is copied next to the app and pointed at explicitly. Without it
# /api/v1/health/ready raises ScenarioError and the deploy never turns live.
COPY --chown=sentinelops:sentinelops data/ /app/data/
ENV SENTINELOPS_SCENARIO_DIR=/app/data/synthetic_incidents
USER sentinelops
# Render (and most container hosts) inject PORT; the app must bind to it.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/api/v1/health/ready" || exit 1
# Migrations run once as a release step (see docs/deployment); on a single free
# instance the start command runs them first, which is safe with one replica.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
