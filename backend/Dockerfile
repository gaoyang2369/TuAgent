FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
COPY backend ./backend
COPY deploy/start_backend.py ./deploy/start_backend.py
RUN pip install ".[chat-completions,mysql,manual,manual-vector]" ./backend \
    && groupadd --gid 10001 tuagent \
    && useradd --uid 10001 --gid 10001 --no-create-home tuagent \
    && mkdir -p /app/storage \
    && chown -R tuagent:tuagent /app/storage
WORKDIR /app/backend
ARG INSTALL_LOCAL_VOICE=false
RUN if [ "$INSTALL_LOCAL_VOICE" = "true" ]; then \
        apt-get update && apt-get install -y --no-install-recommends libgomp1 \
        && rm -rf /var/lib/apt/lists/* \
        && pip install --only-binary=:all: sherpa-onnx==2.0.3 \
        && python -c "from sherpa_onnx import KeywordSpotter, OfflineRecognizer"; \
    fi
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)" || exit 1
ENTRYPOINT ["python", "/app/deploy/start_backend.py"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
