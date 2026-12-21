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

## Node prerequisites (discovered 2026-12-21, assistant read-only probe)

The node `/usr/bin/python3` (Debian 13 trixie, 3.13.5) has NO PyYAML and no
pip (`yaml MISSING ModuleNotFoundError`; `python3 -m pip` → no module named
pip). The Step 3 chain (`ceremony_runner.py` → `ceremony_cli.py` →
`loader.py`) imports `yaml`, so the owner installs the distro package
BEFORE Step 3:

```bash
sudo apt-get update
sudo apt-get install -y python3-yaml
python3 -c "import yaml; print(yaml.__version__)"   # must print 6.x
```

Standard library only; it touches no preservation file and not the frozen
`stage-b-runner.py`. If apt fails (no network), STOP and report — never
improvise an alternative install path.

The three owner-supplied binaries were verified present, ELF, pmd-readable,
and byte-identical to the fixture pins on the node on 2026-12-21 (read-only
`sha256sum`): `nats-known-baseline/kernel`
`9fced2b6eb7ca33d744ceceb1550774ee7a3a6f423c1a3561ab2d3afba107548`,
`nats-rollout-preservation/bootstrap-renewer`
`618f1f78e650d19c4948c1d08741ed625c6f9aa706159219dbf11c785a56237c`,
`nats-rollout-preservation/story-current4-probe`
`88b6c89b9e57d028c5371db3faaea9eec4624223f54204b59056525f6971f53a`, all
under `/var/lib/voice-nats-preservation/installed/code/`.

## Step 0 — Build the ceremony bundle (repo-side)

From the repo root at the revision to be recorded as `--source-sha`
(40-hex; current master `f8310ba53e45` unless a later reviewed commit lands):

```powershell
python scripts\staging\baseline-manifest\ceremony_bundle.py `
    <LINUX_KERNEL_PATH> <OUTPUT_DIR> <LINUX_RENEWER_PATH> <LINUX_STORY_PROBE_PATH>
```

The three node binaries are owner-supplied Linux artifacts (they are node
files, not repo files); their exact bytes are pinned by the reviewed fixture
`scripts/staging/nats-rollout-preservation/baseline_manifest_successor_fixture.json`
(108 members). The builder reads every repo-backed member from
`scripts/staging/<member>`, verifies each sha256 against the fixture
fail-closed (missing file / symlink / drifted byte / non-ELF binary / missing
or invalid fixture all refuse the build BEFORE any output is written), then
writes `<OUTPUT_DIR>/ceremony-bundle.tar` and the instantiated
`<OUTPUT_DIR>/root-launch-baseline-manifest.sh`.

Prints (record BOTH, in the TT ceremony evidence):

```
CEREMONY_BUNDLE_SHA256=<bundle sha>
CEREMONY_CAPTURE_MANIFEST_SHA256=<manifest sha>   # this is the runner --pin
```

The bundle is deterministic (byte-identical for identical sources + binaries);
the node NEVER rebuilds it. `CEREMONY_CAPTURE_MANIFEST_SHA256` is the `--pin`
value for Step 3. Bundle contents (reviewed inventory, 108 members): the
COMPLETE current runtime tree — 92 runtime `.py` modules (full static import
closure: 86 in `nats-rollout-preservation/`, 6 in `nats-known-baseline/`),
8 `baseline-manifest/` `.py` modules, 3 data/policy JSONs
(`baseline-manifest/frozen-records.json`,
`nats-known-baseline/deployed-contract.json`,
`nats-rollout-preservation/closed-seal-source-policies.json`), 2 root helpers
(`configure-kubectl-ci.sh`, `mail-only-patch.py`), and 3 owner-supplied node
binaries (`kernel`, `bootstrap-renewer`, `story-current4-probe`). Tar holds
109 entries (108 members + `capture-manifest.json`). ExecPlan §3.1 records
the composition rationale (HEAD-based full tree; d9a-based designs rejected
because the TT fence is HEAD-only).

## Step 1 — Node code-custody transition (owner, euid-0)

Route `--upgrade-idle-baseline-manifest-v1` (runbook §3), frozen precedent
`--upgrade-idle-ceccb-v1` / `--upgrade-idle-source-capture-v1` /
`--upgrade-idle-search-bootstrap-v1` (`nats-rollout-preservation/README.md`
lines 443–488): each route accepts only the reviewed installed binding and
writes its own receipt (`upgrade-idle-<route>.json`) + preserved marker
(`code-baseline-manifest-preserved` for this route).

**STATUS UPDATE 2026-12-20**: The route handler is now MERGED (PR #1271,
commit 7361db14b0b9). The handler accepts the installed 81-member cohort
binding `78f5532cfc06766e5482caf402a6a0d30c7d47255f1fc441a43149132859546b`
(verified on STG node via read-only probe).

**Instantiating the launcher** (repo-side, after Step 0):

1. The Step 0 builder ALREADY writes the instantiated launcher
   `<OUTPUT_DIR>\root-launch-baseline-manifest.sh`: the three build-time
   placeholders (`__CEREMONY_BUNDLE_SHA256__`, `__CEREMONY_BUNDLE_BYTES__`,
   `__CEREMONY_BUNDLE_FILES__`) are filled from the built tar. The owner
   fills ONLY `__CEREMONY_BUNDLE_PATH__` — the node-side location of the tar
   (e.g. `/home/pmd/ceremony-bundle/ceremony-bundle.tar`), unknown at build
   time:
   ```powershell
   python -c "from pathlib import Path; p = Path(r'<OUTPUT_DIR>\root-launch-baseline-manifest.sh'); t = p.read_text(encoding='utf-8'); assert t.count('__CEREMONY_BUNDLE_PATH__') == 1; p.write_bytes(t.replace('__CEREMONY_BUNDLE_PATH__', '/home/pmd/ceremony-bundle/ceremony-bundle.tar').encode('utf-8'))"
    # ^ BOM-safe instantiation (PowerShell 5.1 Set-Content -Encoding utf8
    # writes a BOM that breaks the bash shebang). Verify no BOM/placeholder:
    python -c "b = open(r'<OUTPUT_DIR>\root-launch-baseline-manifest.sh','rb').read(); print('BOM' if b.startswith(b'\xef\xbb\xbf') else 'no-BOM'); print('placeholder-left' if b'__CEREMONY' in b else 'all-filled')"
   ```

2. Copy the bundle tar and the instantiated launcher to the node:
   ```powershell
   scp -i C:\Users\Sergey\.ssh\voice_staging_ed25519 <OUTPUT_DIR>\ceremony-bundle.tar pmd@192.168.0.109:~/ceremony-bundle/
   scp -i C:\Users\Sergey\.ssh\voice_staging_ed25519 root-launch-baseline-manifest.sh pmd@192.168.0.109:~/ceremony-bundle/
   ```

3. On the node (euid-0, owner-executed):
   ```bash
   sudo bash ~/ceremony-bundle/root-launch-baseline-manifest.sh --upgrade-idle-baseline-manifest-v1
   ```

The launcher will:
- Verify root custody of `/var/lib/voice-nats-preservation`
- Verify source custody (uid 1000, no group-write, size match, sha256 match)
- Extract the bundle to a new `rollout-code-<uuid>` directory with mode 0o400
- Verify the capture-manifest.json member hashes
- Execute `installer.py --upgrade-idle-baseline-manifest-v1` which will:
  - Verify the installed binding matches `INSTALLED_COHORT_BINDING`
  - Acquire the operation lock
  - Marker gate: require phase=active and no known*Operation keys, EXCEPT the exact frozen media-abort marker anchored in runbook §4 (uid `cbafb90c-6974-4642-86d6-09b2eef1c843`, rv 4817027, the exact 5-key data); only that exact shape defers to the retirement-closure check below. Any drift, extra key, other operation, or other route keeps the coarse refusal.
  - Verify retirement closure
  - Verify directory trust (inbox mode 0o1730, no world-write)
  - Swap the code (preserve old as `code-installed-78f5532c-baseline-manifest-preserved`)
  - Write receipt `upgrade-idle-baseline-manifest-v1.json`
  - Print `NATS_ROLLOUT_BRIDGE=UPGRADED_IDLE_BASELINE_MANIFEST_V1_KEYS_POLICY_HISTORY_PRESERVED`

Before install: sha256 pins verified; node `stage-b-runner.py` permissions/ownership unchanged.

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

```bash
mkdir -p ~/ceremony-bundle/lock
sudo /usr/bin/python3 /var/lib/voice-nats-preservation/installed/code/baseline-manifest/ceremony_runner.py \
    --code /var/lib/voice-nats-preservation/installed/code \
    --pin <CEREMONY_CAPTURE_MANIFEST_SHA256> \
    --phase steady \
    --lock-dir /home/pmd/ceremony-bundle/lock \
    -- --capture-doc /home/pmd/ceremony-bundle/capture_doc.json \
       --frozen-records /var/lib/voice-nats-preservation/installed/code/baseline-manifest/frozen-records.json \
       --captured-at <TS> \
       --source-sha <40-hex master sha recorded at Step 0> \
       --out-dir /home/pmd/ceremony-bundle/out
```

Lock/out placement: `--lock-dir` must already exist, and neither directory
may live under `/var/lib/voice-nats-preservation/rollout-*` — the custody
transition globs `rollout-*` there and would misread a foreign directory
(`checkpoint.json` missing). The owner staging area `~/ceremony-bundle/`
is the safe location; `--out-dir` must be fresh/empty (absent is fine —
the CLI creates it; a non-empty dir is refused `out_dir_not_empty`).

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
