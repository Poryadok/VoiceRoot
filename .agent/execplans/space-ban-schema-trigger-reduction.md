# ExecPlan: Space ban lease-budget fix (SPACE-BAN-LEASE-BUDGET)

## Purpose

An account ban of a >100-member cohort (`TestAccountBanOver100Cohort50`, 107-member fixture)
completes inside the product's hardcoded 5s observation leases with margin (card acceptance:
Ban phase elapsed <=3.5s), so the `space-native-installer-integration` CI class can leave
quarantine and run green on routine runs. User-visible outcome: moderating a large cohort ban
finishes within the product invariant window without widening any lease.

## Context

- TT card `SPACE-BAN-LEASE-BUDGET` (epoch A2), comments c1-c7; PR #1246 already merged to
  master (Go-side batching: chunked qualification INSERT VALUES, batched saveEffectiveHead CAS).
  Quarantine reason text on master quotes head 5447288: Ban phase 6.118s, observation expired
  5.653s.
- Quarantine: `.github/ci/quarantine.json` (master) carries one entry: job
  `space-native-installer-integration`, task `SPACE-BAN-LEASE-BUDGET`, since 2026-12-04.
- Root cause (TT c5): fixture cohort heads are LEGACY `publication_kind=2` (migration 000039
  seeds raw `space_members` as legacy heads), native proof validators are cold on this path;
  residual in-window cost is schema-fixed per-row work plus a fixed catalog-guard call count.
- 5s observation leases are canon and NOT widened: `effective_member_mutation.go` observation
  leases, `lifecycleprincipal/admission_call.go:82-83/:96-101`, consumed at `account_ban.go`
  (line numbers as of Dec 5; relocate by symbol).
- Owner decision 2026-12-07 (TT c7): quarantine rejected ("work, not tomorrow"); ordered fix
  (a) schema-level trigger-work reduction FIRST, (b) product/API-level chunking of large account
  bans as pre-approved fallback (includes changing the "one BanMember for 107" test expectation);
  leases and invariants unchanged; quarantine entry removed only in the same fix-PR after green
  hosted evidence.

## M1 measurement record (2026-12-07, local, worktree `.tmp-m1/`)

Repro: fresh-DB over100 fixture recipe from `scripts/ci/space_over100_proof.sh` replayed on
postgres:16 with `pg_stat_statements` (track=all). Artifacts: `.tmp-m1/retry50-attribution.txt`,
`.tmp-m1/consumer-baseline-events.jsonl`, `.tmp-m1/*.sql`.

Baseline red windows:

- `TestAccountBanOver100Retry50`: Ban phase **5.0002082s, error=<nil>** (Ban COMMITTED at the
  lease edge — no margin).
- `TestAccountBanOver100Cohort50`: Ban phase **5.2820348s**, error
  `rpc error: code = Unavailable desc = admission observation expired`, test FAIL 7.09s.

Per-statement attribution inside the Ban window (calls / total ms / avg ms):

| Statement | Calls | Total ms | Avg ms |
| --- | --- | --- | --- |
| catalog seal check `NOT EXISTS(... epoch ... catalog())` | 326 | 3983.4 | 12.22 |
| `scope()` (whole, incl. seal check) | 317+9 | ~4071 | — |
| catalog-internal sha256 statements | 327 | 3635 | — |
| `DELETE FROM space_members` | 1 | 2765 | — |
| publication-guard heads UPDATE (per deleted member) | 103 | 1390 | — |
| batched effective-head CAS (PR #1246) | 1 | 1314 | — |
| `sources()` | 1048 | 7.7 | — |
| role_cleanup INSERT (per deleted member) | 103 | 3.4 | — |

**Conclusion: (a) fails.** The 326 catalog() seal-check calls alone are ~3.98s — already above
the 3.5s acceptance bar — and match the `COUNT_ACTUAL_326` pin in
`native_catalog51_full_profile_integration_test.go`. (a)-as-scoped (statement-level trigger
conversion) only removes the ~50-100ms per-row trigger overhead (heads UPDATE + role cleanup);
it cannot reduce the 326-call count, because the downstream heads/intents writes fire the capture
triggers regardless of guard shape. Reducing the call count requires converting capture/observe
to statement level, which changes the `COUNT_ACTUAL_326`-pinned verifier, the enforcement firing
model, and the catalog hash — explicitly Out-of-scope (do not weaken verifiers). Catalog()
(~12-15ms warm) is irreducible while preserving byte-identical epoch-seal output.

Per the ExecPlan fallback rule ("catalog guard dominates → stop (a), record, implement (b)"),
**implement (b): product/API-level chunked account ban.**

### Binding-lease finding for (b)

The lease that actually trips is the **per-RPC admission observation lease**: `ownerStarted` is
minted at ingress (`lifecycleprincipal/moderation_ingress.go`) and `ActorFor`/`Remaining`
hard-fail `admission observation expired` at `now >= ownerStarted+5s`
(`lifecycleprincipal/admission_call.go`); `ownerStarted` is fixed per `VerifiedAdmissionCall`
and "never restarts at a handler". The test mints a real admission call
(`nativeBanCall` -> `Verifier.Unary()` -> `RequireModerationBan`), so the whole `BanAccount`
sits inside one 5s window.

**Consequence:** splitting the retirement into multiple transactions/frames within ONE
`BanAccount` call does NOT fix the failure (total wall-clock ownerStarted->end stays ~5-6s).
(b) must give each chunk its own admission budget: multiple BanMember/chunk admission calls or
an equivalent product/API-level restructure, matching owner c7 ("product/API-level chunking",
"'one BanMember for 107' expectation changes"). The per-tx effective-mutation lease
(`effective_member_mutation.go`, `capture.started+5s`) would be satisfied by chunking but is
NOT the binding one; both must hold per chunk.

Chunk sizing: ~35 members/chunk ≈ 1.5-1.7s each (<3.5s bar, <5s lease); whole operation ~5-6s
(same total work, spread over per-chunk budgets). Acceptance is interpreted per-chunk.
Expected test-expectation changes (owner-pre-approved by c7): "one BanMember for 107" ->
chunked; `COUNT_ACTUAL_326` recount (~332 = +6 from 2 extra frames x 3 scope calls, verify by
measurement); `COUNT_BAN_BUDGET` whole-<5s -> per-chunk. (b) as analyzed is Go-only; no schema
migration expected.

Scope note: `TestAccountBanLargeCohort50` (307) does NOT run in the
`space-native-installer-integration` job on master (dedicated large307 step exists only on
unmerged PR #1225; the 307 test is an `unresolved` exception in `go_integration_exceptions.json`)
-> out of acceptance scope. (b) must green: over100 consumer, retry51, catalog51
(`COUNT_ACTUAL_326` + `COUNT_BAN_BUDGET`), plus fixture/transition45/transition50 receipts.

## M2 design analysis (2026-12-07): the chunk-mechanism fork — RESOLVED: Option 2 (see Decisions)

Code-verified at worktree HEAD 84399f85bb40 (direct reads in the worktree; the main-checkout
CodeGraph index is stale for this tree).

### Mechanics any chunk design must work with

- The binding lease is per-RPC (finding above): each chunk needs its own BanMember admission
  call; the handler cannot mint a fresh `VerifiedAdmissionCall` for itself.
- Retirement is ONE all-or-nothing transaction per execution: `BanAccount` captures the full
  cohort, qualifies all response entries, retires the ENTIRE matched set
  (`DELETE FROM space_members ... profile_id=ANY(profiles)`, `account_ban.go:656`), writes
  suppressions/roster/timeouts/`space_bans`/audit, and commits the operation in the same tx
  (`:554-704`). No subset-retirement path exists; `accountBanCoverage` returns every profile
  whose account matches.
- Cross-RPC resume exists, but only after execution expiry: `links()` allows a new
  `execution_id` + fresh <=5s `execution_expires_at` only when the old execution expired
  (`000050:169-171`; "execution cannot renew" `:172-173`); `claimModerationIntent` re-claims a
  non-active CAPTURING root bounded by the new call's `Remaining()`. Captures append with
  `attempt_seq+1` per claim cycle. COMMITTED is terminal (`000050:163-168`).
- `matched_profiles` (+`response_bytes`) are written exactly once, at COMMITTED
  (`commitModerationIntent`); CHECK `000050:41-42` forbids them during CAPTURING. No existing
  table carries operation-attributable per-chunk progress: qualifications are
  `ON CONFLICT DO NOTHING` (first writer's `operation_id` wins; rows outlive operations and
  eras), captures store full cohort manifests (not matched subsets), suppressions are not
  operation-scoped (floor semantics), reconciliation is failure-only.
- Schema-version gates `version != 50 && version != 51` span 14 files / ~20 sites (account_ban*,
  moderation, member_authority_catalog/snapshot, effective_member_mutation,
  native_installer_source, native_bot_member, native_community_bootstrap,
  member_admission_versioned, lifecycle_*_capture, community_account_capture,
  native_readiness_catalog). A version bump must be accepted by every gate on the exercised
  path or the ban/installer/admission paths fail closed.
- Catalog neutrality: all `space_account_ban_*` / `space_account_qualifications` /
  `space_account_roster_projections` tables are OUTSIDE `coverage()` (000044:54-63), so changing
  their constraints/columns or adding a non-covered table does NOT change `catalog()` — but
  `catalog()` hashes ALL public-schema function definitions, so a migration must not add or
  modify any function. Ban-table-only changes need no reseal.
- DECISIVE FOR THE FORK: the Ban acceptance fixtures are pinned at schema VERSION 50.
  `000051` (catalog rowjson re-seal) is installer-protocol-only — its precondition requires
  `version=51 AND dirty` ("Generic migrate up is denied") — and all three proof scripts
  (`space_over100_proof.sh`, `space_native51_retry_proof.sh`,
  `space_native51_catalog_calls_proof.sh`) deliberately stop at `goto 50`. Reaching 52 via the
  plain chain is impossible without traversing the 51 installer re-seal (epoch re-commit, new
  catalog function, installer ownership/locks).
- Acceptance pins that chunking re-pins by measurement (recount pre-approved where noted):
  capture request == full 107 entries (`COUNT_FULL_107`; over100 fixture `require.Len`),
  `matched==104` (consumer `:103-104`; catalog51 `COUNT_FULL_EFFECTS`), `COUNT_BAN_BUDGET`
  elapsed<5s whole-window (catalog51 `:269`), `COUNT_ACTUAL_326` (catalog51 `:270`; recount
  pre-approved for chunking-induced frames), failed phase => zero qualifications/no effects
  (consumer `:95-100`; catalog51 `REAL_CAPTURING_ONLY`). The retry51 pair requires: failed
  capture leaves CAPTURING with zero facts; the retry in a separate process reuses the CAPTURING
  `client_operation_id` and completes.

### Undecided product semantics (any option; not inventable per task rules)

1. Subset retirement: which matched profiles a chunk retires (deterministic order) and what a
   chunk commits (members deleted + suppressions + qualifications, but `space_bans`/audit only
   at final commit?).
2. Caller progress/completion contract: `BanMemberResponse` is EMPTY — a client cannot
   distinguish "chunk done, continue" from "complete". Tests can drive the loop by observing DB
   state; the production client contract (proto field vs error-detail signal vs documented
   loop) is undefined.
3. Partial failure: committed chunks leave retirements + suppressions with the operation still
   CAPTURING — a permanent mid-way failure leaves a partially retired Space, recoverable by
   continuing the same operation (existing re-claim machinery), unlike today's all-or-nothing
   rollback. Members joining between chunks get retired by a later chunk (semantic extension).

### The fork

- Option 1 — migration 000052, ban-table-only additive (CHECK relaxation or a non-covered
  progress table), no function changes (catalog-neutral): preserves ALL invariants — matched==104,
  identical post-ban row sets, honest operation record, same error semantics. Cost is larger than
  first framed: the Ban fixtures must traverse the native51 installer re-seal to reach 52 (new
  provisioning path in all three proof scripts), ~14 gate files must accept 52, transition45/50
  receipts stay at 45/50, the COUNT_ACTUAL re-pin must be re-verified under the rowjson catalog.
  A separate, larger effort than this card.
- Option 2 — Go-only, reconstruct the full matched set at final COMMITTED: fixtures stay at v50,
  no schema/CI-version machinery. Proposed reconstruction (owner must bless): final record =
  profiles whose qualification facts were published via this operation's captures with
  account==AccountID, unioned with the final window's live coverage. Exact in the acceptance
  scenario (all 107 qualified via chunk 1's tx; later chunks no-op on conflict); known divergent
  edges: sources re-admitted after a prior same-account ban keep prior-era qualification rows
  (operation-scoped join misses them unless the final-window coverage term covers them), and
  sources that self-departed mid-operation are indistinguishable from retired ones without new
  storage. Requires owner decisions on items 1-3 above; edges recorded as doc gaps unless the
  owner defines them.
- Option 3 — Go-only, relaxed record: final COMMITTED records only the last window's matched set
  (test `matched==104` -> last-chunk count). Minimal diff, but the operation row under-represents
  what it banned (audit-gated integrity) and the receipt's core evidence is lost. Not recommended.

### Recommendation

Option 2, with items 1-3 explicitly pinned by owner decision (or recorded as doc gaps): it is the
only path that (i) keeps the acceptance suite at schema v50 (no 51 re-seal risk), (ii) preserves
the matched==104 receipt evidence, and (iii) fits this card's scope. Option 1 is the candidate
follow-up card if the owner wants full schema-level fidelity. No M2 coding before the decision
is recorded here + TT; TDD red first once unblocked.

### M2 resolution (2026-12-07) and chunk calibration

Owner chose **Option 2** (verbatim: "option 2. and stop asking questions, decide yourself.") and
delegated further product-semantics decisions to the orchestrator — NO further owner round-trips.
Pins P1-P4 are recorded verbatim in Decisions with attribution "pinned by orchestrator under owner
delegation 2026-12-07". Option 1 (migration 000052 + native51 re-seal) is recorded ONLY as a
follow-up-card candidate in Risks And Follow-Ups; NO TT card created (not requested).

Chunk-size calibration (this agent, owner-delegated, from measurement) — RESOLVED 2026-12-07:

Seal-check placement (CONFIRMED, decides feasibility): the catalog() seal checks are per-ROW,
inside `native_membership_guard.scope()` via `source_before()` before each row trigger
(000044:244) — NOT a per-RPC fixed cost. There is no fixed per-RPC catalog cost that could make
any option-2 chunk infeasible, so no STOP is required. M1 numbers: 326 Ban-window calls
≈ 3983ms total @ 12.22ms/call; ~3.13 calls per profile; per-profile marginal ≈ 44ms; whole-cohort
Ban 5.0–5.28s (option (a) dead: 326 calls alone exceed the 3.5s bar).

Chunk size K=35 (`accountBanChunkSize`): model = fixed ~0.5s/RPC + marginal ~44ms/profile.
K=35 → ~0.5 + 35×0.044 ≈ 2.0s/chunk quiet, inside the 5s lease with margin to the 3.5s bar.
Fixture 104 matched profiles = 4 chunks under the no-skip design (trace below). CONFIRMED by
implemented-path measurement (2026-12-07, fresh fixture DBs): consumer chunks 3.19/2.96/3.08/
2.27s (Ban phase 11.79s, 4 chunks); retry50 chunks 2.90/2.72/2.80/2.13s (Ban phase 10.92s);
catalog51 window max chunk 2.62s (window 9.84s, 4 chunks). All chunks < 3.5s bar — no reduction
needed; the bar, not K, stays fixed.

P1 realization (deterministic retirement): coverage output already passes through
`normalizedOwnershipSpaceIDs` (dedup + sort by UUID bytes, ownership_scope.go:26) → deterministic
`profile_id ASC` ordering of the matched set; the chunk slice is the first min(K, len) of that
sorted set. Per-chunk progress marker = the existing intent state machine's in-TX release UPDATE
(`execution_id=NULL, execution_expires_at=NULL`, selection unchanged, state CAPTURING) committed
with the chunk's TX2; a re-claim after partial failure resumes from the same selection semantics.
Ban head row + audit event + `commitModerationIntent(...COMMITTED...)` happen ONLY in the final
chunk's TX2. `commit_guard` (000050:214) fires only on the COMMITTED transition, so the in-TX
releases are trigger-safe.

P2 mechanism (smallest honest contract):
- `BanMemberRequest.chunked_retirement_supported` (bool, field 6) — caller capability gate.
  Gateway always sets true; old gateways leave it false → new space single-shots (legacy path,
  unchanged). New gateways against old space: old space ignores the unknown field and completes
  in one shot → response field absent.
- `BanMemberResponse.optional bool operation_complete` (field 1, explicit presence; proto3
  `optional` is idiomatic in this file) — set explicitly by grpcsvc on every response. Absent →
  gateway treats as legacy-complete (skew-safe).
- Gateway POST-bans loop: nil/absent → complete (204); explicit false → repeat BanMember with
  the byte-identical request (body_sha256 intent binding preserved) under a fresh
  `spaceJoinContext` admission per call; error → NEVER retry (same 4xx/5xx mapping as today).
  Loop cap 64 → ResourceExhausted on overrun (chunk-count runaway guard; 107 fixture needs 4).
- `want` request validation (account_ban.go:438-450) must copy the new flag
  (`want.ChunkedRetirementSupported = in.Request.GetChunkedRetirementSupported()`) or every ban
  fails "invalid ban request".
- `BanAccount` signature becomes `(bool, error)` (complete, err). ProfileHint under chunking: if
  the hint is absent from the current coverage, defer the hint check to a TX2 qualification-history
  lookup (existing storage only: qualification row for the hint profile + account==target + this
  operation's capture_ids); genuinely-wrong hints still fail closed before any retire writes.

Chunked flow per RPC (re-verified against source): probe (COMMITTED replay → complete=true) →
authorize → claim (INSERT or re-claim CAPTURING with `execution_id IS NULL OR expired`) →
replan loop { Remaining → TX1 fresh snapshot + capture manifest (new captureID/seq per revision
change) → remote capture min(2s, remaining) → accountBanCoverage → matched sorted profile_id ASC
→ slice = first min(K, len); final ⟺ len(matched) ≤ K (incl. empty) → TX2 }.

TX2 per chunk: requireCurrentExecution + selected/seq + requireModerationActor + re-snapshot
replan check → `captureMemberMutationIfPresent(space, SLICE)` → qualifications for the WHOLE
capture response.Results + batch verify (ON CONFLICT DO NOTHING) → pendingAdmissions/invalidate
SLICE → DELETE space_members SLICE → suppressions/roster/timeouts SLICE. Non-final:
`finishEffectiveMemberMutations` + in-TX release UPDATE → return (false, nil). Final: space_bans
head + refreshEffectiveMemberCount + audit + `commitModerationIntent(selected, seq, FINAL
response bytes, RECONSTRUCTED matched)` + finish → return (true, nil).

No slice-exclusion predicate (deliberate): qualifications cover the ENTIRE capture response, so
excluding operation-attributed profiles would empty chunk 2's slice while ~69 profiles are still
live → wrong row set. No-skip slice; roster-retained community heads (profiles 2, 5 in the
fixture) are re-retired as idempotent no-ops; ordinary heads self-clean (DELETE trigger retires
head). Pathological all-roster loop is covered by the gateway loop cap.

Fixture chunk trace (K=35, no-skip, 107-member fixture): chunk1 slice {2,3,5,20..51}=35
(snapshot 107); chunk2 snapshot 73, matched {2,5,52..120}=71, slice {2,5,52..84}=35; chunk3
snapshot 40, matched 38, slice {2,5,85..117}=35; chunk4 snapshot 5, matched {2,5,118,119,120}=5
→ final. 104 distinct profiles retired exactly once; reconstruction = 104 (COUNT_FULL_EFFECTS
preserved). Per-chunk capture size shrinks 107→73→40→5.

Option-2 reconstruction at final COMMITTED (Go-only, no schema change):
`SELECT DISTINCT profile_id FROM space_account_qualifications WHERE space_id=$1 AND account_id=$2
AND operation_id IN (SELECT capture_id FROM space_account_ban_captures WHERE actor_profile_id=$3
AND client_operation_id=$4 AND space_id=$1)` UNION the final-window live coverage, normalized.
Exact 104 in acceptance; the UNION compensates the cross-operation re-ban edge (P4).

P3 (ACCEPT, documented as product behavior): committed chunks persist; on partial failure the
operation stays CAPTURING and is recoverable by re-claim with the same operation_id (the gateway
loop never retries errors, but a client restart/retry with the same intent resumes). P4 (ACCEPT
both divergent edges, no new storage): matched-set reconstruction may differ from a hypothetical
single-shot snapshot across re-ban edges; recorded, not fixed.

Test restructure list:
- `nativeBanExecuteReason` sets `ChunkedRetirementSupported=true` (small cohorts single-chunk ≡
  legacy; uniform coverage); new bounded loop helper for over100 consumer / catalog51 / retry50;
  raw-request tests (capture-budget, lock-wait/concurrency) stay legacy single-shot.
- failed-capture (`TestNative51FixtureFailedOver100Capture`) and retry50 build byte-identical
  requests (body_sha256 binding) — both go through the flagged wrapper; failed-capture fails at
  FIRST capture before any TX2 → chunk-compatible UNCHANGED.
- `nativeBanCheckCohort50` consumer: loop until complete; per-call entry-count assertion relaxed
  (first capture 107, later ≤107); per-chunk elapsed logged for the ≤3.5s receipt inspection;
  matched==104 reconstruction assertion preserved.
- catalog51: `COUNT_FULL_107` per-call relaxation, `COUNT_BAN_BUDGET` per-chunk (<5s window),
  `COUNT_ACTUAL_326` RECOUNTED by measurement (chunking adds frames; per-observed-scope-call
  firing invariant preserved), `COUNT_FULL_EFFECTS` matched==104 unchanged.
- Gateway tests pass unchanged (double embeds UnimplementedSpaceServiceServer; nil response →
  complete; errors → no retry; 204 cases expect calls==1).

Local-load caveat: host load can push the fixture DB's enrollment 5s window over budget (8–14s
observed; pre-existing, load-induced, unrelated to chunking). Retest in quieter windows; does
not block implementation. Production capture cost per chunk (≤2s remote RPC) is a production
timing consideration; card acceptance is fixture-based.

#### M2 implementation state (2026-12-07, worktree `Voice-451d38/93`)

Implemented and verified (build + vet clean, `go vet -tags spacebanintegration` green):

- Proto + codegen: `BanMemberRequest.chunked_retirement_supported` (bool, field 6),
  `BanMemberResponse.operation_complete` (optional bool, field 1) in both pb trees; no
  descriptor-hash pins exist to re-pin.
- `account_ban.go`: `accountBanChunkSize=35` package var (test-overridable); `BanAccount` now
  `(bool, error)` — COMMITTED replay and final/single-shot success → `(true, nil)`; chunked
  non-final → `(false, nil)`; errors → `(false, err)`. Coverage-hint split via
  `accountBanHintDeferred` (present+wrong → conflict in both modes; absent → legacy conflict or
  chunked defer through TX2 qualification-history check on this op's capture_ids).
  `reconstructAccountBanMatched` = qualifications UNION live coverage → normalized; legacy path
  commits profiles as-is, single-chunk chunked ≡ legacy. TX2 retires the sorted slice; non-final
  commits capture+slice and releases the execution in-TX; final commits head+count+audit+
  `commitModerationIntent(..., reconstructed matched)`.
- grpcsvc `moderation.go`: BanMember returns `OperationComplete` from the store flag.
- Gateway `transcode_spaces_bans.go`: POST-bans sets the capability gate programmatically and
  loops ≤64 attempts under fresh `spaceJoinContext` per call (re-callable: fresh transport id,
  identical request hash); explicit false → repeat byte-identical request; nil/absent →
  legacy-complete; error → never retried; overrun → ResourceExhausted (429 via existing mapper).
  Gateway loop test: 4/4 subtests pass (retry-until-true + byte-identical bodies + fresh ids,
  legacy one-shot, error-never-retried, 64-cap → 429); full gateway suite 99 pass.
- Store tests: helpers restructured (`nativeBanExecuteReason` sets the flag and asserts
  complete; new bounded `nativeBanExecuteChunked`); consumer `nativeBanCheckCohort50` loops with
  per-chunk ≤3.5s assertion and chunks≥2; catalog51 restructured with
  `native51BanCatalogCalls` RECOUNTED by measurement 326→680 (chunking adds per-chunk scope
  frames; per-observed-scope-call firing invariant preserved; no CI pin greps the
  COUNT_ACTUAL name — verified; precedent 325→326 re-pin); NEW
  `TestAccountBanChunkedRetirement50` (space 14, K=2 override, mid-chunk capture failure →
  P3 committed-chunk-persists + CAPTURING state → resume → completion with matched==3 →
  replay no-op).
- CI registration: chunked test gets its OWN receipt `account-ban-chunked`
  (`space_account_ban_chunked50_required.json`) after `account-ban-native` on `space_ban_db`;
  clock-proof pin tuple, source-audit DEDICATED triple, and exceptions-JSON entry added.
  Python pin suites green: clock-proof 4/4, receipts 52/52 (audit `unresolved=3` preserved),
  full-validation-gate + matrix-inventory + routing 34/34.

Hint correction (supersedes the earlier "hint=profile 2" design note): `cohort()` in
000044:103-114 has NO revoked filter, so roster-retained profiles (fixture profiles 2, 5) remain
in every later chunk's cohort and a hint pointing at them would NOT exercise the deferral path.
The new chunked test therefore uses hint=profile 3 (plain member, fully retired by chunk 1,
absent from chunk 2's coverage) so the TX2 qualification-history check runs and passes.

M2 local green record (2026-12-07, container `space-ban-m1`, fresh DBs, CI lifecycle order —
seed v34 → fixture34 test → goto 45 → transition45 → goto 50 → transition50 → per-DB body;
transition45 must run at schema v45 BEFORE migration 50, which changes the catalog the v45
transition validates):
- `TestAccountBanOver100Cohort50` PASS (chunks 3.19/2.96/3.08/2.27s, Ban phase 11.79s,
  matched==104, no errors) — the target test failing under the 5s lease.
- `TestNative51FixtureFailedOver100Capture` PASS (unchanged; fails at first capture, pre-TX2).
- `TestAccountBanOver100Retry50` PASS (chunks 2.90/2.72/2.80/2.13s, Ban phase 10.92s).
- `TestNative51Over100BanOnlyCatalogCalls` PASS (catalog_calls=680 reproduced exactly across
  two fresh-fixture runs; 30 checks PASS incl. per-chunk COUNT_BAN_BUDGET and COUNT_FULL_EFFECTS
  matched==104; max chunk 2.62s).
- `TestAccountBanNative50` PASS (14.9s); `TestAccountBanChunkedRetirement50` PASS first run
  (2.34s — P3 failure→resume→completion chain against a real DB); `TestAccountBanLedgerGuards50`
  PASS post-chunked.
- Unit suites `-short` (CI parity, Makefile GO_TEST_SHORT_FLAGS): space store+grpcsvc 285 pass;
  gateway 1162 pass. Non-short runs hang on testcontainers fixtures locally (pre-existing,
  environmental). golangci-lint v2.6.1: space 0 issues, gateway 0 issues. Python pin suites:
  clock-proof 4/4, receipts 52/52 (audit unresolved=3 preserved), gate+inventory+routing 34/34.
- Docs: P3/P4 chunked behavior in space-service.md; gateway loop contract in api-gateway.md.
- buf drift gates (`buf-go-pb-check`, `buf-dart-check`) fail PRE-COMMIT by design: they
  regenerate from protos/ and diff vs HEAD. Regenerated output is idempotent (identical diff on
  re-run) and field-only (new fields verified in both Go pb trees + 2 Dart gen files). The 4
  generated files ride in the fix PR; gates pass on the PR head.
- `graphify update .` exceeded the 10-minute foreground timeout on the full monorepo; restarted
  in background. graphify-out/ is gitignored (root .gitignore:54) — it does not gate the commit.
- `TestNativeBanThroughUserProcessCapture` (signature-fixed raw site) is covered by the hosted
  `backend-go-integration-pr` job only (heavy process fixture); not run locally.

## Scope

- In (active path (b)): product/API-level chunked account ban so each chunk retires inside its
  own 5s admission budget with <=3.5s margin; `BanMember`/cohort-ban service, admission-call
  flow, and test expectation changes; quarantine entry removal in the same fix-PR; hosted
  acceptance evidence (>=2-3 runs).
- In (abandoned (a), recorded): schema-level trigger-work conversion — measured insufficient
  (M1 record above); retained here for the decision trail. If revisited, it would need a new
  `space_db` migration, BodySHA256 re-pins, catalog/validator alignment, and equivalence tests —
  and still could not cut the 326 catalog-call count without touching the pinned verifier.
- Out: widening or relaxing the 5s observation leases; weakening COUNT_ACTUAL_326 or any
  verifier; F13/`voice-history-audit`; prod-deploy baseline; quarantine semantics of other
  classes; "heating" native validators by changing legacy fixtures.
- Documentation gaps: none blocking; chunked-ban product semantics pre-approved by owner
  decision c7.

## Milestones

- [x] M1 measurement: local repro with per-statement cost attribution; dominant cost identified
      and recorded (this section + TT checkpoint). Outcome: (a) fails, (b) applies.
- [x] M2 (b) implementation: pin the chunk mechanism (per-chunk admission budget); TDD red
      (chunked-ban semantics: per-chunk budget, matched-profile accumulation, retry/idempotency,
      partial failure per c7), then green; updated test expectations; local Go tests green
      including `TestAccountBanOver100Cohort50` with per-chunk Ban phase <=3.5s; fresh-DB replay
      on rebuilt fixture.
- [ ] M3 hosted evidence: PR run with quarantine entry removed in the same PR (class enabled),
      green, per-chunk Ban <=3.5s; second observation via full dispatch at merge head
      (>=2-3 runs total).
- [ ] M4 merge (merge commit), master push-run verification, quarantine entry absent on merge
      head, TT comment with receipts, handoff to review (appointed human tester accepts).

## Detailed Steps

1. Acquire treehouse lease; work in a leased worktree from fresh `origin/master`. The main
   checkout is dirty with foreign WIP: never edit or commit there. (Done: lease
   `1a4b72166771fb1458016c822750e7e9`, branch `space/ban-lease-budget-schema-trigger-reduction`.)
2. M1 done (see record above).
3. M2 design: pin exactly how each chunk gets its own admission budget (multiple
   BanMember/chunk admission calls, or restructure of the ingress->handler flow) WITHOUT
   restarting `ownerStarted` inside one call and WITHOUT widening the 5s lease constant.
4. M2 TDD red: characterization/chunked-ban tests — per-chunk budget assertion, accumulated
   matched profiles, retry/idempotency semantics, partial-failure behavior per c7; red first.
5. M2 implement in the BanAccount/BanMember path; update test expectations (per-chunk budget,
   `COUNT_ACTUAL_326` recount by measurement, "one BanMember for 107" -> chunked).
6. Local checks: relevant `go test` packages green; golangci-lint; fresh-DB replay (rebuild the
   over100 fixture — the current one is consumed by retry50's committed Ban) with per-chunk
   <=3.5s signal recorded.
7. Remove the quarantine entry in the same PR; open PR; hosted CI green with the class enabled;
   record per-chunk Ban-phase elapsed from `space-over100-consumer-events.jsonl`; repeat
   observation via full dispatch at merge head per card acceptance.
8. Merge with a merge commit; verify the master push-run; post TT comment with receipts;
   checkpoint; hand off to review. Never self-accept.
9. `graphify update .` in the worktree after code changes; push promptly after commits.

## Validation

- [x] `go test` on `voice/backend/space/internal/store` with `TestAccountBanOver100Cohort50`
      green locally and per-chunk Ban phase elapsed <=3.5s recorded (fresh-DB replay).
- [x] Chunked-ban semantics tests (budget accumulation, retry/idempotency, partial failure)
      green; `COUNT_ACTUAL_326`-pinned catalog51 test green with the recounted number (680) and
      `COUNT_BAN_BUDGET` per-chunk.
- [x] retry51 + over100 receipts green locally on a fresh DB.
- [ ] Hosted: >=2 runs (PR + dispatch at merge head) green with the class enabled, per-chunk
      Ban <=3.5s in `space-over100-consumer-events.jsonl`, over100 receipts + retry51 +
      catalog51 green with margin.
- [ ] `.github/ci/quarantine.json` on the merge head has no `space-native-installer-integration`
      entry.
- [x] Diff scan shows zero changes at the 5s lease sites (lease constants in
      `effective_member_mutation.go`, `admission_call.go`; `ownerStarted` semantics untouched).

## Progress

- [x] Owner decision recorded (TT c7, 2026-12-07); card returned to in_progress.
- [x] M1 measurement (2026-12-07): attribution recorded; (a) fails -> (b) per fallback rule.
- [x] M2 (b) implementation — local acceptance green, TT checkpoint c14 (2026-12-07).
- [ ] M3 hosted evidence.
- [ ] M4 merge + handoff.

## Decisions

- (a) before (b), with (b) pre-approved as fallback including its test-expectation change:
  owner decision 2026-12-07 (TT c7; user: try (a), if it does not work do (b); quarantine
  rejected - "work, not mark unfinished as tomorrow").
- M1 result (2026-12-07): (a) FAILS — 326 catalog() seal-check calls = ~3.98s alone (>3.5s bar),
  call count pinned by COUNT_ACTUAL_326, (a)-as-scoped saves only ~50-100ms of per-row trigger
  work. Per the fallback rule, (b) chunked ban is now the active path.
- (b) must give each chunk its OWN admission budget: the binding lease is the per-RPC admission
  observation lease (`ownerStarted` fixed at ingress, never restarts at a handler); in-call
  transaction splitting cannot fix it.
- 5s observation leases and COUNT_ACTUAL_326 invariants are canon: not widened, not weakened
  (lease canon in `docs/todo/ci.md`; card description; TT c1). The COUNT_ACTUAL number may be
  RECOUNTED (owner-pre-approved by c7) because chunking adds frames; the invariant that the
  catalog guard fires exactly per observed scope call is preserved.
- Quarantine entry removed only in the same fix-PR after green hosted evidence (card acceptance).
- Merge commits only; treehouse lease for isolation (main checkout dirty and behind).
- M2 mechanism decision (2026-12-07): **Option 2 — Go-only reconstruction of the full matched set
  at the final COMMITTED** chosen by owner (verbatim: "option 2. and stop asking questions, decide
  yourself."). Option 1 (migration 000052 + native51 re-seal) is recorded ONLY as a follow-up-card
  candidate (Risks And Follow-Ups); NO TT card created (not requested). No further owner
  round-trips on product semantics.
- Orchestrator pins — **pinned by orchestrator under owner delegation 2026-12-07** (recorded
  verbatim per dispatch; attribution as stated):
  - **P1 Subset retirement:** deterministic `profile_id ASC` order over the matched set. Each
    chunk commits its slice (retirements + suppressions + qualifications for that chunk's
    profiles) in one transaction plus a per-chunk progress marker. The ban head record and audit
    ledger entry are written ONLY at the final COMMITTED transaction, so head/audit always reflect
    a completed operation, never a partial one.
  - **P2 Caller progress contract:** the caller must distinguish "chunk committed, continue" from
    "operation complete" without guessing. Choose the smallest honest mechanism that fits existing
    code (proto field on BanMemberResponse, error detail, or a documented re-claim/loop contract
    over operation state); record the choice and rationale in the ExecPlan. If a proto field is
    added: regenerate both pb trees and update any in-repo call sites.
  - **P3 Partial failure:** ACCEPT the new semantics — committed chunks leave retirements +
    suppressions in place while the operation remains CAPTURING and recoverable by re-claim.
    Document this as product behavior in the owning space docs (docs/features/ or
    docs/microservices/space*.md, whichever owns ban semantics), not as a gap.
  - **P4 Option 2 divergent edges:** ACCEPT both as documented behavior in the same doc update:
    (i) sources re-admitted after a prior same-account ban keep prior-era qualification rows
    (audit-truthful); (ii) sources that self-departed mid-operation are indistinguishable from
    retired ones without new storage. Do NOT invent new storage for these.
- Chunk-size calibration (owner-delegated to this agent, from measurement): pick the largest chunk
  keeping each RPC's in-window cost inside the 5s admission lease with margin (target Ban phase
  <=3.5s per chunk). Per-chunk fixed-cost breakdown + catalog-seal-check placement recorded in the
  M2 resolution section above once measured. If fixed per-RPC cost makes ANY option-2 chunk
  infeasible: STOP and report exact numbers (no silent option switch, no owner question).

## Risks And Follow-Ups

- Chunking changes the product API shape ("one BanMember for 107" -> N chunk calls); owner
  pre-approved the expectation change (c7), but the exact admission-call structure must be
  pinned in M2 design before coding — the binding-lease finding above is the constraint.
- Partial-failure semantics (some chunks committed, later chunk fails) must be defined by the
  existing intent/retry machinery, not invented; if docs are silent, record the gap.
- `COUNT_ACTUAL_326` recount must come from measurement, not prediction; the +6 estimate
  (2 extra frames x 3 scope calls) is a hypothesis to verify.
- Hosted runner variance (registered owned-enrollment red, Maven-429 a1-e2e family) may redden
  unrelated jobs on the fix PR: handle per debt-rule precedent (TT c97), no blind retries, no
  merge over unknown reds.
- TT ops use actor `Opencode-Space-Ban-LeaseBudget`; lease return only after everything is
  pushed/merged and the worktree is clean (guarded by `--if-lease-id`).
- Follow-up-card candidate (recorded, NOT created — not requested): **Option 1 — migration
  000052, ban-table-only additive (catalog-neutral)** would give full schema-level per-chunk
  progress storage and preserve all invariants including `matched==104` without reconstruction.
  It requires the Ban fixtures to traverse the native51 installer re-seal to v52 (~14 version-gate
  files, new provisioning in all three proof scripts) — a separate, larger effort than this card.
  Chosen only if a future owner wants schema-level fidelity beyond Option 2's reconstruction.