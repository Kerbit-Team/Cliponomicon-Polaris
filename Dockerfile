FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc default-libmysqlclient-dev ffmpeg pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY requirements/base.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY . .

# `app` console command (generate-key, create-superuser, reset-password).
RUN printf '#!/bin/sh\ncd /app && exec python -m app "$@"\n' > /usr/local/bin/app \
    && chmod +x /usr/local/bin/app

EXPOSE 8000
