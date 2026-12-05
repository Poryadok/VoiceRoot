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
# then retry=<code> table lines; both attempts' logs live in the same file). Targets
# failing AT/OVER the cap get ONE package-granular retry (exit=RETRY-PKG then retry=)
# only when the go test log shows exactly one failing package (unique FAIL package)
# whose summed FAIL seconds were under the cap and whose FAIL tag is a usable ./
# package spec: the lane total is inflated by the other targets of the lane (observed:
# sourcecustody lane-2 exit=2 seconds=1891 total vs failing package 198.159s, so a
# lane-only cap decision denies the retry the package itself deserved). Everything else
# (multi-package failures, FAIL tags outside the ./src/backend/<svc> cd, unparseable
# logs, at/over-cap single packages) blocks deterministically, as do retries that fail
# again. No target is ever retried more than once. TT: CI-PARITY, CI-RED-LANE-RETRY.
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
  local rcode rel retry_pkg retry_seen retry_secs pkg_count retry_ok secs_int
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
      # Package-granular retry (CI-RED-LANE-RETRY): the lane total in ${elapsed} includes
      # every other target of the lane, so an at/over-cap lane failure is still retriable
      # when the go test log shows exactly ONE failing package (unique FAIL package) whose
      # own summed FAIL seconds are under the cap and whose FAIL tag is a usable ./ package
      # spec after normalization (FAIL tags may print the full voice/backend/<svc>/... form).
      # Honest policy: a single unambiguous failing package only, narrowed GO_TEST_FLAGS to
      # that package, one retry only; a failing retry still blocks deterministically.
      retry_pkg=""
      retry_seen=""
      retry_secs=0
      pkg_count=0
      retry_ok=1
      while IFS=$'\t' read -r fl pkg_tag secs_tag rest; do
        case "${pkg_tag}" in
          ./*) ;;
          voice/backend/"${svc}"/*) pkg_tag="./${pkg_tag#voice/backend/${svc}/}" ;;
          *) retry_ok=0; break ;;
        esac
        secs_int="${secs_tag%s}"
        secs_int="${secs_int%%.*}"
        retry_secs=$((retry_secs + secs_int))
        case " ${retry_seen} " in
          *" ${pkg_tag} "*) ;;
          *) retry_seen="${retry_seen} ${pkg_tag}"; pkg_count=$((pkg_count + 1)) ;;
        esac
      done < <(grep -E $'^FAIL\t[^\t]+\t[0-9.]+s$' "${LOGDIR}/${svc}.log" || true)
      if [[ ${retry_ok} -eq 1 && ${pkg_count} -eq 1 && ${retry_secs} -le ${LANE_RETRY_MAX_SECONDS} ]]; then
        retry_pkg="${retry_seen# }"
        printf '%s %s exit=RETRY-PKG seconds=%s pkg=%s\n' "${lane}" "${svc}" "${elapsed}" "${retry_pkg}"
        start=${SECONDS}
        GOMAXPROCS="${LANE_GOMAXPROCS}" make -C "${ROOT}" "${target}" GO_TEST_FLAGS="${LANE_FLAGS} ${retry_pkg}" >>"${LOGDIR}/${svc}.log" 2>&1
        rcode=$?
        rel=$((SECONDS - start))
        printf '%s %s retry=%s seconds=%s\n' "${lane}" "${svc}" "${rcode}" "${rel}"
        if [[ ${rcode} -ne 0 ]]; then
          rc=1
        fi
      else
        printf '%s %s exit=%s seconds=%s\n' "${lane}" "${svc}" "${code}" "${elapsed}"
        rc=1
      fi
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
    if [[ "${exitcode}" != "exit=0" && "${exitcode}" != "exit=RETRY" && "${exitcode}" != "exit=RETRY-PKG" ]]; then
      echo "---- ${svc} (${exitcode}) ----"
      cat "${LOGDIR}/${svc}.log"
    fi
  done < <(cat "${LOGDIR}"/lane-*.table)
  exit 1
fi
echo "parity go lanes: all targets passed"
