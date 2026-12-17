# STAGING baseline manifest — declarative baseline + stable engine

Re-architecture of the frozen Oct-15 STAGING cluster-membership verifier
(ExecPlan `.agent/execplans/EXECPLAN_stg_baseline_rearchitecture_20261216.md`,
adversarial audit `AUDIT_stg_rearchitecture_plan_20261216.md`). The frozen
paths (`scripts/staging/nats-rollout-preservation/`,
`nats-known-baseline/`, `stage-b-ceremony/`) remain installed but inert until
the owner-gated node custody transition (M11); no Stage-B/C command is issued
from this work and the frozen paths are archived LAST.

## Contract split: manifest = data, engine = code

- The **manifest** owns everything that evolves with the cluster: workload
  inventory, per-container image pins, rosters and counts, identities,
  contract digests, migration inventory, evidence policy, waivers, revision
  lineage. Schema `voice-staging-baseline-manifest-v1`, loaded by
  `loader.py` (strict; unknown/missing fields and malformed shapes fail
  closed).
- The **engine** owns the stable protocol: `drift.py` (drift verifier,
  fail-closed, halt/track severities), `archive.py` (disposition record for
  every migrated constant), `waivers.py` (strict anti-sprawl waiver
  mechanism), `capture.py` (pure re-baseline tooling), `baseline_runner.py`
  (custody/contract/evidence verification + terminal receipt),
  `oracle_test.py` (differential oracle — the mandatory gate: the new
  verifier must reproduce the frozen verdicts on historical inputs),
  `invariants_test.py` (manifest-derived counts and relationships; no
  cluster-count literals in test bodies).
- `namespace: voice-staging` is a FIXED constant: echoed for readability,
  never manifest-editable; a mismatch fails closed.
- The hub Deployment is **custody, never a manifest workload** (D-M2-4):
  `capture.py` projects it into the snapshot for presence checks but
  excludes it from manifest workloads; `baseline_runner.verify_hub_custody`
  verifies the manifest-carried identity + security values over the raw
  capture document. Structural custody checks (single broker/volume, jsdata
  mount path) are engine carve-outs and are deliberately not duplicated in
  the runner.

## Re-baseline ceremony

Instance evolution is not a code change. The ceremony is: capture live
(read-only) → candidate manifest via `capture.py` → human-reviewed diff that
dispositions every delta → freeze as the next baseline authority (monotonic
`revision`, `supersedes` lineage, `generated_from` provenance: `captured_at`,
`capture_digest`, `source_sha`, `verifier_version`). Candidate manifests are
gated through the loader before emission; `waivers` always emits `[]`
(consume-on-rebaseline); timestamps are canonical uppercase `Z`.

## Honest boundaries

- **Instance evolution** (new service, digest/replica change, removal) =
  manifest revision + review. No PR cycle, no node mutation.
- **Schema evolution** = reviewed PR.
- **Contract/PVC changes** = the existing root ceremonies. A manifest
  revision can never replace them; a consumer-contract digest change stays a
  root ceremony (audit S8).
- **A new database** is an honest carve-out: it requires editing
  `migrations.DATABASES` (code) unless/until DATABASES itself moves into the
  manifest (recorded in the ExecPlan scope so it is not discovered late).
- **Waivers** (strict design, all required): consume-on-rebaseline, hard cap
  ≤2 counting ALL listed waivers, expiry, narrow scope (halt severity +
  workload + field + observed digest), data-preservation findings are never
  waivable, a waiver can never admit a workload, and every waiver is visible
  in a total ledger (applied/expired/unused/rejected).
- **Provisional contract digest**: `consumer_contract.digest` currently pins
  the frozen MEDIA_ABORT_ACTIVE digest as PROVISIONAL. The live JetStream
  re-verification is deferred to the M11 owner ceremony (the cluster is HALT
  and the active-contract/evidence files are root-owned); until then the
  runner's contract slot is `provided: false` — never a silent pass.
- **Recorded gaps** (manifest v1): `migration.jobs: []` (Jobs are outside
  the capture-document contract; the frozen literal-16 stays a historical
  pin) and `evidence_policy.retained_files: {}` (root-owned node files →
  M11). Both stay visible in the manifest; the tooling does not invent
  entries.
- **GIS provenance** (LIVE node input, audit D): the owner-written record
  (`operation d859e8ed8238`, root:root:0600) is NOT replaced or removed by
  the first re-baseline; the manifest references it as evidence and it
  coexists with the manifest.

## Terminal receipt

`baseline_runner.run(manifest, doc, phase, captured_at, ...)` returns a
receipt with schema `voice-staging-baseline-terminal-receipt-v1`. It binds
`manifest_revision` + the engine `DRIFT_VERIFIER_VERSION` + four verdict
slots (drift, custody, contract, evidence) + provenance (`capture_digest`,
`captured_at`). An unsupplied contract/evidence slot is `provided: false`
with `ok: null` — an unsupplied check is never recorded as a pass. The
receipt does NOT bind the verification phase (the plan fixes the schema):
the M11 runner migration must carry the phase in the ceremony evidence.

`RunnerError` is raised only for input-contract (shape) violations of the
module's own arguments; every value mismatch against the manifest is a
halt-severity FINDING. `run()` additionally propagates `CaptureError` /
`DriftError` for the underlying engines' argument contracts (tooling bugs).

## Verification

Canonical local suite (docker `voice-staging-py312-yaml`, `--network none`,
`PYTHONDONTWRITEBYTECODE=1`):

```
python -m unittest loader_test drift_test archive_test invariants_test \
    oracle_test waivers_test capture_test baseline_runner_test
```

Hygiene gates per commit: frozen-paths diff vs master EMPTY; zero standalone
cluster-count literals (16/45/19/18/22) in the new code; no `__pycache__`
under `scripts/staging`. Naming note: the runner module is
`baseline_runner.py` (not `runner.py`) because the frozen
`nats-rollout-preservation/` directory ships its own `runner.py` and
`oracle_test.py` puts that directory first on `sys.path`.