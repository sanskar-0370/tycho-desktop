FROM python:3.11-slim AS builder

WORKDIR /build
COPY pyproject.toml ./
COPY src ./src

RUN python -m pip install --upgrade pip \
    && pip install --no-cache-dir --prefix=/install ".[server]"

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Kolkata

RUN useradd --create-home --shell /bin/bash tycho \
    && mkdir -p /app/data \
    && chown -R tycho:tycho /app

WORKDIR /app
COPY --from=builder /install /usr/local
COPY --chown=tycho:tycho src ./src
COPY --chown=tycho:tycho pyproject.toml ./

USER tycho
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=3)" || exit 1

CMD ["python", "-m", "tycho.server.main"]
