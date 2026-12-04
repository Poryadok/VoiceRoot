#!/usr/bin/env bash
# Hosted local-ci-parity orchestration (CI only; TT CI-PARITY). Phase 1 prereqs
# (check-toolchain compose-config-ci buf-ci go-mod-resolve-all) run via make
# build-all-ci. Phase 2 overlaps the go lanes with golangci and auth mvn.
# Phase 3 overlaps gateway race with cached image builds. flutter-ci remains the
# job's own final step. Every lane exit code is checked; failures print full logs.
set -uo pipefail

ROOT="${1:?root required}"
cd "${ROOT}"
LOGDIR="${RUNNER_TEMP:-${ROOT}/tmp}/parity"
mkdir -p "${LOGDIR}"
LANE_FLAGS="${GO_TEST_LANE_FLAGS:--p 1}"

echo "== parity phase 2: go lanes + golangci + throttled auth (JVM cap) =="
bash scripts/ci/backend-test-lanes.sh "${ROOT}" "${LANE_FLAGS}" >"${LOGDIR}/go-lanes.log" 2>&1 &
pid_go=$!
make golangci-ci >"${LOGDIR}/golangci.log" 2>&1 &
pid_lint=$!
MAVEN_OPTS="-Xmx1536m -XX:ParallelGCThreads=2" make auth-test-ci >"${LOGDIR}/auth.log" 2>&1 &
pid_auth=$!

rc_go=0; rc_lint=0; rc_auth=0
wait "${pid_go}" || rc_go=$?
wait "${pid_lint}" || rc_lint=$?
wait "${pid_auth}" || rc_auth=$?

cat "${LOGDIR}/go-lanes.log"
if [[ ${rc_lint} -ne 0 ]]; then echo "== golangci FAILURE =="; cat "${LOGDIR}/golangci.log"; fi
if [[ ${rc_auth} -ne 0 ]]; then echo "== auth FAILURE =="; cat "${LOGDIR}/auth.log"; fi
if [[ $((rc_go + rc_lint + rc_auth)) -ne 0 ]]; then
  echo "parity phase 2 failed (go=${rc_go} golangci=${rc_lint} auth=${rc_auth})" >&2
  exit 1
fi

echo "== parity phase 3: gateway race + cached images =="
make gateway-test-race-ci GO_TEST_FLAGS="${LANE_FLAGS} ./..." >"${LOGDIR}/race.log" 2>&1 &
pid_race=$!
bash scripts/ci/backend-image-buildx.sh "${ROOT}" "${CI_BUILDX_BUILDER:?CI_BUILDX_BUILDER required}" >"${LOGDIR}/images.log" 2>&1 &
pid_img=$!

rc_race=0; rc_img=0
wait "${pid_race}" || rc_race=$?
wait "${pid_img}" || rc_img=$?
if [[ ${rc_race} -ne 0 ]]; then echo "== race FAILURE =="; cat "${LOGDIR}/race.log"; fi
if [[ ${rc_img} -ne 0 ]]; then echo "== images FAILURE =="; cat "${LOGDIR}/images.log"; fi
if [[ $((rc_race + rc_img)) -ne 0 ]]; then
  echo "parity phase 3 failed (race=${rc_race} images=${rc_img})" >&2
  exit 1
fi
echo "parity build-all-ci: phases 2-3 passed"
