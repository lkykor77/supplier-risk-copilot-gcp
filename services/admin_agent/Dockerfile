FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    GOOGLE_GENAI_USE_VERTEXAI=TRUE \
    GOOGLE_CLOUD_LOCATION=europe-west4

WORKDIR /app

COPY services/admin_agent/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY services/ ./services/
COPY prompts/ ./prompts/

RUN useradd --create-home --shell /bin/bash agentuser && chown -R agentuser:agentuser /app
USER agentuser

EXPOSE 8080

CMD ["uvicorn", "services.admin_agent.app:app", "--host", "0.0.0.0", "--port", "8080"]
