FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

COPY services/admin_console/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY services/ ./services/
COPY prompts/ ./prompts/

RUN useradd --create-home --shell /bin/bash consoleuser && chown -R consoleuser:consoleuser /app
USER consoleuser

EXPOSE 8080

CMD ["uvicorn", "services.admin_console.app:app", "--host", "0.0.0.0", "--port", "8080"]
