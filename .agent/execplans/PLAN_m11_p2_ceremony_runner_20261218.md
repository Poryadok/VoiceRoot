# M11 / P2 implementation plan — runner mechanics migration (DRAFT)

Status: DRAFT plan (TDD: written before production code). Branch
`stg-baseline-m11-p2-runner` (worktree `D:\Git\Voice-stg-baseline-m11-p2`,
from master `bb22d87be0b2`). Owner-gate artifact: runbook
`.agent/execplans/EXECPLAN_stg_baseline_m11_ceremony_20261218.md`
(P1 DONE — PR #1269, merge commit `4199e36cfb8c`), prerequisite P2.

## Goal

Two reviewed, sha-pinnable repo-side artifacts that migrate the frozen node
runner's mechanics onto the re-architected package, WITHOUT touching any
frozen path:

- `ceremony_runner.py` — the node-facing entry: enforces the frozen mechanics
  (root/platform gate, code pin verification, operation lock, fresh-directory
  discipline, exclusive receipt write, fail-closed refusal dialect) around the
  P1 ceremony CLI, and records a mechanics receipt that carries the
  verification phase.
- `ceremony_bundle.py` — the sha-pinned bundle builder (precedent:
  `nats-rollout-preservation/bundle.py`): explicit reviewed RUNTIME_FILES
  list + per-file capture manifest + deterministic tar.

These are the repo-side halves of the M11 bundle route (runbook section 3,
route `--upgrade-idle-baseline-manifest-v1`). The route handler, its receipt
`upgrade-idle-baseline-manifest-v1.json`, and the marker
`code-baseline-manifest-preserved` live in the frozen `installer.py` and are
the P3 owner-gated custody transition — NOT this PR.

## Why it is needed (honest status)

M11 runbook P2: the terminal verification/receipt path must bind
`manifest_revision` + `DRIFT_VERIFIER_VERSION` + the four verdict slots, and
carry the verification phase in the ceremony evidence. P1 satisfied the
evidence half: `ceremony_evidence.json` carries the phase
(ceremony_cli.py:385-399) and the terminal receipt binds revision + verifier
version + four slots (baseline_runner.py:33-35, 439-442). What remains
frozen-only are the node mechanics the ceremony must run under: the
euid/platform gate, code-binding pin verification, the operation lock,
artifact-existence refusal, exclusive writes, and the fail-closed refusal
dialect — all living in the frozen `stage-b-runner.py` / `root_main.py` /
`root_cli.py`, which MUST NOT be modified until the owner-gated custody
transition (archive LAST). P2 delivers those mechanics as a NEW artifact
wrapping the P1 CLI, plus the bundle builder the route installs through.

## Proven reference mechanics (what the runner must reproduce)

Frozen precedents (read, never modified):

1. Root/platform gate — `stage-b-runner.py:338`:
   `if os.geteuid()!=0 or sys.platform!='linux':fail()` (Blocked → single
   stderr refusal token + exit 1, `stage-b-runner.py:432,442`).
2. Code binding — `stage-b-runner.py:339-340`
   (`root_cli.code_binding(code)` then canonical-binding equality against the
   owner-supplied expected binding → refusal). Implementation
   `root_cli.py:74-95`: manifest-driven per-file sha256
   (`capture-manifest.json` = {relative: sha256}), path safety (no absolute,
   no `..`), parent+file custody (uid 0, no 0o022 bits, no symlinks),
   `public_code_sha` (`root_cli.py:37-71`: O_NOFOLLOW, nlink 1, size bound,
   fingerprint stability). No extras-scan — manifest-driven only.
3. Operation lock — `root_main.py:48-58`: lock file opened
   O_RDWR|O_CREAT|O_NOFOLLOW|O_NONBLOCK 0o600; custody (S_ISREG, uid 0,
   mode&0o077==0, nlink 1) else `operation_lock_custody_invalid`;
   `fcntl.flock(LOCK_EX|LOCK_NB)` → BlockingIOError →
   `operation_already_running`; released in `finally` (process death
   releases the flock).
4. Artifact-existence refusal — `stage-b-runner.py:370-371`: refuse when the
   progress/verified/receipt artifacts already exist (fresh-run discipline).
5. Exclusive writes — `r.exclusive` / O_CREAT|O_EXCL|O_NOFOLLOW
   (`stage-b-runner.py:395`; `root_cli.py:273-275`).
6. Fail-closed refusal dialect — `Blocked` → one stderr token, non-zero
   exit, never a verdict (`stage-b-runner.py:432` `MEDIA_TARGET_REFUSED`,
   :442 `MEDIA_TARGET_BLOCKED`). The P1 exit-code discipline (0 OK / 1 HALT /
   2 tooling) is inherited; mechanics refusals are tooling-class (exit 2).
7. Bundle precedent — `bundle.py`: explicit file tuples (KNOWN/ROLLOUT),
   symlink-source refusal (:44), `capture-manifest.json` = sorted compact
   {name: sha256} (:63), USTAR tar, sorted members, mode 0o400 (:65-67),
   printed bundle sha256 (:74).

## Scope (this PR)

- NEW `scripts/staging/baseline-manifest/ceremony_runner.py` +
  `ceremony_runner_test.py`.
- NEW `scripts/staging/baseline-manifest/ceremony_bundle.py` +
  `ceremony_bundle_test.py`.
- README: add a "Ceremony runner & bundle (P2)" subsection (invocation,
  mechanics order, receipt schema, bundle-route preview).
- Suite: `ceremony_runner_test` + `ceremony_bundle_test` join the canonical
  docker run (suite grows from 466 tests; judge by `Ran N tests ... OK`).
- NO changes to existing modules (ceremony_cli/drift/capture/baseline_runner/
  loader/waivers/archive are imported, not modified — reviewed and frozen for
  this PR).
- Frozen paths untouched (hygiene gate: `git diff` empty for
  `stage-b-ceremony/`, `nats-rollout-preservation/`, `nats-known-baseline/`).
- Naming note (M8 precedent): module names are `ceremony_runner` /
  `ceremony_bundle` — the frozen `nats-rollout-preservation/` ships its own
  `runner.py`, and `oracle_test.py:84-87` puts that directory first on
  `sys.path`; prefixed names cannot collide.

## Design decisions (alternatives flagged for review)

### Runner invocation

```
python ceremony_runner.py --code DIR --pin SHA256 --phase PHASE \
  --lock-dir DIR -- [P1 flags...]
```

- `--code` (required): the extracted bundle directory; must contain
  `capture-manifest.json`.
- `--pin` (required): expected sha256 of the bundle's
  `capture-manifest.json` bytes (the owner records it from builder output).
  Frozen parity: `stage-b-runner.py:340` refuses on expected-binding
  mismatch. Refusal token `pin_mismatch`.
- `--phase` (required, RUNNER-OWNED): one of `drift.PHASES`; the runner
  validates it and injects `--phase PHASE` into the forwarded P1 argv.
  `--phase` inside the forwarded remainder → refusal `phase_in_remainder`
  (no double specification). Rationale: the mechanics receipt must carry the
  phase, and the runner must validate it before any side effect.
- `--lock-dir` (required): directory holding `ceremony-runner.lock`; must
  exist (refusal `lock_dir_missing`). DECISION: explicit flag, not derived
  from out-dir or code (no implicit magic; the owner sets up the ceremony
  layout). ALTERNATIVE (flagged): derive from the code directory — rejected
  (the code directory is verified read-only code; polluting it with a lock
  breaks the pin story).
- `--` separator (required): the FIRST `--` splits runner flags from the
  forwarded P1 flags. Manual split (not a nested parser): P1's flag surface
  stays owned by P1 (reviewed in P1); the runner adds mechanics only. No
  separator → refusal `separator_missing`. Values containing `--` after the
  separator are forwarded verbatim (argparse handles them).
- The forwarded remainder must contain `--out-dir` (either `--out-dir X` or
  `--out-dir=X` form). DECISION: the runner requires it (refusal
  `out_dir_missing`) because the runner writes the mechanics receipt there
  and checks its emptiness there. P1 would also refuse (required flag), but
  the runner's check happens BEFORE the lock is acquired — fail-closed
  ordering. The duplicate refusal is defense-in-depth; the runner token
  distinguishes the mechanics layer.

### Mechanics order (fail-closed; every refusal = exit 2 + stderr token)

1. Root/platform gate (injectable; default = frozen `stage-b-runner.py:338`
   semantics; refusal `root_platform_required`). Frozen parity: the gate is
   the FIRST thing `run()` does. Runner-argparse usage errors keep the
   standard argparse exit 2 + usage text (tooling class, distinct from
   mechanics refusals).
2. Argument checks: separator present; `--phase` valid and absent from the
   remainder; `--out-dir` present in the remainder (refusals
   `separator_missing`, `phase_invalid`, `phase_in_remainder`,
   `out_dir_missing`).
3. Code pin verification (below; refusals `pin_manifest_invalid`,
   `pin_mismatch`, `code_custody_invalid`, `code_missing`, `code_changed`).
4. Lock acquire (below; refusals `lock_dir_missing`, `lock_custody_invalid`,
   `already_running`).
5. Out-dir emptiness check: out-dir absent → OK (P1 creates it); present and
   empty → OK; present and non-empty → refusal `out_dir_not_empty` (frozen
   parity `stage-b-runner.py:370-371`; P1 itself has NO emptiness check —
   `os.makedirs(exist_ok=True)`, ceremony_cli.py:435 — so this is new
   discipline, not a duplicate).
6. Invoke `ceremony_cli.main(forwarded + ['--phase', phase])` IN-PROCESS
   (the bundle ships both modules; no subprocess interpreter concerns).
7. Write `runner_mechanics.json` into out-dir, EXCLUSIVELY
   (O_CREAT|O_EXCL|O_NOFOLLOW, 0o600; refusal `receipt_write_failed`).
8. Return the P1 exit code (0/1/2). An unexpected P1 exception or an
   unexpected exit code → refusal `internal_error` (exit 2; fail-closed, no
   raw traceback — the P1 `main` discipline inherited).

Mechanics refusals print `ceremony_runner: mechanics refusal: <token>` on
stderr and exit 2 — NEVER a verdict (0/1 are reserved for P1 results). A
refusal writes NO artifacts (the out-dir stays untouched/empty).

### Mechanics receipt — `runner_mechanics.json`

Schema `voice-staging-baseline-runner-mechanics-v1`:

```json
{
  "schema": "voice-staging-baseline-runner-mechanics-v1",
  "phase": "<drift.PHASES member>",
  "code_pin_sha256": "<sha256 of the verified capture-manifest.json bytes>",
  "lock": {"path": "<lock file path>", "acquired": true},
  "exit_code": "<P1 exit code 0|1|2>",
  "verdict": "OK|HALT|TOOLING"
}
```

- Verdict mapping: 0→OK, 1→HALT, 2→TOOLING (defensive: any other code →
  `internal_error` refusal, never a silent verdict).
- The receipt is written ONLY when mechanics passed and P1 returned; a
  mechanics refusal writes nothing (no verdict, no artifact).
- DECISION: the receipt lives in out-dir (keeps all ceremony evidence
  together). ALTERNATIVE (flagged): a separate receipt path — rejected
  (splits the evidence bundle).
- Phase binding: P1 already carries the phase in `ceremony_evidence.json`
  (:385-399); the mechanics receipt adds the phase at the mechanics layer —
  the M11 P2 requirement ("carry the verification phase in the ceremony
  evidence") is now satisfied at both layers.

### Code pin verification (manifest-driven, no extras-scan)

- Read `<code>/capture-manifest.json` raw bytes; sha256(bytes) must equal
  `--pin` (else `pin_mismatch`). Parse as {relative: sha256}; malformed JSON
  / non-mapping / absolute path / `..` component / bad sha format →
  `pin_manifest_invalid` (frozen parity `root_cli.py:84-87`).
- For each entry: lstat custody on the file and its parents (file S_ISREG,
  uid 0, no 0o022 bits, no symlinks — frozen parity `root_cli.py:89-93`;
  refusal `code_custody_invalid`; a missing listed file → `code_missing`);
  open O_RDONLY|O_NOFOLLOW and sha256 the content (refusal `code_changed`).
- DECISION: manifest-driven only — extra files in the code directory are NOT
  refused (frozen `code_binding` precedent: no extras-scan). FLAGGED (Q3).
- FLAGGED (Q2): the frozen `public_code_sha` also does fingerprint-stability
  double-stats (TOCTOU paranoia). v1 scope: custody + sha256 only; the
  review round decides whether to add the double-stat.

### Operation lock (frozen parity)

- `<lock-dir>/ceremony-runner.lock`, opened O_RDWR|O_CREAT|O_NOFOLLOW|
  O_NONBLOCK 0o600; fstat custody (S_ISREG, uid 0, mode&0o077==0, nlink 1)
  else refusal `lock_custody_invalid`; `fcntl.flock(LOCK_EX|LOCK_NB)` →
  BlockingIOError → refusal `already_running`; released in `finally`
  (frozen parity `root_main.py:48-58`).
- DECISION: runner-namespaced tokens (`lock_custody_invalid`,
  `already_running`) rather than the frozen `operation_lock_*` names — the
  refusal token is namespaced `ceremony_runner:` anyway, and the frozen
  tokens belong to the frozen Blocked dialect. FLAGGED (Q4).
- Purpose (recorded): the runner serializes the check-then-write sequence
  (out-dir emptiness + artifact writes) against concurrent runs; without the
  lock, two concurrent runs could both observe an empty out-dir. P1 itself
  does no cluster I/O; the lock guards the artifact directory, not the
  cluster.

### Injectable primitives (cross-platform tests, POSIX defaults)

- The root/platform gate, the file-custody check, and the lock acquire are
  module-level hook functions with frozen POSIX defaults; tests patch them
  (`patch.object` precedent: `bridge_integration_test.py:186`).
- No top-level `fcntl` / `os.geteuid` dependency: the module imports cleanly
  on any platform (defaults resolve lazily); the suite runs on Windows
  locally and Linux in CI/docker.
- On the node the defaults apply (euid-0 Linux); the injection surface is
  test-only and documented in the module docstring.

### Bundle builder (`ceremony_bundle.py`)

- `RUNTIME_FILES` — explicit reviewed tuple (bundle.py KNOWN/ROLLOUT
  precedent): `archive.py`, `baseline_runner.py`, `capture.py`,
  `ceremony_cli.py`, `ceremony_runner.py`, `drift.py`, `loader.py`,
  `waivers.py`, `frozen-records.json`.
  - INCLUDES `waivers.py` (reviewed package module; waiver verification is
    ceremony-side per M11 — excluding it would silently shrink the package
    even though it is not in ceremony_cli's import chain).
  - EXCLUDES `ceremony_bundle.py` (repo-side build tool; the node never
    rebuilds — rebuilding on the node would break pinning).
  - EXCLUDES test modules and README (bundle.py precedent: code + data only).
- Build: read each RUNTIME_FILE from the package directory (symlink source →
  error, bundle.py:44; missing → error); `capture-manifest.json` = sorted
  compact {name: sha256} (bundle.py:63); USTAR tar, sorted members, mode
  0o400 (bundle.py:65-67); write `<output>/ceremony-bundle.tar`; print
  `CEREMONY_BUNDLE_SHA256=<sha>` and
  `CEREMONY_CAPTURE_MANIFEST_SHA256=<sha>` (the owner records both; the
  latter is the runner's `--pin`).
- Determinism: same inputs → byte-identical tar (test-asserted).
- CLI: `python ceremony_bundle.py OUTPUT_DIR`.
- The bundle tar sha256 is owner-side bookkeeping (the runner never sees the
  tar); the runbook (P3) records it alongside the receipt.

### Exit-code discipline (three-way, never conflated — P1 inherited)

- `0` — P1 verdict OK (receipt.ok true).
- `1` — P1 verdict HALT (a real result, recorded as HALT).
- `2` — tooling or mechanics refusal (distinct stderr token; argparse usage
  errors keep the standard argparse form).
- The runner never invents or rewrites a verdict; the P1 return code is the
  verdict carrier and is recorded verbatim in the mechanics receipt.

## Honest boundaries

- NO frozen-path changes: `stage-b-ceremony/`, `nats-rollout-preservation/`,
  `nats-known-baseline/` stay byte-identical (hygiene gate: empty diff);
  archive LAST.
- NO `--upgrade-idle-baseline-manifest-v1` route handler, receipt, or marker
  in this PR — they live in the frozen `installer.py` and are the P3
  owner-gated custody transition (runbook section 3).
- The runner is NOT executed on the node in this PR; no Stage-B/C commands;
  the assistant never runs it; the owner applies the bundle per the approved
  runbook (P3).
- The runner does not sign or freeze (P1 boundary inherited; owner Phase 5).
- No cluster I/O anywhere in P2 (P1 is pure file-only; runner mechanics are
  file-only + flock). The STAGING claim stays held.
- Data-preservation is never waivable; no waiver converts a HALT into a pass
  (P1/runbook boundary inherited).

## Test matrix (RED first)

`ceremony_bundle_test.py`:

1. RED: `import ceremony_bundle` → ModuleNotFoundError (first commit).
2. Build writes `<output>/ceremony-bundle.tar` containing EXACTLY
   RUNTIME_FILES + `capture-manifest.json` (set equality).
3. `capture-manifest.json`: sorted compact JSON; every sha256 matches an
   independent hashlib.sha256 of the source file bytes.
4. Determinism: two builds from the same sources → byte-identical tar.
5. Tar hygiene: USTAR format, sorted member names, member mode 0o400.
6. Symlink source file → build error (refusal).
7. Missing source file → build error.
8. Printed/returned `CEREMONY_BUNDLE_SHA256` == sha256(tar bytes);
   `CEREMONY_CAPTURE_MANIFEST_SHA256` == sha256(manifest bytes).
9. RUNTIME_FILES drift guard: the test asserts the tuple equals the package
   directory's runtime module set (every non-`*_test.py` `.py`, minus
   `ceremony_bundle.py`, plus `frozen-records.json`) — a new runtime module
   missing from RUNTIME_FILES fails the test.

`ceremony_runner_test.py`:

1. RED: `import ceremony_runner` → ModuleNotFoundError (first commit).
2. Separator: no `--` → refusal `separator_missing`; P1 main receives the
   forwarded remainder + injected `--phase` (patch `ceremony_cli.main`,
   assert argv).
3. `--phase` in the remainder → refusal `phase_in_remainder`; invalid phase
   → `phase_invalid`; missing `--phase` → refusal.
4. `--out-dir` missing in the remainder → `out_dir_missing`; the
   `--out-dir=X` form is recognized.
5. Root/platform gate: decision table via the pure predicate (uid/platform
   combinations); wiring via the injection seam; the default gate refuses on
   a non-root/non-linux environment.
6. Pin verification happy path (a temp code dir built by
   `ceremony_bundle.build` or hand-made manifest+files) → passes.
7. Refusals: sha mismatch → `code_changed`; `--pin` mismatch →
   `pin_mismatch`; malformed manifest → `pin_manifest_invalid`; absolute /
   `..` manifest path → `pin_manifest_invalid`; missing listed file →
   `code_missing`; symlinked file → `code_custody_invalid` (injected custody
   or POSIX-conditional).
8. Lock: lock-dir missing → `lock_dir_missing`; custody invalid (injected) →
   `lock_custody_invalid`; contention (injected BlockingIOError; plus a
   real-flock contention test where POSIX is available) → `already_running`;
   the lock is released after the run (a second run with a fresh lock
   succeeds).
9. Out-dir emptiness: pre-existing file → `out_dir_not_empty`; absent → OK;
   empty → OK. The refusal happens BEFORE P1 invocation (assert the patched
   P1 main was NOT called).
10. Refusal dialect: every refusal exits 2 and prints
    `ceremony_runner: mechanics refusal: <token>` on stderr; never 0/1; no
    artifacts written (out-dir untouched).
11. Happy path: mechanics pass, patched P1 main returns 0 →
    `runner_mechanics.json` written in out-dir with the correct schema /
    phase / code_pin_sha256 / lock / exit_code / verdict(OK); runner returns
    0.
12. P1 returns 1 → verdict HALT, returns 1; returns 2 → verdict TOOLING,
    returns 2.
13. Receipt exclusivity: a `runner_mechanics.json` created between the
    emptiness check and the write (patched P1 main creates it) →
    `receipt_write_failed`, exit 2 (O_EXCL discipline).
14. P1 main raises → refusal `internal_error`, exit 2, no traceback, no
    receipt (fail-closed).
15. Import hygiene: the module imports with no fcntl/geteuid side effects
    (the suite itself proves this on Windows).

Hygiene gates (both modules):

- No cluster-count literals (16/45/19/18/22) in the new code.
- `git diff` empty for the frozen paths.
- `PYTHONDONTWRITEBYTECODE=1`; no `__pycache__` committed; never
  `py_compile` in the repo.

## Review plan

Two independent review rounds (fresh read-only subagents, English prompts;
mutations only on temp copies outside the repo; claims verified empirically
before trusting):

- Round 1 after GREEN (full diff).
- Round 2 = delta of the round-1 dispositions.

Dispositions committed; each round's APPROVE recorded in this plan (P1
precedent: "Review round N — dispositions" sections).

## Review round 1 — dispositions

Reviewer: fresh independent read-only subagent (session
`ses_d75947d01ffevZozAsP9Vt0bta`), full diff of GREEN `09deb9be40c4`,
adversarial probes on temp copies outside the repo. Verdict:
**APPROVE-WITH-DISPOSITIONS** — 0 BLOCKER, 0 MAJOR, 3 MINOR, 5 NIT.
Reviewer independently confirmed: suite honest (466 pre-P2 + 66 new = 532,
then 535 after round-1 fixes), module-order independence (oracle_test's
`fcntl` stub changes nothing), RED genuineness, frozen paths byte-identical,
16-token vocabulary exact, mechanics parity with the frozen precedents, and
all three GREEN test fixes necessary (the original `archive.format`
assertion was vacuous-broken — CPython tarfile never detects format on
read). Claims below were verified empirically (new tests RED-first) before
trusting.

- **MINOR 1 — manifest sanity below frozen `code_binding` parity** (empty
  manifest accepted; duplicate JSON keys silently last-wins). FIXED:
  `_manifest_object_pairs` hook rejects duplicate keys (ValueError →
  `pin_manifest_invalid`); empty manifest refused (`pin_manifest_invalid` —
  a manifest verifying zero files cannot establish the pin; frozen parity
  `root_cli.py:77-84` non-empty inventory). No upper-bound added: the
  frozen 89 cap was roster-specific; our RUNTIME_FILES is 9 and the pin
  anchors the bytes (owner-reviewed). New tests:
  `test_manifest_empty_refused`, `test_manifest_duplicate_keys_refused`
  (RED confirmed on pre-fix code: both exited 0).
- **MINOR 2 — bool P1 exit codes forwarded as verdicts** (`True` hashes to
  HALT). FIXED: strict `type(exit_code) is not int` guard →
  `internal_error`. New test: `test_p1_bool_exit_code_internal_error`
  (RED confirmed: `True`/`False` were forwarded). Unreachable through the
  frozen P1 (int literals only); defense-in-depth.
- **MINOR 3 — Q2 disposition (fingerprint-stability double-stat + size
  bound)**: DEFERRED for v1, recorded here. Rationale: the pin anchors the
  manifest bytes; files are custody-checked (root-owned, no 0o022, nlink 1)
  before hashing; content is hashed from the O_NOFOLLOW-opened fd (no
  re-read); the TOCTOU window is parity, not new (the frozen runner also
  verifies binding before taking the lock, `stage-b-runner.py:339` vs
  `:345`); a mid-read in-place modification would require root (the
  operator) — out of scope. A size bound guards availability (unbounded
  read time), not integrity. Revisit if node-side experience shows slow
  reads or a frozen-parity requirement surfaces in P3.
- **NIT 4 — "one stderr line" wording**: FIXED (module docstring + README:
  `internal_error` may add a second detail line carrying the exception
  CLASS NAME ONLY).
- **NIT 5 — PAX-detection overclaim in test comment**: FIXED (magic
  distinguishes USTAR from GNU; PAX-ness is pinned by the `pax_headers`
  assertion — PAX writes the same magic for clean members).
- **NIT 6 — bundle refusal tests did not pin "no output written"**: FIXED
  (both refusal tests now assert the output dir was never created; the
  property itself was already honored — all source reads complete before
  `output.mkdir`).
- **NIT 7 — hygiene-gate literal collisions**: RECORDED, no code change.
  `len(self.TOKENS) == 16` is a refusal-vocabulary pin (not cluster
  cardinality — exempt from the 16/45/19/18/22 cluster-count gate);
  `root_main.py:45-46` line-reference comments follow the `archive.py`
  precedent (frozen line citations contain such numbers).
- **NIT 8 — KeyboardInterrupt during mechanics escapes as a raw
  traceback**: RECORDED, no code change — frozen parity (`stage-b-runner.py:442`
  also catches `Exception` only). Ctrl-C during mechanics aborts the
  process (operator interrupt, standard Python behavior; exit is never a
  verdict); the long P1 call IS guarded (inner `except BaseException` →
  `internal_error`).
- **Verification limitation (accepted)**: real-flock contention and the
  POSIX custody/uid defaults cannot be exercised on the Windows machine
  (flock test skipped; `st_uid == 0` for all files). The canonical docker
  run (Linux) exercises them — see the suite-integration evidence below.

Round-1 evidence (this checkout, post-fix): local suite
`Ran 535 tests ... OK (skipped=1)`; canonical docker (Linux)
`Ran 532 tests ... OK` pre-fix + `535 ... OK` post-fix; regression pin
`capture_digest 4522aedd…` unchanged; frozen-paths diff EMPTY; no
`__pycache__` under `scripts/staging`.

## Review round 2 — APPROVE

Reviewer: fresh independent read-only subagent (session
`ses_d757b2043ffeBsLtO59cB3EtEY`), delta `09deb9be40c4..861c0a7e3219`
(the round-1 dispositions), adversarial probes + mutation testing on temp
copies outside the repo. Verdict: **APPROVE** — 0 BLOCKER, 0 MAJOR,
0 MINOR, 0 NIT (new findings).

All eight round-1 dispositions VERIFIED as applied faithfully:

- MINOR 1: fix read + probes (empty manifest with matching pin → refused
  before the lock; duplicate keys same/different values → refused; valid
  manifest → exit 0, no over-refusal; nested values parse cleanly or
  refuse cleanly). Mutation proof: reverting the fix on a temp copy makes
  both new tests FAIL (tests genuine).
- MINOR 2: strict `type()` guard probed (`True/False/None/'0'/7` →
  `internal_error`, no receipt; `0/1/2` forwarded verbatim). Mutation
  proof: reverting the guard makes the new test FAIL.
- MINOR 3: deferral rationale checked line-by-line against the frozen
  precedents (`stage-b-runner.py:339` vs `:345`, `root_cli.py:75-84`,
  `guard.py:35-40`); honest and complete.
- NIT 4-6: wording/comment/test-assertion fixes match actual behavior
  (empirically: 2-line internal_error shape, class-name-only; PAX-magic
  nuance confirmed — magic distinguishes USTAR from GNU, `pax_headers`
  assertion pins PAX-ness; refusal tests pin "no output written").
- NIT 7-8: recorded exemptions honest (`stage-b-runner.py:442` verified to
  catch `Exception` only; delta introduces zero new gated literals).

Suite re-verified: full 11 modules `Ran 535 ... OK`; standalone
`ceremony_runner_test` 60 OK + `ceremony_bundle_test` 9 OK = 69 (466
pre-P2 + 69 = 535 — order-independent). Refusal dialect (11-token sample
incl. the real default root gate) and mechanics order re-probed intact;
bundle determinism re-confirmed; repo left untouched (`git status` empty
before/after; no `__pycache__`).

**P2 review complete: two independent rounds, final APPROVE. Cleared for
PR (base master).** The owner's canonical docker run on the PR head remains
the node-side evidence gate before the P3 custody transition.

## Suite integration

- Local: `python -m unittest ceremony_bundle_test ceremony_runner_test`
  (plus the full baseline-manifest suite).
- Canonical docker (module list grows):
  `loader_test drift_test archive_test invariants_test oracle_test waivers_test
  capture_test baseline_runner_test ceremony_cli_test ceremony_runner_test
  ceremony_bundle_test`; judge by `Ran N tests ... OK`.
- Regression pin (candidate v1 `capture_digest 4522aedd…`): re-run the pin
  script; P2 touches no capture/drift/loader code, so PASS is expected — run
  it anyway (honest evidence).

## Open questions (flagged for review rounds / owner)

- Q1: RUNTIME_FILES membership — `waivers.py` included (decision above),
  `ceremony_bundle.py` excluded. Confirm.
- Q2: fingerprint-stability double-stat (frozen `public_code_sha`) in v1 pin
  verification — include or defer? **RESOLVED (review round 1): DEFERRED** —
  see "Review round 1 — dispositions" MINOR 3 (pin anchors bytes; custody
  before hashing; O_NOFOLLOW fd read; TOCTOU window is frozen parity; size
  bound guards availability, not integrity).
- Q3: extra files in the code directory beyond the manifest — refuse or
  ignore? (Frozen precedent: ignore; decision: ignore, flagged.)
- Q4: lock token names — runner-namespaced (decision) vs frozen
  `operation_lock_*` parity.
- Q5: mechanics receipt location — out-dir (decision) vs separate path.
- Q6: should the runner accept an owner-supplied bundle tar sha256
  (`--bundle-sha`)? (Lean: no — the runner never sees the tar; the runbook
  records it.)

## Next steps (after this plan)

1. Commit this plan (docs-only) on `stg-baseline-m11-p2-runner`.
2. RED: `ceremony_bundle_test.py` + `ceremony_runner_test.py`
   (ModuleNotFoundError first).
3. GREEN: `ceremony_bundle.py` + `ceremony_runner.py`; README section;
   suite integration.
4. Local suite + canonical docker + regression pin + hygiene gates.
5. Review rounds 1-2; dispositions; APPROVE records.
6. PR (base master) only after the final APPROVE; CI protocol (check every
   ~5 minutes; unregistered red → fix; registered classes → evidence +
   merge per precedent chain).
7. On merge: master fetch+merge, M11 ExecPlan P2 → DONE record, TT comment +
   checkpoint. P3 (owner runbook approval + ceremony) remains owner-gated.