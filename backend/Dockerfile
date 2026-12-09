FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as an ordinary user. /app/media (uploads) and /app/staticfiles are mounted volumes in production.
RUN useradd --system --create-home --uid 10001 app \
    && mkdir -p /app/media /app/staticfiles && chown -R app:app /app/media /app/staticfiles \
    && chmod +x /app/deploy-entrypoint.sh
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 CMD ["python", "healthcheck.py"]
# Development (docker-compose.yml) overrides the command; production uses deploy-entrypoint.sh (compose.prod.yml).
CMD ["./deploy-entrypoint.sh", "web"]
