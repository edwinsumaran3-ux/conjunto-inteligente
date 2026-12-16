FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app
COPY requirements.lock .
RUN pip install --require-hashes --no-cache-dir -r requirements.lock
COPY src ./src
RUN useradd -r -u 10001 vigia && mkdir -p /var/lib/edge && chown -R vigia:vigia /var/lib/edge
USER vigia
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8000"]
