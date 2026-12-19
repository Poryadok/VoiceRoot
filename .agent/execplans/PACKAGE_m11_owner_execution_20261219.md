# M11 Re-baseline Ceremony — Turnkey Owner Execution Package

Companion to the APPROVED runbook `EXECPLAN_stg_baseline_m11_ceremony_20261218.md`
(owner approval 2026-12-19, sign-off record master `4b769f328db8`). This package
turns the runbook phases into exact commands with recorded pins. It is
operational hand-off material, NOT a new gate: the runbook remains the authority.

Status of preparation (assistant, read-only, STAGING claim held
`4fec503c-adba-4fdf-9462-960bf172e54c`, window `584fc3f8-4968-45c9-8308-8d6dd29397f9`):

- **Phase 0 PASS** (2026-12-19, TT comment `c16`): HALT preserved (152 pods:
  138 Completed / 14 Running; hub replicas=0; cohort 0/0); dataPVC
  `voice-nats-jsdata-d20261014a83c5bdb` Bound → PV `pvc-cca61497-0d14-4651-8333-7affbb01d3cd`;
  marker `voice-nats-generation` uid `cbafb90c-6974-4642-86d6-09b2eef1c843`
  rv `4817027` (unchanged since 2026-12-17), 5 keys as recorded; hub
  `voice-nats-pvc-candidate` present, jsdata → dataPVC, security anchors match.
- **Prep dry-run PASS** (2026-12-19, repo-side, NOT formal ceremony evidence):
  `ceremony_cli.py` ceremony mode on the M7b capture document reproduces
  candidate v1 EXACTLY (`candidate_matches_m7b_v1=true`), capture_digest pin
  `4522aedd364e3ee730ad2bcb7259c6e5f0307beb3d7aaeee0e192e337e8da373`
  reproduced, loader YAML round-trip identical, `drift.verify` clean in all
  three phases (steady/ceremony/scaled), 5/5 mutation probes halt with the
  M7b expected codes, pristine re-verify clean. Receipt verdict OK
  (drift/custody provided:true ok:true; contract/evidence provided:false —
  unsupplied, never a silent pass).
- **Fresh live probe PASS** (2026-12-19, read-only `kubectl get` only, zero
  node writes — stdin pipe): the M7b capture probe re-run on the node yields
  `resolved=9 unresolved=0` and a capture document BYTE-IDENTICAL to the M7b
  one (file sha256 `6CF11F46C5680084DF94F7D649EFFDCE60D1C228D15143B1774A54BA2F44953B`,
  218592 bytes); canonical `capture_digest` on the live document =
  `4522aedd…` (pin reproduced on the live cluster, 2 days after M7b). The
  owner's Phase 1 is therefore expected to reproduce candidate v1 unchanged.

Hard boundaries (unchanged, runbook §1/§8): assistant issues no Stage-B/C
commands, no node mutation, never sudo; node `stage-b-runner.py` stays
`root:root:0600`; data preservation never waivable; waivers cannot admit
workloads; GIS provenance record (operation `d859e8ed8238`) coexists; frozen
paths archived LAST.

## Step 0 — Build the ceremony bundle (repo-side)

From the repo root at the revision to be recorded as `--source-sha`
(40-hex; current master `4b769f328db8` unless a later reviewed commit lands):

```powershell
python scripts\staging\baseline-manifest\ceremony_bundle.py <OUTPUT_DIR>
```

Prints (record BOTH, in the TT ceremony evidence):

```
CEREMONY_BUNDLE_SHA256=<bundle sha>
CEREMONY_CAPTURE_MANIFEST_SHA256=<manifest sha>   # this is the runner --pin
```

The bundle is deterministic (byte-identical for identical sources); the node
NEVER rebuilds it. `CEREMONY_CAPTURE_MANIFEST_SHA256` is the `--pin` value
for Step 3. Bundle contents (reviewed inventory): the runtime modules +
`frozen-records.json` (see `ceremony_bundle.py:RUNTIME_FILES`).

## Step 1 — Node code-custody transition (owner, euid-0)

Route `--upgrade-idle-baseline-manifest-v1` (runbook §3), frozen precedent
`--upgrade-idle-ceccb-v1` / `--upgrade-idle-source-capture-v1` /
`--upgrade-idle-search-bootstrap-v1` (`nats-rollout-preservation/README.md`
lines 443–488): each route accepts only the reviewed installed binding and
writes its own receipt (`upgrade-idle-<route>.json`) + preserved marker
(`code-baseline-manifest-preserved` for this route).

HONEST BOUNDARY: the route handler, its receipt and the marker are the P3
owner-gated node custody transition (runbook §2 P2 note) — they are NOT part
of the P2 package and do not exist yet in the frozen tooling. The owner
executes this transition node-side following the frozen precedent; the
assistant does not fabricate the handler command. Before install: sha256 pins
verified; node `stage-b-runner.py` permissions/ownership unchanged.

## Step 2 — Phase 1 capture (owner, node; read-only probe)

Probe script (M7b precedent, unchanged; sha256
`8EFF6588315F314B7FFBC2432540D74EE2207ED25080274915B06FB7049E2052`, local
copy `C:\Users\Sergey\AppData\Local\Temp\opencode\m7b_probe\capture_doc_probe.py`):
zero mutation — only `kubectl get`; tag-only images resolved via owning pod
`containerStatuses[].imageID`, never fabricated.

Run (zero node writes — the script streams via stdin):

```powershell
cmd /c "ssh -i C:\Users\Sergey\.ssh\voice_staging_ed25519 pmd@192.168.0.109 python3 - < C:\Users\Sergey\AppData\Local\Temp\opencode\m7b_probe\capture_doc_probe.py > capture_doc.json"
```

Verify: stderr `PROBE-DONE resolved=9 unresolved=0` (or record any unresolved
— never fabricate a digest). Canonicalize the capture time to uppercase-Z UTC
(`captured_at`; M7b precedent: document mtime canonicalized).

## Step 3 — Phase 2 candidate (owner, node, euid-0)

```
python3 ceremony_runner.py --code <installed-bundle-dir> \
    --pin <CEREMONY_CAPTURE_MANIFEST_SHA256> \
    --phase steady \
    --lock-dir <lock-dir> \
    -- --capture-doc <capture_doc.json> \
       --frozen-records <installed-bundle-dir>/frozen-records.json \
       --captured-at <TS> \
       --source-sha <40-hex master sha recorded at Step 0> \
       --out-dir <fresh empty dir>
```

Mechanics (fail-closed, `ceremony_runner.py` docstring): root gate → arg
checks → pin verification → flock → out-dir emptiness → in-process
`ceremony_cli.main` → exclusive `runner_mechanics.json` receipt (phase
carried at the mechanics layer) → P1 exit code verbatim. Exit codes:
`0` verdict OK / `1` verdict HALT (a real result — record as HALT, never
waived) / `2` tooling or mechanics refusal (never a verdict). `--phase` is
runner-owned (must NOT appear in the forwarded remainder); `steady` mirrors
the M7b equivalence baseline — `ceremony`/`scaled` observations were clean on
the prep dry-run and may be recorded additionally.

Artifacts in `<out-dir>`: `candidate_manifest_v1.yaml`, `baseline_record.json`,
`diff.json`, `terminal_receipt.json` (schema
`voice-staging-baseline-terminal-receipt-v1`), `ceremony_evidence.json`,
`summary.txt`, `runner_mechanics.json`. Attach to TT (runbook §5).

## Step 4 — Phase 3 human review (owner)

Review diff against baseline v1 (repo-side, every delta dispositioned — no
silent deltas; M7b precedent `diff_dispositions_v1.json`: 3 successors
carrying GIS evidence, 8 unnamed infra deployments, 3 StatefulSets,
marker/PVC identity):

```powershell
python -c "import sys,json; sys.path.insert(0, r'D:\Git\Voice\scripts\staging\baseline-manifest'); import loader, capture; ref=loader.load_manifest(r'<baseline v1 yaml>'); cand=loader.load_manifest(r'<candidate yaml>'); print(json.dumps({'deltas': capture.diff_manifests(ref, cand)}, indent=2))"
```

Note: the CLI's own `diff.json` is computed with `reference=None` (candidate
vs nothing); the review diff above is the one dispositioned against v1.
Candidate emits `waivers: []` (M7 constraint; runbook §6).

## Step 5 — Phase 4 equivalence (repo-side; assistant re-runnable)

`drift.verify(candidate, snapshot, 'steady')` → ok=True (verifier 1.0.0,
revision 1) + the 5 mutation probes halting with the M7b codes
(`drift_digest_mismatch`, `drift_replicas_mismatch`,
`drift_marker_data_mismatch`, `drift_workload_missing`, `drift_uid_mismatch`)
+ pristine re-verify clean. The prep driver
(`C:\Users\Sergey\AppData\Local\Temp\opencode\m11_prep_dryrun\drive.py`)
performs exactly this set; for the formal Phase 4 the assistant re-runs it
against the owner's ceremony-day artifacts (paths parameterized), clearly
labeled as ceremony evidence.

## Step 6 — Phase 5 freeze baseline authority #2 (owner)

Sign/freeze candidate manifest rev 1. The CLI does NOT sign or freeze (P1
boundary). Terminal receipt binds `manifest_revision` +
`DRIFT_VERIFIER_VERSION` + four verdict slots + provenance; phase carried in
ceremony evidence (P2 requirement). Unsupplied contract/evidence slots stay
`provided:false` — never a silent pass.

## Step 7 — Phase 6 live re-verification (owner, euid-0; replaces PROVISIONAL)

- `consumer_contract.digest` (`MEDIA_ABORT_ACTIVE` `e9d46f0a…` PROVISIONAL)
  → native JetStream byte-integrity re-verification; cluster feeds; root-owned
  feeds → existing root ceremony per audit S8.
- `evidence_policy.retained_files` (`{}` recorded gap; root-owned node files).
- `migration.jobs` (`[]` recorded gap; frozen literal-16 historical pin).

## Step 8 — Phase 7 archive frozen paths LAST (owner)

Only after one correct terminal verdict. Rollback preserved: frozen gates +
archived code + frozen documents still exist; the cluster returns to the safe
halted state if needed. STAGING claim released only after the ceremony is
recorded.

## Evidence discipline (runbook §5)

TT attachments per phase: capture document digest, candidate manifest,
baseline record, terminal receipt, diff dispositions, ceremony checklist.
Every phase records its outcome; a HALT verdict is recorded as HALT. No
waiver may convert a halt into a pass. Recorded gaps
(`migration.jobs=[]`, `evidence_policy.retained_files={}`, PROVISIONAL
consumer digest) are tracked to Phase 6, not hidden.
