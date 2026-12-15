# 2026-12-01 A1 file DELETE after restart 412 root cause — Codex-NSI-Reorder-20261201 (OpenChamber session, model qwen3.8-flash-next-coder-iq1_m)

Verdict pass (docs-only, branch `codex/a1-file-delete-412-20261201` from `e9a68913e45f971781e095f5c6e864509713e6a7`):
root-cause decomposition of TT card `A1-FILE-DELETE-AFTER-RESTART-412` (found_during `CI-A1-DISPOSABLE-JOURNEY`,
`in_progress`, claimed by `Codex-NSI-Reorder-20261125`). The recorded defect — uploader DELETE of a File after
`docker compose restart` returning `412` instead of `204` on `a1-attachment-restart-proof` — was a STALE FIXTURE
expectation on the closed `codex/ci-a1-journey-resume-302` lineage, not a File-service regression. The production
412 is the canon-correct BE-264 persistence-backed retention answer. This pass mutated nothing: no CI config, no
test fixture, no product path; docs-only receipt PR here.

## 1. Scope and method

- Read-only investigation across three authorities: TT card journal (events e1–e13, comments c1–c12 on
  `A1-FILE-DELETE-AFTER-RESTART-412`, rev read back rc=0); GitHub via `gh api` (workflow runs/jobs census of
  `a1-attachment-restart-proof`, pulls, compare); local git blobs at named SHAs in this worktree.
- Source reads (production delete authority): `src/backend/file/internal/gateway/transcode_files.go`,
  `src/backend/file/internal/grpcsvc/file_grpc.go`, `src/backend/file/internal/store/legacy_delete.go`,
  `inventory_guard.go`, `reference_gc.go`, `inventory_delete.go`, `reference_inventory.go`,
  canonical reproduction `src/backend/gateway/compose_file_attachment_restart_live_test.go` (tip + candidate blobs).
- Hosted proof harness (read-only): `scripts/ci/compose-file-attachment-restart-proof.sh`,
  `.github/workflows/ci.yml` job `a1-attachment-restart-proof`, Makefile target at base `e9a68913`.
- Docs canon reads: `docs/testing/be264-legacy-delete-authority-exec-plan.md`,
  `docs/testing/a1-attachment-durability-exec-plan.md`, `docs/microservices/file-service.md`,
  `docs/microservices/api-gateway.md`, `docs/todo/backend.md` (gap check), `docs/todo/ci.md`.
- Staleness caveats honored: the main checkout was fetched to master tip but never mutated or used as evidence;
  no local Compose reproduction was executed (Windows local Compose run is prohibited in the A1 exec-plan canon;
  hosted exact-head proof is the authority), so no "reproduced locally" claim is made anywhere.

## 2. Ground truth

| Fact | Anchor |
|---|---|
| Card evidence (c1/c3/c5): `a1-attachment-restart-proof` FAIL, uploader DELETE of attachment `file_id a1e4c7ca-171c-42ca-a832-57be7daed94e` (referenced by message `01a15251-a145-75d4-9bbc-c91c15a8277e`) returned HTTP `412`, `error_code failed_precondition`, message `file has surviving references or aliases` | TT journal |
| Candidate stale reproduction blob: `git show 35fe4707859932ccc418f425f7f0a203ad7f243a:src/backend/gateway/compose_file_attachment_restart_live_test.go` line 177 `require.Equal(t, http.StatusNoContent,` — expects `204` for the uploader DELETE of a still-REFERENCED attachment; head `35fe4707` 2026-10-19T06:38 "Merge commit 'e77469b8…' into codex/ci-a1-journey-resume-302" | git blob |
| Production delete chain (byte-stable candidate→tip): Gateway role gate `transcode_files.go:151-158` (UploaderFile, role at `:136`) → File `DeleteFile` `file_grpc.go:795-817` maps `ErrFileRetained` → gRPC `FailedPrecondition` → store `legacy_delete.go:69` / `inventory_guard.go:37` `retainedFile("file has surviving references or aliases")` when `HasRetainedReferences` `reference_inventory.go:73`; Gateway maps `FAILED_PRECONDITION` → HTTP `412` per `docs/microservices/api-gateway.md:183` | code + docs |
| Canon rules: `docs/microservices/file-service.md` retention authority — DELETE succeeds (idempotent) for a zero-reference File; `FAILED_PRECONDITION` when object/metadata/URL retained by references, aliases, or active leases; BE-264 exec-plan Purpose: an attachment with a live message reference is retained and must survive DELETE | docs |
| Correction commit `382ae672c0366d0f171c1144b0b469c290fa4e5a` 2026-10-19T07:14 "Align attachment restart proof with reference retention authority": CAND→FIX delta = test +41/−12 (referenced DELETE expectation `204`→`412` + retention assertions: metadata/URL `200`, exact bytes retained; adds distinct zero-reference `SingletonFileID` with DELETE→`204` and post-delete reads `412`), exec-plan +21/−3 (decision note recording the correction) | git diff |
| The correction entered master lineage via merge `132437c43f6f0625fae8954542f8d9c2f6aa3037` 2026-10-19T09:25 "Merge reviewed attachment restart retention proof" (ancestry check rc=0); later image expansion `e5b309307d…` 2026-10-26 | git merge |
| Current master tip `7a82f7368ea22ba5b25de340b49e3917dd8450b0` 2026-12-01T11:52 = merge of PR #1231 (first parent `e9a68913` = this pass base); test blob identical at `e9a68913` and tip: referenced DELETE asserts `412` at test lines 225-227; zero-reference singleton asserts `204` and post-delete reads `412` at lines 242-250 | git blob |
| Hosted `a1-attachment-restart-proof` GREEN today at tip: push run `46611001042` job `142516085548` SUCCESS; `workflow_dispatch` run `46613418235` job `142528908688` SUCCESS; also run `46585930129` (head `a80dc5ee`) job `142431830982` SUCCESS | gh API runs/jobs |
| Historical master-head reds of the same job: `136938451510` (push run `44934578838`, head `eb341dd8`, 2026-11-21) and `136679541210` (dispatch run `44850194289`, head `7d7808a7`) — test blobs at those heads were ALREADY CORRECTED; filtered job logs show harness noise (`make: *** [Makefile:168: compose-file-attachment-restart-proof] Error 1`, exit 2; `docker-compose-live.sh: line 140: … docker-compose.env: No such file or directory`), NOT the card `412` signature | job logs |
| Makefile target `compose-file-attachment-restart-proof:` at base `e9a68913` lines 170-171 (shell `scripts/ci/compose-file-attachment-restart-proof.sh`); inventory pin `e4af918523c62c85c174ad440e724212e707a9fdda211f9bf3f832351b15…` present at base, mutated only by PR #1231 scope at tip | git blob + PR #1231 |
| TT: card `A1-FILE-DELETE-AFTER-RESTART-412` `in_progress`, claim e13 `available→in_progress` 2026-12-01T08:26 by `Codex-NSI-Reorder-20261125`; comment c12 status audit: "formerly failing regression now passes on current master; do not reuse historical 412 as current failure" | TT journal |

## 3. Findings

### F1. Root cause — stale fixture expectation on the closed `codex/ci-a1-journey-resume-302` lineage, restart-irrelevant decision

- Chain: the card signature (DELETE→`412 failed_precondition "file has surviving references or aliases"`) is
  exactly what the production chain returns for `a1e4c7ca…`, which stays referenced by message `01a15251…`
  (BE-264 persistence-backed retention). What made the proof RED at the card era was the candidate blob's
  line 177 expectation `http.StatusNoContent` for that DELETE of a still-referenced attachment — the fixture
  asserted a rule that canon forbids (`file-service.md` + BE-264). `docker compose restart` is irrelevant to
  the decision: retention is persisted store state, and the restart harness only re-proves it after restart.
- The corrected expectation landed 2026-10-19 (`382ae672` → master-lineage merge `132437c4`), i.e. the product
  behavior was and remains canon-correct; the card records a receipt of an already-corrected historical fixture
  drift. Card c12 audit agrees.

### F2. Production delete authority — canon-correct at tip, NO change owed

- Both rules canon-require and code implements: referenced attachment → `412` (retention, never weakened);
  zero-reference singleton → `204` (idempotent success). `docs/todo/backend.md` re-checked: no open item,
  no contract gap — both behaviors are fully specified, so no gap note was needed.

### F3. Historical master-head a1 reds (2026-11-21 era) — harness noise, not the card signature

- Blobs at `eb341dd8`/`7d7808a7` already carried corrected assertions; the red jobs' filtered logs show
  compose-harness setup failures (missing env file, Makefile Error 1), i.e. the documented hosted compose-family
  retry class already registered in `docs/todo/ci.md` — not a `412` regression. The card signature is
  unreproducible on current master, and hosted job verdicts at today's tip are SUCCESS (two authorities).

### F4. Honest limitations

- No local reproduction executed (Windows local Compose prohibited per A1 exec-plan canon; hosted exact-head
  proof is the authority) — the root cause rests on direct blob comparison at named SHAs plus hosted verdicts,
  not on a re-run of the card-era failure.
- TT actor nick `Codex-NSI-Reorder-20261125` is a label, not a verified identity (audit convention).

## 4. Actions taken (receipts)

- Docs-only: this audit file + one `docs/audits/README.md` index row; branch `codex/a1-file-delete-412-20261201`,
  PR to `master` with checks reported as-is, no merge from this lane.
- TT on card `A1-FILE-DELETE-AFTER-RESTART-412`: evidence comment (root-cause chain + audit path + PR link),
  `task checkpoint`, `task pr … --pr-url`; zero status transitions (owner-side closeout reconciliation stands);
  zero new cards (the card already exists). Each receipt rc captured in the lane session.

## 5. Verdict

- The card defect signature existed ONLY in the stale-fixture era of the closed `codex/ci-a1-journey-resume-302`
  lineage; it is not a File-service bug and not a restart bug. Current master carries the corrected proof
  (`412` referenced / `204` zero-reference), and `a1-attachment-restart-proof` is GREEN at tip today
  (runs `46611001042`, `46613418235`). No production or CI change is owed; the docs-only PR carries the durable
  receipt. Card status left to the owner per no-status-change rule.

## 6. Deliberately not done

- Canonical reproduction `compose_file_attachment_restart_live_test.go` untouched (reproduction stays intact;
  at tip it is already the corrected contract, so no contract-owner re-decision was needed).
- Makefile and `scripts/ci/local_ci_matrix_inventory.py` untouched — that delta belongs to merged PR #1231;
  inventory pin `e4af9185…` stays byte-identical at this branch (our diff carries no Makefile/inventory delta).
- No lease/timeout/band edits, no precondition weakening, no architecture churn (none required: no defect at tip).
- No local Compose run (prohibited on this host per canon); no fabricated reproduction evidence.
- No TT card status change, no new card, no merge of this PR.
