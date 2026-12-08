FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp/home \
    TMPDIR=/tmp

RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs npm \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir pytest \
    && adduser --disabled-password --gecos "" --uid 10001 sandbox \
    && mkdir -p /jobs/inbox /jobs/processing /jobs/outbox /tmp/home \
    && chown -R root:10001 /jobs \
    && chmod -R 0770 /jobs \
    && chown -R 10001:10001 /tmp/home

COPY --chown=sandbox:sandbox runner.py /runner.py

USER 0:0
WORKDIR /tmp

ENTRYPOINT ["python", "/runner.py"]
