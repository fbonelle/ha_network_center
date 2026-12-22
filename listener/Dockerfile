# Passive Wi-Fi listener for Network Center.
#
# Targets:
#   test     runs the unit tests inside the image (the CI builds it)
#   runtime  the service (default)
#
# The base image is Debian trixie with Python 3.14, named by its tag and pinned by its digest:
# an image built twice starts from the same layers, and Dependabot proposes the next digest
# (.github/dependabot.yml). The listener needs libpcap (to compile its kernel filter, loaded
# with ctypes) and iw (to drive the card in monitor mode); nothing else is installed.
FROM python:3.15-slim-trixie@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f AS base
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
# Scapy (synthetic frames), jsonschema (payload schema) and coverage, in the test image only.
COPY requirements-test.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements-test.lock
COPY tests ./tests
COPY contract.schema.json pyproject.toml ./
# The tests, then the share of the service they run: under the threshold of pyproject.toml the build fails.
RUN PYTHONPATH=/app/src:/app/tests python -W error::RuntimeWarning -m coverage run -m unittest discover -s tests -p "test_*.py" \
    && python -m coverage report

FROM base AS runtime
LABEL org.opencontainers.image.title="Network Center Wi-Fi listener" \
      org.opencontainers.image.description="Hears the clients of declared Wi-Fi access points and publishes them to Home Assistant through MQTT." \
      org.opencontainers.image.source="https://github.com/fbonelle/ha_network_center" \
      org.opencontainers.image.licenses="GPL-3.0-only"
# The service installs nothing once it is built, so pip leaves the image that is distributed.
# pip carries its own copy of parts of other packages (a part of setuptools among them), which
# an image scanner reports with the vulnerabilities of those packages: without pip the image
# holds the listener's three pinned dependencies and nothing else to inventory. The test image
# and the type check start from the base stage, where pip stays.
RUN python -m pip uninstall --yes --quiet pip
# Monitor mode and raw capture need NET_ADMIN and NET_RAW, granted by the compose file to
# this process only; every other capability is dropped there.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-m", "hnc_listener", "health"]
ENTRYPOINT ["python", "-m", "hnc_listener"]
