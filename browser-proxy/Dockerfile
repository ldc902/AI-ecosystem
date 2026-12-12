FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app
COPY worker.py /app/worker.py

RUN groupadd --gid 10001 browserproxy \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin browserproxy

USER 10001:10001
EXPOSE 3128
CMD ["python", "/app/worker.py"]
