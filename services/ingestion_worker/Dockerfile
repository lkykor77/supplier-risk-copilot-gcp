FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./services/ingestion_worker/

RUN useradd --create-home --shell /bin/bash worker && chown -R worker:worker /app
USER worker

ENTRYPOINT ["python", "-m", "services.ingestion_worker.pipeline"]
