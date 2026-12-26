FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp/home \
    TMPDIR=/tmp

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git nodejs npm libicu76 libssl3t64 libgssapi-krb5-2 \
    && curl -fsSL https://github.com/PowerShell/PowerShell/releases/download/v7.7.0/powershell-7.7.0-linux-x64.tar.gz -o /tmp/powershell.tar.gz \
    && echo "C89D9C682D2C403DFE726F3DF948E359675235A5BD6FAB535776DE69729CA0CB  /tmp/powershell.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/microsoft/powershell/7 \
    && tar -xzf /tmp/powershell.tar.gz -C /opt/microsoft/powershell/7 \
    && chmod +x /opt/microsoft/powershell/7/pwsh \
    && ln -sf /opt/microsoft/powershell/7/pwsh /usr/bin/pwsh \
    && mkdir -p /tmp/home \
    && test "$(pwsh -NoLogo -NoProfile -NonInteractive -Command '$PSVersionTable.PSVersion.ToString()')" = "7.7.0" \
    && rm -f /tmp/powershell.tar.gz \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir "PyYAML>=6.0,<7.0" "jsonschema>=4.23,<5.0" pytest \
    && adduser --disabled-password --gecos "" --uid 10001 sandbox \
    && mkdir -p /jobs/inbox /jobs/processing /jobs/outbox \
    && chown -R root:10001 /jobs \
    && chmod -R 0770 /jobs

COPY --chown=sandbox:sandbox runner.py /runner.py

USER 0:10001
WORKDIR /tmp

ENTRYPOINT ["python", "/runner.py"]
