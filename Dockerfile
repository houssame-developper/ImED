# Development image used by both the API and the Celery worker.
FROM python:3.12-slim

# Keep logs unbuffered and avoid writing .pyc files in the container.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy only what the build needs, so dependency layers stay cached.
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install --no-cache-dir .

# Run as a non-root user inside the container.
RUN useradd --create-home --uid 1000 appuser
USER appuser

EXPOSE 8000

# Default command: the API. The worker service overrides it in docker-compose.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
