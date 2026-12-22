FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# pyproject.toml names SPEC.md as the package readme.
COPY pyproject.toml README.md SPEC.md ./
COPY src/ src/
COPY assets/ assets/
COPY config/ config/

RUN pip install --no-cache-dir . \
    && useradd --create-home appuser \
    && chown -R appuser:appuser /app
USER appuser

# `python -m` puts /app first on sys.path. The installed package lacks static/, assets/, and
# config/, so the app must load from /app. One worker: active runs are held in memory.
CMD ["sh", "-c", "exec python -m uvicorn src.api.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --timeout-graceful-shutdown 10"]
