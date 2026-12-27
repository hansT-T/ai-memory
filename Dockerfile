FROM python:3.12-slim
ENV AI_MEMORY_EXTERNAL_WORKER=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SHIYI_HOME=/data AI_MEMORY_HISTORY_HOME=/history
WORKDIR /app
COPY attachments.py quota.py desktop_bridge.py codex_link.py chat_runner.py chat_store.py chat_worker.py ./
COPY memory_layers.py ai_store.py ai_jobs.py model_runner.py main.py web.py storage.py runtime_paths.py codex_source.py other_sources.py intelligence.py vectors.py portable_vectors.py memory_mcp.py recall_hook.py ./
COPY static/ ./static/
ARG APP_UID=1000
ARG APP_GID=1000
RUN test "$APP_UID" -gt 0 && test "$APP_GID" -ge 0 && \
    mkdir -p /data /history && chown "$APP_UID:$APP_GID" /data && chmod 700 /data && \
    python -B -c "from main import check_runtime; check_runtime()"
USER $APP_UID:$APP_GID
EXPOSE 17863
HEALTHCHECK --interval=10s --timeout=4s --retries=5 CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:17863/api/status', timeout=3).read()"
CMD ["python","-B","main.py","--container"]
