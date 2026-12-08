# Akamai Cloud Pulse -> Datadog forwarder (no Datadog Agent).
# Build from the repository root:
#   docker build -f deploy/forwarder/Dockerfile -t <IMAGE> .
FROM python:3.13-slim

LABEL org.opencontainers.image.source="https://github.com/ymori-aka/datadog-akamai-cloud-pulse" \
      org.opencontainers.image.description="Send Akamai Cloud Pulse metrics to Datadog without the Datadog Agent (unofficial)" \
      org.opencontainers.image.licenses="BSD-3-Clause"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ASSETS_DIR=/opt/akamai-cloud-pulse/assets

COPY akamai_cloud_pulse /src/akamai_cloud_pulse
COPY forwarder /src/forwarder
RUN pip install /src/akamai_cloud_pulse /src/forwarder \
    && mkdir -p /opt/akamai-cloud-pulse \
    && cp -r /src/akamai_cloud_pulse/assets "$ASSETS_DIR" \
    && rm -rf /src \
    && useradd --system --uid 10001 --no-create-home forwarder

USER 10001
ENTRYPOINT ["akamai-cloud-pulse-forwarder"]
CMD ["run"]
