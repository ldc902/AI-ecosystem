FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp/home \
    TMPDIR=/tmp

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git nodejs npm \
    && . /etc/os-release \
    && test "$ID" = "debian" \
    && curl -fsSL "https://packages.microsoft.com/config/debian/$VERSION_ID/packages-microsoft-prod.deb" -o /tmp/packages-microsoft-prod.deb \
    && dpkg -i /tmp/packages-microsoft-prod.deb \
    && rm -f /tmp/packages-microsoft-prod.deb \
    && apt-get update \
    && apt-get install -y --no-install-recommends powershell \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir pytest \
    && adduser --disabled-password --gecos "" --uid 10001 sandbox \
    && mkdir -p /jobs/inbox /jobs/processing /jobs/outbox \
    && chown -R root:10001 /jobs \
    && chmod -R 0770 /jobs

COPY --chown=sandbox:sandbox runner.py /runner.py

USER 0:10001
WORKDIR /tmp

ENTRYPOINT ["python", "/runner.py"]
