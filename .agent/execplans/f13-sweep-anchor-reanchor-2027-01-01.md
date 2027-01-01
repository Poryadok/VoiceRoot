# F13 sweep-anchor re-anchor ceremony (2027-01-01)

## Purpose

Make the `voice-history-audit` job green again on `schedule` / `workflow_dispatch`
master-bound runs. The job is red on every scheduled master run because the pinned
F13-SWEEP-ANCHOR-v1 record (commit `2c2faeb306c9`, foundation `54fa93f4bab5`,
2026-12-09) no longer describes the guarded surface: 10 guarded paths changed on
master after the foundation (ban-wall scope() memoization, role interactive wiring,
large307 cutover sources, native51 pin recount, realtime-participant proof, JWKS
recovery test), and the frozen reviewed catalog is empty, so the fail-closed
equality obligation rejects every sweep qualification with `sweep_guarded_drift`
(run 53116110718, job 164480700280). The documented cure is the frozen re-anchor
procedure (`docs/testing/f13-sweep-anchor-v1/RECORD_PUBLICATION.md`, Q3/D8), not a
guard change.

Outcome: a re-anchored sweep record (new record commit, direct child of the current
master tip, predecessor chain to `2c2faeb306c9`, catalog entry admitting exactly the
10-path drift), identity pins re-landed in the carrier, and the next
master-bound dispatch/schedule run qualifying through the sweep path.

## Context

- Verifier: `scripts/ci/f13_sweep_anchor.py` (frozen contract; only the two
  identity-pin assignments may change between foundation and worktree carrier).
- Schema: `docs/testing/f13-sweep-anchor-v1/SCHEMA.md` (frozen; 16-key record set,
  reason inventory, catalog admission semantics, owner_map = `git log -1` at
  foundation).
- Procedure: `docs/testing/f13-sweep-anchor-v1/RECORD_PUBLICATION.md` steps 1-7 +
  re-anchor procedure (frozen, c88 ceremony precedent).
- Guarded-set authority: frozen shell function `f13_path_is_guarded`
  (`scripts/ci/voice-db-runtime-provisioning-contract_test.sh` :3395-3407 at the
  foundation); patterns are never re-implemented in Python.
- Protected set (229 paths) does NOT include the sweep record/evidence paths, so
  replacing them in the record commit does not trip `sweep_protected_drift`.
- The carrier (`scripts/ci/f13_sweep_anchor.py`) is not in the guarded manifest and
  is not in any safety-surface pin consumer, so the identity re-pin commit causes no
  guarded drift and needs no external re-pin.
- Evidence: run 53116110718 (schedule, master, head `abad0e3a1c43`) is red solely on
  `voice-history-audit`; prior schedule runs 52933245363 / 52714416612 /
  52485606411 red on the same class. Push runs skip the job, so the class is
  schedule/dispatch-bound only.

## Scope

In: branch `ci/f13-sweep-anchor-reanchor-2027-01-01` from master tip
`abad0e3a1c43b8940d354835b436dcb507ad1bd4` (foundation F2) with three commits:

1. record commit R2 (source-only): replaces `docs/testing/f13-sweep-anchor-v1.json`
   and `docs/testing/f13-sweep-anchor-v1/{reviewed-catalog.json,source-review.json}`
   (unit-closure.json regenerated and verified byte-identical; left untouched if so);
2. carrier commit C: re-pins `SWEEP_RECORD_COMMIT` / `SWEEP_RECORD_SHA256` only;
3. ledger receipt commit D: `docs/todo/ci.md` entry for the class instance + cure.

Out: verifier logic, guarded/protected patterns, predecessor contracts, F54 archive,
product code, TTenrec mutation (sign-off is an owner action per RECORD_PUBLICATION
step 8).

## Steps

1. Preconditions: clean worktree at F2; F2 == origin/master; record commit R1
   (`2c2faeb306c9`) is an ancestor of F2; pinned record sha256 reproduces from
   committed bytes.
2. Regenerate the guarded manifest by extracting the frozen `f13_path_is_guarded`
   region (shell :3395-3407 at F2) into a temp helper and running it (Git bash,
   read-only) over `git ls-tree -r F2`; rows = {path, blob oid, sha256 of committed
   blob bytes}; sort by path. Cross-check against the old record's 1306-path set:
   expect additions only, no removals. Ceremony-time result: exactly one added path,
   `src/backend/role/internal/store/member_role_operation.go` (role interactive core
   series `70e0a1a70afa`, last touched at F2 by `cfd92ad93ca1`) -> 1307 rows.
3. Protected manifest: same 229 paths as the old record, sha256 recomputed from F2
   committed bytes (report any digest delta vs the old record; expect none).
4. Unit closure: regenerate from the F54 archive at F2 per procedure step 3
   (transport-manifest selection `/unit/`, `/fixed3071-unit/`, `/original/`,
   members verified against archive objects); verify byte-identical to the committed
   v1 closure; if identical, do not rewrite the file.
5. Reviewed catalog: one entry admitting exactly the 10 drifted paths; row =
   {path, blob@F2, sha256, owner = `git log -1 --format=%H F2 -- path`}; entry
   commit = F2 (ancestor of the new foundation and of HEAD; rows verify against its
   tree and against HEAD).
6. Owner map: recompute for all 1306 guarded paths via `git log -1 --format=%H F2
   -- <path>`.
7. Source review: new `source-review.json` (type/status/foundation/tree,
   predecessor_record = R1, digests of closure/archive/carrier/catalog from
   committed bytes, FALSE_FLAGS false, non-empty reviewer distinct from the
   implementer, truthful limitations).
8. Record commit R2: 16-key record, foundation F2 + tree, new manifest/protected/
   owner_map/catalog/closure proofs, archive proof = `f13_production_source.ARCHIVE_SHA`
   re-verified from committed bytes, executed_carrier = carrier blob sha256 at F2,
   predecessor chain block {record R1, path, sha256 from committed bytes, carrier =
   `ce8cd9003614` (R1 identity-pin commit)}, source_review proof. Serialized
   `json.dumps(indent=1)` + trailing newline, matching the frozen artifacts.
9. Compute pins from committed blob bytes only (procedure step 6); carrier commit C
   re-pins exactly the two identity-pin assignments.
10. Ledger receipt D in `docs/todo/ci.md`.
11. Local verification: `python scripts/ci/f13_sweep_anchor.py --repo . --event
    schedule --ref refs/heads/master --event-sha <branch tip>` must exit 0 with the
    binding JSON; `f13_sweep_anchor_test.py`,
    `f13_sweep_anchor_integration_test.py` and `local_preflight_test.py` green;
    committed-blob digests equal every pin embedded in the record.
12. Independent audit (English subagent, read-only) of the full diff against the
    frozen procedure and SCHEMA; then PR, pre-merge audit, merge with merge commit,
    push.
13. Terminal verification: `workflow_dispatch` CI full-profile run on master after
    merge; `voice-history-audit` must pass through the sweep path (the same proof
    the nightly schedule will reproduce).

## Decisions

- Foundation F2 = current master tip (the merge containing all guarded changes),
  per the re-anchor procedure's "new foundation (the merge commit containing the
  guarded change)"; the new manifest therefore materializes the current blobs and
  the next audit sees zero drift unless guarded paths move again (per-change
  re-anchor cadence, D8).
- Catalog entry pins the 10-path drift with F2 as entry commit: satisfies
  "entry commit is an ancestor of the new foundation" and row verification against
  the entry commit tree and HEAD; it also documents the motivating drift exactly.
- Ceremony-time discovery: the guarded set grew by exactly one path since the
  predecessor foundation — `src/backend/role/internal/store/member_role_operation.go`
  (role interactive AssignRole/RevokeRole series); no guarded path was removed, so
  the new manifest has 1307 rows. Under the verifier's drift semantics a drift is a
  manifest row whose blob differs at run time (an added path cannot be drift under
  the previous record), and RECORD_PUBLICATION Q3/D8 requires an entry admitting
  "exactly the guarded drift"; the catalog entry therefore documents exactly the
  10-path blob drift, and the added path is covered by the fresh manifest materialized
  at the new foundation (recorded in the review limitations and the ledger receipt).
- Record/evidence files are replaced in place under the frozen v1 path/prefix
  (SCHEMA freezes version string and paths; carrier constants are frozen bytes
  modulo the identity re-pin, so a v2 path is not admissible without a carrier
  version change the executed-carrier check forbids).
- Reviewer identity for c79/R6: independent read-only audit subagent session,
  distinct from the implementer, recorded in `source-review.json`.