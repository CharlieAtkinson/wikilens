FROM python:3.12-slim

WORKDIR /app

RUN mkdir -p /app/qdrant_local /app/.cache && chmod -R 777 /app

ENV HF_HOME=/app/.cache
ENV FASTEMBED_CACHE_PATH=/app/.cache

COPY pyproject.toml .
RUN pip install --no-cache-dir .

COPY app ./app

EXPOSE 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]