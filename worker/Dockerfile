# Notification worker image (C6). Small base, non-root user, nothing but the worker inside.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Pull in Debian security fixes released after the base image was built (e.g. libzstd1).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY worker.py .

# Run as a non-root user (SR-13). The ECS task also mounts the root file system read-only.
RUN useradd --system --no-create-home --uid 10001 worker
USER 10001

CMD ["python", "worker.py"]