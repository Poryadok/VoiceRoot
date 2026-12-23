set -u
# Stage-B APPLY at deploy base T (c8e0c8c8). Adapted from the vetted
# stage-b-apply-run.sh; only --binding/--source-sha/--ci-run changed.
# Runs INSIDE the alpine container with host root mounted at /host.
# MUST run within 3600s of the PREPARED doc's created_at (runner gate).
T=c8e0c8c89e8ebbdcece01bbba787077c92793e5e
BIND=ff04a6f7cc8216d2a039356607fffb955792460bca5a598a62b851b44e98ecde
CIRUN=48431697671
echo '=== APPLY PRE state ==='
chroot /host /bin/sh -c '
B=/var/lib/voice-nats-preservation/rollout-0e2be62a3326
echo "-- token file:"; ls -la /tmp/stage-b-token 2>&1
echo "-- prepared docs (expect present):"; ls -la "$B"/operator-media-target-prepared.json 2>&1
echo "-- progress/verified/receipt (expect absent):"; ls "$B"/operator-media-target-progress.json "$B"/operator-media-target-verified.json "$B"/operator-media-target-receipt.json 2>&1
'
echo '=== RUNNER SHA GATE ==='
chroot /host /usr/bin/python3.13 -c 'import hashlib,sys; h=hashlib.sha256(open("/var/lib/voice-nats-preservation/stage-b-runner.py","rb").read()).hexdigest(); print("runner_sha="+h); sys.exit(0 if h=="f1db539f6c7dc64bc0b305df90e07ee3ca60e7d2c2f1161a22401b73c86aea25" else 1)' || { echo RUNNER_SHA_MISMATCH; exit 1; }
echo '=== APPLY (long: image pulls + 22 deployments ready) ==='
chroot /host /usr/bin/python3.13 /var/lib/voice-nats-preservation/stage-b-runner.py \
  --code /var/lib/voice-nats-preservation/stage-b-code \
  --binding "$BIND" \
  --acl /var/lib/voice-nats-preservation/rollout-0e2be62a3326/operator-media-target-gateway-build/source/deploy/nats/acl-intent.yaml \
  --source-sha "$T" \
  --ci-run "$CIRUN" \
  --apply < /host/tmp/stage-b-token
echo "APPLY_RC=$?"
chroot /host /bin/sh -c 'rm -f /tmp/stage-b-token; echo -n "token-after-rm: "; ls -la /tmp/stage-b-token 2>&1'
echo '=== POST state ==='
chroot /host /bin/sh -c '
B=/var/lib/voice-nats-preservation/rollout-0e2be62a3326
ls -la "$B"/operator-media-target-receipt.json "$B"/checkpoint.json 2>&1
'
echo '===APPLY-DONE==='