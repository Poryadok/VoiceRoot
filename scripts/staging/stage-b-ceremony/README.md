# Stage-B baseline ceremony owner pack (durable storage)

Durable home for the node-resident Stage-B ceremony tooling that previously
lived only in the assistant's ephemeral temp directory (which already lost one
earlier pack, `lan-ceremony-owner-20261121.txt`, before this directory was
created on 2026-12-15). The canonical live copy of the runner stays on the
voice-staging node at `/var/lib/voice-nats-preservation/stage-b-runner.py`
(root:root 0600); the assistant never runs sudo on the node, so the node copy
is never read or modified by the assistant.

## Status (2026-12-15)

- `baseline-ceremony-pack-T-20261210.md` records the 2026-12-13 HALT verdict:
  the sanctioned chain at deploy base T `c8e0c8c89e8ebbdcece01bbba787077c92793e5e`
  was structurally unsatisfiable (frozen-22 snapshots vs 24 rendered Deployments,
  four fail-closed gates). Kept verbatim as the historical record.
- Since then: owner decision **C** (new no-anchor GIS provenance path) was taken;
  PR #1266 (cohort-successor verifier, `60851a173da8`) and PR #1265 (Maven
  resilience) merged, CI unblocked. The ceremony is still gated on:
  1. Option-C code merged to master (no-anchor provenance admission).
  2. Owner re-captures `stage-b-code` from the merged master.
  3. Owner applies the runner patch (successor capture incl. gis_binding
     resolution; paused-loop fix for replicas=1 successors).
  4. Owner runs the new-baseline ceremony as euid-0 (assistant never sudo).
- TT resource STAGING stays held by `Opencode-Stg-Deploy` (claim
  `4fec503c-adba-4fdf-9462-960bf172e54c`) until the ceremony completes;
  STG data-preserving, 22 baseline-cohort deployments paused at replicas=0,
  zero mutation.

## Files

| File | Role |
|------|------|
| `baseline-ceremony-pack-T-20261210.md` | HALT verdict + gate anatomy (historical, verbatim) |
| `stage-b-runner.py` | Node-resident Stage-B runner (sha256 `f1db539f6c7dc64bc0b305df90e07ee3ca60e7d2c2f1161a22401b73c86aea25`, 32172 B). This revision adds `successor_image_pins` (card OPS-STG-STAGE-B-RUNNER-INVENTORY-V1): the two successor digests the captured `services.yaml` renders but the frozen-22 snapshots never supplied, derived offline from source-authority-bound content (no hardcoded digest). The node copy is still the prior `2b9d2895…` runner (28216 B) until the owner Stage-B ceremony supersedes it via the admission flow; the live node hash is unverifiable without root. |
| `stage-b-transfer-runner.sh` | Mechanism that transferred the runner to the node |
| `stage-b-admission.sh` | Stage-B admission stage driver |
| `stage-b-prepare-run2-T.sh` / `stage-b-apply-run2-T.sh` | Latest (T-based) prepare/apply stage drivers |
| `stage-b-code-refresh2.py` | `stage-b-code` refresh carrier (source_plan 07e097aa -> c8cda369 era) |
| `stage-a-probe.sh` / `stage-a-probe2.sh` | Stage-A read-only probes |
| `binding-probe4-T.py` | 2026-12-13 read-only census probe (33 deployments, cohort match, marker/checkpoint state) |
| `stage-b-token-sha.txt` | sha256 of the ceremony GHCR token (identification only) |

## Token

The ceremony GHCR token (`gho_` OAuth, sha256 prefix `567f70ef`, see
`stage-b-token-sha.txt`) is a SECRET and is deliberately NOT committed here.
Its node copy (`/tmp/stage-b-token`) was lost when node /tmp was cleaned
(verified absent 2026-12-15); the durable copy is attached to TT card
`OPS-STG-REVIEWED-BASELINE-SUCCESSOR-V1`. Re-place it on the node before the
ceremony and rotate/revoke it afterwards.

## Provenance note

Copied byte-for-byte from the assistant temp directory on 2026-12-15 during
the main-checkout cleanup mission. The ~60 ad-hoc `stage-b-probe*.sh` debug
scripts and the stale `stage-b-capture.tar` code dump were NOT committed;
they remain available only as a full-pack tar attached to the TT card above.
