# Backend image: serves api, worker and bootstrap (different commands).
# Build context = repo root.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    FASTEMBED_CACHE_PATH=/opt/fastembed \
    EMBEDDING_MODEL=BAAI/bge-small-en-v1.5

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ripgrep ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

# Dependencies first (layer cache): read them straight from pyproject.toml.
COPY backend/pyproject.toml ./pyproject.toml
RUN python -c "import tomllib; d = tomllib.load(open('pyproject.toml', 'rb')); print('\n'.join(d['project']['dependencies']))" > /tmp/requirements.txt \
 && pip install -r /tmp/requirements.txt

# Pre-download the embedding model so runtime needs no network for embeddings.
RUN python -c "import os; from fastembed import TextEmbedding; TextEmbedding(os.environ['EMBEDDING_MODEL'], cache_dir=os.environ['FASTEMBED_CACHE_PATH'])"

COPY backend/ /app/backend/
COPY infra/policy.yaml /app/infra/policy.yaml
COPY knowledge/ /app/knowledge/
# CollectPro source (pushed to Gitea by bootstrap). GROUND_TRUTH.md lives outside this
# folder and is also excluded by .dockerignore.
COPY sandbox/collectpro/ /app/sandbox/collectpro/

ENV PYTHONPATH=/app/backend \
    POLICY_FILE=/app/infra/policy.yaml \
    KNOWLEDGE_DIR=/app/knowledge \
    COLLECTPRO_SOURCE_DIR=/app/sandbox/collectpro

RUN git config --system user.name "resolve-bot" \
 && git config --system user.email "resolve-bot@resolve.local" \
 && git config --system init.defaultBranch main \
 && git config --system --add safe.directory '*'

EXPOSE 8000
CMD ["uvicorn", "resolve.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
