FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp PYTHONPATH=/app
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends iputils-ping libcap2-bin ca-certificates \
    && (setcap -r /usr/bin/ping || test -z "$(getcap /usr/bin/ping)") \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 16001 jasmine && useradd --uid 16001 --gid 16001 --no-create-home jasmine
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY backend backend
COPY migrations migrations
COPY alembic.ini .
RUN mkdir -p /secrets /trust /run/jasmine /data \
    && chmod 0755 /secrets /trust /run/jasmine /data \
    && chmod -R a+rX /app
USER 16001:16001
