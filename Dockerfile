FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc default-libmysqlclient-dev ffmpeg pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY requirements/base.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Backoffice renderer (Mateu Primer web page). Same version as mateu-ui in requirements/base.txt.
ARG MATEU_VERSION=3.0.11
ARG MATEU_PRIMER_SHA256=b0a5f995d3d5a0535ce839d24ce199a409f55008a8f05262793a0c138e861990
ADD --checksum=sha256:${MATEU_PRIMER_SHA256} \
    https://repo1.maven.org/maven2/io/mateu/mateu-primer/${MATEU_VERSION}/mateu-primer-${MATEU_VERSION}.jar \
    /opt/mateu/mateu-primer.jar
ENV MATEU_UI=/opt/mateu/mateu-primer.jar

COPY . .

# `app` console command (generate-key, create-superuser, reset-password).
RUN printf '#!/bin/sh\ncd /app && exec python -m app "$@"\n' > /usr/local/bin/app \
    && chmod +x /usr/local/bin/app

EXPOSE 8000
