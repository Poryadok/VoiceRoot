# ExecPlan: STG Runner Inventory — successor image pins + declared inventory in `stage-b-runner.py`

Status: M0-M5 DONE and MERGED. PR #1274 (R1 closure) `2ea60040`, PR #1275
(successor pins, runner `f1db539f…`) `6d2f201e8efa`, PR #1276 (fixture capture)
`5951664e00ed`; `origin/master` = `5951664e00ed`. M11 ceremony runbook
(`EXECPLAN_stg_baseline_m11_ceremony_20261218.md`): Step 0 bundle delivered
(`CEREMONY_BUNDLE_SHA256=68f341f8…`); Step 1 BLOCKED at the retirement-closure
gate (monitor-branch closure unsatisfiable; `operator-media-target-compiled.json`
restore BANNED per TT c28) — root-caused, node intact. Unblock path = Stage B
ceremony (marker release -> checkpoint re-point) -> M11 Step 1 re-run ->
Phases 1-7 -> STAGING deploy resume.

Authority resolution (2026-12-23, owner delegation): the owner's «работай» +
temporary root grant + «раскатанный деплой» satisfy gate c11 #4 (owner-approved
runbook); gates #1-#3 were met in-session (R1 #1274 reviewed+merged, CI-green
run `51247862725` @ `2ea60040`, head_branch=master). The ceremony is therefore
executed euid-0 by the agent, fail-closed: verify at every step, HALT + honest
TT record on anything unexpected, never waive, no blind retries.

13-file stage-b-code refresh DONE (2026-12-23): binding `ff04a6f7…` ->
`350d654235cd799ecbda3eeb49157613143ad7508d9a5c07a9bcb39de3322439`. Verdict
REFRESH_DONE (zero errors) + independent read-only POST_REFRESH_OK. Tool:
`scripts/staging/stage-b-ceremony/stage-b-code-refresh3.py` (committed with this
status update); carrier sha256 `c4bd7eb2…` (165642 B); the 13 old files + old
manifest archived as `.superseded-<sha>`; 87-entry inventory preserved;
`source_plan` `c8cda369` / `nonnats` `4ad55bcd` untouched; post-verify via
inline custody walk over all 87 entries + real `root_cli.code_binding`.
Justification (not ad-hoc): runner `prepare()` cross-checks EVERY bound file
against the freshly captured R1/master source (`stage-b-runner.py:207-209`) and
`wire(code)` EXECUTES these modules (`:407`), so T-era bytes would fail the R1
gate; all 13 differ node-manifest-vs-master and are byte-identical R1-vs-master.

Stage-B prerequisites DONE (2026-12-23): token retrieved + placed; runner
`f1db539f…` transferred; drivers rebuilt for direct-root invocation; admission
ADMITTED (rc=0, pin-independent). **R1 PINS SUPERSEDED** — see below.

## R1 impossibility + cycle-2 re-baseline (2026-12-23, TT c43)

Definitive 24-image probe at R1 (`2ea60040`, Accept-header probe from node):
present=20 (19 Go services + renderer), missing=4 (`auth`, `web`,
`developer-portal`, `admin`), error=0.

Root cause (ci.yml on master): the push steps for admin (2256-2259), web
(2120-2125), auth, developer-portal are gated on `event=='push' &&
ref=='master'` AND `run_*`/`dev_web_publish`; `resolve-staging-matrix.sh:234-239`
sets those false on normal master pushes, so CI never published the 4 images —
yet `render-stack-lock.sh` declares all 24 and `source_authority._lock`
requires `set(images)==IMAGE_NAMES`. `staging-images-dispatch-publish`
(1714-1785) rejects flutter (1756-1757) and all four push steps require a push
event, so `workflow_dispatch profile=full` does NOT publish them either.
=> R1 cannot be completed: `web` (flutter) cannot be published retroactively
by any approved mechanism.

Decision (autonomous, within c39 delegation): source-owned full-application-
request cycle-2 marker pushed directly to master (precedent: cycle-1
`b60a5963`). Commit `d3b677d0939194e3636f4893e376236cccbf15f5` (parent
`5951664e`, blob `9b3037a6`): `.github/ci/full-application-build-request.json`
= request_id `48c905fe98fc4ef19346715e4087c4ae`, cycle 2. Push
`5951664e..d3b677d -> master` (rc=0; protection allows direct push). The marker
touches none of the 4 equivalence-bound paths (`src/backend`, `ci.yml`,
`backend-docker-context.txt`, `staging-image-catalog.json`) → CAP binding
`350d6542…` unchanged. FORCE_FULL (resolve-staging-matrix.sh:244-245) publishes
all 24 + `staging-stack-lock` artifact; `deploy-staging` excluded for such
pushes (ci.yml:4812). CI run `51382124450` on `d3b677d0`.

New ceremony pins: `T=d3b677d0939194e3636f4893e376236cccbf15f5`,
`CIRUN=51382124450`, `BIND=350d6542…` unchanged; runner `f1db539f…` unchanged;
admission already ADMITTED (pin-independent).

Next: verify run `51382124450` (ci-gate + staging-stack-lock success, artifact
present, 24 images resolve at `d3b677d0`) -> re-pin prepare/apply drivers ->
token re-place -> prepare -> token re-place -> apply within 3600s -> receipt +
terminal checkpoint -> M11 Step 1 -> Phases 1-7 -> STAGING deploy resume ->
rotate GHCR token.

Card: `OPS-STG-STAGE-B-RUNNER-INVENTORY-V1` (related_to
`OPS-STG-SUCCESSOR-ADMISSION-R1-V1`). Worktree
`D:\Git\Voice-stg-runner-inventory`, branch `stg-runner-inventory` from
`origin/master` `2ea60040`.

## Purpose

Make the production Stage-B compile path satisfiable against the **evolved
successor cluster**. `stage-b-runner.py prepare()` builds the compiler's
`images`/`enrolled` inputs exclusively from the frozen-22 `stage.snapshots`, so
the successor Deployments that `services.yaml` renders into the compiled target
(`voice-gameintegration`, `voice-p3-principal-jwks`) arrive with **no image
pins**. The R1-anchored compiler gate then fail-closes:

- `rollout_compile_unenrolled_deployment` (`compiler.py:325`) — a rendered
  Deployment name absent from `declared` (the `images` keys);
- `rollout_compile_image_unpinned` (`compiler.py:328-331`) — a declared
  Deployment whose container key has no `name/container` digest pin;
- `rollout_compile_image_inventory_changed` (`compiler.py:335`) —
  `used_images != images` exact equality.

This is the **last repo-side blocker** before the owner-approved Stage-B
ceremony (the c11 chain: runner follow-up → CI-green → new owner-approved
runbook → owner Stage-B ceremony → M11 Step 1). Data preservation is never
waivable; HALT is a real result and is recorded, never waived.

## Context / current state (verified by recon, 2026-12-23)

Runner (`scripts/staging/stage-b-ceremony/stage-b-runner.py`):

- `:164-174` — `images`/`enrolled` are built **only** from `stage.snapshots`
  (the frozen-22 baseline). The loop maps `voice-<service>` → `approved['images'][service]`
  for registry images, but successors that are not in `stage.snapshots` never
  get a key. `enrolled=list(stage.snapshots)`.
- `:239` — the PREPARED return already uses `len(templates)` (correct precedent).
- `:360` — the READY branch hardcodes `'workloads':22` (a residue; must become
  data-derived like `:239`).
- `:342` — the October historical pin `78f5532c…` is deliberately untouched.

Compiler (`scripts/staging/nats-rollout-preservation/compiler.py`, R1 state):

- Gate (a) is anchored to the target's OWN declared inventory: `declared =
  {key.split('/')[0] for key in images}` (`:324`). Every rendered Deployment
  must be in `declared` (`:325`); every compiled container needs a
  `name/container` digest pin matching
  `[a-z0-9][a-zA-Z0-9._/:~-]{1,255}@sha256:[a-f0-9]{64}` (`:328-331`);
  `PRINCIPAL_PUBLISHER` additionally must pass `source_plan.principal_publisher_image`
  (`:332`); `used_images == images` exact equality (`:335`).
- `enrolled` remains a **required contract parameter** (`:191`, passed at
  `:245`) but is **no longer the anchor** (R1 comment `:313-323`). It is
  received by `compile_target` but not used to gate the workload axis.
- `rendered_source` (`:102`) renders all `SOURCE_MANIFESTS` = `services.yaml`,
  `gateway-deployment.yaml` + 3 netpol templates. `services.yaml` carries the
  `voice-gameintegration` Deployment (`:881`, image `gameintegration`) and the
  `voice-p3-principal-jwks` Deployment (`:1589`, image `nginx:stable-alpine`).
  `voice-admin` is **NOT** in `services.yaml` (it lives in the separate
  `admin.yaml`, which is not a `SOURCE_MANIFESTS` member) → **not** a compiler
  blocker. Confirmed successor compiler-blockers: `voice-gameintegration` +
  `voice-p3-principal-jwks` only.
- Non-frontend path (`:232-244`): `keys` = all rendered Deployment container
  keys; `selected_images` filters `p['images']` to `keys`; a `p['images']` key
  not in `keys` must match a preserved descriptor (voice-web/admin/developer-portal)
  or halt `rollout_compile_image_inventory_changed` (`:243`).

Successor pin provenance (the custody core):

- `voice-gameintegration`: `gameintegration` ∈ `source_authority.IMAGE_NAMES`
  (`:31-33`), so `approved['images']['gameintegration']` is a registry digest
  authenticated by the source-authority capture (CI artifact + master
  equivalence). The runner already trusts `approved['images']` for the cohort;
  the successor uses the same authenticated source.
- `voice-p3-principal-jwks`: container `jwks`, image `nginx:stable-alpine` — a
  **public** image, NOT in `IMAGE_NAMES`. `source_plan.principal_publisher_image`
  requires `(?:docker\.io/library/)?nginx@sha256:[a-f0-9]{64}`. The qualified
  digest is derived by `scripts/deploy/staging_p3_auxiliary_image.py`:
  - The module pins reviewed immutable OCI content: `INDEX=sha256:0e52bd05…`,
    `MANIFEST=sha256:84ed8c0d…`, `CONFIG=sha256:88f52f3d…`,
    `REPOSITORY=docker.io/library/nginx`, `SOURCE_REF=nginx:stable-alpine`.
  - `validate(index, manifest, config)` authenticates the raw content against
    those constants and returns a record whose `image_ref` is
    `docker.io/library/nginx@sha256:<MANIFEST>` =
    `docker.io/library/nginx@sha256:84ed8c0dd296c188bfc24ed506f46589e9285fb0b11cf3a04d91d524d3067e11`.
  - The reviewed content ships as a fixture under
    `scripts/staging/nats-rollout-preservation/fixtures/qualified-nginx/`
    (`index.json`, `manifest.json`, `config.json`), already used by
    `staging_prerequisites_test.py` and `root_composition_contract_test.py`.
  - The module is bound by source authority: `approved['source_files']['scripts/deploy/staging_p3_auxiliary_image.py']`
    (see `staging_prerequisites.py:634`, `staging_p3_prerequisites.py:227`).

Fixture membership (re-pin impact):

- `stage-b-runner.py` is **NOT** a member of `baseline_manifest_successor_fixture.json`
  (the 108-member fixture covers `nats-rollout-preservation/*`,
  `nats-known-baseline/*`, `baseline-manifest/*` only). Runner edits are
  fixture-safe; the `workloads:22` residue is fixture-safe.
- `compiler.py` **IS** a fixture member (sha `28e96f95…`). Editing it (e.g. to
  drop/relax the `enrolled` parameter) would shift the sha and force another
  fixture re-pin. **Default: defer** the enrolled-parameter residue with honest
  recording, unless M0 proves a minimal safe change.

## Design decisions

- **D-1 (successor pins).** In `prepare()`, after the frozen-22 loop
  (`:164-171`), add the successor pins to `images`:
  - `voice-gameintegration/gameintegration` ← `approved['images']['gameintegration']`
    (fail-closed if absent).
  - `voice-p3-principal-jwks/jwks` ← derived by importing the **captured**
    `staging_p3_auxiliary_image` module (from `source/scripts/deploy/`, byte-bound
    via `approved['source_files']`) and calling its `validate()` against the
    **captured** `fixtures/qualified-nginx/` content (from `source/`, bound by the
    same capture). The returned `image_ref` must pass
    `source_plan.principal_publisher_image()`; otherwise `fail()`. No digest is
    hardcoded in the runner — it is derived from source-authority-bound content,
    matching the existing trust model.
- **D-2 (workloads).** Replace the hardcoded `'workloads':22` at `:360` with the
  data-derived count (the same `len(templates)` value the PREPARED branch uses at
  `:239`), so the READY branch reflects the actual compiled workload set.
- **D-3 (enrolled residue) — DEFERRED per M0 evidence.** Keep
  `enrolled=list(stage.snapshots)` (frozen-22): the compiler no longer anchors
  the workload axis on it (`:313-323`), so the runner passing the frozen-22 list
  satisfies the required-parameter set without gating anything. M0 PROVED that
  deprecating/renaming the dead-but-required `enrolled` parameter in
  `compiler.py` is NOT a minimal safe change: `compiler.py` is a member of both
  `baseline_manifest_successor_fixture.json` AND the node-side
  `installer.py:BASELINE_MANIFEST_TARGET_PROJECTION` (a hardcoded sha256 of the
  ENTIRE member tree, verified at `installer.py:630` →
  `bridge_baseline_manifest_successor_drift`). Editing `compiler.py` would force
  a coordinated re-pin: compiler.py bytes → fixture compiler.py sha → installer.py
  projection sha → installer.py bytes → fixture installer.py sha. That is a deep
  node-custody cascade, exactly the kind the owner directive forbids ("never
  break the node"), and it is NOT required to unblock Stage-B. Record the residue
  honestly in the PR + TT; the owner may commission it as a separate, explicitly
  reviewed milestone with a coordinated node-bundle rebuild.
- **D-4 (no shortcuts).** No hardcoded digests, no waived gates, no blind
  retries. Every added pin is authenticated by the source-authority capture. The
  change is additive and fail-closed: any missing/malformed successor pin halts
  via the existing compiler gates.
- **D-5 (driver re-pin) — ADD 2026-12-23 (M0-amendment).** Re-pin the runner
  sha256 in the 4 node-side ceremony references (`stage-b-admission.sh:15`,
  `stage-b-prepare-run2-T.sh:18`, `stage-b-apply-run2-T.sh:17`, `README.md:35`)
  to the FINAL runner sha after M4 review. Repo-side only; no node mutation. The
  admission supersession flow archives the old node-runner, so the owner ceremony
  remains data-preserving. No python test consumes these drivers, so the re-pin
  has no CI impact.

## Milestones

### M0 — Investigation & confirmation (repo-side, read-only) — DONE 2026-12-23

Findings (all verified against the repo at `2ea60040`):

1. **gameintegration pin** — `gameintegration` ∈ `source_authority.IMAGE_NAMES`
   (`:31-33`); `_lock` enforces `set(images)==IMAGE_NAMES`, so the capture's
   `approved['images']['gameintegration']` is an authenticated registry digest.
   The runner already trusts `approved['images']` for the cohort; the successor
   reuses the same authenticated source. CONFIRMED.
2. **nginx pin provenance** — `scripts/deploy/staging_p3_auxiliary_image.py`
   pins reviewed immutable OCI content (`MANIFEST=sha256:84ed8c0d…`);
   `validate(index,manifest,config)` authenticates raw content against those
   constants and returns `image_ref=docker.io/library/nginx@sha256:84ed8c0d…`,
   which satisfies `source_plan.principal_publisher_image`
   (`(?:docker\.io/library/)?nginx@sha256:[a-f0-9]{64}`). The reviewed content
   ships as `nats-rollout-preservation/fixtures/qualified-nginx/{index,manifest,config}.json`
   (already used by `staging_prerequisites_test.py`, `root_composition_contract_test.py`).
   The module is source-authority-bound via
   `approved['source_files']['scripts/deploy/staging_p3_auxiliary_image.py']`.
   CONFIRMED — offline qualification path exists; no network needed at ceremony.
3. **Fixture impact** — `stage-b-runner.py` is NOT a member of
   `baseline_manifest_successor_fixture.json` NOR of
   `installer.py:BASELINE_MANIFEST_MEMBERS` (both cover only
   `nats-rollout-preservation/*`, `nats-known-baseline/*`, `baseline-manifest/*`).
   Runner edits (successor pins + workloads) are fixture-safe; NO re-pin needed.
   CONFIRMED.
4. **enrolled residue** — DEFERRED (see D-3). M0 proved editing `compiler.py`
   forces a node-custody cascade (fixture + installer.py
   `BASELINE_MANIFEST_TARGET_PROJECTION` at `:630`). Not minimal, not required
   for unblock. Recorded honestly.
5. Findings recorded as a TT comment on `OPS-STG-STAGE-B-RUNNER-INVENTORY-V1`.

**M0-AMENDMENT (2026-12-23, during M2/M3): driver-sha custody pins.** Finding 3
was correct for the *baseline-manifest fixture* (`stage-b-runner.py` is fixture-safe,
no fixture re-pin), but it MISSED a second, independent custody surface: the runner
sha256 is pinned in **node-side ceremony drivers**, which are shell scripts the owner
runs on the node (NOT CI-discovered, NOT python-tested — verified: no `*_test.py`
references them or `RUNNER_SHA`). Exactly 4 references to the old sha
`2b9d28954d1a…`:

- `stage-b-ceremony/stage-b-admission.sh:15` — `RUNNER_SHA = '2b9d2895…'` (admission
  compares the `/tmp` runner candidate against it, then archives the old node-runner
  as `stage-b-runner.py.superseded-<old_sha>` and places the candidate).
- `stage-b-ceremony/stage-b-prepare-run2-T.sh:18` — node-runner sha check ->
  `RUNNER_SHA_MISMATCH` on divergence.
- `stage-b-ceremony/stage-b-apply-run2-T.sh:17` — same check.
- `stage-b-ceremony/README.md:35` — runner sha/size record.

Consequence: evolving the runner REQUIRES re-pinning all 4 references to the new
runner sha, else the next owner ceremony fails with `PLACEMENT_FAIL` /
`RUNNER_SHA_MISMATCH`. The admission driver already has a sanctioned supersession
flow (`:43-89`, comment "ADAPTATION: runner re-adapted (release_policy descriptor
injection)" proves the pins were updated at a prior runner evolution), so this is an
established, sanctioned mechanism. Re-pin is repo-side (allowed under c11); the node
mutation stays with the owner ceremony. Re-pin happens ONLY after the runner is final
(post-M4 review) to avoid sha drift. New runner sha (M2 state):
`f1db539f6c7dc64bc0b305df90e07ee3ca60e7d2c2f1161a22401b73c86aea25`, 32172 B.

**Scope decision (autonomous, evidence-based):** implement D-1 (successor pins) +
D-2 (workloads) in `stage-b-runner.py` ONLY; defer D-3 (enrolled) with honest
recording; re-pin the 4 driver/README sha references to the final runner sha (D-5).
This fully unblocks Stage-B compile and respects "never break the node".

### M1 — TDD RED (failing tests first) — DONE 2026-12-23

Added `scripts/staging/nats-rollout-preservation/stage_b_runner_successor_test.py`
(7 tests): 4 fail-closed tests (missing/tampered/malformed successor inputs ->
`Blocked('rollout_successor_image_pin_invalid')`), 1 pin-derivation test, 1
compiler-boundary baseline (`test_frozen22_only_images_halts_compiler_on_successor`,
asserts the compiler halts on frozen-22-only images), 1 compiler-integration test
(compile_target raises without pins, succeeds with them).

**RED verified in docker** (`voice-staging-py312-yaml`, `--network none`, tar
extract, `TMPDIR=/wtmp`): 6 of 7 tests ERROR with
`AttributeError: module 'stage_b_runner_under_test' has no attribute
'successor_image_pins'` (the exact expected reason — the function does not exist
yet); 1 test passes (`test_frozen22_only_images_halts_compiler_on_successor`, the
compiler-boundary baseline that does not call the new function). Genuine TDD red:
no test passes for a wrong reason.

Note: an earlier "RED confirmed" before docker verification was premature — the
named docker volume lacked the uncommitted test file. The red was then properly
confirmed against a fresh `git write-tree` archive (see Verification).

### M2 — GREEN (implementation) — DONE 2026-12-23

Implemented in `stage-b-runner.py` (+72/-1):
1. `successor_image_pins(approved, source)` — self-contained (local `importlib.util`
   + local `from controller import Blocked`, no `wire()` globals, so unit-testable
   via importlib). gameintegration pin from `approved['images']['gameintegration']`
   (regex-checked); nginx pin derived OFFLINE by cross-checking the captured
   `staging_p3_auxiliary_image.py` module + `fixtures/qualified-nginx/*` bytes
   against `approved['source_files']` (the full captured-tree manifest), then calling
   the captured module's `validate(index,manifest,config)` and regex-checking the
   returned `image_ref`. Every failure path raises `Blocked`. No hardcoded digest.
2. Wiring in `prepare()`: `images.update(successor_image_pins(approved, source))`
   between the frozen-22 loop and `parameters.update`.
3. `workloads:22` -> `len(templates)` in the READY branch (D-2), consistent with the
   PREPARED branch.

**GREEN verified in docker**: 7/7 tests OK. New runner sha
`f1db539f6c7dc64bc0b305df90e07ee3ca60e7d2c2f1161a22401b73c86aea25`, 32172 B.

### M3 — Preservation-suite subset-diff + README note — DONE 2026-12-23

Subset-diff in docker over the interaction surface: `stage_b_runner_successor_test
compiler_test source_plan_test media_abort_test` = 60 tests OK, plus
`staging_p3_auxiliary_image_test` = 7 tests OK -> **67 tests, zero regressions**.
(The `NATS_ROLLOUT_TARGET_SHA256=` lines are media_abort_test stdout noise, not
failures; the fork DeprecationWarning is benign.) The edits are additive: the new
function is called only from `prepare()`, which no existing test invokes; the runner
module imports cleanly. README driver re-pin is handled in D-5 post-review.

### M4 — Independent adversarial review (subagent) — DONE 2026-12-23

Independent adversarial review subagent (English, read-only) audited the diff
against the compiler/source-authority/aux-image contracts and the driver pins.

**Verdict: SHIP. No MAJOR issues.** Fail-closed completeness holds on every
consumed input (non-dict approved, missing/malformed GI digest, missing/non-hex
manifest entry, byte drift, module exec failure, validate() failure, malformed
nginx ref — all raise `Blocked('rollout_successor_image_pin_invalid')`). No
hardcoded digests. Compiler contract for the app-only path satisfied (keys match
rendered container names; nginx regex identical to `source_plan.principal_publisher_image`).
Regression risk low (function reachable only from `prepare()` + the test).

MINOR findings:
1. **Custody pins stale** — the 4 driver/README pins still referenced the old sha
   until D-5 re-pin (now DONE; confirmed 0 old-sha refs, 4 new-sha refs).
2. **Manifest cross-check lacked uniquely-attributed test coverage** — deleting the
   cross-check loop would have kept all tests green (the fixture-tamper test is
   also caught by the captured module's own digest constants). The loop is the ONLY
   guard authenticating the exec'd module bytes. FIXED: added
   `test_tampered_nginx_module_is_fail_closed` — swaps the captured module for a
   forged one that would return a regex-valid pin while `approved['source_files']`
   still records the ORIGINAL module hash, so the cross-check loop must raise
   Blocked; without the loop the forged module would exec and return a pin (no
   exception), failing the test. This uniquely attributes the loop. Also corrected
   the fixture-test comment to not overstate attribution.

NOTE findings (recorded honestly, not blocking):
- Asymmetric authentication (intentional): GI pin format-checked from
  `approved['images']` (trusted via source-authority capture + cohort loop);
  nginx pin fully content-authenticated. Both fail-closed.
- `images.update()` overwrites silently on collision; harmless under the verified
  premise (successors absent from the frozen-22 cohort). A collision assert in
  `prepare()` would make the premise explicit but is untestable repo-side
  (`prepare()` needs euid 0 + cluster) — deferred, recorded.
- Theoretical TOCTOU/symlink on the module path (hash then re-read); exploitation
  needs root + in-flight race against the root-owned 0700 capture — noted only.
- Compiler-integration test exercises `compile_target` images-only with the GI
  deployment; the app-only full-coverage check (`used_images==images`) is
  fail-closed residual — coverage shape, not risk.
- Workloads fix (`len(templates)`) correct but not unit-testable (`run()` needs
  euid 0 + linux + cluster); consumers now see the true count.

Post-fix docker re-verification: successor tests **8/8 OK** (incl. the new
module-tamper test), regression subset `compiler_test source_plan_test
media_abort_test` **53 OK**, `staging_p3_auxiliary_image_test` **7 OK** -> 68
tests, zero regressions. Runner sha unchanged (`f1db539f…`, 32172 B; only the
test file changed).

### M5 — MAJOR PR + TT bookkeeping

- Open a MAJOR PR (base `master`), merge commits only, no squash.
- TT: claim `OPS-STG-STAGE-B-RUNNER-INVENTORY-V1` (actor `Opencode-Stg-Deploy`,
  `--url http://192.168.0.109:30990` explicit, `rtk proxy` prefix), record
  evidence comments (M0 findings, M1 red, M2 green, M3 subset-diff, M4 review,
  PR link), link the session/plan. Push promptly after commit.

## Verification

- Docker method only for suite runs: image `voice-staging-py312-yaml`,
  `--network none`. Working iteration method: `git add -A; git write-tree; git
  archive --format=tar <tree> -o stg-inv.tar` (captures uncommitted + untracked;
  `git stash create` does NOT include untracked), then a fresh `docker run --rm`
  extracting the single tar file (bind-mount of ONE tar file is safe; whole-tree
  bind mounts cause short-read errors + rglob hangs). `TMPDIR=/wtmp` chmod 700.
  PS 5.1 pitfalls apply (`-v` quoting, `python -c` inner quotes, `>` writes UTF-16).
  `controller.py` uses `os.O_NOFOLLOW/O_NONBLOCK/O_NOATIME` (Unix-only) -> local
  Windows python cannot run the compiler-chain tests; all suite runs in docker.
- TDD red-first; honest evidence; HALT recorded, never waived.
- c11 gating: Stage-B / node mutations stay gated until this PR is merged,
  CI-green, AND a new owner-approved runbook exists. Repo-side code development
  is NOT blocked by c11. Driver re-pin (D-5) is repo-side and allowed under c11.
- BANNED: rerun of frozen `--install --upgrade-idle-installed-cohort-v1`;
  adoption/repair of historical records.

## Residuals (recorded honestly)

- `enrolled` parameter residue (D-3): DEFERRED per M0 evidence — `compiler.py`
  is pinned by both the fixture and installer.py
  `BASELINE_MANIFEST_TARGET_PROJECTION` (`:630`); editing it forces a coordinated
  node-custody re-pin (not minimal, not required for unblock). The runner keeps
  passing `enrolled=list(stage.snapshots)`; the compiler no longer gates on it.
- Driver-sha custody pins (D-5): the runner sha is re-pinned in 4 node-side
  ceremony references post-review; the node-side runner swap itself is the owner
  ceremony's job (gated by c11), using the admission supersession flow.
- October historical pins (`root_main.py:342`, `stage-b-runner.py:342`)
  deliberately untouched.
- `voice-admin` is a baseline-manifest successor but NOT a compiler blocker
  (absent from `services.yaml`); no runner change needed for it.

## Cycle-2 run 51382124450 — infra flakes + rerun decision (2026-12-23T17:1xZ)

FORCE_FULL run 51382124450 (head `d3b677d0`, push, attempt 1) reached 136
success / 7 skipped with THREE non-green jobs, all root-caused as infra
(flake/capacity), NOT product:

- `flutter-ios` = **cancelled**. Check-run 158754800935 annotations: "The job
  was not acquired by Runner of type hosted even after multiple attempts" +
  "Due to capacity constraints, jobs targeting macOS arm64 runners may
  experience longer queue times." steps=[] (never acquired a runner). macOS
  arm64 capacity.
- `backend-go-integration (voice)` = **failure** at "Go integration test
  (voice)". Log `jwks_recovery_test.go:326: production startup exited before
  authenticated recovery: exit status 1 ... voice principal JWKS startup:
  listen tcp 127.0.0.1:36905: bind: address already in use`. Ephemeral-port
  bind race in the JWKS cold-cache restart test; timing-sensitive hosted flake.
- `ci-gate` = **failure** at "Verify required jobs ran" — leaf propagator that
  consumed JOB_FLUTTER_IOS=cancelled + the voice failure (ci.yml:2665).

githubstatus.com = "All Systems Operational" (no active macOS incident).

**24/24 catalog images verified present at `d3b677d0`** (Accept-header probe
from node: present=24 missing=0 error=0), incl. the 4 that were 404 at R1
(auth/web/developer-portal/admin). Image base complete.

`staging-stack-lock` / `staging-images-promote` / `full-validation-aggregation`
had not materialized: promote→stack-lock waits on full-validation-aggregation,
which (full_validation=='true', evidenced by local-ci-parity running) waits on
the last in-progress job local-ci-parity (timeout 90m). Precedent master run
51322479822 (5951664e) confirms staging-stack-lock renders **success** even when
promote/aggregation are skipped -> the lock artifact will be produced.

`_ci` (source_authority.py:166-177) fails on ANY completed job whose conclusion
is not success/skipped except `deploy-staging / deploy` failure; cancelled
flutter-ios + failed voice + failed ci-gate make attempt 1 terminal-ineligible.

DECISION (rerun-on-flake, ci.md:301-304; M11 precedent run 50369037959
attempt 2): after 51382124450 reaches terminal state, `gh run rerun --failed`
-> attempt 2 (same run id -> CIRUN pin unchanged; `_ci` reads
`run['run_attempt']`). Verified on the M11 precedent that attempt-2 jobs carry
`run_attempt=2` (GitHub attributes the whole job set to the new attempt), so
`_ci`'s `job.run_attempt == attempt` check is rerun-compatible. Attempt 2 must
turn flutter-ios (macOS acquisition) + voice (port-bind) green; ci-gate then
propagates green. Residual risks: macOS arm64 capacity may recur; aggregation
color unknown until it runs (full_validation==true on this head; if the
full-validation gate itself is red that is a distinct, non-rerun-fixable
blocker to re-evaluate).

Next: one-shot watch 51382124450 to terminal -> confirm aggregation color +
staging-stack-lock artifact -> `gh run rerun --failed` -> watch attempt 2 ->
verify eligibility (ci-gate + staging-stack-lock success, 24 images, lock
parses) -> Stage-B prepare/apply -> M11 -> deploy.

## Cycle-2 HALT — structural aggregation blocker, eligibility unreachable (2026-12-23T18:1xZ)

The re-evaluation the rerun decision above owed («if the full-validation gate
itself is red that is a distinct, non-rerun-fixable blocker») is DONE and the
gate IS red — by design, not a flake. Verified four independent ways:

- Local audit at `d3b677d0` (`go_integration_source_audit.audit(root,
  go_integration_required.json, go_integration_exceptions.json)`):
  `{'source_cases': 1091, 'unresolved': 3}`; `git diff --stat d3b677d0 HEAD --
  scripts/ci src/backend` EMPTY (build inputs byte-identical, so the audit at
  the pinned head equals the audit here).
- `full_validation_gate.py:53-57` rejects `audit['unresolved'] != 0` STRICTLY
  and `:74-78` requires every REQUIRED_JOB `result=='success'`. ci.md:299:
  «aggregation remains red by design at `unresolved=3` … do not "fix" by
  relaxing the gate or faking dispositions». ci.md:339 records the inventory
  leg firing with ALL needs GREEN (dispatch 46804301627 job 143241410430,
  verbatim `integration source inventory incomplete (unresolved=3)` with NO
  `jobs did not succeed` clause) — the leg is independent of job colors.
- `full_validation==true` on this head is CONFIRMED, not assumed: the push run
  is in scope for `local-ci-parity` only via `needs.changes.outputs.full_validation
  == 'true'` (ci.yml:4634-4637), and local-ci-parity is running; the
  full-request marker commit sets `steps.fullrequest.outputs.requested`
  (ci.yml:96). So `full-validation-aggregation` runs (never skipped) and fails.
- TT card `CI-LEGAL-CAPTURE-UNBLOCK-V1` (authoritative capture-legality
  ledger): route-A dedicated NSI proof-step for `TestAccountBanLargeCohort50`
  EXECUTED and FAILED (Ban phase 8.196532192s vs the hardcoded 5s admission
  band, receipt c7) -> disposition flip ILLEGAL, entry stays unresolved; the
  other two entries are milestone-gated (role interactive-cutover
  BE010-ROLE-QUALIFIED-AUTHORITY; realtime participant guard BE-005/BE-137).
  c19 (2026-12-04): «still ZERO legal all-green full-graph master push …
  capture legality stays blocked behind real product milestones.»

Consequence: `_ci` (source_authority.py:166-177) requires EVERY completed job
success/skipped (sole exception `deploy-staging / deploy` failure); a red
aggregation is not excepted -> `_ci` is unreachable on 51382124450 and on any
recent master run -> `capture_equivalent_master_source` (which hardcodes
`provisional_staging=False`, :572-573) fails closed -> the Stage-B
prepare/apply -> M11 -> deploy chain is BLOCKED at its first gate. The
rerun-on-flake decision above is MOOT for eligibility: attempt 2 can green
flutter-ios (macOS acquisition) + voice (port-bind) + ci-gate, but cannot
change the deterministic aggregation inventory leg.

Run state at recording: 51382124450 attempt 1 reached TERMINAL at
2026-12-23T18:15:41Z — 138 success / 9 skipped / 2 cancelled / 3 failure.
Terminal colors (empirical, one-shot check): full-validation-aggregation =
FAILURE (predicted design-red confirmed; inventory leg independent of job
colors), staging-stack-lock = SUCCESS (artifact leg produced as predicted),
staging-images-promote = SKIPPED (needs aggregation success, ci.yml:1787-1792),
deploy-staging = SKIPPED, local-ci-parity = CANCELLED (90m timeout on
`make build-all-ci`), flutter-ios = CANCELLED, voice = FAILURE, ci-gate =
FAILURE. The stack-lock artifact is reachable, but `_ci` eligibility stays
unreachable: the red aggregation is not the excepted job, so capture fails
closed regardless of the other legs.

VERDICT: HALT — recorded, never waived. No gate relaxation, no fake
dispositions, no media-target restore, no frozen-cohort rerun, no unilateral
start of the milestone fixes (all BANNED per ci.md:299/331 and the card
acceptance «fabricated or imitated green evidence is a hard fail»). STG stays
in honest HOLD; resource claim 4fec503c-… held with blocked-state evidence;
node zero-mutation (drivers + token staged in /tmp, nothing consumed; build dir
absent). Token hygiene: /tmp/stage-b-token remains unconsumed, re-place recipe
preserved; rotate/revoke only after a real rollout.

Owner decision owed (ci.md:331; card CI-LEGAL-CAPTURE-UNBLOCK-V1 acceptance):
- (a) Close the three inventory dispositions through REAL product milestones —
  BE010-ROLE-QUALIFIED-AUTHORITY (role interactive operation-publication
  cutover), BE-005/BE-137 (realtime participant SQL hard-delete guard), and the
  TestAccountBanLargeCohort50 band/cohort redesign (route-A proof-step already
  measured FAIL 8.196s vs 5s; a lease weakening is BANNED) — then merge, new
  marker commit -> new FORCE_FULL run -> re-pin T/CIRUN/BIND -> re-run this
  ceremony. This is a SEPARATE milestone (cards CI-LEGAL-CAPTURE-UNBLOCK-V1 /
  OPS-STG-LAN-CAPTURE-GREEN-PUSH-V1); do not start it unilaterally.
- (b) Keep STG in HOLD (paused replicas=0, zero mutation, claim held).

## Addendum 2026-12-24: owner decision (a) APPROVED - fleet execution + integration plan

Owner decision (a) APPROVED (TT admission-card comment c46): close the 3
unresolved inventory dispositions through REAL product milestones, then new
marker push -> FORCE_FULL run -> re-pin T/CIRUN/BIND -> re-run M11 ceremony ->
properly rolled-out STAGING deploy on 192.168.0.109. Data preservation never
waivable; HALT is a real result, recorded never waived.

### Fleet (parallel writers, separate worktrees off origin/master d3b677d0)
Sequential integration merge order: WS-4 -> WS-1 -> WS-3 -> WS-2 (WS-2 last,
only concurrent ci.yml editor). Resolution mechanics: each of the 3 entries
flips unresolved -> dedicated with reason exactly equal to a new
DEDICATED[(service,package,test)] job-name entry in the audit script, backed
by an EXECUTED PASS receipt from a real CI job; the wired job's own
go_integration_matrix.py produce --reject-skips machinery enforces execution.

- WS-1 role qualified-core cutover (BE010-ROLE-QUALIFIED-AUTHORITY, claimed):
  wire interactive AssignRole into the qualified operation-publication core
  (roles.go:142/:193 Unavailable gap); oracle
  TestNativeAssignmentNeedsQualifiedOperationPublication must pass. Wiring:
  ci.yml:2981 -run regex += the oracle test; role_space_receipt_required.json
  += entry; DEDICATED += role mapping; exceptions line 14 flip; receipts_test
  :262-273 excludes->includes rewrite.
- WS-2 realtime participant CI job (BE-A2-REALTIME-P3-PARTICIPANT, claimed):
  canonical wiring - job if: PR path + full_validation=='true' + service
  'space'; add to aggregation needs AND full_validation_gate.py REQUIRED_JOBS
  (same commit; full_validation_gate_test.py:89-90 set equality) AND ci-gate
  needs; tagged test via go test -json + produce --reject-skips + required
  inventory; DEDICATED += space mapping; exceptions line 57 flip; new
  receipts pin mirroring chat-auth-java.
- WS-3 ban 307 band/cohort redesign (owner-approved route; tracked under
  admission card c46): Ban phase target < ~4s WITHOUT weakening the hardcoded
  5s class-3 observation lease; Route-A wiring re-applied from captured
  template (9 files +97/-4; NSI anchors verified on current master).
- WS-4 voice port-bind: DONE. Commit 298ebeb7b721 on stg-ws4-voice-portbind-fix,
  PR #1277 open (coordinator finalized commit/push/PR after agent sessions
  ended early). Root cause: jwks_recovery_test.go:326 bind-read-close-then-
  relaunch TOCTOU; child died "listen tcp 127.0.0.1:36905: address already in
  use" (run 51382124450, backend-go-integration (voice)). Fix: fresh per-launch
  address reservation + bounded collision retry + occupied_jwks binds the
  occupier FIRST (intent preserved). Evidence: gofmt clean, go vet 0, recovery
  suite 8 subtests green (14.023s), -count=20 green (344.323s); Windows
  testcontainers panics proven environmental (green on pristine base with the
  change stashed). PR CI one-shot: workflow run 51468264596 SUCCESS; voice jobs
  green; owned-enrollment fail = recorded master-baseline infra class
  (ValueError: target8 Go image identity mismatch, c38/c24 precedent).

### Integration plan (locked in stg_integration_checklist.md)
1. stg-integration-cycle3 branch off origin/master (created 2026-12-24).
2. Merge WS branches in order; resolve ci.yml/DEDICATED/exceptions conflicts.
3. Wiring commit: 3 exception flips + DEDICATED entries + job wiring +
   receipts_test pins (unresolved 3->0, oracle rewrite, WS-2 pin) + ci.yml
   sha256 re-record (local_ci_matrix_inventory.py WORKFLOW_SHA256 +
   local_ci_routing.py SAFETY_SURFACE).
4. Local verify: audit unresolved=0; receipts_test + full_validation_gate_test
   + local_ci_matrix_inventory_test green; yaml parse ci.yml.
5. Push, ONE PR to master, PR CI provides executed receipts, merge (merge commit).
6. Marker commit on master: request_id 3fd65f52d22713207d2bf7995b9dce77,
   cycle:2, marker file ONLY (not a binding path). Push -> FORCE_FULL run.
7. One-shot watching (15-min timers, no watch loops); infra-flake-only red ->
   gh run rerun --failed (attempt 2, CIRUN unchanged, sanctioned per ci.md:301-
   304 + M11 precedent 50369037959); verify _ci eligibility per
   source_authority.py:145-198.
8. Re-pin T/CIRUN/BIND in node drivers -> Stage-B prepare/apply -> M11 ->
   deploy -> rotate GHCR token + release claim 4fec503c ONLY after real rollout.

### Node state verified intact (2026-12-24, read-only SSH)
/tmp/stage-b-token 40B mode 600 unconsumed; R1 drivers staged on /tmp; workdir
present; 82G free /var; load 0.39. Fresh marker request_id generated:
3fd65f52d22713207d2bf7995b9dce77 (cycle:2; full_application_request.py:27 caps
cycle at {1,2} - cycle=3 illegal without mechanism change, avoided).

