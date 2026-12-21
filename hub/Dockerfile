# ICF Space Screen Hub – Phase 1 (Backend only).
# Phase 3 adds a Node build stage for hub/frontend -> /app/static.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    TZ=Europe/Berlin

WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 1000 --create-home hub \
 && mkdir -p /app/data/db /app/data/media /app/data/screenshots \
 && chown -R hub:hub /app/data

COPY backend/app ./app
USER hub
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/api/health')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
