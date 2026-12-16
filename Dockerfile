FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc default-libmysqlclient-dev ffmpeg pkg-config \
    && rm -rf /var/lib/apt/lists/*

# mysqldump for the database backups (B-080, decision 38b): Oracle's client, 8.4.13 (published 2026-10-15; the
# repository index only offers its latest version, so each package is pinned by URL and checksum). amd64 only.
ARG MYSQL_POOL=https://repo.mysql.com/apt/debian/pool/mysql-8.4-lts/m/mysql-community
ADD --checksum=sha256:f78faa8025854d28497e8b5017fe27f6ea7809d7e25f97198951ef23735f6c8a \
    ${MYSQL_POOL}/mysql-common_8.4.13-1debian13_amd64.deb /tmp/mysql/
ADD --checksum=sha256:86a194d096a0fbc7a2c9d3177f8b6d5366bab72e59d91cbf6434ad76155f0148 \
    ${MYSQL_POOL}/mysql-community-client-plugins_8.4.13-1debian13_amd64.deb /tmp/mysql/
ADD --checksum=sha256:cd2b14f9792f8e1e87bcc537b1cc043e78221947ee71904dc852f03d10523129 \
    ${MYSQL_POOL}/mysql-community-client-core_8.4.13-1debian13_amd64.deb /tmp/mysql/
ADD --checksum=sha256:449055124292320a929fa446f3f3e0a703780ba2ca072d173ee319324778cde7 \
    ${MYSQL_POOL}/mysql-community-client_8.4.13-1debian13_amd64.deb /tmp/mysql/
RUN apt-get update \
    && apt-get install -y --no-install-recommends /tmp/mysql/*.deb \
    && rm -rf /tmp/mysql /var/lib/apt/lists/*

# The dump programs of the other engines (B-096). Installing Debian's mariadb-client would remove MySQL's, so only its
# two programs are taken out of the package. pg_dump must not be older than the server: 17 here.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-17 libncurses6 \
    && mkdir /tmp/mariadb && chown _apt /tmp/mariadb && cd /tmp/mariadb \
    && apt-get download mariadb-client mariadb-client-core \
    && for package in *.deb; do dpkg -x "$package" files; done \
    && install -t /usr/local/bin files/usr/bin/mariadb files/usr/bin/mariadb-dump \
    && mariadb --version && mariadb-dump --version && pg_dump --version && mysqldump --version \
    && rm -rf /tmp/mariadb /var/lib/apt/lists/*

COPY requirements/base.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# Backoffice renderer (Mateu Primer web page). Same version as mateu-ui in requirements/base.txt.
ARG MATEU_VERSION=3.0.25
ARG MATEU_PRIMER_SHA256=f2dab4d23abbfcd3e5c344efc771712c107aaa1e08ec2dc975b081317a8f1979
ADD --checksum=sha256:${MATEU_PRIMER_SHA256} \
    https://repo1.maven.org/maven2/io/mateu/mateu-primer/${MATEU_VERSION}/mateu-primer-${MATEU_VERSION}.jar \
    /opt/mateu/mateu-primer.jar
ENV MATEU_UI=/opt/mateu/mateu-primer.jar

COPY . .

# `app` console command (generate-key, create-superuser, reset-password).
RUN printf '#!/bin/sh\ncd /app && exec python -m app "$@"\n' > /usr/local/bin/app \
    && chmod +x /usr/local/bin/app

EXPOSE 8000
