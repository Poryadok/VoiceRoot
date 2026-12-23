set -u
# Stage-B APPLY at the cycle-2 successor baseline
# (d3b677d0939194e3636f4893e376236cccbf15f5, CI run 51382124450) with the
# post-refresh stage-b-code binding 350d6542. Supersedes the R1 pin
# (2ea60040/51247862725): R1 is missing auth/web/developer-portal/admin
# images (never published by push-event gates; see TT c43). Adapted from the
# vetted stage-b-apply-run2-T.sh; only the pins changed.
#
# R1 adaptation (2026-12-23): the alpine chroot /host container no longer exists,
# so this driver runs DIRECTLY as host root via ssh (no chroot, no /host prefix).
# MUST run within 3600s of the PREPARED doc's created_at (runner gate), so the
# token must be re-placed at /tmp/stage-b-token after prepare removed it.
T=d3b677d0939194e3636f4893e376236cccbf15f5
BIND=350d654235cd799ecbda3eeb49157613143ad7508d9a5c07a9bcb39de3322439
CIRUN=51382124450
echo '=== APPLY PRE state ==='
/bin/sh -c '
B=/var/lib/voice-nats-preservation/rollout-0e2be62a3326
echo "-- token file:"; ls -la /tmp/stage-b-token 2>&1
echo "-- prepared docs (expect present):"; ls -la "$B"/operator-media-target-prepared.json 2>&1
echo "-- progress/verified/receipt (expect absent):"; ls "$B"/operator-media-target-progress.json "$B"/operator-media-target-verified.json "$B"/operator-media-target-receipt.json 2>&1
'
echo '=== RUNNER SHA GATE ==='
/usr/bin/python3.13 -c 'import hashlib,sys; h=hashlib.sha256(open("/var/lib/voice-nats-preservation/stage-b-runner.py","rb").read()).hexdigest(); print("runner_sha="+h); sys.exit(0 if h=="f1db539f6c7dc64bc0b305df90e07ee3ca60e7d2c2f1161a22401b73c86aea25" else 1)' || { echo RUNNER_SHA_MISMATCH; exit 1; }
echo '=== APPLY (long: image pulls + 22 deployments ready) ==='
/usr/bin/python3.13 /var/lib/voice-nats-preservation/stage-b-runner.py \
  --code /var/lib/voice-nats-preservation/stage-b-code \
  --binding "$BIND" \
  --acl /var/lib/voice-nats-preservation/rollout-0e2be62a3326/operator-media-target-gateway-build/source/deploy/nats/acl-intent.yaml \
  --source-sha "$T" \
  --ci-run "$CIRUN" \
  --apply < /tmp/stage-b-token
echo "APPLY_RC=$?"
/bin/sh -c 'rm -f /tmp/stage-b-token; echo -n "token-after-rm: "; ls -la /tmp/stage-b-token 2>&1'
echo '=== POST state ==='
/bin/sh -c '
B=/var/lib/voice-nats-preservation/rollout-0e2be62a3326
ls -la "$B"/operator-media-target-receipt.json "$B"/checkpoint.json 2>&1
'
echo '===APPLY-DONE==='
