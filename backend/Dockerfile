FROM python:3.12-slim

WORKDIR /app

# Install system build essentials if needed by dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Pre-cache fastembed BM25 model inside image so cold starts are fast
ENV FASTEMBED_CACHE_PATH=/app/.cache/fastembed
ENV HF_HUB_DISABLE_SYMLINKS_WARNING=1

COPY pyproject.toml ./
COPY app ./app
COPY evals ./evals

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir . \
    && python -c "from fastembed import SparseTextEmbedding; SparseTextEmbedding(model_name='Qdrant/bm25')"

# Create non-root user for Hugging Face Spaces compatibility
RUN useradd -m -u 1000 user \
    && mkdir -p /app/qdrant_local /app/.cache \
    && chown -R user:user /app

USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    QDRANT_URL=/app/qdrant_local

EXPOSE 7860

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]