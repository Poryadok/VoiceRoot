# ExecPlan: STG R1 — re-anchor the frozen retirement-closure / workload-axis gates to data

Status: IMPLEMENTATION IN PROGRESS (c11 authorization). M0–M4 DONE (closure gates a/c/d
re-anchored + GREEN; D-3 capture-marker + D-4 preflight-replicas RED→GREEN). Remaining:
M5 (full preservation-suite subset-diff + README note) + M6 (two adversarial review rounds
+ open MAJOR PR, base master). Stage B / node mutations stay gated by c11 until the PR is
reviewed, merged, CI-green, and a new owner-approved runbook exists.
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

### M1 investigation findings (2026-12-22, code-verified — resolves Q1–Q3)

**Exact Step-1 gate chain (verified against source, not assumed):**
`installer.upgrade_idle_baseline_manifest_v1:616` → `_upgrade_idle_transition:428`
(crash loop `:446`) → `operator_retirement.idle_state:1449` (status not PASS/ROLLED_BACK)
→ `verify_terminal:262` (`'operator_media_abort' in state`) → `verify_media_abort_terminal:1354`.
The checkpoint's `operator_media_abort.schema` selects the branch (`:1356-1364`):
  - `voice-media-target-monitor-reference-v1` (TODAY's state) → **monitor branch**:
    `blocked = media_monitor_failed:1132`, whose pin loop `:1134-1136` reads
    `media_monitor_pins() ⊇ media_restart_pins() ⊇ MEDIA_FAILED_APPLY:909`.
    `MEDIA_FAILED_APPLY:913` pins the LOST `operator-media-target-compiled.json`
    (1076345 B / `aab7efac…`) → bare `FileNotFoundError` (the c28 crash). Even restored,
    `media_target_templates:1228` `set(authority['images'])!=set(IMAGE_NAMES)` is 23-vs-24
    (Oct-15 authority predates gameintegration, added 2026-10-17) → deterministic fail.
    **The monitor branch is unsatisfiable and is abandoned by the planned fix.**
  - `voice-media-target-baseline-reference-v1` (Stage-B re-point target, c28 §4) →
    **baseline branch** (`target_baseline:1360`, `prefix=MEDIA_TARGET_PREFIX`):
    `blocked = media_target_failed:1200`, which reads ONLY `operator-media-target-blocked.json`
    (pin `MEDIA_TARGET_BLOCKED=790a980a…`) + `operator-media-abort-progress.json`
    (pin `MEDIA_TARGET_PROGRESS=96965ef7…`, present per inventory). It does **NOT** read
    `MEDIA_FAILED_APPLY`, so the lost compiled file is not a crash cause here; Stage B
    regenerates the family (incl. a fresh `operator-media-target-compiled.json`, read at
    `:1382` as `pack`, pinned via the receipt `retained_files`). The receipt/`media_abort_snapshot`
    interlocks (`:1363`, `:1371` `snapshot_sha256==MEDIA_ABORT_CHECKPOINT`) resolve against
    the unchanged Oct-15 abort pins. **Q2 RESOLVED: the interlocks resolve; the baseline
    branch is the sound path. R1 assumes no specific Stage-B byte shape, only a
    self-consistent family + intact abort pins.**

**The load-bearing workload-axis collision after Stage B is gate (d) `:1251`/`:1265`, not
`:1228`.** In the baseline branch `media_target_templates` receives `snapshots =
blocked['context']['snapshots']` = the sha-pinned Oct-15 blocked doc → **frozen-22**, while
the fresh Stage-B pack has 24 deployments (gameintegration + p3-principal-jwks enter).
`:1251 name not in snapshots` and `:1265 set(result)!=set(snapshots)` then reject the fresh
family. `:1228` PASSES for the fresh family (authority 24 == IMAGE_NAMES 24) but is still
anachronistic (compares captured authority to a live constant) — re-anchored for correctness,
not for the unblock. Gates (a) `compiler.py:313` and (c) `normalize.py:116-117` (`enrolled`/
membership = `stage.snapshots` = frozen-22) block Stage B's CAPTURE of the 24-deployment
family; the capture marker (`runtime_stage.py:107-108`) and preflight replicas
(`stage_runtime.py:167-168`) block Stage B's capture entry. **This is exactly the c11 scope
"a/c/d plus the capture marker and preflight replicas."**

**Q1 RESOLVED — self-consistency + pins are sufficient; no workload-axis check must stay
anchored to a historical roster.** The roster is already pinned transitively: the blocked doc
(`790a980a`) and abort snapshot (`MEDIA_ABORT_CHECKPOINT`) are sha-pinned historical bytes, so
the frozen-22 roster they carry is immutable regardless of the `:1251`/`:1265` live-membership
check. The safety guarantee of the closure is "the Oct-15 abort reached a genuine, consistent
terminal state," proven by the pins + internal consistency (pack manifests ↔ normalized
inventory `:1247`, `template_hashes` `:1253`, per-container image binding `:1254-1263`,
`used==target['images']` `:1265`, CI-authority format/binding `:1222-1236`). Re-anchoring
`:1251`/`:1265` to the pack's OWN declared inventory (not the frozen-22 snapshots) preserves
every one of those guarantees while admitting a reviewed evolved family. Live-baseline
correctness belongs to the manifest drift-verifier (re-arch M2/M3), which "subsumes
membership" — the historical closure must not re-enforce a present-day roster.

**Q3 RESOLVED — re-anchoring (a)/(c) does not admit unreviewed workloads.** Admission moves
to reviewed data: the fresh family is generated by Stage B from a qualifying CI push run with
a `staging-stack-lock` artifact (`source_authority.capture_source`), and the baseline manifest
is human-reviewed. The re-anchored gates still fail-closed on: any Deployment not in the
declared inventory; any image not matching the CI-bound authority (`:1236` registry/digest
format, `:1260-1263` per-container binding); any inventory/normalized/template_hashes
inconsistency. The differential oracle (below) + preserved fail-closed negatives prove no new
admission on historical inputs. The declared-inventory WIRING (baseline-manifest `workloads`
vs the compiled target's own `template_hashes`/`images` keys) is an M2/M3 implementation
decision for separate review — M1 records the requirement (data-driven, reviewed, fail-closed),
not the wiring.

**M5-oracle impact — NONE (verified).** The re-arch M5 differential oracle (D-M5-2,
`EXECPLAN_stg_baseline_rearchitecture_20261216.md:1180-1184`) drives ONLY the verified PURE
frozen entry points and EXPLICITLY EXCLUDES the `media_*` terminal chains (they need
`private_bytes`/`guard.ROOT`). Its load-bearing membership equivalence uses
`media_abort_templates:1301-1313` (the ORIGINAL-abort branch, literal-22 at `:1312`) — a
DIFFERENT function from `media_target_templates:1217` that R1 re-anchors. R1 does NOT touch
`media_abort_templates`, `drift.verify`, or any oracle-driven entry point, so the oracle's
equivalence claim is unaffected. R1's changed functions (`media_target_templates`,
`compiler.compile`, `normalize.normalize_target`, `runtime_stage.RolloutStage.capture`,
`stage_runtime.preflight`) live in the oracle-excluded zone, retained by their own frozen
tests (`media_abort_test.py`, `media_monitor_recovery_test.py`, `baseline_manifest_route_test.py`,
…) until the M11 archive. **R1 MUST update those frozen tests to the new intended semantics
and PRESERVE every fail-closed negative** (M2/M5); that, plus the untouched oracle, is the
safety envelope.

**Sequencing (honest, recorded so it is not rediscovered late; M6 round-1 Finding 1
amendment):** R1 alone does NOT unblock
Step-1 — against TODAY's monitor-schema checkpoint the closure still dies on the lost file
(monitor branch). The unblock is R1 (code prerequisite) + Stage B (owner ceremony: fresh
24-name authority + fresh family + checkpoint re-point to `baseline-reference-v1`, which
leaves the unsatisfiable monitor branch and the lost file behind). **Finding 1 amendment:**
R1's compiler re-anchor is NECESSARY-BUT-NOT-SUFFICIENT — the Stage-B runner (unchanged by
R1) still builds `images`/`enrolled` exclusively from frozen-22 `stage.snapshots`, so even
after R1 merges, Stage-B `prepare()` still blocks at the compiler declared-inventory check
on the first successor. The full chain is: merge R1 → runner follow-up (successor image pins
+ declared inventory; custody-sensitive, own review, c11-gated) → CI green → new runbook →
owner Stage B → Step-1 closure (baseline branch) passes → Phases 1-7 → STAGING deploy
resume. Stage B's capture is itself gated by R1's D-2/D-3/D-4.

**Out-of-scope defect (kept separate, NOT smuggled in):** the monitor branch's bare
`FileNotFoundError` instead of a clean `controller.Blocked` (c28 §1) is an error-handling
defect, not a workload-axis gate; converting it does not unblock anything (the monitor branch
is abandoned by Stage B). Tracked separately; only folded in if separate review requires it.

### M2 refinement (2026-12-22, code-verified against stage-b-runner.py + the three gates)

**Stage B leaves the blocked doc frozen-22 — confirmed, not assumed.** `stage-b-runner.py:106`
«blocked.json (790a980a) already exists and is left untouched (no retain)»; `:107`
`blocked=r.media_target_failed(base)` re-reads the sha-pinned Oct-15 doc. So
`snapshots = blocked['context']['snapshots']` stays frozen-22 while Stage B renders the
evolved family. `stage.snapshots` (the runner's in-memory roster) is ALSO frozen-22:
`transaction.reconstruct(Kube(),blocked,...)` at `:115` rebuilds it from the blocked doc, and
`:121-123` only re-checks each frozen-22 deployment against live (uid/template/`replicas==0`);
it never adds the replicas=1 successors. This is the single fact the whole re-anchor hangs on.

**Exact gate mechanics + the firing order inside Stage B `prepare()` (all three fire in sequence):**
  - Gate (a) `compiler.py:313` `if name not in enrolled: raise Blocked('rollout_compile_unenrolled_deployment')`.
    `enrolled` is a PARAMETER; the runner passes `list(stage.snapshots)` (`stage-b-runner.py:173`)
    = frozen-22. The compiler walks the CI source (evolved family), so the first successor
    (admin/gameintegration) is not in `enrolled` → Blocked. **Fires first** (`compiler.main` at
    `:209`, before normalize/closure). The compiler site itself is already data-driven (reads the
    `enrolled` arg); the frozen-22 anchor is what the CALLER supplies.
  - Gate (c) `normalize.py:116-117` `if kind=='Deployment' and (name not in stage.snapshots or
    uid!=stage.snapshots[name]['metadata']['uid']): raise Blocked('rollout_target_deployment_unenrolled')`.
    HARD anchor on `stage.snapshots` (frozen-22) + a uid binding to it. Fires in
    `normalize_target` (`stage-b-runner.py:218`). The uid half has no historical value for a
    successor (it did not exist Oct-15), so the re-anchor must drop the historical-uid binding for
    successors and keep it for the frozen-22 rows.
  - Gate (d) `media_target_templates` `:1251` `name not in snapshots`, `:1254` `old={...snapshots[name]...}`,
    `:1265` `len(result)!=len(snapshots) or set(result)!=set(snapshots)`. Fires at `stage-b-runner.py:219`
    (prepare) AND again at closure `operator_retirement.py:1401`. `:1228` (authority vs live
    `IMAGE_NAMES`) PASSES for the evolved 24-service family but is anachronistic.

**The `voice-unlisted` tension — the one real semantic change, isolated for review.** The existing
GREEN negative `test_target_baseline_admits_captured_successor_cohort` (`media_abort_test.py:118-128`)
asserts a Deployment injected into the pack but absent from `snapshots` is rejected as unenrolled.
That is the SAME check R1 must relax to admit successors (also absent from frozen-22 `snapshots`).
Resolution: gate (d) membership moves from frozen-22 `snapshots` to the **rendered target's own
declared inventory** (`pack['manifests']` Deployments / `target['template_hashes']` keys) plus the
existing internal-consistency checks (`:1247` pack↔normalized keys, `:1253` template_hashes,
`:1257`/`:1260-1263` image binding, `:1265` used==target.images, `:1235-1236` CI-authority format).
A successor and an injected `voice-unlisted` are indistinguishable AT gate (d) (neither is in the
frozen roster; gate (d) does not parse `services.yaml`), so the unit-level "unenrolled" negative
becomes obsolete. Defense-in-depth is preserved at a DIFFERENT layer: the pack bytes are pinned by
the receipt `retained_files` (`:1420-1426`) and bound to the source authority (`:1234`
`source_files`↔`target['source_hashes']`, CI artifact + master equivalence), so a post-compile
injection fails the receipt pin, not gate (d). M3 updates that one negative to assert the layer
that now owns it (pack/normalized divergence at `:1247`, image drift at `:1261`) and records the
move for the separate review. No fail-closed path is removed; the unenrolled-injection path moves
from gate (d) to the receipt/source-authority pin.

**`old`-image binding for successors (`:1254`/`:1260`).** A successor absent from `snapshots` has no
historical image to bind a non-service (foreign/retained) container to. Re-anchor: for a Deployment
present in `snapshots`, keep binding non-service images to `snapshots[name]` (preserves the Oct-15
retained-image guarantee for the frozen rows); for a successor absent from `snapshots`, bind to the
pack's OWN manifest template (`original`, already computed at `:1252`) — the CI-compiled, reviewed
bytes are the only available authority for a workload that did not exist Oct-15. The foreign
successor (p3-principal-jwks, `nginx@sha256:`) is covered by the RED test below.

**RED test landed + confirmed.** `media_abort_test.py::test_target_baseline_admits_evolved_family_beyond_frozen_snapshots`
builds the EXACT production collision — frozen-22 `snapshots` (CORE|{web,developer-portal}) +
evolved 25-family pack/normalized (adds admin, gameintegration, p3-principal-jwks) — and asserts the
re-anchored gate admits the family. Confirmed RED at `operator_retirement.py:1251`
(`Blocked: operator_retirement_binding_invalid`) against current code; the other 11 `media_abort_test`
tests stay GREEN. Docker canonical run (`voice-staging-py312-yaml`, `--network none`,
`PYTHONPATH=nats-known-baseline`): `Ran 12 tests ... FAILED (errors=1)` = only the new RED.

**Gate (c) RED landed + confirmed.** `normalize_test.py::test_successor_deployment_beyond_frozen_snapshots_is_normalized`
renders a successor (`voice-gameintegration`, absent from the frozen `stage.snapshots`) and asserts it
normalizes (live uid recorded in `identities`, re-checked at `:127`). Confirmed RED at `normalize.py:117`
(`rollout_target_deployment_unenrolled`); the other 5 normalize tests stay GREEN, including the critical
frozen-row negative `test_uid_reuse_and_unenrolled_deployment_veto_before_dry_run` (a reused uid on a
FROZEN row must still Halt) — that negative is the invariant the M3 conditional-binding fix must preserve.

**Gate (a) RED landed + confirmed + the non-circular anchor identified.**
`compiler_test.py::test_declared_family_compiles_despite_stale_enrolled_roster` compiles an 8-family
`images-only` target where two successors (`voice-admin`, `voice-gameintegration`) are absent from the
stale `enrolled` roster but every container is pinned in `images`. Confirmed RED at `compiler.py:313`
(`rollout_compile_unenrolled_deployment`). **The non-circular declared-inventory anchor is the `images`
parameter, not a name list:** every compiled container must be pinned in `images` (`:316-321`) and
`used_images==images` (`:323`). This preserves the existing fail-closed negatives WITHOUT `:313`'s frozen
membership: `voice-game` (negative at `:32-36`) has a NAME absent from the `images`-derived
declared inventory, so it halts at the declared-inventory check
(`rollout_compile_unenrolled_deployment`) BEFORE the pin loop; the reserved `voice-nats-*`
ConfigMap halts at the reserved-resource check; the extra-pin negative (`:37-40`) halts at
`used_images!=images` (`rollout_compile_image_inventory_changed`). So M3 can re-anchor the
membership test from the frozen `enrolled` to the `images`-derived `declared` inventory
(keeping `enrolled` as a required-but-superseded parameter) without losing any fail-closed
path. The locus was an open review decision (compiler site vs the ceremony runner supplying
the declared `enrolled`/`images`); **M6 round-1 Finding 1 RESOLVES it — disposition (a): the
compiler re-anchor is necessary-but-not-sufficient.** The production Stage-B runner builds
BOTH `images` and `enrolled` exclusively from frozen-22 `stage.snapshots`
(`stage-b-runner.py:115` reconstruct, `:121-123` validate-only, `:164-173` build, `:209`
compile), so on that path `declared` = frozen-22 names and the first successor Deployment
still halts at the declared-inventory check. R1 lands the compiler re-anchor; the residual
Stage-B block + the runner change (successor image pins + declared inventory) are a tracked
follow-up milestone inside Stage-B prep (c11-gated, own review — custody-sensitive). NOT
implemented in R1; the PR description carries the caveat (no bare "unblock" framing).

**compiler_test baseline (recorded for the M5 subset-diff).** At HEAD (before any R1 change) `compiler_test`
in the canonical local docker shows `Ran 7 ... FAILED (errors=3)`: `test_actual_cli_canonical_full_and_app_only`
(both modes) + `test_actual_main_mixed_images_scope_keeps_selected_live_frontend_and_exact_pins`, all
`rollout_compile_source_changed` at `:299`. ROOT CAUSE (verified): `source_plan_test.SOURCE = parents[3]`
= the repo root, i.e. these three read the REAL mounted tree (`/work`), and Docker Desktop's Windows→Linux
file share returns short/inconsistent reads against the `:299` fstat-size stability check. They are
LOCAL-MOUNT ARTIFACTS, green on CI's native Linux checkout (consistent fstat/read); they are NOT a
frozen-verifier logic failure and NOT caused by R1. The R1 gate-(a) RED adds exactly one new ERROR (the
4th) at `:313`. M5's subset-diff must carry these three as part of the recorded baseline.

**M2 COMPLETE.** All three workload-axis REDs landed + confirmed against current code, zero regression:
gate (d) `media_abort_test` at `operator_retirement.py:1251`; gate (c) `normalize_test` at
`normalize.py:117`; gate (a) `compiler_test` at `compiler.py:313`. The capture marker (D-3) and
preflight replicas (D-4) are M4 per the milestone definition (RED→GREEN together there) — an earlier
note mis-bundled them into M2; corrected. Next is M3 (GREEN for the closure + (a)/(c) re-anchor).

**Gate (a)/(c) re-anchor design — the circularity is the crux, recorded for review.** Unlike gate (d),
where the pack's OWN `manifests`/`target['template_hashes']` is a non-circular membership reference
(the closure reads `normalized` vs `pack`, two distinct inputs), gates (a)/(c) sit UPSTREAM in the
Stage-B build:
  - Gate (c) `normalize.py:116-117` iterates the declared `documents` (= `pack['manifests']`, the
    rendered target) and checks each Deployment against `stage.snapshots` (frozen-22) + its uid.
    Re-anchoring "membership" to the declared inventory is CIRCULAR here (the iterated rows ARE the
    pack inventory). Candidate resolution (M3, for review): make the HISTORICAL binding conditional —
    `if kind=='Deployment' and name in stage.snapshots and uid!=stage.snapshots[name]['metadata']['uid']:
    raise Blocked(...)`. Successors (absent from frozen-22 `stage.snapshots`) are then admitted; their
    live uid is still recorded in `identities` (`:115`) and re-checked against the normalized row
    (`:127`), so normalization cannot mutate a successor uid. Frozen rows keep the exact Oct-15
    uid-binding guarantee. Membership enforcement for the evolved family moves to the pack-integrity
    layer (receipt `retained_files` pin + source-authority binding), same layering as gate (d). The
    existing `test_uid_reuse_and_unenrolled_deployment_veto_before_dry_run` (`normalize_test.py:28-31`)
    tests the frozen-row uid path and MUST stay GREEN (a frozen row with a reused uid still Halts).
  - Gate (a) `compiler.py:313` `name not in enrolled` reads the `enrolled` PARAMETER (already
    data-driven at the site); the frozen-22 anchor is what `stage-b-runner.py:173` supplies
    (`list(stage.snapshots)`). Two candidate fixes, a review decision: (i) the runner supplies the
    declared/evolved inventory (a ceremony-runner change — confirm it is inside R1's "compiler
    semantics" scope, since the compiler site itself needs no change); or (ii) the compiler validates
    `enrolled` against the CI source's declared services so a frozen-22 `enrolled` cannot silently
    admit/reject the evolved family. M2 will write the RED test against the compiler site
    (`compiler.main` with an evolved-family source + a frozen-22 `enrolled` → current code raises
    `rollout_compile_unenrolled_deployment`), which is RED under either fix and pins the requirement:
    the evolved family must compile.
  - Net: gate (d) is the clean re-anchor (non-circular). Gates (a)/(c) resolve to "conditional
    historical binding + pack-integrity layer" — a real semantic change that the two M6 review rounds
    must scrutinize, especially the claim that no fail-closed path is lost (only relocated to the
    receipt/source-authority pin).

### M3 GREEN implementation (2026-12-22, code-verified — all REDs green, zero regression)

**Gate (c) — `normalize.py:116` conditional historical uid-binding (DONE).** The membership test
became `if kind=='Deployment' and name in stage.snapshots and uid!=stage.snapshots[name]['metadata']['uid']`.
Successors (absent from frozen-22 `stage.snapshots`) are admitted; their live uid is still recorded
in `identities` (`:115`) and re-checked against the normalized row (`:127`), so normalization cannot
mutate a successor uid. Frozen rows keep the exact Oct-15 uid-binding guarantee. Membership for the
evolved family moves to the pack-integrity layer (receipt `retained_files` pin + source-authority
binding), same layering as gate (d). **Verified:** `normalize_test` `Ran 6 ... OK` — the new
successor RED green, the critical frozen-row negative `test_uid_reuse_and_unenrolled_deployment_veto_before_dry_run`
(a reused uid on a FROZEN row still Halts) green, all other normalize tests green.

**Gate (a) — `compiler.py` images-derived declared inventory (DONE; line refs current after the
M6 comment fix: `declared=` `:324`, declared-inventory raise `:325`, pin loop raise `:331`,
`used_images!=images` `:335`).** The Deployment branch re-anchored from
`name not in enrolled` to `declared={key.split('/')[0] for key in images}; name not in declared`.
The `images` parameter IS the non-circular declared-inventory anchor FOR THIS FUNCTION; its
authenticity is bound DOWNSTREAM (source-authority binding + receipt retained-file pins), not
verified inside `compile_target`. Two distinct fail-closed branches: a deployment whose NAME is
absent from `declared` halts at `:325` via `rollout_compile_unenrolled_deployment`; a DECLARED
deployment whose container key is missing/malformed in `images` halts at `:331` via
`rollout_compile_image_unpinned`; `used_images!=images` halts at `:335`
(`rollout_compile_image_inventory_changed`). `enrolled` remains a REQUIRED contract parameter
(signature `:279`, required-set `:191`, main's call `:245`) but is now superseded — no longer
the membership anchor. **Fail-closed preserved (M6-corrected — the M3 text originally inverted
the halt mechanism, M6 round-1 Finding 2):** voice-game negative halts at `:325`
(`rollout_compile_unenrolled_deployment` — M6 pins this exact code), reserved `voice-nats-*` at
`:309`, extra-pin negative at `:335`. **RESIDUAL LIMITATION (M6 round-1 Finding 1, disposition
(a)):** the production Stage-B runner still supplies frozen-22 `images`/`enrolled`
(`stage-b-runner.py:164-173`), so this re-anchor does NOT by itself unblock the production
Stage-B prepare path — the first successor still halts at `:325` there. The runner change
(successor image pins + declared inventory) is a tracked follow-up milestone (Stage-B prep,
c11-gated, own review); the PR carries the caveat. The follow-up ALSO absorbs two M6 round-2
INFO residues: the dead-but-required `enrolled` parameter (compiler.py:279 — rename/deprecate at
the call site) and the hardcoded `'workloads':22` READY-status literal (stage-b-runner.py:360 —
must become data-derived once the evolved family lands).
**Verified:** `compiler_test` `Ran 8 ... errors=3` at M3; after the M6 round-1 fixes
(`test_declared_deployment_with_unpinned_container_is_rejected` added, the reserved/unenrolled
negative restructured to pin BOTH exact codes) `Ran 9`, still only the 3 pre-existing env-only
errors (see below; volume runs show 0 — a bind-mount-only artifact). New RED
(`test_declared_family_compiles_despite_stale_enrolled_roster`) green, negatives green. Consumers verified: `frontend_createonly_contract_test`
errors are the same pre-existing `rollout_compile_source_changed` at `:299` (BEFORE the `:322` change
— cannot be mine); `gis_lifecycle_contract_test` pre-existing ImportError chain
(`gis_lifecycle_contract_test:20 → gis_existing_update_test:8 → gis_prerequisite_test:15 →
gis_dev_first_install`, module only in `scripts/dev/`, off PYTHONPATH — import-time, unrelated);
`bridge_composition_test` `Ran 48 ... errors=8` all `FileNotFoundError '/fixture/qualified-binaries/kernel'`
(pre-existing fixture issue, none reference compiler.py/unenrolled).

**Gate (d) — `media_target_templates` successor-conditional binding + subset check (DONE).** Three
edits: (1) `:1251` successor rejection removed, only `name==HUB:fail()` remains (HUB is a frozen
retained constant seeded above, never part of the compiled pack); (2) `:1254` conditional `old`
binding — frozen rows bind `snapshots[name]` (Oct-15 retained guarantee), successors bind `original`
(the pack's OWN compiled manifest template, CI-compiled + receipt-pinned); (3) `:1265` membership
`len/set==snapshots` → `if not set(snapshots)<=set(result) or used!=target['images']:fail()`. The
subset check preserves the captured-cohort guarantee (a captured successor omitted from the rendered
target still fails — `successor_missing_from_rendered_target` negative) while admitting the evolved
family (snapshots ⊆ result). **`:1228` deliberately LEFT AS-IS (deferred correctness):**
`set(authority['images'])!=set(IMAGE_NAMES)` passes in the RED fixture and in production
(`source_authority._lock:373` enforces `set(images)==IMAGE_NAMES`), so it is NOT the unblock;
re-anchoring it risks frozen negatives and is recorded for review / the M11 constant-table, not done.
**`voice-unlisted` negative rewritten:** a self-consistent pack with an extra successor is now
admitted at this layer (by design — the RED proves it); the negative now adds `voice-unlisted` to
normalized ONLY (not the pack) and asserts rejection via `:1247` pack/normalized key divergence; the
comment points to receipt retained-file pins (covered by the `retained=name` negatives in
`test_complete_receipt_and_retained_bytes_are_required_for_idle_admission`) as the pack-tampering owner.
**Verified:** `media_abort_test` `Ran 12 ... OK` — RED green, updated voice-unlisted negative green,
all frozen negatives green. `media_reconciliation_test` `Ran 4` (the `verify_media_abort_terminal` →
`media_target_templates:1401` consumer path) green.

**Oracle — M1 "impact NONE" confirmed (DONE).** `baseline-manifest/oracle_test.py` `Ran 16 ... OK`.
It drives `media_abort_templates` (the ORIGINAL-abort branch, literal-22 at `:1312`), a DIFFERENT
function from `media_target_templates` that R1 re-anchors; the modified module still imports cleanly
and the frozen verdicts are reproduced. R1 touches no oracle-driven entry point.

**M3 COMPLETE.** All three workload-axis gates re-anchored; every RED green; every frozen fail-closed
negative green; oracle green. Consumer modules show only pre-existing env-failure classes (source-read
`:299`, import-time module-missing, fixture FileNotFoundError) — none attributable to the re-anchor.
Next is M4 (D-3 capture marker + D-4 preflight replicas, RED→GREEN together).

### M4 GREEN implementation (2026-12-22, code-verified — D-3 + D-4 RED→GREEN)

**D-3 capture marker — `runtime_stage.py` (DONE, commit `03b82f6a26d8`).** `RolloutStage.capture`'s
coarse `rollout_active_marker_required` gate now defers, for the `idle-baseline-manifest-v1` route ONLY
and ONLY for the exact frozen October media-abort marker shape, to the downstream identity/storage
checks. Anchored as module constants `FROZEN_CAPTURE_MARKER_UID` / `FROZEN_CAPTURE_MARKER_DATA` (the
custody point) + a `_frozen_capture_marker()` predicate (uid + full 5-key data dict equality; any drift,
extra key, other operation, or other uid → False → coarse gate kept). `capture()` gains an optional
`route=None` kwarg; the deferral fires only when `route=='idle-baseline-manifest-v1'` AND the marker is
the exact frozen shape. Mirrors the merged Path A installer amendment (`installer._upgrade_idle_transition`
/ `baseline_marker_gate_test.py`, #1273). New `capture_marker_gate_test.py` (10 tests) uses independent
anchor literals and pins: frozen-defers (reaches preflight sentinel), other-operation / field-drift /
extra-key / other-route / non-frozen-capturing negatives, unchanged active-marker path, and anchor
consistency with `operator_retirement.MEDIA_ABORT_OPERATION` + the Path A installer constants.
**WIRING NUANCE (recorded for M6 review — the ExecPlan's original "blocks Stage B's capture entry"
assumption is CORRECTED):** the Stage-B runner (`stage-b-runner.py`) does NOT use `RolloutStage.capture`;
it uses `transaction.reconstruct` (`:115`, no marker gate) + `stage.owned_marker()` (`:119`, which ACCEPTS
the frozen capturing marker — it requires phase in `rollout-capturing/prepared/applying/verified`) +
`nonnats_plan.preflight` (`:220`, the non-NATS object plan, no replicas gate). The installer M11 route
(`--upgrade-idle-baseline-manifest-v1`) goes through `_upgrade_idle_transition` (Path A, already merged).
So **no production caller passes `route` yet** — the D-3 amendment is the forward-looking capture-path
counterpart of the Path A fix: fail-closed and DORMANT until a caller wires the M11 route into `capture()`.
Additionally, `capture()` calls `Staging.preflight()` at `:155`, whose marker-phase check
(`stage_runtime.py:160`, `phase=='active'`) is a SECOND gate the M11 capture route would meet (the frozen
marker is `rollout-capturing`); deferred marker-phase handling inside `preflight` is OUT of R1 scope and
recorded for review (it is not a replicas/lifecycle concern and would need its own route-gated amendment).

**D-4 preflight replicas — `stage_runtime.py:154-195` (DONE, this commit).** `Staging.preflight`'s
hardcoded `replicas!=1` idle guard becomes an optional per-name binding read from
`expected['ceremony_replicas']` (a `{name: int}` mapping). The frozen October media-abort cohort is scaled
to `ceremony_replicas=0`, so the hardcoded guard would refuse the ceremony's own pre-capture state. The
mapping admits EXACTLY the declared deployments at their declared count (equality, not a lower bound —
mirrors `drift._expected_replicas` ceremony phase); every UNDECLARED name keeps the steady guard (1), so the
steady phase and any caller that does not declare the mapping are unchanged. Validated fail-closed BEFORE
any comparison: a non-dict mapping or a negative/bool/non-int count raises `staging_ceremony_replicas_invalid`
(a new additive rejection). The mismatch error code stays `staging_replica_baseline_changed` (the relaxation
changes the expected value, not the rejection path). New tests in `stage_runtime_test.py` (4): mapping admits
the scaled cohort (RED at the hardcoded gate), declared-0 must not admit live 1/2 (equality), undeclared name
at live 0 still rejected (steady guard preserved), invalid mappings rejected. **WIRING:** `stage_runtime.py`
is a frozen installed-code member and cannot import `baseline-manifest` (separate package), so the ceremony
caller resolves the manifest lifecycle and passes the resolved mapping via `expected['ceremony_replicas']`;
`RolloutStage.capture` builds `expected` WITHOUT the key (defaults `{}` → all names want 1 → capture path
unchanged, verified by `actor_root_test`). **BUNDLE-PIN CONSEQUENCE (owner-acknowledged):** this edit changes
the repo `stage_runtime.py` sha256. The October historical pins are DELIBERATELY NOT touched —
`root_main.py:342` (`0a79beea…`, fence-continuation code capture) and `stage-b-runner.py:342`
(`78f5532c…`, node installed-code) are historical records of the frozen October capture and must keep
pointing at the October bytes. **CORRECTED (M6 round-1): the original claim "verified NO test
hashes the LIVE repo `stage_runtime.py` against a historical pin" was WRONG.**
`baseline_manifest_route_test.py::test_repo_tree_bytes_match_fixture` DOES hash the live repo
tree bytes against the fixture pin (drift oracle at `:164`; projection constant
`installer.py:153 BASELINE_MANIFEST_TARGET_PROJECTION`). The D-4 edit changed
`stage_runtime.py` sha (`32dbb3e6…` → `58c9cded…`), so that test FAILS R1-only (master
passes — the fixture pins master's sha). **Disposition (triaged expected divergence, M5):
DEFER the re-pin to M11 ship time** — R1 must NOT touch `installer.py:153` (re-pinning there
belongs to the planned M11 ceremony-bundle rebuild: fixture regeneration + constant re-pin,
recorded in the M11 runbook step). No CI workflow runs this test (targeted module lists
only), so the drift red does not block PR CI-green; the M11 bundle builder's fail-closed
`bundle_member_drift` holds the safety net. **SUPERSEDED (M7, 2026-12-23): BOTH the
deferral AND the CI fact above were WRONG.** `ci-script-tests (staging)` DOES run this test
(`make ci-script-tests-staging` → `nats-rollout-preservation-test` →
`scripts/ci/nats-rollout-preservation_test.sh`; PR #1274 head 715de8ca: Ran 1533,
failures=1 = exactly this drift oracle). Deferring would have left master red after merge
and broken Stage-B qualification (needs a green qualifying push run). The re-pin is IN this
PR (commit 4b62634d); see the M7 section. The other claims stand: `root_main_test.py` uses
fake values (`'new-stage'`) + the pin as the CAPTURED value; `bundle_source_test` builds its
own fixture bundle; `installer.py:172` lists `stage_runtime.py` as a bundle MEMBER (a file
inventory, not a sha pin — content change, not membership change). The new sha is absorbed by
the PLANNED M11 ceremony-bundle rebuild (a fresh capture from the evolved repo code), not by
editing the October pins.
**Verified:** `stage_runtime_test` Ran 16 OK (4 new + 12 existing); `root_main_test` Ran 17 OK (custody pins
unaffected); `actor_root_test` + `capture_marker_gate_test` + `baseline_marker_gate_test` Ran 35 OK (capture
consumers clean). `launcher_test` 8 errors are pre-existing env-failure (`FileNotFoundError
'/work/root-launch.template.sh'`; `Test-Path` → False — the repo-root template is absent in this worktree;
a 4th instance of the fixture-FileNotFoundError baseline class, not attributable to the D-4 edit).

**M4 COMPLETE.** D-3 + D-4 implemented RED→GREEN, fail-closed, route/mapping-gated, with the wiring status
and bundle-pin consequence recorded honestly above. Both are forward-looking amendments to gates the M11
route meets as the ceremony flow evolves; the current M11 blockers remain the M3 closure gates (a)/(c)/(d)
and the merged Path A marker gate. Next is M5 (full preservation-suite subset-diff + README note).

### M5 method + M6 review round 1 (2026-12-22)

**M5 methodology (settled after diagnosing two environment artifacts).**
1. **Docker volume, not bind mount.** The full-source tree-walk (`staging_prerequisites_test.py`
   rglob + `is_file` stat) hangs >420 s on a 9p bind mount — faulthandler-proven, identical code
   path on BOTH branches → environmental. Copying the worktree to a named docker volume and
   running from there (native FS) fixes it; the volume also eliminates the
   `rollout_compile_source_changed` short-read class (0 compiler errors on volume runs).
2. **Clean root-owned `TMPDIR`.** `encrypted_cut.directory()` (`:17-23`) rejects any parent that is
   not root-owned or is group/other-writable; the container `/tmp` is 1777 → ~58 spurious
   `backup_directory_custody_invalid` errors without the fix. CI itself sets
   `TMPDIR="$fixture_home"`/`"$work/runtime"` (`nats-populated-proof.yml:68`,
   `nats-owned-enrollment-proof.yml:166`). Suites run with `TMPDIR=/wtmp` (chmod 700).
   Pre-fix 145 errors → 87 with the fix.
3. **known-7 CI-faithful:** mount ONLY the helper dir as `/work` (`nats-known-baseline.yml:51`).
   R1 61/61 OK, master 57/57 OK — zero failures/errors on both branches
   (`r1_known7b.txt`/`master_known7b.txt`).

**M6 round 1 (fresh adversarial subagent, English, read-only, static).** Nine-area verdicts:
security posture SOUND — no over-relaxation (every removed rejection has a verified compensating
fail-closed check), no gate admits a drifted/unknown workload or image, D-3 constants cross-check
against `installer.py` + `operator_retirement.MEDIA_ABORT_OPERATION`, D-4 validation ordering
correct (the `isinstance(count,bool)`-before-`isinstance(count,int)` check is load-bearing), frozen
fail-closed negatives preserved, oracle-driven path untouched. **The blocker is honesty/completeness,
not security.** Findings + dispositions (all landed this round):
1. **MAJOR — gate-(a) re-anchor is inert on the production Stage-B path; the PR does not deliver
   its headline unblock, and the residual block was recorded nowhere.** Disposition (a): R1 is
   necessary-but-not-sufficient; residual block recorded in the ExecPlan (Sequencing amendment +
   M3 §) + PR description (no bare "unblock" framing); the runner change (successor image pins +
   declared inventory) tracked as a follow-up milestone inside Stage-B prep (c11-gated, own
   review — custody-sensitive); NOT implemented in R1.
2. **MINOR — halt mechanism for an undeclared Deployment mis-documented in three places
   (`compiler.py` comment, `compiler_test.py` comment, README); neither compiler error code was
   pinned by any test.** Disposition fix-now (DONE): comments corrected (undeclared name →
   `rollout_compile_unenrolled_deployment` at the declared-inventory check; declared-but-missing
   container pin → `rollout_compile_image_unpinned` in the pin loop; `images` authenticity bound
   downstream, not verified in `compile_target`); the reserved/unenrolled negative restructured to
   pin BOTH codes via `assertRaisesRegex`; new
   `test_declared_deployment_with_unpinned_container_is_rejected` pins the pin-loop branch.
3. **MINOR — D-3 deferral is incomplete: a wired M11 capture route would still fail at
   `Staging.preflight` (`phase=='active'` vs the frozen `rollout-capturing` marker); the new tests
   stub preflight, masking this.** Disposition defer-to-M11 (a correct fix needs a route-gated
   preflight amendment, explicitly out of R1 scope; DORMANT — no production caller passes
   `route=`); pointer comment added at the `runtime_stage.py` deferral site; README + PR
   description carry the caveat.
4. **MINOR — fail-closed branches of the re-anchored gates lacked regression tests.** Disposition
   fix-now (DONE): successor uid-drift test in `normalize_test.py` (pins
   `rollout_target_normalization_identity_changed` — a successor's live uid is recorded in
   `identities` and re-checked, so normalization cannot launder it); declared>live replicas test in
   `stage_runtime_test.py` (pins the symmetric `!=` — equality, not a bound, in both directions).
5. **NIT — new code `staging_ceremony_replicas_invalid` not registered in `errors.py` CODES.**
   Disposition: registered (one-line union; display correctness via `safe_error`/
   `deployment_report`; the pre-existing `selected_store_security_context_invalid` precedent is
   left unregistered — registry is demonstrably non-exhaustive, no test enforces membership).

**Round-1 fixes verified GREEN:** `compiler_test`+`normalize_test`+`errors_test` Ran 17, errors=3
(only the recorded bind-mount env class; 0 on volume runs); `stage_runtime_test` 17/17 OK (+1 =
new declared>live test). Round 2 (fresh subagent on the updated diff) + PR opening remain.

### M6 review round 2 (2026-12-22, commit `b627c4a9e57e`)

**Round 2 (fresh independent adversarial subagent, English, read-only; re-read full source around
every hunk, traced all callers, byte-compared the frozen-marker constants, re-ran targeted tests +
the M5 oracle: compiler/normalize/media_abort/capture_marker 33/33 OK, stage_runtime_test 17/17 OK,
oracle 16/16 OK).** **VERDICT: ZERO MAJOR, ZERO MINOR — five INFO items; "safe to put in front of
an owner for MAJOR PR review."** Explicitly checked sound: gate-(a) edge cases (empty images,
no-slash key, multi-slash key, frozen-name collision), gate-(c) successor uid UUID-check +
re-check, gate-(d) HUB double-protection + captured-cohort subset + frozen/successor `old`
binding, D-3 route+uid+full-dict gating with all four frozen-marker copies byte-identical
(`runtime_stage.py` / `installer.py` / both test files), error registry complete with no
duplicates/removals, corrected comments accurate, no signature changes, `ceremony_replicas`
absent-default `{}` keeps October flows byte-identical. Findings + dispositions:
1. **INFO — `enrolled` is now a dead parameter (compiler.py:279), kept required by contract.**
   Disposition no-action (deliberate, avoids breaking positional callers; the comment documents
   it); rename/deprecation folds into the runner follow-up, which reworks the call site anyway.
2. **INFO — `rollout_target_deployment_unenrolled` is now a legacy-named uid-mismatch code
   (normalize.py:122-123).** Disposition no-action (behavior correct, frozen-row negative pinned;
   renaming a registered code has custody/rendering cost).
3. **INFO — `ceremony_replicas` mapping keys not validated; unknown/non-string names silently fall
   back to the steady guard (stage_runtime.py:176-180).** Disposition no-action now — fail-SAFE
   not fail-loud (an ignored entry can never relax a cohort name: undeclared ⇒ must be 1);
   loader layer separately validates the mapping; dormant (no caller passes it). Optional
   hardening (reject unknown names) when M11 wiring resolves the mapping from the manifest
   lifecycle.
4. **INFO — README "(differential oracle green)" parenthetical slightly over-attributes evidence
   (the oracle excludes the media_* zone where the re-anchored gates live).** Disposition
   fix-now (DONE): one-line clarification — the untouched M5 oracle remains green AND the frozen
   tests in this package preserve the frozen-22 verdicts for the re-anchored gates.
5. **INFO — stage-b-runner.py:360 hardcodes `'workloads':22` in the READY status (not in the
   diff; unreachable-wrong today).** Disposition defer-with-reason: folds into the recorded
   runner follow-up milestone (the literal becomes a lie once the evolved family lands).

### M7 — fixture re-pin IN this PR (2026-12-23)

**Trigger — corrected CI fact.** CI triage of PR #1274 head `715de8ca` showed
`ci-script-tests (staging)` failing with `Ran 1533, failures=1` — exactly
`baseline_manifest_route_test.test_repo_tree_bytes_match_fixture` (drift oracle, live
`58c9cded…` vs pinned `32dbb3e6…`). The M5-era claim "no CI workflow runs this test" was
WRONG: `make ci-script-tests-staging` → `nats-rollout-preservation-test` (Makefile:568) →
`scripts/ci/nats-rollout-preservation_test.sh` runs the full preservation suite including
the oracle. Deferring the re-pin to M11 would have left master red after merge and broken
Stage-B qualification (needs a green qualifying push run). Decision (autonomous): re-pin IN
this PR — precedent: #1273 updated the fixture installer pin in the same PR. The other two
reds (`owned-enrollment` = `target8 Go image identity mismatch`,
`owned-nats-contract-preservation` = `fixture_capture_binary_too_large`) are exactly the
recorded master-baseline infra classes (c24) — debt-red precedent applies; neither touches
any PR file.

**Re-pin mechanics (computed, not guessed).** Exactly 6 mismatched members — all R1 runtime
files; test files/README are not bundle members; the 3 "missing" members are owner-supplied
node binaries the oracle skips. `_name_hash` (size gate `6e438f3c…`) is names-only →
UNCHANGED. `_projection_hash` includes sha values (installer member excluded) →
`installer.py:153 BASELINE_MANIFEST_TARGET_PROJECTION` re-anchored
`875ff3cb…` → `ee66fd342048d6e0e04f0cbfd2d4ae69c34616d5ae7954358997cd1d1b36fc41`, plus the
independent test literal (`baseline_manifest_route_test.py:34`). Editing installer.py changes
its own sha → fixture installer pin `eb71a8d5…` → `510f3cd8…`. Order applied: 6 fixture
shas → new projection (excl. installer) → `installer.py:153` → new installer sha → fixture
installer pin → test literal. No regeneration script exists (manual edit, same as #1273).

**Member re-pins (pin → live):** stage_runtime.py `32dbb3e6`→`58c9cded`, compiler.py
`15f22104`→`28e96f95`, errors.py `11aad5ac`→`f9f424e7`, normalize.py `9dba1b60`→`1c656874`,
operator_retirement.py `8fb11956`→`20a1cc85`, runtime_stage.py `0f169f0e`→`b9fedfdd`.

**Deliberately untouched:** the 108-member name hash (names-only); the 3 node-binary pins
(re-verified equal to the closed predecessor fixture); the predecessor/cohort fixtures
(`installed_cohort_predecessor/successor_fixture.json`, `full23/gis_cohort_successor_fixture.json`)
and `testdata/expired-recovery-v9..v14-manifest.json` — closed historical sources; the
October historical pins `root_main.py:342` (`0a79beea…`) + `stage-b-runner.py:342`
(`78f5532c…`); the old M11 ExecPlan mention of `875ff3cb…` (history).

**Commit:** `4b62634d9291` (3 files, +9/−9: fixture 7 lines, installer.py:153, test literal),
pushed = PR #1274 head.

**Verification (canonical docker, M5 method, git-archive volumes):**
- Host consistency check: all 108 repo members match live bytes; projection == installer
  constant == test literal; name hash unchanged; binaries == predecessor; fixture installer
  pin == live installer bytes.
- `baseline_manifest_route_test` Ran 10 OK in-container (incl. the CI-failing drift oracle).
- Symmetric subset-diff, identical fixed suite (CI final block: ALL preservation `*_test.py`
  incl. the 3 PG modules + `staging_p3_auxiliary_image_test` + `controller_test
  root_main_test docker_runtime_test stage_runtime_test`), volume `r1base_vol` (715de8ca)
  vs `r1repin_vol` (4b62634d), `TMPDIR=/wtmp`, `--network none`:
  **VERDICT — the ONLY delta is the fixture-drift FAIL flipping to PASS; ZERO regression.**
  BASE `Ran 1536, FAILED (failures=1, errors=84, skipped=13)`; NEW `Ran 1536,
  FAILED (errors=84, skipped=13)` (failures=0). Verdict-line set diff (FAIL:/ERROR: lines,
  sorted-unique): exactly ONE line differs — `<= FAIL: test_repo_tree_bytes_match_fixture`
  (base-only; gone in NEW). ERROR-set comparison: 84 lines each, **0 differences** (the
  identical recorded env baseline — go-missing / synthetic-issuer / qualified-binaries /
  PG-container classes). Blocks 2 (`staging_p3_auxiliary_image_test` 7 OK) + 3
  (`controller/root_main/docker_runtime/stage_runtime` 49 OK): identical, exit 0 both sides.
  BLOCK1_EXIT=1 on both (unittest exits 1 on the 84 env errors — unchanged). The re-pin changed
  nothing except silencing the drift oracle, exactly as intended. (`repin_base_full.txt` /
  `repin_new_full.txt`, 256634 / 254908 bytes.)

## Milestones

- [x] **M0** — This ExecPlan written from scratch (c11) and committed in the worktree;
      TT checkpoint. (Commit `ad1a510`, pushed; TT c30.)
- [x] **M1** — Investigation: resolve Q1–Q3 against the code + the re-architecture M5
      oracle + the manifest schema; record decisions D-1..D-4 final form. No code.
      (Findings above, 2026-12-22; Q1–Q3 resolved, oracle impact NONE.)
- [x] **M2** — RED: tests for the re-anchored closure (`media_target_templates`
      self-consistency + pins; the `:1228`/`:1251`/`:1265` re-anchor) and gates (a)/(c)
      data-driven enrollment/membership. Confirm they fail against the current gates.
      (DONE: gate (d) `media_abort_test::test_target_baseline_admits_evolved_family_beyond_frozen_snapshots`
      RED at `:1251`; gate (c) `normalize_test::test_successor_deployment_beyond_frozen_snapshots_is_normalized`
      RED at `normalize.py:117`; gate (a) `compiler_test::test_declared_family_compiles_despite_stale_enrolled_roster`
      RED at `compiler.py:313`. All confirmed in canonical docker; zero regression — the compiler_test
      baseline carries 3 pre-existing env-only errors, see §M2 refinement.)
- [x] **M3** — GREEN: minimal implementation of the closure + (a)/(c) re-anchor; tests
      pass; differential oracle reproduces frozen verdicts on historical inputs.
      (DONE: gate (c) conditional uid-binding, gate (a) images-derived declared inventory,
      gate (d) successor-conditional `old` binding + captured-cohort subset check. All REDs
      green, all frozen negatives green, oracle 16/16 OK. See §M3.)
- [x] **M4** — RED→GREEN: capture-marker (D-3) + preflight-replicas (D-4) conflicts.
      (DONE: D-3 `runtime_stage.py` frozen-marker deferral on the M11 route, commit `03b82f6a26d8`,
      `capture_marker_gate_test` 10/10 OK; D-4 `stage_runtime.py` `ceremony_replicas` mapping +
      fail-closed validation, `stage_runtime_test` 16/16 OK. Wiring status corrected — the Stage-B
      runner uses reconstruct/owned_marker/nonnats_plan, so both amendments are forward-looking and
      dormant; bundle-pin consequence recorded. See §M4.)
- [x] **M5** — Regression: full preservation suite ERROR/FAIL line-set subset-diff
      worktree-vs-master is a subset of the recorded baseline (zero regression); README
      baseline/admission contract note. DONE: methodology settled (git-archive volumes +
      root-owned `TMPDIR=/wtmp`, §M5 method); known-7 CI-faithful R1 61/61 + master 57/57 OK;
      final subset-diff: R1 Ran 1441 (87 errors + 1 triaged fixture-drift FAIL + 13 skipped)
      vs master Ran 1426 (87 errors, 0 failures); R1-ONLY = exactly the triaged FAIL;
      **ZERO REGRESSION** (`r1_final_full.txt`/`master_vol_full.txt`). README note written +
      M6-corrected.
- [ ] **M6** — Two independent review rounds (fresh adversarial); dispositions; then open
      the MAJOR PR (base master) for separate owner review. Merge only after owner review
      + CI green, per c11. (BOTH ROUNDS DONE — round 1: 5 findings, all dispositioned +
      landed (`b627c4a9e57e`); round 2: ZERO MAJOR/MINOR, 5 INFO — verdict "safe for owner
      MAJOR review", §M6 round 2; README clarification fix-now landed. **PR #1274 OPENED**
      (base master, head `b5651795`): https://github.com/Poryadok/VoiceRoot/pull/1274 —
      awaiting CI + owner review; TT c37; runner follow-up split to
      OPS-STG-STAGE-B-RUNNER-INVENTORY-V1 (related).)
- [x] **M7** — Corrected CI fact + fixture re-pin IN this PR (supersedes the M4/M5
      defer-to-M11 decisions). Commit `4b62634d9291` (6 member shas + projection
      `ee66fd34…` + installer pin `510f3cd8…` + test literal), pushed = PR #1274 head;
      host consistency check + in-container `baseline_manifest_route_test` 10/10 OK;
      symmetric subset-diff verdict in §M7.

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

- [x] Targeted closure/gate tests pass (M2→M3, M4; M6 round-1 fixes green: compiler/normalize/
      errors Ran 17 errors=3 recorded env class only, stage_runtime_test 17/17 OK).
- [x] TWO independent adversarial review rounds complete: round 1 — 5 findings, all
      dispositioned, fixes landed (`b627c4a9e57e`); round 2 — fresh independent subagent on the
      updated diff, ZERO MAJOR/MINOR findings (5 INFO, dispositions recorded in §M6 round 2),
      verdict "safe to put in front of an owner for MAJOR PR review".
- [x] M5 differential oracle STAYS GREEN unchanged (M1 verified: R1 touches no oracle-driven
      entry point; `media_abort_templates`/`drift.verify` untouched; M3: oracle_test 16/16 OK).
      R1's safety envelope is the PRESERVED fail-closed negatives in the frozen `media_*`
      tests it updates (M2/M5).
- [x] Full preservation suite: ERROR/FAIL line-set subset-diff vs master is a subset of
      the recorded baseline (zero regression), canonical docker
      (`voice-staging-py312-yaml`, `--network none`) from a docker volume with
      `TMPDIR=/wtmp`. DONE: R1 Ran 1441 (87 errors + 1 triaged fixture-drift FAIL + 13
      skipped) vs master Ran 1426 (87 errors, 0 failures); R1-ONLY = exactly the triaged
      FAIL; COMMON = 87 identical env baseline; Ran delta +15 = R1's new tests, all green.
      **ZERO REGRESSION** (`r1_final_full.txt` / `master_vol_full.txt`).
- [x] Fail-closed negatives: an undeclared workload (halts at the declared-inventory check,
      code pinned post-M6), a drifted marker (`capture_marker_gate_test` negatives: field-drift /
      extra-key / other-operation / other-route), a replicas mismatch (symmetric `!=` pinned in
      BOTH directions post-M6), and a tampered pin (`media_abort_test` negatives + receipt
      retained-file pins) all still HALT.
- [x] No node command issued; no preservation file touched beyond the R1 scope; STAGING claim
      held (`4fec503c-adba-4fdf-9462-960bf172e54c`).

## Progress

- [x] M0 — ExecPlan written from scratch, committed in worktree (`ad1a510`, pushed; TT c30).
- [x] M1 — Investigation (Q1–Q3 resolved; findings above; M5-oracle impact NONE).
- [x] M2 — DONE: all three workload-axis REDs landed + confirmed in canonical docker,
      zero regression. Gate (d) `media_abort_test` RED at `operator_retirement.py:1251`
      (commit `9062b74`); gate (c) `normalize_test::test_successor_deployment_beyond_frozen_snapshots_is_normalized`
      RED at `normalize.py:117`; gate (a) `compiler_test::test_declared_family_compiles_despite_stale_enrolled_roster`
      RED at `compiler.py:313`. compiler_test baseline recorded (3 pre-existing env-only
      `rollout_compile_source_changed` errors from the mounted real source tree; green on CI).
      Findings in §M2 refinement (Stage-B frozen-22 confirmation, firing order, `voice-unlisted`
      tension + resolution, the non-circular `images` anchor for gate (a)).
- [x] M3 — DONE: all three workload-axis gates re-anchored + GREEN in canonical docker.
      Gate (c) `normalize.py:116` conditional historical uid-binding (`normalize_test` Ran 6 OK,
      frozen-row uid negative preserved); gate (a) images-derived declared inventory
      (`compiler_test` Ran 8 at M3 time, only 3 pre-existing env errors); gate (d)
      `media_target_templates` successor-conditional `old` binding + captured-cohort subset check
      (`media_abort_test` Ran 12 OK, `media_reconciliation_test` green); oracle 16/16 OK.
      `:1228` deferred (not the unblock); `voice-unlisted` negative rewritten to pack/normalized
      divergence. Consumer env-failure classes recorded for M5 subset-diff.
      **M6 amendments:** halt mechanism corrected in the record (Finding 2 — undeclared name →
      `rollout_compile_unenrolled_deployment`, declared-but-unpinned container →
      `rollout_compile_image_unpinned`); residual production Stage-B block recorded (Finding 1 —
      the re-anchor is necessary-but-not-sufficient; runner follow-up tracked). See §M3.
- [x] M4 — DONE: D-3 + D-4 RED→GREEN, fail-closed, route/mapping-gated.
      D-3 `runtime_stage.py` frozen-marker deferral on the `idle-baseline-manifest-v1` route
      (commit `03b82f6a26d8`; `capture_marker_gate_test` 10/10 OK; anchor cross-checked against
      `operator_retirement.MEDIA_ABORT_OPERATION` + the Path A installer constants). D-4
      `stage_runtime.py` `expected['ceremony_replicas']` per-name binding + fail-closed validation
      (`stage_runtime_test` 16/16 OK; `root_main_test` 17/17 OK — custody pins untouched; capture
      consumers `actor_root_test`+marker-gate modules 35/35 OK). Wiring status CORRECTED: the
      Stage-B runner uses reconstruct/owned_marker/nonnats_plan (not `RolloutStage.capture`), so
      both amendments are forward-looking and dormant until a caller wires the M11 route; the
      `stage_runtime.py` sha change is absorbed by the planned M11 bundle rebuild, NOT by editing
      the October historical pins. `launcher_test` 8× FileNotFoundError added to the M5 baseline
      (repo-root template absent; pre-existing env class). Findings in §M4.
- [x] M5 — DONE: methodology settled (git-archive volumes + root-owned `TMPDIR=/wtmp`,
      §M5 method — 9p hang + `/tmp` 1777 custody artifacts diagnosed + fixed; 9p tar copies
      abandoned for git archive after ~74 files/min throughput diagnosis); known-7 CI-faithful
      R1 61/61 + master 57/57 OK; final subset-diff ZERO REGRESSION: R1 Ran 1441 (87 errors
      + 1 triaged fixture-drift FAIL + 13 skipped) vs master Ran 1426 (87 errors, 0
      failures); R1-ONLY = exactly the triaged FAIL; COMMON = 87 identical env baseline;
      Ran delta +15 = R1's new tests (M2 +3, D-3 +10, M6 +2), all green. README contract
      note written + M6-corrected.
- [x] M6 — BOTH ROUNDS DONE: round 1 (5 findings, all dispositioned + landed + GREEN-verified,
      `b627c4a9e57e`; §M6 round 1); round 2 (fresh independent subagent on the updated diff:
      full-source re-read + caller trace + byte-comparison of all four frozen-marker copies +
      targeted tests 33/33 + 17/17 + oracle 16/16 re-run — ZERO MAJOR/MINOR, 5 INFO, verdict
      "safe for owner MAJOR PR review"; §M6 round 2). README oracle-attribution clarification
      fix-now landed. **PR #1274 OPENED** (https://github.com/Poryadok/VoiceRoot/pull/1274,
      head `b5651795`); awaiting CI + owner review per c11.

## Decisions

- Route = R1 (c11 owner authorization). Admission-set (c1/c2) and design note `89045a02`
  are superseded and NOT reused.
- D-1 (refined by M1, IMPLEMENTED by M3): the load-bearing collision is `media_target_templates:1251`/`:1265`
  (fresh 24-pack vs sha-pinned Oct-15 frozen-22 `snapshots`). M3 re-anchored membership to the pack's
  OWN declared inventory + internal consistency: `:1251` successor rejection removed (only HUB kept),
  `:1254` conditional `old` binding (frozen rows → `snapshots[name]`, successors → pack's `original`),
  `:1265` `len/set==snapshots` → captured-cohort subset `set(snapshots)<=set(result)` + `used==target['images']`.
  `:1228` (authority vs live `IMAGE_NAMES`) DEFERRED — it PASSES in the RED fixture and production
  (`source_authority._lock:373` enforces `set(images)==IMAGE_NAMES`), is NOT the unblock, and
  re-anchoring it risks frozen negatives; recorded for review / M11 constant-table. Historical pins
  (`MEDIA_ABORT_CHECKPOINT`, `MEDIA_TARGET_BLOCKED=790a980a`, `MEDIA_TARGET_PROGRESS=96965ef7`, receipt
  fields) stay. Live baseline correctness belongs to the manifest drift-verifier. R1 does NOT touch
  `media_abort_templates:1301` (original-abort branch) → M5 oracle unaffected (16/16 OK). The
  `voice-unlisted` unit negative moved from frozen-22 membership to pack/normalized divergence (`:1247`);
  pack-tampering ownership recorded at the receipt `retained_files` pins.
- D-2 (IMPLEMENTED by M3; line refs + halt mechanism corrected by M6): gate (c)
  `normalize.py:122-123` conditional historical uid-binding —
  `name in stage.snapshots and uid!=snapshots[name].uid` halts; successors admitted, live uid recorded
  in `identities` (`:115`) + re-checked at `:133-134`; frozen-row uid guarantee preserved (negative green). Gate (a)
  images-derived declared inventory `declared={key.split('/')[0] for key in images}` (`compiler.py:324`);
  `enrolled` kept as a required-but-superseded contract param. TWO distinct fail-closed branches: a
  deployment whose NAME is absent from `declared` halts at `:325` via
  `rollout_compile_unenrolled_deployment`; a DECLARED deployment with a missing/malformed container
  pin halts at `:331` via `rollout_compile_image_unpinned`; reserved `voice-nats-*` (`:309`) and
  extra-pin (`:335`) negatives preserved. **Residual (M6 Finding 1):** the production Stage-B runner
  still supplies frozen-22 `images`/`enrolled`, so the re-anchor is necessary-but-not-sufficient
  there; the runner follow-up (successor image pins + declared inventory) is tracked separately.
  Membership enforcement for the evolved family moves to the pack-integrity layer
  (receipt `retained_files` pin + source-authority binding), same layering as gate (d).
- D-3: capture marker `runtime_stage.py:107-108` defers only for the exact frozen ceremony
  shape (Path A analogue), fail-closed on drift.
- D-4: preflight replicas `stage_runtime.py:167-168` are lifecycle data (`ceremony_replicas`),
  steady still `1`. (M6 round-2 INFO recorded: mapping KEYS are not validated — an unknown/
  non-string name simply falls back to the steady guard, which is fail-SAFE not fail-loud: an
  ignored entry can never relax a cohort name; the manifest loader validates the mapping
  separately; dormant — no caller passes it. Optional hardening: reject unknown names when M11
  wiring resolves the mapping from the manifest lifecycle.)
- This PR is repo-side only; Stage B and the ceremony remain owner-gated and separate.
  Unblock = R1 + runner follow-up + Stage B (checkpoint re-point to
  `baseline-reference-v1` leaves the unsatisfiable monitor branch + lost file behind); R1 alone
  does not unblock Step-1, and per M6 Finding 1 Stage B STILL blocks on the first successor even
  after R1 merges (the runner supplies the frozen-22 inventory) — the runner change (successor
  image pins + declared inventory) is a tracked follow-up milestone (Stage-B prep, c11-gated,
  own review).

## Risks And Follow-Ups

- Risk: re-anchoring could weaken a safety check. Mitigation (M1-refined): the M5 oracle is
  NOT the envelope here (R1 touches no oracle-driven function); the envelope is the PRESERVED
  fail-closed negatives in the frozen `media_*` tests R1 updates + the untouched historical
  pins + two adversarial review rounds. Q1/Q3 resolved above gate the decision.
- Risk: R1 alone does not unblock Step 1 — the missing compiled file still requires
  Stage B (fresh family). R1 is the necessary code prerequisite, not the whole fix.
  **And (M6 Finding 1): even after R1 merges, Stage B still blocks on the first successor**
  because the runner supplies the frozen-22 inventory — the runner change (successor image
  pins + declared inventory) is a tracked follow-up inside Stage-B prep (c11-gated, own
  review). Recorded so none of this is discovered late.
- Follow-up: after merge + CI green + new owner-approved runbook, owner runs Stage B then
  M11 Step 1; rebuild the ceremony bundle (fixture pins change → new bundle sha +
  Step-3 `--pin`).
- Follow-up: the monitor-branch bare `FileNotFoundError` (c28 §1) should be converted to a
  clean `controller.Blocked` — tracked separately, NOT smuggled into this PR unless review
  requires it.
- **M5 regression baseline (recorded from M3, for the subset-diff).** Pre-existing env-only failure
  classes in the canonical local docker (`voice-staging-py312-yaml`, `--network none`, mounted
  `D:\Git\Voice-stg-r1-closure:/work`), NONE attributable to R1:
  1. `rollout_compile_source_changed` at `compiler.py:299` — `compiler_test` 3 errors (both canonical
     modes + mixed-images test); same class in `frontend_createonly_contract_test`. Root cause:
     `source_plan_test.SOURCE = parents[3]` = repo root = mounted `/work`; Docker Desktop Windows→Linux
     short-reads vs the `:299` fstat-size stability check. Green on CI native Linux.
  2. `gis_lifecycle_contract_test` ImportError chain — `:20 → gis_existing_update_test:8 →
     gis_prerequisite_test:15 → import gis_dev_first_install` (module only in `scripts/dev/`, off
     PYTHONPATH). Import-time, unrelated to any R1 edit.
  3. `bridge_composition_test` 8× `FileNotFoundError '/fixture/qualified-binaries/kernel'` — missing
     fixture in this docker config; none reference compiler.py/unenrolled.
   4. `launcher_test` 8× `FileNotFoundError '/work/root-launch.template.sh'` (recorded from M4) — the
      repo-root `root-launch.template.sh` is absent in this worktree (`Test-Path` → False); a
      fixture/template-path class like #3, not attributable to the D-3/D-4 edits (which touch only
      `stage_runtime.py` content + its test).
  M5's subset-diff must carry these as the recorded baseline (zero NEW errors/failures = zero regression).
  **Final M5 methodology (supersedes the bind-mount inventory above for the subset-diff):** run
  BOTH branches from docker volumes with `TMPDIR=/wtmp` (chmod 700) — §M5 method records the two
  artifacts this eliminates (9p tree-walk hang, faulthandler-proven both branches; container `/tmp`
  1777 → `encrypted_cut.directory()` custody rejection, ~58 spurious errors). R1 volume full-suite
  (`r1_vol_full2.txt`, pre-M6-fix tree): Ran 1439, FAILED (failures=1, errors=87, skipped=13). The
  sole FAIL is `baseline_manifest_route_test.test_repo_tree_bytes_match_fixture` (fixture drift —
  triaged; re-pin deferred to M11 ship, see M4 § bundle-pin CORRECTED **[SUPERSEDED by M7:
  the re-pin landed IN this PR, commit 4b62634d — the CI fact below was wrong]**). The 87 errors are the env
  baseline: staging_cohort_preservation 23, cohort_authorization 19, public_prepare_source 10,
  source_cache_workflow 8, bridge_composition 8, unittest-loader 5 (4 gis + root_composition_contract),
  realtime_bootstrap_composition 4, staging_prerequisites 3, native_decoder 2, and 1 each:
  staging_cohort_preservation_auth, bundle_source, bootstrap_renewal, realtime_bootstrap_pg,
  actor_permissions. **RESULT (final, `r1_final_full.txt` / `master_vol_full.txt`, both from
  git-archive-built volumes — tracked files only, symmetric across branches; R1 volume =
  HEAD + the 8-file M6 overlay, 11/11 shas host-verified; master volume = 5/5 anchor shas
  incl. the `32dbb3e6…` fixture pin):** R1 Ran 1441, FAILED (failures=1, errors=87,
  skipped=13); master Ran 1426, FAILED (errors=87, skipped=13), failures=0 as predicted
  (the fixture pins master's sha). `subset_diff.py`: R1-ONLY = **exactly 1** = the triaged
  `test_repo_tree_bytes_match_fixture` fixture-drift FAIL (re-pin deferred to M11; not run by
  any CI workflow **[BOTH claims SUPERSEDED by M7 — CI DOES run it and the re-pin is in this
  PR]**); master-ONLY = 0; COMMON = 87 — the identical recorded env baseline. The
  Ran delta +15 is fully accounted for by R1's new tests (M2 RED +3, D-3
  `capture_marker_gate_test` +10, M6 +2), all discovered and green. **VERDICT: ZERO
  REGRESSION — the M5 acceptance criterion (R1-ONLY ⊆ {fixture-drift FAIL}) is met.**