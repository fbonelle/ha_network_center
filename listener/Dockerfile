# Passive Wi-Fi listener for Network Center.
#
# Targets:
#   test     runs the unit tests inside the image (the CI builds it)
#   runtime  the service (default)
#
# The base image is Debian trixie with Python 3.14. The listener needs libpcap (to compile
# its kernel filter, loaded with ctypes) and iw (to drive the card in monitor mode); nothing
# else is installed.
ARG PYTHON_IMAGE=python:3.14-slim-trixie

FROM ${PYTHON_IMAGE} AS base
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpcap0.8t64 iw \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src
WORKDIR /app
# Every dependency, direct or transitive, is pinned with its hashes.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY src ./src

FROM base AS test
# Scapy (synthetic frames) and jsonschema (payload schema), in the test image only.
COPY requirements-test.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements-test.lock
COPY tests ./tests
COPY contract.schema.json ./
RUN PYTHONPATH=/app/src:/app/tests python -W error::RuntimeWarning -m unittest discover -s tests -p "test_*.py"

FROM base AS runtime
LABEL org.opencontainers.image.title="Network Center Wi-Fi listener" \
      org.opencontainers.image.description="Hears the clients of declared Wi-Fi access points and publishes them to Home Assistant through MQTT." \
      org.opencontainers.image.source="https://github.com/fbonelle/ha_network_center" \
      org.opencontainers.image.licenses="GPL-3.0-only"
# Monitor mode and raw capture need NET_ADMIN and NET_RAW, granted by the compose file to
# this process only; every other capability is dropped there.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-m", "hnc_listener", "health"]
ENTRYPOINT ["python", "-m", "hnc_listener"]
