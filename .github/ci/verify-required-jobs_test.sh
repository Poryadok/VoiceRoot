#!/usr/bin/env bash
# Unit tests for verify-required-jobs.sh (ci-gate path-filter contract).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SCRIPT="${ROOT}/.github/ci/verify-required-jobs.sh"

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

run_gate() {
  local expect_rc="$1"
  shift
  local out
  out="$(mktemp)"
  set +e
  env JOB_CURRENT_DIFF_CONTRACT=success JOB_FLUTTER_UNIT_TESTS=success JOB_FLUTTER_MUSIC_PROOF=success JOB_FLUTTER_HELP_PROOF=success JOB_FLUTTER_STARTUP_PROOF=success JOB_NATS_HUB_CONFIG_RENDERER_IMAGE=success JOB_BACKEND_AUTH_IMAGE=success "$@" bash "${SCRIPT}" pull_request true auto >"${out}" 2>&1
  local rc=$?
  set -e
  if [[ "${rc}" -ne "${expect_rc}" ]]; then
    cat "${out}" >&2
    rm -f "${out}"
    fail "expected exit ${expect_rc}, got ${rc} (env: $*)"
  fi
  rm -f "${out}"
}

all_jobs_success() {
  JOB_PROTOBUF=success
  JOB_COMPOSE_CONFIG=success
  JOB_CI_SCRIPT_TESTS=success
  JOB_FLUTTER=success
  JOB_FLUTTER_DEVICE_DRIVER=success
  JOB_FLUTTER_WINDOWS=success
  JOB_WEB=success
  JOB_GOLANGCI=success
  JOB_BACKEND_GO_PKG=success
  JOB_NATS_HUB_CONFIG_RENDERER_IMAGE=success
  JOB_BACKEND_GO=success
  JOB_BACKEND_GO_INTEGRATION_PR=success
  JOB_BACKEND_AUTH=success
  JOB_DEVELOPER_PORTAL=success
  JOB_ADMIN=success
}

echo "== docs-only PR skips gate =="
run_gate 0 CODE=false

echo "== non-PR event skips gate =="
set +e
bash "${SCRIPT}" push true auto >/dev/null 2>&1
rc=$?
set -e
[[ "${rc}" -eq 0 ]] || fail "expected exit 0 for non-PR"

echo "== global change requires full tier-1 including Go jobs =="
all_jobs_success
run_gate 0 \
  GLOBAL=true RUN_GO=true RUN_PKG=true \
  JOB_PROTOBUF="${JOB_PROTOBUF}" JOB_COMPOSE_CONFIG="${JOB_COMPOSE_CONFIG}" \
  JOB_CI_SCRIPT_TESTS="${JOB_CI_SCRIPT_TESTS}" \
  JOB_FLUTTER="${JOB_FLUTTER}" JOB_FLUTTER_DEVICE_DRIVER="${JOB_FLUTTER_DEVICE_DRIVER}" \
  JOB_WEB="${JOB_WEB}" JOB_GOLANGCI="${JOB_GOLANGCI}" \
  JOB_BACKEND_GO_PKG="${JOB_BACKEND_GO_PKG}" JOB_BACKEND_GO="${JOB_BACKEND_GO}" \
  JOB_BACKEND_GO_INTEGRATION_PR="${JOB_BACKEND_GO_INTEGRATION_PR}" \
  JOB_BACKEND_AUTH="${JOB_BACKEND_AUTH}" JOB_DEVELOPER_PORTAL="${JOB_DEVELOPER_PORTAL}" \
  JOB_ADMIN="${JOB_ADMIN}"

echo "== global with skipped ci-script-tests fails (regression guard) =="
run_gate 1 \
  GLOBAL=true \
  JOB_PROTOBUF=success JOB_COMPOSE_CONFIG=success JOB_CI_SCRIPT_TESTS=skipped

echo "== MatchSquad overlay path requires its focused Linux regression job =="
run_gate 0 RUN_MATCH_SQUAD_OVERLAY=true JOB_MATCH_SQUAD_OVERLAY=success
run_gate 1 RUN_MATCH_SQUAD_OVERLAY=true JOB_MATCH_SQUAD_OVERLAY=skipped

echo "== global with skipped golangci fails (regression guard) =="
all_jobs_success
run_gate 1 \
  GLOBAL=true RUN_GO=true RUN_PKG=true \
  JOB_PROTOBUF="${JOB_PROTOBUF}" JOB_COMPOSE_CONFIG="${JOB_COMPOSE_CONFIG}" \
  JOB_CI_SCRIPT_TESTS="${JOB_CI_SCRIPT_TESTS}" \
  JOB_FLUTTER="${JOB_FLUTTER}" JOB_FLUTTER_DEVICE_DRIVER="${JOB_FLUTTER_DEVICE_DRIVER}" \
  JOB_WEB="${JOB_WEB}" JOB_GOLANGCI=skipped \
  JOB_BACKEND_GO_PKG="${JOB_BACKEND_GO_PKG}" JOB_BACKEND_GO="${JOB_BACKEND_GO}" \
  JOB_BACKEND_GO_INTEGRATION_PR="${JOB_BACKEND_GO_INTEGRATION_PR}" \
  JOB_BACKEND_AUTH="${JOB_BACKEND_AUTH}" JOB_DEVELOPER_PORTAL="${JOB_DEVELOPER_PORTAL}" \
  JOB_ADMIN="${JOB_ADMIN}"

echo "== selected Flutter job abandoned result fails =="
run_gate 1 \
  RUN_FLUTTER=true \
  JOB_FLUTTER=abandoned JOB_FLUTTER_DEVICE_DRIVER=success JOB_WEB=success

echo "== selected Music comparison must succeed =="
for result in skipped cancelled failure; do
  run_gate 1 RUN_FLUTTER=true RUN_FLUTTER_MUSIC=true JOB_FLUTTER=success JOB_FLUTTER_DEVICE_DRIVER=success \
    JOB_WEB=success JOB_FLUTTER_MUSIC_PROOF="${result}"
done

echo "== selected Help and startup proof jobs must succeed =="
for result in skipped cancelled failure; do
  run_gate 1 RUN_FLUTTER_HELP=true JOB_FLUTTER_HELP_PROOF="${result}"
  run_gate 1 RUN_FLUTTER_STARTUP=true JOB_FLUTTER_STARTUP_PROOF="${result}"
done

echo "== independent Flutter tests do not require Music =="
run_gate 0 RUN_FLUTTER=true RUN_FLUTTER_MUSIC=false JOB_FLUTTER=success \
  RUN_FLUTTER_HELP=false RUN_FLUTTER_STARTUP=false JOB_FLUTTER_DEVICE_DRIVER=success JOB_WEB=success \
  JOB_FLUTTER_MUSIC_PROOF=skipped JOB_FLUTTER_HELP_PROOF=skipped JOB_FLUTTER_STARTUP_PROOF=skipped

echo "== selected Flutter device-driver abandoned result fails =="
run_gate 1 \
  RUN_FLUTTER=true \
  JOB_FLUTTER=success JOB_FLUTTER_DEVICE_DRIVER=abandoned JOB_WEB=success

echo "== selected Windows desktop build requires literal success =="
run_gate 0 RUN_WINDOWS_DESKTOP=true JOB_FLUTTER_WINDOWS=success
run_gate 1 RUN_WINDOWS_DESKTOP=true JOB_FLUTTER_WINDOWS=skipped
run_gate 1 RUN_WINDOWS_DESKTOP=true JOB_FLUTTER_WINDOWS=failure

echo "== unselected Windows desktop build may be skipped =="
run_gate 0 RUN_WINDOWS_DESKTOP=false JOB_FLUTTER_WINDOWS=skipped

echo "== broad Go CI with empty PR integration matrix permits skipped integration job =="
all_jobs_success
run_gate 0 \
  GLOBAL=true RUN_GO=true RUN_GO_INTEGRATION=false RUN_PKG=true \
  JOB_PROTOBUF="${JOB_PROTOBUF}" JOB_COMPOSE_CONFIG="${JOB_COMPOSE_CONFIG}" \
  JOB_CI_SCRIPT_TESTS="${JOB_CI_SCRIPT_TESTS}" \
  JOB_FLUTTER="${JOB_FLUTTER}" JOB_FLUTTER_DEVICE_DRIVER="${JOB_FLUTTER_DEVICE_DRIVER}" \
  JOB_WEB="${JOB_WEB}" JOB_GOLANGCI="${JOB_GOLANGCI}" \
  JOB_BACKEND_GO_PKG="${JOB_BACKEND_GO_PKG}" JOB_BACKEND_GO="${JOB_BACKEND_GO}" \
  JOB_BACKEND_GO_INTEGRATION_PR=skipped \
  JOB_BACKEND_AUTH="${JOB_BACKEND_AUTH}" JOB_DEVELOPER_PORTAL="${JOB_DEVELOPER_PORTAL}" \
  JOB_ADMIN="${JOB_ADMIN}"

echo "== changed-service integration matrix requires its PR job =="
all_jobs_success
run_gate 1 \
  RUN_GO=true RUN_GO_INTEGRATION=true RUN_PKG=true \
  JOB_PROTOBUF=skipped JOB_COMPOSE_CONFIG=skipped \
  JOB_FLUTTER=skipped JOB_FLUTTER_DEVICE_DRIVER=skipped \
  JOB_WEB=skipped JOB_GOLANGCI="${JOB_GOLANGCI}" \
  JOB_BACKEND_GO_PKG="${JOB_BACKEND_GO_PKG}" JOB_BACKEND_GO="${JOB_BACKEND_GO}" \
  JOB_BACKEND_GO_INTEGRATION_PR=skipped \
  JOB_BACKEND_AUTH=skipped JOB_DEVELOPER_PORTAL=skipped JOB_ADMIN=skipped

echo "== package rollout with skipped renderer image fails =="
all_jobs_success
run_gate 1 \
  RUN_PKG=true \
  JOB_GOLANGCI=success JOB_BACKEND_GO_PKG=success \
  JOB_NATS_HUB_CONFIG_RENDERER_IMAGE=skipped

echo "== GLOBAL without RUN_GO still requires Go jobs (defense in depth) =="
all_jobs_success
run_gate 0 \
  GLOBAL=true RUN_GO=false RUN_PKG=false \
  JOB_PROTOBUF="${JOB_PROTOBUF}" JOB_COMPOSE_CONFIG="${JOB_COMPOSE_CONFIG}" \
  JOB_CI_SCRIPT_TESTS="${JOB_CI_SCRIPT_TESTS}" \
  JOB_FLUTTER="${JOB_FLUTTER}" JOB_FLUTTER_DEVICE_DRIVER="${JOB_FLUTTER_DEVICE_DRIVER}" \
  JOB_WEB="${JOB_WEB}" JOB_GOLANGCI="${JOB_GOLANGCI}" \
  JOB_BACKEND_GO_PKG="${JOB_BACKEND_GO_PKG}" JOB_BACKEND_GO="${JOB_BACKEND_GO}" \
  JOB_BACKEND_GO_INTEGRATION_PR="${JOB_BACKEND_GO_INTEGRATION_PR}" \
  JOB_BACKEND_AUTH="${JOB_BACKEND_AUTH}" JOB_DEVELOPER_PORTAL="${JOB_DEVELOPER_PORTAL}" \
  JOB_ADMIN="${JOB_ADMIN}"

echo "== messaging-only requires backend-go, not admin =="
all_jobs_success
run_gate 0 \
  RUN_GO=true RUN_PKG=true \
  JOB_PROTOBUF=skipped JOB_COMPOSE_CONFIG=skipped \
  JOB_FLUTTER=skipped JOB_FLUTTER_DEVICE_DRIVER=skipped \
  JOB_WEB=skipped JOB_GOLANGCI="${JOB_GOLANGCI}" \
  JOB_BACKEND_GO_PKG="${JOB_BACKEND_GO_PKG}" JOB_BACKEND_GO="${JOB_BACKEND_GO}" \
  JOB_BACKEND_GO_INTEGRATION_PR="${JOB_BACKEND_GO_INTEGRATION_PR}" \
  JOB_BACKEND_AUTH=skipped JOB_DEVELOPER_PORTAL=skipped JOB_ADMIN=skipped

echo "== auth filter requires backend-auth =="
run_gate 1 FILTER_AUTH=true JOB_BACKEND_AUTH=success JOB_BACKEND_AUTH_IMAGE=skipped
run_gate 1 FILTER_AUTH=true JOB_BACKEND_AUTH=success JOB_BACKEND_AUTH_IMAGE=failure
run_gate 1 FILTER_AUTH=true JOB_BACKEND_AUTH=success JOB_BACKEND_AUTH_IMAGE=cancelled
all_jobs_success
run_gate 0 \
  FILTER_AUTH=true \
  JOB_PROTOBUF=skipped JOB_COMPOSE_CONFIG=skipped \
  JOB_FLUTTER=skipped JOB_FLUTTER_DEVICE_DRIVER=skipped \
  JOB_WEB=skipped JOB_GOLANGCI=skipped JOB_BACKEND_GO_PKG=skipped \
  JOB_BACKEND_GO=skipped JOB_BACKEND_GO_INTEGRATION_PR=skipped \
  JOB_BACKEND_AUTH="${JOB_BACKEND_AUTH}" JOB_DEVELOPER_PORTAL=skipped JOB_ADMIN=skipped

echo "== compose filter requires compose-config =="
all_jobs_success
run_gate 0 \
  COMPOSE=true \
  JOB_PROTOBUF=skipped JOB_COMPOSE_CONFIG="${JOB_COMPOSE_CONFIG}" \
  JOB_FLUTTER=skipped JOB_FLUTTER_DEVICE_DRIVER=skipped \
  JOB_WEB=skipped JOB_GOLANGCI=skipped JOB_BACKEND_GO_PKG=skipped \
  JOB_BACKEND_GO=skipped JOB_BACKEND_GO_INTEGRATION_PR=skipped \
  JOB_BACKEND_AUTH=skipped JOB_DEVELOPER_PORTAL=skipped JOB_ADMIN=skipped

echo "== quarantine: selected quarantined job skipped is exempt =="
run_gate 0 RUN_ADMIN=true QUARANTINED='["admin"]' JOB_ADMIN=skipped
run_gate 0 RUN_COMPOSE_E2E=true QUARANTINED='["compose-e2e"]' JOB_COMPOSE_E2E=skipped
run_gate 0 RUN_ADMIN=true RUN_A1_E2E=true QUARANTINED='["admin","a1-e2e"]' JOB_ADMIN=skipped JOB_A1_E2E=skipped

echo "== quarantine never masks a real failure =="
run_gate 1 RUN_ADMIN=true QUARANTINED='["admin"]' JOB_ADMIN=failure
run_gate 1 RUN_ADMIN=true QUARANTINED='["admin"]' JOB_ADMIN=cancelled
run_gate 1 RUN_COMPOSE_E2E=true QUARANTINED='["compose-e2e"]' JOB_COMPOSE_E2E=failure

echo "== without quarantine a skipped selected job still fails (regression) =="
run_gate 1 RUN_ADMIN=true JOB_ADMIN=skipped
run_gate 1 RUN_ADMIN=true QUARANTINED='[]' JOB_ADMIN=skipped
run_gate 1 RUN_ADMIN=true QUARANTINED='["a1-e2e"]' JOB_ADMIN=skipped

echo "All verify-required-jobs tests passed."
