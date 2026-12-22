# ExecPlan: STG R1 — re-anchor the frozen retirement-closure / workload-axis gates to data

Status: DRAFT for separate review (c11 authorization). Implementation NOT started.
Card: `OPS-STG-SUCCESSOR-ADMISSION-R1-V1`. Worktree `D:\Git\Voice-stg-r1-closure`,
branch `stg-r1-closure` from `origin/master` `cebdc587`.

## Purpose

Make the M11 Step-1 retirement-closure gate (`installer._upgrade_idle_transition`,
route `--upgrade-idle-baseline-manifest-v1`) **satisfiable against the real, evolved
STG node state** by re-anchoring the frozen verifier's workload-axis checks away from
live/hardcoded cluster constants and onto data (the record's own frozen pins + internal
consistency for the historical closure; the declarative baseline manifest for the live
capture path). After this PR is merged, CI-green, and a new owner-approved runbook
exists, the owner can run Stage B (fresh authority + media-target family) and the M11
Step-1 closure passes on a clean, fail-closed basis — unblocking the data-preserving
STAGING re-baseline (baseline authority #2).

This is the "R1" route explicitly authorized by the owner (successor-card comment c11,
2026-12-16): "the frozen-verifier/compiler semantics change (workload-axis gates a/c/d
plus the capture marker and preflight replicas conflicts) is approved as a NEW major PR
with separate review." Planning is from scratch; the superseded design note (attachment
`89045a02`) and the R1 admission-set approach (card comment c1/c2) are NOT reused.

## Context

- Docs / authority:
  - Successor card `OPS-STG-REVIEWED-BASELINE-SUCCESSOR-V1` comments c10 (gate census),
    c11 (owner authorization + scope), c12 (byte-identity correction: `60851a173da8`
    made `:1265` data-driven but membership/set-equality still bind the frozen set).
  - R1 card `OPS-STG-SUCCESSOR-ADMISSION-R1-V1` comments c2 (admission-set rejected as
    stopgap), c27 (Path A marker-gate amendment merged `cebdc587`), c28 (Step-1 crash +
    root-cause), c29 (root inventory + TT backup).
  - `.agent/execplans/EXECPLAN_stg_baseline_rearchitecture_20261216.md` — the declarative
    baseline-manifest engine (M1–M10 DONE). Its Context (lines 63–94) and M3 constant
    table (lines 715–723) already map each hardcoded constant to a manifest field
    (`image_roster`, cohort count, `leaf_roster`, `evidence_policy.retained_files`, ...)
    with the note "Sites deleted with frozen path (M11)". **Those old sites in the
    installer closure path were NOT migrated** — that is exactly the gap R1 closes.
  - `.agent/execplans/EXECPLAN_stg_baseline_m11_ceremony_20261218.md` (approved runbook)
    + `PACKAGE_m11_owner_execution_20261219.md` (Step 0–8 turnkey commands).
  - `scripts/staging/stage-b-ceremony/baseline-ceremony-pack-T-20261210.md` (HALT pack,
    gates a–d, routes R1–R4).

- Code (all byte-identical to deploy base T `c8e0c8c8` except `60851a173da8` + Path A):
  - `nats-rollout-preservation/installer.py:428-450` `_upgrade_idle_transition` — the
    Step-1 closure loop; `:446` calls `retirement.idle_state`.
  - `nats-rollout-preservation/operator_retirement.py`:
    - `verify_terminal:262` dispatch; `idle_state:1449`.
    - `verify_media_abort_terminal:1354-1446` — the media-abort closure; monitor/gateway/
      reconciled/baseline branches all converge on `media_target_templates:1401`.
    - `media_target_templates:1217-1267` — workload-axis gate (d):
      - `:1228` `set(authority['images']) != set(source_authority.IMAGE_NAMES)` — compares
        the HISTORICAL authority (23 images, Oct-15) against the LIVE constant (24).
      - `:1251` `name not in snapshots` + `:1265` `len(result)!=len(snapshots) or
        set(result)!=set(snapshots)` — binds the pack to the Oct-15 frozen-22 snapshot.
    - `media_monitor_failed:1132-1144` — monitor-branch pin loop; `media_monitor_pins()
      :1124` = `media_restart_pins()` + `MEDIA_FAILED_MONITOR:1101`. The set includes the
      original `operator-media-target-compiled.json`.
    - frozen pins `MEDIA_ABORT_OPERATION:894`, `MEDIA_ABORT_CHECKPOINT:895`,
      `MEDIA_TARGET_PREFIX:901`, `MEDIA_MONITOR_*:1097-1099`.
  - `nats-rollout-preservation/compiler.py:313` gate (a): `name not in enrolled` where
    `enrolled = list(stage.snapshots)` (frozen-22); `:323 used_images!=images`.
  - `nats-rollout-preservation/normalize.py:116-117` gate (c): Deployment membership in
    `stage.snapshots` + uid equality.
  - `nats-rollout-preservation/runtime_stage.py:107-108` capture marker: `RolloutStage
    .capture` requires marker `phase=='active'` AND absence of `knownBaselineOperation` /
    `knownRolloutOperation`. The ceremony marker carries `knownRolloutOperation`.
  - `nats-known-baseline/stage_runtime.py:167-168` preflight: core deployments must have
    `replicas==1`; the frozen cohort sits at `replicas=0`.
  - `nats-rollout-preservation/source_authority.py:31-33` `IMAGE_NAMES` (24 bare names);
    `capture_source:551`.

- Current node state (root read-only inventory, c29, 2026-12-22):
  - `rollout-0e2be62a3326/operator-media-target-compiled.json` **MISSING** (custody
    evidence lost between 2026-11-20 and 2026-12-21; pin size 1,076,345 B / `aab7efac…`).
    Restoring it = BANNED repair of a historical record.
  - `checkpoint.json`: status ABORTED, phase OPERATOR_RETIRED,
    `operator_media_abort.schema = voice-media-target-monitor-reference-v1` (monitor branch).
  - marker `voice-nats-generation` uid `cbafb90c…`, rv `4817027`, phase
    `rollout-capturing`, `knownRolloutOperation 0e2be62a3326`, exact 5-key data.
  - Cluster: 22 baseline-cohort deployments replicas=0 (data preserved), 3 successors
    replicas=1; `IMAGE_NAMES` live = 24 (gameintegration added 2026-10-17).

- Constraints (hard):
  - Data preservation never waivable; never break the node; HALT is a real result.
  - BANNED: rerun of frozen `--install --upgrade-idle-installed-cohort-v1`; adoption /
    repair of historical records (`0e2be62a3326` media-target family,
    `rollout-code-b37935f6…`, Oct-11 continuation of foreign op `3340764a7d24`).
  - No Stage-B/C commands, no node mutation, no sudo from this work (c11). This PR is
    repo-side code + tests only.
  - TDD red-first; fail-closed; honest evidence; merge commits only.

## Scope

- **In (repo-side code PR):**
  1. Re-anchor the retirement-closure workload-axis checks
     (`operator_retirement.media_target_templates` `:1228`/`:1251`/`:1265`) so the
     historical closure verifies **internal consistency + frozen pins**, not the live
     `IMAGE_NAMES` constant nor a hardcoded frozen-22 membership (design D-1 below).
  2. Re-anchor gate (a) `compiler.py:313` enrollment and gate (c) `normalize.py:116-117`
     membership to data (the target's own declared workload inventory / the baseline
     manifest), so the current 24-deployment reality is not structurally rejected.
  3. Resolve the capture-marker conflict (`runtime_stage.py:107-108`): accept the exact
     frozen ceremony marker shape (the analogue of the merged Path A installer amendment),
     fail-closed on any drift.
  4. Resolve the preflight-replicas conflict (`stage_runtime.py:167-168`): accept
     `replicas=0` for the frozen cohort, data-driven from the manifest lifecycle
     (`ceremony_replicas`), fail-closed otherwise.
  5. Differential-oracle: the re-anchored gates reproduce the frozen verdicts on the
     historical inputs (HALT on the successor cluster; identical template/render results
     on frozen-22 inputs; identical fail-closed negatives) — reuse the re-architecture M5
     harness.
  6. README baseline/admission contract note + regression subset-diff clean.

- **Out (deliberately):**
  - Node mutation, Stage-B/C commands, the ceremony RUN, `--upgrade-idle-*` execution.
  - Repair / restoration of the missing `operator-media-target-compiled.json` or any
    historical record (BANNED). Stage B (fresh authority + family + checkpoint re-point)
    is a SEPARATE owner-gated ceremony after this PR + new runbook.
  - `voice-history-audit` / F13 sources; Federation; Auth-to-Go.
  - Re-implementation of the engine half (mutation protocol, native integrity, crypto
    proofs, custody) — those stay bespoke (re-architecture Scope Out).
  - Namespace as manifest data (deliberately fixed/fail-closed).

- **Documentation gaps:** the exact re-anchoring rule (which closure checks become
  self-consistency vs stay frozen-pinned) is a design decision resolved in D-1 / the
  investigation step and confirmed in separate review. No product behavior is invented.

## Design (the semantic change)

**D-1 — historical closure verifies the record, not the present.** The retirement-closure
gate proves that the Oct-15 media-abort reached a genuine, consistent terminal state. Its
workload-axis checks currently compare the historical record against *live* constants
(`IMAGE_NAMES` 24) and a *hardcoded* frozen-22 snapshot membership. Both anchors are
wrong for a historical record: they drift as the cluster evolves and make the closure
unsatisfiable without banned repair. Re-anchor them to:
  - **frozen pins** (`MEDIA_ABORT_CHECKPOINT`, `MEDIA_ABORT_COMPATIBILITY`,
    `MEDIA_ABORT_ACTIVE`, journal/finish shas, `MEDIA_FAILED_*` pin maps) — unchanged;
    these are the immutable historical anchors.
  - **internal consistency**: authority images ↔ pack image inventory; pack deployment
    inventory ↔ normalized inventory ↔ receipt `setup`. The record must be
    self-consistent; it need not equal today's `IMAGE_NAMES` or the frozen-22 roster.
  - The *live* baseline correctness (does the current cluster match the reviewed
    baseline) is the manifest-driven drift-verifier's job (re-architecture M2/M3, which
    "subsumes membership"), NOT the historical closure's job.

**D-2 — gates (a)/(c) read the declared workload inventory.** `compiler.py:313`
`enrolled` and `normalize.py:116-117` membership bind to `stage.snapshots` (frozen-22).
Re-anchor to the target's declared workload inventory (the compiled target's own
`template_hashes`/`images` keys, and/or the baseline manifest `workloads`), so a
reviewed 24-deployment target is admissible while an undeclared/unenrolled deployment
still halts. Fail-closed on any deployment not in the declared inventory.

**D-3 — capture marker accepts the exact frozen ceremony shape.** `runtime_stage.py:107-108`
defers ONLY for the exact frozen media-abort marker (uid `cbafb90c…` + full 5-key data
equality, runbook §4 anchor), mirroring the merged Path A installer amendment; every other
marker/route keeps the coarse refusal. The anchor is pinned as module constants and
cross-checked against `operator_retirement.MEDIA_ABORT_OPERATION` by a test.

**D-4 — preflight replicas are lifecycle data.** `stage_runtime.py:167-168` accepts
`replicas == ceremony_replicas` (0 for the frozen cohort) from the manifest lifecycle,
instead of hardcoding `1`. The steady phase still requires `1`. Fail-closed on mismatch.

**Open questions for investigation + separate review (must be resolved before GREEN):**
  - Q1: For the historical closure, is "internal consistency + frozen pins" (D-1)
    sufficient to preserve the original safety guarantee, or must one workload-axis check
    stay anchored to a historical roster? (Leaning: self-consistency + pins; the
    authority binds the pack to independently-captured CI.)
  - Q2: Interaction with Stage B — after Stage B re-points the checkpoint to a fresh
    baseline-reference family, do the receipt `snapshot_sha256` / `media_abort_snapshot`
    interlocks still resolve? (Stage B mechanics are owner-gated; R1 must not assume a
    specific Stage-B output shape, only that a self-consistent family passes.)
  - Q3: Does re-anchoring (a)/(c) risk admitting an unreviewed workload? Mitigation: the
    declared inventory is itself reviewed data (manifest / target), and the differential
    oracle proves no new admission on historical negatives.

## Milestones

- [ ] **M0** — This ExecPlan written from scratch (c11) and committed in the worktree;
      TT checkpoint. (This commit.)
- [ ] **M1** — Investigation: resolve Q1–Q3 against the code + the re-architecture M5
      oracle + the manifest schema; record decisions D-1..D-4 final form. No code.
- [ ] **M2** — RED: tests for the re-anchored closure (`media_target_templates`
      self-consistency + pins; the `:1228`/`:1251`/`:1265` re-anchor) and gates (a)/(c)
      data-driven enrollment/membership. Confirm they fail against the current gates.
- [ ] **M3** — GREEN: minimal implementation of the closure + (a)/(c) re-anchor; tests
      pass; differential oracle reproduces frozen verdicts on historical inputs.
- [ ] **M4** — RED→GREEN: capture-marker (D-3) + preflight-replicas (D-4) conflicts.
- [ ] **M5** — Regression: full preservation suite ERROR/FAIL line-set subset-diff
      worktree-vs-master is a subset of the recorded baseline (zero regression); README
      baseline/admission contract note.
- [ ] **M6** — Two independent review rounds (fresh adversarial); dispositions; then open
      the MAJOR PR (base master) for separate owner review. Merge only after owner review
      + CI green, per c11.

## Detailed Steps

1. Confirm anchors (read-only): the gate code cited in Context; the re-architecture M3
   constant table; the manifest schema (`workloads`, `image_roster`, lifecycle); the M5
   differential-oracle harness location.
2. Resolve Q1–Q3 (M1); record final D-1..D-4 in the Decisions section.
3. Write RED tests (M2) in the existing test modules
   (`media_abort_test.py`, `oracle_test.py`, compiler/normalize/stage tests) — red-first.
4. Implement the minimal re-anchor (M3); run the targeted tests + the oracle.
5. Implement D-3/D-4 (M4); run the targeted tests.
6. Full regression + subset-diff + README (M5).
7. Review rounds + PR (M6). Commit messages in English; merge commits only.

## Validation

- [ ] Targeted closure/gate tests pass (M2→M3, M4).
- [ ] Differential oracle: re-anchored gates == frozen verdicts on all historical inputs
      (HALT on successor cluster; identical frozen-22 renders; identical fail-closed
      negatives).
- [ ] Full preservation suite: ERROR/FAIL line-set subset-diff vs master is a subset of
      the recorded baseline (zero regression), canonical docker
      (`voice-staging-py312-yaml`, `--network none`).
- [ ] Fail-closed negatives: an undeclared workload, a drifted marker, a replicas
      mismatch, and a tampered pin all still HALT.
- [ ] No node command issued; no preservation file touched; STAGING claim held.

## Progress

- [x] M0 — ExecPlan written from scratch, committed in worktree.
- [ ] M1 — Investigation (Q1–Q3).
- [ ] M2–M6 — as above.

## Decisions

- Route = R1 (c11 owner authorization). Admission-set (c1/c2) and design note `89045a02`
  are superseded and NOT reused.
- D-1: historical closure re-anchored to frozen pins + internal consistency (not live
  `IMAGE_NAMES`, not hardcoded frozen-22 membership). Live baseline correctness belongs to
  the manifest-driven drift-verifier.
- D-2: gates (a)/(c) read the declared workload inventory, not `stage.snapshots`.
- D-3: capture marker defers only for the exact frozen ceremony shape (Path A analogue).
- D-4: preflight replicas are lifecycle data (`ceremony_replicas`), steady still `1`.
- This PR is repo-side only; Stage B and the ceremony remain owner-gated and separate.

## Risks And Follow-Ups

- Risk: re-anchoring could weaken a safety check. Mitigation: differential oracle +
  fail-closed negatives + two review rounds; Q1 explicitly gates the decision.
- Risk: R1 alone does not unblock Step 1 — the missing compiled file still requires
  Stage B (fresh family). R1 is the necessary code prerequisite, not the whole fix.
  Recorded so it is not discovered late.
- Follow-up: after merge + CI green + new owner-approved runbook, owner runs Stage B then
  M11 Step 1; rebuild the ceremony bundle (fixture pins change → new bundle sha +
  Step-3 `--pin`).
- Follow-up: the monitor-branch bare `FileNotFoundError` (c28 §1) should be converted to a
  clean `controller.Blocked` — tracked separately, NOT smuggled into this PR unless review
  requires it.