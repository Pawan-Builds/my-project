FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HOME=/tmp
WORKDIR /app
COPY packages/platform-common /packages/platform-common
COPY services/pipeline-service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir /packages/platform-common
COPY services/pipeline-service/app ./app
RUN mkdir -p /tmp/byoc-builds /tmp/trivy-cache \
    && chown -R 65532:65532 /tmp/byoc-builds /tmp/trivy-cache /app
USER 65532:65532

FROM base AS api
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM moby/buildkit:v0.35.2 AS buildkit-client

FROM base AS worker
ARG TRIVY_VERSION=0.77.0
ARG TRIVY_SHA256=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl tar skopeo \
    && rm -rf /var/lib/apt/lists/*
COPY --from=buildkit-client /usr/bin/buildctl /usr/local/bin/buildctl
RUN curl -fsSL "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz" -o /tmp/trivy.tar.gz \
    && echo "${TRIVY_SHA256}  /tmp/trivy.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/trivy.tar.gz -C /usr/local/bin trivy \
    && rm -f /tmp/trivy.tar.gz \
    && chmod 0755 /usr/local/bin/trivy \
    && chown -R 65532:65532 /tmp/byoc-builds /tmp/trivy-cache /app
USER 65532:65532
CMD ["python", "-m", "app.worker"]
