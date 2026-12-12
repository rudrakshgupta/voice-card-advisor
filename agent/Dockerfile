# syntax=docker/dockerfile:1
# Image for the voice agent worker. LiveKit Cloud builds and runs this
# (`lk agent create` / `lk agent deploy` from this folder); it also runs on any
# container host. Based on LiveKit's pip template.

ARG PYTHON_VERSION=3.14
FROM python:${PYTHON_VERSION}-slim AS base

ENV PYTHONUNBUFFERED=1
ENV PIP_DISABLE_PIP_VERSION_CHECK=1

# --- Build stage: install dependencies into a virtual environment ---
FROM base AS build

RUN apt-get update && apt-get install -y gcc g++ python3-dev \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN python -m venv .venv
ENV PATH="/app/.venv/bin:$PATH"
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# --- Runtime stage: no compilers, non-root user ---
FROM base

ARG UID=10001
RUN adduser --disabled-password --gecos "" --home "/app" --shell "/sbin/nologin" --uid "${UID}" appuser

WORKDIR /app
COPY --from=build --chown=appuser:appuser /app /app
ENV PATH="/app/.venv/bin:$PATH"
USER appuser

# "start" connects the worker to LiveKit and waits for calls.
CMD ["python", "agent.py", "start"]
