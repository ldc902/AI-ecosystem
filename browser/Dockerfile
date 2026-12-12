FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir "playwright>=1.55,<2.0" \
    && python -m playwright install --with-deps chromium

COPY worker.py execute.py /app/

RUN mkdir -p /jobs /tmp \
    && chmod 700 /jobs \
    && chmod 1777 /tmp

CMD ["python", "/app/worker.py"]
