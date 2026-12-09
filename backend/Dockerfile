# Build context: repo root
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONPATH=/app/backend
WORKDIR /app
COPY shared /app/shared
COPY backend /app/backend
RUN pip install /app/shared /app/backend \
    && useradd --uid 10001 --create-home app \
    && mkdir -p /data && chown app:app /data
USER app
EXPOSE 8000
# 1 tiến trình duy nhất (không --workers): rate limit trong bộ nhớ và vòng job nền dựa vào điều này
CMD ["uvicorn", "tutor.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
