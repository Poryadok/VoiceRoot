# Sweep-anchor record publication procedure (c88 ceremony, frozen)

Status: DESIGN FROZEN (M1, 2026-12-07). Governs the M3 successor ceremony and every later
re-anchor of an `F13-SWEEP-ANCHOR-v1` record. Schema and validation rules: `SCHEMA.md` in this
directory. Plan: `.agent/execplans/f13-history-audit-identity-extension-2026-12-07.md`.

Precedent: the c88 record ceremony (branch `codex/a2-history-successor`, record `ad5aa28465e4`,
direct parent `ffad84570c38`, matching the pins at `scripts/ci/f13_current_source.py:11-16`):
the record commit is a direct child of the reviewed source, source-only (exactly the new
evidence files plus the record), all blob digests are verified, and every SHA256 pin is computed
from `git cat-file blob` bytes of the committed tree — never transcribed, never taken from a
working-tree file.

## Preconditions

1. The frozen foundation commit exists: the merge commit of the M2 series (plan M3 step 1).
   All digests below are computed against this commit's tree.
2. Reviewer independence (c79/R6): the reviewer of the record commit is distinct from the M2
   implementers. The reviewer identity is recorded in `source-review.json` and confirmed in the
   TT sign-off comment.
3. No behavior-code changes ride with the record commit: the record commit adds evidence files
   and the record JSON only.

## Ceremony steps

Run all commands from the repository root on a checkout at the foundation commit.

### 1. Generate the guarded-path manifest

Invoke the frozen shell function read-only (never re-implement the patterns). Because the
contract shell is a monolithic script, extract the frozen `f13_path_is_guarded` definition
region (shell :3395-3407 at the foundation commit) into a temporary helper that only defines
the function, then:

```bash
git ls-tree -r --name-only "$FOUNDATION" | while IFS= read -r p; do
  if f13_path_is_guarded "$p"; then
    entry="$(git ls-tree "$FOUNDATION" -- ":(literal)$p")"
    blob="$(awk '{print $3}' <<<"$entry")"
    printf '%s\t%s\t%s\n' "$p" "$blob" \
      "$(git cat-file blob "$blob" | sha256sum | awk '{print $1}')"
  fi
done > guarded-paths.tsv
```

Sort by path; every `sha256` comes from `git cat-file blob` bytes of the committed tree only.

### 2. Generate the protected-artifacts manifest

Materialize the protected set defined in `SCHEMA.md` (F54 archive, predecessor evidence
directories, current-source record, predecessor-chain artifacts) as `path<TAB>sha256` rows,
digests computed the same way (step 1).

### 3. Generate the unit-closure manifest

From the F54 archive committed at `foundation`
(`scripts/ci/testdata/f13-exact-j-547/historical-inputs.zip`): verify the archive blob SHA256
equals `f13_production_source.ARCHIVE_SHA`; read `transport-manifest.json`; select the
`logical_files` rows with `logical_path` starting `/unit/`, `/fixed3071-unit/`, `/original/`;
emit `{logical_path, bytes, sha256}` per selected member from the archive's `objects/<sha256>`
entries (the same bytes `materialize` consumes). Verify each member's `sha256` against the
archive object named by it.

### 4. Compose the evidence files

Exactly these files are added under this directory (the "exactly-N" set; N = 3 at v1):

1. `unit-closure.json` (step 3);
2. `reviewed-catalog.json` (`{"version": "F13-SWEEP-ANCHOR-CATALOG-v1", "entries": []}` for
   genesis; re-anchors add entries per the re-anchor procedure below);
3. `source-review.json` (reviewer + limitations + digests, per `SCHEMA.md`).

The guarded/protected manifests are embedded in the record JSON itself (no separate file),
keeping the record self-contained and the exactly-N set stable.

Any additional file in the record commit rejects the ceremony (`sweep_record_only_additions`).

### 5. Commit the record

- Write `docs/testing/f13-sweep-anchor-v1.json` per `SCHEMA.md` (predecessor `{"genesis": true}`
  for v1; `foundation`/`foundation_tree` from precondition 1; all digests from steps 1-4).
- The record commit must be a direct child of the foundation commit:
  `git rev-list --parents -n 1 <record-commit>` == `<record-commit> <foundation>`
  (verified by the module as `sweep_record_direct_parent`).
- Source-only: `git diff --name-status <foundation> <record-commit>` must contain exactly the
  record JSON and the three evidence files, all additions (`A`).
- Commit message references TT CI-HISTORY-AUDIT and the plan.

### 6. Compute the pins from committed bytes

After the record commit exists:

```bash
git cat-file blob "$(git rev-parse <record-commit>:docs/testing/f13-sweep-anchor-v1.json)" \
  | sha256sum
```

This SHA256 is `SWEEP_RECORD_SHA256`; `<record-commit>` is `SWEEP_RECORD_COMMIT`. For every
evidence file repeat the same `git cat-file blob | sha256sum` procedure and compare against the
digests embedded in the record (any mismatch rejects the ceremony). Never copy a digest from a
working-tree file or from this document.

### 7. Land the pins

The pins (`SWEEP_RECORD_COMMIT`, `SWEEP_RECORD_SHA256` in `scripts/ci/f13_sweep_anchor.py`)
land in a follow-up commit on master via the normal PR flow (plan M3 step 3). Until that commit
lands, the verifier rejects every sweep qualification with `sweep_record_not_pinned`. The
carrier delta of the follow-up commit is limited to the identity re-pin (the two constants).

### 8. Sign-off

TT comment on CI-HISTORY-AUDIT with: record commit, record SHA256, foundation commit, blob
verification transcript (step 6 outputs), reviewer identity. (Owner action — the executor of
this plan does not mutate TTenrec.)

## Re-anchor procedure (Q3/D8: re-publish on legitimate guarded-path change)

When a guarded path changes legitimately (a reviewed PR touches a `f13_path_is_guarded` path):

1. The change PR itself does not re-anchor; the record stays at its current foundation. Sweep
   qualifications on masters whose guarded surface has drifted reject with
   `sweep_unreviewed_guarded_drift` until re-anchored (fail-closed by design).
2. Re-anchor = publish a new record version following steps 1-7 above against a new foundation
   (the merge commit containing the guarded change), with a `predecessor` chain block pointing
   at the previous record and `reviewed-catalog.json` gaining an entry that admits exactly the
   guarded drift: for each drifted path, the entry row pins the new `blob`/`sha256`/`owner` and
   the entry `commit` is an ancestor of the new foundation.
3. The catalog entry is what keeps the path sustainable between re-anchors (D3): run-time
   equality checks compare the current guarded surface against the record manifest plus
   catalog admissions; anything else rejects.
4. Re-anchors are owner-triggered or per-change (D8); there is no scheduled auto re-anchor.
   Each re-anchor is an independent c79 ceremony: independent reviewer, source-only record
   commit, pins from committed bytes only.

## Helper script decision (M1)

No `scripts/ci/f13_sweep_record_publish.py` helper is created at M1: the predecessor ceremony
(c88) had no helper either, and the steps above are fully deterministic with plain git
plumbing. The helper is deferred to M3 and created only if the manifest volume at publication
time makes manual digest verification materially error-prone; if created, it is additive
tooling that reads committed blobs only and is itself reviewed under c79.
