# M11 Re-baseline Ceremony — Runbook APPROVED (owner-gated)

Status: **APPROVED by owner 2026-12-19 — EXECUTABLE.** P1–P2 DONE (section
2); P3 gate #1 (owner runbook approval) MET 2026-12-19; P3 gate #2 (owner
euid-0 ceremony session) is the remaining owner action. Node-ceremony code
prerequisites MERGED: custody route `--upgrade-idle-baseline-manifest-v1`
(PR #1271, merge commit `7361db14b0b9`), full-tree bundle builder + strict
route pins (PR #1272, merge commit `f541098a109e`, 2026-12-20T21:27:35Z).
Path B repo-side re-baseline Phases 1–4 PASS (TT `c19`/`c24`). This artifact
is the owner-gate document required by
`EXECPLAN_stg_baseline_rearchitecture_20261216.md` (Scope item 11, M11
milestone) before any Stage-B/C command or node mutation.

Source plan: `.agent/execplans/EXECPLAN_stg_baseline_rearchitecture_20261216.md`
(M0–M10 merged: PR #1268, merge commit `338f7e3b3b245c560c173d145e60341daf29f9cd`;
master record `d1b6e5d226ba`). Audit: `AUDIT_stg_rearchitecture_plan_20261216.md`.
Tracker: TT `OPS-STG-SUCCESSOR-ADMISSION-R1-V1` (claim `4fec503c-adba-4fdf-9462-960bf172e54c`,
STAGING held; merge record `c24`, checkpoint `e42`).

## 0. Purpose and scope

Establish **baseline authority #2** on the STG node: the re-baseline ceremony
(capture live → candidate manifest → human-reviewed diff → freeze as signed
baseline with review evidence), then archive frozen paths LAST, with the
rollback path preserved. Data-preserving only. The cluster is currently HALT
(frozen-22 verifier verdict 2026-12-13, deploy base T
`c8e0c8c89e8ebbdcece01bbba787077c92793e5e`); this ceremony does not roll
anything out — it re-establishes baseline authority on the live successor
cluster state.

## 1. Hard boundaries (invariant for the whole ceremony)

- The assistant issues **no Stage-B/C commands**, performs **no node mutation**,
  and **never runs sudo**. All node-side execution is owner-driven (euid-0).
- Node `stage-b-runner.py` stays `root:root:0600`; the assistant never reads or
  writes it directly. Patches/artifacts go via repo copies, applied by the owner.
- STAGING claim stays held until the ceremony completes and is recorded.
- **Data preservation is never waivable.** Waivers cannot admit workloads.
- GIS provenance record (operation `d859e8ed8238`, `root:root:0600`) **coexists**:
  it is NOT replaced by the first re-baseline; the manifest references it as
  evidence (README "Honest boundaries"; audit D).
- Frozen paths are archived **LAST** — only after the new system produced one
  correct terminal verdict. Frozen gates + archived code + frozen documents
  still exist afterwards (rollback).

## 2. Prerequisites (status as of 2026-12-18)

- **P0 — DONE.** Re-architecture merged on master (`338f7e3b3b24`; record
  `d1b6e5d226ba`). ci-gate PASS on head `3ed088fc5619` (run 50046235789;
  owned-enrollment red tolerated per #1266 precedent, evidence recorded).
  Suite 416/416. Candidate manifest v1 + five dry-run artifacts in TT
  (comment `c3`, attachments `a6903fe5…`/`29358f7b…`/`7b152fed…`/`8bfe1152…`/`79ac8f08…`;
  `capture_digest 4522aedd364e…`, `source_sha 4842501b2136…`).
- **P1 — DONE (code): node-facing ceremony entry.** Landed via PR #1269
  (merge commit `4199e36cfb8c`, 2026-12-18T16:53:46Z): new module
  `scripts/staging/baseline-manifest/ceremony_cli.py` (orchestrates capture
  document → candidate manifest → `drift.verify` → `baseline_runner.run`
  receipt → ceremony evidence with the phase carried) +
  `ceremony_cli_test.py` (50 tests; suite 466/466 local + canonical docker;
  regression pin digest `4522aedd…` unchanged) + reviewed
  `frozen-records.json`. TDD chain on branch `stg-baseline-m11-ceremony`:
  plan `49730aab1ac4` → RED `350c19d1e1da` → GREEN `6f0fdb900569` →
  frozen-records `1b1a84e7dd39` → r1 dispositions `b234b7f7898e` → r2
  dispositions `abb613f64b3c` → r3 record `09e0911dab0a`. Review rounds:
  A APPROVE (r1), C APPROVE (r2), E APPROVE (r3, delta of `abb613f64b3c`;
  E-N1 doc nit closed in the round-3 record). Exit codes 0=OK / 1=HALT /
  2=tooling, never conflated; the CLI does NOT sign or freeze (owner
  Phase 5). ci-gate on head `09e0911dab0a` (run 50334365088): 96 pass /
  3 fail / 1 skip — all three reds registered classes, zero new:
  `owned-enrollment` (infra class, TT CI-OWNED-ENROLLMENT-TARGET8,
  tolerated per #1266/#1268), `space-native-installer-integration`
  (native50 chain; signature `NATIVE_INSTALLER_TEST_FAILURE_HELPER` +
  `source type qualification failed` at step `Run Space over100 legacy
  cohort and native Ban proof` = the 2026-12-01 ci.md record; custody
  `CI-NATIVE50-INSTALLER-TRANSITION-CHAIN` not poached), `ci-gate` (leaf
  propagator: "affected checks did not succeed:
  space-native-installer-integration"). Diff = Python staging scripts +
  docs only, zero overlap with the red classes. Merged `--merge --admin`
  per the debt-red precedent chain (#1165–#1173 → #1174 → #1266 → #1268).
- **P2 — DONE (code): runner mechanics migration.** Landed via PR #1270
  (merge commit `93b4bd2f6be4`, 2026-12-18T20:32:54Z): new modules
  `scripts/staging/baseline-manifest/ceremony_runner.py` (frozen-parity
  fail-closed mechanics wrapping the P1 CLI: root gate → separator/phase/
  out-dir arg checks → manifest-driven code-pin sha256+custody verification →
  flock → out-dir emptiness → in-process `ceremony_cli.main` → exclusive
  `runner_mechanics.json` receipt `voice-staging-baseline-runner-mechanics-v1`
  carrying the phase at the mechanics layer; 16-token refusal dialect, never a
  verdict on refusal) + `ceremony_bundle.py` (sha-pinned bundle builder) +
  69 new tests (suite 535/535 local + canonical docker; regression pin digest
  `4522aedd…` unchanged). Module renamed `runner` → `baseline_runner`
  (frozen collision via `oracle_test.py:84-87`); P2 modules prefixed
  `ceremony_*`. TDD chain on branch `stg-baseline-m11-p2-runner`:
  plan `bc75d1136190` → RED `6ee76f83a4c8` → GREEN `09deb9be40c4` →
  r1 dispositions `861c0a7e3219` → r2 APPROVE record `ea9db0f056fb`
  (0 new findings; all 8 r1 dispositions verified incl. mutation testing).
  ci-gate on head `ea9db0f056fb` (run 50369037959, attempt 2): 116 checks,
  3 fail — all registered classes, zero new: `owned-enrollment` (exact
  `ValueError: target8 Go image identity mismatch`, ci.md:173, TT
  CI-OWNED-ENROLLMENT-TARGET8), `space-native-installer-integration` (step
  `Run Space over100 legacy cohort and native Ban proof` — byte-identical
  signature to merged #1269 run 50334365088: "Go integration matrix evidence
  rejected" + DB `ERROR: source type qualification failed` +
  `NATIVE_INSTALLER_TEST_FAILURE_HELPER`; recorded class B native50 chain,
  ci.md:287, TT CI-NATIVE50-INSTALLER-TRANSITION-CHAIN, foreign custody not
  poached), `ci-gate` (leaf propagator, ci.md:288). Attempt-1 legacy24 red
  resolved by the recorded rerun-on-flake policy (ci.md:301-304): attempt-2
  legacy24 receipt exit_code 0, 7 cases passed. Diff = 6 files (baseline-
  manifest Python + plan), zero overlap with Go/space red classes. Merged
  `--merge --admin` per the debt-red precedent chain (#1165–#1173 → #1174 →
  #1266 → #1268 → #1269). Delivered as a NEW artifact for the sha-pinned
  bundle route (section 3); the frozen repo copy
  `scripts/staging/stage-b-ceremony/stage-b-runner.py` is NOT modified
  (archive LAST). The `--upgrade-idle-baseline-manifest-v1` route handler +
  receipt + marker were implemented and merged after this bullet was
  written: PR #1271 (merge commit `7361db14b0b9`, 2026-12-20) — the route
  accepts the `INSTALLED_COHORT_BINDING` predecessor, writes the receipt +
  marker; applying it remains the owner's P3 euid-0 node action (Steps
  0–8, `PACKAGE_m11_owner_execution_20261219.md`).
- **P3 — IN PROGRESS (owner): owner-approved runbook + owner euid-0 session.**
  Gate #1 (runbook approval) MET 2026-12-19: the owner approved this
  document in chat and directed rollout. Gate #2 (owner euid-0 ceremony
  session) remains: node-side phases (custody bundle apply, Phase 6
  root-owned-feed re-verification, Phase 7 archive) are owner-executed; the
  assistant prepares repo-side artifacts, runs read-only verification, and
  records evidence — never sudo, never node mutation.

The ceremony MUST NOT start until P1–P3 are met.

## 3. Node code-custody transition (follows the `--upgrade-idle-*` precedent)

Precedent: `scripts/staging/nats-rollout-preservation/README.md` lines
443–488 — each code transition is a named route with its own receipt and a
"preserved" marker (e.g. `--upgrade-idle-ceccb-v1` →
`upgrade-idle-ceccb-v1.json` receipt + `code-ceccb-preserved`;
`--upgrade-idle-source-capture-v1`; `--upgrade-idle-search-bootstrap-v1`).
Bundle build precedent: README lines 333–358 (`python bundle.py KERNEL OUTPUT
LINUX_BOOTSTRAP_RENEWER [LINUX_STORY_PROBE]`).

M11 route (implemented + merged: PR #1271 `7361db14b0b9` route handler;
full-tree bundle builder + strict pins PR #1272 `f541098a109e`, see §3.1 —
applying it remains the owner's P3 euid-0 node action):

- Route: `--upgrade-idle-baseline-manifest-v1`.
- Bundle: sha-pinned bundle of `scripts/staging/baseline-manifest/` (merged
  package) + the P1/P2 ceremony runner artifact(s).
- Receipt: `upgrade-idle-baseline-manifest-v1.json` + marker
  `code-baseline-manifest-preserved`.
- The owner applies the bundle from the repo copy on the node; sha256 pins are
  verified before install; node `stage-b-runner.py` permissions/ownership are
  unchanged.

### 3.1 Successor composition — RESOLVED 2026-12-20 (assistant, repo-side)

The §3 bundle description above ("baseline-manifest package + P1/P2
artifacts") predates the custody-route launcher
(`root-launch-baseline-manifest.template.sh`), which extracts the bundle to
`rollout-code-<uuid>` and executes the bundle's OWN
`nats-rollout-preservation/installer.py`; `_upgrade_code` then swaps
`installed/code` WHOLESALE with that tree (`installer.py:240-247`). The bundle
is therefore necessarily a COMPLETE installed tree, not a flat module drop.
The current flat `ceremony_bundle.py` (RUNTIME_FILES only) is incompatible
with that launcher and is reworked accordingly.

**Decision: the successor tree is the current-repo (HEAD) runtime tree**, not
a `d9a4a292`-based tree. Rationale:

1. **Fence enforcement is mandatory.** Deploy gate `staging-deploy.yml:442`
   requires `resource_claim.py`, and its purpose is ENFORCED TT resource
   fencing. Only the HEAD `bridge_client.py` imports `resource_claim`
   unconditionally and validates `VOICE_TTENREC_CONTEXT` for every non-status
   action; the `d9a4a292` `bridge_client.py` does not import it at all. A
   `d9a`-based tree carrying an inert `resource_claim.py` would pass the gate
   by letter while bypassing its reviewed intent — a custody-discipline bypass
   (hard boundary, runbook §1/§8). The node must run current reviewed code
   with the fence live.
2. **Self-consistency.** The bundle's `installer.py` must carry the M11 route
   (only HEAD has it) and the strict route checks installer-byte drift against
   the executing installer. A single coherent HEAD tree is self-consistent by
   construction; a mixed `d9a`+HEAD tree is fragile (API drift) and was the
   source of the earlier dead 90/91-member designs.
3. **Rollback preserved.** The `d9a4a292` predecessor (81-member binding
   `78f5532c…`) is preserved wholesale by `_upgrade_code` as
   `code-installed-78f5532c-baseline-manifest-preserved`. "Preserve predecessor
   bytes" is satisfied by the preserved copy, not by the new tree. The data
   swap is untouched (code-only transition; cluster stays halted).

**Member set** (generated from HEAD, pinned in a new
`baseline_manifest_successor_fixture.json`, docker-verified before any sha is
recorded): the HEAD static import-closure of the runtime entry points
(`installer.py`, `bridge.py`, `bridge_client.py`, `workflow_entry.py`,
`root_cli.py`, `root_main.py`) + runtime data files
(`nats-known-baseline/deployed-contract.json`,
`nats-rollout-preservation/closed-seal-source-policies.json`) + the three
node-only binaries (`nats-known-baseline/kernel`,
`nats-rollout-preservation/bootstrap-renewer`,
`nats-rollout-preservation/story-current4-probe` — owner-supplied at build,
pins in `staging_prerequisites.py:BINARY_PINS`) + the baseline-manifest
runtime (`baseline-manifest/` modules + `frozen-records.json`) + the two root helpers present in
the predecessor (`configure-kubectl-ci.sh`, `mail-only-patch.py`). HEAD's
closure pulls in `staging_cohort_preservation{,_auth,_auxiliary,_pg,
_runtime}.py`, which are absent from the full23 (94) set — confirming the
full23 member set is NOT compatible with HEAD bytes. Count exceeds 89, so a
new size-gate name-hash pin is added to BOTH gate copies
(`root_cli.py:code_binding` and `staging-deploy.yml`), which are duplicates.

**Result (landed 2026-12-20; MERGED as PR #1272, merge commit
`f541098a109e`, 2026-12-20T21:27:35Z; head `68f0aca30235`, 10 files
+829/−326):** member set
FROZEN at 108 (92 runtime `.py` + 8 baseline-manifest `.py` + 3 data/policy
JSONs + 2 root helpers + 3 node binaries); predecessor(81) ⊂ full23(94) ⊂
members(108). Size-gate 108 name-hash
`6e438f3c86b6e89861632f97d47092265a3c7a7ea161e344192420885887b114` added to
both gate copies; target projection (107 members, installer excluded)
`875ff3cbd1f334432defdd04cb66268b2b36e0af7336c1a1be52579a40d3e9f1` pinned in
`installer.py:BASELINE_MANIFEST_TARGET_PROJECTION`. Reviewed inventory lives
in `nats-rollout-preservation/baseline_manifest_successor_fixture.json`; the
rebuilt builder is fixture-driven (no embedded member list) and fail-closed.
Verification: composed-tree import of all 92 runtime `.py` modules PASS
(canonical docker); baseline-manifest suite 541 OK; strict-route suite 10 OK
(incl. repo-bytes-vs-fixture drift oracle); builder suite 15 OK.

**Superseded intent:** the earlier plan to take successor source bytes from
`d9a4a292` (minimal-drift) is REVERSED — it forces the inert-fence bypass in
(1). The predecessor stays intact as the preserved rollback copy; the new tree
is HEAD.

**Verification gate:** the composed tree must pass a canonical-docker import
test (all entry points + lazy imports resolve) before the bundle sha is
recorded; dynamic-import (`importlib`/`__import__`) use in the tree is checked
explicitly so the closure is not silently incomplete.

## 4. Ceremony phases (owner-executed, euid-0)

Recorded live-state anchors (M7b/M8, read-only; re-verify at Phase 0, do not
assume): marker ConfigMap uid `cbafb90c-6974-4642-86d6-09b2eef1c843` (rv
4817027, data 5 keys → projection 3); dataPVC
`voice-nats-jsdata-d20261014a83c5bdb`; generation `r20260930a4`;
knownRolloutOperation `0e2be62a3326`; hub PV `pvc-cca61497-0d14-4651-8333-7affbb01d3cd`;
live hub security 10000/OnRootMismatch/10000/10000/True.

- **Phase 0 — read-only node verification.** HALT state preserved; dataPVC
  Bound; marker present; hub Deployment present; no unexpected drift since
  2026-12-17 (read-only kubectl census).
- **Phase 1 — capture.** Owner collects raw read-only kubectl JSON into a
  capture document. Resolve tag-only images via pod `containerStatuses.imageID`
  (M7b probe: resolved=9, unresolved=0 — never fabricate a digest).
- **Phase 2 — candidate.** Run the capture tooling → candidate manifest v1
  (revision 1; 35 workloads = 21 cohort + 3 successor + 11 infra; hub custody
  separate; image_roster 26, actor 19, leaf 18; proof 19×4; migration 16 dbs /
  jobs `[]`; consumer 15 streams / 42 pairs; evidence `{}`; waivers `[]`;
  canonical uppercase-`Z` `captured_at`).
- **Phase 3 — human review.** Owner reviews the diff artifact and dispositions
  EVERY delta (M7b precedent: 3 successors carrying GIS evidence, 8 unnamed
  infra deployments, 3 StatefulSets, marker/PVC identity;
  `diff_dispositions_v1.json`). No silent deltas.
- **Phase 4 — equivalence.** `drift.verify(candidate, snapshot, steady)`
  ok=True (verifier 1.0.0, rev 1); mutation probes halt with expected codes
  (M7b: 5/5). This re-proves real-input equivalence on the ceremony-day state.
- **Phase 5 — freeze baseline authority #2.** Sign/freeze manifest rev 1;
  build the terminal receipt binding `manifest_revision` + `DRIFT_VERIFIER_VERSION`
  + four verdict slots + provenance; **phase carried in ceremony evidence**
  (P2 requirement).
- **Phase 6 — live re-verification (replaces PROVISIONAL values).**
  - consumer_contract digest (`MEDIA_ABORT_ACTIVE` `e9d46f0a…` PROVISIONAL) →
    native JetStream byte-integrity re-verification (cluster feeds; root-owned
    feeds → existing root ceremony per audit S8);
  - `evidence_policy.retained_files` (`{}` recorded gap; root-owned node files);
  - `migration.jobs` (`[]` recorded gap; frozen literal-16 historical pin).
- **Phase 7 — archive frozen paths LAST.** Only after one correct terminal
  verdict. Rollback preserved: frozen gates + archived code + frozen documents
  still exist; the cluster returns to the safe halted state if needed.

## 5. Evidence requirements (honest evidence only)

- TT attachments: capture document digest, candidate manifest, baseline record,
  terminal receipt, diff dispositions, ceremony checklist.
- Receipt schema `voice-staging-baseline-terminal-receipt-v1`; unsupplied
  contract/evidence slots stay `provided:false` — never a silent pass.
- Every phase records its outcome; a HALT verdict is recorded as HALT (no
  waiver may convert a halt into a pass; data-preservation set is
  never-waivable).

## 6. Waivers at re-baseline

- consume-on-rebaseline: the candidate emits `waivers: []` (M7 constraint).
- cap ≤2 (counting ALL listed waivers), expiry, narrow scope
  (severity + workload + field_path + digest); rejection precedes expiry;
  EXPECTED never matches; full visibility ledger.

## 7. Recorded gaps / follow-ups (not ceremony blockers unless noted)

- `migration.jobs = []` and `evidence_policy.retained_files = {}` — recorded
  gaps, revisited in Phase 6.
- consumer_contract digest PROVISIONAL — Phase 6 live re-verification.
- readiness/`status.replicas` gap (M10 review r1 #13): the snapshot contract
  does not carry the field; extension = its own reviewed PR. NOT a ceremony
  blocker (narrow fail-open vs frozen `ready()`; recorded per M6-R2-OBS-1
  discipline).
- GIS provenance record coexists (section 1); the manifest references it as
  evidence and the first re-baseline does not replace it.

## 8. Sign-off (owner gate)

Owner approval of this runbook (and completion of P1/P2 code artifacts) is
what unlocks the ceremony. Until then: no Stage-B/C commands, no node
mutation, STAGING claim held. Assistant's role during the ceremony: prepare
repo-side artifacts, answer questions, record evidence — never execute on the
node.

**SIGN-OFF RECORD (2026-12-19):** Owner approved this runbook in chat
("апрув, раскатывай давай") and directed rollout. P3 gate #1 (runbook
approval) is therefore MET; P1/P2 code artifacts are complete (section 2).
The ceremony is unlocked. Division of labour per sections 3–4 is unchanged
and remains a hard boundary: the owner executes the euid-0 / node-side
phases (custody bundle apply, Phase 1 live capture collection, Phase 6
root-owned-feed re-verification, Phase 7 archive); the assistant prepares
repo-side artifacts, runs read-only verification, and records evidence —
never sudo, never node mutation, never direct read/write of the node
`stage-b-runner.py` (root:root:0600). STAGING claim stays held.
