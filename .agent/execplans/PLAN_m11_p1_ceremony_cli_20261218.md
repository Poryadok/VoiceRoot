# M11 / P1 implementation plan — node-facing ceremony entry (DRAFT)

Status: DRAFT plan (TDD: written before production code). Branch
`stg-baseline-m11-ceremony`. Owner-gate artifact: runbook
`.agent/execplans/EXECPLAN_stg_baseline_m11_ceremony_20261218.md` (master
`c21435152029`), prerequisite P1.

## Goal

A durable, sha-pinnable, reviewed CLI that is the node-facing ceremony entry:
given the ceremony-day capture document, produce the candidate manifest, the
human-review diff, the terminal receipt, and the ceremony evidence (carrying
the phase). The owner runs it as euid-0; the assistant never runs it on the
node.

## Why it is needed (honest status)

The merged `scripts/staging/baseline-manifest/` package is pure modules only
— no `__main__`/CLI (verified 2026-12-18: `__main__` appears only in test
files). The proven ceremony flow currently lives only in the temporary M7b
dry-run scripts (`m7b_dryrun.py`, `m8_live_validation.py` — not in the repo,
not sha-pinnable). P1 productizes that flow as a reviewed artifact.

## Proven reference flow (what the CLI must reproduce)

From the M7b/M8 records (commit `d1b6e5d226ba`, TT `c3`/`c4`):

1. `baseline` dict assembled from the live capture doc + frozen records
   (`m7b_dryrun.py:267-297`): cohort/successor/infra name lists, hub
   {name, claim, pv, security}, image/actor/leaf rosters, proof_requirements,
   migration {databases, jobs:[]}, consumer_contract {digest, ssd,
   additive_rule}, evidence_policy {}, review {reviewer, evidence,
   gis_provenance_ref}, revision 1, supersedes None.
2. `capture.capture(doc, baseline, captured_at, source_sha)` →
   `{snapshot, manifest, capture_digest, diff}` (capture.py:824).
3. Equivalence: `drift.verify(manifest, snapshot, phase)` for steady/ceremony/
   scaled + mutation probes + YAML round-trip (m7b_dryrun.py:312-378).
4. Receipt: `baseline_runner.run(manifest, doc, phase, captured_at,
   active_contract, evidence_files)` → terminal receipt (baseline_runner.py:460;
   M8 live validation `m8_live_validation.py:27`).
5. Capture doc shape: `json.load(path)['doc']` (the doc is wrapped under a
   `doc` key — m8_live_validation.py:21).

## Scope (this PR)

- NEW `scripts/staging/baseline-manifest/ceremony_cli.py` + `ceremony_cli_test.py`.
- NO changes to existing modules (capture/drift/baseline_runner/loader/
  waivers/archive are imported, not modified — they are reviewed and frozen for
  this PR).
- README: add a "Ceremony CLI (P1)" subsection documenting the entry.
- Suite: `ceremony_cli_test` joins the canonical docker run (module count
  grows from 416; judge by `Ran N tests ... OK`).

## CLI design (decisions; alternatives flagged for review)

Invocation (owner, euid-0, on the node or wherever the capture doc lives):

```
python ceremony_cli.py \
  --capture-doc PATH --frozen-records PATH \
  --captured-at TS --source-sha SHA40 --phase ceremony \
  --out-dir PATH [--active-contract PATH] [--evidence-files PATH] \
  [--manifest PATH] [--verify-only]
```

- `--capture-doc` (required): raw capture document JSON (wrapped `{'doc': …}`
  or bare mapping — accept both, detect by top-level key `doc`).
- `--frozen-records` (required unless `--verify-only`): JSON of the frozen
  constants the assembly needs (DATABASES, MEDIA_ABORT_ACTIVE digest,
  HUB_SECURITY_FROZEN, PROOF_TYPES, ADDITIVE_RULE_REF, EXPECTED_SUCCESSORS,
  EXPECTED_INFRA_DEPLOYS, EXPECTED_STS, HUB_NAME, DATAPVC). DECISION: a single
  reviewed `frozen-records.json` committed to the repo (sha-pinned with the
  bundle) rather than the CLI reading frozen sources directly (decouples the
  CLI from `nats-known-baseline`/`stage_runtime.py` internals). ALTERNATIVE
  (flagged): read frozen sources directly — rejected (couples + re-derives).
- `--captured-at` (required): canonical uppercase-`Z` (capture enforces).
- `--source-sha` (required): 40-hex (loader/capture enforce).
- `--phase` (required): one of `ceremony|steady|scaled` (drift.PHASES).
- `--out-dir` (required): artifact destination.
- `--active-contract` / `--evidence-files` (optional): supplied → the receipt
  slot is `provided:true` and checked; unsupplied → `provided:false` (never a
  silent pass — baseline_runner contract).
- `--manifest` + `--verify-only` (optional): verify an EXISTING (frozen)
  manifest against the capture doc without regenerating a candidate (steady-
  state check; the candidate-regeneration path is the ceremony). DECISION:
  include — cheap, and it is the post-ceremony steady-state entry.

Steps (ceremony mode):
1. Load frozen records; assemble baseline (ported `m7b_dryrun.py:267-297`
   logic, as a tested pure function `assemble_baseline(doc, frozen)`).
2. `capture.capture(doc, baseline, captured_at, source_sha)` → candidate +
   diff + capture_digest.
3. Write `candidate_manifest_v1.yaml`, `baseline_record.json`
   {capture_digest, captured_at, source_sha, verifier_version, phase},
   `diff_dispositions.json`.
4. `baseline_runner.run(candidate, doc, phase, captured_at, contract, evidence)`
   → receipt.
5. Write `terminal_receipt.json` and `ceremony_evidence.json`
   {phase, receipt_schema, receipt_ok, capture_digest, captured_at, phase
   source} — **phase carried in ceremony evidence** (M11 note: the receipt
   schema does not bind phase; README ~line 88).
6. Write `summary.txt` (human-readable verdict) and exit.

verify-only mode: steps 4-6 against `--manifest` (no candidate regeneration).

Exit codes (honest distinction):
- `0` — receipt.ok is True (terminal verdict OK).
- `1` — receipt.ok is False (HALT verdict — a real result, recorded as HALT).
- `2` — tooling/argument error (ManifestError/CaptureError/DriftError/
  RunnerError/IO/argparse) — never conflated with a HALT verdict.

Purity/determinism: no cluster I/O; file-only; sorted-key JSON/YAML output;
same inputs → byte-identical artifacts. Inputs are never mutated (M7b proved
capture does not mutate; the CLI re-checks).

## Honest boundaries

- The CLI does NOT sign or freeze the baseline. Freezing baseline authority #2
  (sign/freeze manifest rev 1) is the owner's step (runbook Phase 5); the CLI
  produces the receipt + candidate as EVIDENCE for that owner decision.
- Unsupsplied contract/evidence slots stay `provided:false`.
- A HALT verdict is recorded as HALT; no waiver converts it to a pass.
- The assistant never runs the CLI on the node; no Stage-B/C commands.

## Test matrix (RED first)

Fixtures: reuse the existing capture-test fixtures in `capture_test.py` (do
NOT commit the 218 KB live capture doc; the assembly regression pin below is
a one-time manual verification against the M7b artifact, recorded in the PR,
or a small committed fixture if review prefers a CI pin).

1. Happy path (ceremony): valid doc + frozen records → artifacts written,
   receipt.ok True, exit 0.
2. HALT path: mutated doc (digest/replica/marker drift) → receipt.ok False,
   exit 1 (verdict, not error).
3. Missing/invalid args → exit 2 (no traceback leak; honest message).
4. Malformed capture doc → CaptureError → exit 2.
5. Phase validation: invalid phase → exit 2; `ceremony` phase → drift uses
   ceremony replicas (differs from steady on the same doc).
6. Phase-in-evidence: `ceremony_evidence.json` carries the phase (M11 note).
7. provided:false: no `--active-contract`/`--evidence-files` → receipt slots
   `provided:false`; supplied → `provided:true` and checked.
8. Assembly regression pin: `assemble_baseline(m7b_doc, frozen) + capture`
   reproduces `candidate_manifest_v1.yaml` / `capture_digest 4522aedd…`
   (manual verification recorded in the PR; CI fixture optional per review).
9. Determinism: same inputs → byte-identical artifacts (two runs).
10. Input non-mutation: doc + frozen records unchanged after the run.
11. YAML round-trip: written candidate reloads via `loader.load_manifest`
    identically.
12. verify-only: `--manifest` path skips regeneration, verifies against doc.
13. Wrapped vs bare capture doc: both shapes accepted.
14. Exit-code distinction: HALT (1) vs tooling error (2) are never conflated.

## Review plan

Two independent review rounds (fresh read-only subagents, English prompts),
per project workflow. Reviewer temp mirror MUST include repo-root SOURCE
files (oracle_test loads them) — same constraint as M10. Mutations only on
temp copies outside the repo. Verify subagent claims before trusting.

## Suite integration

Canonical docker (judge by `Ran N tests … OK`, `PYTHONDONTWRITEBYTECODE=1`,
`--network none`, image `voice-staging-py312-yaml`):
add `ceremony_cli_test` to the module list; record the new count.

## Open questions (flagged for review rounds / owner)

- Q1: frozen-records as a single committed JSON (recommended) vs reading
  frozen sources directly. 
- Q2: assembly regression pin — manual (M7b artifact, recorded in PR) vs a
  small committed fixture (CI pin). 
- Q3: does the owner want a `--freeze-record` output (unsigned freeze
  manifest the owner signs out-of-band), or is the receipt + candidate enough
  for the owner's Phase 5 sign/freeze?

## Next steps (after this plan)

1. RED: `ceremony_cli_test.py` (matrix above) — fails (no implementation).
2. GREEN: `ceremony_cli.py` + `assemble_baseline` + README subsection.
3. Suite green (local + canonical docker); hygiene gates (frozen diff empty,
   no cluster-count literals, no `__pycache__`).
4. Two review rounds; dispositions; PR on `stg-baseline-m11-ceremony`.
5. Then P2 (runner mechanics migration, M8 scope split). Owner runbook
   approval (P3) + ceremony execution remain owner-gated.

## Review round 1 — dispositions (2026-12-18)

Reviewer A: APPROVE (0 blocker / 0 major / 0 minor; 3 nits; 2 observations).
Reviewer B: FINDINGS (1 major, 5 minor, 3 nits; no blocker). All findings
accepted without pushback; fixes + tests landed in the dispositions commit.
Reports: `m11_p1_review_r1_a.md` / `m11_p1_review_r1_b.md` (review temp dir).

- **M-1 (major, B)** — `_hub_pv` used an unguarded `doc.get('pvcs', {})`
  chain: a non-mapping `pvcs` raised an uncaught AttributeError that
  escaped `main()` (process exit 1 + traceback — tooling error conflated
  with the HALT verdict). Empirically verified before the fix (probe:
  `AttributeError: 'list' object has no attribute 'get'`). Fix: isinstance
  guard mirroring `_workload_index` + a final `except Exception -> 2`
  catch-all in `main()` so no unexpected tooling bug can ever surface as a
  verdict. New test `test_malformed_pvcs_exit_two` (also covers M-5).
- **M-2 (minor, B)** — the required-keys test covered only a subset of the
  keys; dropping `renderer` from `FROZEN_REQUIRED_KEYS` survived the suite.
  Fix: the test pins `REVIEWED_FROZEN_KEYS` (exact set equality) and
  enforces every key by deletion.
- **M-3 (minor, B)** — the determinism test compared two consecutive
  same-process runs; a second-granularity wall-clock mutant survived.
  Fix: `time.sleep(1.05)` between the runs.
- **M-4 (minor, B)** — no test made the verdict phase-sensitive (a
  hardcoded `'ceremony'` phase survived). Fix: `assemble_baseline` passes
  the optional `lifecycle_overrides` frozen key through verbatim (defensive
  copy; capture owns shape validation); new
  `test_lifecycle_override_makes_phase_decisive` (same doc: ceremony exit
  0, steady exit 1) + `test_lifecycle_overrides_passthrough` (copy, not
  alias; absent key never invented).
- **M-5 (minor, B)** — malformed `pvcs` shapes now tested (exit 2, no
  traceback); with M-1 fixed they fail closed at assembly.
- **M-6 (minor, B)** — the `--evidence-files` provided path is now tested:
  `{}` trivially satisfies the recorded `retained_files` gap
  (`provided:true, ok:true`, exit 0); a non-mapping document is a
  RunnerError (exit 2).
- **N-1 (nit, A)** — frozen-records provenance citation disambiguated:
  `migrations.py:12-13` -> `nats-rollout-preservation/migrations.py:12-13`
  (`scripts/dev/migrations.py` is a different file). Data unchanged.
- **N-2 (nit, A)** — verify-only bad-manifest stderr no longer doubles the
  `manifest:` prefix; the loader's self-describing message passes through.
- **N-3 (nit, A)** — dead `isinstance(diff, list)` branch removed
  (`diff_manifests` always returns a list).
- **N-1 (nit, B)** — honest artifact-name note: this plan originally named
  the diff artifact `diff_dispositions.json`; the CLI ships `diff.json`
  (mechanical delta rows only). Dispositions are owner-authored in Phase 3
  (runbook); the CLI never authors them. README + tests match the code.
- **N-2 (nit, B)** — flag pairing enforced: `--manifest` without
  `--verify-only` -> exit 2; `--verify-only` with `--frozen-records` or
  `--source-sha` -> exit 2 (no silent ignores). Tests added.
- **N-3 (nit, B)** — tooling-error tests now assert the honest stderr
  message (`tooling error` + a specific fragment), not just the exit code.
- **O-1 (obs, A)** — no code change: ExecPlan line citations in the
  frozen-records provenance block are inherited verbatim from the proven
  M7b record; some ranges shifted in the living ExecPlan. Reviewer A
  independently verified every DATA value against its cited source.
- **O-2 (obs, A)** — no code change: cohort comes from the frozen records
  instead of a live derivation (M7b derived it live); this matches the
  plan's frozen-records design, and rep-0 semantics are guarded downstream
  by the drift verifier.

Post-fix validation: suite 462/462 local + canonical docker
(`voice-staging-py312-yaml`, `--network none`); regression pin PASS
(`capture_digest 4522aedd...` + manifest identical to the M7b candidate,
loader round-trip); hygiene gates clean (frozen-paths diff EMPTY, no
cluster-count literals in the new `.py`, no `__pycache__`).

## Review round 2 — dispositions (2026-12-18)

Two fresh independent reviewers on the clean mirror at `b234b7f7898e`
(including `.agent/`; reports `m11_p1_review_r2_c.md` / `_d.md`):

- **Reviewer C** (fix verification + mutation battery): **APPROVE** — all
  14 round-1 findings verified genuinely fixed; M-1 empirically
  re-verified (3 probe cases + handler-chain order); mutations (a) drop
  `renderer`, (b) hardcoded phase, (c) wall-clock timestamp all CAUGHT;
  suite 462/462 + pin reproduced. New non-blocking: R2C-1, R2C-2,
  Obs-1..3.
- **Reviewer D** (boundary/contract re-audit): **FINDINGS** — 2 minor
  (D-1, D-2), 2 nit (D-3, D-4), no blocker/major. All hard boundaries
  pass (no sign/freeze capability; verdict paths emit only 0/1;
  unsupplied slots stay `provided:false`; no cluster I/O; evidence
  phase-tagged); 14 frozen files SHA256-identical to the merged package;
  `migrations.py:12-13` citation + 16 database names verified; suite
  462/462.

Every claim was independently re-verified by the assistant with probes
before action. Dispositions:

- **D-1 (minor, FIXED)** — `KeyboardInterrupt`/`BaseException` escapes
  `main()`: `except Exception` does not catch `BaseException`.
  Empirically: in-process escape; Windows subprocess rc `0xC000013A`;
  POSIX subprocess rc **130** (correction to D's report:
  `KeyboardInterrupt` itself exits 130 on POSIX, not 1 — other
  `BaseException` subclasses exit 1 = HALT-verdict conflation). Also
  unittest re-raises `KeyboardInterrupt`, so pre-fix it KILLS the test
  runner. Fix: final `except BaseException` handler → clean exit 2
  (`interrupted` message for KeyboardInterrupt, generic internal
  message otherwise); the earlier `SystemExit` handler still serves
  argparse (`--help`/usage unchanged). Post-fix: Windows + POSIX
  subprocess exit 2, in-process exit 2, no traceback.
- **D-2 (minor, FIXED)** — timestamp gating asymmetry: the canonical-shape
  regex is not calendar validation, and its unicode-aware `\d` let
  non-ASCII digits through. Empirically (pre-fix): verify-only accepted
  `2026-02-30` / `2026-13-01` / `T25:00:00` / Arabic-Indic digits with
  exit 0, recording them in receipt provenance; ceremony mode rejected
  calendar-impossible values only downstream (loader gate). Fix:
  explicit `[0-9]` digit classes (mirroring capture.py's frozen policy
  "unicode-digit forms are rejected HERE") + calendar parse via
  `datetime.datetime.fromisoformat` (mirroring `loader._check_timestamp`)
  in `_validate_common` — both modes gated at the CLI layer with one
  honest message. Post-fix: all 4 bogus shapes → exit 2 in both modes;
  canonical TS unaffected; no receipt written on rejection.
- **D-4 (nit, FIXED)** — explicitly supplied empty paths were silently
  treated as unsupplied: `--evidence-files ''` / `--active-contract ''`
  → exit 0 with `provided:false` (an unset shell variable would silently
  degrade the owner's invocation); required path flags failed with raw
  OS-specific messages. Fix: `_validate_common` rejects explicitly
  supplied empty values for all six path flags (`empty value not
  allowed`). Post-fix: all tested flags → exit 2 with the CLI message;
  CWD untouched.
- **D-3 (nit, RECORDED, no change)** — `--help` exits 0 (`SystemExit(0)`
  via the argparse handler); standard CLI behavior, no verdict artifacts
  produced. Changing it would be non-standard; kept.
- **R2C-1 (nit, RECORDED, no change)** — the two M-1 layers (isinstance
  guard + catch-all) are each individually unpinned; the composite
  mutant (guard+catch-all removed) is CAUGHT; shipped code is correct
  (self-verified: guard reverted alone → 46/46 OK, exit-2 contract held
  by the catch-all). Optional hardening (assert the guard's specific
  message in `test_malformed_pvcs_exit_two`) deferred to a future
  reviewed PR — no post-round-2 changes without re-review.
- **R2C-2 (nit, RECORDED, no change)** — unreachable `if not
  args.source_sha` check in `_run_ceremony`: `_validate_common`'s SHA40
  check runs first (verified: SHA40 gate precedes the mode dispatch).
  Harmless dead defense, same family as the removed A-N3; cleanup
  candidate for a future PR.
- **Obs-1..3 (C) recorded** — verify-only has no supplied
  contract/evidence test (code path probe-verified); B's F-section notes
  carry no disposition entries (they are reviewer notes, not findings);
  argparse-usage tests assert no-traceback only (cosmetic).
- **Mirror hygiene (D observation, CONFIRMED)** — the round-2 review
  mirror contained a live `.git` gitfile (robocopy `/XD` excludes
  directories, but a worktree's `.git` is a file): reviewers C/D had
  potential git access to the live repo; both operated read-only and the
  repo state was verified clean afterwards. The round-3 mirror excludes
  the `.git` file.

RED-first: 4 new tests fail pre-fix (12 subTest failures across the
three CLI-level tests + the `KeyboardInterrupt` test killing the runner,
both recorded). Post-fix validation: suite **466/466** local + canonical
docker (`voice-staging-py312-yaml`, `--network none`); regression pin
PASS unchanged (`capture_digest 4522aedd...` + M7b candidate identical,
loader round-trip); D-1/D-2/D-4 probes re-run clean (both platforms for
D-1); hygiene gates clean (frozen-paths diff EMPTY, no cluster-count
literals, no `__pycache__`).

## Review round 3 — delta-verification result (2026-12-18)

Fresh independent reviewer E delta-verified the round-2 dispositions
commit `abb613f64b3c` from a clean mirror (no `.git` gitfile anywhere —
the round-2 mirror-hygiene issue is fixed; docker suite run used a `:ro`
mount; mirror blobs SHA256-identical to the commit):

- **Verdict: APPROVE** — 0 blocker, 0 major, 0 minor, 0 code nits.
- **D-1 verified**: handler chain order proven (SystemExit `:560`
  precedes BaseException `:578`; verdict paths are `return`s inside the
  try); in-process KeyboardInterrupt / custom BaseException → exit 2,
  honest stderr, no artifacts; HALT still exit 1; `--help` still 0;
  subprocess exit **2 on Windows native AND docker POSIX** for both
  exception kinds; pre-fix re-measurement matches the record exactly
  (Windows `0xC000013A`; POSIX 130 for KeyboardInterrupt / 1 for other
  subclasses); unittest runner-kill reproduced.
- **D-2 verified**: all 4 bogus shapes → exit 2 in BOTH modes with
  CLI-level `--captured-at` messages, no receipt/evidence/summary
  artifact written (validation precedes `os.makedirs`); over-rejection
  check: canonical TS, leap day `2024-02-29`, `23:59:59` boundaries,
  leap-year boundary → exit 0 in both modes.
- **D-4 verified**: all six path flags reject explicitly supplied
  empties (exit 2, trap dir stays empty — zero CWD pollution);
  legitimate invocations with supplied contract/evidence slots
  unaffected (`provided:true, ok:true`); error-wins ordering documented
  (`--verify-only` + `--frozen-records ''` → empty check wins, both
  paths exit 2, no conflation).
- **Recorded-without-change honesty confirmed**: D-3 (`--help` → 0),
  R2C-1 (no guard-message assertion added), R2C-2 (dead `source_sha`
  check still present), plan coverage cross-checked against BOTH round-2
  reports; RED-first record reproduced exactly (12 subTest failures:
  4+3+5 + runner kill); POSIX-130 correction empirically confirmed.
- **Suite + pin**: 466/466 OK from the mirror natively AND on canonical
  docker; regression pin exact (`capture_digest 4522aedd…` + manifest
  dict-identical via loader round-trip); mirror hygiene clean (no
  `.git`, no `__pycache__`).
- **E-N1 (nit, documentation completeness, CLOSED here)**: D's round-2
  observation O-3 (PowerShell suite exit-1 unittest stderr artifact;
  judged by the `OK` line) was not re-listed in the round-2
  dispositions section above. It is an environmental review-method note
  already recorded in round-1 reviewer B's report and round-2 reviewer
  C's §8, re-confirmed by round 3 (both suite runs exited 1 with
  `OK`). Nothing is materially dropped; noted here so the completeness
  audit is exact. No code action.

No code changes in round 3: the only commit after `abb613f64b3c` on
this branch is this documentation record (verified docs-only diff
before commit). Merge gate satisfied: round-3 APPROVE recorded.
