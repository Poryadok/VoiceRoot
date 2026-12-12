# ExecPlan: F13/F54 history-audit event-identity extension (sweep-anchor qualification)

- Date: 2026-12-07
- Tracker: TTenrec CI-HISTORY-AUDIT (comments c60, c78, c79, c88, c98, c101, c104)
- Worktree/branch: `D:\Git\Voice-f13-identity`, branch `ci/f13-identity-extension` @ `84399f85bb40` (= origin/master HEAD)
- Status: IN PROGRESS — M1 design freeze complete (2026-12-07); M2 (TDD scopes A→B→C) next
- Owner decision (TT c104, 2026-12-07): implement option (i) "extend identity semantics" now as quiet
  parallel work; the merged de-scope (PR #1248) stays in effect as interim state. Activation is a
  separate, gated final step.

## Purpose

Make `voice-history-audit` runs legitimately pass the provenance verifier when triggered by
`schedule` or `workflow_dispatch`, so the F54 production-history audit class can run on scheduled
nightly runs again — without weakening any existing contract, without fabricating events, and
without touching the de-scope `if` until the very final activation step.

The mechanism is an **additional, independently-typed and independently-evidenced qualification
path** — a "master sweep-anchor" identity — layered beside (not inside) the existing
`bridge_master_event` / push / PR-merge contracts. Predecessor contracts remain byte-for-byte
unchanged (c79: "No verifier relaxation or invented evidence").

## Context

### Root cause (verified in source)

The chain that makes schedule/dispatch runs deterministically red:

1. **Empty base.** For non-push/non-PR events `scripts/ci/resolve-voice-r22-base.sh:28-30` resolves
   a wildcard base and reports `base_origin=fallback` (contract shell `voice-db-runtime-provisioning-contract_test.sh:5327-5333`).
2. **`native_p3_prepare` fails its 3-parent check** (shell :4055-4081; the check itself at :4062-4067).
   The master tip is an ordinary 2-parent PR merge (e.g. HEAD `84399f85bb40`) or a normal commit —
   the F54 anchor `d1727a21` is a 1-parent commit and merely an ancestor. Three-parent merges exist
   on master (e.g. `df45daf7…`, `df6cca5d…`, `6da2262e…`) but are not the tip and cannot be required
   of every future run.
3. **Even if prepare passed, the authority verifier rejects the event**: `scripts/ci/f13_native_p3_authority.py:23-58`
   `qualify` chains into `f13_current_source.py` `_event` (:409-431) which accepts only
   `push:refs/heads/master` and `pull_request:refs/pull/*/merge` (shell dispatch arms at :3580-3587);
   anything else returns 1 → `Rejected` propagates with no fallback (:498-518 `_production_qualify`,
   3-parent requirement at :506-507).
4. **`native_p3_active=false`**, so the F54 production collector guard (shell :3512-3524, guard at
   :3515) returns 1 without writing the category file → the collector dispatch (:6499-6592) reports
   `category=unknown base_origin=fallback` → exit 1 (:6564-6581).
5. The `duplicate_guarded_owner` CI_DIAG lines in red logs (`main.go@6d4a11dd`, `repeated.go@833b7d69`)
   are synthetic negative-fixture stderr from PASSING tests — not the root cause (verdict §2/§4).

### De-scope state (interim, stays until M5)

- `.github/workflows/ci.yml:503-543`: `voice-history-audit` job; de-scope `if` at :513-517 keeps the
  class to `pull_request` + `history_audit == 'true'` + not quarantined.
- Class is NOT in any `ci-gate` `needs` — asserted by `scripts/ci/full_validation_gate_test.py:126-133`
  (schedule/dispatch absent from audit `if`; :133 asserts no gate needs).
- PR-event audits during development: implementation PRs touch `scripts/ci/f13_*`, which fires the
  `history_audit` path filter (`.github/ci/path-filters.yml:229-233`). PR-event collection has never
  worked for this class (c98) and fails `release_executed_carrier` on PR events (c78) — the PR merge
  candidate is 2-parent, structurally red under the existing contract. PR-profile script suites are
  unaffected: `VOICE_CONTRACT_PROFILE=current` exits at shell :482-487 before the F13 collector
  (confirmed :483-487; `local_ci_staging_worker.py:546` uses `current`).
- Debt ledger entries to close at activation: `docs/todo/ci.md:224-228` (2026-11-13 residual and the
  2026-12-07 de-scope entry).

### Hard constraints (owner + c79)

- Do NOT weaken `bridge_master_event` (`f13_current_source.py:37-39`; 3-parent + result-tree
  obligations at :42-43, :50-51).
- Do NOT remove the `native_p3_active` guard (shell :3515).
- Do NOT make `duplicate_guarded_owner` fail-open (stays fail-closed).
- Predecessor contracts unchanged (c79). New path is additive with its own proof obligations.
- Event synthesis is forbidden: `docs/todo/ci.md:227` — "Synthesizing a schedule-bound event
  identity would fabricate an event and is not allowed." The sweep-anchor is a state/sweep identity,
  not a fake event.
- De-scope `if` untouched until M5 (final activation step).
- TDD RED-first per behavior; safety-surface re-pins (`WORKFLOW_SHA256` in
  `scripts/ci/local_ci_matrix_inventory.py:14`; `SAFETY_SURFACE` in `scripts/ci/local_ci_routing.py:27-33`)
  required for any ci.yml / routing-test change.
- Git safety: normal commits, push promptly, no rebase/amend/force-push.

### Design direction (c79 successor ceremony + c88 record precedent)

A new, separately-typed **"master sweep-anchor"** qualification: a reviewed snapshot record of the
provenance-relevant surface — guarded paths per `f13_path_is_guarded` (shell :3395-3407), protected
artifacts, unit closures, F54 archive, executed-carrier bytes — plus an owner map, published as a
source-only record commit per the c88 precedent (record commit as direct child of reviewed source;
exactly-N new evidence files under `docs/testing/`; all blob digests checked; SHA256 pins computed
from committed blob bytes, never transcribed). Prior art: branches `codex/a2-history-successor`
(record `ad5aa28465e4`, direct parent `ffad84570c38`), `-v2`, `-v3` — matching the current pins at
`f13_current_source.py:11-16`.

Proof obligations of the sweep-anchor path:

1. **Branch binding**: event ∈ {`schedule`, `workflow_dispatch`} ∧ `ref == refs/heads/master` ∧
   `event_sha == HEAD` ∧ repository is non-shallow.
2. **Pinned record**: sweep record committed with its SHA256 and a predecessor block chaining to the
   reviewed source; the record pins a frozen foundation commit.
3. **Executed-carrier self-binding**: the executed verifier bytes match the pinned carrier, allowing
   only the identity-repin delta or a versioned record chain (mirrors `f13_current_source.py:334-347`
   `_check_carrier` / `current_carrier_delta` / `current_executed_carrier`).
4. **Guarded-surface equality at run time**: guarded paths and protected artifacts must equal the
   record at run time; non-guarded drift is admitted (this is what keeps the path sustainable across
   ordinary merges).
5. **Owner-uniqueness recheck** failing closed via the existing `duplicate_guarded_owner` machinery.
6. **FALSE_FLAGS preserved**: `runtime_pass`, `activation_authority`,
   `current_or_future_path_authority` (`f13_current_source.py:17`) never flip on this path.

Distinct from `bridge_master_event`; no existing contract is altered.

## Scope

### In scope

- New sweep-anchor qualification module + tests under `scripts/ci/` (new `f13_*` files; additive).
- Sweep record publication ceremony (record commit + `docs/testing/` evidence files) per c88.
- Contract-shell collector arm: a new event dispatch arm admitting schedule/dispatch on
  `refs/heads/master` only through the sweep-anchor qualification; existing arms untouched.
- Routing tests (`fast-gate-routing_test.py:275-302`), `full_validation_gate_test.py` de-scope
  assertions (:126-133), ci.yml `if` restoration at M5 only, pins re-pinned in the same commit.
- Activation at M5: restore `schedule` + `workflow_dispatch` (profile=full, bound to
  `refs/heads/master`) triggers, remove de-scope `if`, close `docs/todo/ci.md:224-228` ledger
  entries, update `docs/TESTING.md:1140-1157`.
- M6: prod-deploy baseline consumer re-verification (`scripts/ci/voice_history_baseline.py:19-56`
  `find_nightly`, event=schedule/branch=master/conclusion=success at :59-64; consumed by
  `.github/workflows/prod-deploy.yml:71-81`).

### Out of scope

- Any change to `bridge_master_event`, `release_master_event` (`f13_release_source.py:659-695`),
  `_production_qualify`, `qualify` fallback structure, or predecessor record pins.
- Any relaxation of the `native_p3_active` guard, `duplicate_guarded_owner`, or FALSE_FLAGS.
- Event synthesis of any kind (docs/todo/ci.md:227).
- Federation, auth, realtime (hard boundaries, AGENTS.md).
- Reverting the de-scope before M5 (interim state stays).
- Redefining the prod-deploy baseline mechanism beyond re-verification (c101 deferral resolved in
  M6 only if evidence shows the original mechanism must change).

## Milestones

- **M1 — Design freeze.** Sweep-anchor schema, proof obligations, record-commit ceremony script, and
  write-scope partition signed off. No behavior code. Deliverable: this plan's design section frozen
  + a `docs/testing/` schema sketch.
- **M2 — Implementation (TDD, RED-first).** Three non-overlapping write scopes (A/B/C below) land
  through one PR each or one stacked PR series; safety-surface re-pins ride with the ci.yml/routing
  change commit. De-scope `if` untouched in every M2 commit.
- **M3 — Successor ceremony per c79.** Independently reviewed sweep record: reconstructed
  source/history + owners, frozen foundation commit, direct-child source-only record commit,
  reviewed carrier, exact SHA256 pins computed from committed blobs. Separate reviewer, separate
  commit, TT comment with record digest.
- **M4 — Verification.** Terminal PASS of the unchanged historical producer on an exact current
  master event per c60 acceptance, with complete log, phase timings, validator identity, regressions.
  Includes the acceptance-run-type decision (see Open Questions) and the dev-window PR-red handling
  (quarantine via documented CI-UNBLOCK mechanism, gate-policy.md:130-153, TT task ref + green
  return run; or accept red since the class is not in ci-gate needs — full_validation_gate_test.py:133).
- **M5 — Activation.** Restore schedule + workflow_dispatch (profile=full, master-bound) triggers;
  remove de-scope `if`; re-pin WORKFLOW_SHA256 + SAFETY_SURFACE in the same commit; update routing
  tests; close docs/todo/ci.md:224-228; update docs/TESTING.md:1140-1157. Push promptly.
- **M6 — Prod-deploy baseline re-verification.** After at least one successful scheduled nightly,
  confirm `find_nightly` resolves the new run unchanged; document c101's deferred "baseline
  redefinition" as no-longer-needed (or file the gap properly in docs/todo if it changed shape).

## Detailed Steps

### Write-scope partition (non-overlapping; M2)

| Scope | Files | Owner |
|---|---|---|
| A — sweep module + unit tests | `scripts/ci/f13_sweep_anchor.py` (new), `scripts/ci/f13_sweep_anchor_test.py` (new), `scripts/ci/f13_sweep_anchor_integration_test.py` (new) | implementer A |
| B — shell collector arm + shell fixtures | `scripts/ci/voice-db-runtime-provisioning-contract_test.sh` (collector dispatch arm only, ~:6499-6592 and the event-dispatch arms ~:3580-3587), shell-level fixture files | implementer B |
| C — routing + workflow + pins + docs | `scripts/ci/fast-gate-routing_test.py`, `scripts/ci/full_validation_gate_test.py`, `scripts/ci/local_ci_matrix_inventory.py:14`, `scripts/ci/local_ci_routing.py:27-33`, `docs/TESTING.md`, `docs/todo/ci.md` | implementer C |

Rules: scope C commits MUST include the pin re-pins in the same commit as any ci.yml/routing-test
change (safety-surface rule). No scope edits files owned by another. Scope B never edits the
`native_p3_active` guard line (:3515) or `f13_path_is_guarded` (:3395-3407).

### M1 steps

1. Freeze sweep-record schema (JSON under `docs/testing/`): frozen foundation commit; guarded-path
   manifest with per-path blob digests (from `f13_path_is_guarded` list); protected-artifact digests;
   unit-closure list; F54 archive digest; executed-carrier byte digest; owner map; predecessor block
   (previous record digest or genesis marker); `version` string (e.g. `F13-SWEEP-ANCHOR-v1`).
   RED spec (design-level): schema validator test rejects records with missing predecessor block,
   missing owner map, or non-hex digests.
2. Write the record-publication procedure (manual ceremony doc + helper script `scripts/ci/f13_sweep_record_publish.py`
   if needed) mirroring c88: record commit is direct child of reviewed source; exactly-N evidence
   files; all blob digests verified; SHA256 pins computed from `git cat-file blob` bytes only.
3. Sign-off TT comment on CI-HISTORY-AUDIT.

### M2 steps (RED → GREEN per behavior)

Scope A (module):
- A1 RED: `bridge_event`-parallel `sweep_anchor_event(event, ref, sha, shallow)` returns True only
  for (schedule|workflow_dispatch) ∧ refs/heads/master ∧ sha==HEAD ∧ not shallow; False for
  feature-branch dispatch, shallow clones, wrong ref. GREEN: implement; all existing
  `bridge_master_event` tests (f13_current_source_test.py, 5 tests) still pass unchanged.
- A2 RED: record verification — pinned record SHA256 + predecessor block + frozen foundation commit
  all match; any mismatch → Rejected. Include versioned-record-chain acceptance.
- A3 RED: executed-carrier self-binding allows only identity-repin delta (mirror
  `_check_carrier` at f13_current_source.py:334-347); arbitrary carrier drift → Rejected.
- A4 RED: guarded-surface equality — guarded-path digests equal at run time; non-guarded file
  drift admitted; guarded-file drift → Rejected.
- A5 RED: owner-uniqueness recheck fails closed via `duplicate_guarded_owner` semantics (never
  fail-open).
- A6 RED: FALSE_FLAGS never set on the sweep path (assert all three flags absent/False in every
  emitted result).
- A7 RED: `applicable()` / `_event`-parallel entry returns the sweep qualification type distinct
  from `bridge_master_event`; a push/PR-merge event still takes the existing path (predecessor
  contracts untouched — regression test asserting old tests pass byte-identically).

Scope B (shell):
- B1 RED: new collector dispatch arm — `VOICE_CI_EVENT_NAME=schedule` with ref=master +
  sweep-anchor env vars → collector proceeds past :3515 guard ONLY when the module returns
  sweep-qualified; without qualification → still exit 1 (guard intact).
- B2 RED: `workflow_dispatch` with `profile=full` on refs/heads/master behaves like B1;
  dispatch on non-master ref → fail.
- B3 RED: `category=unknown base_origin=fallback` path (:6564-6581) unchanged for unqualified
  events.
- B4 GREEN: wire arm into dispatch at :6499-6592 without altering existing arms; run
  `voice-db-runtime-provisioning-fast-test` locally (Makefile:608-616).

Scope C (routing/workflow/pins/docs):
- C1 RED: `fast-gate-routing_test.py` expects history-audit routing unchanged in M2 (de-scope still
  in effect) — pins updated if ci.yml bytes change (they must not in M2).
- C2 GREEN-if-needed: pin re-pin helper run (`local_ci_matrix_inventory.py` / `local_ci_routing.py`
  consistency check) — must be a no-op in M2 since ci.yml is untouched; test asserts no-op.
- C3 RED-first doc updates deferred to M5 (kept out of M2 commits so the de-scope state is
  internally consistent).

### M3 steps (successor ceremony)

1. Freeze foundation commit = the merge commit of the M2 series.
2. Independently reviewed record commit: direct child of foundation; evidence files under
   `docs/testing/f13-sweep-anchor-v1/`; reviewer distinct from implementers; TT comment with record
   digest + blob verification transcript.
3. Pins (`SWEEP_RECORD_COMMIT`, `SWEEP_RECORD_SHA256`) land in a follow-up commit on master via the
   normal PR flow; carrier delta limited to the identity-repin.
4. c79 checklist satisfied: reconstructed source/history, owners, frozen foundation, direct-child
   source-only record, later reviewed carrier, exact pinned evidence, unchanged predecessor
   contracts, genuine full producer/hosted audit (M4 provides the last item).

### M4 steps (verification)

1. Dev-window PR handling decision (see Open Questions Q1); if quarantine: CI-UNBLOCK per
   gate-policy.md:130-153 with TT task ref; green return run required.
2. Acceptance run: terminal PASS of the unchanged historical producer on an exact current master
   event (c60): complete log, phase timings, validator identity, regressions all captured.
   Evidence checklist:
   - [ ] Audit log artifact (voice-history-audit-<sha>-<attempt>, ci.yml:537-543) attached/linked.
   - [ ] Phase timings present in log.
   - [ ] Validator identity (module VERSION + record digest) printed and matches pins.
   - [ ] Regression suite results (f13_current_source_test, f13_base_bridge_test,
         f13_release_source_test, voice_history_baseline_test) attached.
   - [ ] `category=known` produced; no `category=unknown` lines.
   - [ ] FALSE_FLAGS absent from emitted evidence.
3. TT comment on CI-HISTORY-AUDIT with the c60 evidence block.

### M5 steps (activation — the only step that touches the de-scope `if`)

1. ci.yml :513-517: remove de-scope `if`; add `schedule` trigger + `workflow_dispatch` input
   `profile` default `full`; dispatch condition binds `github.ref == 'refs/heads/master'`.
2. Same commit: re-pin `WORKFLOW_SHA256` (local_ci_matrix_inventory.py:14) and `SAFETY_SURFACE`
   (local_ci_routing.py:27-33); update `fast-gate-routing_test.py:275-302` and
   `full_validation_gate_test.py:126-133` assertions to the restored shape.
3. docs/todo/ci.md:224-228 — close both ledger entries with pointers to M4 evidence.
4. docs/TESTING.md:1140-1157 — replace the de-scope paragraph with the sweep-anchor description.
5. Commit, push promptly, watch the first scheduled run.

### M6 steps (prod-deploy consumer)

1. After ≥1 successful scheduled nightly, run `voice_history_baseline.py` resolution locally/CI and
   confirm it picks the new run (event=schedule, branch=master, conclusion=success — :59-64).
2. prod-deploy dispatch audit (prod-deploy.yml:83-94, VOICE_CI_EVENT_NAME=workflow_dispatch,
   profile=full, checkout at inputs.image_tag): decide per Open Questions Q2 whether arbitrary
   image_tag checkouts stay operator-skip or get their own identity; record decision.
3. Resolve c101 deferral: if the original baseline mechanism resumes unchanged, comment on
   CI-HISTORY-AUDIT that no redefinition is needed; otherwise file the gap in docs/todo/*.md
   (never invent behavior — AGENTS.md).

## Validation

### Local (Windows, runnable here)

```
python -m unittest scripts.ci.f13_current_source_test      # 5 tests — predecessor regression
python -m unittest scripts.ci.f13_base_bridge_test         # 16 tests — predecessor regression
python -m unittest scripts.ci.f13_release_source_test      # 37 tests — predecessor regression
python -m unittest scripts.ci.voice_history_baseline_test  # 11 tests — consumer regression
python -m unittest scripts.ci.f13_sweep_anchor_test        # new (M2 scope A)
python scripts/ci/fast-gate-routing_test.py                # routing (scope C)
python scripts/ci/full_validation_gate_test.py             # de-scope/needs assertions
python scripts/ci/local_ci_matrix_inventory.py             # pin consistency
make voice-db-runtime-provisioning-fast-test               # Makefile:608-616 (fast shell subset)
```

### Hosted CI only (Linux/Docker-dependent)

- `make voice-db-runtime-provisioning-contract-test` (full contract shell, ~4.6–6.7 min hosted)
- `make ci-script-tests-pr` (PR profile — exits before F13 collector, shell :483-487; confirms no
  PR-profile breakage)
- The `voice-history-audit` job itself (full profile, ci.yml:503-543) — M4 acceptance.

### Safety-surface rule

Any commit changing `.github/workflows/ci.yml` or `scripts/ci/fast-gate-routing_test.py` MUST update
`WORKFLOW_SHA256` and `SAFETY_SURFACE` in the same commit (local_ci_matrix_inventory.py:14,
local_ci_routing.py:27-33). Verified by running both pin consumers before push.

## Progress protocol

- TT comments on CI-HISTORY-AUDIT at: M1 sign-off, each M2 PR merge, M3 record publication, M4
  acceptance evidence, M5 activation, M6 consumer re-verification.
- This plan's own log section (append below) records date, step, commit, and outcome for each
  milestone; keep entries terse.
- No TTenrec task mutation beyond comments (per objective: plan only until execution is authorized).

## Log

- 2026-12-07 — Plan written at 84399f85bb40 (origin/master HEAD). No code changes.
- 2026-12-07 — Branch synced to origin/master `71ca4a0296f3` (fast-forward merge; unrelated
  space-ban work, no plan-relevant files).
- 2026-12-07 — M1 design freeze: schema frozen at
  `docs/testing/f13-sweep-anchor-v1/SCHEMA.md` (16-key record shape, fail-closed reason codes,
  A2 RED spec, reviewed-catalog drift mechanism); publication ceremony at
  `docs/testing/f13-sweep-anchor-v1/RECORD_PUBLICATION.md` (c88 mirror + Q3 re-anchor);
  Q1–Q3 resolved (see Decisions D7/D8 and Open Questions). Publish helper deferred (documented
  in RECORD_PUBLICATION.md). No behavior code. Commit: the M1 commit containing this entry.
- 2026-12-07 — M2 scope A group 1 (A1–A2): new `scripts/ci/f13_sweep_anchor.py` (event/ref/shallow
  gate; `SWEEP_RECORD_COMMIT`/`SWEEP_RECORD_SHA256` = None until M3 → `sweep_record_not_pinned`;
  16-key record validation with version/status/FALSE_FLAGS; foundation, record-commit ancestry/
  direct-parent/source-only, predecessor genesis/chain, guarded-manifest and owner-map checks;
  frozen 34-code `REASONS` inventory) + `scripts/ci/f13_sweep_anchor_test.py` (23 tests, tempfile
  git fixtures, c88 digests from committed blobs). TDD: RED (ModuleNotFoundError) → GREEN.
  Predecessor modules untouched. Commit: the commit containing this entry.
- 2026-12-07 — M2 scope A group 2 (A3–A5): executed-carrier self-binding (frozen path, foundation
  blob + working-tree digest equality), F54 archive pin (record == `production.ARCHIVE_SHA` ==
  HEAD blob), unit-closure manifest == archive transport-manifest selection, reviewed-catalog
  load (frozen version/row keys, sorted/unique, cross-entry path ambiguity →
  `sweep_catalog_owner`), guarded drift admission (exact set match, entry-commit ancestry,
  rows verified against entry tree and HEAD), protected-artifact foundation→HEAD stability,
  source-review content/flag checks, runtime owner uniqueness (existence + HEAD ancestry →
  `duplicate_guarded_owner`). Fixture variants for drift/duplicate-entry/closure/review RED
  cases; 21 new tests (44 total). TDD: RED (19 failures/errors) → GREEN. Predecessor regression
  re-verified green (69 tests). Commit: the commit containing this entry.
- 2026-12-07 — M2 scope A group 3 (A6–A7): binding now carries `type` =
  `F13-SWEEP-ANCHOR-v1` (distinct from the bridge type and every predecessor type) and
  `false_flags` = `{flag: False}` (never set); `applicable()` routing pre-check (False pre-M3,
  pinned-record existence + HEAD ancestry, `sweep_record_missing` on plumbing anomalies);
  `main()` CLI mirroring `f13_native_p3_authority` (`--repo/--event/--ref/--event-sha/--output`,
  repo-root gate → `sweep_actual_root`, exit 0 + binding JSON / exit 1 +
  `F13 sweep-anchor rejected: <reason>` on stderr). New
  `scripts/ci/f13_sweep_anchor_integration_test.py` (12 tests): frozen 7-key binding shape,
  type distinction, applicable routing, and the rejection surface (non-master dispatch, push,
  pull_request, wrong sha, shallow, guarded drift without admission, protected drift,
  not-pinned, CLI root gate, CLI binding JSON). Full new suite: 56 tests GREEN. Commit: the
  commit containing this entry.

- 2026-12-08 — M2 scope B: shell sweep-anchor qualification path in the contract script.
  `f13_sweep_anchor_qualify` gates schedule/dispatch ∧ refs/heads/master (GITHUB_* with
  VOICE_CI_EVENT_NAME fallback), invokes `scripts/ci/f13_sweep_anchor.py` at a fixed absolute
  path, fails closed (empty paths file, rc=1 + module reason on stderr). `native_p3_prepare`
  sweep branch before the 3-parent check binds source/target/snapshot = foundation/HEAD/
  foundation, else returns 1 without fall-through; frozen guard/arms/FALSE_FLAGS untouched.
  Dispatch arm `schedule:refs/heads/master|workflow_dispatch:refs/heads/master` →
  `f13_collect_master_sweep_contributions` (foundation..HEAD from the binding's pinned
  foundation, repo/target gates, develop-collector delegation `true true`; categories
  `sweep_repo|sweep_target|sweep_rejected|sweep_map_write` added additively). Inline oracle
  B1–B4 invoke the real module — no fabricated positive path: pre-M3 it rejects
  `sweep_record_not_pinned`, keeping the arm inert behind the `native_p3_active` guard until
  M3/M4. TDD RED (4 oracle-bug failures) → GREEN (sections individually + combined).
  Windows: full script not runnable (pre-existing bare-`bash`/`/proc` deps), so `bash -n` +
  extracted-oracle harness + predecessor/scope-A regression (125 tests OK, skipped=13) stand
  in; hosted full suite in M4. M3 notes: snapshot=foundation; dispatch keys on
  GITHUB_EVENT_NAME only vs prepare's VOICE_CI_EVENT_NAME fallback (inherited asymmetry);
  `sweep_map_write` not oracle-covered pre-M3; PR-merge aggregate approval loop stays on the
  release-PR path. Commit: the commit containing this entry.
- 2026-12-08 — Branch re-synced to current origin/master `7472aaad3262` (merge commit; the two
  intervening space-ban M3/M4 evidence commits touch no plan-relevant files — verified by
  `git log origin/master..HEAD -- docs/todo/ci.md .agent/execplans/space-ban-schema-trigger-reduction.md`
  being empty before the sync; post-sync diff vs origin/master is exactly the 7 M1/M2 files).
- 2026-12-08 — M2 scope C verified as a no-op (ci.yml untouched in M2):
  `fast-gate-routing_test.py` 27 tests OK; `full_validation_gate_test.py` 15 tests OK;
  direct SHA256 check: `.github/workflows/ci.yml` == `5c91bfeb…433e` (WORKFLOW_SHA256 /
  SAFETY_SURFACE) and `scripts/ci/fast-gate-routing_test.py` == `a76e918c…43b68` (SAFETY_SURFACE)
  — both pins match, no re-pin commit needed in M2 (C2). C3 doc updates remain deferred to M5.
  No code changes in scope C.
- 2026-12-08 — Docs fix: RECORD_PUBLICATION.md line 76 reason code `sweep_record_only_additions`
  corrected to the frozen `sweep_record_source_only` (matches SCHEMA.md:222 and module REASONS;
  all 34 module codes verified present in SCHEMA.md). Commit a11596e.
- 2026-12-08 — TT checkpoint c105 posted (M1+M2 complete). Branch pushed; PR #1251 opened against
  master with the drafted body (expected non-gating audit red documented). CI triage on head
  a11596e (run 47945854875): voice-history-audit red = expected/documented (pre-M3 inert, PR
  events structurally rejected, class not in ci-gate needs); space-native-installer-integration
  failed on TestProductionLegacy24LostEventNeverReplaysCommittedPrefix/after-initialization
  (legacy24_runner_integration_test.go:203, unexpected EOF — timing race in a pre-existing Go
  test last touched 2026-10-29, 08ff05cf42e0, already in master; this diff touches no Go code;
  same branch passed the job 24 min earlier in run 47941813611 @ 74300b6, delta to a11596e is
  one docs line) → classified flaky, failed jobs re-run; ci-gate failed only because of that job
  ("affected checks did not succeed"); Owned NATS enrollment proof fails repo-wide on all recent
  branches (target8 Go image identity mismatch) — pre-existing, separate workflow, not in ci-gate
  needs. Triage comment on PR: issuecomment-7505612207.
- 2026-12-08 — PR #1251 MERGED (merge commit `443cdd569257`, parents `f73fffab9037` + `576e7fd2cb73`)
  after ci-gate PASS on head `576e7fd` (run 47985905154; space-native PASS 5m7s; voice-history-audit
  red expected; owned-enrollment pre-existing). First foundation candidate frozen, then superseded
  by D9 below.
- 2026-12-08 — M3 pre-ceremony blocker found and fixed (D9): `_check_executed_carrier` implemented
  strict working-tree==foundation-blob equality, but the M3 pins land in a follow-up commit that
  necessarily edits the carrier (the two constants), and the frozen docs admit exactly that delta
  (SCHEMA.md reason table `sweep_executed_carrier` "modulo the identity-repin delta";
  RECORD_PUBLICATION.md step 7 "carrier delta ... limited to the identity re-pin"; plan M3 step 3).
  Under strict equality the sweep path would reject `sweep_executed_carrier` forever after the pins
  land — M4 terminal PASS unreachable. Fix (TDD): RED `SweepCarrierRepinTest` (4 tests; the admitted
  re-pin case failed on the strict implementation) then GREEN `_split_identity_pins` + delta rule
  (non-pin lines byte-identical, pin-line structure preserved). SCHEMA.md executed_carrier field
  spec clarified to match its own reason table (internal inconsistency; record shape + reason
  inventory unchanged). Fix changes carrier code, so it must land BEFORE the record ceremony;
  foundation re-frozen at the fix merge commit (D9).
- 2026-12-09 — M3 ceremony executed (RECORD_PUBLICATION.md steps 1–7; step 8 owner sign-off pending):
  foundation frozen at `54fa93f4bab5` (PR #1252 merge, D9). Manifests generated read-only against
  the foundation tree only — every digest from `git cat-file` committed bytes, never transcribed:
  1306 guarded paths via the frozen `f13_path_is_guarded` (contract shell :3395-3407 extracted
  verbatim, executed via Git bash); 229 protected artifacts (SCHEMA bullet set: F54 archive + the
  five prefixes + `f13-current-source-v1.json` + its directory; genesis ⇒ no predecessor-chain
  artifacts); 192-member unit closure (archive blob == production pin `ba6a775f…`, transport
  manifest == `01907e66…`, every member's byte count + object digest verified); 1306-entry owner
  map (last-modified commit per guarded path at foundation); genesis reviewed catalog empty.
  Independent review (c79/R6 precondition 2): distinct-session read-only auditor, verdict PASS,
  findings []; reviewer string recorded in `source-review.json`
  (`ci_review_f13_sweep_anchor_2026-12-09; independent read-only auditor; distinct session from
  the M2 implementer`), sha256 `633261598acb3871cdfc34f5613cbef95db599bf2a1ae8ae6a42f3d89d0ff407`.
  Record commit `2c2faeb306c9` — direct child of foundation, source-only (record JSON 459,672
  bytes + 3 evidence files under `docs/testing/f13-sweep-anchor-v1/`). Pins landed from committed
  bytes (step 6): `SWEEP_RECORD_COMMIT = 2c2faeb306c96a55d579cc7c928b3047e7404867`,
  `SWEEP_RECORD_SHA256 = a6cab67a5d2c65e081a0b5e5278153d6d2a0ee677b1aa4a679a98681629479ca`;
  pin commit `ce8cd9003614` carries exactly the two identity-pin lines (D9). Dry runs: (1)
  in-memory patched pins at the record commit → full `qualify` PASS; (2) real pins in the
  working-tree carrier → full `qualify` PASS via `workflow_dispatch` on the real repo — first
  positive end-to-end sweep qualification, exercising the D9 identity-repin delta path
  (working-tree carrier vs foundation blob, pin-line structure preserved). Local regression:
  60 sweep tests OK (157.9s post-pin) + 69 predecessor tests OK (603s, skipped=13 platform) = 129.
  Pre-M5 inertness preserved: the de-scope `if` still gates the audit job; schedule/dispatch on
  master will qualify once M5 removes the gate. Commit: the commit containing this entry.
- 2026-12-09 — M5 activation executed (single commit series per D5), branch `ci/f13-sweep-anchor-activation` from `b25313e38dea` (PR #1255 merge): ci.yml `voice-history-audit` `if` restored — `schedule` + full-profile `workflow_dispatch` bound to `refs/heads/master` (the dispatch arm gains the ref binding per D7; the pre-de-scope arm had none) + PR events keep the `history_audit` path filter; quarantine check unchanged. Routing tests restored: `fast-gate-routing_test.py` `test_history_audit_is_scheduled_and_excluded_from_fast_gate` (schedule/dispatch True again + new negative case: dispatch on a non-master ref False) and `full_validation_gate_test.py` audit-condition assertions. Safety surface re-pinned in the same commit per the gate-policy.md procedure: ci.yml `5c91bfeb…`→`5cc29dc2…` (WORKFLOW_SHA256 + SAFETY_SURFACE) and `fast-gate-routing_test.py` `a76e918c…`→`f5a88e66…` (changed in this commit). Docs synced: TESTING.md de-scope paragraph → sweep-anchor description; gate-policy.md F13 table row; docs/todo/ci.md ledger entries 226-228 closed with pointers (c60 acceptance evidence lands in TT after the first master-bound dispatch). Local verification: 61 routing/inventory tests OK; `local_preflight_test` 71/72 OK — the single error (`test_docs_only_plan_executes_real_merge_contract`, `resolve-go-matrix.sh` exit 1 in a temp repo) reproduces on clean master with the changes stashed: pre-existing Windows-platform failure, unrelated (the de-scope trip produced 2 pin-guard errors; this run produces 0). Commit: the commit containing this entry.
- 2026-12-10 — M4 acceptance: post-activation fixes landed as separate small PRs (routing #1260
  `f3266de8`, sweep-target conservative Option A #1261 `b452a7e2`, producer-pin canary resync
  #1262 `17275be2` — the identity series legitimately extended the producer segment, fixture
  PR1091 merge carrier-exact #1263 `3fd7a01d` with `-s ours`, DAG shape unchanged). c60 TERMINAL
  PASS achieved: dispatch half run 48517598393 (master `3fd7a01d`, profile=full) voice-history-audit
  SUCCESS job 149054311427 (TT c136); nightly half run 48587489256 (event=schedule, master
  `3fd7a01d`) voice-history-audit SUCCESS, 17 suites / 282 tests OK incl. the 69-test historical
  provenance suite, independent pin re-verification pin_match=true (TT c137); confirmations
  48833875813 (11.12) and 48995660194 (12.12) both SUCCESS on `3fd7a01d`. c101 deferral thread
  closed.
- 2026-12-12 — M6 close-out: (1) `find_nightly` resolution re-verified locally against the live
  GitHub API (read-only; target `3fd7a01dea97`) — picks scheduled run 48995660194 unchanged,
  `run_audit=false`, reason "nightly baseline unchanged"; no mechanism change needed. (2) D7
  recorded: prod-deploy dispatch audit on arbitrary image_tag checkouts stays operator-skip; no
  separate identity. (3) c101 deferral resolved — original baseline mechanism resumes unchanged,
  no docs/todo gap filing. TT checkpoint c138. Cleanup: temp baseline worktree
  `D:\Git\Voice-f13-baseline` removed; consumed one-shot timers neutralized. Remaining:
  RECORD_PUBLICATION step 8 owner sign-off (human action).

## Decisions

- D1 (owner, c104): option (i) — extend identity semantics now; de-scope stays as interim.
- D2: Sweep-anchor is a state/sweep identity, not a synthesized event (docs/todo/ci.md:227).
- D3: Guarded-surface equality only; non-guarded drift admitted → sustainable across ordinary merges.
- D4: All predecessor contracts (bridge/release/production qualify) frozen; new path is typed and
  additive (c79).
- D5: Activation is a single final commit series touching ci.yml + pins + routing tests + docs
  together, so the safety surface never desyncs.
- D6: PR-event red during dev window is handled via the documented quarantine mechanism or accepted
  as non-gating (class not in ci-gate needs) — decided in M4 step 1, not silently.
- D7 (owner, resolves Q2): the prod-deploy dispatch audit (prod-deploy.yml:83-94) on arbitrary
  image_tag checkouts stays operator-skip; the sweep-anchor identity binds master-tip events only
  (schedule/workflow_dispatch on refs/heads/master). M6 re-verifies `find_nightly` against the
  new scheduled runs; no separate identity is created for prod-deploy dispatches.
- D8 (owner, resolves Q3): the sweep record is re-published on every legitimate guarded-path
  change, mirroring the predecessor reviewed-catalog pattern (`docs/testing/f13-current-source-v1.json`
  + `reviewed_catalog*` functions); the re-anchor procedure is documented in
  `docs/testing/f13-sweep-anchor-v1/RECORD_PUBLICATION.md`. No scheduled auto re-anchor.
- D9 (2026-12-08, executor decision from evidence — no owner question needed): the M2
  `_check_executed_carrier` strict equality contradicted the frozen identity-repin delta admitted
  by SCHEMA.md reason table (:231), RECORD_PUBLICATION.md step 7 and plan M3 step 3; under strict
  equality the M3 pin-landing commit (which edits the carrier by necessity) would permanently
  reject the sweep path. Resolved by aligning the module with the delta rule: the working-tree
  carrier must equal the foundation blob modulo the two module-level identity-pin assignment lines
  (pin-line structure preserved); any other carrier byte rejects `sweep_executed_carrier`. The fix
  lands in its own PR BEFORE the record ceremony; the foundation is re-frozen at that fix's merge
  commit (the M2 series is completed by the fix, so "merge commit of the M2 series" still holds —
  `443cdd569257` is superseded as the ceremony foundation). SCHEMA.md field-spec paragraph
  clarified to match its own reason table; record key set and reason inventory unchanged.
- D10 (2026-12-09, executor decision from evidence — no owner question needed): plan M5 step 1 says “add `schedule` trigger + `workflow_dispatch` input `profile` default `full`”, but both already exist — the schedule cron and the `profile` choice input predate the de-scope (the de-scope diff never touched the `on:` section), and the input default is `auto`. Keep the default `auto`: flipping it would switch every manual dispatch to full-tier behavior, a broad blast radius outside this task. The restored audit condition requires an explicit `inputs.profile == 'full'` for dispatch (exactly the pre-de-scope behavior), and the M4 acceptance dispatch passes `-f profile=full` explicitly. The one genuinely new element vs the pre-de-scope shape is the `github.ref == 'refs/heads/master'` binding on the dispatch arm (D7 master-tip-only identity).

## Risks And Follow-Ups

- R1: Sweep record goes stale as guarded paths change legitimately → re-review cadence needed
  (follow-up: define in M3; candidate: re-publish on any guarded-path change PR, or scheduled
  re-anchor). Open question Q3.
- R2: Acceptance chicken-and-egg — de-scope `if` excludes schedule/dispatch, so no event runs the
  class between M2 merge and M5 unless a targeted dispatch is recorded as evidence (open question
  Q1).
- R3: prod-deploy dispatch audits arbitrary image_tag checkouts where master-tip binding may not
  apply (open question Q2).
- R4: Contract-shell edit (scope B) touches a ~6600-line file; risk of incidental drift — mitigate
  with minimal-diff review and the fast-test locally + hosted full suite in M4.
- R5: Pin desync if ci.yml and pins land in different commits — mitigated by D5 and the
  safety-surface validation rule.
- R6: Reviewer capture — c79 requires independent review; if the reviewer pool overlaps implementers,
  the ceremony is invalid. Confirm reviewer identity in M3 sign-off.

## Open Questions (selective)

- Q1: Acceptance run type before activation — targeted `workflow_dispatch` recorded as evidence per
  the quarantine return protocol, or first post-activation schedule run with quarantine as safety
  net?
  - RESOLVED (owner, 2026-12-07): acceptance run = the first master-bound `workflow_dispatch`
    immediately after M5 activation, confirmed by the first schedule run; the quarantine registry
    (`.github/ci/gate-policy.md:130-153`) is the safety net. The class stays de-scoped between the
    M2 merge and M5 activation.
- Q2: prod-deploy's own dispatch audit (prod-deploy.yml:83-94) on arbitrary image_tag checkouts —
  stays operator-skip, or gets its own identity treatment?
  - RESOLVED (owner, 2026-12-07): stays operator-skip — see D7.
- Q3: Sweep-record re-review cadence for legitimate guarded-path changes — per-change re-publish,
  scheduled re-anchor, or owner-triggered?
  - RESOLVED (owner, 2026-12-07): per-change/owner-triggered re-publish with reviewed-catalog
  admission — see D8 and `docs/testing/f13-sweep-anchor-v1/RECORD_PUBLICATION.md`.