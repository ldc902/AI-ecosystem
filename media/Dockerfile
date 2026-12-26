FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libass9 fonts-dejavu-core \
    && ffmpeg -hide_banner -filters 2>&1 | grep -q ' subtitles ' \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 workspace \
    && useradd --uid 10002 --gid 10001 --no-create-home --shell /usr/sbin/nologin media

WORKDIR /app
COPY execute.py worker.py ./
RUN mkdir -p /jobs/inbox /jobs/processing /jobs/outbox /jobs/assets \
    && chown -R root:10001 /jobs \
    && chmod -R 0770 /jobs

USER 0:10001
CMD ["python", "/app/worker.py"]
