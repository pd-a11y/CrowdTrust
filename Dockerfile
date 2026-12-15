# The backend's image (system design 4.1.9, figure 4.10): built by CD on every merge to main,
# tagged with the commit, pushed to Artifact Registry and deployed as a Cloud Run revision.
# The model weights, when ml/MODEL_MANIFEST.json names some, are downloaded into ml/artifacts/
# before the build and baked in, so a revision always runs a known set (MODEL_VERSION).
#
#   docker build --build-arg GIT_SHA=$(git rev-parse HEAD) -t crowdtrust-api .
#   docker run --rm -p 8080:8080 -e CROWDTRUST_STORE=memory crowdtrust-api
#
# The container holds no key: Firestore and Secret Manager are reached with the service
# account Cloud Run runs it as, and the secrets of 4.1.7 arrive as environment variables (NFR-SC-2).

FROM python:3.12-slim

ARG GIT_SHA=unknown
ARG MODEL_VERSION=stub-0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MODEL_VERSION=${MODEL_VERSION} \
    CROWDTRUST_GIT_SHA=${GIT_SHA} \
    PORT=8080

LABEL org.opencontainers.image.title="CrowdTrust API" \
      org.opencontainers.image.source="https://github.com/pd-a11y/CrowdTrust" \
      org.opencontainers.image.revision=${GIT_SHA}

WORKDIR /app

# The base image's Debian packages, brought up to date at build time: the tag can lag behind
# Debian's security updates, and CD stops a deployment on a HIGH or CRITICAL finding in the
# image's scan (4.3, appendix D), but for one that Debian has not fixed yet and that
# .github/image-scan-accepted.toml accepts until a date. Nothing is installed with apt, so a Debian
# package here is always one of the base image. The package lists go in the same layer, so the
# image keeps none.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
    && rm -rf /var/lib/apt/lists/*

# The dependencies first, so a code change does not reinstall them.
COPY backend/requirements.txt backend/requirements.txt
RUN python -m pip install -r backend/requirements.txt

# The service and the modules it imports; the contract's artifact for the Ethereum client.
COPY backend/ backend/
COPY crowd/ crowd/
COPY factcheck/ factcheck/
COPY ml/ ml/
COPY docs/chain/CrowdTrustAudit.json docs/chain/CrowdTrustAudit.json

RUN useradd --no-create-home --uid 10001 --shell /usr/sbin/nologin crowdtrust
USER crowdtrust

EXPOSE 8080

# One worker: the model is loaded once per process and inference runs one at a time (4.2.4), and
# Cloud Run scales instances. The rate-limit counts and the registrations are in Firestore, shared by
# every instance.
# The service writes its own request line, so uvicorn's access log is off.
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8080} --log-level ${UVICORN_LOG_LEVEL:-warning} --no-access-log"]
