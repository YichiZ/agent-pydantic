# The public API on Cloud Run. Build it from the repo's root:
#   docker build --platform linux/amd64 -f agents/intake/hosted/Dockerfile -t intake-public .
FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS base

FROM base AS packages
COPY --from=ghcr.io/astral-sh/uv:0.11.0@sha256:e49fde5daf002023f0a2e2643861ce9ca8a8da5b73d0e6db83ef82ff99969baf /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock /build/
WORKDIR /build
# The lock's versions and hashes, without the large packages that only the repo's other agents use. If the API starts
# to need one of these, the import at the end of this file fails.
RUN uv export --frozen --no-dev --no-emit-project --quiet --output-file requirements.txt \
      --prune anthropic --prune celery --prune cryptography --prune fastmcp-slim --prune google-genai --prune pgvector --prune pyarrow \
      --prune pydantic-ai-harness --prune pypdf --prune pyyaml --prune scikit-learn --prune trafilatura \
 && uv venv /venv \
 && uv pip install --python /venv --no-deps --require-hashes --no-cache --compile-bytecode -r requirements.txt

FROM base
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --no-create-home app
COPY --from=packages /venv /venv
WORKDIR /app
COPY agents agents
# One thread for each Tesseract: Cloud Run gives one CPU, and more threads only wait for each other.
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OMP_THREAD_LIMIT=1 HOST=0.0.0.0 PORT=8080 \
    PYDANTIC_AI_NO_BANNER=1
USER app
RUN python -c "import agents.intake.hosted.app, pydantic_ai.models.openai" && tesseract --version
CMD ["python", "-m", "agents.intake.hosted.app"]
