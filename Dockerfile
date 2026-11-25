FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc default-libmysqlclient-dev ffmpeg pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY requirements/base.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Backoffice renderer (Mateu Vaadin web page). Same version as mateu-ui in requirements/base.txt.
ARG MATEU_VERSION=3.0.6
ARG MATEU_VAADIN_SHA256=78e68798e5c4ccd1d00be3c210ca3b696c9bf5faaa42998e0e2dcf18d8cf23d6
ADD --checksum=sha256:${MATEU_VAADIN_SHA256} \
    https://repo1.maven.org/maven2/io/mateu/mateu-vaadin/${MATEU_VERSION}/mateu-vaadin-${MATEU_VERSION}.jar \
    /opt/mateu/mateu-vaadin.jar
ENV MATEU_UI=/opt/mateu/mateu-vaadin.jar

COPY . .

# `app` console command (generate-key, create-superuser, reset-password).
RUN printf '#!/bin/sh\ncd /app && exec python -m app "$@"\n' > /usr/local/bin/app \
    && chmod +x /usr/local/bin/app

EXPOSE 8000
