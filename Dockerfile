# syntax=docker/dockerfile:1
# Multi-stage build: dependencies are installed in an isolated builder stage,
# then only the virtualenv and container entrypoint are copied into a minimal,
# non-root runtime image.

FROM ubuntu:24.04 AS builder

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-venv \
    python3-pip \
    git \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

ENV VIRTUAL_ENV=/opt/routa-venv
RUN python3 -m venv "$VIRTUAL_ENV"
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

WORKDIR /workspace
COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir ".[serve,ui]"

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/routa-venv /opt/routa-venv
COPY docker-entrypoint.sh /workspace/docker-entrypoint.sh

RUN useradd --create-home --shell /usr/sbin/nologin routa \
    && chmod +x /workspace/docker-entrypoint.sh \
    && chown -R routa:routa /workspace

ENV PATH="/opt/routa-venv/bin:$PATH"
USER routa

WORKDIR /workspace

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/', timeout=3)"]

CMD ["/workspace/docker-entrypoint.sh"]
