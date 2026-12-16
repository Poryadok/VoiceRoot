# AUDIT: Proposed STG verifier re-architecture (declarative baseline manifest plan)

Date: 2026-12-16. Auditor: read-only audit subagent. Scope: the 5-phase
"declarative baseline manifest" proposal replacing R1
(`EXECPLAN_stg_successor_admission_r1_20261216.md`), audited against the real
code on `master`. No cluster commands, no mutations. All citations verified
against on-disk source this session.

---

## Executive verdict

**CONDITIONAL — the direction is right, but as written the plan does NOT end
the patch cycle.**

The core diagnosis is correct: the frozen-22 verifier hardcodes *cluster
membership* in *code*, so every legitimate evolution requires a review cycle.
Moving the expected baseline into reviewed, signed data (a manifest) with
re-baseline as the ceremony is the structurally correct fix, and it answers
the owner's question better than R1.

But the plan as written retires only **four gates** (Phase 1 names exactly
`compiler.py:313`, `normalize.py:116-117`, `operator_retirement.py:1217-1267`
and the October-snapshot bindings). The cluster-evolving semantics that will
still force **code patches** live in at least seven other places the plan
never mentions:

1. `source_authority.IMAGE_NAMES` — a fixed 24-name frozenset
   (`source_authority.py:31-33`), enforced at `operator_retirement.py:1228`
   (`set(authority['images'])!=set(source_authority.IMAGE_NAMES)`). A 25th
   trusted-CI service fails here unless the roster comes from the manifest.
2. `LEAVES` — a fixed 18-role tuple (`stage_runtime.py:18-20`), enforced at
   `operator_retirement.py:1436-1445` (`roles=set(LEAVES)|{'gateway'}`,
   per-role signed proofs + leaf connections). A 25th leaf-connected service
   or a removed service fails here.
3. The literal `16` migration jobs (`operator_retirement.py:1294`) and the
   `DATABASES` tuple (`migrations.py:12-13`, 16 DBs + `auth` special case at
   `:32`). A new DB migration job/database fails here.
4. `MEDIA_ABORT_ACTIVE` — the frozen canonical consumer-contract digest
   (`operator_retirement.py:897`), checked at `:1232`, `:1295`, `:1376`,
   `:1428`, `:1433`; the 45-consumer contract is also a literal in the README
   and invariant tests. A contract change fails here.
5. Hub/PVC custody structure (`stage_runtime.py:26-40`
   `selected_store_descriptor`: fixed HUB name, claimName, fsGroup/runAsUser
   structure) and the retained-evidence file set
   (`operator_retirement.py:1411-1426`).
6. Canonicalization rules (e.g. `deployment.kubernetes.io/revision`
   annotation exclusion, README:125-131) — every new churn-tolerance rule is
   code.
7. The invariant **tests** themselves assert literal counts (16 jobs, 45
   consumers, 19 actors, 18 leaves, 22 names). "Manifest constraints +
   invariant tests, not frozen code" is ambiguous: if the tests stay as code
   with literals, every invariant change is still a test patch — the patch
   cycle moves into the test suite.

So the honest answer to the owner's question, **as the plan is written**:
a 25th service or a 22→24 cohort growth still requires code edits (roster
constants, contract digest, test literals) unless the fixes in "Recommended
changes" are adopted. With those fixes, instance-level evolution (new
workload, new digest, new replicas) becomes manifest-revision + review, and
only schema-level evolution (new kinds, new constraint types, new proof
types) still requires a PR — which is unavoidable in any system and should be
stated as the new expectation rather than hidden.

Second headline finding: **the cutover ordering is unsafe as written.**
Phase 1 archives the frozen gates *before* Phases 2–3 build the replacement.
That is tolerable today only because STG is HALT with zero mutations
(HALT pack §6, route R3). The plan must make build-first/switch-last explicit,
add a differential oracle test, and account for the node-side code-custody
step (the installed code directory is sha-pinned at `stage-b-runner.py:342`;
swapping it is an owner-reviewed bundle transition per the README's
`--upgrade-idle-*` precedent, README:443-488) that the "3–4 PRs, 1–2 weeks"
framing omits entirely.

---

## A. Scenario matrix

Legend: **M** = manifest revision + human review only (patch cycle ends);
**C** = code change still required; **M/C** = conditional on fixes below.

| # | Scenario | Verdict | What must change in code if the plan is adopted as written |
|---|----------|---------|------------------------------------------------------------|
| S1 | 25th service (brand-new workload) appears | **M/C** | Manifest entry is enough *only if* the new verifier derives the image roster, actor roster and leaf roster from the manifest. As written, `IMAGE_NAMES` (`source_authority.py:31-33`, enforced `operator_retirement.py:1228`) and `LEAVES` (`stage_runtime.py:18-20`, enforced `:1436-1445`) remain hardcoded → code patch. If the service joins the NATS mesh it also drags in S8 (contract + ACL/enrollment ceremony, not manifest-only). |
| S2 | Pinned cohort grows 22→24 | **M/C** | Set-equality gates become `set(live)==set(manifest.workloads)` — fine — but the schema has no **workload class** (data-bearing cohort vs successor vs infra vs ignored) and no per-workload lifecycle phase, so "the cohort grew" is not expressible; the 22 vs rest distinction was exactly what `snapshots` membership encoded (`normalize.py:116-117`, `operator_retirement.py:1251/1265`). Also `stage-b-runner.py:360` still hardcodes `'workloads':22` and `media_abort_templates` `:1312` hardcodes `len(result)!=22` — both must die with the frozen path. |
| S3 | A service is REMOVED | **M/C** | Removing the manifest entry is easy; the hard parts are (a) leaf/actor rosters shrink (`LEAVES` tuple, `:1437`), (b) storage disposition of its PVC/DB/streams has no defined procedure — the manifest schema has no "decommission" constraint type, (c) retained-file/storage checks referencing it must be manifest-driven. Data-bearing removal on a data-preserving STG should arguably be **impossible by manifest edit alone** and require an explicit storage-disposition ceremony; the plan is silent. |
| S4 | Legitimate image-digest upgrade | **M** (one-time code) | The manifest carries the new digest per container; drift verifier compares live vs manifest; CI-lock authority resolves digests (rule, not roster). One-time code: generalize the receipt/READY literals (`stage-b-runner.py:360`) and build the image-provenance constraint in the new verifier. Ongoing: manifest revision only. Note the verifier must model in-flight state (pre-apply vs post-apply expectations) — see S9 phase gap. |
| S5 | New infra component (exporter / sidecar / StatefulSet) | **M/C** | The schema sketch is Deployment-shaped ("name, image digest, replicas, UID"). StatefulSets are invisible to the frozen cohort gates (`compiler.py:306` kind set) though `nonnats_plan.ACTION_KINDS` includes StatefulSet (`nonnats_plan.py:27`). If the new drift verifier is fail-closed over an incomplete schema, the **first new exporter/StatefulSet triggers a HALT → code patch** — the exact failure mode the owner is escaping. Needs: workload `kind` field, container-level image map (sidecars change templates), and an explicit "tracked-but-not-in-cohort" class so infra drift does not halt. |
| S6 | Rollout marker / generation annotation changes | **M/C** | New *values* (generation `r20260930a4`→next, PVC name in marker data) = data → manifest. New *scheme* (annotation key `voice-nats-generation` `stage_runtime.py:22`, marker uid/rv identity, rv pattern `[0-9]+` `operator_retirement.py:1409`) = schema/code. The plan lists "marker state" but never separates data from scheme. Evidence this is real: the PVC name in marker data already drifted within one generation (`d202610040049430b` in `prebuild_disposition.py:40` vs `d20261014a83c5bdb` in HALT pack §2, same generation). |
| S7 | New DB migration job added | **C** | Literal `16` jobs (`operator_retirement.py:1294`), `DATABASES` tuple (`migrations.py:12-13`; `validate_plan` allows ≤`len(DATABASES)+1` rows, `:23`), migration file inventory bound to captured source (`compiler.py:330-349`), and invariant tests asserting 16. Even with a manifest job inventory, a **new database** requires editing `migrations.DATABASES` — code. To make S7 manifest-only: manifest-driven job inventory + parameterized invariant tests + DATABASES moved to manifest (or an explicit "new DB = reviewed code change" carve-out stated honestly). |
| S8 | Consumer contract changes | **M/C + extra ceremony** | Contract content can live in the manifest (streams/subjects/durables + canonical digest), and the additive-only rule (new contract ⊇ old) is one-time verifier code. But the plan overstates: on this cluster a contract change has historically also required **signed ACL/enrollment transitions** (bootstrap renewals, create-only immutable Secrets, isolated-broker proof — README:373-406, 529-537) and a new active-contract receipt. That is a root ceremony a manifest revision cannot replace. Frozen pins that must be replaced by manifest digest: `MEDIA_ABORT_ACTIVE` (`:897`), `:1232`, `:1295`, `:1376`, `:1428`, `:1433`; the 45-consumer literal (README:98/206) lives in tests. |
| S9 | Replica count changes (scale up/down) | **M/C** | Per-workload `replicas` in the schema covers steady state. Gaps: (a) no lifecycle phase — the frozen system encodes replicas==0 during ceremony (`stage-b-runner.py:121-123`, `normalize.py:130`) vs expected `replicas:1, ready:True` at terminal (`:1404`); one integer cannot express "0 in ceremony, 1 steady, N scaled"; (b) leaf-connection proofs are per-role single-connection semantics (`:1443-1445` `connected` + `remote_server_sha256`) — scale-out that adds leaf servers per role breaks the proof model unless the verifier is redesigned. |
| S10 | Namespace or data PVC changes | **C** (namespace) / **M+ceremony** (PVC) | Namespace is a code constant everywhere (`guard.NS`, `compiler.py:306`, `normalize.py:111`, `stage_runtime.py:23`); it should **stay** fail-closed and the plan must say the namespace is deliberately *not* manifest data. PVC: the name is marker data (already drifted, S6), PVC/PV identity + physical path binding is documented (README:85) and structural checks are code (`stage_runtime.py:26-40`, `verify_final_storage`, `precut_retained_setup`). A PVC replacement historically required the bespoke operator-reset ceremony + new active contract (README:185-201). So: PVC identity change = manifest revision + storage re-baseline ceremony; the native integrity algorithm itself remains code (inherently — see B). |

**Matrix headline:** S4 is clean manifest-only. S1, S2, S3, S5, S9 are
manifest-only *only after* the roster/count/kind/phase fixes in the
recommendations. S6, S7, S8, S10 require code (or code + ceremony) as the
plan stands. The owner's two named scenarios (25th service; cohort 22→24)
are in the "still needs code as written" camp.

---

## B. Declarative-coverage gaps

### B.1 Invariants that resist declarative expression (inherently code)

The plan claims data-preservation constraints become "manifest constraints +
invariant tests." Several current invariants are **mutation-protocol** or
**live-proof** properties, not desired-state properties. A manifest describes
state; it cannot describe these:

1. **Mutation safety protocol.** Every mutation bound to observed
   UID/resourceVersion, create-only immutable Secrets, never-overwrite,
   journal-before-effect, fence/refence (`stage_runtime.py:1-5` docstring;
   `bootstrap_enrollment.py:36-73`; `gis_first_install.py:554+`;
   `nonnats_plan.revalidate:319`). A drift verifier comparing end states
   cannot detect an unsafe *transaction*. This protocol code stays regardless
   of the manifest; when it evolves (new resource kind, new create-only
   rule), it is a code patch.
2. **Live authenticated proofs.** Signed-chain / server-auth /
   effective-permissions / broker-grant-compatibility proofs
   (`operator_retirement.py:1439-1442`), leaf connections with
   `remote_server_sha256` (`:1443-1445`), readiness (`:1404`). Crypto and
   NATS-protocol code. The manifest can enumerate *which roles require which
   proofs*; the proof machinery is code.
3. **Native data integrity.** JetStream stream/record/consumer byte
   preservation, deliver-all cut, isolated restore, encrypted off-node backup
   + full readback (README:20-37, 209-224; `preserved_upload.py`). Deep
   algorithm, not data. The manifest can carry expected counts/contract
   digests; "preserved bytes equal captured archive" is code.
4. **No-replay invariants.** `no_migration_replay` (`:1435`), 16 jobs
   completed exactly once (`:1294`), bootstrap Jobs never re-run
   (README:213-215). Process invariants = code.
5. **Evidence custody.** Retained-file exact set + sha256 pins +
   root-owned/group-readable/no-symlink/size-capped (`:1411-1426`); private
   root-owned JSON custody (`root_main.private_json`). The *file list* is
   data; the *custody rules* are code.
6. **Canonicalization rules.** The `deployment.kubernetes.io/revision`
   annotation exclusion (Deployments only, README:125-131) and semantic-digest
   definitions (`gis.semantic`). Every future "ignore this controller churn"
   rule is a code change unless canonicalization becomes manifest-configurable
   (which would itself weaken the binding — a real tension).
7. **Hub structural binding.** `selected_store_descriptor`
   (`stage_runtime.py:26-40`) binds HUB name, claimName equality, fsGroup
   10000, runAsUser/Group/NonRoot, jsdata mount path. Values are data-ish;
   the structural semantics are code. A hub layout change = code.
8. **Source authority.** CI run/attempt/workflow validation and independent
   digest resolution (`source_authority.py`; `operator_retirement.py:1222-1236`).
   External-system protocol = code; the manifest can reference a CI run id.

**Conclusion:** the manifest can own *inventory, pins, rosters, counts,
identities, contract digests, and constraint values*. It cannot own the
protocol, the proofs, the byte-level integrity algorithms, or the custody
rules. The plan should state this boundary explicitly; otherwise "everything
becomes data" sets up a second round of disappointment.

### B.2 What the described manifest schema is MISSING

The plan's schema sketch is "workloads (name, image digest, replicas, UID
where relevant), marker state, data-preservation constraints (NATS PVC
integrity, 16 DB migration jobs, consumer contracts)." Measured against the
gates' actual semantics, it is missing:

- **Per-container image map.** Gates operate at `name/container` granularity
  (`compiler.py:317` key = `name+'/'+container['name']`;
  `operator_retirement.py:1254-1263` per-container; sidecars/initContainers
  included). "Image digest" per workload is too coarse.
- **Workload `kind` and class.** Deployment vs StatefulSet vs DaemonSet;
  cohort vs successor vs infra vs ignored. Without class, the cohort/successor
  distinction (the whole reason for the halt) is unrecoverable.
- **Lifecycle phase.** replicas==0 (paused ceremony) vs 1 (steady) vs N
  (scaled); prepare/apply/terminal windows (`stage-b-runner.py:121-123`,
  `:1404`).
- **Resource identities beyond "UID where relevant":** PVC/PV UID+name,
  marker uid/rv, Secret identity/immutable bytes (`bootstrap_enrollment.py:47-62`).
- **Consumer contract structure:** streams/subjects/durables/consumer count,
  the additive-only rule reference, and enrollment/ACL receipt bindings
  (README:373-431). A bare "consumer contracts" bullet is not a schema.
- **Actor roster (19) + required proof types; leaf roster (18) + connection
  proof requirements** (`:1436-1445`).
- **Completed DB job inventory** (names + per-DB file hashes), not just the
  count 16; plus the DB list (currently the `DATABASES` code tuple).
- **Evidence-retention policy** (file set + custody modes, `:1411-1426`).
- **Verifier/code version binding.** The current system pins the installed
  code sha (`stage-b-runner.py:342`) and source sha (`:1221-1234`). A
  baseline manifest must record which verifier/kernel version and which
  source capture produced it, or baseline↔code TOCTOU reopens.
- **Capture provenance for Phase 4.** "Capture live state → generate
  candidate manifest" is unauditable unless the manifest records the digest of
  the exact capture it was generated from (the current system does this with
  `blocked.json 790a980a…` / checkpoint `bfa1426b…` pins).
- **Waiver object schema** (subject, scope, expiry, signer) — mentioned in
  Phase 3, undefined. See C.
- **Revision lineage/diff anchor.** Manifest N must declare it supersedes N-1;
  the first re-baseline must anchor its diff to the Oct-15 snapshot set
  (22 names incl. HUB) and the frozen artifacts, and carry the existing
  GIS provenance record as review evidence.
- **Namespace** — must be declared a fixed constant, explicitly *not* a field.

---

## C. Waiver-sprawl analysis

**Risk is real and is the admission-set failure mode relocated.** R1 was
rejected because a fixed allowlist of "known-good" names becomes a de-facto
baseline extension that no one reviews holistically. Permanent waivers do the
same: each drift incident → "add a waiver to unblock" → waiver outlives its
reason → the effective baseline becomes `manifest ∩ waivers` → manifest diff
review no longer sees the deviation → the owner's month of small patches
reproduces itself in waiver form.

Precedent in code: the only existing "waiver" is a **frozen constant**
describing a one-time, documented risk acceptance —
`operator_retirement.py:27`
`WAIVER='CURRENT_STAGING_MESSAGES_AND_CONSUMERS_MAY_BE_LOST_SETUP_RETAINED'`,
required verbatim in the terminal receipt (`:1370`). That is a risk-acceptance
*record*, not a mechanism. Turning it into a live per-deviation mechanism is
new surface with new failure modes.

**Design that prevents sprawl (all required, not optional):**

1. **Waivers die at the next re-baseline.** A waiver is consumed by exactly
   one baseline revision; re-baseline invalidates all active waivers. This
   makes sprawl structurally impossible — waivers exist only *between*
   baselines.
2. **Hard cap** on active waivers (e.g. ≤2). Cap exceeded ⇒ deployments
   blocked ⇒ forces a re-baseline instead of another waiver.
3. **Expiry** bounded by the next deployment window or N days, whichever
   comes first.
4. **Narrow scope:** exact resource + exact field path + exact digest; no
   workload-wide ignores, no wildcards, no "image tag may drift" class waivers.
5. **Data-preservation constraints are never waivable** (NATS byte
   integrity, DB jobs, no-replay, consumer contract, marker custody). Those
   change only via manifest revision + ceremony. This is the line that keeps
   "data-preserving" meaningful.
6. **Waivers cannot admit workloads.** New workloads are manifest changes,
   never waivers. Keeps the admission/waiver boundary sharp and prevents the
   allowlist redux.
7. **Full visibility:** signed root-private record with reviewer identity,
   included in the retained evidence set, listed in every verify output, and
   shown in the re-baseline diff review. A waiver that is not visible in the
   diff review is a sprawl vector.

---

## D. Migration / cutover safety

**As written, Phase 1 (archive frozen gates) precedes Phases 2–3 (build
replacement). That is a window with no active verifier.** Today that is
*survivable* only because of circumstances the plan does not mention:

- STG is HALT; the sanctioned chain is structurally infeasible and no
  Stage-B/C commands are issued (HALT pack §0, §6); route R3 (keep frozen,
  zero mutations) is the recommended default; the cluster is safe precisely
  because nothing runs.
- The frozen artifacts are immutable pins: checkpoint `bfa1426b…`
  (`stage-b-runner.py:104`), blocked `790a980a…`, `MEDIA_ABORT_CHECKPOINT`
  (`operator_retirement.py:895`), `MEDIA_FAILED_MONITOR` pins, installed-code
  binding `78f5532c…` (`stage-b-runner.py:342`), ACL sha `c654efe8…` (`:344`).

But the plan must not rely on those circumstances implicitly. If anyone reads
"Phase 1: remove frozen gates from the active path" as "we are now unblocked
to deploy with the new verifier in progress," a data-preserving environment
gets guarded by unproven code. That is the one unacceptable outcome.

**Correct cutover sequence (build first, switch last):**

1. **Freeze-in-place.** Keep frozen gates installed and inert; deployments
   stay disabled by workflow-level enforcement (not convention) for the whole
   migration. Record that no rollout command may run until step 6.
2. **Build** the manifest schema + new verifier while the old gates remain
   retrievable. Archive is a *move with recorded tag*, never a delete.
3. **Differential oracle test (mandatory, missing from the plan):** the new
   verifier must reproduce the old verdicts on historical inputs — HALT on the
   current successor cluster, identical template/render results on the
   frozen-22 inputs, identical fail-closed negatives. Without this, a
   greenfield rewrite silently re-derives (or loses) a month of incident
   knowledge (revision-annotation incident README:125-131, Gateway epoch
   README:154-164, `index.db` retention expiry README:180-183, Bot004
   duplicate-token README:250-258 — each corresponds to a real fail-closed
   path in the frozen code).
4. **Read-only dry run** against the live census: generate the candidate
   manifest (v1) and a human-reviewed diff vs the Oct-15 baseline that
   dispositions **every** delta explicitly: 3 successors (carrying the GIS
   provenance record `d859e8ed8238` as evidence), 8 infra deployments
   (tracked-but-not-in-cohort vs ignored — decided per resource), 3
   StatefulSets, marker/PVC identity.
5. **Owner-reviewed node-side install** of the new verifier code. The
   installed code directory is sha-pinned and every historical code change on
   the node went through a reviewed, versioned predecessor-binding transition
   (README:443-488, `--upgrade-idle-*` routes; V2/V3 install custody
   README:601-724). The plan's "3–4 PRs" framing omits this owner-gated step
   entirely; it is a separate artifact (like R1's M7).
6. **Re-baseline ceremony** establishes baseline authority #2 (manifest v1,
   signed, review evidence attached). Only now do deployments have a guard.
7. **Archive the frozen paths last**, after the new system has produced at
   least one correct terminal verdict on live inputs.
8. **Rollback path preserved:** if the new verifier misbehaves during the
   first ceremony, frozen gates + archived code + frozen documents still
   exist; the cluster returns to the (safe) halted state.

**Additional cutover risk the plan creates:** Phase 2 says the manifest
"replaces BOTH the per-service no-anchor provenance records AND the admission
hacks." The existing GIS no-anchor record is **live input to a node pipeline**
(`gis_existing_update.load_no_anchor_provenance:53-71`; consumed by
`staging_prerequisites.load_gis_authority:983-1015` and the GIS update
chain). Removing or replacing that record file breaks the GIS pipeline. The
plan needs a coexistence/migration statement, not a replacement claim.

---

## E. Alternatives considered

1. **Standard drift detection (GitOps controllers, `kubectl diff`, OPA/Kyverno
   policies).** Good for inventory/pin rules; **cannot** express the
   mutation protocol (CAS/fence/no-replay/journal-before-effect), native
   JetStream byte preservation, or encrypted backup/readback. Adding an
   Argo/Flux-style controller to a node that "must never break" introduces a
   second mutation source on live data stores — rejected for STG. The
   *manifest concept* is worth adopting; the *controller concept* is not.
2. **Retire the frozen verifier entirely; generic drift + STG data-integrity
   scripts.** This is the proposal minus the ceremony formalism. Highest risk
   of all options: the frozen verifier encodes incident-derived knowledge
   (see D.3). Only safe with the mandatory differential oracle test — which
   the proposal does not mention. As an *end state* it is basically the
   proposal; as a *migration* it is the dangerous version.
3. **Keep the frozen verifier + R1 admission set.** Cheapest (3–4 days) and
   the lowest-risk *immediate* unblock, but it does not end the cycle: the
   25th service still needs new provenance records and possibly gate edits,
   and the `IMAGE_NAMES`/`LEAVES`/16/45 axes stay hardcoded. The proposal's
   critique of R1 ("patches the wrong layer") is **correct** — R1 generalizes
   the workload axis only. But cost asymmetry deserves honest framing: R1
   unblocks now at the price of a known recurring cost; the proposal defers
   unblock by 1–2+ weeks to (probably) end the recurring cost. The owner
   should choose with both prices visible, not just the proposal's.
4. **Recommended: the proposal + the fixes in this audit.** Manifest as
   baseline authority (data) + a stable versioned "engine" (protocol/proofs/
   integrity algorithms) + differential oracle + parameterized invariant
   tests + consume-on-rebaseline waivers + build-first cutover + explicit
   node-custody step. This is not a different architecture; it is the same
   architecture with the gaps closed.

**Verdict on the proposal vs alternatives:** the proposal is the right
direction and better than both extremes (status-quo patching, and
greenfield-without-oracle). It is over-engineered only in the sense that the
*engine* half (mutation protocol, native integrity, proofs) must remain
bespoke no matter what — the plan should stop implying the engine becomes
data too.

---

## Recommended changes (conditions for sufficiency)

1. **Expand the Phase 1 archive list** beyond gates (a)–(d) to every
   hardcoded cluster-evolving constant, and state where each moves:
   `IMAGE_NAMES` (`source_authority.py:31-33`, enforced `:1228`) → manifest
   image roster; `LEAVES`/actor set (`stage_runtime.py:18-20`, enforced
   `:1436-1445`) → manifest rosters; literal `16` jobs (`:1294`) and
   `migrations.DATABASES` (`migrations.py:12-13`) → manifest job/DB
   inventory; `MEDIA_ABORT_ACTIVE` (`:897`) → manifest contract digest;
   retained-file set (`:1411-1426`) → manifest evidence policy; literal 22 at
   `media_abort_templates:1312` and `stage-b-runner.py:360` → deleted with
   the frozen path. Anything that stays code must be listed as a deliberate
   "stable engine" carve-out.
2. **Complete the manifest schema** per B.2 (per-container images, kind,
   class, lifecycle phase, PVC/marker/Secret identities, contract structure +
   additive rule, rosters + proof types, job inventory, evidence policy,
   verifier-version + source binding, capture provenance, waiver schema,
   revision lineage, fixed namespace).
3. **Parameterize the invariant tests from the manifest** (counts 16/45/19/
   18/22 become test inputs, not literals), or accept and document that test
   patches are the residual patch surface. Today's tests assert literals
   (e.g. `media_abort_templates` 22 at `:1312`, HALT-pack-cited counts);
   leaving them literal moves the patch cycle into the test suite.
4. **Adopt the waiver design in C** (consume-on-rebaseline, cap ≤2, expiry,
   narrow scope, data constraints non-waivable, workloads non-waivable, full
   visibility).
5. **Reorder the cutover** per D: build → oracle test → read-only dry run →
   owner-reviewed node install → re-baseline → archive last. Add the
   differential oracle test as a named milestone. Add the node-side code
   custody transition as a separate owner-gated artifact (it cannot fit in
   "3–4 PRs").
6. **State the honest boundary:** instance evolution (new workload, digest,
   replicas, cohort growth) = manifest revision + review; schema evolution
   (new kinds/constraints/proofs) = reviewed PR; contract changes and PVC
   changes additionally require their existing root ceremonies (ACL/enrollment
   per README:373-431/529-537; storage re-baseline per README:185-201). The
   payoff is "no more *semantic* patch cycles for cluster growth," not "zero
   future code changes ever."
7. **Coexistence plan for the GIS provenance record** (it is live node input
   via `gis_existing_update.py` / `staging_prerequisites.py:983-1015`); do
   not "replace" it in the first re-baseline.
8. **Re-estimate** to include items 3–6; 1–2 weeks / 3–4 PRs covers only the
   repo-side verifier+schema+runner, not the oracle harness, test
   parameterization, node custody, or the first ceremony runbook.

---

## Factual corrections to the plan's claims

1. **"Enforced 3×: runner prepare (~:219), runner apply (~:351),
   `verify_media_abort_terminal` (~:1401)"** — verified exact:
   `stage-b-runner.py:219`, `:351`, `operator_retirement.py:1401`. ✓
2. **"Commit `60851a173da8` replaced literal `len(result)!=22` with
   `len(snapshots)` and added the `:1263` guard"** — verified by `git show`:
   exactly two lines changed (`:1263` guard, `:1265` `len(snapshots)`), plus
   74 lines of tests in `media_abort_test.py`. **Incomplete, however:** the
   literal 22 survives at `operator_retirement.py:1312`
   (`media_abort_templates`, the non-target-baseline restore path) and
   `stage-b-runner.py:360` (`'workloads':22` in the READY response). The
   "partial enabler" label is correct but the remaining literals must be in
   the retirement scope.
3. **HALT pack gate (d) text cites literal `22` at `:1265`** — that is the
   pre-`60851a173da8` state; current master reads `len(snapshots)`. The R1
   execplan already records this correction (lines 53-57). The workload-axis
   conclusion is unchanged: `snapshots` is still the frozen 22-name set, so
   the gate still rejects successors.
4. **Gate (a)** `compiler.py:313` `rollout_compile_unenrolled_deployment`,
   `enrolled=list(stage.snapshots)` supplied by runner `:172-173`. ✓
   **Gate (b)** `compiler.py:316-321` per-container pins + `:323` inventory.
   ✓ **Gate (c)** `normalize.py:116-117` snapshot membership + UID. ✓
5. **`IMAGE_NAMES` = 24 names** (`source_authority.py:31-33`): includes
   `admin`, `gameintegration`; excludes `p3-principal-jwks` (nginx foreign
   image via `:1260-1261` fallback + `:1263` guard). ✓ HALT pack adds the
   authority-axis fact: Oct-15 monitor-terminal authority had 23 images and
   fails `:1228` today — a fresh baseline must resolve all 24.
6. **Runner `initial()` `:101-124`**: checkpoint pin `bfa1426b…` (`:104`),
   owned marker (`:118-119`), frozen-cohort replicas==0 (`:121-123`). ✓
7. **Census** matches R1 execplan:78-90 and HALT pack §2 (33 = 22+3+8;
   successor UIDs `e84f2e89`/`df5a0457`/`d71f4f29`; marker uid `cbafb90c`
   rv 4817027). Note: marker `dataPVC=d20261014a83c5bdb` (HALT pack) vs
   `d202610040049430b` (`prebuild_disposition.py:40`, same generation
   `r20260930a4`) — the PVC name evolved within one generation; S10 is not
   hypothetical.
8. **"16 completed DB migration jobs"**: literal at `operator_retirement.py:1294`;
   `migrations.DATABASES` has 16 entries with `auth` special-cased
   (`migrations.py:12-13`, `:32`); `validate_plan` allows ≤17 rows (`:23`).
   The count is bound to both a code tuple and the frozen snapshot — neither
   is "the manifest" today.
9. **`LEAVES` = 18 roles** (`stage_runtime.py:18-20`); actors = 19 =
   LEAVES + gateway (`operator_retirement.py:1437`); README:100 "19 signed
   service actors and 18 live leaf connections". ✓
10. **README already documents successor inclusion** (README:269-284:
    FULL/app-only may include `voice-p3-principal-jwks` with its captured
    nginx digest; missing enrollment fails closed) — i.e. the *contract*
    anticipates successors while the frozen Stage-B gates reject them. The
    plan should cite this as evidence the contract layer and the gate layer
    diverged, which is exactly what the manifest split reconciles.
11. **StatefulSets**: invisible to the frozen cohort gates
    (`compiler.py:306` kind set) but present in the apply-side
    `nonnats_plan.ACTION_KINDS` (`nonnats_plan.py:27`). The manifest must
    decide explicitly whether STS are tracked; silence produces an S5 HALT.