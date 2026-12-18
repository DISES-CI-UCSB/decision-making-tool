FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/backend \
    DMT_METRICS_PIPELINE_PATH=/metrics_pipeline \
    DMT_RELEASE_SPECS_DIR=/data/metrics/release-specs \
    DMT_ARTIFACT_DIR=/backend/runtime-artifacts \
    DMT_CORS_ORIGINS=https://test-priorizandolanaturaleza.parquesnacionales.gov.co \
    MANIFEST_BLOB_URL=https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/releases/catalog-v3-8-0-test-site-stage-b/manifest.json \
    DMT_MANIFEST_URL=https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/releases/catalog-v3-8-0-test-site-stage-b/manifest.json \
    DMT_SPECIES_BITSET_INDEX_URL=https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/runtime-artifacts/species-bitsets-gcs/index.json \
    DMT_DOWNLOAD_CATALOG_PATH=/backend/runtime-artifacts/download-catalog.json \
    DMT_CATALOG_RELEASE_INDEX_URL=https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/catalog-releases/3.8.0-test-site-stage-d2/catalog-release-index.json \
    DMT_PUBLIC_DATA_HOST=https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public

# On start, build missing runtime artifacts and the Signable File Registry in the background.
# Status is in GET /ready under "bootstrap". docker-compose.yml turns this off for the VM.
ENV DMT_AUTO_HYDRATE=true

WORKDIR /backend

RUN apt-get update \
    && apt-get install --no-install-recommends -y libexpat1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./
COPY data/metrics/python/metrics_pipeline /metrics_pipeline
COPY data/metrics/fixtures /data/metrics/fixtures
COPY data/metrics/release-specs /data/metrics/release-specs

RUN chmod +x /backend/docker/entrypoint.sh \
    && useradd --system --uid 10001 --home /backend appuser \
    && mkdir -p /backend/runtime-artifacts /backend/runtime-cache \
    && chown -R appuser:appuser /backend /metrics_pipeline /data

# GET /version reports these. Last, so a new commit does not invalidate the layers above.
# cloudbuild.yaml passes $COMMIT_SHA; on the VM, GIT_SHA=$(git rev-parse HEAD) docker compose build.
ARG GIT_SHA=unknown
ENV DMT_GIT_SHA=${GIT_SHA}
RUN date -u +%Y-%m-%dT%H:%M:%SZ > /backend/.build-time

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"

ENTRYPOINT ["/backend/docker/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
