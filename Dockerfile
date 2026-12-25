# dgbit - Algorithmic Trading Framework for Bybit
# Multi-stage Dockerfile for production deployment

# ============================================
# Stage 1: Python dependencies
# ============================================
FROM python:3.11-slim AS python-deps

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Build the package defined at the repository root, including every wheel package.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY pyproject.toml README.md ./
COPY dgbit-api/src/ ./dgbit-api/src/
COPY dgbit-api/shared/python/dgbit_core/ ./dgbit-api/shared/python/dgbit_core/
RUN python -m pip install --no-cache-dir --upgrade pip && \
    python -m pip install --no-cache-dir . && \
    python -m pip check

# ============================================
# Stage 2: Production image
# ============================================
FROM python:3.11-slim AS production

LABEL maintainer="Dipankar Sarkar <25072+dipankar@users.noreply.github.com>"
LABEL description="dgbit - Algorithmic Trading Framework for Bybit"
LABEL version="0.1.1"

# Create non-root user for security
RUN groupadd -r dgbit && useradd -r -g dgbit dgbit

WORKDIR /app

# Install runtime dependencies only
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# The installed wheel provides both the API and the shared core.
COPY --from=python-deps /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Create necessary directories
RUN mkdir -p /app/db /app/reports /app/logs && \
    chown -R dgbit:dgbit /app

# Switch to non-root user
USER dgbit

# Fail the production build if the runtime cannot load the packaged application.
RUN python -c "import dgbit_api.main, dgbit_core"

# Expose API port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Default command: run the API server
CMD ["uvicorn", "dgbit_api.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ============================================
# Stage 3: Development image (optional)
# ============================================
FROM production AS development

USER root

# Keep hot reload and development dependencies tied to the same project.
COPY --from=python-deps --chown=dgbit:dgbit /app/ /app/
RUN python -m pip install --no-cache-dir -e ".[dev]" && python -m pip check

USER dgbit

# Override for development with hot reload
CMD ["uvicorn", "dgbit_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
