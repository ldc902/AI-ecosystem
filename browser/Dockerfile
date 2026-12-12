FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libatomic1 \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir "playwright>=1.55,<2.0" \
    && python -m playwright install --with-deps chromium

COPY worker.py execute.py /app/

RUN groupadd --gid 20000 browser \
    && useradd --uid 20000 --gid 20000 --no-create-home --shell /usr/sbin/nologin browser

RUN mkdir -p /jobs /tmp \
    && chown root:10001 /jobs \
    && chmod 770 /jobs \
    && chmod 1777 /tmp

CMD ["python", "/app/worker.py"]
