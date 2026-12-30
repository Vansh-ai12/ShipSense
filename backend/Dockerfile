FROM python:3.12-slim AS builder

WORKDIR /build
COPY requirements.txt ./
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

FROM python:3.12-slim AS runtime
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY app ./app
COPY dashboard ./dashboard
COPY AI_agent ./AI_agent
COPY db ./db
COPY services ./services
COPY workers ./workers
COPY migrations ./migrations
COPY scripts.py ./scripts.py
COPY create_client.py ./create_client.py
COPY alembic.ini ./alembic.ini
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
