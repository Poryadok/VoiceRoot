#!/usr/bin/env bash
# CI-only cached image builds for local-ci-parity (TT CI-PARITY). Local
# `make backend-image-ci` stays plain docker build. GHA cache scopes match the
# existing workflow jobs byte-for-byte (backend-<svc>, no version=); content
# caches only, no validator-result caching (gate-policy).
set -euo pipefail

ROOT="${1:?root required}"
BUILDER="${2:?buildx builder name required}"
cd "${ROOT}"

services="$(sed -n 's/^GO_SERVICES := //p' Makefile)"
[[ -n "${services}" ]] || { echo "cannot read GO_SERVICES from Makefile" >&2; exit 1; }

for svc in ${services}; do
  if grep -qx "${svc}" scripts/ci/backend-docker-context.txt; then
    ctx="src/backend"
  else
    ctx="src/backend/${svc}"
  fi
  start=${SECONDS}
  docker buildx build --builder "${BUILDER}" \
    --file "src/backend/${svc}/Dockerfile" \
    --tag "voice-${svc}:local" --load \
    --cache-from "type=gha,scope=backend-${svc}" \
    --cache-to "type=gha,scope=backend-${svc},mode=max,ignore-error=true" \
    "${ctx}"
  echo "image ${svc} seconds=$((SECONDS - start))"
done

start=${SECONDS}
docker buildx build --builder "${BUILDER}" \
  --file src/backend/auth/Dockerfile \
  --tag voice-auth:local --load \
  --cache-from type=gha,scope=backend-auth \
  --cache-to type=gha,scope=backend-auth,mode=max,ignore-error=true \
  .
echo "image auth seconds=$((SECONDS - start))"
echo "parity cached images: all builds passed"
