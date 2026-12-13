# CollectPro runtime. Build context = repo root.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app COLLECTPRO_LOG_DIR=/data/collectpro/logs COLLECTPRO_ENV=staging
WORKDIR /app
COPY sandbox/collectpro/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt
COPY sandbox/collectpro/ /app/
RUN mkdir -p /data/collectpro/logs
EXPOSE 8100
# Seeds the DB on first start (if empty), writes historical logs to the volume, serves on 8100.
CMD ["python", "-m", "collectpro.entrypoint"]
