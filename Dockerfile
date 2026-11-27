FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    lm-sensors smartmontools iputils-ping \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY frontend /app/frontend
COPY agent /app/agent

WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1
EXPOSE 8440

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8440"]
