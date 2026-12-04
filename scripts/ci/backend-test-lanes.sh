#!/usr/bin/env bash
# Hosted local-ci-parity Go test lanes (CI only; local backend-test-ci stays sequential).
# Static lanes: space and user solo (pinned 10m shard bands must not share a runner
# slot), two light lanes. Every target runs with -p 1 so the global concurrent
# test-binary budget stays ~4 (the registered postgres-readiness contention class
# forbids multiplying container-start churn). Every exit code is checked; failure
# prints the full log of each failed target. TT: CI-PARITY.
set -uo pipefail

ROOT="${1:?root required}"
LANE_FLAGS="${2:--p 1}"
LOGDIR="${RUNNER_TEMP:-${ROOT}/tmp}/parity"
mkdir -p "${LOGDIR}"

LIGHT_A=(pkg voice chat messaging realtime notification role gateway moderation search)
LIGHT_B=(analytics bot controlledgame federation file gameintegration matchmaking social story subscription)

run_lane() {
  local lane="$1"
  shift
  local rc=0 svc target start code elapsed
  for svc in "$@"; do
    target="go-test-${svc}"
    start=${SECONDS}
    make -C "${ROOT}" "${target}" GO_TEST_FLAGS="${LANE_FLAGS} ./..." >"${LOGDIR}/${svc}.log" 2>&1
    code=$?
    elapsed=$((SECONDS - start))
    printf '%s %s exit=%s seconds=%s\n' "${lane}" "${svc}" "${code}" "${elapsed}"
    if [[ ${code} -ne 0 ]]; then
      rc=1
    fi
  done
  return ${rc}
}

run_lane solo-space space >"${LOGDIR}/lane-space.table" 2>&1 &
pid_space=$!
run_lane solo-user user >"${LOGDIR}/lane-user.table" 2>&1 &
pid_user=$!
run_lane light-a "${LIGHT_A[@]}" >"${LOGDIR}/lane-a.table" 2>&1 &
pid_a=$!
run_lane light-b "${LIGHT_B[@]}" >"${LOGDIR}/lane-b.table" 2>&1 &
pid_b=$!

rc_space=0; rc_user=0; rc_a=0; rc_b=0
wait "${pid_space}" || rc_space=$?
wait "${pid_user}" || rc_user=$?
wait "${pid_a}" || rc_a=$?
wait "${pid_b}" || rc_b=$?

echo "== parity go-lane results (lane target exit seconds) =="
cat "${LOGDIR}/lane-space.table" "${LOGDIR}/lane-user.table" "${LOGDIR}/lane-a.table" "${LOGDIR}/lane-b.table"

if [[ $((rc_space + rc_user + rc_a + rc_b)) -ne 0 ]]; then
  echo "== parity go-lane FAILURE logs =="
  while read -r lane svc exitcode seconds; do
    if [[ "${exitcode}" != "exit=0" ]]; then
      echo "---- ${svc} (${exitcode}) ----"
      cat "${LOGDIR}/${svc}.log"
    fi
  done < <(cat "${LOGDIR}"/lane-*.table)
  exit 1
fi
echo "parity go lanes: all targets passed"
