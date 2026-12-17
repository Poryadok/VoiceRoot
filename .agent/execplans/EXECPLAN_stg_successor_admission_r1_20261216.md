# ExecPlan: STAGING successor admission into the frozen baseline verifier (R1)

> **STATUS 2026-12-16: SUPERSEDED — retained as a fallback reference, not active.**
> The owner rejected the R1 admission-set approach as a stopgap patching the wrong layer
> (it generalizes only the workload axis; `IMAGE_NAMES`/`LEAVES`/16-jobs/contract-digest
> stay hardcoded). Superseded by the declarative baseline-manifest re-architecture in
> `EXECPLAN_stg_baseline_rearchitecture_20261216.md`, built from the adversarial audit
> `AUDIT_stg_rearchitecture_plan_20261216.md`. R1 remains the cheaper (~3-4 day) *immediate*
> unblock option with a known recurring cost, should the owner ever choose speed over ending
> the patch cycle. Do not implement R1 without a new owner decision.

## Purpose

Unblock the data-preserving STAGING deployment. The Stage-B
`VERIFIED_GATED_TARGET_BASELINE` ceremony is structurally halted because the
frozen Oct-15 baseline verifier rejects three successor workloads that
legitimately evolved on the cluster after the freeze: `voice-admin`,
`voice-gameintegration`, `voice-p3-principal-jwks`.

After this work a merged, independently reviewed change lets the ceremony admit
exactly those three successors — each only through an owner-written root-private
provenance record plus full live re-verification — while every data-preservation
invariant (frozen-22 pinning, Hub/PVC custody, consumer contract, completed DB
Jobs, no replay, signed actors, leaf connections) stays byte-strict.

Observable outcome: one green major PR merged to `master`, followed (as a
separate, owner-approved artifact) by the new euid-0 ceremony runbook. The
cluster stays frozen and untouched until then.

## Context

- Docs:
  - `scripts/staging/nats-rollout-preservation/README.md` — successor contract
    source of truth (`VERIFIED_GATED_TARGET_BASELINE` :94-106, reconciled
    successor namespace :132-143, p3-principal-jwks publisher contract
    :269-284, revision-annotation exclusion :125-131).
  - `scripts/staging/stage-b-ceremony/baseline-ceremony-pack-T-20261210.md` —
    HALT verdict, gates (a)-(d), routes R1-R4, prohibitions §6.
  - `docs/DEPLOYMENT.md`, `docs/TESTING.md`, `docs/CONTRIBUTING.md`,
    `.agent/PLANS.md`, `.agent/AGENTS.md`.
  - TTenrec: task comments c10 (verdict) and c11 (owner R1 authorization) on
    `OPS-STG-REVIEWED-BASELINE-SUCCESSOR-V1`; resource `STAGING` observation
    r79 and halted checkpoint r80; this work tracked on
    `OPS-STG-SUCCESSOR-ADMISSION-R1-V1`.
- Code (master `ad0bfd73a8c3`, deploy base T `c8e0c8c89e8ebbdcece01bbba787077c92793e5e`):
  - Gate (a) enrollment: `compiler.py:313`
    `rollout_compile_unenrolled_deployment`; `enrolled` is supplied by the
    runner (`stage-b-runner.py:173`, `list(stage.snapshots)` = frozen-22).
    The only empirically reached failure (prepare2, 2026-12-12).
  - Gate (b) image pins: `compiler.py:316-323`; the runner builds `images`
    only from `stage.snapshots` (39 keys = old_images 41 − 2 HUB keys), so
    successor containers are unpinned.
  - Gate (c) normalize membership: `normalize.py:116-117`
    `rollout_target_deployment_unenrolled` (snapshot membership + UID).
  - Gate (d) verifier: `operator_retirement.py:1217-1267`
    `media_target_templates` — `:1251` snapshot membership, `:1254` `old`
    image map read from snapshots (successors would KeyError), `:1265` set
    equality against the snapshot set. Enforced 3×: runner prepare `:219`,
    runner apply `:351`, verifier `verify_media_abort_terminal :1401`.
    Related: `:1403-1405` expected-setup UID binding via
    `original_snapshots`, `:1414-1416` retained-files set.
  - Partial enabler already in master: commit `60851a173da8` replaced the
    literal `len(result)!=22` with `len(snapshots)` and added the
    `service in authority['images']` foreign-image guard at `:1263`.
    Correction to verdict c10: `operator_retirement.py` is NOT byte-identical
    to T (these two lines differ); the workload-axis conclusion is unchanged.
  - Provenance pattern to generalize: `gis_existing_update.py`
    `load_no_anchor_provenance` (:53-71) and the `load_authority` no-anchor
    branch (:22-33), merged via PR #1267 (`ad0bfd73a8c3`). The owner-written
    GIS record exists on the node
    (`guard.ROOT/'installed'/'gis-no-anchor-provenance.json'`, operation
    `d859e8ed8238`, anchor `bf5418ef…`, root:root:0600) and is inert until a
    ceremony runs.
  - `source_authority.py:31-33` `IMAGE_NAMES` = 24 names: includes `admin` and
    `gameintegration`; excludes `p3-principal-jwks` (nginx foreign image via
    the `:1260-1261` captured-digest fallback and the `:1263` guard). A fresh
    T-CI authority resolves 24/24.
  - `HUB = 'voice-nats-pvc-candidate'` (`stage_runtime.py:21`,
    `renderer_transition.py:9`): the frozen HUB is one of the 22 snapshots;
    NATS leaves are sidecar containers inside service pods (19 leaf roles),
    there is no separate `voice-nats` Deployment.
  - Runner ceremony state: `stage-b-runner.py initial()` (:101-124) pins
    checkpoint `bfa1426b…`, reconstructs the stage from frozen blocked.json
    `790a980a…`, requires the owned rollout marker and frozen-cohort
    replicas==0 (:121-123). `RolloutStage.capture` is NOT used by the runner
    path; the superseded design note's capture sketch must not be resurrected.
- Current state (read-only census 2026-12-15/16): 33 Deployments =
  22 frozen replicas=0 (21 cohort services + `voice-nats-pvc-candidate`/HUB;
  rvs 4817042-4817462, no spec write since October) + 3 successors replicas=1
  (`voice-admin` uid `e84f2e89-22e6-4d49-a665-9753131935d8`,
  `voice-gameintegration` uid `df5a0457-57e1-4727-a710-d80ab4d9b338`,
  `voice-p3-principal-jwks` uid `d71f4f29-bb4c-4ae3-a153-0f87b7df7db7`) +
  8 infra replicas=1 (`voice-redis`, `voice-livekit`,
  `voice-gateway-principal-public`, `voice-clamav`, `voice-federation`,
  `nats-exporter`, `postgres-exporter`, `redis-exporter`). Marker
  `voice-nats-generation` uid `cbafb90c` rv 4817027 with
  `knownRolloutOperation=0e2…`; `active-release.json` absent; checkpoint
  `bfa1426b…` / blocked `790a980a…` intact. STAGING claim held (r80), phase
  deploy, zero mutation.
- Constraints:
  - STG is data-preserving only; never break the node.
  - The assistant never runs sudo; the node's `stage-b-runner.py` stays
    root:root:0600 and is never read/written directly by the assistant;
    patches go through the repo copy and are applied by the owner.
  - No Stage-B/C commands and no node mutation until the PR is merged AND a
    new owner-approved runbook exists (c11).
  - Frozen documents are immutable: checkpoint `bfa1426b…`, blocked
    `790a980a…`, `MEDIA_ABORT_CHECKPOINT` `157ae4eb…`, `MEDIA_FAILED_MONITOR`
    pins (`cf937983…`, `06116fb3…`).
  - TDD per `.agent/workflows/tdd-code-workflow/SKILL.md`; merge commits only
    (no squash/rebase/amend/force-push/hook bypass); two rounds of independent
    review (PR #1267 precedent); owned-enrollment/target8 red is tolerated per
    #1266 precedent with recorded evidence.
  - Subagent briefs in English; user communication in Russian.

## Scope

- In:
  1. New module `scripts/staging/nats-rollout-preservation/successor_admission.py`:
     fixed allowlist `{voice-admin, voice-gameintegration,
     voice-p3-principal-jwks}`; loads the owner-written root-private
     provenance records (the existing GIS record unchanged + two new records
     for admin and p3-principal-jwks); strict schema; fail-closed on missing,
     malformed, or drifted records; full live re-verification per successor
     (Deployment/Service UID, semantic digest, replicas==1, running-image
     consistency); returns the admission set (deployment template, captured
     image map, record digests).
  2. Gate (c) generalization: `normalize.py:116-117` accepts an admitted
     successor Deployment when its live UID matches the admission record.
  3. Gate (d) generalization: `operator_retirement.py` `:1251` membership,
     `:1254` `old` image-map source for successors, `:1265` membership set =
     snapshots ∪ admitted; `verify_media_abort_terminal` expected-setup UID
     binding for successors; retained-files set includes a new admission
     artifact pinning the record digests and re-verification evidence.
  4. Runner wiring (`stage-b-runner.py`): prepare/apply load and verify the
     admission set; `enrolled` = frozen ∪ admitted; `images` map gains the
     successor container pins (authority-pinned for admin/gameintegration,
     captured-digest for the p3-principal-jwks nginx container); terminal
     receipt binds the admission evidence.
  5. Record-generator utility for the two new provenance records (repo code +
     tests); the owner runs it as root under the new runbook.
  6. README contract documentation for successor admission.
  7. Full regression run under the subset-diff protocol.
- Out:
  - `voice-history-audit` / F13 sources; node mutation; Stage-B/C commands;
    STAGING claim release; token rotate/revoke (owner-deferred).
  - The superseded design note (TT attachment `89045a02`) and runbook steps
    2-4 — invalid, do not implement.
  - R2 subset deploy (rejected as unsound, HALT pack §4).
  - Any change to the frozen-22 invariants or frozen documents.
  - The new ceremony runbook (separate follow-up artifact, M7).
  - Federation; Auth-to-Go port.
- Documentation gaps: none new. The successor contract is documented in the
  README; the generalized admission schema is defined by this plan and the
  PR's README section.

## Milestones

- [ ] M0: Owner approves this plan; TT card
  `OPS-STG-SUCCESSOR-ADMISSION-R1-V1` created and claimed; c10 correction
  comment posted (operator_retirement.py two-line diff vs T, commit
  `60851a173da8`; conclusion unchanged).
- [ ] M1: RED tests committed and failing on master for admission, normalize,
  verifier and runner changes; master regression baseline recorded (ERROR/FAIL
  line-set).
- [ ] M2: `successor_admission.py` green — loader, allowlist, live
  re-verification, record generator utility, negative fail-closed tests.
- [ ] M3: Gates (c) and (d) generalized and green; frozen-22-only
  backward-compatibility tests green.
- [ ] M4: Runner prepare/apply/terminal wiring green; enrolled/images/
  admission evidence bound.
- [ ] M5: README admission-contract section; full regression subset-diff
  clean; `ci-gate` green on the PR head.
- [ ] M6: Two rounds of independent review; PR merged with a merge commit;
  main checkout `git fetch origin` + `git merge origin/master`; `graphify
  update . --no-cluster`; TT comment + checkpoint.
- [ ] M7 (follow-up, separate, owner-gated): new owner-approved euid-0
  ceremony runbook; owner writes the two new provenance records as root;
  owner runs the ceremony; token rotate/revoke decision.

## Detailed Steps

1. Confirm anchors read-only: re-read the cited gate code
   (`compiler.py:279-328`, `normalize.py:100-140`,
   `operator_retirement.py:1217-1267` and `:1354-1446`,
   `stage-b-runner.py:101-239`/`:351`/`:415-422`,
   `gis_existing_update.py:12-121`) and confirm the frozen context
   composition (22 snapshot names including `voice-nats-pvc-candidate`) from
   blocked.json `790a980a…`. No cluster access needed.
2. Create the worktree and branch `stg-successor-admission-r1` (treehouse
   convention); copy this plan into the worktree; record the branch in TT.
3. RED first: write the failing tests (see Validation) against master;
   record the failures and the master ERROR/FAIL baseline line-set using the
   docker `python:3.12-slim@sha256:dddfd7e0…` driver with PyYAML==6.0.3.
4. Implement `successor_admission.py` (schema, allowlist, loader, live
   re-verification, generator utility) until its tests are green.
5. Generalize `normalize.py` (add `admission` keyword; membership check) and
   `operator_retirement.py` (`:1251`/`:1254`/`:1265`, verifier expected-UID
   binding, retained admission artifact) until green.
6. Wire `stage-b-runner.py` (prepare/apply/terminal) until green.
7. Update the README with the admission-contract section; update this plan's
   Progress.
8. Run the full preservation regression suite; verify the ERROR/FAIL
   line-set diff worktree-vs-master is a subset of the baseline (zero
   regression). Push, open the PR with the review checklist, run two
   independent review rounds, address findings, merge with a merge commit,
   fetch+merge the main checkout, refresh graphify, post TT comment +
   checkpoint. Then STOP: M7 (runbook + ceremony) is owner-gated; no
   Stage-B/C commands are issued from this work.

## Validation

- [ ] RED→GREEN: the new tests fail on master (recorded) and pass on the
  branch; commands run via the docker python:3.12-slim driver per
  `docs/TESTING.md`.
- [ ] Fail-closed negatives: missing record, malformed schema, UID drift,
  semantic-digest drift, replicas≠1, running-image drift, and a name outside
  the allowlist each raise `Blocked` for every successor.
- [ ] Backward compatibility: the frozen-22-only compile/normalize/verify path
  behaves identically (the `60851a173da8` property is preserved by a
  dedicated test).
- [ ] Invariant tests unchanged and green: Hub/PVC binding, 16 completed DB
  migration Jobs, `no_migration_replay`, 19 signed actor roles, 18 leaf
  connections, 45-consumer contract.
- [ ] Full preservation suite (compiler_test, media_abort_test, normalize_test,
  gis_lifecycle_contract_test, gis_existing_update_test, runtime_stage_test,
  stage_runtime_test and siblings): zero regression proven by ERROR/FAIL
  line-set subset-diff against the recorded master baseline (not counts).
- [ ] `ci-gate` PASS on the PR head; owned-enrollment/target8 red tolerated
  only with recorded evidence per the #1266 precedent.
- [ ] Two rounds of independent review recorded (reviewer, scope, findings),
  as with #1267.
- [ ] Scope check: `git diff master...branch` touches only the files named in
  Scope; no frozen document, no node path, no Stage-B/C command.

## Progress

- [x] R1 authorized by owner (TT c11); verdict c10 posted; fresh observation
  r79; halted checkpoint r80; census evidence captured (read-only).
- [x] Gate code and frozen-context model verified against master (this plan).
- [ ] M0: owner plan review (current).
- [ ] M1-M6: implementation, review, merge.
- [ ] M7: runbook + ceremony (owner-gated, separate).

## Decisions

- R1 authorization and consequences (TT c11): design note superseded; plan
  from scratch; no node commands until merge + new owner-approved runbook;
  the step-1 record stays in place; token decision deferred.
- Option C (owner): three successors admitted WITHOUT a retroactive
  first-install anchor; the 22 core data-bearing workloads stay pinned.
- Admission mechanism: fixed code allowlist of exactly the three successors +
  owner-written root-private provenance records + full live re-verification
  (generalizes the merged M1 GIS decision to all three). Anchor reference =
  digest(record), as with GIS.
- The existing GIS record (`d859e8ed8238`) stays byte-unchanged at its current
  path/schema. The two new records use schema
  `voice-successor-no-anchor-provenance-v1` with the same strict key set at
  new per-service paths; absence keeps the legacy fail-closed behavior.
- `compiler.py:313` is NOT modified: enrollment is supplied by the runner from
  the verified admission set. Enforcement stays in normalize (c) and
  `media_target_templates` (d, enforced 3×) — minimal change surface on the
  frozen verifier.
- Successors never enter `stage.snapshots` (frozen-cohort semantics:
  replicas==0); they live in a separate admission set with a replicas==1
  invariant, preserving `initial()` :121-123 semantics.
- p3-principal-jwks image pin = captured digest bound to its record
  (`IMAGE_NAMES` excludes it; the `:1263` guard and `:1260-1261` fallback
  already exist).
- Regression interpretation: ERROR/FAIL line-set subset-diff worktree-vs-master.
- Merge commits only; no history rewrites.

## Risks And Follow-Ups

- Risk: weakening a safety-critical frozen verifier could permit data loss.
  Mitigations: fail-closed records, strict schema, live re-verification at all
  three enforcement points, invariant tests, RED-first TDD, two independent
  review rounds.
- Risk: successor image substitution between admission and apply — covered by
  re-verification at every gate call (3×). If T's rendered nginx digest for
  p3-principal-jwks differs from the captured live digest, gate (d) fails
  closed; the owner must reconcile before the ceremony (recorded as a
  runbook prerequisite, not a code waiver).
- Risk: admission-set scope creep — the fixed allowlist rejects any other
  name; the admitted set cannot enlarge the frozen cohort or infra.
- Follow-up (M7): new owner-approved runbook before any ceremony; the two new
  records are written by the owner as root; token rotate/revoke remains the
  owner's decision until the new ceremony completes; STAGING claim release
  only after safe operation completion.
- Follow-up: post the c10 correction comment (operator_retirement.py differs
  from T by the two `60851a173da8` lines; the workload-axis verdict stands).