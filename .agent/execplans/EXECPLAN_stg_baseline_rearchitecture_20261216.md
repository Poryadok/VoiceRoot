# ExecPlan: STG verifier re-architecture — declarative baseline manifest (end of the semantic patch cycle)

> Supersedes `EXECPLAN_stg_successor_admission_r1_20261216.md` (R1 admission-set),
> which the owner rejected as a stopgap patching the wrong layer.
> Built from the adversarial audit `.agent/execplans/AUDIT_stg_rearchitecture_plan_20261216.md`
> (verdict CONDITIONAL); every audit fix is folded in below. Status: **awaiting owner approval**.

## Purpose

Replace the frozen Oct-15 cluster-membership verifier — which demands a code PR for
every legitimate cluster evolution — with a two-part system:

1. **Baseline manifest (DATA).** A versioned, signed, human-reviewed artifact holding
   every cluster-*instance* fact: workload inventory, per-container image pins, rosters,
   counts, resource identities, consumer-contract digest, migration inventory, evidence
   policy, waivers.
2. **Engine (CODE).** A stable, versioned verifier/kernel holding the *protocol* and
   *proof* machinery that is inherently code: mutation safety (CAS/fence/no-replay/
   journal-before-effect), live authenticated proofs, native JetStream byte-integrity
   algorithms, evidence-custody rules, source-authority CI protocol.

Re-baselining becomes the ceremony: capture live state → generate candidate manifest →
human reviews the diff vs the previous baseline → freeze as the new baseline authority.

**Honest promise (the contract this plan makes, and the only one it makes):**

- **Instance evolution** — a new service, cohort growth 22→24, an image-digest change, a
  replica change, a removal — is a **manifest revision + human review. No semantic
  verifier patch.** This is the end of the month-long patch cycle for cluster growth.
- **Schema evolution** — a new workload kind, a new constraint type, a new proof type —
  is a **reviewed PR**. This is rare, genuine, and must be stated as the new norm, not
  hidden.
- **Contract / PVC changes** still require their **existing root ceremonies**
  (ACL/enrollment, storage re-baseline). A manifest revision does NOT replace them.

This is a bounded improvement: "no more *semantic* patch cycles for cluster growth,"
**not** "zero future code changes ever." The engine half stays bespoke no matter what;
that is the safety, not over-engineering.

**Cost honesty:** this defers the STG unblock by ~1.5–2.5 weeks versus R1's ~3–4 days.
R1 would unblock now at a known *recurring* cost; this ends the recurring cost. The owner
chose the latter.

## Context

- Docs / sources of truth:
  - `scripts/staging/nats-rollout-preservation/README.md` — successor contract (:269-284),
    preservation invariants (:20-37, :209-224), revision-annotation canonicalization
    (:125-131), ACL/enrollment ceremonies (:373-431, :529-537), storage re-baseline
    (:185-201), node code-custody transitions (:443-488, :601-724).
  - `scripts/staging/stage-b-ceremony/baseline-ceremony-pack-T-20261210.md` — HALT verdict,
    gates (a)-(d), routes, prohibitions §6.
  - `.agent/PLANS.md`, `.agent/AGENTS.md`, `docs/DEPLOYMENT.md`, `docs/TESTING.md`,
    `docs/CONTRIBUTING.md`.
  - Audit: `.agent/execplans/AUDIT_stg_rearchitecture_plan_20261216.md`.
  - TTenrec: owner R1 authorization c11; verdict c10 + correction c12 on
    `OPS-STG-REVIEWED-BASELINE-SUCCESSOR-V1`; work tracked on
    `OPS-STG-SUCCESSOR-ADMISSION-R1-V1` (scope to be retitled to re-architecture on approval).
- Code on `master` (all citations re-verified against on-disk source 2026-12-16):
  - **Frozen gates (to be retired from the active path):**
    - (a) enrollment `compiler.py:313`; (b) image pins `compiler.py:316-323`.
    - (c) normalize membership `normalize.py:116-117`.
    - (d) `operator_retirement.py` `media_target_templates:1217-1267` (:1251 membership,
      :1254 `old` map, :1263 guard, :1265 set-equality) + `verify_media_abort_terminal:1354-1446`
      (:1401 third enforcement, :1403-1405 expected-UID binding, :1411-1426 retained files,
      :1436-1445 leaf/actor proofs).
  - **Hardcoded cluster-evolving constants — the EXPANDED archive list (audit gap #1):**
    - Literal `22` in **five** live places: `operator_retirement.py:1089`
      (`media_restart_workloads`), `:1193` (`media_monitor_workloads`), `:1312`
      (`media_abort_templates`), `stage-b-runner.py:360` (READY `'workloads':22`),
      `stage-b-admission.sh:153` (`reconstruct_22`). (`60851a173da8` fixed only :1263/:1265.)
    - `IMAGE_NAMES` 24-name frozenset `source_authority.py:31-33`, enforced
      `operator_retirement.py:1228`; **also generates `_DIAGNOSTIC_PHASES`
      `source_authority.py:39`** (a second, easily-missed dependency).
    - `LEAVES` 18-role tuple `stage_runtime.py:18-20`, enforced `operator_retirement.py:1436-1445`
      (actors = LEAVES + gateway = 19).
    - `migrations.DATABASES` 16-DB tuple `migrations.py:12-13` (`auth` special-cased :32,
      `validate_plan` ≤ len+1 :23) + literal `16` jobs `operator_retirement.py:1294`.
    - `MEDIA_ABORT_ACTIVE` consumer-contract digest `operator_retirement.py:897`, checked
      `:1232,:1295,:1376,:1428,:1433`; the 45-consumer literal lives in README + tests.
    - Hub/PVC custody structure `stage_runtime.py:26-40` (`selected_store_descriptor`).
    - Retained-evidence file set `operator_retirement.py:1411-1426`.
    - Canonicalization rules (revision-annotation exclusion) README:125-131.
    - Namespace constants `guard.NS`, `compiler.py:306`, `normalize.py:44/80/155`
      (`guard.NS` consumption; `:111` is the voice-nats name exclusion, not a
      namespace pin), `stage_runtime.py:23` — **deliberately stay fixed/fail-closed, NOT manifest data.**
  - **Frozen-document pins that stay (immutable historical transition pins, NOT cluster-evolving):**
    `MEDIA_ABORT_OPERATION/CHECKPOINT/COMPATIBILITY/FINISH/JOURNAL` `operator_retirement.py:894-899`,
    checkpoint `bfa1426b…` (`stage-b-runner.py:104`), blocked `790a980a…`, installed-code sha
    `:342`, ACL sha `:344`.
  - **Engine carve-outs that stay code (audit B.1 — inherently not declarative):**
    mutation protocol (`stage_runtime.py:1-5`, `bootstrap_enrollment.py:36-73`,
    `gis_first_install.py:554+`, `nonnats_plan.revalidate:319`); live proofs
    (`operator_retirement.py:1439-1445`, readiness `:1404`); native JetStream byte integrity
    (README:20-37/209-224, `preserved_upload.py`); no-replay invariants (`:1435`, `:1294`);
    evidence-custody rules (`:1411-1426`, `root_main.private_json`); source-authority CI
    protocol (`source_authority.py`).
  - **Runner:** `stage-b-runner.py` `initial():101-124` (checkpoint pin, owned marker,
    frozen-cohort replicas==0), `prepare:173` (enrolled), `:219` (templates), `apply:351`,
    terminal `:415-422`.
  - **GIS provenance — LIVE node input, must coexist (audit D, GIS note):**
    `gis_existing_update.load_no_anchor_provenance:53-71` + `load_authority:22-33`, consumed by
    `staging_prerequisites.load_gis_authority:983-1015`. The owner-written record
    (`operation d859e8ed8238`, root:root:0600) is NOT replaced or removed by the first re-baseline.
- Current state (read-only census 2026-12-15/16): 33 Deployments = 22 frozen replicas==0
  (21 cohort + hub `voice-nats-pvc-candidate`) + 3 successors replicas==1 (`voice-admin`,
  `voice-gameintegration`, `voice-p3-principal-jwks`) + 8 infra replicas==1. StatefulSets:
  `voice-clickhouse`, `voice-minio`, `voice-postgres`. Marker `voice-nats-generation` uid
  `cbafb90c` rv 4817027. **PVC name already drifted within one generation**
  (`d202610040049430b` in `prebuild_disposition.py:40` vs `d20261014a83c5bdb` in HALT pack) —
  S10 is not hypothetical. STG is HALT, zero mutations, claim held (r80).
- Constraints: STG data-preserving only; never break the node; assistant never runs sudo;
  node `stage-b-runner.py` stays root:root:0600 (patches via repo copy, applied by owner);
  no Stage-B/C commands or node mutation until merged PR + new owner-approved runbook;
  frozen documents immutable; TDD per `.agent/workflows/tdd-code-workflow/SKILL.md`; merge
  commits only; two independent review rounds; subagent briefs English, user Russian.

## Scope

**In (repo-side, code PRs):**
1. Baseline-manifest schema v1 (complete, per audit B.2) + strict loader + negative tests.
2. Engine drift-verifier: live cluster vs manifest, fail-closed; per-container images,
   workload `kind`, `class` (cohort/successor/infra/ignored), lifecycle phase.
3. **Expanded archive**: migrate every hardcoded cluster-evolving constant above into the
   manifest, or explicitly declare it a "stable engine" carve-out. Each with a test.
4. **Parameterized invariant tests**: counts 16/45/19/18/22 become manifest-derived test
   inputs, not literals (else the patch cycle moves into the test suite).
5. **Differential-oracle harness (mandatory gate)**: the new verifier must reproduce the
   frozen verdicts on historical inputs (HALT on the current successor cluster; identical
   template/render results on frozen-22 inputs; identical fail-closed negatives).
6. **Waiver mechanism** with the strict anti-sprawl design (below).
7. Re-baseline tooling: capture live → candidate manifest → human-reviewed diff that
   dispositions every delta.
8. Runner migration to the new verifier.
9. README baseline/admission contract section.
10. GIS provenance coexistence statement (record stays; manifest references it as evidence).

**In (owner-gated, separate artifact — NOT a normal PR):**
11. Node-side code-custody transition (sha-pinned bundle install, `--upgrade-idle-*`
    precedent README:443-488) + re-baseline ceremony runbook + first ceremony (baseline
    authority #2) + archive frozen paths LAST + rollback path.

**Out:**
- `voice-history-audit` / F13 sources; node mutation; Stage-B/C commands; STAGING claim
  release; token rotate/revoke (owner-deferred).
- R1 admission-set implementation (superseded). Superseded design note (attachment
  `89045a02`) and runbook steps 2-4 (invalid).
- Namespace as manifest data (deliberately fixed/fail-closed).
- Re-implementation of the engine half (mutation protocol, native integrity, crypto
  proofs, custody rules) — these stay bespoke; only their *inputs* become manifest-driven.
- Federation; Auth-to-Go port.
- The first actual re-baseline ceremony RUN (item 11, owner-gated).

**Documentation gaps:** manifest schema + waiver semantics are defined by this plan and the
PR's README section. No product behavior is invented. A new *database* is an honest
carve-out: it requires editing `migrations.DATABASES` (code) unless DATABASES is moved to
the manifest — recorded here so it is not discovered late.

## Milestones

Build-first, switch-last (audit D). No frozen gate is removed before its replacement is
proven; STG stays HALT throughout.

- [x] **M0** — Owner approved this plan (2026-12-16, "норм, делай"); TT card retitled to
  re-architecture; branch `stg-baseline-rearchitecture` created from master `ad0bfd73a8c3`;
  plan + audit copied into worktree `D:\Git\Voice-stg-baseline-rearch` (docs commit
  `cd28407`, pushed).
- [x] **M1** (2026-12-16) — Freeze-in-place recorded: frozen gates remain installed but
  inert (untouched; no rollout command may run until M10). Manifest schema v1 + strict
  loader landed in new package `scripts/staging/baseline-manifest/`: `loader_test.py`
  (64 tests, red-first, 2 test-review rounds — final APPROVE_WITH_MINOR with all minors
  fixed) + `loader.py` (1 code-review round REQUEST_CHANGES → 3 CRITICAL fail-closed
  escapes fixed → round 2 APPROVE). Green locally (Python 3.12.10 + PyYAML 6.0.3) and in
  canonical docker (`voice-staging-py312-yaml`, `--network none`). Commits `52c4fb7`
  (tests + ExecPlan decisions) + `b70893f` (loader); push pending — workstation DNS
  cannot resolve github.com (TT checkpoint e3 records the state).
- [x] **M2** — Engine drift-verifier RED→GREEN (reads manifest; fail-closed; per-container
  images, kind, class, lifecycle phase). Implementation plan + contract below
  ("M2 implementation plan", D-M2-1..6 recorded); test-author delegation next.
- [x] **M3** — Expanded archive: each roster/count constant (22×5, IMAGE_NAMES, LEAVES,
  DATABASES, 16-jobs, MEDIA_ABORT_ACTIVE, retained-files, `_DIAGNOSTIC_PHASES` derivation)
  moved to manifest or declared engine carve-out; each with a test.
- [x] **M4** — Invariant tests parameterized from the manifest (16/45/19/18/22 no longer literals).
- [x] **M5** — Differential-oracle harness GREEN: new verifier == frozen verdicts on all
  historical inputs. **Named mandatory gate — M6+ cannot merge without it.**
- [x] **M6** — Waiver mechanism (strict design below) + tests. Implementation
  plan + decisions D-M6-1..11 recorded ("M6 implementation plan"); two
  independent APPROVE review rounds done — M6 DONE (see Progress).
- [ ] **M7** — Re-baseline tooling + candidate manifest v1 + human-reviewed diff artifact
  dispositioning every delta (3 successors carrying GIS evidence, 8 infra, 3 StatefulSets,
  marker/PVC identity).
- [x] **M8** — Runner migrated to the new verifier; terminal receipt binds manifest revision.
  Scope split (recorded in the M8 implementation plan, reviewed twice): M8 lands the
  verification module + terminal-receipt builder; the frozen node runner's mechanics
  migrate with M11 (owner-gated node custody transition).
- [x] **M9** — README baseline/admission contract; full regression subset-diff clean;
  `ci-gate` green on PR head.
  Scope split (recorded in the M9 Progress item): M9 lands the README + the local
  regression subset-diff (proven clean, zero regression); the `ci-gate green on PR
  head` portion folds into M10 because the PR does not exist until M10 opens it.
- [x] **M10** — Two independent review rounds; PR(s) merged (merge commit); main checkout
  `git fetch origin` + `git merge origin/master`; `graphify update . --no-cluster`; TT
  comment + checkpoint.
  Evidence (2026-12-17): review round 1 FINDINGS (0 blocker/major, 1 minor + 1 nit) →
  dispositions `078fce0f5ea2`; round 2 **APPROVE** (no new findings, suite 416/416 from
  temp mirror) — both recorded above. PR #1268 merged with a merge commit
  `338f7e3b3b245c560c173d145e60341daf29f9cd` at 2026-12-17T12:57:38Z; ci-gate PASS on
  head `3ed088fc5619` (run 50046235789, 98 pass / 17 skip / 1 fail); the sole red is
  `owned-enrollment` — registered infra class (`ValueError: target8 Go image identity
  mismatch`, docs/todo/ci.md:173, TT CI-OWNED-ENROLLMENT-TARGET8), tolerated per the
  #1266 precedent with recorded evidence (runs 50043666020 + 50046235556). Main checkout
  synced to `338f7e3b3b24` (stale untracked ExecPlan copies moved to a temp backup before
  the merge — the tracked versions landed via the PR); `graphify update . --no-cluster`
  run on the main checkout; TT comment + checkpoint posted on
  `OPS-STG-SUCCESSOR-ADMISSION-R1-V1`.
- [ ] **M11 (owner-gated, separate artifact)** — Node code-custody transition; re-baseline
  ceremony establishes baseline authority #2 (manifest v1, signed, review evidence); frozen
  paths archived LAST; rollback path preserved. **No Stage-B/C command is issued from this work.**
  Runbook DRAFT (2026-12-18): `.agent/execplans/EXECPLAN_stg_baseline_m11_ceremony_20261218.md`
  — awaiting owner approval. Code prerequisites P1 (node-facing ceremony entry; the
  merged package has pure modules only, no CLI entry) and P2 (runner mechanics
  migration, per the M8 scope split above) are NOT done; the ceremony must not
  start until P1–P3 are met.

## Detailed Steps

1. **Anchors (read-only).** Re-confirm the cited gate code and the expanded constant list
   (`compiler.py:279-349`, `normalize.py:100-165`, `operator_retirement.py:894-900/1087-1090/
   1191-1194/1217-1267/1290-1298/1354-1446`, `source_authority.py:31-39`,
   `stage_runtime.py:18-40`, `migrations.py:10-40`, `stage-b-runner.py:101-239/342-422`,
   `gis_existing_update.py:12-121`, `staging_prerequisites.py:983-1015`). No cluster access.
2. **Worktree.** Create branch `stg-baseline-rearchitecture` (treehouse convention); copy
   this plan + the audit in; record the branch in TT.
3. **M1 freeze-in-place + schema.** Write the manifest schema (field list below) as data +
   a strict loader. RED tests first: missing file, malformed schema, unknown field, wrong
   revision lineage, tampered capture digest. Freeze-in-place is a recorded decision, not a
   code delete.
4. **M2 engine.** Implement the drift-verifier against the manifest. RED→GREEN. Model
   lifecycle phase (ceremony vs steady vs scaled) and workload class so infra drift does
   not halt and cohort/successor distinction is preserved.
5. **M3 expanded archive.** For each constant: move the value to the manifest and make the
   verifier read it, OR add it to the engine carve-out list with a comment + test asserting
   it is intentionally stable. Delete the five literal-22 checks with the frozen path.
6. **M4 parameterized tests.** Rewrite invariant assertions to take counts/rosters from the
   manifest (or a fixture derived from it). No literal 16/45/19/18/22 remains in test bodies.
7. **M5 oracle.** Build the harness that feeds historical inputs (current successor cluster,
   frozen-22 snapshots, each fail-closed negative) to BOTH the frozen verifier (reference) and
   the new verifier, and asserts identical verdicts. This encodes the incident-derived
   knowledge (revision-annotation incident, Gateway epoch, `index.db` retention, Bot004
   duplicate-token) so the rewrite cannot silently lose it.
8. **M6 waivers.** Implement the strict design (below). RED→GREEN, including "data constraint
   is not waivable" and "waiver cannot admit a workload" negatives.
9. **M7 re-baseline tooling.** Capture live → candidate manifest v1 → emit a human-reviewed
   diff vs the Oct-15 baseline. The diff must disposition every delta explicitly.
10. **M8 runner.** Migrate `stage-b-runner.py` prepare/apply/terminal to the new verifier;
    bind the terminal receipt to the manifest revision + verifier version.
11. **M9 README + regression.** Document the baseline/admission contract and the honest
    boundary. Run the full preservation suite; verify ERROR/FAIL line-set subset-diff
    worktree-vs-master is a subset of the recorded baseline (zero regression).
12. **M10 review + merge.** Push, open PR(s) with the review checklist, two independent
    review rounds, address findings, merge with merge commits, sync main checkout, refresh
    graphify, post TT comment + checkpoint. Then STOP.
13. **M11 (owner-gated).** Node custody + ceremony runbook is a separate artifact the owner
    drives. This work issues no node command.

## Manifest schema v1 (indicative — the complete shape the audit found missing)

```
schema: voice-staging-baseline-manifest-v1
revision: <int>                 # monotonic
supersedes: <revision|null>     # revision lineage / diff anchor
generated_from:                 # capture provenance (auditable generation)
  captured_at: <rfc3339>
  capture_digest: <sha256>      # digest of the exact capture this was generated from
  source_sha: <git sha>
  verifier_version: <semver|sha>
namespace: voice-staging        # FIXED constant, echoed for readability, NOT editable
marker:
  name: voice-nats-generation   # scheme = engine; values below = data
  uid: <uid>
  data: {knownRolloutOperation, generation, dataPVC}
workloads:                      # one per tracked resource
  - name: <string>
    kind: Deployment|StatefulSet|DaemonSet
    class: cohort|successor|infra|ignored   # decides halt vs track vs ignore
    lifecycle: {ceremony_replicas, steady_replicas}   # phase-aware (0 vs 1 vs N)
    uid: <uid>
    containers: [{name, image, digest}]   # per-container, incl sidecars/initContainers
    pvc: {name, uid, claimName} | null
image_roster: [<names>]         # replaces IMAGE_NAMES(24); drives CI-lock + diagnostic phases
actor_roster: [<roles>]         # replaces LEAVES+gateway (19)
leaf_roster: [<roles>]          # replaces LEAVES (18)
proof_requirements: {<role>: [<proof types>]}
migration:
  databases: [<names>]          # replaces migrations.DATABASES tuple
  jobs: [{name, database, files_hash}]   # replaces literal 16 + inventory
consumer_contract:
  digest: <sha256>              # replaces MEDIA_ABORT_ACTIVE
  streams_subjects_durables: {...}
  additive_rule: <reference>    # new contract ⊇ old
hub:
  name: voice-nats-pvc-candidate
  claim: <claimName>
  pv: <pv>
  security: {fsGroup, fsGroupChangePolicy, runAsUser, runAsGroup, runAsNonRoot}
             # values = data (stage_runtime.py:33-38); structural semantics = engine
evidence_policy:
  retained_files: {<name>: {sha256, bytes}}   # replaces operator_retirement.py:1411-1426 set
                                                # (real frozen shape is name -> {sha256, bytes})
waivers: [{subject, field_path, digest, expiry, signer}]   # strict, see below
review:
  reviewer: <identity>
  evidence: <attachment/record refs>
  gis_provenance_ref: <record digest>   # coexists; NOT replaced
```

## M1 implementation plan (schema v1 + strict loader)

Spec/doc sources read:
- This ExecPlan: "Manifest schema v1" block, waiver design, Validation.
- Audit `AUDIT_stg_rearchitecture_plan_20261216.md` (gaps B.2 schema completeness,
  C waiver design, D cutover) — M1 delivers the schema + loader half.
- Real data shapes verified in code (fixtures must match these, not guesses):
  - marker data: `{phase, knownRolloutOperation, generation, previousGeneration,
    dataPVC}`, all strings (`nats-rollout-preservation_test.sh:22,95,111`);
    manifest carries the curated subset `{knownRolloutOperation, generation, dataPVC}`;
    `phase`/`previousGeneration` are engine-side scheme state, NOT manifest data
    (recorded decision; revisit at M7 capture tooling if needed).
  - retained files real shape: mapping `name -> {sha256, bytes}`
    (`operator_retirement.py:1411-1426`); the plan sketch `{path, sha256, mode}`
    is corrected above.
  - hub custody values: `fsGroup=10000`, `fsGroupChangePolicy='OnRootMismatch'`,
    `runAsUser=10000`, `runAsGroup=10000`, `runAsNonRoot=True`
    (`stage_runtime.py:33-38`).
- Test conventions: stdlib `unittest`, `<module>_test.py` next to the module,
  `python -m unittest <module>` (CI pattern `.github/workflows/nats-known-baseline.yml:50-53`).
- `docs/TESTING.md:1199-1208`: PyYAML pinned 6.0.3; duplicate-key rejection
  precedent (`scripts/ci/e2e-manifest.sh` parser).

Location: NEW package `scripts/staging/baseline-manifest/` — the new system
stands independent of the frozen verifier (which is archived last). M1 files:
- `loader.py` — public API: `SCHEMA` constant, `ManifestError(reason, message)`
  with stable snake_case `.reason` token, `load_manifest(path) -> dict`
  (validated deep copy). Only `ManifestError` escapes for bad input (fail-closed).
- `loader_test.py` — negative-first unittest suite.

Scope discipline: M1 is structure/validation only. Live comparison, drift,
waiver semantics, roster cross-checks (e.g. proof_requirements keys ⊆ actor_roster)
are M2+ engine work. No frozen-gate code is touched (freeze-in-place).

Loader contract (exact-key-set strictness everywhere; bool is never an int):
- Parser: single YAML document only; `yaml.safe_load` semantics only (no
  arbitrary constructor tags); duplicate mapping keys rejected anywhere;
  non-mapping top level rejected.
- Stable error tokens: `baseline_manifest_unreadable`,
  `baseline_manifest_yaml_error`, `baseline_manifest_duplicate_key`,
  `baseline_manifest_not_object`, `baseline_manifest_missing_field`,
  `baseline_manifest_unknown_field`, `baseline_manifest_bad_type`,
  `baseline_manifest_schema_unsupported`, `baseline_manifest_namespace_mismatch`,
  `baseline_manifest_marker_name_mismatch`, `baseline_manifest_bad_lineage`,
  `baseline_manifest_bad_digest`, `baseline_manifest_bad_hash`,
  `baseline_manifest_bad_sha`, `baseline_manifest_bad_timestamp`,
  `baseline_manifest_empty`, `baseline_manifest_duplicate_name`,
  `baseline_manifest_duplicate_entry`, `baseline_manifest_unsafe_path`,
  `baseline_manifest_bad_choice`.
- Field rules:
  - Top level: exactly 17 keys — schema, revision, supersedes, generated_from,
    namespace, marker, workloads, image_roster, actor_roster, leaf_roster,
    proof_requirements, migration, consumer_contract, hub, evidence_policy,
    waivers, review.
  - `schema` == `voice-staging-baseline-manifest-v1` else schema_unsupported.
  - `revision`: int >= 1; `supersedes`: null or int with 1 <= supersedes <
    revision; else bad_lineage (tightened in test review: -1/0 can never
    reference a real baseline, so they are rejected, not accepted).
  - `generated_from`: exact {captured_at, capture_digest, source_sha,
    verifier_version}; captured_at RFC3339; capture_digest 64 lowercase hex
    (tampered value rejected — plan's mandatory negative); source_sha 40
    lowercase hex; verifier_version non-empty string.
  - `namespace` == `voice-staging` (engine constant echoed by the manifest).
  - `marker`: exact {name, uid, data}; name == `voice-nats-generation`; uid
    non-empty; data exact {knownRolloutOperation, generation, dataPVC}
    non-empty strings.
  - `workloads`: non-empty list; per item exact {name, kind, class, lifecycle,
    uid, containers, pvc}; name unique, k8s-name regex
    `^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$`; kind ∈ {Deployment, StatefulSet,
    DaemonSet}; class ∈ {cohort, successor, infra, ignored}; lifecycle exact
    {ceremony_replicas, steady_replicas} ints >= 0; uid non-empty; containers
    non-empty list of exact {name, image, digest}, names unique within the
    workload, digest `^sha256:[0-9a-f]{64}$`; pvc null or exact {name, uid,
    claimName} non-empty strings.
  - `image_roster`, `actor_roster`, `leaf_roster`: non-empty lists of unique
    non-empty strings.
  - `proof_requirements`: mapping str -> list of non-empty strings
    (role-coverage cross-check deferred to M2).
  - `migration`: exact {databases, jobs}; databases non-empty list of unique
    non-empty strings (zero-DB baseline = tamper signal); jobs list of exact
    {name, database, files_hash(64 hex)}.
  - `consumer_contract`: exact {digest, streams_subjects_durables,
    additive_rule}; digest 64 hex; streams_subjects_durables non-empty mapping
    of mappings (deep subject/durable shape = M2); additive_rule non-empty.
  - `hub`: exact {name, claim, pv, security}; name/claim/pv non-empty strings;
    security exact {fsGroup, fsGroupChangePolicy, runAsUser, runAsGroup,
    runAsNonRoot} = int>=0 / choice {OnRootMismatch, Always,
    WaitForFirstConsumer} / int>=0 / int>=0 / bool.
  - `evidence_policy`: exact {retained_files}; mapping name -> exact
    {sha256(64 hex), bytes(int>=0)}; names safe relative file names (no `/`,
    no `..`, not absolute) mirroring the frozen `path.is_relative_to(base)`
    check.
  - `waivers`: list (empty allowed) of exact {subject, field_path, digest
    (64 hex), expiry (RFC3339), signer}; cap/expiry/consumption semantics = M6.
  - `review`: exact {reviewer, evidence, gis_provenance_ref}, all non-empty.

Decisions recorded from the M1 test review (authoritative for the loader):
- `supersedes` rule tightened to null or 1 <= supersedes < revision (reviewer
  recommendation adopted; -1/0 -> bad_lineage).
- Non-empty requirement applies to the OUTER mapping only:
  `streams_subjects_durables` values and `proof_requirements` values may be
  empty (inner `{}` / `[]` accepted); the outer maps themselves follow their
  own rules (streams outer non-empty; proof_requirements outer may be empty).
- Test-author rulings (no dedicated token exists, so mapped to the closest
  stable reason): workload-name regex violation -> `bad_type`; negative
  `bytes` -> `bad_choice` (bool `bytes` -> `bad_type`); non-string
  `captured_at` -> `bad_type`, malformed string -> `bad_timestamp`.

Red-green sequence (focused test -> fail for the right reason -> minimal impl
-> green; full suite after each batch):
1. unreadable file; yaml parse error; multi-document; non-mapping top level.
2. happy path: minimal valid manifest round-trips with deep equality.
3. unknown/missing fields at top level and nested (exact key sets).
4. schema / namespace / marker-name constants.
5. revision + supersedes lineage, bool-as-int rejection.
6. digest/hash/sha/timestamp format negatives (capture_digest tamper included).
7. workload structure negatives (kind/class/replicas/containers/pvc/dupes).
8. rosters/proof/migration/consumer/hub/evidence/waivers/review negatives.
9. parser edges: duplicate YAML keys; unsafe retained-file paths.

Commands:
- Fast iteration (local Python 3.12.10 + PyYAML 6.0.3): from
  `scripts/staging/baseline-manifest/` run `python -m unittest loader_test -v`.
- Canonical (docker, pinned base): helper image `voice-staging-py312-yaml`
  (`python:3.12-slim@sha256:dddfd7e0…` + PyYAML==6.0.3), `--network none`,
  workspace mounted read-only:
  `docker run --rm --network none -v <repo>:/work -w /work/scripts/staging/baseline-manifest voice-staging-py312-yaml python -m unittest loader_test -v`.

Delegation and ownership: test author subagent (English brief) writes
`loader_test.py` ONLY — no `loader.py`, no other files. Fresh test reviewer.
`loader.py` implemented locally (single cohesive module) with bounded scope:
only `scripts/staging/baseline-manifest/` may change. Fresh code reviewer.

Risks/rollback: M1 is additive (new package only); frozen verifier untouched;
rollback = delete the package. No cluster access, no node mutation, no
Stage-B/C commands.

## M2 implementation plan (engine drift-verifier)

Spec/doc sources read:
- This ExecPlan: Scope item 2, milestone M2, Detailed Steps 4, Validation.
- Audit scenarios: S2 (workload class), S4 (digest upgrade + in-flight state),
  S5 (kind/StatefulSet coverage; explicit "tracked-but-not-in-cohort" class so
  infra drift does not halt), S9 (lifecycle phase: 0 in ceremony vs 1 steady vs
  N scaled; prepare/apply/terminal windows).
- Frozen gate anchors (reference semantics ONLY; frozen code is NOT modified —
  freeze-in-place): `stage-b-runner.py:22-32` `ready()` (uid match,
  `spec.get('replicas',1)==1`, template equality, `observedGeneration >=
  generation`, updated/ready/available/status.replicas all == 1);
  `stage-b-runner.py:121-123` `initial()` ceremony window (uid + template +
  `spec.get('replicas',1)==0`); `operator_retirement.py:1237-1245` inventory
  ((kind,name) keys, namespace check, `voice-nats*` exclusion);
  `:1254-1257` container image map comparison (initContainers + containers).
- Live shape evidence (census dump 2026-12-16, 33 Deployments): rep==0
  deployments carry NO status.replicas/readyReplicas/updatedReplicas/
  availableReplicas (only conditions + observedGeneration == generation);
  rep==1 carry all five. Live image string is ONE string
  `<registry-ref>@sha256:<64hex>` (no tag). `IMAGE_NAMES`
  (`source_authority.py:31-33`) = 24 bare service names.

Location: `scripts/staging/baseline-manifest/drift.py` + `drift_test.py`
(same package as M1; imports `MARKER_NAME`/`NAMESPACE` from `loader`).

Public API:
- `DRIFT_VERIFIER_VERSION = '1.0.0'` — engine constant; the M8 terminal
  receipt binds it (mirrors frozen sha-pin practice).
- `PHASES = frozenset({'ceremony', 'steady', 'scaled'})` — lifecycle phase is
  engine-side scheme state (like marker `phase`/`previousGeneration`), NOT
  manifest data; it is an invocation parameter.
- `DriftError(reason, message)` with stable snake_case `.reason` — raised ONLY
  for input-contract (shape) violations of the three arguments.
- `verify(manifest, snapshot, phase) -> report` — the only comparison entry
  point. Raises NOTHING except `DriftError`; every value mismatch against the
  manifest/engine constants is a FINDING, never an exception. Clean split for
  the M8 runner: `DriftError` = capture/invocation bug (fix tooling);
  findings = cluster/manifest drift (per-severity handling).

Raise-only tokens (input contract violations; authoritative set = 
`drift_test.py:KNOWN_RAISE_TOKENS`, 14 tokens):
`drift_input_manifest_not_object`, `drift_input_snapshot_not_object`,
`drift_input_bad_phase`, `drift_manifest_missing_field`,
`drift_manifest_bad_type`, `drift_manifest_empty`,
`drift_snapshot_missing_field`, `drift_snapshot_unknown_field`,
`drift_snapshot_bad_type`, `drift_snapshot_empty`,
`drift_snapshot_duplicate_workload`, `drift_snapshot_duplicate_container`,
`drift_snapshot_unknown_kind`, `drift_snapshot_bad_image`.
(bool is never an int anywhere; exact key sets on every snapshot mapping;
manifest-side tokens cover the defensive re-check of hand-crafted manifests —
the loader enforces the same content with its own baseline_manifest_* tokens.)

Snapshot contract (engine-defined; caller = M7 capture tooling):
- Top level: exact keys {namespace, marker, workloads}.
- `namespace`: string; VALUE compared against engine constant → finding.
- `marker`: exact {name, uid, data}; `data` exact
  {knownRolloutOperation, generation, dataPVC}; all non-empty strings
  (shape → raise; values → findings).
- `workloads`: list of exact {kind, name, uid, replicas, generation,
  observedGeneration, updatedReplicas, readyReplicas, availableReplicas,
  containers, pvc}. `kind` ∈ loader.WORKLOAD_KINDS else
  `drift_snapshot_unknown_kind`. name/uid non-empty strings. `replicas`:
  explicit int >= 0 — NO `.get('replicas',1)` default (stricter than frozen;
  oracle-safe because oracle inputs are full captures that always emit it).
  generation/observedGeneration/updatedReplicas/readyReplicas/
  availableReplicas: int >= 0 or None (None = absent in live status; rep==0
  deployments omit them — census evidence). `containers`: non-empty list of
  exact {name, image}; name non-empty; duplicate container names within one
  entry → `drift_snapshot_duplicate_container` (D-M2-7); image matches
  `^[^@\s]+@sha256:[0-9a-f]{64}$` else `drift_snapshot_bad_image`. `pvc`:
  null or exact {name, uid, claimName} non-empty strings. Duplicate
  (kind,name) → `drift_snapshot_duplicate_workload`.

Comparison rules (per manifest workload, manifest order; class semantics):
- Class severity: `cohort`/`successor` → findings severity `halt`;
  `infra` → severity `track` (audit S5: tracked, does NOT halt);
  `ignored` → NOT compared at all (manifest entry exists for visibility).
- `drift_workload_missing`: no live record with the same (kind, name).
- `drift_unexpected_workload`: live (kind,name) not in manifest workloads;
  live records whose name == `hub.name` are EXEMPT (hub custody is the
  existing engine's job, M8; mirror of frozen `voice-nats*` exclusion).
- `drift_uid_mismatch`: live uid != manifest uid.
- Containers (all phases): name sets equal else `drift_container_set_mismatch`;
  for each shared name: image part (before `@`) equal else
  `drift_image_mismatch`; digest part equal else `drift_digest_mismatch`.
  Manifest side: live_image must equal f"{image}@{digest}" (decision D-M2-3).
- Replicas by phase (decision D-M2-2): `ceremony` → live ==
  ceremony_replicas; `steady` → live == steady_replicas; `scaled` → live >=
  steady_replicas (scale-out tolerated, scale-in is drift). Mismatch →
  `drift_replicas_mismatch` (expected/observed recorded).
- Readiness (frozen `ready()` mirror): applies when the EFFECTIVE expected
  replicas > 0 (ceremony/steady) or live replicas > 0 (scaled): status
  updated/ready/available/status.replicas must all equal the effective count
  AND observedGeneration must be present and >= generation; else
  `drift_not_ready` (field names which status field failed). When effective
  expected == 0: NO readiness/observedGeneration requirement (frozen
  `initial()` mirror — rep==0 deployments legitimately omit status fields).
- `drift_pvc_mismatch`: manifest pvc null ⇔ live pvc null, and non-null
  requires exact {name, uid, claimName} equality. PVC identity is data-
  preservation → NEVER waivable (M6 rule 5 applies to these codes).
- Marker/global (ALWAYS halt; marker custody never waivable):
  `drift_namespace_mismatch`, `drift_marker_name_mismatch`,
  `drift_marker_uid_mismatch`, `drift_marker_data_mismatch` (field = which
  of the three data keys; values compared for equality).
- Manifest-internal consistency (M1 deferred cross-checks; run FIRST;
  severity halt): `drift_manifest_proof_role_unknown` (proof_requirements
  keys ⊆ actor_roster), `drift_manifest_leaf_role_unknown` (leaf_roster ⊆
  actor_roster), `drift_manifest_job_database_unknown` (job.database ⊆
  migration.databases), `drift_manifest_hub_name_collision` (hub.name ∉
  workload names).

Report (exact keys, JSON-safe, deterministic):
`{ok, phase, manifest_revision, verifier_version, findings}`; `ok` = no
finding with severity `halt` (track findings are listed — waiver-design rule
7 "listed in every verify output"). Finding exact keys:
`{code, severity, workload, field, expected, observed}` (workload None for
marker/global/consistency findings; expected/observed are str/int/None or
sorted str lists). Findings sorted by (workload or '', code, field,
str(expected), str(observed)) for stable receipts.

Recorded decisions:
- D-M2-1: severity mapping — cohort/successor halt, infra track, ignored
  skipped, unexpected/marker/namespace/consistency always halt. This is the
  audit-S5 "infra drift does not halt" requirement, made exact.
- D-M2-2: phase expectations + readiness gating as above (ceremony/steady
  equality; scaled >= steady; readiness only when replicas > 0).
- D-M2-3: image contract — manifest {image, digest} split; live single
  `image@digest` string; exactly one `@` enforced by the snapshot shape.
- D-M2-4: hub is not a workload; unexpected-check exemption by hub.name;
  hub live custody deferred to M8 (recorded, not hidden).
- D-M2-5: `image_roster` is NOT consumed by the drift verifier in M2 —
  per-container pinning subsumes drift detection; roster semantics (bare
  service names per IMAGE_NAMES) are pinned when M3 moves IMAGE_NAMES and M7
  generates manifest v1. Roster-vs-containers consistency check deferred
  with the same milestones (recorded gap, not invented behavior).
- D-M2-6: snapshot `replicas` must be explicit (no frozen `.get(...,1)`
  default); observedGeneration checked only when replicas > 0 (frozen mirror).
- D-M2-7 (pre-review hardening, red-first): two fail-closed escapes found by
  the implementer and fixed before code review — (a) an unhashable manifest
  `workload.class` value (list/dict/set) leaked a `TypeError` out of the enum
  membership test in the defensive manifest validation; now type-checked as
  `str` first → `drift_manifest_bad_type`. (b) duplicate container names in
  one snapshot entry collapsed in the container-set comparison and could mask
  an image drift on the dropped duplicate (`ok=True, 0 findings` proven by
  probe); Kubernetes guarantees unique container names, so a duplicate is a
  malformed capture → new raise token `drift_snapshot_duplicate_container`
  (symmetric with `drift_snapshot_duplicate_workload`). Both covered by
  dedicated tests + garbage variants; suite 89 → 91 tests.

M2 code review round 1 (fresh adversarial subagent; full read of drift.py,
drift_test.py, loader.py, this contract; 30 in-memory probes; suite runs):
VERDICT REQUEST_CHANGES — no fail-open and no non-DriftError escape found
beyond D-M2-7. Disposition:
- MAJOR-1 (fixed red-first): `manifest.marker.uid` was presence-checked but
  not type-checked; a hand-crafted non-str uid (dict / list-of-non-str /
  float / bool) flowed into a finding's `expected`, breaking the report's
  JSON-safety discipline (direction fail-closed: the finding always fires,
  ok=False). Fix: isinstance-str guards for `marker.name`/`marker.uid` in
  the defensive validation → `drift_manifest_bad_type`; regression test
  covers {}, [1,2], 1.5, True.
- MINOR-1 (fixed, doc-only): this plan's raise-token list was stale (missing
  the 3 `drift_manifest_*` defensive tokens the tests assert); it now mirrors
  `drift_test.KNOWN_RAISE_TOKENS` (14 tokens).
- MINOR-2 (fixed via pinning tests): 5 characterization tests added for
  reviewer-probed-but-untested safety areas — infra workload missing → track
  (ok=True); infra pvc drift → track (class severity governs PVC too;
  "NEVER waivable" is an M6 waiver rule, not a severity rule); generation=None
  while readiness applies → drift_not_ready(observedGeneration); hub-named
  live record with a different kind → exempt by NAME only; hub-name collision
  does not skip comparison of the colliding workload (collision halt + drift
  finding both fire). Suite 91 → 97.
- MINOR-3 (no action): loader-territory leniencies verified fail-closed by
  reviewer probes (extra manifest top-level keys ignored; revision < 1 echoed
  as-is; manifest kind outside WORKLOAD_KINDS → missing+unexpected halt pair;
  sparse migration job entries tolerated; extra manifest pvc keys tolerated).
  Enforcement stays with the loader.
- D-M2-7 assessment: both fixes COMPLETE. The manifest-side symmetric hole is
  provably non-masking: the per-container loop iterates the manifest LIST
  (not the collapsed map), so hand-crafted duplicates over-report (fail-
  closed); no defensive-layer change needed there.
Review round 2 (fresh, post-fix) due before merge per the two-review rule.

M2 code review round 2 (fresh adversarial subagent, post-fix; full read +
~70 in-memory probes + suite run): VERDICT **APPROVE** — no fail-open, no
non-DriftError escape, no new findings.
- Round-1 MAJOR-1 fix CONFIRMED: marker.name/uid guards fire for all bad
  value classes; sibling-hole audit clean — every value reaching a finding's
  `expected`/`observed` (marker/global, uid/image/digest, replicas,
  not-ready, pvc, container-sets, consistency) is type-checked on BOTH the
  manifest and snapshot side.
- D-M2-7 re-verified COMPLETE: unhashable class → drift_manifest_bad_type
  (str guard precedes every membership test/set()/dict-key consumer);
  duplicate snapshot container names → drift_snapshot_duplicate_container;
  manifest-side duplicates concretely re-proved non-masking (two
  drift_digest_mismatch findings, ok=False — per-container loop iterates the
  manifest LIST).
- The 6 round-1 regression tests confirmed contract-asserting (not
  implementation quirks), none over-specified.
- One non-blocking observation: the marker.name guard lacked a dedicated
  test (only uid covered, exactly as the round-1 disposition specified).
  Closed with a pinning characterization test
  `test_manifest_marker_name_non_str_raises_bad_type` (suite 97 → 98);
  implementation untouched, so the approved state is preserved.
- Suite at review: 97/97 OK; after the pinning test: 98/98 drift + 162/162
  (M1+M2) canonical docker `--network none` OK.
M2 two-review rule satisfied (round 1 REQUEST_CHANGES → all findings
dispositioned; round 2 APPROVE). M2 engine DONE.

Red-green sequence (focused test → fail for the right reason → minimal impl
→ green; full suite after each batch):
1. input contract: non-mapping manifest/snapshot, bad phase, missing/extra
   snapshot keys, bad types, duplicate workloads, unknown kind, bad image.
2. happy path: clean manifest+snapshot → ok=True, zero findings, all three
   phases; report shape + determinism (sorted findings, exact keys).
3. per-check negatives: missing workload, unexpected workload (incl. hub
   exemption), uid, container set, image, digest, replicas (per phase),
   not-ready (each status field + stale observedGeneration), pvc (both
   directions + field drift).
4. phase semantics: ceremony 0 vs steady 1 vs scaled N; readiness gating at
   expected==0 (no status fields present → still ok).
5. class severity: infra drift → track only (ok=True); cohort/successor →
   halt (ok=False); ignored skipped entirely.
6. marker/global: namespace, marker name/uid/data mismatches → halt.
7. manifest consistency: four cross-check negatives.
8. census-shaped integration: a snapshot built from the real 33-deployment
   census shape (rep-0 cohort without status fields, rep-1 successor with
   all five, inline @sha256 images) verifies ok in steady phase.

Commands:
- Fast: from `scripts/staging/baseline-manifest/` run
  `python -m unittest drift_test -v` (Python 3.12.10 + PyYAML 6.0.3).
- Canonical: `docker run --rm --network none -v <repo>:/work
  -w /work/scripts/staging/baseline-manifest voice-staging-py312-yaml
  python -m unittest drift_test -v`.

Delegation and ownership: test-author subagent (English brief) writes
`drift_test.py` ONLY — no `drift.py`, no other files; confirms RED.
`drift.py` implemented locally. Fresh code reviewer (adversarial: fail-closed
escapes, severity mapping, phase math, determinism).

Risks/rollback: additive (new module in the new package); frozen verifier
untouched; rollback = delete the module. No cluster access, no node mutation,
no Stage-B/C commands. M2 output feeds M5 oracle and M8 runner; nothing here
changes cluster behavior.

## M3 implementation plan (expanded archive)

Goal: the manifest is the single source of truth for every hardcoded
cluster-evolving constant, and every constant that stays code is an explicitly
declared carve-out or frozen pin — so the frozen path can be archived (M11)
without losing cluster-evolving knowledge. Freeze-in-place: NO frozen file is
touched; the five literal-22 sites are deleted with the frozen path at M11,
not here. M3 adds one deferred engine check + a machine-readable disposition
record + closure tests.

Constants inventory (verified against frozen code 2026-12-16/17; each row is a
disposition record — manifest field | engine carve-out | frozen pin):

| # | Constant | Frozen site(s) | Disposition | Home / rationale / consumer |
|---|----------|----------------|-------------|------------------------------|
| 1 | literal `22` ×5 | `operator_retirement.py:1089,1193,1312`; `stage-b-runner.py:360`; `stage-b-admission.sh:153` | manifest derivation | 22 = CORE(20 = hub+gateway+18 leaves)+web+developer-portal = cohort(21)+hub(1). Cohort count = `len(workloads[class==cohort])`; hub via `hub.name` (D-M2-4). Drift inventory check (missing/unexpected) subsumes membership. Sites deleted with frozen path (M11). |
| 2 | `IMAGE_NAMES` 24 bare names | `source_authority.py:31-33`; enforced `operator_retirement.py:1228` | manifest | `image_roster`. M3 adds the deferred containers⊆roster consistency check (D-M2-5, D-M3-1). |
| 3 | `_DIAGNOSTIC_PHASES` derivation | `source_authority.py:34-40` (`registry-image-<name>` per IMAGE_NAMES) | engine carve-out (rule) | Phase-set rule is stable; its INPUT becomes the manifest roster at cutover (M11). Dependency recorded here so the roster move cannot silently drop the derivation. Pinned by M5 oracle / M4. |
| 4 | `LEAVES` 18 roles | `stage_runtime.py:18-20`; enforced `operator_retirement.py:1436-1445` | manifest | `leaf_roster`; actors = leaf_roster+gateway = `actor_roster`. M2 already enforces leaf⊆actors (`drift_manifest_leaf_role_unknown`). |
| 5 | `DATABASES` 16 | `migrations.py:12-13` (auth special `:32`; `validate_plan`≤len+1 `:23`) | manifest | `migration.databases`. New DB = manifest revision; frozen `migrations.py` tuple stays until M11 (honest carve-out note, Documentation gaps). |
| 6 | literal `16` jobs | `operator_retirement.py:1294` (frozen checkpoint-doc check) | frozen pin (hist) + manifest (live) | `:1294` verifies a historical checkpoint (16 jobs at capture) = frozen pin. Live job inventory = `migration.jobs`; M2 enforces job.database⊆databases (`drift_manifest_job_database_unknown`). |
| 7 | `MEDIA_ABORT_ACTIVE` digest | `operator_retirement.py:897`; checked `:1232,1295,1376,1428,1433` | frozen pin (doc) + manifest (live) | `consumer_contract.digest` carries the live contract digest; frozen checks pin historical docs. 45-consumer literal → M4 parameterized tests. Live JetStream contract check → M7/M8. |
| 8 | hub/PVC custody structure | `stage_runtime.py:26-40` (`selected_store_descriptor`) | manifest + engine carve-out | `hub{name,claim,pv,security}` carries identity+security. Live hub custody deferred M8 (D-M2-4). Structural checks (single broker/volume, jsdata mount path) = engine custody carve-out. |
| 9 | retained-evidence file set | `operator_retirement.py:1411-1426` | manifest | `evidence_policy.retained_files` (name→{sha256,bytes}, frozen shape). Consumed M7/M8. |
| 10 | namespace | `guard.NS`, `compiler.py:306`, `normalize.py:44/80/155` (`guard.NS` consumption; `:111` is the voice-nats exclusion), `stage_runtime.py:23` | carve-out (fixed/fail-closed) | Deliberately NOT manifest data. Manifest echoes `namespace==voice-staging` (engine constant); drift compares it. |
| 11 | canonicalization rules | README:125-131 (revision-annotation exclusion) | engine carve-out | Canonicalization is protocol, not data. A new churn-tolerance rule = reviewed PR. |
| 12 | frozen-document pins | `MEDIA_ABORT_OPERATION/CHECKPOINT/…` `:894-899`; checkpoint `bfa1426b` (`stage-b-runner.py:104`); blocked `790a980a`; installed-code sha `:342`; ACL sha `:344` | frozen pin (stay) | Immutable historical transition pins, NOT cluster-evolving. Stay as-is. |
| 13 | engine carve-outs | mutation protocol, live proofs, native JetStream byte integrity, no-replay invariants, evidence-custody rules, source-authority CI protocol | engine carve-outs | Inherently not declarative (audit B.1). Only their INPUTS become manifest-driven. |
| 14 | registry path `ghcr.io/poryadok/voiceroot` | `source_authority.py:21` | engine carve-out (stable infra) | Registry prefix used by the M3 roster check to extract the bare service name (frozen assumes image == REGISTRY+'/'+service). A registry change = reviewed PR, not a manifest revision. |

M3 code deliverables (all inside `scripts/staging/baseline-manifest/`):

1. **Roster-vs-containers consistency check** (the D-M2-5 deferred item) in
   `drift.py._consistency_findings`. New halt FINDING (not a raise; the 14
   raise tokens are unchanged): `drift_manifest_image_roster_mismatch`.
   - D-M3-1 semantics: for every manifest workload container whose `image`
     starts with the engine constant `REGISTRY_PREFIX`
     (`ghcr.io/poryadok/voiceroot/`), the bare service name after the prefix
     MUST be in `image_roster`; otherwise the finding fires (halt). Direction
     is containers ⊆ roster — the roster MAY contain names that are not
     workload containers (e.g. `nats-hub-config-renderer`), so the reverse
     direction is NOT checked here.
   - Containers whose image is NOT under the registry prefix are exempt
     (foreign images, e.g. `voice-p3-principal-jwks` nginx) — recorded, and
     fail-safe because a foreign image cannot be a voiceroot roster drift.
   - Fail-closed edge: a registry-prefix image with an empty bare name
     (`image == REGISTRY_PREFIX`) is not in the roster → finding fires.
   - Boundary (recorded, not invented): `image_roster == 24 IMAGE_NAMES` is a
     baseline-CONTENT invariant enforced by M7 capture + M5 oracle, NOT by the
     drift verifier. The drift check only enforces containers ⊆ roster.
2. **Archive disposition record** — new data-only module `archive.py`:
   `REGISTRY_PREFIX` (the carve-out constant) and `ARCHIVE_INVENTORY` (the
   table above as structured data: constant, frozen_site, disposition ∈
   {manifest, derived, carve_out, frozen_pin}, home/rationale, consumer ∈
   {drift, M2-consistency, deferred-M7/M8, deleted-M11}). Pure data; no
   logic. (Round-2 observation 4: the plan prose originally listed three
   dispositions; the shipped record and archive_test.py pin four, adding
   `derived` for values computed from manifest data without a named field.
   The test is the authoritative contract.)
3. **Closure tests** — `archive_test.py`:
   - Every `ARCHIVE_INVENTORY` entry has a non-empty disposition and a named
     consumer/deferral (catches a future hardcoded constant left
     undispositioned — the audit's core concern).
   - Every disposition==manifest entry's `home` names a real loader schema
     field (cross-reference to `loader`), so the record cannot drift from the
     schema.
   - `REGISTRY_PREFIX` matches the frozen registry (pinned constant).
   - Roster-vs-containers check negatives (in `drift_test.py`): container
     service missing from roster → halt finding; foreign image exempt;
     empty-bare fail-closed; roster superset tolerated; clean manifest → no
     finding.

Red-green sequence: (1) add roster-vs-containers negatives to `drift_test.py`
→ RED (finding code absent); (2) implement the check in `drift.py` → GREEN;
(3) add `archive.py` + `archive_test.py` closure tests → GREEN; full suite
after each batch. Delegation: test-author subagent writes `drift_test.py`
additions + `archive_test.py` ONLY (confirms RED); `drift.py` + `archive.py`
implemented locally. Fresh adversarial code reviewer (two rounds).

Risks/rollback: additive (new module + one check); frozen verifier untouched;
rollback = delete `archive.py`/`archive_test.py` and revert the check. No
cluster access, no node mutation, no Stage-B/C commands. The disposition table
is the auditable "expanded archive" record required by audit gap #1; M4
parameterizes the frozen invariant-test literals, M5 oracle proves verdict
equivalence.

### M3 implementation record (RED→GREEN, 2026-12-17)

Test-author delegation (exhaustive English brief): wrote `drift_test.py`
section 11.5 `TestRosterConsistency` (8 tests) + `archive_test.py` (9 tests);
confirmed RED — 5 presence-test failures for the right reason (missing finding
code, `1 != 0`), 3 absence anchors pass, `archive_test` ModuleNotFoundError,
loader 64 OK. Implemented locally afterwards.

Decisions recorded at implementation (refine the plan above):

- **D-M3-1 (field values, pinned by the red suite):** the new finding is
  `drift_manifest_image_roster_mismatch`, severity halt, `workload` = the
  manifest workload NAME (same semantic as every workload-scoped finding),
  `field` = `image_roster`, `expected` = None, `observed` = the offending
  container's full image reference (str). One finding per offending container.
  A FINDING, never a raise — the 14 KNOWN_RAISE_TOKENS are unchanged. The
  registry prefix is consumed from `archive.REGISTRY_PREFIX` (single source).
- **D-M3-2 (fail-closed guard, D-M2-7 class):** `image_roster` is added to the
  defensive roster type-check loop in `_validate_manifest_shape`, because the
  new check consumes it via `set(...)`. An unhashable/non-str roster entry must
  raise `drift_manifest_bad_type`, never leak a TypeError out of verify().
  Pinned by `test_manifest_image_roster_bad_entry_raises_bad_type`. The image
  values reaching the finding are already str-checked (container shape check).
- **Fixture adjustment:** `test_container_set_mismatch_drop_finds_halt` adds an
  `admin-sidecar` container with a registry-prefixed image; since M3 now
  consumes image_roster, the fixture appends `admin-sidecar` to the roster so
  the test keeps isolating the container-set mismatch (otherwise the new check
  would add a second finding). Not a weakening — the M3 check is still pinned
  by the dedicated TestRosterConsistency tests.

Suite: 180/180 GREEN (64 loader + 107 drift + 9 archive) locally AND canonical
docker `--network none`. Commits: `9945f02` (red suite), `fec97a6` (green impl).
Two-review rule: round 1 (fresh adversarial) next.

### M3 review round 1 (fresh adversarial, 107 probes): APPROVE

No fail-open path, no non-`DriftError` escape, suite 180/180, archive record
data-only and internally consistent. One MINOR + observations:

- **M3-MINOR-1 (fixed):** `archive.py` `namespace` entry cited
  `normalize.py:111` as a `guard.NS` consumption site, but :111 is the
  voice-nats name exclusion (`rollout_target_nats_resource_forbidden`); the
  actual consumption sites are `normalize.py:44/80/155`. Corrected in
  `archive.py` (data-only, no runtime impact) and mirrored in this plan's
  constants inventory. The same mis-citation was inherited from the audit.
- **Coverage observations (closed test-only, implementation untouched):**
  added three characterization tests — roster check phase-independence
  (ceremony/steady/scaled), infra-class roster violation is halt-not-track
  (workload drift is track per audit S5, but a manifest-internal consistency
  check is always halt), and coexistence of a roster finding with a
  container-set mismatch on the same workload (no masking). Suite 180 → 183
  GREEN locally AND canonical docker.

Round 2 (fresh adversarial, post-disposition) next; on APPROVE, M3 done.

### M3 review round 2 (fresh adversarial, post-disposition): APPROVE — M3 DONE

Zero CRITICAL/MAJOR/MINOR findings. 25 probe angles + 5 mutation probes, all
clean: 22 unhashable/non-str/non-list roster variants raise
`drift_manifest_bad_type`; 4 classes × 3 phases fire; no case folding, no
normalization, no dedup; per-container findings; byte-identical reports over
20 runs; KNOWN_RAISE_TOKENS provably unchanged (AST closure: 14 tokens, 1
raise site); archive.py data-only (AST: zero imports, two public names);
REGISTRY_PREFIX == frozen `source_authority.REGISTRY + '/'`. Disposition
commits verified defect-free; the three characterization tests were
mutation-tested against wrong implementations and each catches its mutation.
Observations (non-blocking) dispositioned:

- **Obs-1 (stale docstring):** TestRosterConsistency docstring still said
  "the engine check does not exist yet" — refreshed (test-only).
- **Obs-2 (coverage pins):** case-folding and same-workload-dedup mutations
  survived the suite (engine correct today) — pinned with two new
  characterization tests: `test_no_case_folding` (both directions) and
  `test_two_offending_containers_same_workload_two_findings`. Suite 183 → 185.
- **Obs-3 (`''` roster entry):** unreachable from loader-validated manifests
  (loader rejects empty entries); drift's shape-only layer deliberately does
  not re-validate value content. No action; consistent with documented design.
- **Obs-4 (plan prose):** M3 plan text listed three dispositions, shipped
  contract has four (`derived` added) — plan prose corrected; the test is the
  authoritative contract.

Two-review rule satisfied. M3 engine DONE. Suite 185/185 GREEN (64 loader +
112 drift + 9 archive) locally AND canonical docker.

## M4 implementation plan (parameterized invariant tests)

Goal (milestone M4 / audit fix #3): the invariant assertions that today hardcode
the cluster counts 16 (migration jobs), 45 (consumers), 19 (actors), 18 (leaves),
22 (frozen workloads) must become **manifest-derived** so instance evolution is a
manifest data revision, not a test/code patch. The audit's concern: "if the tests
stay as code with literals, every invariant change is still a test patch — the
patch cycle moves into the test suite."

### Inventory grounding (exhaustive subagent sweep, 2026-12-17)

- The new package (`loader.py`, `drift.py`, `archive.py` + tests) is **already
  literal-free** in test bodies (verified: zero hits for `\b16\b|\b45\b|\b19\b|
  \b18\b|\b22\b` as count assertions; only synthetic toy rosters and the M3
  disposition *record about* the literals).
- The five counts live in the **frozen** path: frozen CODE gates
  (`operator_retirement.py:1089/1193/1294/1312`, `gis_first_install.py:836/860/878`,
  `nats_contract_integration.py:222/340`, `stage-b-runner.py:45/360`,
  `stage-b-admission.sh:153`) and frozen TEST fixtures (`media_abort_test.py:144`,
  `compiler_test.py:70`, `bridge_composition_test.py:1833`,
  `gis_first_install_test.py:64`, `gis_prerequisite_test.py:807/809`), plus
  roster SOURCE definitions that carry **no numeric literal** and are consumed
  dynamically (`migrations.py` DATABASES, `nonnats_plan.py` ROW_IDS,
  `stage_runtime.py` LEAVES, `source_authority.py` IMAGE_NAMES/_DIAGNOSTIC_PHASES).

### Decisions

- **D-M4-1 (scope — the new package only; frozen path untouched).** The
  parameterized invariant suite is a NEW module `scripts/staging/baseline-manifest/
  invariants_test.py`. Frozen tests and frozen code are NOT edited. Rationale:
  (a) M3's approved disposition for `literal-22` is "deleted-M11 … **never patched
  in place**"; (b) freeze-in-place is a recorded M1 decision; (c) the M5 oracle
  needs the frozen verifier + its tests as an UNCHANGED reference; (d) the frozen
  code does not read the manifest, so parameterizing a frozen test against the
  manifest would assert a fiction. The frozen literal-count tests remain the
  historical reference until the M11 archive; the M5 differential oracle keeps
  them honest until then. This closes the audit's "residual patch surface": in the
  new architecture the patch surface for instance evolution is **manifest data**.
- **D-M4-2 (assert relationships + derivations, never absolute counts).** Every
  count the suite needs is computed FROM a manifest fixture; no literal
  16/45/19/18/22 appears in a test body or assertion. The suite asserts the
  manifest-internal RELATIONSHIPS the engine actually enforces (`drift.py
  _consistency_findings`) plus count derivations that replace the frozen literals:
  - `leaf_roster ⊆ actor_roster` (engine: `drift_manifest_leaf_role_unknown`) —
    the leaf axis. The frozen 18/19 literals become `len(leaf_roster)` /
    `len(actor_roster)` derivations. NOTE: `actor == leaf ∪ {gateway}` is a
    FROZEN-BASELINE assumption (`operator_retirement.py:1437`
    `roles = set(LEAVES)|{'gateway'}`), NOT an engine invariant — the engine
    deliberately does not forbid non-leaf actors. The suite derives the counts and
    asserts the enforced subset relationship only; it does NOT hardcode the
    gateway-only assumption as a universal check.
  - every `migration.jobs[].database ∈ migration.databases` (engine:
    `drift_manifest_job_database_unknown`) — replaces the frozen 16-jobs literal
    (job count is whatever `migration.jobs` holds).
  - every registry-prefix container bare name `∈ image_roster` (engine:
    `drift_manifest_image_roster_mismatch`, D-M3-1) — the image/roster axis.
  - cohort count `== len(workloads where class == cohort)`; the hub is not a
    workload (engine: `drift_manifest_hub_name_collision` + name exemption) —
    replaces the frozen 22 literal (derived, per the M3 `literal-22` row).
  - consumer count derived from `consumer_contract.streams_subjects_durables`
    (durables/subjects present), never an absolute 45 — the contract axis.
- **D-M4-3 (re-parameterization proof — the acceptance criterion).** A
  parameterized test grows/shrinks the manifest fixture (add a migration job, add
  a leaf + its actor, add a consumer subject/durable, add a cohort workload) and
  asserts (i) all relationship invariants still hold and (ii) the engine-derived
  counts track the manifest EXACTLY (computed from the manifest, not from a
  literal). This is the proof that instance evolution is a manifest revision with
  ZERO test edits — the property the whole re-architecture exists to deliver.
- **D-M4-4 (archive closure).** A test cross-references `archive.py`
  `ARCHIVE_INVENTORY`: for each of the five frozen count constants
  (`literal-16-jobs`, `MEDIA_ABORT_ACTIVE` [45], the actor/leaf rosters,
  `literal-22`), assert a manifest-field home exists (iff rule) AND a
  parameterized invariant in this suite covers it. No frozen count constant is
  left undispositioned (the audit's core concern).
- **D-M4-5 (test-only; no silent engine change).** M4 adds tests, not production
  code. `drift.py` already enforces the relationship invariants; the suite exercises
  them THROUGH the engine (`drift.verify` consistency findings) rather than
  reimplementing their logic. If a needed invariant is NOT enforced, M4 records it
  as a gap (a loader-testable manifest-internal property or a follow-up) — it does
  NOT add a new drift check under cover of "parameterized tests" (that would be an
  M2/M3 contract change requiring its own RED-first cycle + review).

### Contract under test (new module `invariants_test.py`)

Imports: `unittest`, `copy`, `drift`, `loader`, `archive`. Reuses the
`valid_manifest()` / `valid_snapshot()` fixture style of `drift_test.py` (import
the helpers from `drift_test` if they are importable, else define a local
baseline-shaped fixture — decided at implementation from what `drift_test.py`
exposes). Test classes:

1. `TestDerivedCounts` — for a baseline-shaped fixture, the derived counts
   (cohort count, `len(actor_roster)`, `len(leaf_roster)`, job count, consumer
   count from the contract structure) are computed from the manifest via helper
   functions and match the fixture's declared structure; no literals. (For the
   current baseline fixture the actor count happens to equal leaf count + 1, but
   the suite computes it from `actor_roster`, never asserting the frozen
   gateway-only assumption.)
2. `TestRelationshipInvariants` — drive `drift.verify` on a manifest that VIOLATES
   each ENFORCED relationship (an orphan leaf outside `actor_roster`, a job whose
   database is outside `migration.databases`, an off-roster registry container, a
   hub name colliding with a workload) and assert the corresponding halt finding
   fires; then the consistent variant yields no such finding. (Exercises the
   engine's `_consistency_findings`, no reimplementation. Non-leaf actors are NOT
   flagged — the engine does not enforce gateway-only, per D-M4-2.)
3. `TestReparameterization` — parameterized growth/shrink of the fixture (subTest
   per axis: jobs, leaves+actors, consumers, cohort workloads); assert invariants
   hold and derived counts track the manifest exactly. THE acceptance criterion.
4. `TestArchiveClosure` — the D-M4-4 cross-reference against `archive.ARCHIVE_INVENTORY`.

### TDD + review

RED first: the module does not exist → collection failure; write the tests,
confirm they fail for the right reason (missing helpers/behavior where a gap is
real), then GREEN. No production change expected (D-M4-5). Full suite after each
batch; canonical docker `--network none`. Two independent adversarial review
rounds (fresh subagents); the round-2 reviewer must specifically verify D-M4-1
(frozen path byte-identical to master: `git diff master -- scripts/staging/
nats-rollout-preservation scripts/staging/nats-known-baseline
scripts/staging/stage-b-ceremony` empty) and D-M4-2 (no literal 16/45/19/18/22 in
the new module's assertions).

Risks/rollback: additive (one new test module); frozen path untouched; rollback =
delete `invariants_test.py`. No cluster access, no node mutation, no Stage-B/C
commands. Residual (recorded, not hidden): the frozen literal-count tests stay
until M11 — accepted residual patch surface, bounded by the M5 oracle and the M11
archive; the M4 suite is the go-forward literal-free invariant surface.

### M4 implementation record (RED→GREEN, 2026-12-17)

Module `scripts/staging/baseline-manifest/invariants_test.py` (commit `14f5aec`,
19 tests). TDD status, honestly: this is a test-only milestone (D-M4-5), so the
RED state is "module did not exist" (suite could not collect it); after
creation all 19 tests PASS IMMEDIATELY because they characterize the engine
behavior M2/M3 already established. No production code changed. No gaps were
found: the suite asserts exactly the relationships `drift._consistency_findings`
enforces (proof role ⊆ actor, leaf ⊆ actor, job database ⊆ databases, hub-name
collision, registry container ⊆ image_roster) plus the count derivations —
`actor == leaf + gateway` is recorded as a frozen-baseline assumption
(`operator_retirement.py:1437`), NOT asserted as an engine invariant.

Design notes (implementation decisions within the plan):

- Fixture reuse: imports `valid_manifest`, `_census_snapshot`, `_find_workload`
  from `drift_test` (same-package reuse; the plan's "import the helpers if
  importable" branch). Snapshots for mutated manifests are rebuilt with
  `_census_snapshot(manifest)` so the live side mirrors the manifest.
- Hub-collision pitfall (called out in the plan): `_census_snapshot` appends a
  hub record with a FIXED name, so renaming a workload ONTO the hub name would
  produce two `(Deployment, <hub>)` entries and trip
  `drift_snapshot_duplicate_workload` (a shape raise, not a finding). The test
  instead mutates `hub.name` ONTO an existing workload name — every live
  `(kind, name)` pair stays distinct, the collision finding fires. Note the
  report is NOT clean in this case: the hub exemption only skips live entries
  whose name equals `hub.name`, so the stale `voice-nats-pvc-candidate` record
  (≠ the mutated `voice-analytics`) also surfaces as a genuine halt-severity
  `drift_unexpected_workload` finding. The test correctly scopes to the
  collision finding only and never asserts cleanliness for this mutation.
- No-literal guarantee (D-M4-2): verified by `grep -E '\b(16|45|19|18|22)\b'`
  over the module — zero matches, including docstrings and comments. Archive
  count constants are selected by FIELD/disposition (never by the literal-
  bearing constant NAME), so the numbers appear nowhere in the module.
- Closure linkage (D-M4-4): `TestArchiveClosure` asserts (a) the iff rule over
  all 14 inventory entries, (b) every count-bearing field
  (`migration`/`consumer_contract`/`leaf_roster`/`image_roster`) is
  dispositioned `manifest`, (c) each field has callable derivation helpers,
  (d) the single `derived` entry (the workload count) carries no field and
  maps to `derive_cohort_count`, (e) each count field maps to a NAMED
  reparameterization axis test that exists on `TestReparameterization` —
  "covered by a parameterized invariant" is a checkable link, not prose.
- Known limitation (recorded, not hidden): the baseline fixture has one
  durable per subject, so `TestDerivedCounts`'s recount cannot distinguish
  "durables" from "subjects" on the baseline alone; the durable semantics are
  pinned by `TestReparameterization.test_consumers_axis_tracks_manifest` (the
  grown stream adds two durables under one subject, so a subject-counting
  redefinition fails that test).

Suite: 185 → 204 (64 loader + 112 drift + 9 archive + 19 invariants) GREEN
locally AND canonical docker `--network none`. Frozen path verified
byte-identical to master (`git diff master -- scripts/staging/
nats-rollout-preservation scripts/staging/nats-known-baseline
scripts/staging/stage-b-ceremony` empty). Two independent adversarial review
rounds next (round 2 must verify the frozen-path diff and the no-literal grep).

### M4 review round 1 (fresh adversarial, 10 mutations): APPROVE

No CRITICAL/MAJOR findings. All 10 requested mutations were CAUGHT (no missed
mutation), in a temp copy outside the repo with hash-verified restores:
deleting each of the five `_consistency_findings` checks fails exactly its
violation test; making `_consistency_findings` return `[]` fails all five
(strongest signal); inverting the roster direction fails the off-roster test;
`derive_consumer_count` counting subjects (instead of durables) fails the
consumers axis; `derive_cohort_count` counting all workloads, `derive_leaf_count`
returning the actor count, and `derive_job_count` returning a fixed constant all
fail the recount + reparameterization tests (D-M4-3's acceptance criterion is
load-bearing — a hardcoded count breaks `test_jobs_axis_tracks_manifest`).
Suite 204/204 GREEN; per-class counts 4/6/4/5; no-literal grep zero matches
(plus an evasion scan for `0x`/`1_6` forms — none); frozen-path diff EMPTY;
diff vs master is additions-only. Hub-collision test genuinely fires the finding
and does NOT trip `drift_snapshot_duplicate_workload` (the plan's pitfall is
correctly avoided). `assert_report_clean` is strict (`findings == []` AND `ok`).
Recount tests judged non-tautological (mutations h/i/j prove they catch semantic
redefinitions); the consumers baseline blind spot (1 subject = 1 durable) is the
recorded limitation, covered by the consumers axis.

- **M4-MINOR-1 (fixed):** the implementation record described the hub-mutation
  report as having the stale hub record "surface only as an (ignored, filtered)
  unexpected-workload finding". Inaccurate: the hub exemption only skips entries
  whose name equals `hub.name`, so `voice-nats-pvc-candidate` (≠ the mutated
  `voice-analytics`) also yields a genuine halt-severity `drift_unexpected_workload`
  finding; the report is not clean. The TEST module was already correct (it
  scopes to the collision finding and never asserts cleanliness) — only the
  record prose was imprecise. Corrected above.
- **Observations (accepted, not defects):** (1) the closure field→axis link is
  by method name, not behavior — inherent to a test-defined closure; (2) the
  databases count has no dedicated axis (folded into the jobs axis + the two
  recounts) — minor coverage asymmetry, the derivation is structural so the
  zero-patch property holds; (3) the consumers-axis `assert_report_clean` is
  vacuous (the engine ignores `consumer_contract`) — the count-derivation
  assertion is the real check there.

Round 2 (fresh adversarial, post-disposition) next; on APPROVE, M4 done.

### M4 review round 2 (fresh adversarial, post-disposition): APPROVE

Disposition commit `34b459f` verified docs-only (ExecPlan only, no .py); the
MINOR-1 fix wording cross-checked against the engine (`drift.py:496-498`
hub-collision check; `drift.py:689` hub exemption `entry['name'] != hub_name`)
— accurate. Mandatory verifications: D-M4-1 frozen-path diff EMPTY, diff vs
master additions-only; D-M4-2 no-literal grep zero matches + per-helper read
(all `derive_*` structural; `actor == leaf + gateway` not asserted). Fresh
probes all clean: execution-order independence, 20× determinism
(byte-identical `json.dumps`), non-leaf-actor false-positive probe (a
consistent manifest with an extra non-leaf actor stays clean — the key D-M4-2
boundary), JSON-safety of multi-finding reports, suite 204/204.

- **M4-MINOR-2 (fixed in `8175b40`, test-only):** surviving mutation
  `derive_roster_count → len(manifest['workloads'])` — the baseline fixture
  carries one roster entry per workload (4:4 coincidence), so no test could
  tell the two counts apart. Fix WITHOUT touching shared
  `drift_test.valid_manifest()` (112 drift tests depend on it): a new
  `TestDerivedCounts.test_roster_count_is_discriminating_against_workload_count`
  appends a non-container roster entry (`nats-hub-config-renderer`, documented
  legitimate in `archive.py:57-58`) inside the test module and asserts the
  roster count moves with the roster while the workload count stays put, and
  the report stays clean (engine checks containers ⊆ roster, never reverse —
  `drift.py:501`). Verified: the mutation now fails exactly this one test
  (`5 != 4`); suite 204 → 205 GREEN locally AND canonical docker; no-literal
  grep still zero.
- **Observations (accepted):** the closure field→axis link is by method name
  (inherent to a test-defined closure); databases count has no dedicated axis
  (folded into the jobs axis; the derivation is structural so zero-patch holds).

**M4 DONE** (implementation + two APPROVE review rounds; MINOR-1 and MINOR-2
both fixed). Suite 205/205. Next: M5 differential oracle (mandatory gate).

## M5 implementation plan (differential oracle — mandatory gate)

Audit fix #3 (`.agent/execplans/AUDIT_stg_rearchitecture_plan_20261216.md:273-281`)
and Scope item 5: the new verifier must reproduce the frozen verdicts on
historical inputs — **HALT on the current successor cluster; identical
template/render results on frozen-22 inputs; identical fail-closed negatives** —
encoding the four incident-derived fail-closed paths (revision-annotation
incident README:125-131, Gateway epoch README:154-164, `index.db` retention
README:180-183, Bot004 duplicate-token README:250-258; all four resolve to
`scripts/staging/nats-rollout-preservation/README.md`). **M6+ cannot merge
without M5 GREEN.**

### Mapping survey (verified by direct reads, 2026-12-17)

- The frozen side has NO aggregated report: every gate raises
  (`Blocked`/`SourceError`/`PlanError`/`CensusError`/`PrerequisiteError`).
  The oracle is therefore an **exception→verdict normalizer**: equivalence is
  asserted per mapped pair (blocked⇔halt, pass⇔pass) through an authored
  mapping table — the oracle's core semantic artifact.
- Offline-driveable frozen entry points (pure functions, no kubectl/node/root;
  verified by reading the code):
  - `operator_retirement.media_abort_templates(snapshot)` — `:1301-1313`:
    takes a snapshot dict; literal-22 check `:1312` (`len(result)!=22 or HUB
    not in result → fail()` → `Blocked`). THE frozen membership verdict gate.
  - `nonnats_plan.semantic(obj)` — `:83-100`: pure; revision-annotation
    exemption kind-scoped to Deployment (`:96-97`).
  - `preserve.native_message_files(manifest)` — `:35-46`: pure;
    `Blocked('rollout_native_store_changed')` on duplicate message paths.
  - `bot_migration.verify(row)` / `required(plan)` — `:23-34`: pure;
    `PrerequisiteError('bot_forward_constraint_prerequisite_failed')`;
    `capture(kube)` takes an injected kube (Mock in `bot_migration_test.py`).
  - `rollout_census.validate_snapshot(row)` / `semantic(row)` —
    `rollout_census.py:89-172`: pure/CensusError.
  - Gateway-epoch negative: driven as `source_plan_test.py:368-399` does
    (rendered-config validation → `PlanError('canonical_gateway_delegated_config_invalid')`);
    exact entry re-verified at RED.
- New side: `drift.verify(manifest, snapshot, phase)` →
  `{ok, phase, manifest_revision, verifier_version, findings}`; halt ⇔
  `ok=False`. Census-shaped snapshots are already accepted input
  (`drift_test._census_snapshot`, `TestCensusIntegration`).
- HARD GAP (verified: zero StatefulSet matches in every repo fixture): NO
  fixture anywhere represents the current live cluster (22 frozen + 3
  successors + 8 infra + 3 StatefulSets). The successor-cluster snapshot and
  the frozen-22 manifest MUST be synthesized — from the frozen CONSTANTS
  (imported, never restated) with structurally valid placeholder identities
  (uid/generation/digest values carry no verdict weight; real identities come
  from the M7 live capture). The equivalence claim is about VERDICTS, not
  identities.

### Decisions

- **D-M5-1 (scope): test-only.** New module `scripts/staging/baseline-manifest/
  oracle_test.py`; no production code, no frozen-path edit (frozen path stays
  byte-identical to master — the oracle IMPORTS frozen pure modules, never
  modifies them). Precedent: D-M4-5.
- **D-M5-2 (frozen drive): only the verified pure entry points above.** No
  kubectl, no node, no root-ownership patches in GREEN state. The
  `media_*` terminal chains needing `private_bytes`/`guard.ROOT` are EXCLUDED
  from the equivalence claim and recorded as such (their knowledge is retained
  by their own frozen tests until M11 + archive disposition).
- **D-M5-3 (verdict normalizer): per-case pairs, not global equality.** Each
  case defines `{frozen_call, frozen_expected}` and
  `{manifest, snapshot, phase, expected_codes}`; the mapping table
  `FROZEN_VERDICT_MAP` (frozen reason string ↔ drift code, or
  `no_counterpart` + retention location) is total over every verdict the
  module exercises and pinned by a closure test.
- **D-M5-4 (synthesis: import, never restate).** The frozen-22 manifest is
  built from imported constants (`operator_retirement.CORE`,
  `source_authority.IMAGE_NAMES`, `nats-known-baseline.stage_runtime`
  LEAVES/HUB/NAMESPACE/MARKER, `migrations.DATABASES`); snapshots are built
  from the same rosters mirroring `drift_test._live_entry`/`_census_snapshot`
  semantics. No cluster-count literal is written anywhere (hygiene inherited
  from M4; counts come from `len(...)` of imported rosters).
- **D-M5-5 (incident honesty).** Cases (a) revision-annotation and the
  membership verdicts are true equivalence pairs. Cases (b) Gateway-epoch,
  (c) index.db retention, (d) Bot004 have NO drift counterpart BY DESIGN
  (drift = live workload state; those are render-validation / byte-custody /
  SQL-prerequisite gates). For each: the oracle still drives the frozen gate
  to its fail-closed verdict on a historical negative (proving the knowledge
  is executable), AND the mapping table records `no_counterpart` + where the
  knowledge is retained (frozen tests until M11, archive disposition). No
  false equivalence claims.
- **D-M5-6 (divergence = finding).** If any case's expected verdict disagrees
  with actual behavior, that is a REAL finding to disposition (fix the engine
  with a red-first patch, or record the divergence + rationale) — never a
  silently adjusted expectation. The oracle's value is precisely that it can
  expose drift/engine divergence before M11.

### Case inventory (target structure)

1. `TestMembershipVerdict` (the load-bearing equivalence):
   - frozen-22 input → frozen `media_abort_templates` passes (22 templates,
     HUB present) ⇔ `drift.verify` on the frozen-22 manifest + census-mirror
     snapshot → `ok=True`, no findings.
   - current-successor-cluster snapshot (22 + 3 successors + 8 infra +
     3 StatefulSets, synthesized) → frozen `media_abort_templates` Blocked ⇔
     `drift.verify` halt via `drift_unexpected_workload` (unexpected entries
     halt regardless of class; hub record exempt via `hub.name`).
   - hub custody preserved on both sides (frozen `HUB not in result → fail()`;
     new side hub exemption matches only `hub.name`).
2. `TestIncidentRevisionAnnotation`: frozen `semantic()` exempts
   `deployment.kubernetes.io/revision` on Deployment (and NOT on
   Service/ConfigMap/StatefulSet — kind-scoped); new engine: annotations are
   absent from the snapshot contract entirely (exempt by construction) → no
   finding for a revision-bump logical state. Mapping recorded.
3. `TestIncidentGatewayEpoch`: frozen negative (strict=false / missing signer
   → `PlanError('canonical_gateway_delegated_config_invalid')`) driven on a
   historical negative input; `no_counterpart` recorded.
4. `TestIncidentIndexDbRetention`: `preserve.native_message_files` fail-closed
   on duplicate message paths + the sha-flip retention negative at the
   caller level (operator_reset_test pattern, re-verified at RED);
   `no_counterpart` recorded (byte custody ≠ workload drift; drift covers PVC
   binding).
5. `TestIncidentBot004`: `bot_migration.verify` rejects
   duplicate-token-groups/dirty/out-of-range; `required(plan)` filename
   gating; fully offline pure drive. `no_counterpart` recorded.
6. `TestMappingTable`: `FROZEN_VERDICT_MAP` is total over every verdict the
   module exercises; every entry carries either a drift code or
   `no_counterpart` + retention location; no orphans.
7. `TestFailClosedNegatives`: historical-shape negatives through the new
   engine (duplicate snapshot workload → `DriftError`
   `drift_snapshot_duplicate_workload`; malformed image →
   `drift_snapshot_bad_image`; unknown phase → `DriftError`), mirroring the
   frozen exception dialect through the normalizer.

### Execution notes

- Cross-package import: `oracle_test.py` adds the frozen package dir to
  `sys.path` RELATIVE to `__file__` (works local + canonical docker `/work`
  mount). RED-phase probe: import each frozen pure module and check for
  import-time side effects; isolate any that have them.
- TDD status expectation (honest, per M4 precedent): test-only milestone —
  RED = module did not exist; any case that fails after wiring is a D-M5-6
  finding, not a test bug, until dispositioned.
- Suite: 205 → 205+N (N = oracle tests) GREEN locally AND canonical docker
  `--network none`.

Risks/rollback: additive (one new test module); rollback = delete
`oracle_test.py`. No cluster access, no node mutation, no Stage-B/C commands.
Residual (recorded, not hidden): the oracle proves verdict equivalence on
SYNTHESIZED historical inputs (no live-cluster fixture exists); real-input
equivalence is re-proven by the M7 read-only dry run against the live census
before any cutover.

## M6 implementation plan (waiver mechanism — strict anti-sprawl)

Requirements source: "Waiver design (anti-sprawl — all required)" below,
audit section C (AUDIT:202-242, seven rules), ExecPlan schema block
(`waivers` entry), Detailed Steps item 8 (RED→GREEN including the mandated
negatives "data constraint is not waivable" and "waiver cannot admit a
workload"). M5 gate GREEN ⇒ the mandatory-gate condition for M6 is met.

### Fact base (verified by direct reads, 2026-12-17)

- Loader validates waiver SHAPE only (loader.py:539-552): exact keys
  {subject, field_path, digest, expiry, signer}; subject/field_path/signer
  non-empty strings; digest = BARE 64-lowercase-hex (loader.py:48
  `_HASH64_RE`); expiry = RFC3339 with tz designator (loader.py:50-52).
  NO waiver semantics exist anywhere (drift.py has zero waiver handling —
  grep-verified).
- Digest format split (pins D-M6-5): manifest container digests carry the
  `sha256:` prefix (loader.py:47 `_CONTAINER_DIGEST_RE`; drift_test
  fixtures); live digests in findings are re-prefixed by `_split_image`
  (drift.py:335-349 returns `'sha256:' + hex`); the waiver digest is BARE.
  Waiver matching MUST normalize across the two formats.
- Finding shape (drift.py:455-463): {code, severity, workload, field,
  expected, observed}; `workload=None` for global findings; `field=None`
  for drift_namespace_mismatch, drift_marker_name_mismatch,
  drift_marker_uid_mismatch, drift_workload_missing,
  drift_unexpected_workload.
- Waiver-reachable never-waivable codes (subject+field_path matchable):
  drift_pvc_mismatch (field=pvc|name|uid|claimName), drift_uid_mismatch
  (field=uid), drift_manifest_image_roster_mismatch (field=image_roster).
  The remaining never-waivable codes are STRUCTURALLY unreachable for a
  waiver: their findings carry workload=None or field=None, while waiver
  subject/field_path are loader-enforced non-empty strings. Tests pin both
  the dynamic rejection and the structural unreachability.
- Timestamps: `datetime.fromisoformat` parses the loader regex form on
  py3.12 (Z/t designators, optional fraction, ±HH:MM offsets).

### Decisions

- **D-M6-1 (scope): two NEW modules** `waivers.py` + `waivers_test.py`.
  drift.py/loader.py UNTOUCHED (protect the 221-test suite, the M2
  report/finding key pins in drift_test.py, and the M5 oracle imports).
  Pure entry `waivers.evaluate(manifest, report, *, now)` — explicit
  clock input (tz-aware datetime), no wall-clock read inside. Dialect
  mirrors M2: `WaiverError(reason, message)` for input-contract violations
  ONLY; every policy outcome is a verdict, never an exception.
- **D-M6-2 (cap): counts ALL listed waivers.** len(manifest['waivers']) >
  WAIVER_CAP (=2) ⇒ verdict 'blocked', reason 'waiver_cap_exceeded', NO
  waiver applied (all-or-nothing), every listed waiver carries status
  'rejected' + reason 'cap_exceeded' in the ledger. Strict anti-sprawl
  reading of audit rule 2; the alternative (count only unexpired waivers)
  considered and REJECTED — an expired waiver still consumed review
  attention, and forcing the cap budget to be spent on LIVE waivers is the
  point. Exceeding the cap forces a re-baseline (waivers die there,
  D-M6-7), never a third waiver.
- **D-M6-3 (statuses): applied | expired | unused | rejected** — one per
  listed waiver, manifest order, all-or-nothing: a waiver suppresses its
  FULL match set or nothing; a rejection or cap breach is global (verdict
  'blocked', ok=False) regardless of findings.
- **D-M6-4 (never-waivable set + dynamic rejection):**
  NEVER_WAIVABLE = every `drift_manifest_*` code (prefix rule — future
  manifest-internal codes are auto-covered, fail-closed),
  every `drift_marker_*` code (prefix), plus exact {drift_namespace_mismatch,
  drift_pvc_mismatch, drift_workload_missing, drift_unexpected_workload,
  drift_uid_mismatch} (audit rule 5 data-preservation + ExecPlan :527-533 +
  rule 6 admission boundary). REJECTION IS DYNAMIC: a waiver whose
  (subject, field_path) matches any HALT finding whose code is
  never-waivable ⇒ status 'rejected' (reason 'never_waivable'), verdict
  'blocked' — regardless of digest value: the attempt to waive
  data/identity/admission scope is itself the violation and must be visible.
  Rejection PRECEDES expiry (a policy violation stays visible after the
  waiver dies). Static field-path rejection considered and rejected
  (over-reach: a never-matching waiver is harmless sprawl, handled by the
  cap + ledger visibility).
- **D-M6-5 (matching + digest normalization):** a waiver APPLIES only to
  findings with severity halt AND workload == subject AND field ==
  field_path AND normalize(observed) == digest AND code never-waivable ==
  False. normalize = strip an optional case-insensitive `sha256:` prefix,
  lowercase; the waiver digest is defensively re-validated as bare
  64-lowercase-hex (WaiverError otherwise, mirroring loader). EXPECTED
  NEVER MATCHES: the waiver pins the exact OBSERVED (live) deviation —
  pinning the manifest/expected digest would waive every digest value for
  that field, i.e. exactly the class waiver audit rule 4 forbids. Honest
  consequence (CORRECTED after review round 1; the first draft overstated
  it): a waiver can apply to ANY finding code whose observed value is a
  bare 64-hex digest after normalization — in practice drift.py only
  produces such observed values for drift_digest_mismatch, but a
  hand-built report with e.g. drift_image_mismatch carrying a bare
  64-hex observed ref is also waiver-matched (the matching path rejects
  only via the never-waivable set, never by code). Waivers against
  non-never-waivable codes whose observed values are not digests
  (replicas, not_ready, container_set) are well-formed but permanently
  'unused' — visible in the ledger and cap-counted, which is the intended
  anti-sprawl pressure.
- **D-M6-6 (expiry):** expired iff now > expiry (valid AT equality — audit
  rule 3 bounds the expiry instant, not the comparison side). Expired
  waivers never apply (a matching expired finding stays a finding) and
  never reject; status 'expired'. Check order per waiver: (1) never-waivable
  match → rejected; (2) expired → expired; (3) digest match → applied;
  (4) else unused.
- **D-M6-7 (consume-on-rebaseline = statelessness):** the engine holds NO
  state; "consumption" is structural — a waiver is consumed by exactly one
  baseline revision because the next re-baseline emits `waivers: []`
  (M7 handoff, recorded here: the M7 re-baseline tooling MUST emit an empty
  waiver list and the re-baseline diff MUST show every consumed waiver).
  Purity pinned by tests: identical inputs ⇒ identical outputs; inputs not
  mutated (deep comparison); no module-level mutable state.
- **D-M6-8 (signer trust boundary):** signer identity is CARRIED through to
  the ledger (audit rule 7 visibility); signature VERIFICATION is
  ceremony-side (M11) — the engine performs no cryptography. Recorded, not
  implemented.
- **D-M6-9 (verdict composition):** any rejected waiver OR cap breach ⇒
  verdict 'blocked', ok=False, reason 'waiver_rejected' /
  'waiver_cap_exceeded'. Otherwise: remaining findings = report findings
  minus those suppressed by applied waivers (waivers are evaluated against
  HALT findings only — track findings always pass through untouched); ok =
  no halt-severity finding remains; verdict = 'pass' / 'halt'.
- **D-M6-10 (visibility ledger):** result = {ok, verdict, phase,
  manifest_revision, waiver_verifier_version, findings, waived, waivers,
  reason}; the ledger lists EVERY listed waiver exactly once, manifest
  order: {index, subject, field_path, digest, expiry, signer, status,
  reason}; `waived` mirrors the suppressed findings (same sort order as the
  report); `reason` non-null iff blocked. Every verify output (M8 runner
  composition) lists the ledger; the re-baseline diff (M7) shows it —
  audit rule 7 full visibility.
- **D-M6-11 (admission boundary structural + pinned):** workload_missing /
  unexpected_workload findings carry field=None, so no waiver can match
  them by construction. The mandated negative is pinned with a well-formed
  waiver aimed at an unexpected workload ⇒ 'unused', finding stands,
  verdict 'halt'. New workloads are manifest changes, never waivers.

### Contract under test (new modules)

- waivers.py surface: WAIVER_CAP, NEVER_WAIVABLE classification
  (`is_never_waivable(code)`), WaiverError, `evaluate(manifest, report,
  *, now)` → result dict (D-M6-10). Defensive input re-validation (manifest
  dict with a 'waivers' list; report dict with well-formed 'findings'
  list; per-waiver shape re-check mirroring loader; `now` tz-aware
  datetime) raising WaiverError with stable snake_case reason tokens
  (`waiver_input_*` / `waiver_bad_*`), mirroring the DriftError pattern.
- waivers_test.py classes: TestNeverWaivable (pvc rejection = mandated
  "data constraint not waivable"; uid rejection; roster-mismatch rejection;
  marker/namespace/unexpected structural unreachability), TestWaiverCap
  (three listed ⇒ blocked + none applied; two listed ⇒ honored; cap counts
  expired waivers), TestExpiry (expired digest waiver ⇒ not applied +
  'expired'; equality boundary valid; rejection precedence over expiry),
  TestMatching (applied digest waiver suppresses its finding ⇒ 'pass';
  wrong digest ⇒ 'unused' + 'halt'; normalization: prefixed finding digest
  vs bare waiver digest; track findings never waived),
  TestAdmissionBoundary (mandated negative), TestPurity (idempotence + no
  mutation + `now` required keyword), TestVisibility (ledger total/order/
  signer carried; `waived` mirrors suppressed), TestInputContract
  (WaiverError tokens for malformed manifest/report/waiver/clock).

### TDD + review

RED first (waivers_test.py against the absent module — import failure is
the RED evidence, M4/M5 precedent), GREEN, suite grows past 221, hygiene
gates (zero cluster-count literals 16/45/19/18/22 in the new modules,
frozen-path diff empty, no `__pycache__`, canonical docker with
PYTHONDONTWRITEBYTECODE=1), then two fresh adversarial review rounds with
mutation probes on temp copies, disposition commits, TT checkpoint.

Risks/rollback: additive (two new modules); rollback = delete
`waivers.py` + `waivers_test.py`. No cluster access, no node mutation, no
Stage-B/C commands. Residual (recorded, not hidden): waiver semantics are
proven against SYNTHESIZED findings/reports (same honesty posture as M5);
real-waiver usage begins only after M7 candidate-manifest review, and every
live waiver is cap-counted, ledger-visible, and dies at the next re-baseline.

## M7 implementation plan (re-baseline tooling — pure capture + candidate manifest + diff)

Scope: NEW modules `capture.py` + `capture_test.py` in
`scripts/staging/baseline-manifest/`. Additive; touches no existing module.
Split into (a) tooling code PR and (b) a read-only dry-run evidence step.
M7 produces the candidate manifest v1 and the human-reviewed diff artifact
dispositioning every delta between the frozen baseline and the live
successor cluster.

### Fact base (live read-only shape probe, 2026-12-17)

Probe: read-only `kubectl get -o json` via ssh (pmd), STAGING claim held
(`4fec503c`, phase=deploy). Verified shapes ground the parser (M1 discipline
"real data shapes verified"):

- Marker ConfigMap `voice-nats-generation`: uid `cbafb90c-…`, rv `4817027`;
  `data` carries FIVE keys: `dataPVC`, `generation`, `knownRolloutOperation`,
  `phase`, `previousGeneration`. The engine contract (manifest + snapshot)
  requires EXACTLY `{knownRolloutOperation, generation, dataPVC}` — the
  capture tool must project (drop `phase`, `previousGeneration`); passing the
  raw five would trip `baseline_manifest_bad_keys` /
  `drift_snapshot_unknown_field`.
- 33 Deployments: 22 at `spec.replicas=0` (21 cohort + hub
  `voice-nats-pvc-candidate`), 3 successors at rep 1 (`voice-admin`
  `e84f2e89…`, `voice-gameintegration` `df5a0457…`, `voice-p3-principal-jwks`
  `d71f4f29…`), 8 infra at rep 1 (`nats-exporter`, `postgres-exporter`,
  `redis-exporter`, `voice-clamav`, `voice-federation`,
  `voice-gateway-principal-public`, `voice-livekit`, `voice-redis`).
- rep-0 status keys are exactly `{conditions, observedGeneration}` (no
  replica ints); rep-1 carry `{availableReplicas, conditions,
  observedGeneration, readyReplicas, replicas, updatedReplicas}`. Census
  evidence confirmed.
- 3 StatefulSets, all `spec.replicas=1`: `voice-postgres` (vct `pgdata`),
  `voice-clickhouse` (vct `chdata`), `voice-minio` (vct `data`).
- Follow-up status probe (probe3, same claim): live StatefulSet status keys
  are `{availableReplicas, collisionCount, currentReplicas, currentRevision,
  observedGeneration, readyReplicas, replicas, updateRevision,
  updatedReplicas}` — this k3s DOES report `updatedReplicas` (=1) and
  `currentReplicas`, and does NOT report `fullyLabeledReplicas`. The engine's
  uniform readiness mirror (checks `updatedReplicas`/`readyReplicas`/
  `availableReplicas`) is therefore satisfied by the live STS shape; no
  permanent `drift_not_ready` track findings. Test fixtures mirror this
  grounded shape.
- PVCs carry NO ownerReferences; the StatefulSet PVC is found by the
  `{vct}-{sts}-0` naming convention — live: `pgdata-voice-postgres-0`,
  `chdata-voice-clickhouse-0`, `data-voice-minio-0`, all Bound.
- Image forms (three, all present live): (a) digest-only
  `ghcr.io/poryadok/voiceroot/<name>@sha256:<hex>`; (b) tag+digest
  `ghcr.io/poryadok/voiceroot/minio:<tag>@sha256:<hex>` — snapshot
  `_split_image` REJECTS a tag before `@` (`drift_snapshot_bad_image`), so
  the tag must be stripped; (c) tag-only `postgres:16-alpine`,
  `clickhouse/clickhouse-server:24.8-alpine` — no digest in the spec at all;
  the digest must be resolved by the caller (read-only: pod
  `containerStatuses[].imageID` or node image store).
- Sampled workloads have empty `initContainers` (the engine snapshot contract
  has no initContainers field anyway; recorded observation only).

### Decisions

- **D-M7-1 (pure tooling):** `capture.py` performs NO cluster I/O — no
  subprocess, kubectl, network, or frozen-path imports. It consumes an
  in-memory capture document (D-M7-2) and returns snapshot / candidate
  manifest / diff. Cluster access lives in the dry-run script (separate
  artifact, read-only, run under the held STAGING claim). Rationale:
  testability + reviewability; decoupling from frozen paths archived LAST
  (M11); mirrors the M5/M6 purity discipline.
- **D-M7-2 (capture document):** exact keys
  `{namespace, marker, deployments, statefulsets, pvcs, resolved_images}`:
  `marker` = raw ConfigMap JSON object; `deployments`/`statefulsets`/`pvcs` =
  raw kubectl List objects (`{items: [...]}`); `resolved_images` = map
  raw-spec-image-string → `'<ref>@sha256:<64hex>'` covering every tag-only
  image (D-M7-4c). `namespace` must equal `loader.NAMESPACE` (engine-fixed;
  mismatch → fail-closed). Any shape violation → `CaptureError`
  (`capture_input_*` tokens); the tool never guesses or defaults.
- **D-M7-3 (marker projection):** snapshot.marker and manifest.marker data
  keep EXACTLY `{knownRolloutOperation, generation, dataPVC}`; live extras
  (`phase`, `previousGeneration`) are dropped by projection. Any of the three
  missing/empty/non-string → fail-closed. The marker must be the raw
  ConfigMap object: `kind == 'ConfigMap'` is required (a Secret-shaped or
  kind-stripped object fails `capture_input_bad_marker`) — review round 1 F8.
- **D-M7-4 (image normalization):** per container spec image string:
  (a) `<ref>@sha256:<hex>` → pass through; (b) `<ref>:<tag>@sha256:<hex>` →
  strip the tag (snapshot and manifest both carry the tag-free ref);
  (c) tag-only → look up `resolved_images`; unresolved →
  `capture_unresolved_image` (fail-closed — the tool never fabricates a
  digest). Snapshot container `image` = `'<ref>@sha256:<hex>'`; manifest
  container = `{name, image: <ref>, digest: 'sha256:<hex>'}` (loader
  `_CONTAINER_DIGEST_RE` shape).
- **D-M7-5 (snapshot entry):** one entry per Deployment/StatefulSet/DaemonSet
  item: `kind` (must be in `loader.WORKLOAD_KINDS`) pinned by the LIST
  position — the item's own `kind` field is validated against it and a
  mismatch fails closed (`capture_input_bad_workload`; review round 1 F4),
  `name`/`uid` from
  metadata, `replicas` = explicit `spec.replicas` int ≥ 0 (NO defaulting —
  snapshot contract), `generation` = `metadata.generation`,
  `observedGeneration` + the three status ints = `None` when absent (rep-0
  shape is legitimate). `containers` = `spec.template.spec.containers` only
  (initContainers are outside the engine contract; duplicate container names
  → fail-closed). `pvc`: StatefulSet with `volumeClaimTemplates` → resolve
  ordinal-0 PVC `'{vct}-{name}-0'` from `pvcs`; absent or phase ≠ Bound →
  `capture_pvc_missing`; record `{name, uid, claimName}` (name == claimName).
  Deployment/DaemonSet → `pvc = None`.
  Review round 1 dispositions (F2/F3): generation/observedGeneration and the
  three status ints must be non-negative integers or null (negatives fail
  `capture_input_bad_workload`, matching `drift._require_int_or_none`);
  duplicate workload `(kind, name)` across the two lists →
  `capture_input_duplicate_workload`; duplicate PVC names →
  `capture_input_duplicate_pvc`.
- **D-M7-6 (classification is caller data, fail-closed):** `build_candidate`
  takes a `baseline` data record with exact keys
  `{cohort, successor, infra, hub, image_roster, actor_roster, leaf_roster,
  proof_requirements, migration, consumer_contract, evidence_policy, review,
  revision, supersedes}` plus OPTIONAL `lifecycle_overrides` (per-workload
  lifecycle map) and `expected_image_roster_size` (int). `cohort`/
  `successor`/`infra` are explicit name lists; every captured workload
  (except hub, D-M7-7) must appear in EXACTLY one list; unclassified or
  double-listed → `capture_unclassified_workload` (the tool never guesses
  class; pinning class is the human decision the diff artifact reviews).
  Class→severity stays engine-owned (`drift._CLASS_SEVERITY`). Lifecycle:
  class-level defaults cohort `{ceremony_replicas: 0, steady_replicas: 0}`
  (frozen-retired state pinned as data), successor `{1, 1}`, infra `{1, 1}`,
  overridable per workload. Live census agrees with the defaults (probe:
  cohort rep-0, successor/infra rep-1); any future mismatch is a diff row for
  human review, never a silent pass.
- **D-M7-7 (hub custody):** the hub Deployment appears in the SNAPSHOT (it is
  live) but is EXCLUDED from `manifest.workloads` (custody record; drift
  exempts it via `hub.name`; `_consistency_findings` hub-collision check).
  The hub MUST be present in the capture document: absence fails closed
  (`capture_hub_missing`, review round 1 F7 — otherwise a capture missing the
  hub would verify clean while the custody target was gone). EVERY snapshot
  entry carrying the hub name must be `kind == 'Deployment'`: a non-Deployment
  entry under the hub name (or an extra one beside the Deployment) fails
  closed (`capture_hub_kind_mismatch`, review round 2 N1 — the drift hub
  exemption is name-only, so the capture tool owns the kind check).
  The `hub` record (name/claim/pv/security) passes through from baseline.
  `hub.name` colliding with any class list or a captured workload →
  fail-closed.
- **D-M7-8 (rosters):** `image_roster` from baseline. All three rosters are
  type-checked at baseline validation (list of non-empty strings; review
  round 1 F6). Pre-check mirroring
  drift D-M3-1: every manifest container under `archive.REGISTRY_PREFIX` must
  have its bare name in the roster (else `capture_image_not_in_roster`);
  foreign images (postgres/clickhouse/minio refs) are exempt; roster superset
  tolerated. Optional `expected_image_roster_size`: when present, equality is
  enforced — this is where the roster==24 content invariant (archive.py:59-63,
  "enforced by the M7 live capture") is honored WITHOUT a cluster-evolving
  constant in code: the count lives in the dry-run data record. `leaf_roster`
  ⊆ `actor_roster` and proof-key ⊆ actor checks stay loader/drift-owned.
- **D-M7-9 (generated_from + lineage):** `capture_digest` = sha256 over the
  canonical JSON of the capture document (`sort_keys=True,
  separators=(',',':'), allow_nan=False` — rollout_census canonicalization
  precedent); `captured_at` caller-supplied and ENFORCED canonical
  UPPERCASE-Z by the tool itself
  (`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$`,
  stricter than the loader's superset — the M6 expiry-dialect lesson applied
  proactively; review round 1 F10; review round 2 N2: explicit `[0-9]`
  classes, so unicode-digit lookalikes are rejected here, not deferred to
  the loader gate — Python `\d` matches them);
  `source_sha` caller-supplied (git sha40, loader-gated); `verifier_version` =
  `CAPTURE_VERIFIER_VERSION = '0.1.0'` (the capture tool's own version; the
  drift report keeps its own `1.0.0`). `revision`/`supersedes` from baseline
  (loader lineage rules apply).
- **D-M7-10 (waivers + review):** candidate ALWAYS emits `waivers: []`
  (M6 consume-on-rebaseline handoff, D-M6-7). `review`
  `{reviewer, evidence, gis_provenance_ref}` from baseline; the GIS ref
  points at the owner-written provenance record (operation `d859e8ed8238`),
  which COEXISTS and is never replaced by the first re-baseline (audit D).
- **D-M7-11 (loader gate):** the candidate is validated with
  `loader._validate` (package-internal, same pattern as drift importing
  loader) before being returned — an invalid candidate raises
  `capture_manifest_invalid` wrapping the ManifestError reason. The dry run
  additionally round-trips: YAML dump → `loader.load_manifest` (public path)
  → deep-compare.
- **D-M7-12 (diff):** `diff_manifests(reference, candidate)` → deterministic
  list of `{op: added|removed|changed, path, before, after}` sorted by
  (op, path); `reference=None` → first-run mode (everything added). Covers
  workload add/remove, class, lifecycle, uid, containers (name/image/digest),
  pvc, marker, each roster, generated_from, revision, supersedes, waivers,
  review. Pure; no clock; no I/O. The dry run runs
  `diff_manifests(frozen_reference, candidate_v1)` and dispositions EVERY row
  in the artifact (3 successors carrying GIS evidence, 8 infra, 3
  StatefulSets, marker/PVC identity) — that artifact is the human review.
- **D-M7-13 (error dialect):** `CaptureError` with stable tokens:
  `capture_input_*` (shape), `capture_unclassified_workload`,
  `capture_unresolved_image`, `capture_pvc_missing`,
  `capture_image_not_in_roster`, `capture_image_roster_size_mismatch`,
  `capture_input_duplicate_workload`, `capture_input_duplicate_pvc`,
  `capture_hub_missing`, `capture_hub_kind_mismatch`,
  `capture_manifest_invalid`. Deterministic
  messages; no timestamps in messages (determinism).

### Contract under test (new module `capture_test.py`)

RED-first against the absent `capture.py` (import failure is the RED
evidence, M4/M5/M6 precedent). Test classes:

1. `TestCaptureDocumentShape` — exact keys; namespace mismatch; marker
   projection (five live keys → three; missing/empty → fail); List shapes.
2. `TestImageNormalization` — three live forms (digest-only, tag+digest,
   tag-only via resolved_images); unresolved tag-only → fail; tag stripped
   in both snapshot and manifest; digest regex shape.
3. `TestSnapshotAssembly` — rep-0 (no status ints → None) vs rep-1 (all
   five); explicit replicas (missing spec.replicas → fail, no default);
   duplicate container name → fail; STS PVC resolution by convention
   (missing/unbound → fail); Deployment pvc=None; kind guard.
4. `TestClassification` — cohort/successor/infra partition; unclassified →
   fail; double-listed → fail; hub exclusion + collision → fail; lifecycle
   defaults + overrides.
5. `TestCandidateManifest` — loader-valid end-to-end (fixture mirrors the
   live census: 21 cohort + 3 successor + 8 infra + 3 StatefulSets + hub);
   waivers == []; review passthrough; roster pre-check (foreign exempt;
   missing bare name → fail); expected_image_roster_size enforcement;
   generated_from shapes (digest determinism, sha40, uppercase-Z).
6. `TestDiff` — added/removed/changed rows; sorting; first-run mode; purity
   (identical inputs → identical outputs; inputs unmutated).
7. `TestRealInputEquivalence` (synthesized census document grounded on the
   probe shapes) — `drift.verify(candidate, snapshot, 'steady')` → ok=True,
   no findings; mutated snapshot → halt (discriminating); candidate
   round-trips through YAML → `loader.load_manifest`.

### TDD + review

RED first, GREEN, suite grows past 278, hygiene gates (zero cluster-count
literals 16/45/19/18/22 in the new modules — INCLUDING comments, so test
prose says "frozen cohort" not the count token; frozen-path diff empty; no
`__pycache__`; canonical docker with PYTHONDONTWRITEBYTECODE=1), two fresh
adversarial review rounds with mutation probes on temp copies, disposition
commits, TT checkpoint. Then the dry run (read-only, claim held): assemble
the capture document on the node, run the tool, emit candidate v1 + frozen
reference + diff artifact, attach to the TT card as evidence.

Risks/rollback: additive (two new modules); rollback = delete
`capture.py` + `capture_test.py`. No node mutation; no Stage-B/C commands;
the dry run is read-only `kubectl get` under the held claim. Residual
(recorded): the candidate's non-capture fields (consumer_contract digest,
evidence_policy, migration jobs, hub claim/pv/security, rosters) come from
the dry-run baseline record assembled from live read-only capture + frozen
references — the dry-run artifact must cite their sources row by row; the
tool validates shapes, not their provenance.

### M7 implementation record (RED→GREEN, 2026-12-17)

RED: `python -m unittest capture_test` → `ModuleNotFoundError: No module
named 'capture'` (import failure of the absent module, M4/M5/M6 precedent).
GREEN: `capture.py` implemented; first full run exposed one implementation
bug (manifest container `digest` built with the `@sha256:` marker, leaking
the `@` — loader `baseline_manifest_bad_digest`), fixed in the same cycle.
Four test-side fixture defects also fixed before the first green run: STS
fixture status lacked the three status ints (probe3 then grounded the live
shape: k3s DOES report `updatedReplicas`/`currentReplicas`, NOT
`fullyLabeledReplicas`); `test_extra_workload_halts` appended a raw kubectl
item instead of a parsed snapshot entry; a first-run-mode assertion compared
a list to a set; the loader-gate test used a baseline violation that is a
drift consistency check rather than a loader check (replaced with
`revision=0`). Suite: 360/360 local AND canonical docker
(`PYTHONDONTWRITEBYTECODE=1`, `--network none`); hygiene gates clean
(frozen-path diff empty; zero `\b(16|45|19|18|22)\b` in both new modules;
no `__pycache__`). Commit `a9bba78c1d0b`, pushed.

### M7 review round 1 (fresh adversarial, 31 mutation probes): APPROVE

Method: fresh read-only auditor; full read of both M7 files + the plan +
loader/drift/archive contracts; 31 mutation probes and 30 edge-case probes
on temp copies (`m7_review_r1`); canonical docker re-run; hygiene gates
re-verified independently. Result: **APPROVE** — all D-M7-1..13 implemented
as specified; 23/30 mutations caught (1 equivalent mutant, 6 real test
gaps); no blocker/major findings.

Disposition (applied in the disposition commit, D-M7 decisions amended
above):
- F1 (minor): `build_candidate` docstring no longer promises "raises only
  CaptureError" for hand-rolled inputs; the internal-contract precondition
  (parse_snapshot output + validated baseline) is now explicit.
- F2 (minor): `_int_or_none` rejects negative generation/observedGeneration/
  status ints (aligns with `drift._require_int_or_none`); tests added.
- F3 (minor): fail-closed duplicate guards — `capture_input_duplicate_workload`
  (kind,name) and `capture_input_duplicate_pvc`; tests added.
- F4 (minor): item `kind` validated against the list position
  (`capture_input_bad_workload`); the plan-promised kind-guard test added.
- F5 (minor): six coverage gaps closed with focused tests — malformed digest
  hex; canonical-digest form pinned byte-exactly + NaN rejection;
  registry:port image forms (tag strip preserves ports); manifest↔snapshot
  PVC non-aliasing; `capture_digest`/`parse_snapshot` non-mapping guards;
  marker-name check pinned.
- F6 (minor): `image_roster`/`actor_roster`/`leaf_roster` type-checked in
  baseline validation (list of non-empty strings); tests added.
- F7 (nit, hub half): hub absence now fails closed (`capture_hub_missing`) —
  upgraded from dry-run checklist to a tool gate, because a capture missing
  the custody target would otherwise verify clean. The dataPVC↔pvcs
  cross-check stays a dry-run checklist item.
- F8 (nit): marker must carry `kind: 'ConfigMap'`; tests added.
- F9 (nit): `diff_manifests` docstring records the loader-valid-input
  expectation (no behavior change; note-only finding).
- F10 (nit): first-run assertion strengthened (row set == top-level keys,
  not a tautology); `captured_at` canonical uppercase-Z ENFORCED by the tool
  (stricter than the loader superset — M6 dialect lesson applied
  proactively); sha40 delegation tests added.
- F11 (nit, plan-side): D-M7-13 token list completed
  (`capture_image_roster_size_mismatch` was already implemented per
  D-M7-8; plan list was incomplete).

Suite after disposition: 379/379 local. Dry-run checklist additions (F7
residual): the dry-run artifact must confirm the hub Deployment and the
marker `dataPVC` PVC are present and Bound in the capture document.

### M7 review round 2 (fresh adversarial, post-disposition): APPROVE

Method: second fresh read-only auditor; full re-verification of the M7
contract independently of round 1 (no trust inherited); `git show`
cross-check of every F1-F11 disposition against the current code; 13
disposition+regression mutations on temp copies (`m7_review_r2`) plus 22
adversarial probes on the new disposition paths. Result: **APPROVE** — all
11 dispositions genuinely implemented; 13/13 mutations caught (2 designed
survivors prove sole-catcher coverage); 22 adversarial probes found no
fail-open path. Two nit findings, both dispositioned in the same cycle:

- N1 (nit): hub identity was name-only — a StatefulSet (or any non-Deployment
  entry) under the hub name would slip through the name-only drift exemption.
  Fixed: every snapshot entry carrying the hub name must be
  `kind == 'Deployment'`, else `capture_hub_kind_mismatch` (D-M7-7 amended;
  D-M7-13 token list completed). Two tests added (hub-as-StatefulSet; dual
  hub entries).
- N2 (nit): `\d` in `_CANONICAL_TIMESTAMP_RE` matches unicode digits
  (Python default), so unicode-digit lookalike stamps would have been
  accepted by capture AND by the loader's own `\d`-based superset regex.
  Fixed: explicit `[0-9]` classes in the capture regex (D-M7-9 amended);
  the loader gate is unchanged (frozen-equivalent engine discipline). Test
  case added to the canonical-timestamp loop.

Suite after N1/N2 disposition: 381/381 local AND canonical docker
(`PYTHONDONTWRITEBYTECODE=1`, `--network none`); hygiene gates clean
(frozen-path diff empty; zero `\b(16|45|19|18|22)\b` in both M7 modules;
no `__pycache__`). M7 code PR now has two APPROVE rounds → ready for the
M7b dry run.

### M7b dry-run record (read-only, claim held, 2026-12-17)

Procedure: re-ran the capture-document probe on the node under the held
STAGING claim (`4fec503c…`, window `584fc3f8…`, state=held re-verified this
session): resolved=9, unresolved=0 → `capture_doc.json` (218592 bytes). The
baseline record v1 was assembled locally from the live capture + frozen
references — every field cited row by row (`baseline_record_v1.json`; the
tool validates shapes, not provenance — M7 risks note). Ran
`capture.capture()` with `source_sha=4842501b2136…` and `captured_at` =
capture-document mtime canonicalized to UTC Z (`2026-12-17T08:58:31Z`).

Candidate v1: revision 1, supersedes null, 35 workloads (21 cohort + 3
successor + 11 infra; hub = custody, never a workload), marker projected to
the 3-key engine contract, image_roster 26 (25 live + renderer), actor 19 /
leaf 18, proof_requirements 19×4, migration.databases 16 / jobs [] (recorded
gap), consumer contract 15 streams / 42 pairs from `deployed-contract.json`
with PROVISIONAL digest `MEDIA_ABORT_ACTIVE` (live JetStream re-verification
deferred to M8), evidence_policy {} (recorded gap — root-owned node files →
M11), waivers [], review block with `gis_provenance_ref
owner-record:d859e8ed8238` (coexists, NOT replaced).

Equivalence re-proven on REAL inputs (closes the HARD GAP — no fixture
represents the live cluster):
- `drift.verify(candidate, snapshot, 'steady')` → ok=True, findings=[]
  (verifier 1.0.0, revision 1); ceremony + scaled observations also clean.
- 5 snapshot mutation probes ALL halted with expected halt codes:
  `drift_digest_mismatch`, `drift_replicas_mismatch`,
  `drift_marker_data_mismatch`, `drift_workload_missing`,
  `drift_uid_mismatch`; pristine re-verify clean afterwards.
- YAML round-trip through `loader.load_manifest` identical.
- Dry-run checklist 39/39 pass, including the F7 residuals: hub Deployment
  present; marker `dataPVC` PVC present AND Bound; hub jsdata claim == marker
  dataPVC; PV == `pvc-cca61497…`; hub security == frozen `stage_runtime.py:
  33-38` (verified identical live).

Digest cross-check (evidence): live capture vs TT STAGING observed.images
(operation 17, 2026-12-15T21:26:22Z): 23/23 byte-identical, 0 mismatched.
Recorded gaps (not drift): `voice-federation-federation` and
`voice-minio-minio` have no op-17 entries (added after the observation
window); `voice-p3-principal-jwks` runs a foreign nginx image. The
ExecPlan:1439 digest prefixes are census-time snapshots superseded by the
op-17 observation.

Diff dispositioning: every delta vs frozen-22 dispositioned row by row
(`diff_dispositions_v1.json`): cohort rep-0 = frozen CORE+web+developer-
portal (ExecPlan:692); successors/infra admitted via manifest (never
waivers — waiver design #6); the intra-generation PVC drift is exactly why
the hub claim is captured live; roster +federation +minio +renderer;
jobs/evidence/contract-digest gaps recorded. Five artifacts attached to the
TT card `OPS-STG-SUCCESSOR-ADMISSION-R1-V1`: candidate_manifest_v1.yaml,
baseline_record_v1.json, dryrun_checklist_v1.json, equivalence_report_v1.json,
diff_dispositions_v1.json. No repo code changed; no cluster mutation; no
Stage-B/C commands.

Next: M8 runner (the live JetStream contract check replaces the provisional
digest; hub custody verification lands here per D-M2-4).

## M8 implementation plan

Scope decision (recorded before code, per TDD workflow): M8 lands the
**pure verification module** `scripts/staging/baseline-manifest/baseline_runner.py` +
`baseline_runner_test.py`. It is repo code only — no node ops, no Stage-B/C commands,
no cluster mutation. The frozen `stage-b-runner.py` node mechanics (root
lock, ACL pin, code-binding check, apply loop) stay frozen until M11 owner
ceremony; M8 supplies the new-verifier functions and the terminal receipt
builder the migrated runner will bind to (audit S4: generalize the
receipt/READY literals; S8: contract change remains a root ceremony).

Honest boundary: the cluster is HALT (hub + cohort replicas=0; JetStream not
running) and the live `active-contract.json` / evidence files are root-owned,
so the live contract and evidence feeds are M11 owner ceremony inputs. The
manifest `consumer_contract.digest` stays PROVISIONAL (MEDIA_ABORT_ACTIVE)
until then — recorded, not hidden. Hub custody IS live-verifiable now
(read-only, STAGING claim held): the M7b `capture_doc.json` is the input.

Docs sources: ExecPlan step 10 (line ~232), D-M2-4 (line ~560), M3 archive
rows 7/8/9 (consumer_contract / hub / evidence_policy deferrals), audit S4/S8,
`archive.py` ARCHIVE_INVENTORY deferral strings, frozen custody structure
`nats-known-baseline/stage_runtime.py:26-47` (`selected_store_descriptor`),
frozen runner receipt `stage-b-runner.py:336-424` (terminal receipt binds
MEDIA_ABORT_ACTIVE; M8 receipt binds manifest revision instead).

Location: `scripts/staging/baseline-manifest/baseline_runner.py` +
`baseline_runner_test.py` (same package; imports `capture`, `drift`,
`loader`). Naming refinement (recorded during RED): the module was
planned as `runner.py`, renamed because the frozen
`nats-rollout-preservation/` directory ships its own `runner.py` +
`runner_test.py` and `oracle_test.py:84-87` puts that directory first on
`sys.path` — an unprefixed name resolves order-dependently (a combined
suite run would silently execute the frozen `BootstrapAuthorityTests`
instead of the new tests). Discovered via the combined-run count
mismatch (383 ≠ 381+33) before any commit.

Public API (pure functions; raise NOTHING except `RunnerError`, which is for
input-contract (shape) violations only — every value mismatch is a FINDING):

- `RUNNER_RECEIPT_SCHEMA = 'voice-staging-baseline-terminal-receipt-v1'`.
- `RunnerError(reason, message)` — stable snake_case `.reason`; mirrors
  `drift.DriftError` / `loader.ManifestError` dialect.
- `verify_hub_custody(manifest, doc) -> verdict` over the RAW capture
  document (snapshot entries drop volumes/securityContext and carry pvc=None
  for Deployments — `capture.py:_parse_workload`; custody needs the raw k8s
  objects). Checks, all halt-severity findings, mirror the M7b checklist +
  `stage_runtime.py:26-47`:
  1. hub Deployment (name == `hub.name`) present in `doc['deployments']`
     else `runner_hub_missing`;
  2. exactly one `jsdata`-named PVC-backed volume whose `claimName` ==
     `hub.claim` else `runner_hub_claim_mismatch` (structural single-volume
     and mount-path checks stay engine carve-outs — runner does NOT
     duplicate them, ExecPlan:699 / archive.py:130-131);
  3. PVC named `hub.claim` present in `doc['pvcs']` else
     `runner_hub_pvc_missing`;
  4. PVC `status.phase == 'Bound'` else `runner_hub_pvc_not_bound`;
  5. PVC `spec.volumeName == hub.pv` else `runner_hub_pv_mismatch`;
  6. the five manifest-carried security values — pod
     `securityContext.fsGroup`/`fsGroupChangePolicy` + `nats`-container
     `securityContext.runAsUser`/`runAsGroup`/`runAsNonRoot` — equal
     `hub.security` field-by-field else `runner_hub_security_mismatch`.
  Verdict shape mirrors the drift report: `{ok, findings}` with findings
  `{code, severity, field, expected, observed}` (no `workload` — hub is not
  a workload, D-M2-4).
- `verify_consumer_contract(manifest, active_contract) -> verdict`:
  `canonical(active_contract) == consumer_contract.digest` (canonical form =
  `operator_retirement.py:42` sort_keys compact-JSON sha256, same algorithm
  the frozen runner pins). Mismatch → halt finding
  `runner_contract_digest_mismatch` with expected/observed digests. The
  active-contract argument is the document the M11 ceremony supplies; the
  function is digest-only — it does not re-derive streams/subjects.
- `verify_evidence_policy(manifest, evidence_files) -> verdict`:
  `evidence_files` maps name → `{sha256, bytes}` (same shape as
  `evidence_policy.retained_files`). Missing name → `runner_evidence_missing`;
  sha256 mismatch → `runner_evidence_sha256_mismatch`; bytes mismatch →
  `runner_evidence_bytes_mismatch` (all halt). Empty `retained_files`
  (current manifest v1 state) is trivially satisfied — the recorded gap
  stays visible in the manifest, the runner does not invent entries.
- `build_receipt(manifest, drift_report, custody_verdict,
  contract_verdict, evidence_verdict, capture_digest, captured_at) -> receipt`:
  binds `schema=RUNNER_RECEIPT_SCHEMA`, `manifest_revision`,
  `verifier_version` (`drift.DRIFT_VERIFIER_VERSION`), the four verdicts'
  ok-flags, and provenance (`capture_digest`, `captured_at`). Pure dict
  builder; `ok` = AND of all four verdicts.
- `run(manifest, doc, phase, captured_at,
  active_contract=None, evidence_files=None) -> receipt`: orchestrator —
  `capture.parse_snapshot(doc)` → `drift.verify(snapshot)` →
  `verify_hub_custody` → contract/evidence checks when the corresponding
  argument is provided (None = not supplied by this invocation, recorded as
  `provided: false` in the verdict slot, NOT a pass and NOT a halt).
  `capture_digest` is derived inside run() via `capture.capture_digest(doc)`
  (deterministic from the doc); `captured_at` is a required parameter —
  the capture document does NOT carry it (it lives in the capture record),
  so an honest receipt cannot derive it. `ok` = AND of provided verdicts.
  Raises only `RunnerError`/`DriftError`/`CaptureError` for input bugs
  (clean split per ExecPlan:467-469: tooling bug vs cluster/manifest drift).

Red-green sequence:
1. RED: `baseline_runner_test.py` — fixtures reuse `capture_test.py`
   `baseline()`/`capture_document()` shapes. Coverage: hub custody positive
   (real M7b `capture_doc.json` structure) + each negative token above;
   contract digest match/mismatch; evidence match/missing/sha256/bytes +
   empty-trivially-satisfied; receipt binds manifest revision + verifier
   version + all verdicts + provenance; `run()` orchestration (clean doc →
   ok receipt; mutated doc → drift findings + custody verdicts propagate);
   `RunnerError` on bad inputs (non-dict manifest/doc, bad phase, missing
   hub keys). Full suite stays green except the new red tests.
2. GREEN: implement `baseline_runner.py` behavior-only (no I/O, no
   cluster, no network); refactor only if duplication appears with
   drift/waivers.
3. Verify: full suite local + canonical docker (`Ran N tests ... OK`,
   N = 381 + new); hygiene gates (frozen-paths diff vs master empty, no
   `\b(16|45|19|18|22)\b` literals in new code, no `__pycache__`);
   commit+push.
4. Live validation (read-only, claim held): run `verify_hub_custody` against
   the real M7b `capture_doc.json` — mirrors the M7b equivalence re-proof;
   result recorded in the M8 implementation record.
5. Two independent review rounds (fresh read-only subagents, English
   prompts, mutations only on temp copies outside the repo); dispositions;
   ExecPlan M8 record; TT comment+checkpoint (card
   OPS-STG-SUCCESSOR-ADMISSION-R1-V1, owner Opencode-Stg-Deploy).

Risks/rollback: pure new module — zero blast radius on existing code paths
(no existing file imports runner); rollback = revert the commit. The frozen
paths stay untouched (archived LAST, M11). The provisional contract digest
is an explicit recorded gap, not a silent pass: `run()` without an
active-contract argument marks the contract slot `provided: false`, so a
receipt can never claim a live contract check happened.

### M8 implementation record (RED→GREEN, 2026-12-17)

Scope: pure verification module `baseline_runner.py` + `baseline_runner_test.py`
(repo code only — no node ops, no Stage-B/C commands). Plan refinements
recorded before code: (a) the planned `runner.py` name collides with the
frozen `nats-rollout-preservation/runner.py` that `oracle_test.py:84-87`
puts first on `sys.path` (discovered via a combined-run count mismatch,
383 ≠ 381+33, before any commit — the combined suite would silently run
the frozen `BootstrapAuthorityTests`); (b) `captured_at` is a required
`run()` parameter — the capture document does NOT carry it (it lives in
the capture record), so an honest receipt cannot derive it; `capture_digest`
is derived inside `run()` via `capture.capture_digest(doc)`.

RED: `ModuleNotFoundError` against the absent module. GREEN: 33 tests.
Suite 414/414 local + canonical docker (loader 64, drift 112, archive 9,
invariants 20, oracle 16, waivers 57, capture 103, runner 33).

Live validation (read-only, no cluster contact, claim held):
`verify_hub_custody` against the real M7b `capture_doc.json` → ok=True,
findings=[]; full `run()` → receipt ok=True, schema
`voice-staging-baseline-terminal-receipt-v1`, manifest_revision 1,
verifier_version 1.0.0, contract/evidence slots `provided: false`
(cluster HALT + root-owned feeds → M11 owner ceremony); capture_digest
`4522aedd364e…` byte-identical to the M7b record; captured_at
`2026-12-17T08:58:31Z`.

Hygiene gates clean: frozen-paths diff vs master EMPTY; zero
`\b(16|45|19|18|22)\b` literals in the new files; no `__pycache__` under
scripts/staging. Commits: `3ebaf60a7b8f` (module + tests + plan),
`6e4823c2ef5a` (round-1 dispositions).

### M8 review round 1 (fresh read-only subagent): FINDINGS — 0 blocker/major, 2 minor, 1 nit

- **#10 (minor)**: fixture `SECURITY` values were 1000 while the live hub
  pin is 10000; the docstring claim was accurate only for structure.
  Disposition: FIX — values → 10000 (fsGroup/runAsUser/runAsGroup),
  docstring reworded to "structure AND values verified against the live
  capture document".
- **#11 (minor)**: no `RunnerError` test for a manifest missing hub keys
  (the `_require_hub` path untested). Disposition: FIX — two tests added:
  manifest without `hub` → RunnerError; manifest without `hub['security']`
  → RunnerError (both via `verify_hub_custody`).
- **#12 (nit)**: the receipt does not bind the verification phase.
  Disposition: NO CODE CHANGE — the plan fixes the receipt schema fields;
  recorded as an M11 consumer note below.

Applying the dispositions accidentally dropped the
`class ConsumerContractTest(unittest.TestCase):` declaration line (its
methods merged into `HubCustodyTest`; the duplicate
`test_runner_error_on_bad_inputs` shadowed one test — 35 defs, 34 ran).
Caught by a count mismatch BEFORE commit; class line restored; 35/35 +
416/416 OK local + canonical docker.

### M8 review round 2 (fresh read-only subagent, post-disposition): APPROVE

All round-1 dispositions verified (A1-A4) plus a full re-review of the
module invariants: purity (no I/O/subprocess/network), RunnerError-only
for shape violations with every value mismatch a halt finding, raw-doc
custody, canonical form byte-identical to `operator_retirement.py:42`,
receipt bindings + revision/verifier consistency cross-checks,
`provided: false` semantics (never a silent pass), non-mutation,
fail-closed on ambiguous jsdata/nats structures. Suite from a temp mirror:
416 OK + 35 OK alone; AST check: five classes, no duplicate method names,
`ConsumerContractTest` holds exactly its three tests. One nit (no action):
`verify_evidence_policy` consumes `retained_files` entries via `.get()`
without a runner-side isinstance check — a manifest bypassing the loader
could leak `AttributeError` instead of `RunnerError`. Reachable only
outside the documented contract (`loader.py:527-536` guarantees the entry
shape); fails loudly, never silently passes. Recorded, no change (same
review discipline as M6-R2-OBS-1: no unreviewed post-approval mutations).
Two-review rule satisfied. **M8 runner module DONE.**

### M11 consumer note (from M8 round-1 #12)

The terminal receipt does NOT bind the verification phase — `phase` is
consumed only by `drift.verify` and is not a receipt field (the M8 plan
fixes the receipt schema; adding a key would be a schema change). The M11
runner migration MUST record the phase in the ceremony evidence (e.g. the
runbook's receipt wrapper or the TT checkpoint text) so the terminal
artifact states which phase produced it. Do not add a phase key to the
receipt schema without a reviewed schema revision.

## Waiver design (anti-sprawl — all required)

1. **Consume-on-rebaseline:** a waiver is consumed by exactly one baseline revision;
   re-baseline invalidates all active waivers (waivers exist only *between* baselines).
2. **Hard cap ≤2** active waivers; exceeding it blocks deployment and forces a re-baseline.
3. **Expiry** bounded by the next deployment window or N days, whichever first.
4. **Narrow scope:** exact resource + exact field path + exact digest; no workload-wide
   ignores, no wildcards, no class waivers.
5. **Data-preservation constraints are NEVER waivable** (NATS byte integrity, DB jobs,
   no-replay, consumer contract, marker custody). This is the line that keeps
   "data-preserving" meaningful.
6. **Waivers cannot admit workloads** — new workloads are manifest changes, never waivers
   (keeps the admission/waiver boundary sharp; prevents the admission-set redux).
7. **Full visibility:** signed root-private record with reviewer identity, included in the
   retained evidence set, listed in every verify output, and shown in the re-baseline diff.

## Cutover sequence (build first, switch last)

1. Freeze-in-place (frozen gates inert; deployments disabled by workflow enforcement).
2. Build schema + engine while old gates remain retrievable (archive = move with tag, never delete).
3. **Differential-oracle test (mandatory)** — new verifier reproduces old verdicts.
4. Read-only dry run → candidate manifest v1 + human-reviewed diff dispositioning every delta.
5. Owner-reviewed node-side install (separate artifact; sha-pinned bundle, README:443-488).
6. Re-baseline ceremony → baseline authority #2 (signed, review evidence).
7. Archive frozen paths LAST, after the new system produced one correct terminal verdict.
8. Rollback preserved: frozen gates + archived code + frozen documents still exist; cluster
   returns to the safe halted state.

## Validation

- [x] RED→GREEN for every component; commands via the docker `python:3.12-slim@sha256:dddfd7e0…`
      driver with PyYAML==6.0.3 per `docs/TESTING.md`.
      Evidence (2026-12-17): every module landed red-first per
      `.agent/workflows/tdd-code-workflow/SKILL.md` (written plan before production code;
      recorded in each milestone entry). Honest deviation: the plan pins docker
      `python:3.12-slim@sha256:dddfd7e0…`, but that pin does not exist in `docs/TESTING.md`
      (grep-verified: no match for `python:3.12-slim` or `dddfd7e0`); the canonical driver
      used throughout was the local image `voice-staging-py312-yaml` (Python 3.12.10 +
      PyYAML 6.0.3, `--network none`, `PYTHONDONTWRITEBYTECODE=1`). Suite 416/416 GREEN on
      both local and canonical docker. The deviation is recorded here rather than silently
      papered over.
- [x] **Differential oracle GREEN** (M5) — the load-bearing gate.
      Evidence: `oracle_test.py` 16/16 GREEN inside the 416/416 suite (local + canonical
      docker); oracle tests load repo-root SOURCE files from the temp mirror (review-round
      runs included this). M5 milestone record above.
- [x] Fail-closed negatives for every successor/manifest path: missing record, malformed
      schema, UID drift, digest drift, replicas≠expected-phase, running-image drift, unknown
      workload kind, name outside roster.
      Evidence: `loader_test` 64 + `drift_test` 112 + `capture_test` 103 + `invariants_test`
      20 cover the enumerated negatives (all GREEN in 416/416). Recorded exception:
      M6-R2-OBS-1 (lowercase-`z` timestamp dialect asymmetry) DEFERRED per
      M6-R2-OBS-1 discipline; M7+ emits canonical uppercase `Z` enforced directly by
      `capture.py`.
- [x] Backward compatibility: the frozen-22-only compile/normalize/verify path behaves
      identically (the `60851a173da8` property preserved by a dedicated test).
      Evidence: dedicated cohort tests inside the frozen suite
      (`full23_cohort_upgrade_test.py`, `gis_cohort_upgrade_test.py`,
      `installed_cohort_upgrade_test.py`, `resource_upgrade_test.py`,
      `staging_cohort_preservation.py`); frozen paths byte-identical to master (M9);
      ERROR/FAIL line-set subset-diff branch−master = 0 (608-test suite both sides).
- [x] Invariant tests green AND parameterized (no literal 16/45/19/18/22 in test bodies).
      Evidence: `invariants_test` 20/20 GREEN; hygiene gate verified: zero
      `\b(16|45|19|18|22)\b` matches in new code (recorded exceptions: `archive.py`
      ABOUT-literals per M4, test constant names, README gate description).
- [x] Full preservation suite: zero regression proven by ERROR/FAIL line-set subset-diff
      against the recorded master baseline (not counts). Master baseline recorded live
      2026-12-17 (read-only, `PYTHONDONTWRITEBYTECODE=1`): nats-rollout-preservation
      608 tests / 266 ERROR-FAIL lines both sides, branch−master = 0;
      nats-known-baseline 14 tests / 14 ERROR lines both sides, branch−master = 0.
- [x] `ci-gate` PASS on PR head; owned-enrollment/target8 red tolerated only with recorded
      evidence per the #1266 precedent.
      Evidence (2026-12-17): ci-gate PASS on head `3ed088fc5619` (run 50046235789,
      conclusion success; 98 pass / 17 skip / 1 fail). Sole red `owned-enrollment` =
      registered infra class (`ValueError: target8 Go image identity mismatch`,
      docs/todo/ci.md:173, TT CI-OWNED-ENROLLMENT-TARGET8; zero successful runs in the
      recent 1000-run window; triggers only on pull_request/workflow_dispatch), tolerated
      per the #1266 precedent with recorded evidence (runs 50043666020 + 50046235556).
- [x] Two independent review rounds recorded (reviewer, scope, findings).
      Evidence: both rounds recorded in this ExecPlan — round 1 FINDINGS (fresh read-only
      subagent, full PR scope; 0 blocker/major, 1 minor + 1 nit) → dispositions
      `078fce0f5ea2` (archive_test docstring fix; drift readiness/status.replicas gap
      RECORDED as post-M10 follow-up); round 2 **APPROVE** (fresh subagent, post-disposition,
      0 new findings; suite 416/416 from temp mirror) — record `3ed088fc5619`.
- [x] Scope check: `git diff master...branch` touches only files named in Scope; no frozen
      document, no node path, no Stage-B/C command.
      Evidence (2026-12-17, PR #1268): 16 new-package files under
      `scripts/staging/baseline-manifest/` + 3 ExecPlan docs; frozen-paths diff vs master
      EMPTY; no node path touched (no Stage-B/C commands run); hygiene gates clean
      (no `__pycache__` under scripts/staging; `graphify-out/` gitignored).
- [x] GIS provenance record untouched and still loadable by the existing pipeline.
      Evidence: the record (operation `d859e8ed8238`, root:root:0600 on the node) was never
      read or written by this work (no node mutation; STAGING claim held; no Stage-B/C
      commands). The manifest package coexists with it by design (README honest boundary);
      the first re-baseline does NOT replace it — that transition is owner-gated M11. The
      no-anchor GIS provenance admission path (PR #1267, merged `0bbc683a3cf2`) is untouched
      by this PR.

## Progress

- [x] R1 authorized (c11), then rejected by owner as a stopgap; full option proposed.
- [x] Adversarial audit completed (CONDITIONAL); report
      `.agent/execplans/AUDIT_stg_rearchitecture_plan_20261216.md`.
- [x] Constants re-verified against code; expanded archive list finalized (found 2 extra
      literal-22 sites + the `_DIAGNOSTIC_PHASES` dependency beyond the audit).
- [x] This plan rewritten with every audit fix folded in.
- [x] M0: owner approved plan; worktree + branch + TT retitle done.
- [x] M1: schema v1 + strict loader (64 tests green, reviews passed); commits pushed
  pending (workstation DNS failure; retry loop exhausted 10×90s, still failing —
  does not block local work) — current state.
- [x] M2 plan: drift-verifier contract written (D-M2-1..7: class severity halt/track/
  skip, phase math ceremony/steady/scaled, image@digest split, hub exemption,
  roster deferral, explicit snapshot replicas, pre-review hardening); census shape
  evidence recorded (rep==0 omits status replica fields).
- [x] M2 engine: drift verifier GREEN (local + canonical docker --network none);
  review round 1 (fresh adversarial subagent, 30 probes): REQUEST_CHANGES — 1 MAJOR
  (marker.uid type guard, fixed red-first) + doc/coverage minors dispositioned;
  review round 2 (fresh adversarial subagent, ~70 probes): **APPROVE** — no fail-open,
  no non-DriftError escape, sibling-hole audit clean, D-M2-7 re-verified, one
  non-blocking observation (marker.name pinning test) closed test-only (suite 98).
  Two-review rule satisfied. M2 engine DONE.
- [x] M3: expanded archive — DONE. RED→GREEN (roster-vs-containers check
  D-M3-1, image_roster guard D-M3-2, archive.py disposition record);
  round-1 APPROVE (107 probes, MINOR-1 fixed), round-2 APPROVE (post-
  disposition, observations closed test-only). Suite 185/185 local +
  canonical docker. Commits `9945f02`, `fec97a6`, `f83324b`, `117e1b6`,
  `381927b`, + round-2 disposition.
- [x] M4: parameterized invariant tests — DONE (test-only, two APPROVE review
  rounds). New module `invariants_test.py` (20 tests): derived counts,
  enforced-relationship invariants through `drift.verify`, reparameterization
  acceptance criterion (grow/shrink per axis), archive closure, discriminating
  roster-count test. No cluster-count literal in the module (grep-verified);
  frozen path byte-identical to master. Suite 205/205 local + canonical docker.
  Commits `14f5aec`, `aa1b5d1`, `34b459f`, `8175b40` (MINOR-2 fix).
- [x] M5: differential oracle (mandatory gate) — IMPLEMENTED, pending review.
  New test-only module `oracle_test.py` (D-M5-1: frozen path byte-identical to
  master, verified by `git diff`). Imports frozen pure modules
  (`operator_retirement`, `preserve`, `operator_reset_test`, `bot_migration`,
  `nonnats_plan`/`source_plan`(+`_test`), `migrations`, `controller`); Windows
  import-time POSIX shims only (probe-verified blockers: `os.O_NOFOLLOW`
  `controller.py:19`, `fcntl` `root_main.py:12`, `grp` `root_cli.py:2`; the
  grp stub raises if ever called; no-ops on Linux). Historical inputs
  SYNTHESIZED from imported constants (D-M5-4): frozen membership set =
  `operator_retirement.CORE | {voice-web, voice-developer-portal}`; manifest =
  21 workloads + hub as snapshot custody record (hub never a manifest workload,
  `drift.py` D-M2-4); successor extras = real cluster names only (3 successors
  + 3 StatefulSets; audit's further infra unnamed in-repo, M7 pins the full
  roster). Verdict dialects normalized per case through `FROZEN_VERDICT_MAP`
  (10 entries: 5 equivalence + 5 boundary; D-M5-3), closure pinned by
  `TestMappingTable` (map keys ⇄ `@oracle_case`-tagged tests bijection +
  reference resolution). Incidents (D-M5-5): revision-annotation = true pair
  (Deployment semantic-exempt, Service bump stays drift, snapshot-contract
  boundary pinned); Gateway-epoch, index.db retention, Bot004 = no drift
  counterpart BY DESIGN with retention locations named. Hub-missing direction
  pinned as documented boundary (frozen blocks, engine passes; D-M2-4 assigns
  hub custody to M8). Membership equivalences: exact cohort pass, successor-
  cluster halt (`drift_unexpected_workload`), missing-member halt
  (`drift_workload_missing`). Fail-closed negatives in the new dialect:
  duplicate snapshot workload, malformed image, unknown phase. Zero
  cluster-count literals (grep-verified, "frozen cohort" phrasing). Suite
  220/220 GREEN local + canonical docker (`--network none`,
  `PYTHONDONTWRITEBYTECODE=1`; first docker pass without the env var had
  created `__pycache__` in frozen dirs — removed, re-run clean). Frozen-path
  diff vs master EMPTY; no `__pycache__` in frozen dirs.
  Review round 1 (fresh adversarial subagent, 12 probes incl. 5 mutation
  probes on a temp mirror): **APPROVE** — no fail-open; mutation probes
  (a)-(d) kill the suite (unexpected-workload skip, frozen size-check
  removal, roster hole, hub exemption removal). MINOR-1 PROVED and fixed
  test-only: the frozen `HUB not in result` disjunct was not isolated (a
  21-name hub-removed input trips the size-check half first; deleting the
  disjunct kept the suite green — verified by direct mutant probe, both
  directions). Fix: the boundary test now drives a second input keeping the
  frozen membership count intact with the hub slot occupied by a real
  successor name, isolating the disjunct; mutant re-verified (fails on the
  mutated copy, `Ran 2 tests ... FAILED (failures=1)`). OBSERVATION-2 fixed
  test-only: new closure guard test — every test method outside
  TestMappingTable must carry an `@oracle_case` tag. OBSERVATION-3 fixed
  test-only: map text attribution tightened for `hub-present-exempt` (frozen
  half attributed to the cohort-pass pin) and `revision-annotation`
  (injected-field negative normalizes to error/drift_snapshot_unknown_field,
  a contract violation, not silent drift). OBSERVATION-4 (forced
  restatements) accepted as disclosed: `{'voice-web','voice-developer-portal'}`
  has no importable constant at the frozen site; direction is fail-closed.
  Suite 221/221 local + canonical docker (`--network none`,
  `PYTHONDONTWRITEBYTECODE=1`).
  Review round 2 (fresh adversarial subagent, full mutation battery +
  guard-attack probes + hash-seed sweep): **APPROVE**. Round-1 fixes proved
  real: MINOR-1 disjunct isolation kills MUT-c (`FAILED (failures=1)` @
  `oracle_test.py:552`, `'blocked' != 'pass'` under the mutant, real code
  OK); tagging guard catches every realistic escape (module-level base,
  imported TestCase, mis-tag — all fail closed); map attributions verified
  against test bodies. Full mutant battery (a: unexpected-workload skip →
  3 failures; b: frozen size disjunct → 2; b2: whole gate line → 3; c: HUB
  disjunct → 1; d: hub exemption → 13; e: roster hole → 2; s3: HUB rewrite
  exemption → 1) — every gate-component removal detected. Hash seeds
  0/1/12345: stable. Hygiene re-verified: zero literals, frozen diff empty,
  no `__pycache__`, repo clean. OBSERVATION-4 (archive.py over-attributed
  the roster==24 content invariant to the M5 oracle) fixed doc-only: the
  oracle enforces synthesized-manifest internal consistency; the ==24
  content invariant lands with the M7 live capture. Two non-blocking
  observations recorded, no action for this gate: (1) the tagging guard has
  a contrived blind spot (base class on a non-module-attribute holder —
  unreachable in the current module, all classes inherit TestCase directly);
  (2) two frozen branches (digest-regex rejection `:1309`, HUB live-snapshot
  preference `:1305`) are not discriminated by synthesized inputs — they
  stay covered by the frozen path's own tests and face real data at M7.
  Two-review rule satisfied. M5 oracle DONE.
- [x] M6: waiver mechanism — IMPLEMENTED, pending review.
  RED evidence: `waivers_test.py` written first against the absent module —
  `Ran 1 test ... FAILED (errors=1)` (ModuleNotFoundError), M4/M5 precedent.
  GREEN: two new modules `waivers.py` + `waivers_test.py` (D-M6-1: drift.py/
  loader.py untouched — 221 pre-existing tests stay byte-identical inputs).
  Pure entry `waivers.evaluate(manifest, report, *, now)` with explicit
  tz-aware clock; `WaiverError(reason, message)` dialect mirroring M2
  (11 stable tokens: `waiver_input_manifest_not_object`,
  `waiver_input_manifest_bad_waivers`, `waiver_input_report_not_object`,
  `waiver_input_report_missing_field`, `waiver_input_report_bad_findings`,
  `waiver_bad_finding`, `waiver_bad_waiver_keys`, `waiver_bad_waiver_value`,
  `waiver_bad_digest`, `waiver_bad_expiry`, `waiver_bad_clock`); all-or-
  nothing validation before any verdict. Decisions implemented as recorded:
  cap counts ALL listed waivers (>2 ⇒ blocked, none applied, ledger all
  rejected/cap_exceeded — D-M6-2); statuses applied/expired/unused/rejected
  with check order rejection→expiry→match→unused (D-M6-3/6); never-waivable
  = `drift_manifest_*`/`drift_marker_*` prefixes (fail-closed for future
  codes) + exact {namespace_mismatch, pvc_mismatch, workload_missing,
  unexpected_workload, uid_mismatch}; rejection is DYNAMIC (match on
  subject+field+severity+code, digest-agnostic) and PRECEDES expiry
  (D-M6-4); matching pins the OBSERVED digest with `sha256:`-prefix
  normalization, EXPECTED never matches (anti-class-waiver — D-M6-5);
  verdict composition recomputes ok from remaining findings (report's own
  ok NOT trusted) — rejected/cap ⇒ 'blocked' (D-M6-9); total visibility
  ledger with signer carried through, `waived` mirrors suppressed findings
  in report order (D-M6-10); statelessness + purity pinned by deep-copy
  idempotence tests (D-M6-7). Mandated negatives both pinned at unit AND
  end-to-end level against the REAL drift engine: "data constraint is not
  waivable" (real `drift_pvc_mismatch` + well-formed waiver ⇒ rejected +
  blocked) and "waiver cannot admit a workload" (unexpected-workload /
  workload_missing findings carry field=None ⇒ structurally unreachable,
  waiver 'unused', halt stands). Digest-format split pinned by the fact
  base: findings carry `sha256:`-prefixed digests (`_split_image`),
  waiver digests are bare 64-hex (`loader._HASH64_RE`) — normalization
  bridges them. Suite 221 → 271 (50 new) GREEN local + canonical docker
  (`--network none`, `PYTHONDONTWRITEBYTECODE=1`). Hygiene: frozen-path diff
  vs master EMPTY, no `__pycache__` in frozen dirs, zero cluster-count
  literals in both new modules (comments included).
  **Review round 1 (fresh adversarial subagent, workspace
  `review_m6_r1/`): APPROVE** — no fail-open path found; all 6 mandated
  mutations (drop never-waivable rejection, cap >99, flip expiry to `>=`,
  match EXPECTED instead of OBSERVED, strip prefix normalization, trust
  `report['ok']`) kill the suite. 3 MINOR + 6 OBSERVATION. Disposition
  (independently re-proved before fixing — MINOR-1 leak reproduced
  directly): **MINOR-1** exception-dialect leak — `severity=[]`/`{}`
  (unhashable) escapes `_validate_finding`'s `in _SEVERITIES` as `TypeError`
  instead of `WaiverError`, violating D-M6-1's "raises ONLY WaiverError";
  unreachable from `drift.verify` (always emits halt/track strings) but the
  contract promise is falsifiable — FIX: `isinstance(severity, str)` check
  before membership, + test. **MINOR-2** matching-path pins under-pinned —
  the subject and field_path discriminators would survive silent removal:
  FIX: new tests — waiver with WRONG subject + right field/digest ⇒ unused;
  image-finding trick (digest finding + image finding both normalize to the
  same digest, waiver field_path='image') ⇒ only the image finding waived.
  **MINOR-3** `observed` non-str guard unpinned (replicas finding
  observed=3 + waiver field='replicas') — FIX: pin `isinstance(observed,
  str)` with a test. **MINOR-4** `waived` order deviates from D-M6-10
  (report order) when multiple waivers apply — FIX: prune already-waived
  ids in the match comprehension + dedupe by id + order by report
  position; + multi-waiver order test. **OBS-5** doc overstatement "only
  drift_digest_mismatch can apply" — `drift_image_mismatch` with a bare
  64-hex observed ref CAN apply — CORRECTED in waivers.py docstring +
  ExecPlan D-M6-5 (done). **OBS-6** track-severity never-waivable ⇒
  'unused' not 'rejected' (rejection requires severity halt; sound
  asymmetry — a track finding never halts, so there is no violation to
  reject) — PIN with a test. **OBS-7** duplicate waivers double-list in
  `waived` — fixed by the MINOR-4 prune/dedupe restructure (second
  duplicate ⇒ 'unused'); + test. **OBS-8** aliased finding objects
  (same dict twice in the list) — recorded, no action (unreachable from
  `drift.verify`, which builds fresh dicts). **OBS-9** result `findings`/
  `waived` lists share identity with input finding dicts — one-line
  docstring note for the M8 runner contract (callers must not mutate).
  Disposition IMPLEMENTED + VERIFIED: new tests written RED-first (3
  discriminating tests fail pre-fix — MINOR-1 TypeError leak on list/dict
  severity, MINOR-4 waived order, OBS-7 duplicate double-list; the 4
  pin-tests pass pre-fix, confirming the existing behaviour was already
  correct), then waivers.py fixed (severity isinstance guard before the
  membership test; `waived` pruned by id and rebuilt in report order;
  D-M6-5 docstring correction; identity note). Suite 271 → 278 (7 new)
  GREEN local + canonical docker; hygiene gates clean (frozen diff empty,
  no `__pycache__`, zero cluster-count literals); all three fix-mutants
  KILLED on temp copies (`mutant_m6_r1disp/`: drop the severity guard /
  drop the prune / reverse the rebuilt order each fail the matching test).
  **Review round 2 (fresh adversarial subagent, workspace
  `review_m6_r2/`): APPROVE** — all six round-1 disposition fixes verified
  in code AND by probe, no regression; mutation battery **9/9 KILLED** (the
  six original + three targeting the fixes: drop severity guard / drop the
  prune / reverse the rebuilt order); 27/27 fuzz+semantic probes PASS;
  suite 278/278 local + canonical docker. Author independently re-verified
  before trusting the review (delegation discipline): re-ran the three
  fix-mutants (ALL-KILLED, `mutant_m6_r1disp/`), spot-checked mutation (d)
  EXPECTED-vs-OBSERVED (KILLED by `test_expected_digest_never_matches`,
  `spotcheck_m6_r2/`); repo left clean (`git status --porcelain` empty).
  **M6-R2-OBS-1 (non-blocking, recorded, NOT verdict-flipping): loader ↔
  waiver expiry dialect asymmetry on lowercase `z`.** Verified by direct
  probe: `loader._check_timestamp` ACCEPTS `z` (regex `[Zz]` +
  `.replace('z','+00:00')` before `fromisoformat`) and returns the ORIGINAL
  string (loader.py:224 — no stored normalization), so a loaded manifest
  keeps the raw `z`; `waivers._parse_expiry` uses raw `fromisoformat` (no
  Z/z normalization) → rejects `z` with `waiver_bad_expiry`. Net effect: a
  manifest VALID AT LOAD whose waiver expiry ends in `z` crashes `evaluate`
  with WaiverError. Fail-closed (raises → caller blocks, never silently
  passes); pre-existing (the round-1 disposition never touched
  `_parse_expiry`; not a regression of `ef78fc4`); unrelated to waiver
  sprawl. Lowercase `t` separator: NO asymmetry (`fromisoformat` on this
  Python accepts it; loader and waiver both accept). **Decision: DEFER as a
  documented follow-up** — do NOT mutate `waivers.py` after two APPROVE
  rounds (review discipline: the approved state is `ef78fc4`; an unreviewed
  post-approval change, however small, breaks the two-review rule). Fix
  direction for a future slice (or folded into M7 if M7 touches waiver-expiry
  generation): mirror the loader's `.replace('Z'/'z','+00:00')` normalization
  in `_parse_expiry` + add an `isinstance(value, str)` guard (a naive
  `.replace` on a non-string expiry would leak AttributeError); M7 must emit
  canonical uppercase `Z` expiries so the trap never fires in generated
  manifests. Two-review rule satisfied. **M6 waiver mechanism DONE.**
- [x] M7: capture tooling — DONE. RED→GREEN + two fresh adversarial APPROVE
  rounds (31 mutation probes + round-2 re-verification); suite 381/381 local
  + canonical docker; N1/N2 dispositions landed (`4842501b2136`, pushed).
  Records: "M7 implementation record" + review rounds above.
- [x] M7b: read-only dry run — DONE. Live capture probe (resolved=9 /
  unresolved=0) under the held claim; candidate v1 + equivalence re-proof on
  real inputs (steady clean, 5/5 mutation probes halt, YAML round-trip
  identical, checklist 39/39); 23/23 observed digests byte-identical vs TT
  op-17; diff dispositions cover every delta vs frozen-22; five artifacts
  attached to the TT card. Next: M8 runner.
- [x] M8: baseline runner module — DONE. `baseline_runner.py` +
  `baseline_runner_test.py` (renamed from the planned `runner.py` — frozen
  collision via `oracle_test` sys.path); RED→GREEN; suite 416/416 local +
  canonical docker (35 runner tests); live read-only validation against the
  real M7b capture doc (custody ok, receipt ok, capture_digest matches the
  M7b record, contract/evidence `provided: false` → M11 ceremony). Review
  round 1: FINDINGS (0 blocker/major, 2 minor + 1 nit) — dispositions
  landed (`6e4823c2ef5a`); round 2: **APPROVE** (1 contract-scope nit
  recorded, no change). M11 consumer note recorded: receipt does not bind
  phase (plan-fixed schema) — the M11 runner must carry the phase in the
  ceremony evidence. Commits `3ebaf60a7b8f`, `6e4823c2ef5a`.
- [x] M9: README + full regression — DONE (repo-side portion). New
  `scripts/staging/baseline-manifest/README.md` (contract split manifest=data /
  engine=code, re-baseline ceremony, honest boundaries incl. PROVISIONAL
  contract digest + recorded gaps + GIS coexistence, terminal receipt,
  verification commands; the frozen README is NOT modified — frozen path,
  archived LAST). Full preservation regression (unittest discovery,
  `PYTHONDONTWRITEBYTECODE=1`, branch vs master checkout read-only):
  nats-rollout-preservation — both sides `Ran 608 tests`, ERROR/FAIL
  line-sets 266/266, branch−master = 0 (zero regression; the Windows
  POSIX-dependent errors are pre-existing and identical); nats-known-baseline
  — both sides `Ran 14 tests`, 14/14 ERROR lines, branch−master = 0, frozen
  paths byte-identical to master (`git diff` empty). baseline-manifest suite
  416/416 OK local + canonical docker (M8 record). Outputs kept at
  `%TEMP%\opencode\m9_{branch,master}_{rop,nkb}.txt`. Scope split:
  `ci-gate` green on PR head folds into M10 (PR opens there).
- [x] M2-M10: merge — DONE. PR #1268 merged with merge commit `338f7e3b3b24`
  (2026-12-17T12:57:38Z); ci-gate PASS on head `3ed088fc5619`; owned-enrollment
  red tolerated per #1266 precedent (registered infra class, evidence recorded
  in the M10 milestone entry); two PR-level review rounds recorded (round 1
  FINDINGS → dispositions `078fce0f5ea2`; round 2 APPROVE); main checkout
  synced; graphify refreshed; TT comment + checkpoint posted. The 50 commits
  of `ad0bfd73a8c3..3ed088fc5619` landed via the merge.
- [ ] M11: node custody + ceremony (owner-gated, separate).

### M10 review round 1 (fresh read-only subagent, full PR scope): FINDINGS — 0 blocker/major, 1 minor, 1 nit

PR #1268 opened (base master, head stg-baseline-rearchitecture). Round 1
reviewed the full `master...HEAD` diff (18 files) against the ExecPlan/audit
and the frozen references; suite from a temp mirror 416/416 OK; frozen-paths
diff EMPTY; `\b(16|45|19|18|22)\b` hits classified (all recorded
dispositions: archive.py records *about* literals per ExecPlan M4 exception,
archive_test names those constants, README describes the gate itself);
Progress commit hashes spot-checked against `git log master..HEAD`.

- **#13 (minor)**: `drift.py` readiness does not check `status.replicas`
  (frozen `ready()` — stage-b-runner.py:30 — also requires
  `status.replicas == 1`; the M2 readiness rule lists updated/ready/
  available/status.replicas). The snapshot contract (SNAPSHOT_ENTRY_KEYS;
  capture.py projects only `spec.replicas`) does not carry the field, so the
  fourth check is structurally unimplementable — the plan is internally
  inconsistent (rule line vs its own snapshot contract ~30 lines above).
  Narrow fail-open divergence vs the frozen gate: an extra Terminating
  old-revision pod with N healthy new pods passes updated/ready/available==N
  where the frozen gate would block (status.replicas==N+1). Not flagged in
  either M2 review round. Disposition: RECORD — the implementation is
  consistent with the snapshot contract and fully test-pinned; extending the
  snapshot contract is a contract change requiring its own reviewed round (no
  unreviewed post-approval mutations in this PR — M6-R2-OBS-1 discipline).
  Follow-up recorded in Risks And Follow-Ups. Not a merge blocker (reviewer
  concurs).
- **#14 (nit)**: `archive_test.py` docstring still described the pre-M3 RED
  state ("archive.py does not exist yet"). Disposition: FIX — docstring
  reworded to the current authoritative-contract description (docstring-only;
  suite 416/416 OK after).

### M10 review round 2 (fresh read-only subagent, post-disposition): APPROVE

Commit `078fce0f5ea2` verified docstring-only (+ ExecPlan record; drift/
archive logic untouched). Independent full re-review of `master...HEAD`:
loader↔consumer contract consistency (TOP_LEVEL_KEYS emitted in full by
`capture.build_candidate`; drift's defensive shape check covers exactly what
`verify()` reads), `canonical()` byte-identical to `operator_retirement.py:42`,
waiver digest bridging (`sha256:`-prefixed findings ↔ bare 64-hex loader,
D-M6-5), receipt provenance (`captured_at` required run() parameter),
fail-closed completeness (14 drift raise tokens ≡ KNOWN_RAISE_TOKENS; no
silent pass; no bare except), Validation-section negatives all present,
oracle genuinely executes the frozen modules, README honest (provisional
digest, recorded gaps, GIS coexistence, phase-not-bound), hygiene literal
hits all in recorded-disposition categories, no node writes/subprocesses.
Suite from a temp mirror: **416/416 OK**. No new findings. Two-review rule
satisfied for the PR.

## Decisions

- **Manifest = data, engine = code.** The manifest owns inventory, pins, rosters, counts,
  identities, contract digests, constraint values. The engine owns protocol, proofs,
  byte-integrity algorithms, custody rules. This boundary is stated explicitly to avoid a
  second round of "everything becomes data" disappointment.
- **Instance evolution = manifest revision + review; schema evolution = reviewed PR;
  contract/PVC = existing root ceremony.** The honest, bounded promise.
- **Build-first cutover with a mandatory differential oracle.** No gate removed before its
  replacement is proven on historical inputs.
- **Waivers:** consume-on-rebaseline, cap ≤2, expiry, narrow scope, data constraints
  non-waivable, workloads non-waivable, full visibility.
- **Namespace stays fixed/fail-closed**, deliberately not manifest data.
- **GIS provenance record coexists**; the first re-baseline references it as evidence and
  does not replace or remove it.
- **A new database is an honest carve-out** (code edit to `DATABASES`) unless DATABASES is
  moved to the manifest — recorded, not hidden.
- **Scope re-estimate:** ~4 repo-side PRs (schema+loader / engine / archive+tests /
  re-baseline+runner+README) each with RED-first TDD + review, PLUS one owner-gated node
  artifact. Larger and slower than R1; chosen to end the recurring cost.
- Merge commits only; no history rewrites.

## Risks And Follow-Ups

- **Risk: building a new verifier has its own risk.** Mitigations: mandatory differential
  oracle, two review rounds, build-first cutover, preserved rollback path.
- **Risk: manifest schema under-specified → first new StatefulSet/exporter triggers a HALT
  (the exact failure mode being escaped).** Mitigations: complete schema (kind/class/
  lifecycle/per-container), explicit "tracked-but-not-in-cohort" class.
- **Risk: waiver sprawl = admission-set redux.** Mitigations: the strict waiver design.
- **Risk: test literals move the patch cycle into the test suite.** Mitigations: M4
  parameterization.
- **Risk: over-promising ("zero code changes ever").** Mitigations: the honest boundary is
  stated in Purpose and Decisions; engine changes remain a reviewed, rare norm.
- **Risk: cutover window with no active verifier.** Mitigations: freeze-in-place + workflow
  enforcement; STG is already HALT with zero mutations.
- **Follow-up (M11, owner-gated):** node code-custody transition + re-baseline ceremony
  runbook; token rotate/revoke remains the owner's decision until the new ceremony completes;
  STAGING claim release only after safe operation completion.
- **Follow-up:** retitle TT card `OPS-STG-SUCCESSOR-ADMISSION-R1-V1` to the re-architecture
  on approval; keep the c12 correction on the source card.
- **Follow-up (post-M10, own reviewed PR):** the snapshot contract carries only
  `spec.replicas`, so `drift.py` readiness cannot check `status.replicas`
  (frozen `ready()` does — M10 round-1 record #13). Extending the snapshot
  contract with the status replica count (+ an oracle case for a Terminating
  old-revision pod) closes the narrow fail-open window. Contract change = its
  own reviewed round; deliberately NOT part of PR #1268.