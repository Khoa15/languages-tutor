# Build context: repo root
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONPATH=/app/planner
WORKDIR /app
COPY shared /app/shared
COPY planner /app/planner
RUN pip install /app/shared /app/planner \
    && useradd --uid 10001 --create-home app
USER app
EXPOSE 8001
# 1 tiến trình; job lập roadmap chạy song song bằng asyncio
CMD ["uvicorn", "planner.main:app", "--host", "0.0.0.0", "--port", "8001"]
