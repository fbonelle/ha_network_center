# The agent of Network Center.
#
# Built from the root of the repository, for the processor of the machine that builds it:
#   docker build -f agent/Dockerfile .
# Targets:
#   test     runs the unit tests inside the image (the CI builds it)
#   runtime  the service (default)
#
# The base image is Debian trixie with the Python its tag names, pinned by the digest of its
# list of platforms: an image built twice starts from the same layers, on a PC as on an ARM
# board, and Dependabot proposes the next digest (.github/dependabot.yml). That tag is the one
# place the Python version of the agent is written: the Agent workflow reads it there to
# compile the lock files and to check the types. Listening to the Wi-Fi needs libpcap (to
# compile its kernel filter, loaded with ctypes) and iw (to drive the card in monitor mode);
# nothing else is installed. The two Debian packages carry no version: Debian withdraws a
# version from its archive once it is replaced, so a pinned one would break the build, and
# what the digest of the base image does not fix is watched by the scan of the image, on
# every change and every night.
FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS base
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpcap0.8t64 iw \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src
WORKDIR /app
# Every dependency, direct or transitive, is pinned with its hashes, and is installed as its
# authors built it: nothing is compiled here.
COPY agent/requirements.lock ./
RUN pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements.lock
COPY agent/src ./src
# The questions asked of a network, written once for the integration and the agent.
COPY custom_components/ha_network_center/probes ./src/hnc_agent/probes

FROM base AS test
# Scapy (synthetic frames), jsonschema (payload schemas) and coverage, in the test image only.
COPY agent/requirements-test.lock ./
RUN pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements-test.lock
COPY agent/tests ./tests
COPY agent/*.schema.json agent/pyproject.toml ./
# The tests, then the share of the service they run: under the threshold of pyproject.toml the build fails.
RUN PYTHONPATH=/app/src:/app/tests python -W error::RuntimeWarning -m coverage run -m unittest discover -s tests -p "test_*.py" \
    && python -m coverage report

FROM base AS runtime
# The four-part version of the release, given by the workflows that build the image.
ARG VERSION=development
LABEL org.opencontainers.image.title="Network Center agent" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.description="The agent of Network Center, a Home Assistant integration. It sees the devices of the network it stands on (address sweep, arrivals, names, ping, Wi-Fi listening) and tells Home Assistant, through MQTT or a direct encrypted connection. Each function stays off until you turn it on." \
      org.opencontainers.image.url="https://github.com/fbonelle/ha_network_center" \
      org.opencontainers.image.documentation="https://github.com/fbonelle/ha_network_center/blob/main/agent/README.md" \
      org.opencontainers.image.source="https://github.com/fbonelle/ha_network_center" \
      org.opencontainers.image.licenses="GPL-3.0-only"
# The service installs nothing once it is built, so pip leaves the image that is distributed.
# pip carries its own copy of parts of other packages (a part of setuptools among them), which
# an image scanner reports with the vulnerabilities of those packages: without pip the image
# holds the pinned dependencies of the agent and nothing else to inventory. The test image
# and the type check start from the base stage, where pip stays.
RUN python -m pip uninstall --yes --quiet pip
# NET_RAW lets the agent ping and hear the devices that arrive; NET_ADMIN, asked only to
# listen to the Wi-Fi, drives the card. The compose file grants them to this process alone and
# drops every other capability.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-m", "hnc_agent", "health"]
ENTRYPOINT ["python", "-m", "hnc_agent"]
