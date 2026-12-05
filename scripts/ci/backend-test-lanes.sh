#!/usr/bin/env bash
# Hosted local-ci-parity Go test lanes (CI only; local backend-test-ci stays sequential).
# Four concurrent go processes total (the registered postgres-readiness contention
# class forbids multiplying container-start churn beyond ~4). The pinned 10m space/user
# shard bands each own a SEPARATE lane (lane-1, lane-2 heads) and never share one lane
# with each other; light targets are mixed into those two bands' lanes plus two pure
# light lanes, balanced by observed cost (attempt-4 tables: 5-lane split put every
# lane at 3210-3903s -> three simultaneous 600s testcontainer-readiness hangs;
# totals space 2683 user 2365 + lights 7246 over 4 lanes = ~3070s per lane).
# Every target runs with -p 1 and GOMAXPROCS-capped go drivers (LANE_GOMAXPROCS) so
# per-process CPU demand is bounded. Honest anti-flake policy: a target that fails
# FASTER than LANE_RETRY_MAX_SECONDS (900s) gets exactly one logged retry (exit=RETRY
# then retry=<code> table lines; both attempts' logs live in the same file); targets
# failing at/over the cap (hang/timeout class) are never retried and block
# deterministically, as do retries that fail again. TT: CI-PARITY.
set -uo pipefail

ROOT="${1:?root required}"
LANE_FLAGS="${2:--p 1}"
LOGDIR="${RUNNER_TEMP:-${ROOT}/tmp}/parity"
mkdir -p "${LOGDIR}"
LANE_GOMAXPROCS="${LANE_GOMAXPROCS:-2}"
LANE_RETRY_MAX_SECONDS="${LANE_RETRY_MAX_SECONDS:-900}"

# Observed per-target seconds (attempt 4; bot corrected for 600s hang inflation):
# space 2683 user 2365 | voice 1667 file 839 messaging 696 chat 660 role 558 gi 451
# pkg 309 story 296 bot 288 sub 208 notif 206 analytics 195 social 131 search 81
# fed 68 cg 71 mod 67 realtime 55 gw 6. Balanced bins ~3070s per lane.
SPACE_MIX=(space story search)
USER_MIX=(user bot subscription matchmaking)
HEAVY_1=(voice role analytics federation moderation realtime notification)
HEAVY_2=(file messaging chat gameintegration pkg social controlledgame gateway)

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
    if [[ ${code} -ne 0 && ${elapsed} -le ${LANE_RETRY_MAX_SECONDS} ]]; then
      printf '%s %s exit=RETRY seconds=%s\n' "${lane}" "${svc}" "${elapsed}"
      start=${SECONDS}
      GOMAXPROCS="${LANE_GOMAXPROCS}" make -C "${ROOT}" "${target}" GO_TEST_FLAGS="${LANE_FLAGS} ./..." >>"${LOGDIR}/${svc}.log" 2>&1
      rcode=$?
      rel=$((SECONDS - start))
      printf '%s %s retry=%s seconds=%s\n' "${lane}" "${svc}" "${rcode}" "${rel}"
      if [[ ${rcode} -ne 0 ]]; then
        rc=1
      fi
    elif [[ ${code} -ne 0 ]]; then
      printf '%s %s exit=%s seconds=%s\n' "${lane}" "${svc}" "${code}" "${elapsed}"
      rc=1
    else
      printf '%s %s exit=0 seconds=%s\n' "${lane}" "${svc}" "${elapsed}"
    fi
  done
  return ${rc}
}

run_lane lane-1 "${SPACE_MIX[@]}" >"${LOGDIR}/lane-1.table" 2>&1 &
pid_1=$!
run_lane lane-2 "${USER_MIX[@]}" >"${LOGDIR}/lane-2.table" 2>&1 &
pid_2=$!
run_lane lane-3 "${HEAVY_1[@]}" >"${LOGDIR}/lane-3.table" 2>&1 &
pid_3=$!
run_lane lane-4 "${HEAVY_2[@]}" >"${LOGDIR}/lane-4.table" 2>&1 &
pid_4=$!

rc_1=0; rc_2=0; rc_3=0; rc_4=0
wait "${pid_1}" || rc_1=$?
wait "${pid_2}" || rc_2=$?
wait "${pid_3}" || rc_3=$?
wait "${pid_4}" || rc_4=$?

echo "== parity go-lane results (lane target exit seconds) =="
cat "${LOGDIR}/lane-1.table" "${LOGDIR}/lane-2.table" "${LOGDIR}/lane-3.table" "${LOGDIR}/lane-4.table"

if [[ $((rc_1 + rc_2 + rc_3 + rc_4)) -ne 0 ]]; then
  echo "== parity go-lane FAILURE logs =="
  while read -r lane svc exitcode seconds; do
    if [[ "${exitcode}" != "exit=0" && "${exitcode}" != "exit=RETRY" ]]; then
      echo "---- ${svc} (${exitcode}) ----"
      cat "${LOGDIR}/${svc}.log"
    fi
  done < <(cat "${LOGDIR}"/lane-*.table)
  exit 1
fi
echo "parity go lanes: all targets passed"
