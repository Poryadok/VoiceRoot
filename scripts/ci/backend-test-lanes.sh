#!/usr/bin/env bash
# Hosted local-ci-parity Go test lanes (CI only; local backend-test-ci stays sequential).
# Static lanes: space and user solo (pinned 10m shard bands must not share a runner
# slot), three light lanes balanced by observed per-target cost (attempt-3 lane
# tables: light-a pole 4305s > acceptance band; light work re-split in thirds).
# Every target runs with -p 1 and GOMAXPROCS-capped drivers (LANE_GOMAXPROCS) so
# the global concurrent test-binary CPU demand stays within ~2 cores per lane
# (the registered postgres-readiness contention class forbids multiplying
# container-start churn; five lighter binaries replace four oversubscribed ones).
# Every exit code is checked; failure prints the full log of each failed target. TT: CI-PARITY.
set -uo pipefail

ROOT="${1:?root required}"
LANE_FLAGS="${2:--p 1}"
LOGDIR="${RUNNER_TEMP:-${ROOT}/tmp}/parity"
mkdir -p "${LOGDIR}"
LANE_GOMAXPROCS="${LANE_GOMAXPROCS:-2}"

# Balanced from observed attempt-3 per-target seconds (bot corrected for its
# 600s hang inflation): voice 1667 file 839 messaging 696 chat 660 role 558
# gi 451 mm 394 pkg 309 story 296 bot 288 sub 208 notif 206 analytics 195
# social 131 search 81 cg 71 fed 68 mod 67 realtime 55 gw 6 (sum 7246s).
LIGHT_A=(voice realtime gateway moderation search subscription notification analytics)
LIGHT_B=(file messaging controlledgame federation social pkg story)
LIGHT_C=(chat role gameintegration matchmaking bot)

run_lane() {
  local lane="$1"
  shift
  local rc=0 svc target start code elapsed
  for svc in "$@"; do
    target="go-test-${svc}"
    start=${SECONDS}
    GOMAXPROCS="${LANE_GOMAXPROCS}" make -C "${ROOT}" "${target}" GO_TEST_FLAGS="${LANE_FLAGS} ./..." >"${LOGDIR}/${svc}.log" 2>&1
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
run_lane light-c "${LIGHT_C[@]}" >"${LOGDIR}/lane-c.table" 2>&1 &
pid_c=$!

rc_space=0; rc_user=0; rc_a=0; rc_b=0; rc_c=0
wait "${pid_space}" || rc_space=$?
wait "${pid_user}" || rc_user=$?
wait "${pid_a}" || rc_a=$?
wait "${pid_b}" || rc_b=$?
wait "${pid_c}" || rc_c=$?

echo "== parity go-lane results (lane target exit seconds) =="
cat "${LOGDIR}/lane-space.table" "${LOGDIR}/lane-user.table" "${LOGDIR}/lane-a.table" "${LOGDIR}/lane-b.table" "${LOGDIR}/lane-c.table"

if [[ $((rc_space + rc_user + rc_a + rc_b + rc_c)) -ne 0 ]]; then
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
