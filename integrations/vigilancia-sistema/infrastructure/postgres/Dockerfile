FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock /tmp/requirements.lock
RUN pip install --require-hashes --no-cache-dir -r /tmp/requirements.lock
COPY migrate.py ./migrate.py
COPY migrations ./migrations
RUN useradd -r -u 10001 vigia
USER vigia
ENTRYPOINT ["python","migrate.py"]
