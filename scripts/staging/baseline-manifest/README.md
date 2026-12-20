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
  `ceremony_cli.py` (node-facing ceremony entry — see below),
  `ceremony_runner.py` (node-facing mechanics around the CLI — see
  "Ceremony runner & bundle (P2)"),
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

## Ceremony CLI (P1)

`ceremony_cli.py` is the node-facing ceremony entry (M11 prerequisite P1):
it productizes the proven M7b/M8 flow as a reviewed, sha-pinnable CLI. The
owner runs it euid-0 during the ceremony; the assistant never runs it on the
node.

```
python ceremony_cli.py --capture-doc PATH --frozen-records PATH \
    --captured-at TS --source-sha SHA40 --phase PHASE --out-dir PATH \
    [--active-contract PATH] [--evidence-files PATH]

python ceremony_cli.py --capture-doc PATH --captured-at TS \
    --phase PHASE --out-dir PATH --manifest PATH --verify-only
```

- Ceremony mode: `assemble_baseline(doc, frozen)` (pure port of the M7b
  assembly derivation) → `capture.capture` → candidate manifest v1 →
  `baseline_runner.run` → terminal receipt. Writes
  `candidate_manifest_v1.yaml`, `baseline_record.json`, `diff.json`
  (mechanical delta rows for the human-reviewed Phase 3 dispositions — the
  CLI never authors dispositions itself), `terminal_receipt.json`,
  `ceremony_evidence.json` and `summary.txt`.
- `--frozen-records` is a single reviewed JSON carrying the frozen
  constants (roster names, hub binding + security, proof types, migration
  inventory, consumer-contract data, review block, revision lineage),
  sha-pinned with the bundle; the CLI never reads frozen sources directly.
- `--verify-only` verifies an existing (frozen) manifest against the
  capture document without regenerating a candidate (post-ceremony
  steady-state entry).
- Exit codes are honest and distinct: `0` terminal verdict OK, `1` HALT
  verdict (a real result, recorded as HALT), `2` tooling/argument error.
- `ceremony_evidence.json` carries the verification phase — the receipt
  schema does not bind it (see "Terminal receipt" above).
- Pure and deterministic: no cluster I/O; sorted-key JSON/YAML; same inputs
  → byte-identical artifacts; inputs never mutated. Unsupsplied
  contract/evidence slots stay `provided: false`.
- The CLI does NOT sign or freeze the baseline — freezing baseline
  authority #2 (runbook Phase 5) is the owner's step; the CLI produces the
  candidate + receipt + evidence for that decision.

## Ceremony runner & bundle (P2)

`ceremony_bundle.py` (repo-side build tool) and `ceremony_runner.py`
(node-facing mechanics) migrate the frozen node runner's mechanics
(`stage-b-ceremony/stage-b-runner.py`, `nats-known-baseline/root_main.py`,
`nats-rollout-preservation/root_cli.py` — read, never modified) onto the
re-architected package, wrapping the P1 CLI. The frozen `stage-b-runner.py`
itself is NOT modified; the route handler + receipt + marker
`code-baseline-manifest-preserved` (runbook route
`--upgrade-idle-baseline-manifest-v1`) are the P3 owner-gated custody
transition in the frozen `installer.py`.

```
# repo-side (owner builds and records the two printed shas):
python ceremony_bundle.py LINUX_KERNEL OUTPUT_DIR LINUX_RENEWER \
    LINUX_STORY_PROBE
#   -> ceremony-bundle.tar: the COMPLETE runtime tree per the reviewed
#      fixture nats-rollout-preservation/baseline_manifest_successor_fixture.json
#      (108 members; deterministic USTAR, mode 0o400, sorted members) +
#      capture-manifest.json (sorted compact JSON); every member sha is
#      verified against the fixture fail-closed before any output is written
#   -> root-launch-baseline-manifest.sh: the launcher template with the
#      three build-time placeholders filled (owner fills only
#      __CEREMONY_BUNDLE_PATH__ — the node-side tar location)
#   -> prints CEREMONY_BUNDLE_SHA256= and CEREMONY_CAPTURE_MANIFEST_SHA256=

# node-side (owner applies the bundle per the approved runbook):
python ceremony_runner.py --code DIR --pin SHA256 --phase PHASE \
    --lock-dir DIR -- [P1 flags...]
```

- `--pin` is the sha256 of the bundle's `capture-manifest.json` bytes
  (builder output); verification is manifest-driven per-file sha256 +
  custody (regular file, root-owned, no group/other-writable, nlink 1;
  parents walked with lstat — symlinks never followed), NO extras-scan
  (frozen `code_binding` precedent).
- The FIRST `--` splits runner flags from the forwarded P1 remainder; the
  remainder must carry a non-empty `--out-dir` (last wins). `--phase` is
  runner-owned: validated against `drift.PHASES` and injected into the
  forwarded argv (a `--phase` in the remainder is refused — no double
  specification).
- Mechanics order (fail-closed): root/platform gate → argument checks →
  code pin verification → operation lock → out-dir emptiness → in-process
  `ceremony_cli.main` → exclusive mechanics receipt → the P1 exit code is
  returned verbatim.
- Refusal dialect: exit 2 + one stderr line
  `ceremony_runner: mechanics refusal: <token>` — never a verdict, no
  artifacts (the `internal_error` refusal may add a second detail line).
  A P1 exception or an out-of-contract exit code becomes the
  `internal_error` refusal carrying the exception CLASS NAME ONLY.
- Mechanics receipt `<out-dir>/runner_mechanics.json`, schema
  `voice-staging-baseline-runner-mechanics-v1`: `schema`, `phase`,
  `code_pin_sha256`, `lock` (`{path, acquired}`), `exit_code`, `verdict`
  (0→OK / 1→HALT / 2→TOOLING). Written exclusively (O_CREAT|O_EXCL,
  0o600) only after mechanics pass and P1 returns.
- The runner does no cluster I/O (file-only + flock) and does NOT sign or
  freeze the baseline (owner Phase 5 boundary inherited from P1).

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
    oracle_test waivers_test capture_test baseline_runner_test \
    ceremony_cli_test ceremony_runner_test ceremony_bundle_test
```

Hygiene gates per commit: frozen-paths diff vs master EMPTY; zero standalone
cluster-count literals (16/45/19/18/22) in the new code; no `__pycache__`
under `scripts/staging`. Naming note: the runner module is
`baseline_runner.py` (not `runner.py`) because the frozen
`nats-rollout-preservation/` directory ships its own `runner.py` and
`oracle_test.py` puts that directory first on `sys.path`.