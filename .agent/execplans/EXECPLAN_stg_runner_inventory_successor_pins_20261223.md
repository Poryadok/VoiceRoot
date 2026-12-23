# ExecPlan: STG Runner Inventory — successor image pins + declared inventory in `stage-b-runner.py`

Status: M0 DONE (investigation complete, evidence-based scope decision recorded
below). Next: M1 (TDD RED). This is the post-R1 phase plan, written from
scratch after PR #1274 (R1 closure) MERGED as `2ea60040`. Card:
`OPS-STG-STAGE-B-RUNNER-INVENTORY-V1` (related_to `OPS-STG-SUCCESSOR-ADMISSION-R1-V1`).
Worktree `D:\Git\Voice-stg-runner-inventory`, branch `stg-runner-inventory` from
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

**Scope decision (autonomous, evidence-based):** implement D-1 (successor pins) +
D-2 (workloads) in `stage-b-runner.py` ONLY; defer D-3 (enrolled) with honest
recording. This fully unblocks Stage-B compile and respects "never break the node".

### M1 — TDD RED (failing tests first)

Add tests that reproduce the production collision and the workloads residue:

- **RED-1 (successor collision).** A test that drives the runner input path with
  frozen-22-only `images` against the rendered successor target and asserts the
  compiler halts (`rollout_compile_unenrolled_deployment` /
  `rollout_compile_image_unpinned` / `rollout_compile_image_inventory_changed`).
  Then assert that WITH the D-1 successor pins the compile succeeds.
- **RED-2 (workloads).** A test asserting the READY branch reports the
  data-derived workload count, not the literal `22`.

Run the docker preservation suite; confirm the new tests are RED before any
implementation.

### M2 — GREEN (implementation)

- Implement D-1 (successor pins) and D-2 (workloads) in `stage-b-runner.py`.
- Run the docker suite; confirm M1 tests are GREEN and no existing test regressed.

### M3 — Preservation-suite subset-diff + README note

- Run the full preservation-suite subset-diff using the docker volume method
  (`voice-staging-py312-yaml`, `--network none`, git-archive into named volumes,
  `TMPDIR=/wtmp` chmod 700). Confirm zero regressions against the R1 baseline.
- Add a README note documenting the successor-inventory change.

### M4 — Independent adversarial review (subagent)

- Spawn an independent review subagent (English prompts, read-only) to audit the
  diff for custody safety, fail-closed correctness, and fixture impact. Address
  any MAJOR findings before PR.

### M5 — MAJOR PR + TT bookkeeping

- Open a MAJOR PR (base `master`), merge commits only, no squash.
- TT: claim `OPS-STG-STAGE-B-RUNNER-INVENTORY-V1` (actor `Opencode-Stg-Deploy`,
  `--url http://192.168.0.109:30990` explicit, `rtk proxy` prefix), record
  evidence comments (M0 findings, M1 red, M2 green, M3 subset-diff, M4 review,
  PR link), link the session/plan. Push promptly after commit.

## Verification

- Docker method only for suite runs: image `voice-staging-py312-yaml`,
  `--network none`, git-archive into named volumes (bind mounts cause short-read
  errors + rglob hangs), `TMPDIR=/wtmp` chmod 700. PS 5.1 pitfalls apply
  (`-v` quoting, `python -c` inner quotes, `>` writes UTF-16). `grp` is
  Unix-only → suite runs must be in docker.
- TDD red-first; honest evidence; HALT recorded, never waived.
- c11 gating: Stage-B / node mutations stay gated until this PR is merged,
  CI-green, AND a new owner-approved runbook exists. Repo-side code development
  is NOT blocked by c11.
- BANNED: rerun of frozen `--install --upgrade-idle-installed-cohort-v1`;
  adoption/repair of historical records.

## Residuals (recorded honestly)

- `enrolled` parameter residue (D-3): DEFERRED per M0 evidence — `compiler.py`
  is pinned by both the fixture and installer.py
  `BASELINE_MANIFEST_TARGET_PROJECTION` (`:630`); editing it forces a coordinated
  node-custody re-pin (not minimal, not required for unblock). The runner keeps
  passing `enrolled=list(stage.snapshots)`; the compiler no longer gates on it.
- October historical pins (`root_main.py:342`, `stage-b-runner.py:342`)
  deliberately untouched.
- `voice-admin` is a baseline-manifest successor but NOT a compiler blocker
  (absent from `services.yaml`); no runner change needed for it.
