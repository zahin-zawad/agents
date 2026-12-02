# Python agent and dashboard API share this image.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv/agent:/srv

WORKDIR /srv

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY agent/pyproject.toml /srv/agent/pyproject.toml
COPY agent/app /srv/agent/app
RUN pip install --no-cache-dir /srv/agent

COPY profiles /srv/profiles
COPY scripts /srv/scripts
COPY dashboard /srv/dashboard

EXPOSE 8090
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090"]
