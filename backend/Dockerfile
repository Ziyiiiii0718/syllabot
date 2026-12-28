# Syllabot API container. Build from the repository root (the schema lives in supabase/):
#
#   docker build -f backend/Dockerfile -t syllabot-api .
#   docker run --rm -p 8000:8000 --env-file .env syllabot-api
#
# The image holds code only. Course files and the index are never copied in: in production
# the chunks live in Supabase (SYLLABOT_VECTOR_STORE=pgvector).
FROM python:3.12-slim

# WITH_ML=true adds sentence-transformers + CPU-only PyTorch for SYLLABOT_EMBEDDER=sbert.
# It makes the image about 1 GB bigger and needs more than 512 MB of RAM at run time.
ARG WITH_ML=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

COPY backend/requirements.txt backend/requirements-pg.txt backend/requirements-ml.txt backend/
RUN pip install -r backend/requirements-pg.txt \
 && if [ "$WITH_ML" = "true" ]; then \
      pip install torch --index-url https://download.pytorch.org/whl/cpu \
      && pip install -r backend/requirements-ml.txt; \
    fi

# Not pip-installed on purpose: config.py finds supabase/ and data/ relative to its own
# folder, so the package runs from /app/backend via PYTHONPATH.
COPY backend/syllabot backend/syllabot
COPY supabase supabase
# The quest page falls back to examples/quest_bank.example.json when no bank has been made.
COPY examples examples
ENV PYTHONPATH=/app/backend

# Run as an unprivileged user. HOME is writable so model caches have somewhere to go.
RUN useradd --create-home --uid 10001 syllabot \
 && mkdir -p /app/data \
 && chown -R syllabot /app/data
USER syllabot

WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4)"

# Hosts such as Render set $PORT; locally it defaults to 8000.
CMD ["sh", "-c", "exec uvicorn syllabot.api:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
